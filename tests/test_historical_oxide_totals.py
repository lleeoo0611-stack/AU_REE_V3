"""Published historical totals stay isolated from the selected resource estimate."""
import unittest

from research.census_recovery.oxide_historical import historical_total


def printed_table(component="Gd2O3", amount="361"):
    def row(*cols):
        return "".join(f"{v:<21}" for v in cols).rstrip()

    return [
        "Table 6.5. Resources for the Northern and Eastern deposits at Mount Hill (using cut-off grade of",
        "3.5% TREO).",
        row("", "000 tonnes", "TREO%", f"{component} ppm"),
        "Northern deposit",
        row("Total", "1 000", "9.1", "450"),
        "Eastern deposit",
        row("Total", "3 000", "3.1", "330"),
        "Total TREO resource",
        row("Measured", "1 000", "8.0", "540"),
        row("Indicated", "2 000", "3.2", "300"),
        row("Inferred", "1 000", "4.0", "300"),
        row("Total", "4 000", "4.6", amount),
        "Source: Hill Mining Ltd.",
        "Resources: TREO resources (Table 6.5) at Mount             Other geological notes.",
        "Hill (as of 21st May 2018) to JORC Code standards         Unrelated material.",
    ]


class HistoricalOxideTotalTest(unittest.TestCase):
    def test_source_aggregate_is_neither_a_subtotal_nor_a_weighted_estimate(self):
        for basis in ("Gd2O3", "Nd2O3"):
            result = historical_total(printed_table(basis), 3, 8, "Mt Hill")
            self.assertEqual(result["basis"], basis)
            self.assertEqual(result["reading"]["text"], "361")
            self.assertEqual(result["reading"]["line"], 12)
            self.assertEqual(result["day"], "2018-05-21")
            self.assertEqual(result["mass_kt"], "4000")
            self.assertEqual(result["cutoff"], dict(amount="3.5", unit="%", analyte="TREO"))
            self.assertEqual(result["class_weighted"][0], "360")
        discrepant = historical_total(printed_table(amount="379"), 3, 8, "Mt Hill")
        self.assertFalse(discrepant["classes_reproduce_total"])
        self.assertEqual(discrepant["reading"]["text"], "379")

    def test_incomplete_or_wrong_tables_do_not_supply_a_value(self):
        page = "\n".join(printed_table())
        for old, new in (
            ("Gd2O3 ppm", "Gd ppm"), ("Gd2O3 ppm", "Gd2O3"),
            ("Total TREO resource", "Central deposit"), ("Indicated", "Probable"),
            ("4 000", "5 000"), ("May 2018", "May 2018 or July 2019"),
            ("Table 6.5)", "Table 6.3)"), ("at Mount Hill", "at Other Hill"),
            ("Source:", "Draft:"), ("Resources for", "Ore Reserves for"),
        ):
            with self.subTest(change=(old, new)):
                self.assertIsNone(historical_total(page.replace(old, new).splitlines(), 3, 8, "Mt Hill"))

    def test_linked_annual_summary_requires_same_subject_and_compatible_totals(self):
        from research.census_recovery.oxide_historical import matching_summary

        summary = "\n".join([
            "Employees      Mineral", "               Resource", "     157       Total Mt Hill",
            "               estimate increased", "               to 4,000kt at 4.6%",
            "               – a new contained", "               TREO of 184kt",
        ])
        panel = historical_total(printed_table(), 3, 8, "Mt Hill")
        matched, = matching_summary(summary, panel)
        self.assertEqual(matched["contained_kt"], "184")
        for old, new in (("Hill", "Other"), ("Resource", "Reserve"), ("4,000", "4,001"),
                         ("4.6%", "4.7%"), ("TREO", "MREO"), ("184kt", "191kt")):
            with self.subTest(change=(old, new)):
                self.assertFalse(list(matching_summary(summary.replace(old, new), panel)))
