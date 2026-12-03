from types import SimpleNamespace
import unittest

from au_ree_v3.documents import PDFDocument
from au_ree_v3.issuer_title_schedule import historical_issuer_title_rows, quarterly_issuer_title_rows


class IssuerTitleScheduleTests(unittest.TestCase):
    project = SimpleNamespace(name="Bencubbin REE Project", developer="Example Metals Limited", listing_code="EML")
    temporal = SimpleNamespace(cutoff="2026-12-01", earliest_proven_public_date="2026-10-29")

    def document(self, *lines):
        return PDFDocument("a" * 64, ("\n".join(lines),), "test")

    def test_quarter_end_holding_excludes_an_application_and_other_scope(self):
        title = "Example Metals Limited – Activities Report for the Period ending 30 September 2026"
        body = ("Tenement Information (Listing Rule 5.3.3)",
                "Project        Tenement    Current Holding    Holder             Comments",
                "                            (%)",
                "Bencubbin      E70/4988    100                EML",
                "Bencubbin      E70/4989    pending            EML                Application",
                "Bencubbin NE   E70/4990    100                EML")
        rows = list(quarterly_issuer_title_rows(self.document(title, *body), self.project, self.temporal))
        title_id, day, quote, meta = rows[0]
        self.assertEqual(len(rows), 1)
        self.assertEqual((title_id, day, quote.text), ("E70/4988", "2026-09-30", "Bencubbin E70/4988 100 EML"))
        self.assertEqual(meta["role"], "ISSUER_REPORTED_TENEMENT_AS_OF_SCHEDULE")
        other = title.replace("Example Metals", "Unrelated Metals")
        future = title.replace("30 September 2026", "31 December 2026")
        for heading in (other, future):
            self.assertEqual(list(quarterly_issuer_title_rows(self.document(heading, *body), self.project, self.temporal)), [])

    def test_annual_holdings_are_historical_and_bound_to_the_native_reporting_date(self):
        doc = self.document("Example Metals Limited (ASX: EML)",
                            "Schedule of Tenements", "As at 31 December 2023",
                            "Property      Tenement     Location              Registered Owner      Ownership",
                            "Description",
                            "Bencubbin     E70/4988     Western Australia     Example Holdings      100%",
                            "Bencubbin     E70/4989     South Australia       Example Holdings      100%")
        (title, date, _, meta), = historical_issuer_title_rows(doc, self.project, self.temporal, ("Western Australia",))
        self.assertEqual((title, date, meta["role"]), ("E70/4988", "2023-12-31", "HISTORICAL_ISSUER_REPORTED_TENEMENT"))

    def test_relinquishment_requires_status_and_state_and_does_not_invent_a_date(self):
        doc = self.document("EXAMPLE METALS LIMITED AND CONTROLLED ENTITIES", "Schedule of Tenements",
                            "Holder                Project         Tenement     Location         Lease Status",
                            "                                                               Tasmania,",
                            "Test Title Pty Ltd    Bencubbin       EL32/2023    Australia        Relinquished/Forfeited",
                            "                                                               Tasmania,",
                            "Test Title Pty Ltd    Bencubbin       EL33/2023    Australia        Pending")
        (title, day, quote, meta), = historical_issuer_title_rows(doc, self.project, self.temporal, ("Tasmania",))
        self.assertEqual((title, day, meta["reported_status"]), ("EL32/2023", "", "Relinquished/Forfeited"))
        self.assertTrue(quote.text.startswith("Tasmania,"))
        self.assertEqual(list(historical_issuer_title_rows(doc, self.project, self.temporal, ("Western Australia",))), [])
