"""Independent source-layout tests for resource statement qualification."""

from types import SimpleNamespace
import unittest

from au_ree_v3.documents import DocumentError, PDFDocument
from au_ree_v3.resource_extraction import reported_table_cutoff
from au_ree_v3.resource_selection import primary_treo_cutoff_issue
from au_ree_v3.resource_statement_qualifiers import (
    bind_statement_qualifiers,
    inferred_table_header,
    qualify_table_class,
    qualifier_display_context,
    reported_cutoff_values,
    reported_estimate_caption_date,
    whole_project_resource_basis,
)
from au_ree_v3.resource_table_binding import _line_span, layout_line_spans

SHA = "d" * 64
HEADER = "JORC classification          Tonnes (Mt)          Grade (ppm)"
ROW = "Total(1)                             101                  840"
CITATION = (
    "The Example Mineral Resource is reported above a 325 ppm TREO-CeO2 "
    "(TREO minus cerium oxide) cut-off grade, as shown in Table 3."
)


def replay(*pages, caption_page=1, first=1, last=None, row_page=1, row=3, reviewed=()):
    pdf = PDFDocument(SHA, tuple("\n".join(page) for page in pages), "fixture")
    lines = pdf.pages[caption_page - 1].splitlines()
    caption = tuple(_line_span(lines, index, caption_page) for index in range(first, (last or first) + 1))
    return bind_statement_qualifiers(
        pdf, caption, physical_page=row_page, row_line=row, row_text=pdf.pages[row_page - 1].splitlines()[row - 1],
        reviewed=reviewed,
    )


