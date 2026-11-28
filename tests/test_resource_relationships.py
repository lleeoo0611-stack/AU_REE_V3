from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless

from au_ree_v3.documents import DocumentCache
from au_ree_v3.native_table_discovery import discover_page_rows
from au_ree_v3.resource_relationships import ResourceStatementReview, _companion_qualifier
from au_ree_v3.resource_statement_qualifiers import bind_statement_qualifiers


_KOPPAMURRA = "7595d024b25438cd5795635cb43f5f87717b9b5ac9a935eff7d1d3c07562fd01"
_CIRCLE_VALLEY = "259ebe012c6b6e2048ca2f50f5b47e4c91d9a56e520c97f6deee554d069a54ad"
_WOLVERINE = "e29ab1305c8edb5bd1074806d5cf31c323c82cfd68c5c5b2e9b545137f09ccb0"
_RULES = Path(__file__).resolve().parents[1] / "config/research_profiles/resource_statement_review_v1.json"
_ASSET_DIRECTORY = os.environ.get("AU_REE_POSITIONED_REVIEW_ASSETS")


@skipUnless(_ASSET_DIRECTORY, "exact resource statement PDFs required")
class ExactResourceRelationshipTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cache = DocumentCache()
        assets = Path(_ASSET_DIRECTORY)
        cls.koppamurra = cache.pdf((assets / _KOPPAMURRA).read_bytes(), _KOPPAMURRA, last_page=28)
        cls.circle_valley = cache.pdf((assets / _CIRCLE_VALLEY).read_bytes(), _CIRCLE_VALLEY, last_page=2)
        cls.wolverine = cache.pdf((assets / _WOLVERINE).read_bytes(), _WOLVERINE, last_page=6)
        cls.spec = json.loads(_RULES.read_bytes())

    def _row(self, document, page, table, first_value):
        rows = [row for row in discover_page_rows(document, page=page)
                if row.cells[0].caption[0].text.startswith(table) and row.cells[0].value.text == first_value]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def _qualifiers(self, document, row):
        page = row.physical_page
        return bind_statement_qualifiers(
            document, row.cells[0].caption, physical_page=page, row_line=row.row_line,
            row_text=document.locate(page, line=row.row_line).text,
        )["roles"]

    def test_companion_replays_matching_quantities_and_cites_original_cutoff(self):
        review = ResourceStatementReview(self.spec, self.spec["source_manifest_sha256"])
        link, = review.companions.values()
        row = self._row(self.koppamurra, 8, "Table 2:", "243")
        evidence = _companion_qualifier(self.koppamurra, row, link)
        self.assertEqual(evidence["status"], "BOUND")
        self.assertEqual(evidence["value"], {"kind": "GRADE", "amount": "325", "unit": "ppm",
                                             "analyte": "TREO-CeO2", "operator": ">"})
        secondary = self._row(self.koppamurra, 28, "Table 3", "243")
        self.assertTrue(self.koppamurra.locate(28, line=secondary.row_line).text.strip().startswith("Grand Total"))
        self.assertEqual(evidence["via"]["primary_row"], row.row_locator)
        self.assertEqual(evidence["via"]["secondary_row"], secondary.row_locator)
        self.assertTrue(all(proof["source_sha256"] == _KOPPAMURRA and proof["physical_page"] == 28
                            for proof in evidence["witnesses"]))

    def test_direct_cutoff_and_effective_day_are_read_from_their_own_table(self):
        circle_row = self._row(self.circle_valley, 2, "Table 1", "98")
        circle = self._qualifiers(self.circle_valley, circle_row)
        self.assertEqual(circle["CUTOFF"]["value"], {"kind": "GRADE", "amount": "430", "unit": "ppm",
                                                     "analyte": "TREO-CeO2", "operator": ">"})
        self.assertEqual(circle["ESTIMATE_EFFECTIVE_DATE"]["status"], "UNBOUND")
        self.assertEqual(circle["REPORTING_STANDARD"]["value"], {"standard": "JORC_2012"})

        wolverine_row = self._row(self.wolverine, 6, "Table 5:", "7,300")
        wolverine = self._qualifiers(self.wolverine, wolverine_row)
        self.assertEqual(wolverine["CUTOFF"]["value"], {"kind": "GRADE", "amount": "0.15", "unit": "%",
                                                        "analyte": "TREO", "operator": ">"})
        effective = wolverine["ESTIMATE_EFFECTIVE_DATE"]
        self.assertEqual(effective["value"], {"date": "2025-01-15", "precision": "DAY", "as_reported": "15 January 2025"})
        self.assertTrue(effective["witnesses"][0]["quote"].startswith("Table 5:"))

    def _check_refusal(self, review, document, row, reason):
        cell = {"project_id": "AU-49b538453133bd968e8d", "candidate_id": "fixture"}
        edition = {"publication_date": None}
        scope = SimpleNamespace(text="Koppamurra Project")
        context = {"reported_cutoff": "UNCHANGED_WITNESS"}
        with self.assertRaisesRegex(ValueError, reason):
            review.bind(cell, edition, scope, document, row, row.cells[0].caption, context)
        self.assertEqual(review.rows, {})
        self.assertEqual(review.positions, {})
        self.assertEqual(review.visited, set())
        self.assertEqual(review.reviews, ())
        self.assertEqual(context, {"reported_cutoff": "UNCHANGED_WITNESS"})

    def test_companion_rejects_altered_signed_total_without_storing_evidence(self):
        original = self._row(self.koppamurra, 8, "Table 2:", "243")
        first, *rest = original.cells
        for token, reason in (("-243", "REPORTED_DECIMAL_REQUIRED"),
                              ("244", "Companion resource total did not replay uniquely")):
            with self.subTest(token=token):
                review = ResourceStatementReview(self.spec, self.spec["source_manifest_sha256"])
                wrong = replace(first, value=replace(first.value, text=token))
                self._check_refusal(review, self.koppamurra, replace(original, cells=(wrong, *rest)), reason)
        self.assertEqual(original.cells[0].value.text, "243")

    def test_neighboring_reserve_with_same_table_number_is_not_a_companion(self):
        changed = deepcopy(self.spec)
        link, = changed["companion_tables"]
        caption = link["secondary"]["caption"]
        reserve = caption.replace("Mineral Resource", "Ore Reserve")
        adjacent_page = self.koppamurra.pages[27].replace(caption, reserve)
        self.assertIn(reserve, adjacent_page)
        link["secondary"].update(page=29, caption=reserve)
        link["reference"]["physical_page"] = 29
        review = ResourceStatementReview(changed, self.spec["source_manifest_sha256"])
        with_neighbor = replace(self.koppamurra, pages=(*self.koppamurra.pages, adjacent_page))
        primary = self._row(self.koppamurra, 8, "Table 2:", "243")
        self._check_refusal(review, with_neighbor, primary, "Companion resource total did not replay uniquely")
