"""Static web release integration, immutable hashes, and public schema counterexamples."""

from copy import deepcopy
import csv
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from au_ree_v3.census_display import DisplayFact, display_csv, display_document, load_display_columns
from au_ree_v3.contracts import canonical_json
from au_ree_v3.display_package import DisplayPackage
from au_ree_v3.fresh_census import build_census
from au_ree_v3.fresh_decision import POLICY_V2, POLICY_V3, build_decision
from au_ree_v3.fresh_research import BUILD_SCHEMA
from au_ree_v3.project_attributes import DATED_STUDY_POLICY_SHA, matches_public_attribute_role
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.research_artifacts import ARTIFACTS
from au_ree_v3.resource_policy import (
    CUTOFF_BASIS_NON_TREO, ESTIMATE_DATE_UPPER_BOUND, FIRST_PUBLIC_RESOURCE_RULE, FIRST_PUBLICATION_UPPER_BOUND,
    RESOURCE_POLICY_V3_SHA256,
)
from au_ree_v3.web_resource_evidence import same_estimate_date
from au_ree_v3.web_publication import (
    CANDIDATE, WebPublicationError, _allowed_public_evidence, _check_source_attribution, _coverage_view, _evidence,
    _gis_view, _public_url, _public_value, _published_context,
    export_web, verify_web_release,
)

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "config/research_profiles/au_ree_2026-11-28.json"
RELEASE = "a" * 64


def _sha(path):
    return sha256(path.read_bytes()).hexdigest()


def _write(path, value):
    path.write_text(canonical_json(value) + "\n", encoding="utf-8")


def _read(path):
    return json.loads(path.read_bytes())


def _minimal_build(path):
    settings = load_profile(PROFILE)
    registry = load_registry(settings.registry_path)
    build_census(PROFILE, path / "census")
    build_decision(PROFILE, path / "decision")
    receipt_path = path / "census/census_receipt.json"
    _write(receipt_path, {**_read(receipt_path), "release_id": RELEASE})
    inputs_path = path / "decision/mcda_inputs.json"
    _write(inputs_path, {**_read(inputs_path), "release_id": RELEASE})
    results_path = path / "decision/mcda_results.json"
    _write(results_path, {**_read(results_path), "release_id": RELEASE, "mcda_inputs_sha256": _sha(inputs_path)})
    decision_path = path / "decision/decision_receipt.json"
    _write(decision_path, {**_read(decision_path), "release_id": RELEASE, "mcda_inputs_sha256": _sha(inputs_path),
                           "mcda_results_sha256": _sha(results_path)})
    (path / "observations").mkdir()
    _write(path / "observations/extraction.json", {"release_id": RELEASE})
    (path / "observations/observations.jsonl").touch()
    _write(path / "build_receipt.json", {
        "schema": BUILD_SCHEMA, "profile_id": settings.profile_id, "research_cutoff": settings.research_cutoff.isoformat(),
        "code_commit": "1" * 40,
        "project_registry_hash": registry.sha256, "census_columns_sha256": _sha(settings.census_columns_path),
        "input_artifacts": {"profile": settings.sha256}, "gates": {"F0": "PASS", "F3": "PASS"},
        "scientific_artifacts": {name: _sha(path / name) for name in ARTIFACTS},
        "observation_release_id": RELEASE, "mcda_inputs_hash": _sha(inputs_path),
        "eligible_source_count": 0, "verified_source_count": 0, "comparable_project_criteria": 0,
    })


def _rewrite_with_pin(directory, name, change):
    path = directory / name
    content = _read(path)
    change(content)
    _write(path, content)
    manifest = _read(directory / "manifest.json")
    manifest["artifacts"][name]["sha256"] = _sha(path)
    _write(directory / "manifest.json", manifest)