class StatementQualifierTests(unittest.TestCase):
    def test_indicated_partition_retains_original_class_without_a_measured_row(self):
        caption = "Table 1: Example JORC 2012 Mineral Resource"
        header = "Category              Tonnes (Mt)        TREO (ppm)"
        indicated = "Indicated             40                 824"
        inferred = "Inferred              61                 852"
        total = "Total(1)              101                840"
        for source, expected in (
            ((indicated, inferred, total), ("INDICATED_ONLY", "mi")),
            ((indicated, inferred, total.replace("101", "96")), (None, None)),
            (("Measured              -                  -", indicated, inferred, total), (None, None)),
            ((indicated, inferred, "Table 2: Other Mineral Resource", total), (None, None)),
            ((indicated, inferred, indicated, total), (None, None)),
        ):
            with self.subTest(source=source):
                lines = (caption, header, *source)
                position = lines.index(indicated)+1
                doc = PDFDocument(SHA, ("\n".join(lines),), "fixture")
                _, header_mass, _ = layout_line_spans(header, 1, 2)
                _, value_span, _ = layout_line_spans(indicated, 1, position)
                mass = SimpleNamespace(variable="ore_mt", header=header_mass, unit="Mt", value=value_span)
                row = SimpleNamespace(physical_page=1, row_line=position, cells=(mass,))
                category, proof = qualify_table_class(doc, row, (_line_span(lines, 1, 1),), ("INDICATED_ONLY", "mi"))
                self.assertEqual(category, expected)
                if proof:
                    self.assertEqual([r["text"] for r in proof["indicated_partition"]["rows"]], ["40", "61", "101"])

    def test_whole_project_basis_requires_the_same_table_and_named_scope(self):
        heading = "Table 2: Total Example Project JORC Code (2012) Mineral Resource"
        note = "The Mineral Resources shown in Table 2 are presented on a 100% Example Project basis."
        for source, expected in ((note, True), (note.replace("Table 2", "Table 1"), False),
                                 (note.replace("100%", "40%"), False), (note.replace("Example", "Other"), False),
                                 (note.replace("Mineral Resources", "Ore Reserves"), False)):
            with self.subTest(source=source):
                lines = (source, heading)
                doc = PDFDocument(SHA, ("\n".join(lines),), "fixture")
                witness = whole_project_resource_basis(doc, (_line_span(lines, 2, 1),))
                self.assertEqual(bool(witness), expected)
                if witness:
                    self.assertEqual(witness["whole_project_basis"]["quote"], note)

    def test_inferred_header_applies_to_one_total_and_cannot_label_other_rows(self):
        caption = "Table 4: Example JORC 2012 Mineral Resources at 700 ppm Nb2O5"
        header = "Inferred        M Tonnes         % TREO"
        total = "TOTAL            41.6             0.20"
        for heading, follow, expected in (
            (header, (), True),
            (header, ("Table 5: Other Mineral Resources", "Total   25.0   1.00"), True),
            (header, ("Indicated       31.5             0.40",), False),
            (header.replace("Inferred", "Category"), (), False),
        ):
            with self.subTest(heading=heading, follow=follow):
                lines = (caption, heading, total, *follow)
                doc = PDFDocument(SHA, ("\n".join(lines),), "fixture")
                _, tonnes, grade = layout_line_spans(heading, 1, 2)
                cells = (SimpleNamespace(variable="ore_mt", header=tonnes), SimpleNamespace(variable="grade", header=grade))
                row = SimpleNamespace(physical_page=1, row_line=3, cells=cells)
                result = inferred_table_header(doc, row, (_line_span(lines, 1, 1),))
                self.assertEqual(result is not None, expected)
                if result:
                    self.assertEqual((result.line, result.text), (2, header))

    def test_native_note_keeps_scope_and_modified_species(self):
        report = replay((
            "Table 1 Example Mineral Resource Estimate effective 17 November 2025",
            HEADER, ROW, "Notes:",
            "(1) Based on a cut-off grade of 300 ppm TREO−CeO₂, reported under JORC Code (2012).",
            "(2) Grades are expressed on a wet mass basis for concentrate.",
            "Table 2 Another Mineral Resource Estimate using a 600 ppm TREO cut-off",
            HEADER, "Total(2)   20   620",
        ))
        roles = report["roles"]
        self.assertEqual(report["source_sha256"], SHA)
        self.assertEqual(roles["CUTOFF"]["value"], {
            "kind": "GRADE", "amount": "300", "unit": "ppm", "analyte": "TREO−CeO2", "operator": "",
        })
        self.assertEqual(roles["CUTOFF"]["witnesses"][0]["locator"], "PDF page 1, line 5")
        self.assertEqual(roles["REPORTING_STANDARD"]["value"]["standard"], "JORC_2012")
        self.assertEqual(roles["ESTIMATE_EFFECTIVE_DATE"]["value"], {
            "date": "2025-11-17", "precision": "DAY", "as_reported": "17 November 2025",
        })
        self.assertEqual(roles["GRADE_DENOMINATOR"]["status"], "UNBOUND")
        # A witness attached to another table is outside this row's ownership.
        self.assertNotIn("600", qualifier_display_context(report)["reported_cutoff"])

    def test_numbered_row_note_cannot_leak_to_other_row(self):
        alternate = "(2) The alternate Mineral Resource (Table 1) is reported at a cut-off grade of 900 ppm TREO."
        report = replay((
            "Table 1 Example Mineral Resource Estimate", HEADER, ROW, "Alternate(2)     120      999",
            "Notes:", "(1) Based on a cut-off grade of 300 ppm TREO.",
            alternate,
        ), reviewed=({"role": "CUTOFF", "physical_page": 1, "quote": alternate},))
        self.assertEqual(report["roles"]["CUTOFF"]["status"], "BOUND")
        self.assertEqual(report["roles"]["CUTOFF"]["value"]["amount"], "300")

    def test_detached_sensitivity_and_mass_are_not_grade_basis(self):
        report = replay((
            "Appendix 1. Example Mineral Resource Estimate", HEADER, ROW, "",
            "Tonnages are dry metric tonnes.", "", "Sensitivity to cut-off grade is presented below.",
            "Notes: Based on a cut-off grade of 500 ppm TREO.",
            "Grades are expressed on a dry mass basis.",
        ))
        self.assertEqual(report["roles"]["TONNAGE_BASIS"]["value"]["basis"], "DRY_MASS")
        for role in ("CUTOFF", "MATERIAL_BASIS", "GRADE_DENOMINATOR"):
            self.assertEqual(report["roles"][role]["status"], "UNBOUND")

    def test_multiple_linked_cutoffs_retain_both_alternatives(self):
        report = replay((
            "Table 1 Example Mineral Resource Estimate using a 500 ppm TREO cut-off",
            HEADER, ROW, "Notes:", "(1) Based on a cut-off grade of 300 ppm TREO-CeO2.",
        ))
        conflict = report["roles"]["CUTOFF"]
        self.assertEqual(conflict["status"], "CONFLICT")
        self.assertIsNone(conflict["value"])
        self.assertEqual([item["value"]["amount"] for item in conflict["alternatives"]], ["500", "300"])
        self.assertEqual(qualifier_display_context(report), {"qualifier_conflicts": "CUTOFF"})

    def test_reviewed_citation_requires_same_sentence_and_unique_target(self):
        reviewed = ({"role": "CUTOFF", "physical_page": 1, "quote": CITATION},)
        target = ("Table 3 Example Mineral Resource by composition", HEADER, ROW)
        report = replay((CITATION,), target, caption_page=2, row_page=2, reviewed=reviewed)
        self.assertEqual(report["roles"]["CUTOFF"]["value"]["operator"], ">")
        self.assertEqual(report["roles"]["CUTOFF"]["witnesses"][0]["link_kind"], "EXPLICIT_TABLE_CITATION")
        repeated = replay((CITATION,), target, target, caption_page=2, row_page=2, reviewed=reviewed)
        self.assertEqual(repeated["roles"]["CUTOFF"]["status"], "UNBOUND")
        parts = "The Mineral Resource is reported above a 325 ppm TREO cut-off grade. See Table 3."
        disconnected = replay((parts,), target, caption_page=2, row_page=2,
                              reviewed=({"role": "CUTOFF", "physical_page": 1, "quote": parts},))
        self.assertEqual(disconnected["roles"]["CUTOFF"]["status"], "UNBOUND")

    def test_competing_local_table_blocks_nearby_reused_number_citation(self):
        repeated = ("Table 3 Ore Reserve", HEADER, ROW)
        quote = {"role": "CUTOFF", "physical_page": 2, "quote": CITATION}
        local = replay(repeated, (CITATION, "", "Table 3 Example Mineral Resource", HEADER, ROW),
                       caption_page=2, first=3, row_page=2, row=5, reviewed=(quote,))
        self.assertEqual(local["roles"]["CUTOFF"]["value"]["amount"], "325")
        disconnected = replay(repeated, (
            CITATION, "Table 4 Different scope", HEADER, ROW, "Table 3 Example Mineral Resource", HEADER, ROW,
        ), caption_page=2, first=5, row_page=2, row=7, reviewed=(quote,))
        self.assertEqual(disconnected["roles"]["CUTOFF"]["status"], "UNBOUND")

    def test_previous_page_caption_requires_printed_continuation(self):
        first_page = ("Table 1 Example Mineral Resource using a cut-off grade of 300 ppm TREO", HEADER)
        second_page = ("Table 1 (continued)", HEADER, ROW)
        result = replay(first_page, second_page, row_page=2)
        self.assertEqual(result["roles"]["CUTOFF"]["witnesses"][0]["physical_page"], 1)
        with self.assertRaisesRegex(DocumentError, "QUALIFIER_CONTINUATION_NOT_ESTABLISHED"):
            replay(first_page, ("Table 2 (continued)", HEADER, ROW), row_page=2)

    def test_source_caption_and_row_must_replay(self):
        pdf = PDFDocument(SHA, ("Table 1 Example Mineral Resource\n" + HEADER + "\n" + ROW,), "fixture")
        caption = (_line_span(tuple(pdf.pages[0].splitlines()), 1, 1),)
        with self.assertRaisesRegex(DocumentError, "QUALIFIER_ROW_DOES_NOT_REPLAY"):
            bind_statement_qualifiers(pdf, caption, physical_page=1, row_line=3, row_text="Total 120 800")

    def test_reported_announcement_and_estimate_date_remain_separate(self):
        report = replay((
            "Table 11 Statement of Mineral Resources", "Announced 7 June 2017 – 1% TREO lower cut-off grade",
            HEADER, ROW,
        ), last=2, row=4)
        self.assertEqual(report["roles"]["CUTOFF"]["value"]["amount"], "1")
        self.assertEqual(report["roles"]["ESTIMATE_EFFECTIVE_DATE"]["status"], "UNBOUND")

    def test_area_label_adjacency_preserves_estimate_day(self):
        report = replay(("Table 8: Area 1Mineral Resource Statement as of 15 October 2025", HEADER, ROW))
        self.assertEqual(report["roles"]["ESTIMATE_EFFECTIVE_DATE"]["value"]["date"], "2025-10-15")

    def test_a_dated_numbered_estimate_caption_preserves_month_precision(self):
        caption = "Table 1 – Aileron Project Inferred Mineral Resource Estimate (April 2026)1"
        report = replay((caption, HEADER, ROW))
        self.assertEqual(report["roles"]["ESTIMATE_EFFECTIVE_DATE"]["value"], {
            "date": "2026-04", "precision": "MONTH", "as_reported": "April 2026",
        })
        for unclear in (
            "Table 1 Mineral Resource Estimate (April 2026 publication)",
            "Table 1 Mineral Resource Estimate (April 2026) revised",
            "Table 1 Ore Reserve and Mineral Resource Estimate (April 2026)",
            "Table 1 Published Mineral Resource Estimate (April 2026)",
            "Figure 1 Mineral Resource Estimate (April 2026)",
            "News about the Mineral Resource Estimate (April 2026)",
        ):
            with self.subTest(unclear=unclear):
                self.assertIsNone(reported_estimate_caption_date(unclear))

    def test_threshold_equality_disagreement_is_retained(self):
        report = replay((
            "Table 1 Mineral Resource Estimate, P2O5≥2.5%", HEADER, ROW.replace("(1)", ""),
            "Notes:", "1. Mineral Resource is reported from all blocks, classified as either Indicated or Inferred, "
            "where interpolated block grade is >2.5%P2O5",
        ))
        cutoff = report["roles"]["CUTOFF"]
        self.assertEqual(cutoff["status"], "CONFLICT")
        self.assertEqual({item["value"]["operator"] for item in cutoff["alternatives"]}, {">", "≥"})

    def test_economic_cutoff_does_not_turn_into_grade_equivalence(self):
        raw = "Block cut-off grade (cog) = US$30/t (~350ppm TREO-CeO2)"
        self.assertEqual(reported_cutoff_values(raw), (
            {"kind": "ECONOMIC", "amount": "30", "unit": "USD/t", "analyte": None, "operator": ""},
        ))
        self.assertEqual(reported_cutoff_values("reported above a 430-ppm NdPr cut-off")[0]["analyte"], "NdPr")
        mreo, = reported_cutoff_values("Inferred blocks reported above a 570-ppm MREO cut-off grade")
        self.assertEqual(mreo, {
            "kind": "GRADE", "amount": "570", "unit": "ppm", "analyte": "MREO", "operator": ">",
        })
        self.assertEqual(primary_treo_cutoff_issue(mreo["analyte"], mreo["unit"], mreo["amount"], r1_v2=True),
                         ("REJECTED", "EXACT_PRIMARY_TREO_CUTOFF_REQUIRED"))
        self.assertEqual(reported_cutoff_values("Mineral Resource Estimate, P2O5≥2.5%")[0]["operator"], "≥")
        self.assertEqual(reported_cutoff_values("cut-off of 350 ppm TREO excluding cerium oxide"), ())
        self.assertEqual(reported_cutoff_values("325 ppm TREO (TREO minus cerium oxide) cut-off"), ())

    def test_geometry_cutoff_preserves_reported_magnetic_oxide_basis(self):
        lines = (
            "Table 1: Example Inferred Mineral Resource, 26 November 2026.",
            HEADER,
            "Total Inferred     205     2,100",
            "Notes:",
            "1. Inferred blocks reported above a 570-ppm MREO cut-off grade within an optimised pit shell.",
            "2. Individual rare earth oxide grades are reported in Table 2.",
        )
        self.assertEqual(reported_table_cutoff(("\n".join(lines),), (_line_span(lines, 1, 1),), "Total Inferred"),
                         ("570 ppm MREO", "PDF page 1, line 5"))


if __name__ == "__main__":
    unittest.main()
