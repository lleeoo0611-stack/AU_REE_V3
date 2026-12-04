"""Exercise the pinned production denominators and independent conflict accounting."""

import json
from pathlib import Path
import unittest

from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.documents import PDFDocument
from au_ree_v3.forecast import review_bound_production_scenario
from tools.audit_production_cohort import WOLVERINE_KEY, _keyed, _lane_keys, _row


RESEARCH = Path(__file__).resolve().parents[1] / "docs" / "research"


def _fixture(name):
    return json.loads((RESEARCH / name).read_bytes())


class ProductionCohortReportTest(unittest.TestCase):
    def test_native_study_annual_list_keeps_distinct_products_and_ore_throughput(self):
        sha = "a" * 64
        title, day = "Quartz Scoping Study", "5TH September 2012"
        header = "At 1.0mtpa, annual production from the Quartz Project is expected to be:"
        rows = " • 10 tonnes of Dysprosium oxide • 20 tonnes of Yttrium oxide • 30 tonnes of a mixed rare earths oxide"
        edition = {"source_key": "file", "sha256": sha, "edition_id": "version", "url": "https://example.org/report.pdf",
                   "acquired_at": "2026-11-30T03:00:00Z", "reacquired_at": None}
        proof = TemporalEvidence(sha, "PUBLISHER_EDITION_RECORD", "2012-09-05", edition["url"], "b" * 64)

        def review(product, scope=header):
            statement = scope + rows
            binding = {"project_id": "AU-" + "a" * 20, "study": title, "role": "FORECAST",
                       "scenario": f"SCOPING_ANNUAL_PRODUCT_{product}",
                       "statement": {"page": 2, "quote": statement, "scope_quote": scope},
                       "publication": {"page": 1, "quote": day, "date_token": day},
                       "project_identity": {"page": 1, "quote": title, "marker": "Quartz"}}
            pdf = PDFDocument(sha, (f"{title}\n{day}", statement), "fixture")
            return review_bound_production_scenario(pdf, edition, binding, (proof,), "2026-12-01", "Quartz Project")

        for name, token in (("DY_OXIDE", "10"), ("Y_OXIDE", "20"), ("MIXED_REO", "30")):
            with self.subTest(product=name):
                result = review(name)
                self.assertEqual(result["status"], "VERIFIED_SHADOW")
                self.assertEqual(result["raw_observation"]["raw_value"], token)
                self.assertEqual(result["scenario_context"]["reported_ore_throughput"], {"value": "1.0", "unit": "Mtpa"})
        self.assertIsNone(review("MIXED_REO")["raw_observation"]["chemical_basis"])
        self.assertEqual(review("DY_OXIDE", header.replace("annual production", "life-of-mine production"))["status"],
                         "REJECTED")

    def test_remc_components_read_the_annual_column_and_require_full_production_context(self):
        sha = "a" * 64
        title, day = "Quartz Scoping Study", "29 October 2026"
        scope = "Recoveries and saleable production assumed in the Study."
        table = (f"Table 4: {scope} Recovery to Average annual Product LOM saleable (kt) Testwork basis product (%) (ktpa) "
                 "Monazite (in REMC) 42 169 7.0 testwork Xenotime (in REMC) 40 6 0.2 testwork. "
                 "Average annual figures are over approximately 24 years of full production.")
        edition = {"source_key": "file", "sha256": sha, "edition_id": "version", "url": "https://example.org/study.pdf",
                   "acquired_at": "2026-11-30T03:00:00Z", "reacquired_at": None}
        proof = TemporalEvidence(sha, "PUBLISHER_EDITION_RECORD", "2026-10-29", edition["url"], "b" * 64)

        def replay(component, text):
            binding = {"project_id": "AU-" + "a" * 20, "study": title, "role": "FORECAST",
                       "scenario": f"SCOPING_FULL_PRODUCTION_{component}_IN_REMC",
                       "statement": {"page": 2, "quote": text, "scope_quote": scope},
                       "publication": {"page": 1, "quote": day, "date_token": day},
                       "project_identity": {"page": 1, "quote": title, "marker": "Quartz"}}
            pdf = PDFDocument(sha, (f"{title}\n{day}", text), "fixture")
            return review_bound_production_scenario(pdf, edition, binding, (proof,), "2026-12-01", "Quartz Project")

        for component, rate in (("MONAZITE", "7.0"), ("XENOTIME", "0.2")):
            result = replay(component, table)
            self.assertEqual(result["status"], "VERIFIED_SHADOW")
            self.assertEqual((result["raw_observation"]["raw_value"], result["raw_observation"]["raw_unit"]), (rate, "ktpa"))
        self.assertEqual(replay("MONAZITE", table.replace("(ktpa)", "(kt)"))["status"], "REJECTED")
        self.assertEqual(replay("MONAZITE", table.split("Average annual figures")[0].strip())["status"], "REJECTED")

    @classmethod
    def setUpClass(cls):
        cls.production = _fixture("census_method_decisions_production_receipt_v1.json")

    def test_three_exact_lanes_cover_distinct_members_of_the_frozen_replay(self):
        issuer = _fixture("census_issuer_current_verification_v1.json")
        jorc = _fixture("census_r1_method_original_audit_v1.json")
        lanes, incumbents = _lane_keys(self.production, issuer, jorc)
        self.assertEqual({name: len(keys) for name, keys in lanes.items()}, {"issuer": 122, "jorc": 32, "milestone": 31})
        core = set.union(*lanes.values())
        self.assertEqual(len(core), 185)
        self.assertEqual(len(incumbents), 1)
        self.assertTrue(core.isdisjoint(incumbents))
        self.assertTrue(core | incumbents | {WOLVERINE_KEY} <= _keyed(self.production["rows"]).keys())
        issuer["current_issuer_targets"].pop()
        with self.assertRaisesRegex(ValueError, "denominators changed"):
            _lane_keys(self.production, issuer, jorc)

    def test_independent_conflict_does_not_rewrite_the_executed_route(self):
        previous = _keyed(self.production["rows"])[WOLVERINE_KEY]
        current = {**previous["after"], "checked_projection": previous["projection"], "routes": []}
        result = _row(WOLVERINE_KEY, previous, current, {}, conflict=True)
        self.assertEqual(result["raw_terminal"], {"before": "NOT_RUN", "after": "NOT_RUN"})
        self.assertEqual(result["terminal_with_independent_conflict"], {"before": "BLOCKED", "after": "BLOCKED"})
        result = _row(WOLVERINE_KEY, previous, current, {}, conflict=False)
        self.assertEqual(result["terminal_with_independent_conflict"], {"before": "BLOCKED", "after": "NOT_RUN"})


if __name__ == "__main__":
    unittest.main()