class WebPublicationTests(unittest.TestCase):
    def test_project_source_archive_bound_does_not_become_publication_date(self):
        source = "1" * 64
        archive = {
            "source_sha256": source, "source_capture_sha256": "2" * 64, "reference_sha256": "3" * 64,
            "temporal_decision_id": "4" * 64, "source_url": "https://example.org/report.pdf",
            "archived_publication_upper_bound": "2026-11-25",
        }
        metadata = {"evidence_type": "BOUNDED_METADATA_SUMMARY", "verified_distinct_source_count": 3,
                    "archived_publication_sources": [archive]}
        row = {"reason": "BOUNDED_METADATA_SUMMARY", "metadata_evidence": json.dumps(metadata)}
        entry = _evidence(row)
        self.assertEqual(entry["metadata"]["archived_publication_sources"], [archive])
        self.assertNotIn("publication_date", entry)
        _allowed_public_evidence(entry)
        invalid = {**archive, "archived_publication_upper_bound": "2026-02-31"}
        with self.assertRaisesRegex(WebPublicationError, "calendar day"):
            _evidence({**row, "metadata_evidence": json.dumps({**metadata, "archived_publication_sources": [invalid]})})

    def test_resource_presence_retains_statement_publication_bound_without_an_estimate_date(self):
        source = "1" * 64
        date = "2025-01-22"
        proof = {"source_sha256": source, "date": date, "rule": FIRST_PUBLIC_RESOURCE_RULE,
                 "mode": FIRST_PUBLICATION_UPPER_BOUND, "physical_page": 1,
                 "locator": "PDF page 1", "quote": "First Mineral Resource Estimate"}
        statement = {"effective_date": None, "effective_date_upper_bound": date,
                     "estimate_date_evidence": proof, "research_flags": [ESTIMATE_DATE_UPPER_BOUND]}
        row = {"source_sha256": source, "reason": "VERIFIED_TREO_RESOURCE_STATEMENT",
               "evidence_state": "DESCRIPTIVE_ONLY", "effective_date": "",
               "metadata_evidence": json.dumps({"statement": statement})}
        entry = _evidence(row)
        _allowed_public_evidence(entry)
        self.assertNotIn("effective_date", entry)
        self.assertEqual(entry["metadata"]["estimate_date_evidence"], proof)
        self.assertTrue(same_estimate_date(entry, {"metadata": {"estimate_date_evidence": proof}}))
        self.assertFalse(same_estimate_date(entry, {"effective_date": date}))

    def test_publisher_quote_survives_public_verification_only_for_bound_source_name(self):
        source, capture, anchor_id = "1" * 64, "2" * 64, "3" * 64
        quote = "Example Minerals Limited, quarterly activities report"
        witness = {"source_sha": source, "role": "DOCUMENT_SOURCE_ATTRIBUTION", "quote": quote}
        metadata = {"evidence_type": "PROJECT_SOURCE_DISPLAY", "source_capture_sha256": capture,
                    "source_sha256": source, "source_attribution": witness}
        row = {"reason": "VERIFIED_PROJECT_SOURCE", "value_origin": "SOURCE_EVIDENCE", "source_sha256": source,
               "temporal_status": "ELIGIBLE", "physical_page": "1", "locator": "PDF page 1",
               "anchor_id": anchor_id, "metadata_evidence": json.dumps(metadata)}
        entry = _evidence(row)
        self.assertEqual(entry["metadata"]["source_attribution_quote"], quote)
        _allowed_public_evidence(entry)
        column = {"column_id": "source_name"}
        cell = {"state": "PRESENT", "origin": "SOURCE_EVIDENCE", "value": "Example Minerals Limited"}
        _check_source_attribution(column, cell, entry)
        with self.assertRaisesRegex(WebPublicationError, "eligible publisher witness"):
            _check_source_attribution({"column_id": "source_url"}, cell, entry)
        with self.assertRaisesRegex(WebPublicationError, "eligible publisher witness"):
            _check_source_attribution(column, cell, {**entry, "source_sha256": "4" * 64})
        unbound = {**metadata, "source_attribution": {**witness, "source_sha": "4" * 64},
                   "source_attribution_quote": quote}
        self.assertNotIn("source_attribution_quote", _evidence({**row, "metadata_evidence": json.dumps(unbound)})["metadata"])

    def test_alternative_cutoff_proof_retains_original_amount_and_edition(self):
        source = "a" * 64
        witness = {"source_sha256": source, "physical_page": 5, "locator": "PDF page 5, line 26",
                   "quote": "570 ppm MREO cut-off was applied."}
        proof = {"source_sha256": source, "amount": "570", "unit": "ppm", "analyte": "MREO",
                 "reported": "570 ppm MREO", "witnesses": [witness]}
        context = {"source_sha256": source, "research_flags": [CUTOFF_BASIS_NON_TREO],
                   "reported_cutoff_evidence": proof}
        self.assertEqual(_published_context(context, POLICY_V3), context)
        for edited in (None, {**proof, "analyte": "TREO"},
                       {**proof, "witnesses": [{**witness, "source_sha256": "b" * 64}]}):
            with self.subTest(edited=edited), self.assertRaises(WebPublicationError):
                _published_context({**context, "reported_cutoff_evidence": edited}, POLICY_V3)

    def test_original_publication_upper_bound_is_distinct_from_exact_estimate_date(self):
        source = "a" * 64
        date = "2026-11-27"
        proof = {
            "rule": "first-public-resource-statement-v1", "mode": "FIRST_PUBLICATION_UPPER_BOUND",
            "date": date, "source_sha256": source, "physical_page": 1,
            "locator": "PDF page 1, line 2", "quote": "The first Mineral Resource estimate.",
        }
        context = {"effective_date": None, "effective_date_upper_bound": date, "estimate_date_evidence": proof,
                   "source_sha256": source, "research_flags": [ESTIMATE_DATE_UPPER_BOUND]}
        published = _published_context(context, POLICY_V3)
        self.assertEqual(published, {key: value for key, value in context.items() if key != "effective_date"})
        self.assertEqual(_published_context(context, POLICY_V2), {"source_sha256": source})
        bound = {"metadata": {**published, "r1_resource_selection_policy_sha256": RESOURCE_POLICY_V3_SHA256}}
        self.assertTrue(same_estimate_date(bound, deepcopy(bound)))
        self.assertFalse(same_estimate_date(bound, {"effective_date": date}))
        self.assertFalse(same_estimate_date(bound, {"metadata": {"estimate_date_evidence": {**proof, "physical_page": 2}}}))
        rejected = (
            {**context, "effective_date": date},
            {**context, "estimate_date_evidence": {**proof, "source_sha256": "b" * 64}},
            {**context, "estimate_date_evidence": {**proof, "mode": "RETOLD"}},
            {**context, "estimate_date_evidence": None},
            {**context, "research_flags": []},
        )
        for invalid in rejected:
            with self.subTest(invalid=invalid), self.assertRaises(WebPublicationError):
                _published_context(invalid, POLICY_V3)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.build = self.root / "research-build"
        _minimal_build(self.build)
        self.out = self.root / "web-data"
        self.target = self.out / "releases" / RELEASE

    def _export(self, out=None, release=RELEASE):
        return export_web(profile=PROFILE, research_build=self.build, release_id=release, out=out or self.out)

    def test_public_dated_attributes_distinguish_study_release_from_completion(self):
        meta = {"attribute_role": "STUDY_RESULTS_RELEASED", "policy_sha256": DATED_STUDY_POLICY_SHA,
                "publication_date": "2019-02-07", "event_date_token": "7 February 2019"}
        scope = "Nolans Project"
        category = "development_stage_category"
        self.assertTrue(matches_public_attribute_role("DEVELOPMENT_STAGE", category, "已公布最終可行性研究結果", scope, meta))
        self.assertFalse(matches_public_attribute_role("DEVELOPMENT_STAGE", category, "已完成最終可行性研究", scope, meta))
        for override in ({"attribute_role": "PLANNED"}, {"policy_sha256": "a" * 64},
                         {"event_date_token": "8 February 2019"}, {"event_date_token": "Q1"}):
            self.assertFalse(matches_public_attribute_role("DEVELOPMENT_STAGE", category, "已公布最終可行性研究結果",
                                                           scope, meta | override))

    def test_candidate_projects_csv_null_states_and_rebuild_are_exact(self):
        manifest = self._export()
        self.assertEqual(manifest["release_status"], CANDIDATE)
        self.assertFalse((self.out / "latest.json").exists())
        self.assertFalse((self.out / "preview.json").exists())
        self.assertEqual(verify_web_release(self.target, expected_release_id=RELEASE), manifest)
        self.assertEqual((self.target / "census.csv").read_bytes(), (self.build / "census/census.csv").read_bytes())
        census = _read(self.target / "census.json")
        counts = _read(self.target / "coverage.json")
        self.assertEqual((len(census["projects"]), len(census["columns"]), counts["cells"]), (93, 51, 4743))
        self.assertEqual(census["projects"][0]["cells"][0]["value"], census["projects"][0]["id"])
        self.assertEqual(census["projects"][0]["cells"][1]["state"], "UNKNOWN")
        self.assertIsNone(census["projects"][0]["cells"][1]["value"])
        self.assertEqual(_read(self.target / "gis.geojson")["features"], [])
        self.assertTrue(all(panel["status"] == "INSUFFICIENT_COHORT" and not panel["point_rankings"]
                            for panel in _read(self.target / "mcda.json")["panels"]))
        self.assertEqual(self._export(), manifest)
        other = self.root / "another-run"
        self.assertEqual(self._export(other), manifest)
        self.assertEqual(_sha(self.target / "manifest.json"), _sha(other / "releases" / RELEASE / "manifest.json"))

    def test_optional_display_is_archived_candidate_only_and_matches_exact_csv(self):
        project_ids = tuple(project.project_id for project in load_registry(load_profile(PROFILE).registry_path).projects)
        columns = load_display_columns(ROOT / "config/research_profiles/census_display_columns_v2.json")
        record = DisplayFact(
            project_ids[0], "forecast_annual_rate_as_reported", "8,300 tpa (LOM)", "8,300", "tpa",
            "b" * 64, "c" * 64, "https://announcements.asx.com.au/forecast.pdf", "2026-10-20",
            "PDF page 8", "8,300 tonnes per annum", "life of mine", "example-2026", "FORECAST",
            {"source_kind": "pdf", "as_reported_at": "2026-10-20", "temporal_status": "ELIGIBLE"},
        )
        doc = display_document(release_id=RELEASE, columns=columns, project_ids=project_ids, facts=(record,))
        receipt_sha = _sha(self.build / "build_receipt.json")
        package = DisplayPackage(RELEASE, receipt_sha, (canonical_json(doc) + "\n").encode(), display_csv(doc), b"", {})
        with self.assertRaisesRegex(WebPublicationError, "exact archived candidate"):
            export_web(profile=PROFILE, research_build=self.build, release_id=RELEASE, out=self.out, display=package)

        receipt = _read(self.build / "build_receipt.json")
        archive = {"build_receipt_sha256": receipt_sha, "output_hashes": receipt["scientific_artifacts"],
                   "cutoff": receipt["research_cutoff"]}
        with patch("au_ree_v3.web_publication.load_release", return_value=archive):
            export_web(profile=PROFILE, research_build=self.build, release_id=RELEASE, out=self.out,
                       release_root=self.root / "archive", display=package)
        manifest = verify_web_release(self.target, expected_release_id=RELEASE)
        self.assertEqual(manifest["release_status"], CANDIDATE)
        self.assertEqual(_read(self.target / "census_display.json"), doc)
        self.assertEqual((self.target / "census.csv").read_bytes(), (self.build / "census/census.csv").read_bytes())

        _rewrite_with_pin(self.target, "census_display.json", lambda value: value["facts"][record.fact_id].update(
            data_role="OPERATING_ACTUAL"
        ))
        with self.assertRaisesRegex(WebPublicationError, "display fact"):
            verify_web_release(self.target)

    def test_diagnostics_require_archived_candidate_and_pinned_grid(self):
        project = load_registry(load_profile(PROFILE).registry_path).projects[0].project_id
        diagnostics = self.root / "diagnostics.json"
        diagnostics.write_text(json.dumps({"after_release": RELEASE, "cells": [{
            "project_id": project, "column_id": "developer", "final_reason": "NO_CENSUS_PROJECTION",
            "blocking_gate": "ORIGINAL", "blocking_reason": "SOURCE_NOT_ACQUIRED",
        }]}), encoding="utf-8")
        kw = dict(profile=PROFILE, research_build=self.build, release_id=RELEASE, out=self.out, diagnostics=diagnostics)
        with self.assertRaisesRegex(WebPublicationError, "archived candidate"):
            export_web(**kw)
        receipt = _read(self.build / "build_receipt.json")
        archive = {"build_receipt_sha256": _sha(self.build / "build_receipt.json"),
                   "output_hashes": receipt["scientific_artifacts"], "cutoff": receipt["research_cutoff"]}
        with patch("au_ree_v3.web_publication.load_release", return_value=archive):
            manifest = export_web(**kw, release_root=self.root / "archive")
        self.assertEqual(verify_web_release(self.target), manifest)
        name = "census_diagnostics.json"
        self.assertEqual(manifest["artifacts"][name]["sha256"], _sha(self.target / name))
        self.assertEqual(_read(self.target / name)["cells"][f"{project}:1"]["blocking_reason"], "SOURCE_NOT_ACQUIRED")
        _rewrite_with_pin(self.target, name, lambda value: value["cells"][f"{project}:1"].update(blocking_gate="EVIDENCE_UNBOUND"))
        with self.assertRaises(WebPublicationError):
            verify_web_release(self.target)

    def test_wrong_release_or_tampered_build_is_never_materialized(self):
        with self.assertRaisesRegex(WebPublicationError, "Release ID differs"):
            self._export(release="b" * 64)
        (self.build / "census/census.csv").write_bytes(b"wrong bytes")
        with self.assertRaisesRegex(WebPublicationError, "digest"):
            self._export()
        self.assertFalse(self.target.exists())

    def test_public_manifest_and_asset_faults_are_rejected(self):
        manifest = self._export()
        with self.assertRaisesRegex(WebPublicationError, "manifest digest"):
            verify_web_release(self.target, expected_manifest_sha256="1" * 64)
        target = self.target / "gis.geojson"
        target.unlink()
        with self.assertRaisesRegex(WebPublicationError, "missing"):
            verify_web_release(self.target)
        with self.assertRaisesRegex(WebPublicationError, "missing"):
            self._export()
        self.assertFalse(target.exists())
        self.assertEqual(manifest["release_id"], RELEASE)

    def test_rehashed_cross_release_cache_payload_still_fails(self):
        self._export()
        _rewrite_with_pin(self.target, "census.json", lambda value: value.update(release_id="b" * 64))
        with self.assertRaisesRegex(WebPublicationError, "mixes release identities"):
            verify_web_release(self.target)

    def test_rehashed_census_cannot_relabel_registry_evidence_as_selected_attribute(self):
        self._export()
        first_cell = _read(self.target / "census.json")["projects"][0]["cells"][0]

        def relabel(value):
            value["entries"][first_cell["lineage_id"]]["evidence_state"] = "VALIDATED_DESCRIPTIVE"

        _rewrite_with_pin(self.target, "census_evidence.json", relabel)
        with self.assertRaisesRegex(WebPublicationError, "selected source and descriptive role"):
            verify_web_release(self.target)

    def test_rehashed_composition_rejects_a_project_outside_the_grid(self):
        self._export()
        _rewrite_with_pin(self.target, "census.json", lambda value: value["selected_composition"].update(
            {"AU-" + "f" * 20: []},
        ))
        with self.assertRaisesRegex(WebPublicationError, "Composition view Project is outside the Census"):
            verify_web_release(self.target)

    def test_rehashed_private_evidence_and_fake_rank_are_rejected(self):
        self._export()
        original = (self.target / "census_evidence.json").read_bytes()
        original_manifest = (self.target / "manifest.json").read_bytes()

        def add_private(value):
            next(iter(value["entries"].values()))["private_receipt"] = "/tmp/protected.json"

        _rewrite_with_pin(self.target, "census_evidence.json", add_private)
        with self.assertRaisesRegex(WebPublicationError, "prohibited metadata"):
            verify_web_release(self.target)
        (self.target / "census_evidence.json").write_bytes(original)
        (self.target / "manifest.json").write_bytes(original_manifest)

        def add_rank(value):
            value["panels"][0]["point_rankings"] = {"invented": {}}

        _rewrite_with_pin(self.target, "mcda.json", add_rank)
        with self.assertRaisesRegex(WebPublicationError, "insufficient cohort"):
            verify_web_release(self.target)

    def test_malicious_links_and_private_fields_are_excluded_from_public_evidence(self):
        texts = ["<script>hello</script>", "23.4"]
        self.assertTrue(all(_public_value("專案名稱", value) for value in texts))
        self.assertFalse(_public_value("專案名稱", "=HYPERLINK()"))
        self.assertTrue(_public_value("緯度", "-23.4"))
        self.assertTrue(_public_value("TREO品位_pct", "0"))
        for value in ("javascript:alert(1)", "data:text/html,x", "https://user:secret@public.gov.au/report",
                      "https://127.0.0.1/report", "https://host.internal/report", "https://gov.au/file?token=secret",
                      "https://gov.au/file?file=%2Ftmp%2Fsecret"):
            self.assertFalse(_public_url(value), value)
        self.assertTrue(_public_url("https://www.wa.gov.au/file?inline"))
        self.assertEqual(_evidence({"reason": "HISTORICAL", "source_url": "javascript:alert(1)",
                                    "locator": "/tmp/proof", "internal_seal": "confidential"})["reason"], "HISTORICAL")
        self.assertNotIn("source_url", _evidence({"source_url": "javascript:alert(1)"}))
        self.assertNotIn("locator", _evidence({"locator": "/tmp/proof"}))

    def test_official_site_point_urls_keep_only_native_edition_queries(self):
        ga = ("https://services.ga.gov.au/gis/rest/services/AustralianCriticalMineralsOperatingMinesAndDeposits/"
              "MapServer/7/query?f=json&where=objectid+IN+%282193%2C2429%29&outFields=*&outSR=4283&returnGeometry=true")
        wa = ("https://services.slip.wa.gov.au/public/rest/services/SLIP_Public_Services/Industry_and_Mining/"
              "MapServer/0/query?f=json&where=site_code+IN+%28%27S0240148%27%29&outFields=*&outSR=7844&returnGeometry=true")
        for url in (ga, wa):
            with self.subTest(url=url):
                self.assertTrue(_public_url(url))
                self.assertEqual(_evidence({"source_url": url})["source_url"], url)
        for url in (
            ga.replace("services.ga.gov.au", "elsewhere.gov.au"),
            ga.replace("/7/query", "/8/query"),
            ga.replace("objectid+IN+%282193%2C2429%29", "1%3D1"),
            ga.replace("outSR=4283", "outSR=7844"),
            ga + "&returnGeometry=false",
            wa.replace("f=json", "f=html"),
            wa + "&token=private",
        ):
            with self.subTest(url=url):
                self.assertFalse(_public_url(url))

    def test_historical_government_snapshot_urls_require_the_exact_public_query(self):
        ga = ("https://services.ga.gov.au/gis/rest/services/AustralianCriticalMineralsOperatingMinesAndDeposits/"
              "MapServer/5/query?where=1%3D1&outFields=*&outSR=4283&returnGeometry=true&f=pjson")
        wa = (
            "https://public-services.slip.wa.gov.au/public/rest/services/SLIP_Public_Services/"
            "Industry_and_Mining_WFS/MapServer/0/query?f=json&where="
            "%28UPPER%28site_commo%29+LIKE+%27%25REE%25%27+OR+UPPER%28site_commo%29+LIKE+"
            "%27%25RARE+EARTH%25%27+OR+UPPER%28site_commo%29+LIKE+%27%25MONAZITE%25%27+OR+"
            "UPPER%28site_commo%29+LIKE+%27%25XENOTIME%25%27+OR+UPPER%28commodity%29+LIKE+"
            "%27%25REE%25%27+OR+UPPER%28commodity%29+LIKE+%27%25RARE+EARTH%25%27+OR+"
            "UPPER%28commodity%29+LIKE+%27%25MONAZITE%25%27+OR+UPPER%28commodity%29+LIKE+"
            "%27%25XENOTIME%25%27%29&outFields=%2A&returnGeometry=true&resultOffset=0&"
            "resultRecordCount=500&orderByFields=site_code"
        )
        for url in (ga, wa):
            with self.subTest(url=url):
                self.assertTrue(_public_value("資料來源URL", url))
                self.assertEqual(_evidence({"source_url": url})["source_url"], url)
                self.assertFalse(_public_url(url.replace("https:", "http:", 1)))
                self.assertFalse(_public_url(url + "&token=private"))
                self.assertFalse(_public_url(url + "#partial"))
        for url in (
            ga.replace("services.ga.gov.au", "elsewhere.gov.au"),
            ga.replace("/5/query", "/6/query"),
            ga.replace("where=1%3D1", "where=5%3D5"),
            ga.replace("f=pjson", "f=json"),
            ga + "&outSR=4283",
            wa.replace("Industry_and_Mining_WFS", "Other_WFS"),
            wa.replace("resultOffset=0", "resultOffset=500"),
            wa.replace("MONAZITE", "OTHER"),
        ):
            with self.subTest(url=url):
                self.assertFalse(_public_url(url))

    def test_registered_title_links_keep_only_the_read_only_native_queries(self):
        wa = "https://services.slip.wa.gov.au/public/rest/services/SLIP_Public_Services/Industry_and_Mining/MapServer/3/query"
        wa_query = {
            "where": "fmt_tenid IN ('E 15/1495','M 20/543')",
            "outFields": "fmt_tenid,tenid,tenstatus,holdercnt,holder1,holder2,holder3,holder4,holder5,holder6,holder7,holder8,holder9,"
                         "grantdate,startdate,enddate,extract_da",
            "returnGeometry": "false", "f": "json",
        }
        nsw = "https://public-gs.geoscience.nsw.gov.au/geoserver/ows"
        nsw_query = {
            "service": "WFS", "version": "2.0.0", "request": "GetFeature",
            "typeNames": "mining-and-exploration:titles_title_granted", "outputFormat": "application/json", "count": "20",
            "propertyName": "title,holder,grant_date,expiry_date,last_renewed,title_code,title_no",
            "CQL_FILTER": "title_no IN ('1724','5548')",
        }
        for endpoint, fields in ((wa, wa_query), (nsw, nsw_query)):
            with self.subTest(endpoint=endpoint):
                url = f"{endpoint}?{urlencode(fields)}"
                self.assertEqual(_evidence({"source_url": url})["source_url"], url)
                for bad in (endpoint, endpoint + "?id=123", url + "#preview", url + "&token=hidden", url + "&VERSION=2.0.0",
                            url.replace("https://", "https://example:secret@"), url.replace("https://", "http://")):
                    self.assertFalse(_public_url(bad), bad)
        for endpoint, fields in (
            (wa, {**wa_query, "where": "fmt_tenid IN ('E 15/1495') OR 1=1"}),
            (wa, {**wa_query, "returnGeometry": "true"}),
            (nsw, {**nsw_query, "CQL_FILTER": "title_no IN ('AB123')"}),
            (nsw, {**nsw_query, "typeNames": "mining-and-exploration:other"}),
        ):
            self.assertFalse(_public_url(f"{endpoint}?{urlencode(fields)}"))

    def test_reference_counts_do_not_inflate_metadata_or_formal_science(self):
        project = "AU-" + "a" * 20
        columns = [{"id": name, "column_id": name} for name in ("專案ID", "開發商", "有TREO資源估計")]
        origins = ("IDENTITY", "REGISTRY_SNAPSHOT", "EVIDENCE_REFERENCE")
        cells = [{"state": "PRESENT", "lineage_id": origin, "origin": origin} for origin in origins]
        evidence = {origin: {"reason": "SOURCE_BOUND"} for origin in origins}
        receipt = {"cell_states": {"PRESENT": 3}, "coverage": {"metadata": {"present": 2, "denominator": 2,
                                                                          "rate": "1.000000"}}}
        result = _coverage_view(columns, [{"id": project, "cells": cells}], evidence, receipt, {
            "comparable_project_criteria": 0, "verified_source_count": 1, "eligible_source_count": 1,
        }, {"project_criteria": {}, "panels": []})
        self.assertEqual((result["metadata_cells"], result["evidence_reference_cells"], result["formal_direct_cells"]),
                         (1, 1, 0))
        self.assertEqual(result["other_present_cells"], 0)

    def test_gis_only_projects_matching_site_points_and_never_tenement_centroids(self):
        project = "AU-" + "a" * 20
        columns = [{"id": "經度"}, {"id": "緯度"}]
        cells = [{"value": value, "state": "PRESENT", "origin": "FORMAL_DIRECT", "lineage_id": lineage}
                 for value, lineage in (("118.0", "x"), ("-27.0", "y"))]
        source = {"source_sha256": "c" * 64, "temporal_decision_id": "d" * 64, "temporal_status": "ELIGIBLE",
                  "locator": "Mapped marker 16", "geometry_role": "VERIFIED_DEPOSIT_POINT",
                  "scope_id": "deposit-scope", "crs": "OGC:CRS84"}
        project_data = [{"id": project, "cells": cells}]
        evidence = {"x": source, "y": deepcopy(source)}
        point, = _gis_view(columns, project_data, evidence)["features"]
        self.assertEqual(point["geometry"], {"type": "Point", "coordinates": [118.0, -27.0]})
        evidence["y"]["geometry_role"] = "TENEMENT_POLYGON_CENTROID"
        with self.assertRaisesRegex(WebPublicationError, "qualified site"):
            _gis_view(columns, project_data, evidence)
        cells[1]["state"] = "UNKNOWN"
        self.assertEqual(_gis_view(columns, project_data, evidence)["features"], [])


