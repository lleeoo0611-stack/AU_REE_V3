"""The same number or the same physical layout cannot identify an estimate."""
from unittest import TestCase

from au_ree_v3.census_settlement import _register_tables
from au_ree_v3.resource_column_map import positioned_inline, resource_tables


def words(*lines):
    return [(70*x, 14*y, 70*x+32, 14*y+8, word)
            for y, line in enumerate(lines) for x, word in enumerate(line.split())]


class PrintedProvenance(TestCase):
    title = "Table 4: North Mineral Resource 2025"
    header = "Category Mt ppm"

    def parse(self, *next_page):
        first = words(self.title, self.header, "Indicated 5 400")
        return list(resource_tables("sha", [(1, first), (2, words(*next_page))]))

    def test_continued_caption_reconciles_only_its_own_rows(self):
        one, = self.parse(self.title + " (continued)", self.header, "Inferred 4 500", "Total 9 450")
        self.assertFalse(one["ambiguous"])
        self.assertEqual(one["reconciliation"]["status"], "PASS")
        for changed in ("Table 5: North Mineral Resource 2025", "Table 4: South Mineral Resource 2025",
                        "Table 4: North Mineral Resource 2026", "Table 4: North Ore Reserve 2025"):
            first, second = self.parse(changed + " (continued)", self.header, "Inferred 4 500", "Total 9 450")
            self.assertEqual([t["page"] for t in (first, second)], [1, 2])
            self.assertEqual({v["page"] for v in first["cells"]}, {1})

    def test_bare_page_is_diagnostic_and_misaligned_or_unclassified_rows_never_join(self):
        diagnostic, = self.parse("Inferred 4 500", "Total 9 450")
        self.assertTrue(diagnostic["ambiguous"])
        for unexpected in ("Deposit 4 500", "Total extra 4 500", "Inferred 4", "New deposit", "2026"):
            first, = self.parse(unexpected, "Total 9 450")
            self.assertEqual({v["page"] for v in first["cells"]}, {1})

    def test_mineral_mass_and_combined_species_have_no_ore_or_treo_role(self):
        for mineral in ("HM", "THM", "HM2", "VHM"):
            for analyte in ("TREO+Y2O3", "TREO−CeO2", "TREO+Y", "TREO/REO"):
                hdr = f"Classification Material {mineral} {analyte}"
                t, = resource_tables("sha", [(1, words(hdr, "Type Mt Mt ppm", "Inferred 90 4 450"))])
                self.assertEqual([c["role"] for c in t["cells"]], ["ore_mt", "", ""])

    def bind(self, *tables, field="inf_ore_mt", **overrides):
        attempt = dict(sha256="sha", page=3, candidate_value="45", unit="Mt", classification="Inferred",
                       quote="Inferred 45 500", physical_column={"stale": True})
        attempt.update(overrides)
        marks = {("P", field): {"binding_attempts": [attempt]}}
        _register_tables("P", [field], marks, {"sha": {}}, {"sha": tables}, {})
        return attempt.get("physical_column")

    def test_unique_literal_class_field_and_unit(self):
        col = dict(row_label="Inferred", column_label="Mt", value="45", page=3, quote="Inferred 45 500",
                   role="ore_mt", unit="Mt", classification="inferred")
        table = {"cells": [col]}
        self.assertEqual(self.bind(table), col)
        self.assertIsNone(self.bind(table, table))
        self.assertIsNone(self.bind(dict(table, ambiguous=True)))
        for mismatch in (dict(unit="kt"), dict(unit=None), dict(classification="Measured"),
                         dict(quote="Inferred 45 400"), dict(field="mi_ore_mt"), dict(field="inf_treo_kt")):
            self.assertIsNone(self.bind(table, **mismatch))

    def test_inline_requires_literal_number_and_role(self):
        text = "Inferred Mineral Resource of 45 Mt at 900 ppm TREO"
        col = dict(row_label="Inferred", column_label="ppm", value="45", page=3, quote=text,
                   role="treo_grade", unit="ppm", classification="inferred")
        table = dict(cells=[col], method="ocr")
        evidence = dict(quote=text, read_method=["ocr"])
        self.assertEqual(self.bind(table, **evidence)["binding"], "inline_label")
        self.assertIsNone(self.bind(table, field="inf_treo_grade", **evidence))
        self.assertIsNone(self.bind(table, quote=text))

    def test_ocr_control_uses_actual_word_coordinates_on_one_rail(self):
        phrase = "An Indicated Mineral Resource of 14 Mt at 560 ppm TREO"
        boxes = [(*w, "92.0") for w in words(phrase, "Indicated 14 560")]
        match = dict(read_method=["ocr"], classification="Indicated", unit="Mt", page=3, sha256="sha",
                     candidate_value="14", quote=phrase)
        ore = positioned_inline("mi_ore_mt", match, boxes)
        self.assertEqual(ore["bbox"], list(boxes[5][:4]))
        self.assertEqual((ore["method"], ore["confidence"], ore["line"]), ("ocr","92.0",1))
        grade = match | dict(unit="ppm", candidate_value="560")
        self.assertEqual(positioned_inline("mi_treo_grade", grade, boxes)["bbox"], list(boxes[8][:4]))
        for bad in (match | dict(quote=phrase + "x"), match | dict(read_method=["text_layer"]),
                    match | dict(unit="kt"), match | dict(candidate_value="4")):
            self.assertIsNone(positioned_inline("mi_ore_mt", bad, boxes))
        self.assertIsNone(positioned_inline("mi_ore_mt", match, [(*w,"90") for w in words(phrase, phrase)]))
        self.assertIsNone(positioned_inline("mi_ore_mt", match, words(phrase)))
