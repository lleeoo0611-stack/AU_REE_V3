"""Publication-scoped title and issuer evidence, including ambiguous negative controls."""

from dataclasses import dataclass
from types import SimpleNamespace as NS
from unittest import TestCase

from au_ree_v3.census_field_binding import corroborated_title_statements
from au_ree_v3.census_issuer_contacts import corroborated_company_sites


@dataclass(frozen=True)
class Project:
    name: str
    developer: str
    listing_code: str
    project_id: str


class ContactBindings(TestCase):
    def setUp(self):
        self.project = Project(name="Example Kaolin–REE Project", developer="Australian Example Ltd",
                          listing_code="AEX", project_id="a")
        self.edition = dict(sha256="a"*64, project_ids=["a"], final_url="https://example.org/report.pdf")

    def sites(self, text):
        survey = NS(pages=lambda _: [text])
        temporal = NS(publication_date="2025-01-01", decision_id="timer")
        return list(corroborated_company_sites(self.project, self.edition, survey, temporal))

    def test_registered_footer_matches_name_site_and_ticker(self):
        page = "ASX: AEX\nAustralian Example Limited ACN 123 456 789\nwww.ausexample.com.au | Page 1 of 10"
        (site, proof), = self.sites(page)
        self.assertEqual(site, "https://www.ausexample.com.au")
        self.assertEqual(proof["quote"], page.splitlines()[-1])
        self.assertTrue(proof["metadata"]["as_printed_only"])
        for before, after in (("Australian", "Eastern"), ("ACN", "xyz"), ("AEX", "OTHER"),
                              ("ausexample", "ausexamples"), (".com.au", ".au.other.com")):
            self.assertFalse(self.sites(page.replace(before, after)))

    def test_same_contact_email_and_legal_name_required(self):
        text = "ASX: AEX\nwww.auexample.com.au\nMail: Australian Example Limited\nEmail: info@auexample.com.au"
        self.assertEqual(len(self.sites(text)), 1)
        self.assertFalse(self.sites(text.replace("info@au", "info@x")))
        self.assertFalse(self.sites(text.replace("Mail:", "Auditors:")))

    def test_address_footer_carries_the_issuers_own_ticker(self):
        text = "Australian Example Limited (ASX: AEX)\nAUSEXAMPLE.COM\n1 Example St WA 6000 Australia"
        self.assertEqual(len(self.sites(text)), 1)
        self.assertFalse(self.sites(text.replace("(ASX", "\n(ASX")))

    def titles(self, pages, **others):
        registry = {"a": self.project, **others}
        return list(corroborated_title_statements(self.project, registry, self.edition, pages))

    def test_unique_prospect_requires_explicit_cover_and_corroboration(self):
        pages = ["Example Kaolin — drilling", "The Example Prospect is within EL 1234",
                 "All work being reported is from EL 1234, SA"]
        (_, _, _, clause), = self.titles(pages)
        self.assertEqual(clause["value"], "EL1234")
        self.assertEqual(clause["title_confirmation"]["page"], 3)
        self.assertFalse(self.titles(pages[:2]))
        self.assertFalse(self.titles(pages[:2] + [pages[2].replace("1234", "789")]))
        self.assertFalse(self.titles(pages, b=NS(project_id="b", name="Example Gold Project")))
        self.assertFalse(self.titles(["Other Project", *pages[1:]]))

    def test_schedule_does_not_fill_ranges_or_swallow_neighbouring_projects(self):
        self.project = Project("Example Li–REE Project", "Example Limited", "AAA", "a")
        self.edition["project_ids"].append("b")
        text = "Example Li/REE Project consists of 3 tenements (E1/20 to E1/22)"
        table = ("TENEMENT    PROJECT       LOCATION\n"
                 "E1/20       Example       West\n"
                 "E1/21       Example       West\n"
                 "E1/22       Example       West\n"
                 "E1/23       Example NW    West")
        self.assertEqual([t[-1]["value"] for t in self.titles([text, table])], ["E1/20", "E1/21", "E1/22"])
        self.assertFalse(self.titles([text, table.replace("E1/21       Example", "E1/21       Other")]))
        self.assertFalse(self.titles([text, table.replace("PROJECT", "HOLDER")]))
        applications = self.titles([text, table.replace("West", "West  Application – 100%")])
        self.assertTrue(all(row[-1]["basis"].startswith("申請中") for row in applications))