@unittest.skipUnless(os.environ.get("AU_REE_WEB_RESEARCH_BUILD"), "verified local research build not supplied")
class RealResearchWebTests(unittest.TestCase):
    def test_fixed_real_research_values_and_rankings_preserved(self):
        build = Path(os.environ["AU_REE_WEB_RESEARCH_BUILD"])
        profile = Path(os.environ.get("AU_REE_WEB_RESEARCH_PROFILE", PROFILE))
        settings = load_profile(profile)
        attribute_bindings = settings.attribute_bindings_path
        receipt = _read(build / "build_receipt.json")
        release_id = os.environ.get("AU_REE_WEB_RELEASE_ID", receipt["observation_release_id"])
        release_root = os.environ.get("AU_REE_WEB_RELEASE_ROOT")
        with TemporaryDirectory() as temporary:
            out = Path(temporary)
            manifest = export_web(profile=profile, research_build=build, release_id=release_id, out=out,
                                  release_root=Path(release_root) if release_root else None)
            target = out / "releases" / release_id
            self.assertEqual(verify_web_release(target, expected_release_id=release_id), manifest)
            self.assertEqual((target / "census.csv").read_bytes(), (build / "census/census.csv").read_bytes())
            coverage = _read(target / "coverage.json")
            scientific_cells = receipt["scientific_output_count"]
            derived = coverage["formal_derived_cells"]
            self.assertIn((scientific_cells, derived), {(12, 0), (16, 0), (18, 2), (19, 3)})
            self.assertEqual(coverage["formal_direct_cells"] + derived, scientific_cells)
            self.assertEqual(coverage["comparable_project_criteria"], 6)
            self.assertEqual((coverage["projects"], coverage["columns"], coverage["present_source_count"]), (93, 51, 144))
            real_results = _read(build / "decision/mcda_results.json")["panels"]
            projected = {panel["id"]: panel for panel in _read(target / "mcda.json")["panels"]}
            self.assertEqual(real_results.keys(), projected.keys())
            for key, panel in real_results.items():
                self.assertEqual(projected[key]["point_rankings"], panel["point_rankings"])
                self.assertEqual(projected[key]["leave_one_out"], panel["leave_one_out"])
            self.assertEqual(manifest["release_status"], CANDIDATE)
            self.assertIsNone(manifest["authorization_sha256"])
            census = _read(target / "census.json")
            evidence = _read(target / "census_evidence.json")["entries"]
            columns = {rule["id"]: index for index, rule in enumerate(census["columns"])}
            projects = {row["id"]: row["cells"] for row in census["projects"]}
            with (build / "census/cell_status.csv").open(encoding="utf-8", newline="") as stream:
                rows = tuple(csv.DictReader(stream))
            reference_rows = [row for row in rows if row["value_origin"] == "EVIDENCE_REFERENCE"]
            attributes = [row for row in rows if row.get("evidence_state") == "VALIDATED_DESCRIPTIVE"]
            attribute_counts = {None: 0, "census_attribute_bindings_v1.json": 5, "census_attribute_bindings_v2.json": 11}
            expected_attributes = attribute_counts[attribute_bindings.name if attribute_bindings else None]
            if settings.attribute_batches_path:
                expected_attributes += 16
            self.assertEqual(len(attributes), expected_attributes)
            for row in attributes:
                cell = projects[row["project_id"]][columns[row["column"]]]
                anchor = evidence[cell["lineage_id"]]
                self.assertEqual((cell["value"], anchor["source_sha256"]), (row["value"], row["source_sha256"]))
                self.assertEqual(anchor["evidence_state"], "VALIDATED_DESCRIPTIVE")
                self.assertIn(anchor["metadata"]["attribute_role"], {"CONFIRMED_DEPOSIT_TYPE", "COMPLETED"})
            if attribute_bindings and attribute_bindings.name == "census_attribute_bindings_v2.json":
                prospectus = "af0a8ff9a1b194a45f16dc56dd3b71c04c5f426f15dd23d0511de087f9ec8ac5"
                for project, page, token in (("AU-329908ab8d4c1d1d3e03", 46, "2021"),
                                             ("AU-fe65cb1bd28eacb7a67f", 47, "January 2024")):
                    cell = projects[project][columns["開發階段代碼"]]
                    anchor = evidence[cell["lineage_id"]]
                    self.assertEqual((cell["value"], anchor["source_sha256"], anchor["physical_page"]),
                                     ("DFS", prospectus, page))
                    self.assertEqual((anchor["metadata"]["publication_date"], anchor["metadata"]["event_date_token"]),
                                     ("2026-03", token))
            self.assertEqual(coverage["evidence_reference_cells"], len(reference_rows))
            self.assertEqual(coverage["other_present_cells"], 0)
            if reference_rows:
                self.assertEqual(len(reference_rows), 4)
                self.assertEqual(coverage["cell_states"]["PRESENT"], 1092 + receipt["scientific_output_count"] + len(attributes))
                self.assertEqual((coverage["identity_cells"], coverage["metadata_cells"]), (93, 995 + len(attributes)))
                for reference in reference_rows:
                    cell = projects[reference["project_id"]][columns["有TREO資源估計"]]
                    anchor = evidence[cell["lineage_id"]]
                    self.assertEqual((cell["value"], cell["origin"]), ("是", "EVIDENCE_REFERENCE"))
                    self.assertEqual(anchor["evidence_state"], "DESCRIPTIVE_ONLY")
                    self.assertEqual(anchor["source_sha256"], reference["source_sha256"])
                    self.assertEqual(anchor["input_observation_ids"], json.loads(reference["input_observation_ids"]))
                    self.assertEqual(len(anchor["input_observation_ids"]), 3)
            if receipt["scientific_output_count"] >= 16:
                self.check_scoped_resource_values(projects, columns, evidence, derived=bool(derived))
            self.assertEqual(_read(target / "gis.geojson")["features"], [])

    def check_scoped_resource_values(self, projects, columns, evidence, *, derived):
        oracle = _read(ROOT / "tests/fixtures/native_resource_v1/expected_census.json")
        for case in oracle["cases"]:
            cells = projects[case["project_id"]]
            contained = cells[columns["總TREO蘊藏量_kt"]]
            if derived:
                ore, grade = (cells[columns[value["column"]]] for value in case["values"])
                provenance = evidence[contained["lineage_id"]]
                point = Decimal(ore["value"]) * Decimal(grade["value"]) * 10
                self.assertEqual(Decimal(contained["value"]), point)
                self.assertEqual(contained["origin"], "FORMAL_DERIVED")
                self.assertIn("formula", provenance)
                self.assertEqual(provenance["input_observation_ids"], [
                    evidence[cell["lineage_id"]]["observation_id"] for cell in (ore, grade)
                ])
                low, high = map(Decimal, contained["precision"]["rounding_interval"])
                self.assertLess(low, point)
                self.assertGreater(high, point)
            else:
                self.assertIsNone(contained["value"])
            for expected in case["values"]:
                with self.subTest(project=case["project_id"], column=expected["column"]):
                    cell = cells[columns[expected["column"]]]
                    anchor = evidence[cell["lineage_id"]]
                    self.assertEqual(Decimal(cell["value"]), Decimal(expected["census_value"]))
                    self.assertEqual(cell["origin"], "FORMAL_SELECTION")
                    self.assertEqual(anchor["physical_page"], case["physical_page"])
                    self.assertEqual(anchor["source_sha256"], case["source_sha256"])
                    self.assertEqual((anchor["raw_value"], anchor["raw_unit"]),
                                     (expected["raw_token"], expected["raw_unit"]))
                    self.assertEqual(list(map(Decimal, cell["precision"]["rounding_interval"])),
                                     list(map(Decimal, expected["raw_rounding_interval"])))
