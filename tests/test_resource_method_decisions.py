"""First-publication and alternative cutoff regressions for governed resources."""

from collections import defaultdict
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3.comparability import resource_context
from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.fresh_observations import extract_sources
from au_ree_v3.resource_policy import ESTIMATE_DATE_UPPER_BOUND, RESOURCE_POLICY_V3_SHA256
from au_ree_v3.resource_selection import primary_treo_cutoff_issue


class ResourceMethodDecisions(TestCase):
    def test_historical_bound_is_distinct_from_effective_date_and_requires_exact_day_proof(self):
        source = "a" * 64
        local_day = "2023-06-14"
        base = {
            "source_sha256": source, "cutoff": "2026-11-28", "publication_date": local_day,
        }
        proof = TemporalEvidence(source, "PUBLISHER_EDITION_RECORD", local_day, "source", "b" * 64)
        old = evaluate_temporal(**base, evidence=(proof,))
        bound = evaluate_temporal(**base, evidence=(proof,), historical_date_upper_bound=local_day)
        later = TemporalEvidence(source, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28", "source", "c" * 64)
        unverified = evaluate_temporal(**base, evidence=(later,), historical_date_upper_bound=local_day)
        self.assertEqual(old.status, "CANDIDATE")
        self.assertNotIn("historical_date_upper_bound", old.to_dict())
        self.assertEqual(bound.status, "ELIGIBLE")
        self.assertIsNone(bound.effective_date)
        self.assertEqual(bound.to_dict()["historical_date_upper_bound"], local_day)
        self.assertEqual(unverified.reason, "FIRST_PUBLICATION_DAY_NOT_VERIFIED_FOR_EDITION")
        self.assertNotEqual(old.decision_id, bound.decision_id)

    def test_release_context_preserves_incumbent_tuple_and_distinguishes_a_bound(self):
        raw = SimpleNamespace(
            statement_id="statement", effective_date="2023-06-14", category="INFERRED_ONLY",
            original_payload='{"cutoff_grade":"570","cutoff_unit":"ppm","cutoff_analyte":"MREO"}',
        )
        item = SimpleNamespace(raw=raw, source=SimpleNamespace(source_key="edition", sha256="a"),
                               scope=SimpleNamespace(scope_id="scope"), temporal_trace={})
        incumbent = resource_context(item)
        self.assertEqual(incumbent[:6], ("scope", "statement", "2023-06-14", "edition", "a", "INFERRED_ONLY"))
        raw.effective_date = None
        item.temporal_trace["historical_date_upper_bound"] = "2023-06-14"
        bound = resource_context(item)
        self.assertEqual(bound[2], ("FIRST_PUBLICATION_UPPER_BOUND", "2023-06-14"))
        self.assertEqual(len(incumbent), len(bound))
        self.assertEqual(incumbent[-3:], bound[-3:])

    def test_alternative_cutoff_needs_policy_and_valid_same_quantity_unit(self):
        self.assertIsNotNone(primary_treo_cutoff_issue("MREO", "ppm", "570", r1_v2=True))
        self.assertIsNone(primary_treo_cutoff_issue("MREO", "ppm", "570", r1_v2=True, alternative_cutoff=True))
        self.assertIsNotNone(primary_treo_cutoff_issue("UNKNOWN", "ppm", "570", alternative_cutoff=True))
        self.assertIsNotNone(primary_treo_cutoff_issue("Nb2O5", "%", "570", alternative_cutoff=True))

    def test_census_admission_and_conflict_from_exact_originals(self):
        manifest = os.environ.get("AU_REE_RESOURCE_METHOD_MANIFEST")
        assets = os.environ.get("AU_REE_RESOURCE_METHOD_ASSETS")
        if manifest is None or assets is None:
            self.skipTest("Exact resource method manifest and CAS are required")
        bindings = json.loads(Path("config/research_profiles/resource_bindings_v8.json").read_bytes())
        case_ids = {
            "circle-valley-first-estimate-published-resource",
            "barkly-first-updated-estimate-mreo-cutoff",
            "goschen-area-one-bulk-oxides",
        }
        bindings["bindings"] = [row for row in bindings["bindings"] if row["case_id"] in case_ids]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pinned = root / "bindings.json"
            pinned.write_text(json.dumps(bindings), encoding="utf-8")
            result = extract_sources(pinned, Path(manifest), Path(assets), root / "research.sqlite", root / "out",
                                     code_commit="a" * 40, resource_policy_sha256=RESOURCE_POLICY_V3_SHA256)
            rows = defaultdict(list)
            for line in (root / "out/observations.jsonl").read_text().splitlines():
                row = json.loads(line)
                rows[row["project_id"]].append(row)
        self.assertEqual(result["status"], "PASS")
        admission = {row["case_id"]: row for row in result["census_resource_admission"]}
        circle = admission["circle-valley-first-estimate-published-resource"]
        self.assertEqual(circle["verdict"], "SELECTED")
        self.assertIsNone(circle["effective_date"])
        self.assertEqual(circle["effective_date_upper_bound"], "2023-06-14")
        self.assertIn(ESTIMATE_DATE_UPPER_BOUND, circle["research_flags"])
        self.assertFalse(circle["mcda_r1_s1_use"])
        selected = rows["AU-785536db5ff12c25350d"]
        self.assertEqual({row["variable"]: row["raw_value"] for row in selected}, {"ore_mt": "98", "grade": "890"})
        self.assertTrue(all(row["selected_for_census"] for row in selected))
        barkly = admission["barkly-first-updated-estimate-mreo-cutoff"]
        self.assertEqual(barkly["verdict"], "SCIENTIFIC_CONFLICT")
        self.assertEqual(barkly["effective_date_upper_bound"], "2026-11-27")
        self.assertEqual(barkly["cutoff"], ["570", "ppm", "MREO"])
        self.assertEqual(barkly["reported_cutoff_evidence"]["witnesses"][0]["physical_page"], 5)
        self.assertEqual({row["raw_value"] for row in barkly["observations"]}, {"205", "2,100", "420,000"})
        goschen = rows["AU-6d807eb7caec9db0f35e"]
        self.assertTrue(all(row["selected_for_census"] for row in goschen))
        self.assertEqual(goschen[0]["reported_cutoff_evidence"]["reported"], "1% THM")
