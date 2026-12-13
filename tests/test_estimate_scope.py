"""Direct statement evidence and independent adversarial attribution controls."""

from collections import namedtuple
import unittest

from au_ree_v3.census_estimate_scope import estimate_link, foreign_table
from au_ree_v3.census_resource_review import _page_mentions

Project = namedtuple("Project", "project_id name")
TARGET = Project("target", "Valley Project")
PEER = Project("peer", "Western Ridge Rare Earth Project")
REGISTRY = {p.project_id: p for p in (TARGET, PEER)}
SHA = "a" * 64


def link(title, anchor=None, page=2, sha=SHA):
    evidence = {"sha256": SHA, "page": 2}
    anchors = [] if anchor is None else [{"evidence": evidence, "value": anchor}]
    return estimate_link({"title": title, "sha256": sha, "page": page}, anchors, TARGET)


def mention(text):
    return list(_page_mentions({"sha256": SHA}, 1, text, "text_layer", TARGET, REGISTRY))[-1]


class EstimateBinding(unittest.TestCase):
    def test_complete_caption_and_version(self):
        title = "Table 2.1: Valley Mineral Resources at 100 ppm TREO"
        self.assertEqual(link(title, title.replace(" ", "  "))["match"], "literal_caption")
        self.assertFalse(link(title, title, page=3)["match"])
        self.assertFalse(link(title, title, sha="b" * 64)["match"])
        for term, changed in (("2.1", "2.10"), ("2.1", "2.2"), ("Valley", "Valley North"),
                              ("TREO", "TREO-Ce"), ("100", "200")):
            with self.subTest(changed=changed):
                self.assertFalse(link(title.replace(term, changed), title)["match"])

    def test_unnumbered_caption_needs_subject_and_statement(self):
        title = "Valley Mineral Resource Estimate"
        self.assertTrue(link(title, title)["match"])
        self.assertFalse(link("Western Ridge Mineral Resource Estimate", title)["match"])
        self.assertFalse(link("Western Ridge Mineral Resource Estimate", "Western Ridge Mineral Resource Estimate")["match"])
        self.assertFalse(link(title, "Valley South Mineral Resource Estimate")["match"])
        self.assertFalse(link(title)["match"])
        self.assertEqual(link("Valley Global Mineral Resource Estimate")["match"], "named_total")
        self.assertFalse(link("Valley Partial Global Mineral Resource Estimate")["match"])

    def test_dated_paraphrase_preserves_qualifiers(self):
        anchor = "Valley May 2024 global Mineral Resource reported at 200 ppm TREO"
        title = "The May 2024 Valley Mineral Resource Estimate is reported at a cut-off grade of 200 ppm TREO"
        self.assertEqual(link(title, anchor)["match"], "dated_threshold")
        for key, change in (("May", "June"), ("200", "300"), ("ppm", "%"), ("Valley", "Valley East"),
                            ("200 ppm TREO", "200 ppm TREO-Ce"), ("2024", "2023")):
            self.assertFalse(link(title.replace(key, change), anchor)["match"])

    def test_registered_section_beats_portfolio_cover(self):
        subject = "Western Ridge Rare Earth Project, Western Australia"
        quote = "Inferred Mineral Resources to 100 million tonnes at 450 ppm TREO"
        hit = mention("Valley Project\n" + subject + "\nGeneral text\n" * 4 + quote)
        self.assertEqual(hit["role"], "OTHER_PROJECT")
        self.assertIn(subject, hit["context_quote"])
        own = mention(subject + "\nValley Project\nInitial Mineral Resource of 100 Mt at 450 ppm TREO")
        self.assertEqual(own["role"], "SCOPED_MRE")

    def test_separate_metal_statement(self):
        caption = "Table 3: Valley Mineral Resources"
        header = " Classification Tonnes Copper Gold Cobalt (%) (g/t)"
        self.assertTrue(foreign_table(caption, caption + header))
        self.assertFalse(foreign_table(caption, caption + header + " TREO ppm"))
        self.assertFalse(foreign_table(caption, caption + " Table 4" + header))
        self.assertFalse(foreign_table(caption, caption + header + " " + caption))
        quote = "Valley Mineral Resources of 3 million tonnes of copper"
        self.assertEqual(mention(quote)["role"], "OTHER_COMMODITY")
        self.assertNotEqual(mention(quote + " with TREO")["role"], "OTHER_COMMODITY")
