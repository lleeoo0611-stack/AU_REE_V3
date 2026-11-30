"""Keep effective policy bytes and distinct publication-bound behavior pinned."""

from hashlib import sha256
import json
from pathlib import Path
import re
import unittest

from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.fresh_decision import r1_research_flags
from au_ree_v3.resource_policy import (
    EFFECTIVE_DATE_BY_PUBLICATION, EFFECTIVE_DATE_PUBLICATION_RULE, ESTIMATE_DATE_UPPER_BOUND,
)

ROOT = Path(__file__).resolve().parents[1]
OLD_INDEX = ROOT / "docs/development/research_method_decisions_v1.md"
INDEX = ROOT / "docs/development/research_method_policies_v2.md"
OLD_INDEX_SHA256 = "11fb62969d394898325aea7a14b4d6ba1c68465019974835c6bc11c3cfb020d6"


class PolicyIndexTests(unittest.TestCase):
    def test_one_theme_per_file_complete_crosswalk_and_frozen_execution_settings(self):
        files = sorted((ROOT / "config/research_policies").glob("*_v1.json"))
        themes = [json.loads(path.read_bytes()) for path in files]
        self.assertEqual(sorted(theme["theme"] for theme in themes), list("ABCDEFGH"))
        crosswalk = {13: "governance"}
        for theme in themes:
            self.assertEqual(theme["schema"], "research-method-policy-theme-v1")
            self.assertEqual(theme["authorization"], {"researcher": "賴力維", "date": "2026-12-01"})
            for rule in theme["rules"]:
                self.assertEqual(rule["id"].split("-")[0], theme["theme"])
                self.assertEqual(rule["legacy_decisions"][0], int(rule["id"].split("-")[1]))
                for number in rule["legacy_decisions"]:
                    self.assertNotIn(number, crosswalk)
                    crosswalk[number] = rule["id"]
                for path in rule["implementation"] + rule["evidence"]:
                    self.assertTrue((ROOT / path).is_file(), path)
            for pin in theme["effective_inputs"]:
                with self.subTest(settings=pin["path"]):
                    raw = (ROOT / pin["path"]).read_bytes()
                    canonical = json.dumps(json.loads(raw), sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
                    self.assertEqual(sha256(raw).hexdigest(), pin["sha256"])
                    self.assertEqual(sha256(canonical).hexdigest(), pin["normalized_json_sha256"])
        self.assertEqual(set(crosswalk), set(range(1, 31)))
        pairs = re.findall(r"^\| (\d+) \| `([A-H]-\d+)` \|$", INDEX.read_text(), re.M)
        self.assertEqual({int(number): key for number, key in pairs}, {n: key for n, key in crosswalk.items() if n != 13})
        self.assertIn("| 13 | [治理規範 v3.4 F5 排程]", INDEX.read_text())

    def test_legacy_index_only_adds_the_supersession_banner(self):
        header, banner, original = OLD_INDEX.read_bytes().split(b"\n\n", 2)
        self.assertIn(INDEX.name.encode(), banner)
        self.assertEqual(sha256(header + b"\n\n" + original).hexdigest(), OLD_INDEX_SHA256)


class PublicationBoundRouteTests(unittest.TestCase):
    def setUp(self):
        self.source, self.reprint = "a" * 64, "b" * 64
        self.day, self.new_day = "2023-06-14", "2026-08-05"
        self.cutoff = "2026-11-30"
        self.policy = {"historical_bound_publication_rule": EFFECTIVE_DATE_PUBLICATION_RULE}
        self.base = {"source_sha256": self.source, "cutoff": self.cutoff, "publication_date": self.day,
                     "historical_date_upper_bound": self.day}
        self.publisher = TemporalEvidence(self.source, "PUBLISHER_EDITION_RECORD", self.day, "issuer", "1" * 64)

    def test_same_day_capture_and_publisher_proof_are_treated_differently(self):
        capture = TemporalEvidence(self.source, "ARCHIVED_PUBLIC_CAPTURE", self.day, "archive", "2" * 64)
        d8 = evaluate_temporal(**self.base, evidence=(capture,))
        d30 = evaluate_temporal(**self.base, **self.policy, evidence=(capture,))
        self.assertEqual(d8.status, "ELIGIBLE")
        self.assertEqual((d30.status, d30.reason), ("CANDIDATE", "FIRST_PUBLICATION_DAY_NOT_VERIFIED_FOR_EDITION"))
        d8 = evaluate_temporal(**self.base, evidence=(self.publisher,))
        d30 = evaluate_temporal(**self.base, **self.policy, evidence=(self.publisher,))
        for result in (d8, d30):
            self.assertEqual((result.status, result.effective_date, result.historical_date_upper_bound),
                             ("ELIGIBLE", None, self.day))
        self.assertIsNone(d8.historical_bound_publication_rule)
        self.assertEqual(d30.historical_bound_publication_rule, EFFECTIVE_DATE_PUBLICATION_RULE)
        self.assertNotEqual(d8.decision_id, d30.decision_id)

    def test_reaffirmation_and_census_flag_are_separate_from_first_disclosure(self):
        old = evaluate_temporal(**self.base, **self.policy, evidence=(self.publisher,))
        later = TemporalEvidence(self.reprint, "PUBLISHER_EDITION_RECORD", self.new_day, "later issuer file", "3" * 64)
        reaffirmed = {**self.base, "source_sha256": self.reprint, "publication_date": self.new_day,
                      "evidence": (later,), "historical_bound_origin": old}
        with self.assertRaisesRegex(ValueError, "reaffirmation publication bound needs its versioned policy"):
            evaluate_temporal(**reaffirmed)
        d30 = evaluate_temporal(**reaffirmed, **self.policy)
        self.assertEqual((d30.status, d30.effective_date, d30.historical_date_upper_bound,
                          d30.historical_bound_origin_decision_id), ("ELIGIBLE", None, self.day, old.decision_id))
        self.assertEqual(r1_research_flags({"research_flags": [ESTIMATE_DATE_UPPER_BOUND]}), (ESTIMATE_DATE_UPPER_BOUND,))
        flags = {"research_flags": [ESTIMATE_DATE_UPPER_BOUND, EFFECTIVE_DATE_BY_PUBLICATION]}
        with self.assertRaises(ValueError):
            r1_research_flags(flags)
        self.assertEqual(r1_research_flags(flags, allow_census_publication_bound=True), tuple(flags["research_flags"]))
