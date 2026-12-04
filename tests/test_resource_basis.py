"""Replay original TREO and heavy-mineral semantics for their authorized uses."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_display_statement_context import _reviewed_quantities, _reviewed_statement_context
from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.contracts import Entity, Source
from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.documents import DocumentCache, DocumentError, PDFDocument
from au_ree_v3.resource_context import bind_context
from au_ree_v3.resource_basis import (
    HEAVY_MINERAL_RULE, explicit_yttrium_exclusion, heavy_mineral_conversion,
    original_basis_witness, replay_heavy_mineral_grade, verified_yttrium_exclusion, yttrium_exclusion_proof,
)
from au_ree_v3.resource_table_binding import CellBinding, Span
from au_ree_v3.resource_display_layout import _grouped_inferred_mass, reviewed_layout_records
from au_ree_v3.resource_selection import native_resource_verdict
from au_ree_v3.resource_sources import CapturedSource
from au_ree_v3.resource_statement_text import flatten_report_text
from au_ree_v3.store import Store


DUBBO_SHA = "dbd084331ca8e7a3e2cbea7e9e0ee02524b5711d84b496160c1965de0d3d48ee"
GOSCHEN_CENTRAL_SHA = "f1ce45037adea362e82497f6d1f8c73dbaa1dca6191873a92355b37ea28693a5"
DONALD_SHA = "82a4a37bf3a073c799b49bf5ff67d55add185d88a26485e322d64d86f7374097"
MATERIAL = "Total HM is from within the +38 µm to 1 mm size fraction and is reported as a percentage of the total material."


def _span(doc, page, line, literal):
    original = doc.locate(page, line=line).text
    if original.count(literal) != 1:
        raise ValueError("The source witness is absent or ambiguous")
    start = original.index(literal) + 1
    return Span(page, line, start, start + len(literal) - 1, literal)


def _bound_cell(doc, row, page, token, header, variable, parent=None, unit=None):
    value = _span(doc, page, row, token)
    cell = CellBinding(variable, "%", "TREO" if variable == "grade" else None, value, (), header, unit,
                       "ORIGINAL_HEADER_UNIT_AND_ROW_BOUND", parent_header=parent)
    return cell, header, unit


def _row(*values):
    return "".join(f"{value:<{width}}" for value, width in zip(values, (25, 20, 20, 20), strict=True)).rstrip()


def _hm_binding(source_sha):
    caption = "Table 1: Example Project Mineral Resource"
    headers = (_row("Resource Category", "Tonnage", "Total HM", "TREO (% of HM)"), _row("", "Mt", "%", "%"))
    notes = (
        ("PUBLICATION_DATE", "ASX Announcement 18 May 2026"),
        ("EFFECTIVE_DATE", "Mineral Resource as at 12 December 2016"),
        ("JORC", "Reported under JORC Code (2012)."),
        ("MATERIAL_BASIS", "Total HM is reported as a percentage of the total material."),
        ("CUTOFF", "Mineral resources reported at a cut-off grade of 0.05 % TREO."),
        ("CHEMICAL_DEFINITION", f"TREO = {' + '.join(TOTAL_REO_15)}"),
    )
    columns = [{"variable": variable, "header_line": 1, "header": header, "unit_line": 2, "unit_label": unit, "unit": unit}
               for variable, header, unit in (("ore_mt", "Tonnage", "Mt"), ("heavy_mineral_pct", "Total HM", "%"),
                                              ("grade", "TREO (% of HM)", "%"))]
    binding = {
        "strategy": "native-resource-table-v1", "case_id": "hm-example", "source_sha256": source_sha,
        "research_use": "CENSUS_RESOURCE_OBSERVATION", "publication_date": "2026-05-18", "effective_date": "2016-12-12",
        "page": 1, "scope_name": "Example Project Mineral Resource", "context": [
            {"role": role, "page": 1, "quote": quote} for role, quote in notes
        ], "cutoff": {"value": "0.05", "unit": "%", "analyte": "TREO", "reported": "0.05 % TREO"},
        "table": {"caption": caption, "header_lines": list(headers), "columns": columns,
                  "rows": [{"label": "Inferred", "category": "INFERRED_ONLY", "primary": True}]},
    }
    pages = ("\n".join([caption, *headers, _row("Inferred", "10", "2.2", "2.7"), "", *(quote for _, quote in notes)]),)
    return binding, PDFDocument(source_sha, pages, "native-pdf-layout")


class ResourceBasisTests(unittest.TestCase):
    def test_grouped_resource_subtotal_requires_classification_alignment_and_rounding(self):
        def line(category="", label="", tonnes=""):
            return f"{category:<17}{label:<17}{tonnes}".rstrip()

        lines = ("Example Mineral Resource", line("Classification", "Domain", "Tonnes"),
                 line("Indicated", "North", "120"), line("", "Sub-total", "120"),
                 line("", "West", "346"), line("Inferred"), line("", "East", "352"),
                 line("", "Sub-total", "698"), line("Total Mineral Resource").ljust(34) + "818", "Notes:")
        case = {"page": 1, "row_line": 8}
        panel = {"start": {"line": 1}, "end": {"line": 10}}
        spec = {"header_line": 2, "previous_subtotal_line": 4, "total_line": 9}
        column = {"rail": [35, 40]}
        proof = _grouped_inferred_mass(lines, case, column, panel, spec)
        self.assertEqual((proof["classification"]["text"], proof["subtotal"]["text"]), ("Inferred", "698"))
        self.assertEqual([item["text"] for item in proof["components"]], ["346", "352"])
        competing = (*lines[:6], line("Measured", "East", "352"), *lines[7:])
        with self.assertRaisesRegex(ValueError, "exactly one original classification"):
            _grouped_inferred_mass(competing, case, column, panel, spec)
        displaced = (*lines[:7], line("", "Sub-total", "688"), *lines[8:])
        with self.assertRaisesRegex(ValueError, "rounding intervals"):
            _grouped_inferred_mass(displaced, case, column, panel, spec)

    def test_reviewed_tonnage_rejects_identical_digits_outside_the_selected_panel(self):
        first = "2024 Example Mineral Resource estimate"
        second = "2026 Example Mineral Resource estimate"
        header, unit, quantity = "Category        Tonnes", "                  Mt", "Inferred          60"
        source = {"kind": "pdf", "sha256": "a" * 64, "url": "https://example.com/estimates.pdf",
                  "final_url": "https://example.com/estimates.pdf",
                  "project_ids": ["example"], "receipt_sha256": "receipt", "edition_id": "example-edition",
                  "temporal_decision": {"status": "ELIGIBLE", "decision_id": "temporal"}}
        content = "\n".join((first, header, unit, quantity, second, header, unit, quantity, "Notes:"))
        document = PDFDocument(source["sha256"], (content,), "native-pdf-layout")
        case = {"project_id": "example", "capture_sha256": "receipt", "page": 1, "row_line": 8,
                "scope_name": "Example", "scope_quotes": [second], "row_quote": "Inferred 60",
                "material": "WHOLE_ORE", "columns": [{"use": "CORE", "rail": [17, 23],
                                                    "headers": [[6, "Tonnes"], [7, "Mt"]]}],
                "table_panel": {"start": [5, second], "end": [9, "Notes:"]}, "quantity_only": True}
        project = SimpleNamespace(project_id="example", name="Example Project")
        inputs = {"editions": {"receipt": source}, "projects": {"example": project},
                  "content": SimpleNamespace(read=lambda _: b"original"),
                  "cache": SimpleNamespace(pdf=lambda *args: document)}
        record, = reviewed_layout_records([case], **inputs)
        self.assertEqual(record["value_anchor"]["text"], "60")
        self.assertEqual(record["display_context"]["table_panel"]["start"]["line"], 5)
        with self.assertRaisesRegex(ValueError, "outside the original selected panel"):
            reviewed_layout_records([{**case, "row_line": 4}], **inputs)
        temporal = SimpleNamespace(status="ELIGIBLE", cutoff="2026-12-01", publication_date="",
                                   decision_id="temporal")
        with patch("au_ree_v3.census_display_statement_context.reviewed_resource_layouts",
                   return_value=((source, record),)):
            projected = list(_reviewed_statement_context({}, {}, project, {}, None, {"receipt": temporal}))
        self.assertEqual([(field, value) for field, value, *_ in projected], [("inf_ore_mt", "60")])

    def test_reviewed_display_keeps_mass_when_an_hm_denominator_cannot_be_verified(self):
        sha = "a" * 64
        binding, document = _hm_binding(sha)
        project = SimpleNamespace(project_id="example", name="Example Project")
        source = {"kind": "pdf", "sha256": sha, "url": "https://example.com/resource.pdf",
                  "project_ids": ["example"], "receipt_sha256": "receipt", "edition_id": "example-edition",
                  "temporal_decision": {"status": "ELIGIBLE", "decision_id": "temporal"}}
        heading = binding["table"]["caption"]
        case = {
            "project_id": "example", "capture_sha256": "receipt", "page": 1, "row_line": 4,
            "scope_name": "Example", "scope_quotes": [heading], "row_quote": "Inferred 10 2.2 2.7",
            "material": "WHOLE_ORE", "columns": [{"use": "CORE", "rail": [26, 35],
                                                "headers": [[2, "Tonnage"], [3, "Mt"]]}],
            "heavy_mineral_treo": {"table": binding["table"], "material_witness": binding["context"][3]["quote"]},
        }

        def projected():
            record, = reviewed_layout_records([case], editions={"receipt": source}, projects={"example": project},
                                              content=SimpleNamespace(read=lambda _: b"original"),
                                              cache=SimpleNamespace(pdf=lambda *args: document))
            return list(_reviewed_quantities(record, {"inf_ore_mt", "inf_treo_grade"}, {}, None, "2026-12-01"))

        mass, grade = projected()
        self.assertEqual(mass[:2], ("inf_ore_mt", "10"))
        self.assertEqual(grade[:2], ("inf_treo_grade", "0.0594"))
        self.assertEqual(grade[-1]["badges"], ["CALCULATED"])
        self.assertEqual(grade[-2]["heavy_mineral_conversion"]["grade_token"], "2.7")
        case["heavy_mineral_treo"]["material_witness"] = "Total HM is reported as a percentage of concentrate."
        self.assertEqual([result[:2] for result in projected()], [("inf_ore_mt", "10")])

    def test_native_hm_context_uses_v4_gate_and_replays_in_sqlite(self):
        raw_pdf = b"synthetic source for a native row contract test"
        source_sha = sha256(raw_pdf).hexdigest()
        binding, document = _hm_binding(source_sha)
        project = Entity(entity_id="au-example", kind="PROJECT", native_namespace="registry", native_id="example", name="Example")
        source = Source(source_key="exact", sha256=source_sha, source_version=source_sha, kind="pdf",
                        url="https://example.com/file.pdf", publication_date="2026-05-18", acquired_at="2026-05-18T02:00:00+00:00")
        proof = TemporalEvidence(source_sha, "ARCHIVED_PUBLIC_CAPTURE", "2026-05-18", "sha256:" + "b" * 64, "b" * 64)
        capture = CapturedSource(source, raw_pdf, document, (proof,), None)
        options = {"cutoff": "2026-11-28", "rules_sha": "c" * 64}
        old_case = {}
        self.assertEqual(bind_context(binding, project, capture, old_case, **options), [])
        self.assertIn(old_case["reason"], {"REVIEWED_COLUMN_QUANTITY_OR_CHEMISTRY_MISMATCH", "REVIEWED_COLUMN_OR_UNIT_NOT_UNIQUE"})
        statement, = bind_context(binding, project, capture, {}, **options, method_decisions=True, extended_methods=True)
        self.assertEqual(native_resource_verdict(statement, r1_v2=True, method_decisions=True, extended_methods=True)[0], "ADMISSIBLE")
        grade, = [item for item in statement.measurements if item.raw.variable == "grade"]
        self.assertEqual((grade.raw.material_basis, grade.candidate.material_basis), ("HEAVY_MINERAL", "WHOLE_ORE"))
        with TemporaryDirectory() as directory, Store(Path(directory) / "research.sqlite") as store:
            with store.transaction():
                store.add(project)
                store.add(statement.scope)
                store.add_source(source, raw_pdf)
                for record in (grade.anchor, grade.raw, grade.candidate, grade.validation):
                    store.add(record)
            self.assertEqual(store.integrity(), {"integrity_check": ["ok"], "foreign_key_check": []})

    def test_explicit_yttria_qualifier_does_not_infer_unreported_species(self):
        quote = "TREO excluding Y₂O₃"
        doc = PDFDocument("a" * 64, (quote,), "native-pdf-layout")
        proof = yttrium_exclusion_proof(doc, "Project", (), [(1, quote)], (), TOTAL_REO_15)
        self.assertTrue(verified_yttrium_exclusion(proof, (doc.source_sha256, "Project", ()), TOTAL_REO_15))
        self.assertEqual(proof["reported_treo_members"], [])
        self.assertFalse(verified_yttrium_exclusion(proof, (doc.source_sha256, "Other Project", ()), TOTAL_REO_15))
        for text in ("TREO", "TREO including Y₂O₃", "TREO excluding CeO₂", "MzEq TREO excluding Y₂O₃"):
            self.assertFalse(explicit_yttrium_exclusion(text))
        contradictory = f"TREO = {' + '.join(TOTAL_REO_15)}"
        self.assertIsNone(yttrium_exclusion_proof(doc, "Project", (), [(1, quote), (1, contradictory)], (), TOTAL_REO_15))

    def test_hm_conversion_replays_both_exact_tokens_and_rejects_different_row(self):
        doc = PDFDocument("a" * 64, (f"TREO (% of HM)   Total HM %\n2.7              2.2\n2.8              2.0\n{MATERIAL}",),
                          "native-pdf-layout")
        grade = _bound_cell(doc, 2, 1, "2.7", _span(doc, 1, 1, "TREO (% of HM)"), "grade")
        hm = _bound_cell(doc, 2, 1, "2.2", _span(doc, 1, 1, "Total HM %"), "heavy_mineral_pct")
        material = original_basis_witness(doc, 1, MATERIAL)
        proof = heavy_mineral_conversion(doc, "Project", grade, hm, material)
        self.assertEqual([Decimal(proof["normalized_decimal"]), *map(Decimal, proof["normalized_interval"])],
                         [Decimal("0.0594"), Decimal("0.056975"), Decimal("0.061875")])
        raw = SimpleNamespace(source_sha=doc.source_sha256, variable="grade", raw_value="2.7", raw_unit="%",
                              material_basis="HEAVY_MINERAL", denominator_basis="HEAVY_MINERAL", chemical_basis="TREO",
                              original_payload=json.dumps({"heavy_mineral_conversion": proof, "native_table_binding": {
                                  "value_anchor": proof["grade_value"], "header_anchor": proof["grade_header"],
                              }}))
        candidate = SimpleNamespace(value="0.0594", unit="%", material_basis="WHOLE_ORE", denominator_basis="WHOLE_ORE",
                                    transform_version=HEAVY_MINERAL_RULE, chemical_basis="TREO")
        self.assertEqual(replay_heavy_mineral_grade(raw, candidate, "Project")[0], Decimal("0.0594"))
        candidate.value = "0.594"
        with self.assertRaisesRegex(ValueError, "normalized observation value"):
            replay_heavy_mineral_grade(raw, candidate, "Project")
        other = (replace(hm[0], value=_span(doc, 1, 3, "2.0")), *hm[1:])
        with self.assertRaisesRegex(DocumentError, "SAME_ROW_HEAVY_MINERAL"):
            heavy_mineral_conversion(doc, "Project", grade, other, material)


@unittest.skipUnless(os.environ.get("AU_REE_R80_RESOURCE_BASIS_ASSETS"), "fixed R79 bytes required")
class ExactResourceBasisTests(unittest.TestCase):
    def _document(self, digest, pages):
        root = Path(os.environ["AU_REE_R80_RESOURCE_BASIS_ASSETS"])
        raw = (root / "objects" / digest).read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), digest)
        return DocumentCache().pdf(raw, digest, pages)

    def test_dubbo_excludes_yttrium_but_printed_statement_has_no_cutoff(self):
        doc = self._document(DUBBO_SHA, 391)
        scope = "Toongi Mineral Resource"
        definition = flatten_report_text(doc.locate(65, line=32).text)
        proof = yttrium_exclusion_proof(doc, scope, (), [(65, definition)], (), TOTAL_REO_15)
        self.assertTrue(verified_yttrium_exclusion(proof, (DUBBO_SHA, scope, ()), TOTAL_REO_15))
        self.assertIn("75.18", doc.locate(65, line=29).text)
        self.assertIn("7,400", doc.locate(65, line=29).text)
        self.assertIn("12 December 2016", doc.locate(391).text)
        self.assertIn("No cut-off grade has been applied to the estimate", doc.locate(391).text)

    def test_goschen_hm_math_never_resolves_conflicting_cutoff_and_vintage(self):
        doc = self._document(GOSCHEN_CENTRAL_SHA, 9)
        scope = "Goschen Central Mineral Resource"
        header = _span(doc, 9, 27, "TREO")
        parent = _span(doc, 9, 24, "% of total HM -")
        grade = _bound_cell(doc, 31, 9, "2.7", header, "grade", parent=parent)
        hm = _bound_cell(doc, 31, 9, "2.2", _span(doc, 9, 27, "HM %"), "heavy_mineral_pct")
        proof = heavy_mineral_conversion(doc, scope, grade, hm, original_basis_witness(doc, 9, MATERIAL))
        self.assertEqual(Decimal(proof["normalized_decimal"]), Decimal("0.0594"))
        self.assertIn("2023 Mineral Resource", doc.locate(9, line=23).text)
        self.assertIn("cut-off grade of 2% total HM", doc.locate(9, line=23).text)
        self.assertIn("cut-off grade of 1.0% total HM", doc.locate(9, line=45).text)
        self.assertIn("2024 Mineral Resource", doc.locate(9, line=12).text)

    def test_donald_hm_math_preserves_the_mre_and_the_separate_grade_control_scope(self):
        doc = self._document(DONALD_SHA, 33)
        scope = "Donald MIN5532 2025 MRE"
        head = _span(doc, 6, 11, "TREO")
        parent = _span(doc, 6, 9, "% of Total HM")
        grade = _bound_cell(doc, 20, 6, "1.4", head, "grade", parent=parent)
        hm_head = _span(doc, 6, 10, "HM")
        hm_percent = doc.locate(6, line=11, column=hm_head.start_column)
        self.assertEqual(hm_percent.text, "%")
        unit = Span(6, 11, hm_head.start_column, hm_head.start_column, "%")
        hm = _bound_cell(doc, 20, 6, "4.0", hm_head, "heavy_mineral_pct", unit=unit)
        material = "Total HM is from within the +20 micron to -250 micron size fraction and is reported as a percentage of the total material."
        proof = heavy_mineral_conversion(doc, scope, grade, hm, original_basis_witness(doc, 6, material))
        self.assertEqual(Decimal(proof["normalized_decimal"]), Decimal("0.056"))
        self.assertIn("530", doc.locate(6, line=20).text)
        self.assertIn("cut-off grade of 1.0% total HM", doc.locate(6, line=24).text)
        self.assertIn("are a subset of the TREO", doc.locate(6, line=32).text)
        self.assertIn("2025 GC model", doc.locate(33, line=37).text)
