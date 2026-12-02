"""Verify release-bound precision selection and preservation of original evidence."""

from dataclasses import replace
import json
import os
from pathlib import Path
from unittest import TestCase

from au_ree_v3.composition_extraction import classified_total_oxides
from au_ree_v3.documents import DocumentCache, PDFDocument
from au_ree_v3.resource_extraction import STRATEGIES
from au_ree_v3.resource_measurements import (
    PRINTED_PRECISION_EVIDENCE, ResourceCell, ResourceStatement, reconcile_printed_resource_cells,
)
from au_ree_v3.resource_statement_binding import located_printed_reading, printed_resource_identity
from au_ree_v3.sources import ContentStore
from au_ree_v3.web_publication import WebPublicationError, _published_printed_precision


def readings(tokens):
    source = "1" * 64
    pages = tuple(f"Mineral Resource estimate: {token} {unit} TREO" for token, unit, _ in tokens)
    document = PDFDocument(source, pages, "native-pdf-layout")
    cells = tuple(ResourceCell("grade", token, unit, page, role, "Total", "TREO", pages[page - 1])
                  for page, (token, unit, role) in enumerate(tokens, 1))
    statement = ResourceStatement("Example deposit total", "300", "2025-01-01", True, cells, cutoff_unit="ppm")
    positions = tuple(located_printed_reading(document, cell, cell.table) for cell in cells)
    return cells, positions, printed_resource_identity(statement, document, "grade", "TREO", "WHOLE_ORE")


class PrintedPrecisionTests(TestCase):
    def test_precision_compares_original_significant_digits_in_same_unit(self):
        cells, witnesses, identity = readings((("0.437", "%", "NARRATIVE"), ("4,400", "ppm", "TABLE")))
        witnesses[1]["reported_significant_figures"] = 2
        selected, = reconcile_printed_resource_cells(cells, witnesses, identity)
        proof = selected.evidence_context[PRINTED_PRECISION_EVIDENCE]
        self.assertEqual(selected.token, "0.437")
        self.assertEqual(proof["flag"], "PRINTED_PRECISION_RECONCILED")
        self.assertEqual(proof["positions"][1]["normalized_rounding_interval"], ["0.4350", "0.4450"])
        self.assertEqual(len(_published_printed_precision(proof, identity["source_sha256"])["positions"]), 2)

    def test_incompatible_narrative_yields_to_table_and_keeps_both_locations(self):
        cells, witnesses, identity = readings((("1.319", "%", "NARRATIVE"), ("2.4", "%", "TABLE")))
        selected, = reconcile_printed_resource_cells(cells, witnesses, identity)
        proof = selected.evidence_context[PRINTED_PRECISION_EVIDENCE]
        self.assertEqual(selected.token, "2.4")
        self.assertEqual(proof["selected_reading"], 1)
        self.assertEqual(proof["flag"], "TABLE_PRECEDENCE")
        self.assertEqual(proof["positions"][0]["physical_page"], 1)
        proof["selected_reading"] = 0
        with self.assertRaises(WebPublicationError):
            _published_printed_precision(proof, identity["source_sha256"])

    def test_two_disagreeing_tables_stay_held_even_with_a_narrative_reading(self):
        cells, witnesses, identity = readings((("1.319", "%", "NARRATIVE"), ("1.31", "%", "TABLE"), ("2.42", "%", "TABLE")))
        held = reconcile_printed_resource_cells(cells, witnesses, identity)
        self.assertEqual(len(held), 3)
        self.assertTrue(all(cell.conflict == "CONFLICTING_QUALIFYING_PRINTED_READINGS" for cell in held))
        self.assertIsNone(held[0].evidence_context[PRINTED_PRECISION_EVIDENCE]["selected_reading"])

    def test_no_mixed_source_or_chemistry_and_no_removal_of_independent_conflict(self):
        cells, witnesses, identity = readings((("1.319", "%", "NARRATIVE"), ("1.32", "%", "TABLE")))
        with self.assertRaises(ValueError):
            reconcile_printed_resource_cells(cells, ({**witnesses[0], "source_sha256": "2" * 64}, witnesses[1]), identity)
        with self.assertRaises(ValueError):
            reconcile_printed_resource_cells((replace(cells[0], chemical_basis="Ce2O3"), cells[1]), witnesses, identity)
        selected, = reconcile_printed_resource_cells(
            (replace(cells[0], conflict="TONNAGE_GRADE_CONTAINED_MISMATCH"), cells[1]), witnesses, identity,
        )
        self.assertEqual(selected.conflict, "TONNAGE_GRADE_CONTAINED_MISMATCH")

    def test_original_mineral_resource_table_replay_with_version_pin(self):
        assets = os.environ.get("AU_REE_RESOURCE_METHOD_ASSETS")
        if assets is None:
            self.skipTest("Exact resource method CAS is required")
        store, cache = ContentStore(Path(assets)), DocumentCache()
        policy = json.loads(Path("config/research_profiles/resource_bindings_v9.json").read_bytes())
        expected = {
            "mt-weld-resource": (2, 0, 0), "wolverine-deposit-total": (1, 2, 0),
            "yin-resource-cutoff-series": (0, 3, 0), "wudinna-maiden-estimate": (0, 0, 0),
            "mount-ridley-original-ore-precision": (0, 0, 1),
        }
        for binding in policy["bindings"]:
            if binding["case_id"] not in expected:
                continue
            with self.subTest(case=binding["case_id"]):
                sha = binding["precision_source_edition_sha256"]
                last = max(binding["page"], binding.get("summary_page", 1), binding.get("details_page", 1),
                           binding.get("composition_table", {}).get("page", 1))
                pages = cache.pdf(store.read(sha), sha, last).pages
                read = STRATEGIES[binding["strategy"]]
                proofs = {}
                for stmt in read(pages, binding, binding["publication_date"]):
                    for cell in (*stmt.measurements, *classified_total_oxides(pages, binding, stmt, source_sha256=sha)):
                        if proof := (cell.evidence_context or {}).get(PRINTED_PRECISION_EVIDENCE):
                            proofs[(stmt.cutoff, cell.variable)] = proof
                adjusted = sum(proof["flag"] == "PRINTED_PRECISION_RECONCILED" for proof in proofs.values())
                held = sum(proof["selected_reading"] is None for proof in proofs.values())
                table_precedence = sum(proof["flag"] == "TABLE_PRECEDENCE" for proof in proofs.values())
                self.assertEqual((adjusted, held, table_precedence), expected[binding["case_id"]])
                incumbent = {key: value for key, value in binding.items()
                             if key not in {"precision_original_quotes", "precision_source_edition_sha256"}}
                for stmt in read(pages, incumbent, binding["publication_date"]):
                    old = classified_total_oxides(pages, incumbent, stmt, source_sha256=sha)
                    self.assertTrue(all(PRINTED_PRECISION_EVIDENCE not in (cell.evidence_context or {})
                                        for cell in (*stmt.measurements, *old)))
