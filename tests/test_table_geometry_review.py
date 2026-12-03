from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.documents import DocumentCache, DocumentError
from au_ree_v3.registry import load_registry
from au_ree_v3.resource_statement_binding import reviewed_cited_cutoff_resource
from au_ree_v3.table_geometry_review import (
    SCHEMA, _matching_cell, _matching_row, _review_cases, additional_geometry_reviews, geometry_resource_reviews,
)

CONFIG = Path(__file__).resolve().parents[1] / "config/research_profiles"
TOWER_SHA = "0ae98cfd93d554b8d948267a50f9c821761fee97c5a230440055c06029fc9d63"
REDLINGS_SHA = "1417f7495f8101992bd14719c42975d83eaba067b83dda56aa93187e030c9d43"
KOPPAMURRA_SHA = "7595d024b25438cd5795635cb43f5f87717b9b5ac9a935eff7d1d3c07562fd01"
SANDY_MITCHELL_SHA = "4ed22ad39457baf2ec0904d2199ec8f59199f2b1cd39535c232a74fdd6b2ca79"


class GeometryReviewTest(TestCase):
    def test_selects_an_exact_source_row_and_rejects_repeated_labels(self):
        case = {"caption": "Table 2 – Main Mineral Resource", "row_label": "Total"}
        row = SimpleNamespace(table_kind="MINERAL_RESOURCE", caption_bbox=(0, 0, 1, 1), **case)
        unrelated = SimpleNamespace(table_kind="NON_RESOURCE", caption_bbox=(0, 0, 1, 1), **case)
        self.assertIs(_matching_row((row, unrelated), case), row)
        with self.assertRaisesRegex(ValueError, "uniquely"):
            _matching_row((row, row), case)

    def test_quantity_requires_an_independent_header_and_printed_unit(self):
        expected = {"role": "grade", "header": "TREO", "unit": "ppm"}
        target = SimpleNamespace(**expected, text="1,200", header_bbox=(0, 0, 2, 2), unit_bbox=(1, 1, 3, 3), unit_text="ppm")
        wrong_header = SimpleNamespace(**{**vars(target), "header": "TREO−CeO₂"})
        joined_values = SimpleNamespace(**{**vars(target), "text": "1,200 120"})
        self.assertIs(_matching_cell(SimpleNamespace(cells=(target, wrong_header, joined_values)), expected), target)
        with self.assertRaisesRegex(ValueError, "uniquely"):
            _matching_cell(SimpleNamespace(cells=(wrong_header,)), expected)

    @patch("au_ree_v3.table_geometry_review.version", return_value="1.26.6")
    def test_unqualified_capture_cannot_enter_the_display_path(self, _):
        spec = {"schema": SCHEMA, "source_manifest_sha256": "manifest", "method": "pymupdf", "runtime": "1.26.6",
                "cases": [{"project_id": "AU-1", "capture_sha256": "capture", "physical_page": 2,
                           "cells": [{"role": "ore_mt"}]}]}
        edition = {"sha256": "original", "kind": "pdf", "project_ids": ["AU-1"],
                   "temporal_decision": {"status": "CANDIDATE"}}
        with self.assertRaisesRegex(ValueError, "verified Project"):
            _review_cases(spec, {"capture": edition}, {"AU-1": object()}, "manifest")
        spec["cases"][0]["retain_alternate_edition"] = "true"
        with self.assertRaisesRegex(ValueError, "explicit boolean"):
            _review_cases(spec, {"capture": edition}, {"AU-1": object()}, "manifest")

    def test_retains_only_opted_in_distinct_editions_without_replacing_an_overlay(self):
        original = {"project_id": "AU-1", "source_sha256": "a" * 64,
                    "context": {"census_column_id": "ore_mt", "display_value": "40 Mt"}}
        alternative = {**original, "source_sha256": "b" * 64,
                       "context": {**original["context"], "display_value": "205 Mt",
                                   "alternate_edition_review": "YES", "reported_cutoff": "570 ppm MREO"}}
        same_edition = {**alternative, "source_sha256": original["source_sha256"]}
        competing = {**alternative, "context": {**alternative["context"], "alternate_edition_review": "NO"}}
        fallback = {**competing, "context": {"census_column_id": "treo_grade_pct"}}

        retained = tuple(additional_geometry_reviews([original], [alternative, same_edition, competing, fallback]))
        self.assertEqual(retained, (
            {**alternative, "context": {"reviewed_census_column_id": "ore_mt", "display_value": "205 Mt",
                                        "alternate_edition_review": "YES", "reported_cutoff": "570 ppm MREO"}},
            fallback,
        ))
        self.assertEqual(original["context"]["display_value"], "40 Mt")
        self.assertEqual(alternative["context"]["census_column_id"], "ore_mt")

    @skipUnless(os.environ.get("AU_REE_GEOMETRY_TOWER_PDF"), "exact Mt Clere Tower PDF required")
    def test_tower_quantities_replay_as_display_candidates_with_the_printed_cutoff(self):
        spec = json.loads((CONFIG / "resource_table_geometry_review_v1.json").read_bytes())
        case, = spec["cases"]
        capture = case["capture_sha256"]
        edition = {
            "receipt_sha256": capture, "edition_id": "tower-fixture", "sha256": TOWER_SHA,
            "kind": "pdf", "project_ids": [case["project_id"]], "publication_date": None,
            "url": "https://announcements.asx.com.au/asxpdf/20230808/pdf/05sf46x92l83s0.pdf",
            "temporal_decision": {"status": "ELIGIBLE", "earliest_proven_public_date": "2026-11-28", "decision_id": "fixture"},
        }
        original = Path(os.environ["AU_REE_GEOMETRY_TOWER_PDF"]).read_bytes()
        registry = load_registry(CONFIG / "project_registry_2026-11-28.json")
        reviews = geometry_resource_reviews(
            spec, editions={capture: edition}, registry=registry, manifest_sha=spec["source_manifest_sha256"],
            content=SimpleNamespace(read=lambda _: original), cache=DocumentCache(), archived=(),
        )
        self.assertEqual({row["context"]["census_column_id"]: row["context"]["display_value"] for row in reviews},
                         {"ore_mt": "101 Mt", "treo_grade_pct": "840 ppm"})
        self.assertTrue(all(row["context"]["reported_cutoff"] == "300 ppm TREO-CeO2"
                            and row["scope"] == "Tower Mineral Resource Summary"
                            and row["state"] == "CANDIDATE" and "bbox" in row["locator"] for row in reviews))

    @skipUnless(os.environ.get("AU_REE_POSITIONED_REVIEW_ASSETS"), "exact Redlings and Koppamurra PDFs required")
    def test_replays_cited_tables_and_an_exact_header_without_promoting_either(self):
        spec = json.loads((CONFIG / "resource_table_geometry_review_v2.json").read_bytes())
        spec["cases"] = []
        editions = {}
        for case, sha in zip(spec["positioned_cases"], (REDLINGS_SHA, KOPPAMURRA_SHA), strict=True):
            capture = case["capture_sha256"]
            editions[capture] = {
                "receipt_sha256": capture, "sha256": sha, "kind": "pdf", "project_ids": [case["project_id"]],
                "publication_date": None, "url": "https://example.test/issuer.pdf",
                "temporal_decision": {"status": "ELIGIBLE", "earliest_proven_public_date": "2026-11-28", "decision_id": capture},
            }
        assets = Path(os.environ["AU_REE_POSITIONED_REVIEW_ASSETS"])
        registry = load_registry(CONFIG / "project_registry_2026-11-28.json")
        def read(spec):
            return geometry_resource_reviews(
                spec, editions=editions, registry=registry, manifest_sha=spec["source_manifest_sha256"],
                content=SimpleNamespace(read=lambda sha: (assets / sha).read_bytes()), cache=DocumentCache(), archived=(),
            )

        reviews = read(spec)
        result = {(row["source_sha256"], row["context"]["census_column_id"]): row["context"]["display_value"] for row in reviews}
        self.assertEqual(result, {(REDLINGS_SHA, "ore_mt"): "11 Mt", (REDLINGS_SHA, "treo_grade_pct"): "1130 ppm",
                                  (REDLINGS_SHA, "contained_treo_kt"): "12,430 t", (KOPPAMURRA_SHA, "ore_mt"): "243 Mt"})
        self.assertTrue(all(row["state"] == "CANDIDATE" for row in reviews))
        self.assertTrue(all(row["context"]["reported_cutoff"] == "800 ppm TREO"
                            for row in reviews if row["source_sha256"] == REDLINGS_SHA))
        wrong = deepcopy(spec)
        wrong["positioned_cases"][0]["cells"][0]["row_label"] = "700"
        with self.assertRaisesRegex(ValueError, "row label differs"):
            read(wrong)

    @skipUnless(os.environ.get("AU_REE_POSITIONED_REVIEW_ASSETS"), "exact Redlings PDF required")
    def test_cited_cutoff_companion_inventory_requires_independent_original_witnesses(self):
        spec = json.loads((CONFIG / "resource_bindings_v10.json").read_bytes())
        binding, = [row for row in spec["bindings"] if row.get("cited_cutoff_tables")]
        raw = (Path(os.environ["AU_REE_POSITIONED_REVIEW_ASSETS"]) / REDLINGS_SHA).read_bytes()
        pages = DocumentCache().pdf(raw, REDLINGS_SHA, 18).pages
        statement, = reviewed_cited_cutoff_resource(pages, binding, "2025-01-22")
        self.assertEqual(statement.category, "INFERRED_ONLY")
        self.assertEqual((statement.effective_date, statement.effective_date_upper_bound), (None, "2025-01-22"))
        self.assertEqual((statement.cutoff, statement.cutoff_unit, statement.cutoff_analyte), ("800", "ppm", "TREO"))
        self.assertEqual([(cell.variable, cell.token, cell.page, cell.raw_unit) for cell in statement.measurements], [
            ("ore_mt", "11", 2, "Mt"), ("grade", "1130", 2, "ppm"), ("contained_treo_kt", "12,430", 3, "t"),
        ])
        proofs = [cell.evidence_context["native_table_binding"] for cell in statement.measurements]
        self.assertEqual(len({row["linked_statement"]["link_sha256"] for row in proofs}), 1)
        self.assertEqual(set(proofs[0]["linked_statement"]["treo_components"]), set(TOTAL_REO_15))
        self.assertEqual(len({cell.column for cell in statement.measurements}), 3)

        for bad, expected in (
            ({**binding, "scope_name": "Unrelated Mineral Resource"}, "SCOPE_CATEGORY_OR_BASIS_UNBOUND"),
            ({**binding, "cutoff": {**binding["cutoff"], "value": "1000"}}, "SCOPE_CATEGORY_OR_BASIS_UNBOUND"),
        ):
            with self.subTest(expected=expected, scope=bad["scope_name"], threshold=bad["cutoff"]["value"]):
                with self.assertRaisesRegex(DocumentError, expected):
                    reviewed_cited_cutoff_resource(pages, bad, "2025-01-22")
        for page, old, changed, expected in (
            (3, "12,430", "12,432", "DECLARED_AMOUNTS_DISAGREE"),
            (2, "Pr6O11", "Pr2O3 ", "TABLE_HEADER_CHANGED"),
            (13, "JORC Code explanation", "Unrelated material", "JORC_ANNEX_UNBOUND"),
        ):
            with self.subTest(page=page, text=old):
                mutated = list(pages)
                self.assertIn(old, mutated[page - 1])
                mutated[page - 1] = mutated[page - 1].replace(old, changed, 1)
                with self.assertRaisesRegex(DocumentError, expected):
                    reviewed_cited_cutoff_resource(tuple(mutated), binding, "2025-01-22")

    @skipUnless(os.environ.get("AU_REE_POSITIONED_REVIEW_ASSETS"), "exact Sandy Mitchell PDF required")
    def test_named_mineral_resource_tonnage_retains_reported_cutoff_in_display(self):
        spec = json.loads((CONFIG / "resource_table_geometry_review_v8.json").read_bytes())
        spec["cases"] = []
        project = "AU-3eb7131e4daea18a60a0"
        case, = [row for row in spec["positioned_cases"] if row["project_id"] == project]
        spec["positioned_cases"] = [case]
        capture = case["capture_sha256"]
        original = (Path(os.environ["AU_REE_POSITIONED_REVIEW_ASSETS"]) / SANDY_MITCHELL_SHA).read_bytes()
        edition = {
            "receipt_sha256": capture, "edition_id": "sandy-mitchell-fixture", "sha256": SANDY_MITCHELL_SHA,
            "kind": "pdf", "project_ids": [project], "publication_date": None,
            "url": "https://announcements.asx.com.au/asxpdf/20260930/pdf/074ptqy2vylmy7.pdf",
            "temporal_decision": {"status": "ELIGIBLE", "earliest_proven_public_date": "2026-11-28", "decision_id": capture},
        }
        registry = load_registry(CONFIG / "project_registry_2026-11-28.json")
        def read():
            return tuple(geometry_resource_reviews(
                spec, editions={capture: edition}, registry=registry, manifest_sha=spec["source_manifest_sha256"],
                content=SimpleNamespace(read=lambda _: original), cache=DocumentCache(), archived=(),
            ))

        row, = read()
        self.assertEqual((row["state"], row["context"]["display_value"], row["context"]["reported_cutoff"]),
                         ("CANDIDATE", "379.4 Mt", "1,957ppm MzEq"))
        self.assertEqual(row["context"]["census_column_id"], "ore_mt")
        case["named_table_cutoff"] = {"value": "1957", "unit": "ppm", "analyte": "TREO", "reported": "1,957ppm TREO"}
        with self.assertRaisesRegex(ValueError, "cutoff differs"):
            read()


