from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_binding_absence import NegativeSourceSurvey, settle_proven_absence
from au_ree_v3.census_binding_loop import (
    ablation, audit_result, audit_sample, build_decision_queue, diagnostic_sample, final_binding_report, prioritize_bindings, terminal_summary,
    validate_terminal,
)
from au_ree_v3.census_binding_resources import (
    BlankPageOCR, inferred_proof, normalized_cerium_panel, oxide_crosscheck, paired_oxide_grade_sums, published_magnet_residual,
    reported_ndpr_group,
)
from au_ree_v3.census_binding_run import _choose, missing_originals
from au_ree_v3.census_binding_ocr import attach_ocr_previews, labelled_ocr_options, positioned_ocr_candidates
from au_ree_v3.census_field_binding import coordinate_table_pair, descriptive_value, local_project_context, newest_binding, reported_coordinate_pair, resolve_binding
from au_ree_v3.census_public_disclosures import frozen_asx_publication
from au_ree_v3.contracts.round_summary import _binding_loop_violations, binding_audit_can_merge
from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.documents import OCRRuntime, PDFDocument
from au_ree_v3.region_ocr import OCRWord
from au_ree_v3.census_ocr_worklist import prefetch_image_pages
from au_ree_v3.researcher_resource_rules import INFERRED_ONLY, date_receipt, publication_bound
from au_ree_v3.resource_table_binding import layout_line_spans
from au_ree_v3.sources import IntegrityError


SHA = "4" * 64
ORIGINAL = {"sha256": SHA, "page": 6, "locator": "PDF page 6, line 9", "quote": "Global Inferred Mineral Resource",
            "rule_id": INFERRED_ONLY}


