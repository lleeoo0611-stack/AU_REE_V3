from collections import namedtuple
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_binding_decisions import assess_rule_drafts
from au_ree_v3.census_binding_loop import build_decision_queue
from au_ree_v3.census_evidence_locations import resource_attempts_from_text
from au_ree_v3.census_field_binding import resolve_binding
from au_ree_v3.census_resource_review import _page_mentions
from au_ree_v3.census_government_requery import _matched_point, _statement_sites, acquire_requeries, requery_options
from au_ree_v3.positioned_table_text import word_rails
from au_ree_v3.sources import ContentStore, HttpResult


D1 = "2026-12-01"
CAPTURE = "2026-12-12T03:45:00+08:00"
HASH = "a" * 64
GA_URL = ("https://services.ga.gov.au/gis/rest/services/AustralianCriticalMineralsOperatingMinesAndDeposits/"
          "MapServer/7/query?where=1%3D1&outFields=*&outSR=4283&returnGeometry=true&f=pjson")


class CensusRequeryTests(unittest.TestCase):
    @patch("au_ree_v3.census_government_requery.transform_site_to_wgs84", return_value=(145., -22.))
    def test_site_alias_needs_resource_heading_state_and_unambiguous_scope(self, transform):
        project = SimpleNamespace(name="Two Rocks Rare Earths and Heavy Minerals Project", state="昆士蘭州")
        proof = dict(sha256=HASH, page=8, metadata=dict(scope_witness="Mineral Resource Statement – Two Rocks",
                     scope_locator="PDF page 8, line 1", temporal_decision_id="attested"))
        anchor = dict(value=proof["metadata"]["scope_witness"], evidence=proof)
        c = {"mre_scope":{"entries":[anchor]}}
        registry = {"p":project}
        site = _statement_sites(registry, {"p":c})["p"]
        attrs = dict(objectid=42, projectname="Two Rocks", state="QLD", status="Mineral deposit", commodities="REE")
        def point(**changes):
            feature = dict(attributes=attrs | changes, geometry={"x":145, "y":-22})
            return _matched_point(project, "GA", feature, site)
        self.assertEqual(point()[-1]["statement_site"]["sha256"], HASH)
        self.assertIsNone(point(projectname="Two Rocks South"))
        self.assertIsNone(point(state="WA"))
        self.assertIsNone(point(commodities="Cobalt"))
        self.assertIsNone(point(status="Prospect"))
        transform.assert_called_once_with(145, -22, "EPSG:4283")
        self.assertFalse(_statement_sites({"p":project, "q":project}, {"p":c}))
        narrow = SimpleNamespace(name=project.name+" — Eastern resource scope", state=project.state)
        self.assertFalse(_statement_sites({"p":narrow}, {"p":c}))
        for change in (dict(value="Other resource", statement_id="verified"), dict(badges=["OCR_UNCHECKED"]),
                       dict(evidence=dict(proof, page=None)), dict(evidence=dict(proof, metadata={}))):
            with self.subTest(change=change):
                self.assertFalse(_statement_sites(registry, {"p":{"mre_scope":{"entries":[anchor | change]}}}))

    def test_arcgis_requery_walks_last_page_and_pins_each_reply(self):
        routes = []

        def fetch(url, method, timeout, max_bytes, *, allow_redirects):
            routes.append(url)
            self.assertEqual(method, "GET")
            self.assertFalse(allow_redirects)
            if "returnCountOnly=true" in url:
                payload = {"count": 2}
            else:
                second = "resultOffset=1" in url
                payload = {"features": [{"attributes": {"objectid": 1 + second, "projectname": "Unrelated"}}],
                           "spatialReference": {"wkid": 4283}, "geometryType": "esriGeometryPoint",
                           "exceededTransferLimit": not second}
            return HttpResult("FETCHED", url, CAPTURE, 200, "application/json", json.dumps(payload).encode())

        with TemporaryDirectory() as tmp:
            store = ContentStore(Path(tmp))
            missing = [{"urls": [GA_URL], "sha256": HASH, "cells": [["p1", "coordinates"]]}]
            receipt, digest = acquire_requeries(missing, D1, store, fetch)
            layer, = receipt["layers"]
            self.assertEqual((layer["availability_basis"], layer["feature_count"], layer["acquired_at"]),
                             ("GOV_LAYER_REQUERY", 2, CAPTURE))
            self.assertEqual(routes[0], GA_URL)
            self.assertIn("resultOffset=1", routes[-1])
            self.assertNotEqual(*layer["page_sha256s"])
            with patch("au_ree_v3.census_government_requery.index_scope_aliases", return_value=("Target",)):
                options, _, recovered = requery_options(digest, store, missing, {"projects": [{"project_id": "p1", "cells": {}}]},
                                                        {"p1": SimpleNamespace(name="Target Project")}, D1)
            self.assertEqual((options, recovered), ({}, {HASH}))

    def test_resource_definitions_never_return_an_oxide_candidate(self):
        lines = "Wudinna Mineral Resource Estimate\nTREO - Total Rare Earth oxides (La2O3 + CeO2)\nTREO-Ce = CeO2\n"
        sightings = list(resource_attempts_from_text({"sha256": HASH}, 1, lines, "ocr"))
        self.assertFalse(any(field.startswith("el_") for field, _ in sightings))

    def test_positioned_words_keep_both_jorc_header_tiers_on_the_same_x_rails(self):
        words = [(280, 21, 300, 29, "TREO"), (280, 31, 295, 39, "ppm"), (280, 41, 298, 49, "402"),
                 (15, 41, 55, 49, "Inferred"), (170, 41, 194, 49, "90.23"), (339, 41, 366, 49, "36,274")]
        lines, _ = word_rails(words, text=lambda word: word[4], box=lambda word: word[:4])
        self.assertEqual(lines[0].index("TREO"), lines[1].index("ppm"))
        self.assertEqual(lines[0].index("TREO"), lines[2].index("402"))
        self.assertLess(lines[2].index("90.23"), lines[2].index("402"))

    def test_named_study_result_is_assigned_only_to_the_correct_project(self):
        project = namedtuple("Project", ("project_id", "name", "aliases"))
        target = project("p", "Target Project", ())
        other = project("q", "Different Project", ())
        # Explicit registered ownership disambiguates phrases that otherwise are gazette headings.
        registry = {"p": target, "q": other}
        edition = {"project_ids": ["p", "q"]}
        quote = "Different Project Scoping Study Results"
        bound, reason = resolve_binding("latest_study", quote, quote, target, edition, D1, registry=registry, is_title=True)
        self.assertIsNone(bound)
        self.assertEqual(reason, "PROJECT_SCOPE_UNBOUND")
        bound, reason = resolve_binding("latest_study", quote, quote, other, edition, D1, registry=registry, is_title=True)
        self.assertEqual((bound["value"], reason), ("Scoping", ""))
        heading = "Updated Definitive Feasibility Study Results"
        near = heading + " Different Project Stage 1 comprises open pit mining."
        skipped, cause = resolve_binding("development_stage", heading, near, target, edition, D1, registry=registry, is_title=True)
        self.assertIsNone(skipped)
        self.assertEqual(cause, "PROJECT_SCOPE_UNBOUND")
        quoted = "A final product composition of MREC is used for 75% payability."
        self.assertIsNone(resolve_binding("product", quoted, quoted, target, edition, D1, registry=registry)[0])
        quoted = "There are slight differences between the mining inventory evaluated through this DFS published Ore Reserve."
        self.assertIsNone(resolve_binding("development_stage", quoted, quoted, target, edition, D1, registry=registry)[0])
        quote = "The Project produced a final product of mixed rare earth carbonate."
        self.assertIsNone(resolve_binding("product", quote, quote, target, edition, D1,
                                          registry=registry, cover="Different Project results")[0])

    def test_jorc_checklist_and_graphite_estimate_cannot_establish_ree_mre(self):
        project = namedtuple("Project", ("project_id", "name", "aliases"))("p", "Target REE Project", ())
        doc = ("JORC Code, 2012 Edition – Table 1\n"
               "A JORC 2012 Global Mineral Resource of 8.55 million tonnes at 9.0% Total Graphitic Carbon\n")
        hits = list(_page_mentions({"sha256": HASH}, 1, doc, "text_layer", project, {"p": project}))
        self.assertEqual([x["role"] for x in hits], ["NOT_A_VALUE", "OTHER_COMMODITY"])


    def test_dry_run_of_exact_day_precedence_never_selects_without_approval(self):
        rows = [{"published_at": D1, "candidate_value": "DFS"}, {"published_at_upper_bound": D1, "candidate_value": "PFS"}]
        rows = [{**row, "entry": True, "clause": True, "page": 1, "sha256": HASH,
                 "quote": "original", "locator": "PDF page 1", "temporal_check": {"status": "ELIGIBLE"}} for row in rows]
        key = "p", "latest_study"
        states = {key: {"state": "UNRESOLVED"}}
        assess_rule_drafts(states, {key: {"binding_attempts": rows}})
        self.assertEqual(states[key]["state"], "NEEDS_RESEARCHER_DECISION")
        queue, = build_decision_queue([states[key]])
        self.assertEqual(queue["unlock_count"], 1)
        self.assertFalse(queue["changes_approved_rule"])
