import copy
import unittest

from au_ree_v3.census_reported_group_lanes import _read_group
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
