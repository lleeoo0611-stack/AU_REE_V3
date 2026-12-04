"""Website readback distinguishes issuer contacts from third-party directories."""

from types import SimpleNamespace
import unittest

from au_ree_v3.census_issuer_contacts import published_contact_websites


class CensusIssuerContactTests(unittest.TestCase):
    def recover(self, text):
        return tuple(published_contact_websites(
            SimpleNamespace(developer="Example Minerals Limited", listing_code="EXM"),
            {"sha256": "a" * 64, "final_url": "https://archive.example.org/original.pdf"},
            SimpleNamespace(pages=lambda _: (text,)),
            SimpleNamespace(publication_date="2025-06-30", decision_id="b" * 64),
            matches_issuer=lambda domain: domain.removeprefix("www.").startswith("exampleminerals."),
        ))

    def test_issuer_directory_domain_can_differ_from_legal_name(self):
        sources = self.recover("Example Minerals Limited\nCorporate Directory\n"
                               "Registered office Sydney\nTelephone: 12345\nWebsite: www.emx.com.au\n"
                               "Share registry External Ltd\nWebsite www.registry.com.au")
        self.assertEqual([url for url, _ in sources], ["https://www.emx.com.au"])
        self.assertEqual(sources[0][1]["metadata"]["role_quote"], "Registered office Sydney")

    def test_native_bare_domain_uses_real_cover_or_contact_label(self):
        self.assertEqual(self.recover("ASX: EXM\nexampleminerals.com.au\nAnnual Report")[0][0],
                         "https://exampleminerals.com.au")
        self.assertEqual(self.recover("Example Minerals Limited\n"
                                      "Phone +61 200 | w exampleminerals.com.au | ACN 123")[0][0],
                         "https://exampleminerals.com.au")
        self.assertFalse(self.recover("exampleminerals.com.au\nAnnual Report"))
        self.assertFalse(self.recover("Example Minerals Limited\nadmin@exampleminerals.com.au"))

    def test_explicit_issuer_name_and_ticker_keep_third_party_links_out(self):
        sources = self.recover("Example Minerals Limited (EXM) provides this notice.\n"
                               "• EXM’s website: https://emx.com.au/\n"
                               "• ASX’s website (EXM): www.asx.com.au")
        self.assertEqual([url for url, _ in sources], ["https://emx.com.au"])
        self.assertFalse(self.recover("Example Minerals Limited\n"
                                      "Corporate information\nShare registry Third Party\nWebsite https://registry.com"))

    def test_cover_abn_supports_bare_domain_when_corporate_mail_agrees(self):
        cover = "Example Minerals Limited Australia ABN 12 345 678 901 exampleminerals.limited\nTelephone 123\nEmail office@exampleminerals.limited"
        (url, proof), = self.recover(cover)
        self.assertEqual(url, "https://exampleminerals.limited")
        self.assertEqual(proof["locator"], "PDF page 1, line 1")
        self.assertFalse(self.recover(cover.replace("office@exampleminerals.limited", "office@unrelated.limited")))
        self.assertFalse(self.recover(cover.replace("ABN 12 345 678 901", "phone 123")))
