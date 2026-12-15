"""Disclosure search is scoped to the named panel or dated issuer statement."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import re

from research.census_recovery import scope_history as history


class ScopeHistoryTests(TestCase):
    def test_ambiguous_alias_and_narrow_deposit(self):
        a = SimpleNamespace(name="North Dam Li–Nb–REE Exploration Project", developer="First")
        aliases = history.search_names(a)
        self.assertIn("North Dam", aliases)
        search = history.search_index({"a": aliases, "b": ["North Dam"], "c": ["North Dam North-East"]})
        self.assertEqual(set(history.mentions(search, "North Dam maiden resource")), {"a", "b"})
        self.assertEqual(set(history.mentions(search, "North Dam North East Project")), {"c"})
        self.assertFalse(history.mentions(search, "North Damson"))

    def test_public_title_search_is_not_identity(self):
        dates = {
            ("XYZ", "2023-01-01"): [("u", "North Dam discovery", "index")],
            ("ABC", "2023-01-01"): [("v", "North Dam discovery", "index")],
            ("XYZ", "2024-01-01"): [("w", "North Dam discovery", "index")],
        }
        row = history.catalogue(SimpleNamespace(listing_code="XYZ"), "a", history.search_index({"a": ["North Dam"]}),
                                {}, dates, {"u": {"two", "one"}}, "2023-12-31")
        self.assertEqual(row["announcements"], 1)
        self.assertEqual(row["named"][0]["held"], ["one", "two"])

    def test_unrelated_grade_requires_named_classified_table(self):
        patterns = {"a": re.compile("Alpha"), "b": re.compile("Beta")}
        body = ["Table 4 Alpha Mineral Resource", "Tonnes (Mt) Cu % Au g/t", "Measured 20 2 0.3", "Inferred 10 1 0.2"]
        self.assertTrue(history.other_metal_table(body, 0, "a", patterns))
        self.assertFalse(history.other_metal_table(body, 0, "b", patterns))
        self.assertFalse(history.other_metal_table(body[:2], 0, "a", patterns))
        self.assertFalse(history.other_metal_table([*body, "REE distribution"], 0, "a", patterns))
        self.assertFalse(history.other_metal_table(["Table 1 Alpha and Beta Mineral Resources", *body[1:]], 0, "a", patterns))

    def test_dated_absence_requires_source_readback(self):
        quote = "No mineral resource has been estimated as current program is at an early exploration stage"
        proof = dict(sha256="h", page=2, published_at="2023-12-04", quote=quote,
                     metadata=dict(rule="census-dated-absence-witnesses-v1", bbox=[0, 0, 1, 1]))
        prior = {"mre_status": {"entries": [dict(evidence=proof)]}}
        with patch.object(history, "read_dated_absence", return_value=quote) as read:
            self.assertEqual(history.classify(prior, None, [], "2023-12-03")[0], 6)
            self.assertEqual(history.classify(prior, None, [], "2023-12-04")[0], 5)
            read.return_value = None
            self.assertEqual(history.classify(prior, None, [], "2023-12-05")[0], 6)
        unknown = {"mre_status": {"entries": [dict(evidence=dict(reviewed_sha256=["h"]))]}}
        self.assertEqual(history.classify(unknown, None, [], "2023-12-04")[0], 6)

    def test_historical_tenements_are_search_only(self):
        self.assertEqual(history.tenure_numbers([dict(value="E 63/1234 · EL 4123")]), {"E63/1234", "EL4123"})
        survey = SimpleNamespace(pages=lambda h: ["A report for EL 4123."])
        result = history.scan_history(
            {"h": {"pages": 1}}, survey, {}, {"h": set()}, {}, history.search_index({"a": ["North Dam"]}),
            {"EL4123": {"a"}}, {"h": dict(clock=dict(day=None, by="2024-01-01", conflict=False))},
        )
        row = result["a"]["h"]
        self.assertEqual(row["tenures"], {1: ["EL4123"]})
        self.assertFalse(row["registered"] or row["named"] or row["events"])
        self.assertEqual(history.summarize(result["a"])["pages"]["h"][1], {"1": ["EL4123"]})

    def test_discovery_response_cannot_change_project(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        plan = {"https://example.org/report.pdf": {"projects": ["A"]}}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "routes.json").write_text(json.dumps({"https://example.org/report.pdf": {"projects": ["B"]}}))
            with self.assertRaisesRegex(ValueError, "parent and citation"):
                history.supplemental_review(root, plan, "2024-01-01", (None, dict(cutoff="2024-01-01"), None))
