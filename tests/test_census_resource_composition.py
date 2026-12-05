"""Read raw oxide shares of TREO independently from basket price shares."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from au_ree_v3.census_native_magnet_groups import (
    classified_magnet_group_facts, read_classified_magnet_group, read_magnet_resource_summary, read_native_magnet_group,
    resource_group_temporal,
)
from au_ree_v3.census_display_oxide_geometry import basket_oxide_facts
from au_ree_v3.census_display_statement_context import reviewed_ore_oxide_percent_facts
from au_ree_v3.census_resource_quantity_lanes import read_panel_cells
from au_ree_v3.classified_oxide_mass import HEADER, JUPITER_REVIEW, UNITS
from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_attribute_geometry import _printed_group_panel, _printed_total_magnet, _reported_group_values
from au_ree_v3.resource_table_binding import Span
from au_ree_v3.table_geometry import PositionedText


class PrintedResourceSummaryTests(unittest.TestCase):
    sha = "e" * 64

    def document(self, *, reference_mass="42.81", species="Dy2O3", move_group=False, reference_class="Measured"):
        def line(*parts):
            return "".join(part.ljust(18) for part in parts).rstrip()

        scope = "The Example Mineral Resource is detailed in the table below."
        caption = "Table 2. Example Mineral Resource as at 12 December 2016"
        cutoff = "Notes: No cut-off grade has been applied to the estimate."
        definition = "2 MREO (being a subset of TREO) is the sum of Pr6O11, Nd2O3, Tb4O7, Dy2O3."
        summary = "\n".join((
            line("Resource", "Tonnes", "TREO1", "", "MREO2"), line("Category", "(Mt)", "(ppm)", "", "(ppm)"),
            line("1660") if move_group else line("", "", "", "", "1660"), "Measured",
            line("", "42.81", "7,400", "Pr6O11", "Nd2O3", "Tb4O7", species),
            line("", "", "", "340", "1,100", "30", "190"), definition,
        ))
        reference = "\n".join((caption, line("Classification", "Tonnes", "TREO"), line("", "(Mt)", "(%)"),
                               line(reference_class, reference_mass, "0.74"), cutoff))
        anchors = {role: {"page": page, "quote": quote, "locator": f"PDF page {page}, line {row}"}
                   for role, page, row, quote in (("scope_link", 1, 1, scope), ("dated_scope", 3, 1, caption),
                                                  ("cutoff", 3, 5, cutoff), ("definition", 2, 7, definition))}
        review = {"source_sha256": self.sha, "physical_page": 2, "tiers": [1, 2], "reference_tiers": [2, 3],
                  "definition_line": 7, "reference_grade_unit": "%", "anchors": anchors,
                  "rows": [{"category": "Measured", "category_line": 4, "control_line": 5, "group_line": 3,
                            "component_line": 6, "reference_line": 4}]}
        return PDFDocument(self.sha, (scope, summary, reference), "original-layout"), review

    def test_reads_printed_group_above_class_and_reconciles_treo_units(self):
        reading, = read_magnet_resource_summary(*self.document())
        span, category, witness = reading
        self.assertEqual((span.text, span.line, category), ("1660", 3, "Measured"))
        self.assertEqual([s["text"] for s in witness["resource_summary_controls"]], ["42.81", "7,400"])
        self.assertEqual([s["text"] for s in witness["dated_reference_controls"]], ["42.81", "0.74"])

    def test_rejects_a_different_class_scope_component_or_lane(self):
        cases = ({"reference_mass": "32.37"}, {"species": "Eu2O3"}, {"move_group": True}, {"reference_class": "Inferred"})
        for overrides in cases:
            with self.subTest(overrides=overrides):
                self.assertEqual(read_magnet_resource_summary(*self.document(**overrides)), ())


class ClassifiedMagnetGroupTests(unittest.TestCase):
    review = JUPITER_REVIEW
    definition = "MREO means Magnet Rare Earth Oxides and comprises Pr₆O₁₁, Nd₂O₃, Tb₄O₇ and Dy₂O₃."

    def document(self, *, definition=None, unit="ppm"):
        review = self.review
        pages = [""] * review["dry_basis_witness"]["physical_page"]
        for key in ("scope_witness", "dry_basis_witness"):
            witness = review[key]
            pages[witness["physical_page"] - 1] = witness["quote"]
        magnet = HEADER.index("MREO")
        units = list(UNITS)
        units[magnet] = unit

        def line(tokens):
            return "".join(token.ljust(10) for token in tokens)

        def row(cutoff, value):
            return line([cutoff, "100", "800", value] + ["20"] * (len(HEADER) - 4))

        pages[review["physical_page"] - 1] = "\n".join((
            review["caption"], line(HEADER), line(units),
            "Indicated Resources", row("800", "999"), row("1000", "420"),
            "Inferred Resources", row("1000", "380"), review["precision_quote"], definition or self.definition,
        ))
        return PDFDocument(review["source_sha256"], tuple(pages), "original-layout")

    def test_reads_separate_categories_at_the_reviewed_cutoff(self):
        results = read_classified_magnet_group(self.document(), self.review)
        self.assertEqual([(reading.text, tuple(map(str, interval)), category) for reading, interval, category, _, _ in results],
                         [("420", ("415", "425"), "INDICATED_ONLY"), ("380", ("375", "385"), "INFERRED_ONLY")])
        self.assertEqual({result[-1]["group_definition"]["quote"] for result in results}, {self.definition})

    def test_refuses_different_physical_units_or_group_definition(self):
        self.assertEqual(read_classified_magnet_group(self.document(definition=self.definition.replace("Dy₂O₃", "Eu₂O₃")),
                                                     self.review), ())
        with self.assertRaises(ValueError):
            read_classified_magnet_group(self.document(unit="%"), self.review)

    def test_accepts_only_the_same_statement_cutoff_and_public_capture(self):
        review = self.review
        sha = review["source_sha256"]
        edition = {"sha256": sha, "receipt_sha256": review["source_capture_sha256"], "final_url": "https://example.org/report.pdf"}
        project = SimpleNamespace(project_id=review["project_id"])
        parent = {"evidence": {"sha256": sha}, "scope": review["scope"], "category": review["category"],
                  "statement_date": review["effective_date"], "statement_id": "parent"}
        base = {**parent, "value": "1000", "unit": "ppm", "basis": "TREO"}
        approved = SimpleNamespace(status="ELIGIBLE", publication_date="2026-10-12", decision_id="source-decision")
        survey = SimpleNamespace(document=lambda _: self.document())
        for capture, cutoff, status, count in (
            (edition, base, approved, 2), (edition, {**base, "statement_id": "wrong"}, approved, 0),
            (edition, {**base, "value": "800"}, approved, 0), (edition, base, None, 0),
            ({**edition, "receipt_sha256": "wrong"}, base, approved, 0),
        ):
            with self.subTest(capture=capture, cutoff=cutoff, temporal=status):
                with patch("au_ree_v3.census_native_magnet_groups.resource_group_temporal", return_value=(status, {})):
                    entries = {"mre_scope": [parent], "mre_cutoff": [cutoff]}
                    result = list(classified_magnet_group_facts(entries, project, {sha: capture}, survey, {}, "2026-12-01"))
                self.assertEqual(len(result), count)


class ResourceCompositionTests(unittest.TestCase):
    header = "Element    Price US$/kg    % of TREO    Basket Price US$/Kg    % of Basket Price"
    before = ("Table 1. Example Project Mineral Resource Estimate, P2O5≥2.5%\n"
              "The contents of the resource are reported in the table.\n"
              "The oxide content at Example Project is consistent with the selection for the Project as shown below:\n"
              "Table 2. Mineral Resource-Based Basket Price\n")

    def recover(self, *pages):
        source = "a" * 64
        project = SimpleNamespace(name="Example Project")
        edition = {"sha256": source, "final_url": "https://issuer.example/resource.pdf"}
        temporal = SimpleNamespace(decision_id="b" * 64, publication_date="2026-06-01")
        document = PDFDocument(source, pages, "synthetic")
        return tuple(basket_oxide_facts(project, edition, temporal, document, {"el_la2o3", "el_y2o3"}))

    def test_number_is_read_from_treo_share_column_on_both_pages(self):
        first = self.before + self.header + "\nLa2O3    1.1    24.1%    0.3    0.8%"
        following = self.header + "\nY2O3    10.0    2.7%    0.3    0.8%\nTotal Basket Price"
        readings = self.recover(first, following)
        self.assertEqual([(field, value, proof["page"], extra["unit"]) for field, value, proof, extra in readings],
                         [("el_la2o3", "24.1", 1, "% of TREO"), ("el_y2o3", "2.7", 2, "% of TREO")])
        self.assertTrue(all(extra["material"] == "REPORTED_TREO" for _, _, _, extra in readings))

    def test_unbound_or_ambiguous_percentage_is_not_used(self):
        row = "La2O3    1.1    24.1%    0.3    0.8%"
        wrong_scope = self.before.replace("Example Project is consistent", "Another Project is consistent")
        for native in (
            wrong_scope + self.header + "\n" + row + "\nTotal Basket Price",
            self.before + self.header.replace("% of TREO", "% of Basket Price") + "\n" + row + "\nTotal Basket Price",
            self.before + self.header + "\n" + row + "\n" + row.replace("24.1", "24.2") + "\nTotal Basket Price",
            self.before + self.header + "\n" + row,
        ):
            self.assertEqual(self.recover(native), ())

    def test_printed_combined_magnet_grade_keeps_the_ratio_and_other_tiers_separate(self):
        caption = "Table 1: Example Project Mineral Resource Estimate at 1,000ppm TREO"
        reference = {"page": 1, "quote": "Total 682 1,338 307 22.9%"}
        pad = lambda *cells: "".join(cell.ljust(14) for cell in cells).rstrip()
        lines = [
            "MagREO (Magnetic Rare Earth Oxide) = Pr6O11 + Nd2O3 + Tb4O7 + Dy2O3",
            caption, "",
            pad("", "", "Tonnes", "TREO", "MREO", "MREO/TREO"),
            pad("Prospect", "Category"),
            pad("", "", "(Mt)", "(ppm)", "(ppm)", "(%)"),
            pad("", "Indicated"),
            pad("Total", "", "682", "1,338", "307", "22.9%"),
            pad("", "& Inferred"),
        ]
        witness = {"physical_page": 1, "line": 2, "text": caption, "locator": "PDF page 1, line 2"}
        project = SimpleNamespace(name="Example Project", aliases=())

        def readback(native=lines, proof=reference, scope=project):
            return _printed_total_magnet(PDFDocument("a" * 64, ("\n".join(native),), "synthetic"),
                                         scope, proof, [witness])

        lanes, definition, _, row = readback()
        self.assertEqual(tuple(span.text for span in lanes[:3]), ("MREO", "(ppm)", "307"))
        self.assertEqual(tuple(span.text for span in lanes[3]), ("Indicated", "& Inferred"))
        self.assertIn("Tb4O7", definition.text)
        self.assertIn("22.9%", row.text)
        for old, new in (("Tb4O7", "Gd2O3"), ("Indicated", "Measured"), ("(ppm)", "(%)"),
                         ("307", "          307")):
            with self.subTest(old=old, new=new):
                self.assertIsNone(readback([line.replace(old, new) for line in lines]))
        self.assertIsNone(readback(proof={**reference, "quote": "Total 682 1,338 308 22.9%"}))
        self.assertIsNone(readback(scope=SimpleNamespace(name="Other Project", aliases=())))

    def test_scope_table_distinguishes_direct_dytb_share_from_magnet_grade(self):
        caption = SimpleNamespace(text="Table 1: Example Mineral Resources")
        panel = (
            ((0, "Table"), (1, "1:"), (2, "Example"), (3, "Mineral"), (4, "Resources")),
            ((4, "Permanent"), (5, "Magnet"), (6, "REOs")),
            ((3, "Perm"),),
            ((0, "Resource"), (1, "Tonnes"), (2, "TREO"), (4, "Nd2O3"), (5, "Pr6O11"), (6, "Tb4O7"),
             (7, "Dy2O3"), (8, "PermMag"), (9, "Tb+Dy")),
            ((3, "Mag"),),
            ((0, "Category"), (2, "ppm"), (4, "ppm"), (5, "ppm"), (6, "ppm"), (7, "ppm"),
             (8, "TREO"), (8.42, "%"), (9, "TREO"), (9.42, "%")),
            ((3, "ppm"),),
            ((0, "Inferred"), (3, "201"), (8, "26%"), (9, "4.3%")),
            ((0, "Indicated"), (3, "225"), (8, "26%"), (9, "4.2%")),
            ((0, "Measured"), (3, "263"), (8, "26%"), (9, "4.6%")),
            ((0, "Totals"), (3, "221"), (8, "26%"), (9, "4.3%")),
        )

        def read(raw):
            words = tuple(tuple(PositionedText(term, (x * 20, i * 14, x * 20 + 9, i * 14 + 8))
                                for x, term in row) for i, row in enumerate(raw))
            reader = SimpleNamespace(word_lines=lambda _: words)
            reading = _printed_group_panel(reader, 1, caption)
            return {field: (value, units) for field, value, units, *_ in _reported_group_values(reading)} if reading else {}

        self.assertEqual(read(panel), {"magnet_reo": ("221", "ppm"), "hree_dytb": ("4.3", "% of TREO")})
        self.assertFalse(read((*panel[:8], ((0, "Partial"),), *panel[9:])))
        moved = (*panel[:-1], ((0, "Totals"), (3, "221"), (8, "26%"), (10, "4.3%")))
        self.assertEqual(read(moved), {"magnet_reo": ("221", "ppm")})
        wrong_lane = (*panel[:5], (*panel[5][:-2], (9, "ORE"), (9.42, "%")), *panel[6:])
        self.assertEqual(read(wrong_lane), {"magnet_reo": ("221", "ppm")})


SHA = "a" * 64
CAPTURE = "b" * 64


class NativeMagnetGroupTests(unittest.TestCase):
    caption = "Table 1: Example Project Mineral Resource Estimate"
    formula = "4 Total permanent magnet REO (MREO) = Total permanent magnet REOs (Pr6O11 + Nd2O3 + Tb4O7 + Dy2O3)"
    elements = "• Magnet Rare Earth Oxides (MREO) defined as Pr, Nd, Tb, Dy"

    @staticmethod
    def row(*columns):
        return "".join(column.ljust(16) for column in columns).rstrip()

    def read(self, *, header="MREO4", unit="(ppm)", definition=None, raw="110", rule_scope=None, proven_sha=SHA,
             treo_locator="PDF page 1, line 4, columns 17-19", shifted_unit=False, annual=False, annual_class="INFERRED_ONLY"):
        definition = self.formula if definition is None else definition
        pad = " " * 5 if shifted_unit else ""
        data = self.row("Inferred", "500", pad + raw, "16", "68", "23", "3.6")
        literal_definition = " ".join(definition.split())
        page = "\n".join((self.caption, self.row("Class", "TREO", header, "Pr6O11", "Nd2O3", "Dy2O3", "Tb4O7"),
                          self.row("", "ppm", pad + unit, "ppm", "ppm", "ppm", "ppm"), data, definition))
        case = {"source_sha256": SHA, "physical_page": 1, "scope": rule_scope or self.caption,
                "caption": self.caption, "caption_locator": "PDF page 1, line 1",
                "header_line": 2, "unit_line": 3, "data_rows": (4, 4),
                "definition_line": 5, "definition": literal_definition}
        if "\n" in definition:
            case["definition_locator"] = "PDF page 1, lines 5-6"
        grade = {"scope": self.caption, "basis": "TREO", "category": "INFERRED_ONLY", "material": "WHOLE_ORE",
                 "statement_id": "native-resource-statement", "raw_unit": "ppm", "raw_value": "500",
                 "evidence": {"sha256": proven_sha, "page": 1, "locator": treo_locator, "quote": " ".join(data.split())}}
        if annual:
            pdf = PDFDocument(SHA, (page,), "original-layout")
            panel = {"anchor": {"page": 1, "quote": self.caption, "locator": case["caption_locator"]},
                     "anchor_end": 1, "tiers": [2, 3], "alignment": "NEAREST_HEADER"}
            column = read_panel_cells(pdf, panel, "Inferred", 4, [("TREO", "ppm")])["TREO"]
            grade["category"] = annual_class
            grade["evidence"].update(quote="500", metadata={"column": column})
            case["annual_partition"] = True
        return read_native_magnet_group(PDFDocument(SHA, (page,), "original-layout"), case, grade)

    def test_numbered_group_keeps_its_exact_formula_and_native_unit(self):
        value, proof = self.read()
        self.assertEqual((value.text, proof["unit_anchor"]["text"]), ("110", "(ppm)"))
        self.assertEqual(proof["group_definition"]["quote"], self.formula)
        self.assertEqual(proof["group_definition"]["mode"], "PRINTED_OXIDE_FORMULAS")

    def test_numbered_oxide_definition_on_a_separate_line_uses_the_printed_unit_rail(self):
        definition = "4\nTotal magnet REO (MREO) = (Pr6O11 + Nd2O3 + Tb4O7 + Dy2O3)"
        value, proof = self.read(definition=definition, shifted_unit=True)
        self.assertEqual(value.text, "110")
        self.assertEqual(proof["group_definition"]["locator"], "PDF page 1, lines 5-6")
        self.assertIsNone(self.read(definition=definition.replace("Dy2O3", "Eu2O3"), shifted_unit=True))
        self.assertIsNone(self.read(definition=definition.replace("4\n", "3\n"), shifted_unit=True))

    def test_wrong_footnote_unit_scope_or_non_adjacent_grade_is_refused(self):
        for case in ({"header": "MREO3"}, {"header": "MREO ratio"}, {"unit": "%"},
                     {"definition": self.formula.replace("Dy2O3", "Gd2O3")},
                     {"rule_scope": "Another deposit"}, {"proven_sha": CAPTURE},
                     {"treo_locator": "PDF page 1, line 4, columns 33-35"}):
            with self.subTest(case=case):
                self.assertIsNone(self.read(**case))

    def test_element_definition_requires_compatible_same_row_oxide_operands(self):
        value, proof = self.read(header="MREO", definition=self.elements)
        self.assertEqual(value.text, "110")
        chemistry = proof["group_definition"]
        self.assertEqual(chemistry["mode"], "PRINTED_ELEMENT_DEFINITION_WITH_SAME_ROW_OXIDES")
        self.assertEqual({item[0]["text"] for item in chemistry["components"]}, {"Pr6O11", "Nd2O3", "Dy2O3", "Tb4O7"})
        self.assertIsNone(self.read(header="MREO", definition=self.elements, raw="170"))

    def test_scalar_annual_grade_requires_the_same_native_row_class_and_oxide_partition(self):
        actual, proof = self.read(header="MREO", definition=self.elements, annual=True)
        self.assertEqual(actual.text, "110")
        self.assertEqual(proof["group_definition"]["mode"], "PRINTED_ELEMENT_DEFINITION_WITH_SAME_ROW_OXIDES")
        self.assertIsNone(self.read(header="MREO", definition=self.elements, annual=True, annual_class="INDICATED_ONLY"))
        self.assertIsNone(self.read(header="MREO", definition=self.elements, annual=True, raw="170"))

    def test_missing_publisher_record_uses_only_replayed_public_capture_time(self):
        publisher = "c" * 64
        claims = [{"kind": "ARCHIVED_PUBLIC_CAPTURE", "reference_sha256": CAPTURE},
                  {"kind": "PUBLISHER_EDITION_RECORD", "reference_sha256": publisher}]
        edition = {"sha256": SHA, "receipt_sha256": CAPTURE, "acquired_at": "2026-11-29T18:00:00+00:00",
                   "reacquired_at": None, "temporal_evidence": claims}
        cas = SimpleNamespace(path=lambda _: SimpleNamespace(is_file=lambda: False))
        survey = SimpleNamespace(cas=cas, research_timezone=ZoneInfo("Asia/Taipei"))
        capture = TemporalEvidence(SHA, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-30", f"sha256:{CAPTURE}", CAPTURE)
        with patch("au_ree_v3.census_native_magnet_groups.validate_edition_proofs", return_value=(capture,)) as replay:
            result, trace = resource_group_temporal(edition, survey, {}, "2026-12-01")
            self.assertEqual((result.status, result.earliest_proven_public_date), ("ELIGIBLE", "2026-11-30"))
            self.assertIsNone(result.publication_date)
            self.assertEqual(trace["unavailable_publisher_evidence"], [publisher])
            replay.assert_called_once_with(cas, {**edition, "temporal_evidence": claims[:1]}, survey.research_timezone)
            early, _ = resource_group_temporal(edition, survey, {}, "2026-11-29")
            self.assertNotEqual(early.status, "ELIGIBLE")
            replay.side_effect = ValueError("Mismatched original receipt")
            self.assertEqual(resource_group_temporal(edition, survey, {}, "2026-12-01"), (None, {}))


class ReviewedOreOxideTests(unittest.TestCase):
    def test_requires_an_exact_whole_ore_row_and_literal_oxide_grade(self):
        edition = {"sha256": SHA, "receipt_sha256": CAPTURE}
        scope = "Table 1: Example Project Mineral Resource"
        row = {"physical_page": 1, "locator": "PDF page 1, line 3", "text": "Total 40 0.20 0.11"}
        value = {"text": "0.20", "locator": "PDF page 1, line 3, columns 20-23"}
        record = {"source_sha256": SHA, "variable": "grade", "chemical_basis": "TREO", "native_unit": "%",
                  "display_context": {"material_basis": "WHOLE_ORE"}, "display_scope": scope,
                  "row_anchor": row, "value_anchor": value, "candidate_id": "layout-review", "caption_anchors": ()}
        fact = {"origin": "AS_REPORTED_RESOURCE", "basis": "TREO", "raw_unit": "%", "raw_value": "0.20",
                "statement_id": "resource-row", "scope": scope, "category": "INFERRED_ONLY", "statement_date": "",
                "evidence": {**row, "sha256": SHA, "page": 1, "quote": row["text"], "locator": value["locator"],
                             "metadata": {"temporal_decision_id": "decision"}}}
        for header, material, fact_locator, allowed in (
            ("% Y2O3", "WHOLE_ORE", value["locator"], True),
            ("Y2O3 % of TREO", "WHOLE_ORE", value["locator"], False),
            ("% Y2O3", "CONCENTRATE", value["locator"], False),
            ("% Y2O3", "WHOLE_ORE", "PDF page 1, line 5, columns 20-23", False),
        ):
            with self.subTest(header=header, material=material, fact_locator=fact_locator):
                record["display_context"]["material_basis"] = material
                fact["evidence"]["locator"] = fact_locator
                part = SimpleNamespace(chemical_basis="Y2O3", variable="y2o3_ppm", unit="%",
                                       header=Span(1, 2, 32, 41, header), value=Span(1, 3, 33, 36, "0.11"),
                                       raw_rounding_interval=("0.105", "0.115"))
                native = SimpleNamespace(physical_page=1, row_line=3, cells=(part,))
                survey = SimpleNamespace(document=lambda _: object(), native_rows=lambda *args, **kwargs: (native,))
                with patch("au_ree_v3.census_display_statement_context.reviewed_resource_layouts",
                           return_value=((edition, record),)):
                    found = list(reviewed_ore_oxide_percent_facts(
                        {"inf_treo_grade": [fact]}, {}, None, {}, survey, {CAPTURE: SimpleNamespace(status="ELIGIBLE")}))
                self.assertEqual(bool(found), allowed)
                if found:
                    (field, number, proof, cells), = found
                    self.assertEqual((field, number, cells["unit"], cells["material"]), ("el_y2o3", "0.11", "%", "WHOLE_ORE"))
                    self.assertEqual(proof["metadata"]["reviewed_material_witness"]["candidate_id"], "layout-review")
