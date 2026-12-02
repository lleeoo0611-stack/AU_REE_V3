from io import BytesIO
import unittest

from au_ree_v3.ocr_stage_audit import arithmetic_rows, missing_operand
from au_ree_v3.ocr_stage_variants import consensus_words, contrast_variant
from au_ree_v3.region_ocr import OCRImage, OCRWord


class OCRStageAuditTest(unittest.TestCase):
    def test_distinguishes_unbound_role_missing_as_printed_value_and_missing_unit(self):
        self.assertEqual(missing_operand('ore_mt',[])['reason'],'MISSING_REQUIRED_INPUT')
        self.assertEqual(missing_operand('ore_mt',[{'variable':None,'raw_token':'42.8'}])['reason'],'FIELD_BINDING_UNBOUND')
        partial = {'variable':'ore_mt','raw_token':'42.8','raw_unit':None,'bbox':(0,0,10,4)}
        self.assertEqual(missing_operand('ore_mt',[partial])['reason'],'UNIT_UNBOUND')
        self.assertEqual(missing_operand('ore_mt',[{**partial,'raw_token':''}])['reason'],'MISSING_REQUIRED_INPUT')

    def test_consensus_abstains_on_conflicting_recognitions(self):
        bounds = (1.,1.,8.,4.)
        def token(text):
            return OCRWord(text,'95',False,(1,1,1,1),bounds,(1,1,8,4))
        trial = [{'word_index':0,'accepted_lexical_read':True}]
        resolved,conflicts = consensus_words((token('42.81'),),(token('42.41'),),(token('42.81'),),trial,
                                               contrast_has_distinct_pixels=True)
        self.assertEqual((resolved[0].text,conflicts),('42.81',0))
        resolved,conflicts = consensus_words((token('42.81'),),(token('42.41'),),(token('42.81'),),trial,
                                               contrast_has_distinct_pixels=False)
        self.assertEqual((resolved,conflicts),((),1))

    def test_contrast_preserves_pixel_extent_and_source_coordinates(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow raster backend required')
        raw = Image.new('L',(12,6),color=220)
        raw.putpixel((4,3),24)
        stream = BytesIO()
        raw.save(stream,format='PNG')
        source = OCRImage(stream.getvalue(),(0.,0.,4.,2.),200,(0,0),(12,6))
        processed = contrast_variant(source)
        self.assertNotEqual(source.sha256,processed.sha256)
        self.assertEqual((processed.clip,processed.dpi,processed.raster_origin,processed.raster_size),
                         (source.clip,source.dpi,source.raster_origin,source.raster_size))

    def test_pass_not_applicable_and_blocked_operands_remain_distinct(self):
        region = {'source_sha256':'f'*64,'physical_page':2,'region_id':'a'*64}
        row = {'category':'INFERRED_ONLY','table_kind':'MINERAL_RESOURCE','row_label':'Inferred',
               'caption':'Mineral Resources','bbox':(0,0,60,60),'formal_admission':False,
               'cells':[{'variable':None,'raw_token':'5.2'}],
               'arithmetic':{'row_tonnes_grade_content':{'status':'BLOCKED','reason':'MISSING_REQUIRED_INPUT','missing':['grade']},
                             'class_total':{'status':'NOT_RUN','reason':'VALIDATION_NOT_RUN'},
                             'oxide_sum_treo':{'status':'PASS','reason':'ARITHMETIC'}}}
        checked = arithmetic_rows(region,{'rows':[row]})[0]['arithmetic']
        self.assertEqual(checked['row_tonnes_grade_content']['first_missing_operand']['reason'],'FIELD_BINDING_UNBOUND')
        self.assertIsNone(checked['class_total']['first_missing_operand'])
        self.assertIsNone(checked['oxide_sum_treo']['first_missing_operand'])


if __name__=='__main__':
    unittest.main()