class CensusBindingTests(unittest.TestCase):
    def test_exact_capture_is_an_upper_bound_without_inventing_a_publication_day(self):
        proof = TemporalEvidence(SHA, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28", "fixed capture", SHA)
        clock = evaluate_temporal(source_sha256=SHA, cutoff="2026-12-01", observation_role="DOCUMENT",
                                  acquired_at="2026-11-27T22:00:00+00:00", evidence=(proof,))
        selection = publication_bound(clock, "2026-12-01")
        self.assertIsNone(selection["published_at"])
        self.assertEqual(selection["published_at_upper_bound"], "2026-11-28")
        result, reason = date_receipt(selection | {"metadata": {"temporal_decision_id": clock.decision_id}},
                                      {}, [], "2026-12-01")
        self.assertEqual((result["value"], result["publication_date"], reason), ("NOT_DISCLOSED", None, ""))
        self.assertEqual(result["published_at_upper_bound"], "2026-11-28")
        self.assertEqual(publication_bound(clock, "2026-11-27"), {})

    def test_ocr_queue_accounts_for_success_and_unreadable_without_a_cap(self):
        ocr = SimpleNamespace(records={(SHA, 1): {"status": "READ"}}, remaining=None,
                              recognize=lambda digest, page: {"status": "OCR_UNREADABLE" if page == 3 else "READ"})
        result = prefetch_image_pages({SHA: (1, 2, 3)}, ocr)
        self.assertEqual(result, {"candidate_pages": 3, "read": 2, "unreadable": 1, "not_run": 0,
                                  "newly_attempted": 2, "reused": 1})

    def test_labelled_ocr_option_has_no_formal_lineage_and_requires_crop_measurement(self):
        proof = {**ORIGINAL, "ocr_confidence": "39.5", "crop_sha256": SHA}
        candidate = {"value": "-30.07, 120.01", "unit": "degrees", "scope": "Target", "evidence": proof}
        option, = labelled_ocr_options("coordinates", [candidate], {}, [])
        item = option["entry"]
        self.assertEqual((item["evidence_grade"], item["badges"]), ("OCR_UNCHECKED", ["OCR_UNCHECKED"]))
        self.assertNotIn("formal_key", item)
        self.assertFalse(labelled_ocr_options("coordinates", [candidate], {}, [{"blocking_reason": "VALUE_CONFLICT"}]))
        self.assertFalse(labelled_ocr_options("coordinates", [candidate | {"evidence": ORIGINAL}], {}, []))
        self.assertFalse(labelled_ocr_options("inf_treo_grade", [candidate], {"mre_scope": {"entries": []}}, []))

    def test_product_rate_bullet_needs_same_project_production_table(self):
        project = SimpleNamespace(project_id="owner", name="Target Project", aliases=())
        quote = "• REO: approximately 5 tpa."
        shape = "Production rate 3.6 to 4.0 million tonnes per annum (Mtpa) mine, producing: " + quote
        with patch("au_ree_v3.census_field_binding.index_scope_aliases", return_value=("Target",)):
            value, _ = resolve_binding("forecast_annual_output", quote, shape, project, {"project_ids": ["owner"]},
                                       "2026-11-28", cover="Scoping Report Target Project")
            self.assertEqual((value["value"], value["raw_value"], value["basis"]), ("approximately 5", "5", "REO"))
            self.assertFalse(resolve_binding("forecast_annual_output", quote, quote, project, {"project_ids": ["owner"]},
                                             "2026-11-28", cover="Scoping Report Target Project")[0])

    def test_frozen_official_path_checks_edition_and_cutoff(self):
        capture = "3" * 64
        edition = {"url": "https://announcements.asx.com.au/asxpdf/20260324/pdf/test.pdf",
                   "kind": "pdf", "sha256": SHA, "receipt_sha256": capture, "acquired_at": "2026-12-02T00:00:00+00:00",
                   "reacquired_at": None, "publication_date": None}
        edition["final_url"] = edition["url"]
        receipt = json.dumps({"requested_url": edition["url"], "final_url": edition["url"]}).encode()
        store = SimpleNamespace(read=lambda digest: receipt)
        proof = TemporalEvidence(SHA, "ARCHIVED_PUBLIC_CAPTURE", "2026-12-02", "exact", capture)
        with patch("au_ree_v3.census_public_disclosures.validate_edition_proofs", return_value=(proof,)):
            decision, publisher = frozen_asx_publication(edition, store, None, "2026-12-01")
            self.assertEqual((decision.status, publisher.public_on), ("ELIGIBLE", "2026-03-24"))
            self.assertEqual(frozen_asx_publication(edition, store, None, "2026-03-23")[0].status, "INELIGIBLE")
            self.assertIsNone(frozen_asx_publication({**edition, "same_url_predecessor_sha256": "5" * 64},
                                                    store, None, "2026-12-01"))

    def test_registered_single_project_description_needs_no_name_in_quote_or_cover(self):
        project = SimpleNamespace(project_id="owner", name="Target", aliases=())
        with patch("au_ree_v3.census_field_binding.index_scope_aliases", return_value=("Target",)):
            quote = "The Company targets first production expected in 2028."
            bound, reason = resolve_binding("planned_start", quote, quote, project, {"project_ids": ["owner"]}, "2026-03-24")
            self.assertEqual((bound["value"], bound["binding_basis"], reason), ("2028", "SOURCE_REGISTERED_TO_PROJECT", ""))
            self.assertEqual(resolve_binding("planned_start", quote, quote, project,
                                             {"project_ids": ["owner", "other"]}, "2026-03-24")[0]["value"], "2028")
            other = "Peer Project first production expected in 2028."
            self.assertFalse(resolve_binding("planned_start", other, other, project, {"project_ids": ["owner"]}, "2026-03-24")[0])
            lithium = "Finniss lithium deposit, which is under construction and production expected in late-2022."
            self.assertFalse(resolve_binding("planned_start", lithium, lithium, project, {"project_ids": ["owner"]}, "2026-03-24")[0])
            sample = "Bulk MREC and MREH Production: Precipitation to produce >1 kg"
            self.assertFalse(resolve_binding("product", sample, sample, project, {"project_ids": ["owner"]}, "2026-03-24")[0])

    def test_coordinate_columns_use_the_same_row_and_the_printed_axis_order(self):
        project = SimpleNamespace(project_id="owner", name="Target", aliases=())
        with patch("au_ree_v3.census_field_binding.index_scope_aliases", return_value=("Target",)):
            self.assertIsNone(coordinate_table_pair(["Site   Longitude   Latitude", "Target   120.01", "Peer   -30.07"], project))
            value = coordinate_table_pair(["Site   Longitude   Latitude", "Target   120.01   -30.07"], project)
            self.assertEqual(value["coordinates"], ["-30.07", "120.01"])
            self.assertIn("Target", value["table_row"])

    def test_image_only_value_remains_a_candidate_with_word_evidence(self):
        project = SimpleNamespace(project_id="owner", name="Target", aliases=())
        edition = {"project_ids": ["owner"], "sha256": SHA, "url": "https://example.org/original.pdf"}
        tokens = "Target Project coordinates latitude -30.07 longitude 120.01".split()
        words = tuple(OCRWord(token, "81.5", False, (1, 1, 1, idx),
                              (idx * 48.0, 20, idx * 48.0 + len(token) * 4, 30), (0, 0, 1, 1))
                      for idx, token in enumerate(tokens, 1))
        result = SimpleNamespace(physical_page=8, words=words, image_sha256=SHA, engine_fingerprint=SHA,
                                 policy_sha256=SHA, point_coordinate_space="PAGE_DISPLAY_POINTS",
                                 runtime=OCRRuntime("tesseract", "renderer", SHA, "eng", 200, 6))
        with patch("au_ree_v3.census_field_binding.index_scope_aliases", return_value=("Target",)):
            (_, candidate), = positioned_ocr_candidates(result, edition, "2026-03-24", project, {"coordinates"})
        self.assertEqual((candidate["status"], candidate["evidence"]["page"]), ("OCR_UNCHECKED", 8))
        self.assertIn("81.5", candidate["evidence"]["confidence"])
        cell = {"status": "NEEDS_VERIFICATION", "entries": []}
        board = {"projects": [{"project_id": "owner", "cells": {"coordinates": cell}}]}
        attach_ocr_previews(board, {("owner", "coordinates"): {"ocr_candidates": [candidate], "binding_attempts": []}}, {})
        self.assertEqual((cell["status"], cell["entries"], cell["ocr_candidate"]), ("NEEDS_VERIFICATION", [], candidate))

    def test_empty_terminal_sample_still_has_a_seeded_diagnostic_cohort(self):
        cells = [{"project_id": "target", "column_id": "deposit_type", "state": "UNRESOLVED"}]
        attempts = {("target", "deposit_type"): {"binding_attempts": [
            {"sha256": SHA, "page": 6, "read_method": ["ocr"], "blocking_reason": "PUBLICATION_DATE_UNBOUND"},
        ]}}
        self.assertEqual(audit_sample(cells, 329), [])
        samples = diagnostic_sample(cells, attempts, 329)
        self.assertEqual(samples["publication"], [("target", "deposit_type")])
        self.assertEqual(samples["ocr"], samples["publication"])

    def test_datum_alone_and_single_drill_collar_are_not_a_project_pair(self):
        self.assertIsNone(reported_coordinate_pair("MGA Zone 50, Datum GDA94"))
        self.assertIsNone(reported_coordinate_pair("Collar Easting 533214 Northing 6521394, MGA Zone 50 GDA94"))
        with patch("au_ree_v3.census_field_binding.transform_site_to_wgs84", return_value=(
                Decimal("117.34953"), Decimal("-31.44168"))) as command:
            point = reported_coordinate_pair("Easting 533214 Northing 6521394, MGA Zone 50 Datum GDA94")
        self.assertEqual(point["coordinates"], ["-31.44168", "117.34953"])
        command.assert_called_once_with("533214", "6521394", "EPSG:28350")

    def test_expected_commissioning_does_not_establish_stage(self):
        self.assertIsNone(descriptive_value("development_stage", "construction, with commissioning expected in Q4"))
        self.assertEqual(descriptive_value("planned_start", "first production expected in 2028")["value"], "2028")

    def test_registered_cover_does_not_attribute_another_projects_study(self):
        project = SimpleNamespace(project_id="owner", name="Target", aliases=())
        edition = {"project_ids": ["owner"]}
        with patch("au_ree_v3.census_field_binding.index_scope_aliases", return_value=("Target",)):
            self.assertTrue(local_project_context("The PFS was published today.", "Results", "Target Project", project, edition))
            self.assertFalse(local_project_context("The Caldeira Project published a DFS.", "Target", "Target Project",
                                                   project, edition))

    def test_latest_same_day_values_must_agree(self):
        options = [{**ORIGINAL, "value": "PFS", "published_at": "2025-12-01"},
                   {**ORIGINAL, "value": "DFS", "published_at": "2025-12-01"}]
        self.assertEqual(newest_binding(options), (None, "VALUE_CONFLICT"))
        options[0] = {**options[0], "published_at": "2025-11-30"}
        self.assertEqual(newest_binding(options)[0]["value"], "DFS")

    def test_disclosed_inferred_scope_terminalizes_only_unoccupied_mi_fields(self):
        item = {"evidence": ORIGINAL, "category": "INFERRED_ONLY"}
        cells = {field: {"entries": []} for field in ("mi_ore_mt", "mi_treo_grade", "mi_treo_kt")}
        cells.update({field: {"entries": [item]} for field in ("mre_scope", "inf_ore_mt", "inf_treo_grade", "inf_treo_kt")})
        witness = SimpleNamespace(witness=lambda sha, page, quote: sha == SHA and page == 6)
        proof = inferred_proof({"cells": cells}, witness)
        self.assertTrue(validate_terminal("NOT_APPLICABLE", proof))
        _, outcomes = ablation({("mount-ridley", "mi_treo_kt"): [{**proof, "proof": proof, "blocking_reason": ""}]}, _choose)
        self.assertEqual(outcomes["scenarios"]["B0"]["written"], 0)
        self.assertEqual(outcomes["by_rule"][INFERRED_ONLY]["independent_non_present"], 1)
        cells["mi_ore_mt"] = {"entries": [item]}
        self.assertIsNone(inferred_proof({"cells": cells}, witness))

    def test_native_inferred_caption_can_supply_the_unbound_scope_category(self):
        caption = "Table 1: Example Inferred Mineral Resource Estimate"
        native = SimpleNamespace(pages=[caption + "\nTotal Inferred 25 Mt 1,850 ppm"])
        release = {"sha256": SHA, "page": 1, "locator": "PDF page 1, line 1", "quote": caption}
        selected = {"category": "INFERRED_ONLY", "statement_id": "current-mre", "evidence": release}
        cells = {field: {"entries": []} for field in ("mi_ore_mt", "mi_treo_grade", "mi_treo_kt")}
        cells.update({field: {"entries": [selected]} for field in ("inf_ore_mt", "inf_treo_grade", "inf_treo_kt")})
        cells["mre_scope"] = {"entries": [{**selected, "category": ""}]}
        survey = SimpleNamespace(document=lambda sha: native, witness=lambda sha, page, quote: quote in native.pages[0])
        proof = inferred_proof({"cells": cells}, survey)
        self.assertEqual(proof["linked_selection"]["statement_id"], "current-mre")
        native.pages[0] += "\n" * 20 + "Measured 4 Mt"
        self.assertIsNone(inferred_proof({"cells": cells}, survey))

    def test_oxide_panel_uses_reported_decimal_precision(self):
        grades = "168.7 34.9 20.0 13.3 38.4 7.2 128.0 2.6 154.7 37.4 36.2 5.9 2.9 222.6 16.2".split()
        panel = [(value, ORIGINAL, {"raw_value": value, "raw_unit": "ppm"}) for value in grades]
        self.assertEqual(oxide_crosscheck(panel, "889")["status"], "PASS")
        self.assertEqual(oxide_crosscheck(panel, "1000")["status"], "FAIL")
        self.assertEqual(oxide_crosscheck(panel[:-1], "889")["status"], "BLOCKED")

    def test_oxide_sum_requires_shared_resource_scope_and_printed_magnet_grade(self):
        title = "Example Rare Earth Mineral Resources"
        context = "Mineralised material in regolith. Cut-off on TREO-CeO2."
        document = SimpleNamespace(pages=[f"{title} 30/9/2023\n{context}", f"{title}\n{context}"])
        quote = "All Inferred 400.0 158.9 870.3 241.5"
        grade = {"material": "WHOLE_ORE", "statement_id": "estimate", "category": "INFERRED_ONLY", "raw_unit": "ppm",
                 "raw_value": "870.3", "statement_date": "2023-09-30", "scope": "All REO",
                 "evidence": {"sha256": SHA, "page": 1, "quote": quote,
                              "metadata": {"cutoff_grade": "400.0", "cutoff_unit": "ppm", "cutoff_analyte": "TREO-CeO2"}}}
        panel_proof = {"sha256": SHA, "page": 2, "quote": "All Inferred 400.0 870.3 43.4 170.5 23.3 4.3",
                       "metadata": {"cutoff": {"amount": "400.0", "unit": "ppm", "analyte": "TREO-CeO2"}}}
        values = {"Nd2O3": "170.5", "Pr6O11": "43.4", "Dy2O3": "23.3", "Tb4O7": "4.3"}
        magnet = {**grade, "raw_value": "241.5", "evidence": {
            **grade["evidence"], "metadata": {"group_definition": {"members": list(values), "quote": "Sum of four oxides"}}
        }}
        panel = {"el_" + species.lower(): (value, panel_proof, {
            "raw_value": value, "raw_unit": "ppm", "category": "INFERRED_ONLY"}
        ) for species, value in values.items()}
        control = {"status": "PASS"}
        reduced = {field: value for field, value, _, _ in paired_oxide_grade_sums(document, panel, grade, magnet, control)}
        self.assertEqual(reduced, {"ndpr": "213.9", "hree_dytb": "27.6"})
        self.assertEqual(list(paired_oxide_grade_sums(document, panel, grade, {**magnet, "raw_value": "233"}, control)), [])
        document.pages[1] = f"{title} 30/9/2024\n{context}"
        self.assertEqual(list(paired_oxide_grade_sums(document, panel, grade, magnet, control)), [])

    def test_magnet_residual_requires_native_formula_and_reported_share(self):
        quote = "570 (reported) 205 702 671 2,058"
        page = quote + "\nMREO (Nd2O3 + Pr6O11 + Tb4O7 + Dy2O3) is ~96% NdPr."
        doc = SimpleNamespace(pages=[page])
        witness = SimpleNamespace(document=lambda sha: doc, witness=lambda sha, pd, text: text in page)
        origin = {"sha256": SHA, "page": 1, "quote": quote}
        grade = {"category": "INFERRED_ONLY", "material": "WHOLE_ORE", "raw_unit": "ppm", "raw_value": "2,058",
                 "scope": "Example", "statement_date": "2025-07-01", "statement_id": "estimate", "evidence": origin}
        magnet = {**grade, "raw_value": "702", "basis": "PrNdDyTb_REO", "evidence": {**origin, "metadata": {
            "group_definition": {"quote": "MREO (Nd2O3 + Pr6O11 + Tb4O7 + Dy2O3)", "members": [
                "Nd2O3", "Pr6O11", "Tb4O7", "Dy2O3"]}
        }}}
        ndpr = {**grade, "raw_value": "671", "basis": "Nd2O3+Pr6O11", "evidence": {**origin, "metadata": {
            "group_definition": {"quote": "Nd2O3 + Pr6O11", "page": 1}
        }}}
        amount, proof, _ = published_magnet_residual(grade, magnet, ndpr, witness)
        self.assertEqual((amount, proof["metadata"]["rounding_interval"]), ("31", ["30.0", "32.0"]))
        self.assertIsNone(published_magnet_residual(grade, magnet, {**ndpr, "statement_id": "other"}, witness))
        self.assertIsNone(published_magnet_residual(grade, magnet, {**ndpr, "raw_value": "670"}, witness))
        doc.pages[0] = page.replace("96%", "86%")
        self.assertIsNone(published_magnet_residual(grade, magnet, ndpr, witness))

    def test_same_magnet_row_can_reconstruct_ndpr_with_independent_total(self):
        quote = "Totals 89 844 221 147 37 5.2 31"
        native = {"sha256": SHA, "page": 1, "quote": quote, "metadata": {}}
        shared = {"statement_id": "mre", "scope": "Combined resource", "category": "TOTAL", "material": "WHOLE_ORE",
                  "raw_unit": "ppm", "statement_date": "2025-05-01", "origin": "AS_REPORTED_RESOURCE", "evidence": native}
        values = {"Nd2O3": "147", "Pr6O11": "37", "Dy2O3": "31", "Tb4O7": "5.2"}
        cells = {"el_" + name.lower(): {"entries": [{**shared, "basis": name, "raw_value": value}]}
                 for name,value in values.items()}
        magnet = {**shared, "basis": "PrNdDyTb_REO", "raw_value": "221"}
        survey = SimpleNamespace(document=lambda sha: None,
                                 witness=lambda sha, page, raw: (sha, page, raw) == (SHA, 1, quote))
        amount, proof, _ = reported_ndpr_group(cells, magnet, survey)
        self.assertEqual((amount, proof["metadata"]["rounding_interval"]), ("184", ["183.0", "185.0"]))
        self.assertIsNone(reported_ndpr_group(cells, {**magnet, "raw_value": "250"}, survey))
        cells["el_nd2o3"]["entries"][0]["statement_id"] = "another estimate"
        self.assertIsNone(reported_ndpr_group(cells, magnet, survey))

    def test_cerium_conversion_requires_dry_basis_for_the_same_resource_blocks(self):
        lines = ("              Ce2O3", "              ppm", "Block 1       146.2", "Block 2       177.9", "Total         168.7")
        anchors = {label: layout_line_spans(lines[num - 1], 1, num)[-1].to_dict()
                   for label, num in (("header", 1), ("unit", 2), ("value", 5))}
        control = {"sha256": SHA, "page": 1, "classification": "INFERRED_ONLY", "scope": "Global estimate",
                   "value_check": {"status": "PASS"}, "original_anchors": [{"species": "Ce2O3", **anchors}]}
        grade = {"category": "INFERRED_ONLY", "statement_id": "estimate", "statement_date": "2025-05-01",
                 "evidence": {"sha256": SHA}}
        project = {"cells": {"inf_treo_grade": {"entries": [grade]}}}
        appendix = ("Section 3 Estimation and Reporting of Mineral Resources\n"
                    "Resource dimensions of Blocks 1 and 2\n"
                    "Tonnages and grades were estimated on a dry in situ basis.")
        def review(note):
            doc = PDFDocument(SHA, ("\n".join(lines), note), "fixture")
            return normalized_cerium_panel(project, control, SimpleNamespace(document=lambda sha: doc))
        result = review(appendix)
        self.assertEqual((result[0], result[2]["raw_value"], result[2]["basis"]), ("176.9", "168.7", "CeO2"))
        self.assertIsNone(review(appendix.replace("Blocks 1 and 2", "Blocks 3 and 4")))

    def test_terminal_evidence_cannot_be_inferred_from_one_method(self):
        evidence = {"documents": [{"methods": ["text_layer"], "all_pages_read": True, "attempt_result": "NOT_IN_SOURCE"}],
                    "keywords_sha256": SHA, "attempts": [{"status": "NO_MATCH"}]}
        self.assertFalse(validate_terminal("NOT_IN_SOURCES", evidence))
        evidence["documents"][0]["methods"].append("ocr")
        self.assertTrue(validate_terminal("NOT_IN_SOURCES", evidence))
        self.assertFalse(validate_terminal("NEEDS_RESEARCHER_DECISION", {
            **ORIGINAL, "candidate_value": "42", "draft": {"proposal": "Allow a new classification", "unlocks": [("p", "column")]}
        }))
        self.assertEqual(build_decision_queue([]), [])

    def test_absence_requires_all_registered_editions_and_pages(self):
        paths = {SHA: True, "missing": False}
        store = SimpleNamespace(path=lambda sha: SimpleNamespace(is_file=lambda: paths[sha]))
        original = SimpleNamespace(cas=store, document=lambda sha: SimpleNamespace(pages=("Regional conditions.", "Release.")))
        settings = {"families": {"coordinates": ["latitude"], "tenements": ["licence"], "descriptive": ["deposit"]}}
        reads = {1: "Regional conditions.", 2: "Release."}
        ocr = SimpleNamespace(remaining=2, records={}, read=lambda sha, page: reads[page])
        survey = NegativeSourceSurvey(original, ocr, settings, {}, SHA)
        candidates = {"project": {"coordinates": {}, "tenements": {}}}
        trial = {"source_reviews": {"project": {SHA: {}}}}
        scopes = {"project": [{"sha256": "missing"}]}
        self.assertEqual(survey.complete(candidates, trial, scopes), {})
        scopes["project"].clear()
        self.assertEqual(set(survey.complete(candidates, trial, scopes)["project"]), {"coordinates", "tenements"})
        reads[2] = "Registered under E70/6146."
        self.assertNotIn("tenements", survey.complete(candidates, trial, scopes)["project"])
        reads[2] = ""
        self.assertEqual(survey.complete(candidates, trial, scopes), {})

    def test_coordinate_reference_metadata_can_be_excluded_but_not_a_position(self):
        settings = {"families": {"coordinates": ["GDA94", "MGA Zone"], "tenements": ["licence"],
                                 "descriptive": ["deposit"]}}
        survey = NegativeSourceSurvey(None, None, settings, {}, SHA)
        readings = {SHA: ["Specification of the grid system used: GDA94 / MGA Zone 50."]}
        proof, = survey.exclusions("coordinates", readings, "ocr")
        self.assertEqual((proof["exclusion"], proof["page"], proof["read_method"]), ("NOT_A_VALUE", 1, "ocr"))
        key = ("project", "coordinates")
        marks = {key: {"had_located_candidate": True, "binding_attempts": [proof]}}
        states = {key: {"state": "UNRESOLVED"}}
        negatives = {"project": {"coordinates": {"attempts": [proof]}}}
        settle_proven_absence(states, marks, negatives)
        self.assertEqual(states[key]["state"], "NOT_IN_SOURCES")
        marks[key]["binding_attempts"][0] = {**proof, "clause": {"coordinates": ["-30", "120"]}}
        states[key]["state"] = "UNRESOLVED"
        settle_proven_absence(states, marks, negatives)
        self.assertEqual(states[key]["state"], "UNRESOLVED")
        readings[SHA].append("553001 6535000")
        self.assertIsNone(survey.exclusions("coordinates", readings, "ocr"))
        readings[SHA] = ["GDA94 / MGA Zone 50\nFigure 1: project location map"]
        self.assertIsNone(survey.exclusions("coordinates", readings, "ocr"))

    def test_seeded_audit_and_total_terminal_grid(self):
        rows = [{"project_id": f"p{p}", "column_id": f"f{f}", "state": "NOT_IN_SOURCES" if f == 1 else "UNRESOLVED",
                 "changed": f == 1} for p in range(93) for f in range(45)]
        sample = audit_sample(rows, 20261210)
        self.assertEqual(len(sample), 10)
        self.assertEqual(sample, audit_sample(list(reversed(rows)), 20261210))
        outcome = audit_result(sample, [{"status": "CHECKED"}] * 9 + [{"status": "MISSED_COMPATIBLE_VALUE"}], 20261210)
        self.assertEqual(outcome["status"], "FAIL")
        self.assertEqual(terminal_summary(rows)["total"], 4185)
        self.assertNotEqual(list(_binding_loop_violations({})), [])

    def test_nonempty_alternate_audit_must_finish_and_meet_the_miss_threshold(self):
        audit = {"status": "PASS", "sample_size": 20, "completed": 20, "missed": 1, "miss_rate": .05}
        self.assertTrue(binding_audit_can_merge(audit))
        self.assertFalse(binding_audit_can_merge({**audit, "completed": 19}))
        self.assertFalse(binding_audit_can_merge({**audit, "missed": 2, "miss_rate": .10}))
        self.assertFalse(binding_audit_can_merge({**audit, "status": "NOT_RUN"}))
        self.assertTrue(binding_audit_can_merge(audit_result([], [], 20261210)))

    def test_summary_cannot_claim_closure_with_unresolved_cells(self):
        grid = [{"column_id": f"column-{i}", "state": "UNRESOLVED"} for i in range(45) for _ in range(93)]
        audit = audit_result([], [], 20261210)
        document = {"terminal_states": terminal_summary(grid), "decision_queue": [], "audit": audit, "final_audit": audit,
                    "progress_numeric_present": 0, "numeric_history": [0, 0],
                    "stop_check": {"all_cells_settled": False, "last_two_rounds_zero_numeric": True,
                                   "last_audit_at_most_five_percent": False, "final_audit_at_most_five_percent": False}}
        self.assertEqual(list(_binding_loop_violations(document)), [])
        document["stop_check"]["all_cells_settled"] = True
        self.assertIn("Binding stopping conditions must agree with measured terminal, audit and numeric outcomes.",
                      list(_binding_loop_violations(document)))

    def test_final_report_requires_successful_closeout_and_lists_missing_sources(self):
        report = {"stop_check": {"all_cells_settled": False, "last_two_rounds_zero_numeric": True,
                                 "last_audit_at_most_five_percent": True, "final_audit_at_most_five_percent": True},
                  "terminal_states": terminal_summary([]), "decision_queue": [],
                  "final_audit": {"seed": 20261210, "completed": 10, "missed": 0, "missed_cells": []}}
        missing = [{"sha256": SHA, "affected_cells": 3, "urls": ["https://example.com/report.pdf"]}]
        self.assertIsNone(final_binding_report(report, missing))
        report["stop_check"]["all_cells_settled"] = True
        closeout = final_binding_report(report, missing).decode()
        self.assertIn(SHA, closeout)
        self.assertIn("3 affected cells", closeout)
        self.assertIn("10 checked, 0 missed", closeout)

    def test_unchanged_zero_groups_are_skipped_until_dependency_changes(self):
        row = {"column_id": "coordinates", "blocking_reason": "EVIDENCE_UNBOUND", "cells_with_cas_originals": 39}
        prior = {("coordinates", "EVIDENCE_UNBOUND"): {"cas_sha256": "a", "policy_sha256": "b", "locations": 0, "writes": 0}}
        self.assertEqual(prioritize_bindings([row], prior, cas_sha="a", policy_sha="b"), [])
        self.assertEqual(prioritize_bindings([row], prior, cas_sha="a", policy_sha="c"), [row])

    def test_missing_inventory_keeps_skipped_cells_and_excludes_recovered_bytes(self):
        active, skipped, resolved = (("project", "tonnage"), ("project", "grade"), ("other-project", "grade"))
        found = "8" * 64
        attempts = {"lost": {"sha256": SHA, "attempt_result": "SOURCE_NOT_ACQUIRED"},
                    "recovered": {"sha256": found, "attempt_result": "SOURCE_NOT_ACQUIRED"}}
        full = {active: {"attempts": ["lost"]}, skipped: {"attempts": ["lost", "recovered"]},
                resolved: {"attempts": ["lost"]}}
        states = {active: {"state": "UNRESOLVED"}, skipped: {"state": "UNRESOLVED"}, resolved: {"state": "PRESENT"}}
        def read(sha):
            if sha == found:
                return b"verified source"
            raise FileNotFoundError(sha)
        store = SimpleNamespace(read=read)
        survey = SimpleNamespace(cas=store, editions={SHA: [{"url": "https://example.com/original.pdf"}]})
        receipt, = missing_originals(full, attempts, survey, states)
        self.assertEqual(receipt["sha256"], SHA)
        self.assertEqual(receipt["cells"], [skipped, active])
        self.assertEqual(receipt["affected_cells"], 2)
        self.assertEqual(missing_originals(full, attempts, survey)[0]["affected_cells"], 3)
        with patch.object(store, "read", side_effect=IntegrityError("SHA-256 differs")):
            self.assertEqual({item["sha256"] for item in missing_originals(full, attempts, survey, states)}, {SHA, found})

    def test_ocr_checkpoint_keeps_unreadable_pages_without_spending_the_budget_again(self):
        old = [{"sha256": SHA, "page": 3, "status": "OCR_UNREADABLE"}]
        ocr = BlankPageOCR(None, Path("eng.traineddata"), 1, old)
        self.assertEqual(ocr.read(SHA, 3), "")
        self.assertEqual(ocr.remaining, 1)
        self.assertEqual(ocr.records[SHA, 3]["status"], "OCR_UNREADABLE")


if __name__ == "__main__":
    unittest.main()
