"""Resource-only OCR metrics follow the local printed table type."""

from unittest import TestCase

from au_ree_v3.ocr_benchmark import VisibleLine
from au_ree_v3.ocr_resource_strata import _resource_row_caption


def printed(text, y):
    return VisibleLine(text, (20.0, y, 180.0, y + 10), False)


class LocalCorpusScopeTests(TestCase):
    def test_caption_does_not_label_reserves_on_resource_page(self):
        resource = printed("Table 1. Mineral Resource Estimate", 20)
        reserve = printed("Table D Ore Reserve Statement for Fungoni Project", 90)
        reserve_row = printed("Total* 12.3 2.3 19 480 3.9", 130)
        actual = _resource_row_caption(reserve_row.bbox, [resource, reserve, reserve_row])
        self.assertEqual(actual["kind"], "ORE_RESERVE")

    def test_exact_native_project_caption_qualifies_quantitative_row(self):
        heading = printed("Goschen Central: Mineral Resource", 20)
        row = printed("Total 620 2.2 21 4.2", 80)
        actual = _resource_row_caption(row.bbox, [heading, row])
        self.assertEqual(actual["kind"], "MINERAL_RESOURCE")
        self.assertEqual(actual["text"], heading.text)

    def test_narrative_resource_mention_does_not_establish_table(self):
        body = printed("Refer to the ASM Mineral Resource Estimate", 20)
        row = printed("Total 620 2.2 21 4.2", 80)
        self.assertIsNone(_resource_row_caption(row.bbox, [body, row]))