class ReviewedLayoutDisplayTest(TestCase):
    def setUp(self):
        from au_ree_v3.documents import PDFDocument

        self.project = SimpleNamespace(project_id="AU-1", name="Example Rare Earth Project")
        self.edition = {"sha256": "a" * 64, "kind": "pdf", "project_ids": ["AU-1"], "receipt_sha256": "b" * 64,
                        "url": "https://example.com/report.pdf", "edition_id": "edition",
                        "temporal_decision": {"status": "ELIGIBLE", "decision_id": "c" * 64}}
        self.caption = "Example Mineral Resource Estimate"
        page = "\n".join((self.caption, f"{'JORC':16}{'Tonnes':12}{'TREO':12}{'HM':12}",
                          f"{'Category':16}{'Mt':12}{'ppm':12}{'%':12}", f"{'Total':16}{'50':12}{'200':12}{'3.4':12}"))
        self.cache = SimpleNamespace(pdf=lambda *_: PDFDocument(self.edition["sha256"], (page,), "text-layout"))
        self.case = {"capture_sha256": "b" * 64, "project_id": "AU-1", "page": 1, "scope_name": "Example",
                     "scope_quotes": [self.caption], "row_line": 4, "row_quote": "Total 50 200 3.4",
                     "material": "WHOLE_ORE",
                     "columns": [{"use": "CORE", "rail": [17, 24], "headers": [[2, "Tonnes"], [3, "Mt"]]},
                                 {"use": "CORE", "rail": [29, 36], "headers": [[2, "TREO"], [3, "ppm"]]},
                                 {"use": "ANNEX", "rail": [41, 48], "headers": [[2, "HM"], [3, "%"]]}]}

    def replay(self, *cases):
        from au_ree_v3.resource_display_layout import reviewed_layout_records

        return reviewed_layout_records(cases, editions={"b" * 64: self.edition}, projects={"AU-1": self.project},
                                       content=SimpleNamespace(read=lambda _: b"PDF"), cache=self.cache)

    def test_independent_columns_replay_without_an_estimate_date_or_formal_selection(self):
        records = self.replay(self.case)
        self.assertEqual([(row["variable"], row["value_anchor"]["text"], row["native_unit"]) for row in records],
                         [("ore_mt", "50", "Mt"), ("grade", "200", "ppm"), ("other_reported_quantity", "3.4", "%")])
        self.assertEqual(records[0]["value_anchor"]["locator"], "PDF page 1, line 4, columns 17-18")

    def test_changed_row_wrong_role_and_pre_cutoff_capture_fail(self):
        for mutation, phrase in (
            ({"row_quote": "Total 51 200 3.4"}, "differs from the frozen PDF"),
            ({"columns": [{**self.case["columns"][2], "use": "CORE"}]}, "same quantity and basis"),
            ({"material": "FINE_FRACTION"}, "matching whole-ore"),
            ({"scope_name": "Different", "scope_quotes": ["JORC"]}, "Mineral Resource statement"),
        ):
            with self.subTest(mutation=mutation):
                with self.assertRaisesRegex(ValueError, phrase):
                    self.replay({**self.case, **mutation})
        self.edition["temporal_decision"]["status"] = "INELIGIBLE"
        with self.assertRaisesRegex(ValueError, "eligible Project"):
            self.replay(self.case)

    def test_two_readings_cannot_silently_compete_for_a_core_slot(self):
        with self.assertRaisesRegex(ValueError, "repeats an original value"):
            self.replay(self.case, self.case)

    def test_reviewed_table_rebinds_only_its_original_stacked_inferred_row(self):
        from au_ree_v3.documents import PDFDocument
        from au_ree_v3.resource_display_layout import reviewed_stacked_inferred_record

        def row(label, amount, grade, other):
            return f"{label:16}{amount:>6}{'':6}{grade:>6}{'':6}{other:>6}"

        panel = [self.caption, row("", "Tonnes", "TREO", "HM"), row("", "(000)", "ppm", "%"),
                 "Measured", row("", "20,000", "220", "3.3"), "Resource",
                 "For personal use only", "Indicated", row("", "25,000", "215", "3.5"), "Resource",
                 "Inferred", row("", "5,000", "300", "3.2"), "Resource",
                 row("Total", "50,000", "200", "3.4")]
        case = {**self.case, "row_line": 14, "row_quote": "Total 50,000 200 3.4", "columns": [
            {"use": "CORE", "rail": [17, 22], "headers": [[2, "Tonnes"], [3, "(000)"]]},
            {"use": "CORE", "rail": [29, 34], "headers": [[2, "TREO"], [3, "ppm"]]},
        ]}

        def document(lines):
            return PDFDocument(self.edition["sha256"], ("\n".join(lines),), "text-layout")

        self.cache = SimpleNamespace(pdf=lambda *_: document(panel))
        records = self.replay(case)
        values = [reviewed_stacked_inferred_record(document(panel), record) for record in records]
        self.assertEqual([(item["variable"], item["native_unit"], item["value_anchor"]["text"]) for item in values],
                         [("ore_mt", "kt", "5,000"), ("grade", "ppm", "300")])
        self.assertEqual(values[0]["row_anchor"]["locator"], "PDF page 1, lines 11-13")
        self.assertEqual(values[0]["inferred_band"]["reviewed_total_row"]["text"], case["row_quote"])
        for position, replacement in ((12, "Reserve"), (10, "Exploration Target"),
                                      (11, row("", "5,000", "", "300")), (8, "As at 30 June 2025")):
            with self.subTest(replacement=replacement):
                changed = [*panel]
                changed[position] = replacement
                self.assertIsNone(reviewed_stacked_inferred_record(document(changed), records[0]))

    def test_public_planning_attachment_is_limited_to_its_document_route(self):
        from au_ree_v3.web_publication import _public_url

        source = "https://majorprojects.planningportal.nsw.gov.au/prweb/PRRestService/mp/01/getContent"
        query = "?AttachRef=PDA-39468490%2120220420T012349.556+GMT"
        self.assertTrue(_public_url(source + query))
        for changed in (source + "/private" + query, source + query + "&id=123", source + "?AttachRef=private",
                        source.replace("majorprojects", "different") + query):
            with self.subTest(changed=changed):
                self.assertFalse(_public_url(changed))
