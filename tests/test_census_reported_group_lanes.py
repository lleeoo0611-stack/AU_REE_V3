import copy
import unittest

from au_ree_v3.census_reported_group_lanes import _crossfoot_facts, _print_cells, _read_group, _reported_class_subtotal, verify_printed_group
from au_ree_v3.documents import PDFDocument

SHA = "d" * 64


def ref(page, line, quote, **kw):
    return {"page": page, "locator": f"PDF page {page}, line {line}", "quote": quote, **kw}


def parent(scope, witness, **kwargs):
    proof = {**witness, "sha256": SHA, "locator": witness.get("entry_locator", witness["locator"])}
    return {"scope": scope, "category": "TOTAL", "statement_id": "example-statement",
            "basis": "TREO", "raw_unit": "ppm", "material": "WHOLE_ORE", "evidence": proof, **kwargs}


def row(*terms):
    return "".join(term.ljust(19) for term in terms).rstrip()


class ReportedGroupLanesTests(unittest.TestCase):
    def test_ndpr_share_requires_matching_scope_heavy_mineral_basis_cutoff_and_printed_components(self):
        caption = "Table 6: Example Mineral Resource for MIN1"
        summary = ("The heavy mineral (HM) grade of the updated MIN1 Mineral Resource is 4.0% and includes 1.4% "
                   "total rare earth oxides (TREO), comprising 18.2% neodymium/praseodymium (NdPr) oxide.")
        basis = "% of Total HM"
        cutoff = "Mineral Resource reported above a cut-off grade of 1.0% total HM."
        grid = "\n".join((caption, "   " + basis, row("Class", "Pr6O11", "Nd2O3", "TREO"),
                          row("Total", "0.055", "0.20", "1.4"), cutoff))
        binding = {
            "source_sha256": SHA, "parent_field": "mre_scope", "scope": caption, "category": "TOTAL",
            "quantity": "HM_NDPR_SHARE_OF_TREO", "parent": ref(2, 1, caption), "definition": ref(1, 1, summary),
            "shared_unit": ref(2, 2, basis), "cutoff": ref(2, 5, cutoff), "heading_line": 3, "total_row": 4,
        }
        entries = {
            "mre_scope": [parent(caption, binding["parent"])], "mre_cutoff": [parent(caption, binding["cutoff"])],
            "mre_date": [parent(caption, binding["parent"], statement_date="2025-12-31")],
        }
        document = PDFDocument(SHA, (summary, grid), "native-layout")
        result = _crossfoot_facts(document, entries, binding)[2]
        self.assertEqual((result[0], result[2]), ("18.2", ("18.15", "18.25")))
        self.assertEqual(result[3]["bound_estimate_date"], "2025-12-31")
        for before, after in (("0.20", "0.30"), (basis, "% of ore"), ("Total", "Inferred")):
            changed_grid = grid.replace(before, after) if before != "Total" else grid.replace(row("Total", "0.055", "0.20", "1.4"),
                                                                                  row("Inferred", "0.055", "0.20", "1.4"))
            with self.subTest(after=after), self.assertRaises(ValueError):
                _crossfoot_facts(PDFDocument(SHA, (summary, changed_grid), "native-layout"), entries, binding)
        changed_binding = {**binding, "definition": ref(1, 1, summary.replace("MIN1", "MIN2"))}
        with self.assertRaises(ValueError):
            _crossfoot_facts(PDFDocument(SHA, (changed_binding["definition"]["quote"], grid), "native-layout"), entries, changed_binding)
        with self.assertRaises(ValueError):
            _crossfoot_facts(document, {**entries, "mre_cutoff": []}, binding)

    def test_reported_class_subtotal_checks_class_units_cutoff_and_estimate_scope(self):
        caption = "Table 1: Updated Example Mineral Resource Estimate by classification at a 300ppm TREO lower cut-off grade."
        summary = "Measured and Indicated Resources total 15.4Mt @ 500ppm TREO."
        citation = "1 Refer ASX Announcement dated 3 October 2026."
        binding = {"caption": ref(1, 1, caption), "summary": ref(1, 8, summary), "citation": ref(1, 9, citation),
                   "header_line": 2, "rows": [3, 4, 5, 6]}
        parent_row = {"statement_date": "2026-10-03", "scope": "MINERAL RESOURCE STATEMENT – EXAMPLE", "value": "3.987"}
        cutoff = {"quote": "Mineral Resource Estimate for Example of 19.4 Mt at 500 ppm TREO.",
                  "metadata": {"cutoff": {"amount": "300", "unit": "ppm", "analyte": "TREO"}}}
        grid = "\n".join((caption, row("Classification", "Tonnes (Mt)", "TREO (ppm)"),
                          row("Measured", "5.3", "501"), row("Indicated", "10.1", "500"),
                          row("Inferred", "4.0", "600"), row("Total", "19.4", "523"), "", summary, citation))
        output = _reported_class_subtotal(PDFDocument(SHA, (grid,), "native-layout"), binding, parent_row, cutoff)
        self.assertEqual((output[0], output[2]), ("15.4", ("15.35", "15.45")))
        for pinned, before, after in (("caption", "Example", "Other"), ("caption", "300ppm", "400ppm"),
                                       ("citation", "3 October", "4 October")):
            changed = copy.deepcopy(binding)
            changed[pinned]["quote"] = changed[pinned]["quote"].replace(before, after)
            with self.subTest(after=after):
                self.assertIsNone(_reported_class_subtotal(
                    PDFDocument(SHA, (grid.replace(before, after),), "native-layout"), changed, parent_row, cutoff))
        for before, after in (("Tonnes (Mt)", "Tonnes (kt)"), ("Indicated", "Probable"), ("10.1", "11.1"),
                              ("\n\n" + summary, "\nTable 2: Ore Reserve\n" + summary)):
            with self.subTest(after=after), self.assertRaises(ValueError):
                altered = grid.replace(before, after, 1)
                _reported_class_subtotal(PDFDocument(SHA, (altered,), "native-layout"), binding, parent_row, cutoff)

    def test_share_uses_treo_denominator_and_propagates_reported_precision(self):
        self.assertEqual(verify_printed_group("25.3", ["35", "132", "19", "4"], "751"), ("25.25", "25.35"))
        self.assertEqual(verify_printed_group("192", ["154.7", "37.4"]), ("191.5", "192.5"))
        for number, values, treo in (("25.3", ["35", "132", "19", "4"], "493"),
                                     ("233", ["13.3", "154.7", "34.9", "5.9"], None),
                                     ("25.3", ["35", "132", "19", "4"], "0"),
                                     ("25.3", ["35", "132", "19", "-4"], "751")):
            with self.subTest(number=number, values=values, treo=treo), self.assertRaises(ValueError):
                verify_printed_group(number, values, treo)

    def test_continued_panel_rejects_reserve_boundary_and_other_jorc_rows(self):
        caption = "Summary of Global Mineral Resources continued"
        grid = "\n".join((caption, row("Category", "Dy2O3", "Tb4O7"), row("", "ppm", "ppm"),
                          "", row("Grand Total", "19", "4")))
        pin = {"anchor": ref(1, 1, caption), "anchor_end": 1, "tiers": (2, 3)}
        required = (("Dy2O3", "ppm"), ("Tb4O7", "ppm"))
        doc = PDFDocument(SHA, (grid,), "native-layout")
        self.assertEqual(_print_cells(doc, pin, "Grand Total", 5, required)["Dy2O3"]["literal"], "19")
        with self.assertRaises(ValueError):
            _print_cells(doc, pin, "Inferred", 5, required)
        for changed in (grid.replace("\n\n", "\nTable 3: Ore Reserve\n"), grid.replace("ppm", "t")):
            with self.assertRaises(ValueError):
                _print_cells(PDFDocument(SHA, (changed,), "native-layout"), pin, "Grand Total", 5, required)

    def test_merged_inline_headers_keep_reported_base_case_separate(self):
        caption = "Table 5: Example Inferred Mineral Resource sensitivity"
        printed = "570 (reported) 671 2,058"
        witness = ref(1, 3, printed, entry_locator="PDF page 1, line 3, columns 39-43")
        definition = ref(2, 1, "NdPr = Nd2O3 + Pr6O11")
        binding = {"field": "ndpr", "source_sha256": SHA, "scope": caption, "parent_field": "inf_treo_grade",
                   "relationship": "CLASSIFIED_ROW", "parent": witness, "caption": ref(1, 1, caption),
                   "definition": definition, "lane": {"heading": [2, "NdPr (ppm)"], "unit": "ppm", "row": 3}}
        item = parent(caption, witness)
        item["category"] = "INFERRED_ONLY"
        data = {"inf_treo_grade": [item]}
        text = "\n".join((caption, "                   NdPr (ppm) TREO (ppm)", row("570 (reported)", "671", "2,058")))
        doc = PDFDocument(SHA, (text, definition["quote"]), "native-layout")
        result = _read_group(doc, data, binding)
        self.assertEqual((result[2][0], result[3][0]), ("671", "INFERRED_ONLY"))
        item["evidence"]["quote"] = printed.replace("570", "500")
        self.assertIsNone(_read_group(doc, data, binding))

    def test_cross_page_total_requires_same_named_cutoff_and_printed_values(self):
        before = "Table 4: Summary of Example Resources at 0.20% TREO Cut-off."
        after = before.replace("Table 4", "Table 9")
        total = "TOTAL 29.98 1.04 29 312,300 89,300"
        bound = ref(1, 1, before)
        data = {"mre_scope": [parent(before, bound)]}
        binding = {"field": "ndpr", "source_sha256": SHA, "scope": before, "parent_field": "mre_scope",
                   "relationship": "EQUIVALENT_TOTAL", "parent": bound, "caption": ref(2, 1, after),
                   "parent_total": ref(1, 2, total),
                   "lane": {"heading": [2, "Nd2O3+Pr6O11"], "unit": "kg/t", "unit_line": 3, "row": 4}}
        current = "\n".join((after, row("Class", "Mt", "TREO", "Nd2O3+Pr6O11", "Ratio", "TREO", "NdPr"),
                             row("", "Mt", "%", "(kg/t)", "%", "t", "t"),
                             row("TOTAL", "29.98", "1.04", "2.9", "29", "312,300", "89,300")))
        document = PDFDocument(SHA, (before + "\n" + total, current), "native-layout")
        self.assertEqual(_read_group(document, data, binding)[2][0], "2.9")
        for change, alteration in (("0.20", "0.40"), ("89,300", "81,300")):
            with self.subTest(change=change):
                changed = current.replace(change, alteration)
                altered = copy.deepcopy(binding)
                altered["caption"]["quote"] = after.replace(change, alteration)
                document = PDFDocument(SHA, (before + "\n" + total, changed), "native-layout")
                self.assertIsNone(_read_group(document, data, altered))

    def test_adjacent_summary_requires_both_original_components_and_compatible_precision(self):
        title = "Yttria REE Mineral Resource Estimate in accordance with the JORC (2012) Code"
        witness = ref(1, 1, title)
        definition = ref(1, 7, "• Magnet Rare Earth Oxides (MREO) defined as Pr, Nd, Tb, Dy")
        total = ref(1, 4, "Total 15.0 15 64 24 3.7")
        data = {"mre_scope": [parent(title, witness)]}
        scope = {"field": "hree_dytb", "source_sha256": SHA, "scope": title, "parent_field": "mre_scope",
                 "relationship": "TOTAL_SUMMARY", "parent": witness, "caption": witness, "definition": definition,
                 "parent_total": total, "grade_header": 2, "grade_units": 3, "total_row": 4,
                 "lane": {"heading": [5, "Dy-Tb"], "unit": "ppm", "row": 6}}
        grid = "\n".join((title, row("Category", "Tonnes", "Pr6O11", "Nd2O3", "Dy2O3", "Tb4O7"),
                          row("", "Mt", "ppm", "ppm", "ppm", "ppm"),
                          row("Total", "15.0", "15", "64", "24", "3.7"), row("", "", "Pr-Nd", "Dy-Tb"),
                          row("", "", "79ppm", "27.7ppm"), definition["quote"]))
        document = PDFDocument(SHA, (grid,), "native-layout")
        result = _read_group(document, data, scope)
        self.assertEqual(result[2][0], "27.7")
        self.assertEqual(result[3][0], "TOTAL")
        self.assertEqual(len(result[3][3]["component_grade_witnesses"]), 2)
        for field, replacement in (("27.7ppm", "79ppm"), ("Tb4O7", "Tb2O3"), ("Dy-Tb", "Dy-Tb ratio")):
            with self.subTest(field=field):
                altered = PDFDocument(SHA, (grid.replace(field, replacement),), "native-layout")
                self.assertIsNone(_read_group(altered, data, scope))
