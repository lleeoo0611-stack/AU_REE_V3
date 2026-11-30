import json
from types import SimpleNamespace
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from au_ree_v3.ocr_benchmark import (
    VisibleLine, align_visible_lines, character_comparison, count_displaced_tokens, holdout_group, visible_lines,
)
from au_ree_v3.ocr_workload import load_regions


class RegionalOCRBenchmarkTest(unittest.TestCase):
    def test_unicode_errors_distinguish_chemistry_unit_and_separator(self):
        score = character_comparison('Nd₂O₃ 1,500 ppm', 'Nd2O3 1.500 pm')
        self.assertEqual(score['edit_distance'], 4)
        self.assertEqual(score['character_error_classes'], {'chemical_formula':2, 'decimal_or_thousands_separator':1, 'percent_or_ppm':1})

    def test_spatial_comparison_counts_values_detected_in_wrong_rows(self):
        reference = [VisibleLine('5.0', (10,10,20,16), True), VisibleLine('7.0', (10,22,20,28), True)]
        words = [SimpleNamespace(text='7.0',bbox=(10,10,20,16)), SimpleNamespace(text='5.0',bbox=(10,22,20,28))]
        discrepancies = [character_comparison(line.text,observed)['edit_distance']
                         for line,observed,_ in align_visible_lines(reference,words)]
        self.assertEqual(discrepancies, [1,1])

    def test_literal_same_number_in_a_different_column_is_a_layout_error(self):
        line = VisibleLine('10.5 22', (10,10,100,16), True, (('10.5',(10,10,20,16)),('22',(80,10,100,16))))
        result = [SimpleNamespace(text='10.5',bbox=(50,10,60,16)),SimpleNamespace(text='22',bbox=(80,10,100,16))]
        self.assertEqual(count_displaced_tokens(line,result),1)

    def test_native_glyph_reference_ignores_invisible_ocr_overlay(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest('PyMuPDF required to verify PDF paint operators')
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((15,40), 'Mineral Resource Total 5.0')
            page.insert_text((15,70), 'Hidden OCR text', render_mode=3)
            self.assertEqual([x.text for x in visible_lines(page, page.rect)], ['Mineral Resource Total 5.0'])

    def test_unbound_original_locator_uses_the_catalogued_evidence_reason(self):
        with TemporaryDirectory() as temp:
            scope = Path(temp) / 'missing_address.json'
            scope.write_text(json.dumps([{'source_sha256':None,'physical_page':None,'clip':None,
                                         'r84_cells':[['P1','ore_mt']]}]))
            rows, missing = load_regions([scope])
        self.assertFalse(rows)
        self.assertEqual(missing[0]['reason'], 'EVIDENCE_UNBOUND')

    def test_scope_groups_geometry_without_ingesting_reference_values(self):
        with TemporaryDirectory() as temp:
            scope = Path(temp) / 'regions.json'
            first = {'source_sha256':'a'*64,'physical_page':2,'clip':[1,2,3,4],
                     'v2_value':'777','r84_cells':[['P1','ore_mt']],'v2_locator_modes':['native_cell']}
            scope.write_text(json.dumps([first, {**first,'r84_cells':[['P1','treo_grade_pct']],
                                                       'v2_locator_modes':['reviewed_image_cell']}]))
            rows, missing = load_regions([scope])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0].cells,(('P1','ore_mt'),('P1','treo_grade_pct')))
        self.assertEqual(rows[0].origins,('native_cell','reviewed_image_cell'))
        self.assertEqual(missing,[])
        self.assertNotIn('777',str(rows))
        self.assertEqual(holdout_group('P1','A'),holdout_group('A','P1'))


if __name__ == '__main__':
    unittest.main()
