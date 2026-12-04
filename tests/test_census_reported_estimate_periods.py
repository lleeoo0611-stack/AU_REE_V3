from decimal import Decimal
import unittest

from au_ree_v3.census_reported_estimate_periods import _reported_period, _verified_panel
from au_ree_v3.documents import PDFDocument


class CensusReportedEstimatePeriods(unittest.TestCase):
    def test_linked_study_year_requires_its_own_table_and_resource_total(self):
        quote = ("Table 2 presents a JORC compliant Mineral Resource for the current Example orebodies that was "
                 "undertaken by Optiro Pty Ltd in 2021 (Optiro, 2021). Optiro estimated that the deposit "
                 "contained a total Mineral Resource of 818Mt at 1% total heavy mineral.")
        args = ("LINKED_ESTIMATE_YEAR", "Example", "Table 2 JORC Compliant Mineral Resource",
                {"total": (Decimal(818),)}, "2026-12-01")
        self.assertEqual(_reported_period(quote, *args)[:2], ("2021", "REPORTED_ESTIMATE_YEAR"))
        self.assertIsNone(_reported_period(quote.replace("Table 2", "Table 3"), *args))
        self.assertIsNone(_reported_period(quote.replace("818Mt", "819Mt"), *args))
        self.assertIsNone(_reported_period(quote.replace("2021", "2027"), *args))

    def test_preparation_month_keeps_month_precision_and_enforces_cutoff(self):
        quote = "The JORC 2012 Mineral Resource estimate for the Example main deposit was prepared in January 2021."
        args = ("PREPARED_MONTH", "Example", "", {})
        self.assertEqual(_reported_period(quote, *args, "2026-12-01")[:2], ("2021-01", "REPORTED_ESTIMATE_MONTH"))
        self.assertIsNone(_reported_period(quote, *args, "2021-01-01"))
        self.assertIsNone(_reported_period(quote.replace("prepared", "proposed"), *args, "2026-12-01"))

    def test_replayed_signature_does_not_cross_another_table(self):
        title = "Table 1: Example Mineral Resource Estimate"
        content = "\n".join((title, "", "Tonnes Grade", "Indicated   3   120", "Inferred   4   100", "Total   7   110"))
        pin = {"caption": {"page": 1, "quote": title, "locator": "PDF page 1, line 1"},
               "header": {"page": 1, "quote": "Tonnes Grade", "locator": "PDF page 1, line 3"}, "rows": [4, 6]}
        original = PDFDocument("a" * 64, (content,), "fixture")
        self.assertEqual(_verified_panel(original, pin)[1]["inferred"], (4, 100))
        changed = PDFDocument("b" * 64, (content.replace("\n\n", "\nTable 2: Different Resource Estimate\n"),), "fixture")
        with self.assertRaises(ValueError):
            _verified_panel(changed, pin)
