"""Decision 30 replay for exact original and unchanged restated estimates."""

from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from au_ree_v3.contracts import ContractViolation, ResearchRelease
from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.derivations import FORMULA_REGISTRY_SHA256, assess_census_treo, verify_derivation_assessment
from au_ree_v3.documents import PDFDocument
from au_ree_v3.fresh_observations import extract_sources
from au_ree_v3.observations import digest
from au_ree_v3.resource_policy import (
    EFFECTIVE_DATE_BY_PUBLICATION, EFFECTIVE_DATE_PUBLICATION_RULE, ESTIMATE_DATE_UPPER_BOUND,
    FIRST_PUBLICATION_UPPER_BOUND, FIRST_PUBLIC_RESOURCE_RULE, RESOURCE_POLICY_V4_SHA256,
)
from au_ree_v3.resource_statement_binding import discover_first_publication_witness, first_publication_upper_bound
from au_ree_v3.resource_table_layout import Span
from au_ree_v3.store import Store

from tests.test_store import ANCHOR, CANDIDATE, CONTENT, RAW, RELEASE, SOURCE, VALIDATION, persist_observation


class ResourcePublicationBound(TestCase):
    def test_discovered_first_publication_requires_exact_scope_and_single_cover_date(self):
        announcement = "Issuer announces a maiden Mineral Resource for Example Ridge."
        heading = "Table 1: Example Ridge Mineral Resource Estimate"
        cover = f"ASX Announcement\n\n4 July 2024\n\n{announcement}\n\n{heading}"
        document = PDFDocument("a" * 64, (cover,), "native-pdf-layout")
        publication = "2024-07-04"
        witness = discover_first_publication_witness(document, "Example Ridge", publication)
        self.assertIsNotNone(witness)
        binding = {"first_publication": witness, "publication_date": publication,
                   "estimate_publication_policy": EFFECTIVE_DATE_PUBLICATION_RULE}
        caption = (Span(1, 7, 1, len(heading), heading),)
        self.assertEqual(first_publication_upper_bound(document, binding, caption, effective_date=None)["date"], publication)
        self.assertIsNone(first_publication_upper_bound(document, binding, caption, effective_date="2024-07-01"))
        self.assertIsNone(discover_first_publication_witness(document, "Another Ridge", publication))
        for text in (cover.replace("announces", "previously announces"), cover + "\n\n4 July 2024"):
            self.assertIsNone(discover_first_publication_witness(replace(document, pages=(text,)), "Example Ridge", publication))

    def test_capture_day_alone_does_not_attest_original_publication(self):
        timing = {"source_sha256": SOURCE.sha256, "cutoff": VALIDATION.cutoff,
                  "publication_date": SOURCE.publication_date, "historical_date_upper_bound": SOURCE.publication_date,
                  "historical_bound_publication_rule": EFFECTIVE_DATE_PUBLICATION_RULE}
        capture = TemporalEvidence(SOURCE.sha256, "ARCHIVED_PUBLIC_CAPTURE", SOURCE.publication_date, "capture", "a" * 64)
        unproven = evaluate_temporal(**timing, evidence=(capture,))
        verified = evaluate_temporal(**timing, evidence=(replace(capture, kind="PUBLISHER_EDITION_RECORD"),))
        self.assertEqual(unproven.reason, "FIRST_PUBLICATION_DAY_NOT_VERIFIED_FOR_EDITION")
        self.assertEqual(verified.status, "ELIGIBLE")
        self.assertIsNone(verified.effective_date)

    def test_reaffirmation_carries_independent_stored_original_bound(self):
        old_day = SOURCE.publication_date
        old_proof = TemporalEvidence(SOURCE.sha256, "PUBLISHER_EDITION_RECORD", old_day, "original", "a" * 64)
        old = evaluate_temporal(
            source_sha256=SOURCE.sha256, cutoff=VALIDATION.cutoff, publication_date=old_day,
            available_date=SOURCE.available_date, acquired_at=SOURCE.acquired_at, reacquired_at=SOURCE.reacquired_at,
            historical_date_upper_bound=old_day, historical_bound_publication_rule=EFFECTIVE_DATE_PUBLICATION_RULE,
            evidence=(old_proof,),
        )
        witness = {"rule": FIRST_PUBLIC_RESOURCE_RULE, "mode": FIRST_PUBLICATION_UPPER_BOUND,
                   "date": old_day, "source_sha256": SOURCE.sha256, "locator": "PDF page 1, line 3",
                   "quote": "First reported estimate", "date_witness": {"date": old_day},
                   "caption_evidence": [{"locator": "page 1, line 4"}],
                   "estimate_publication_policy": EFFECTIVE_DATE_PUBLICATION_RULE}
        old_payload = {"date_basis": ESTIMATE_DATE_UPPER_BOUND, "estimate_date_evidence": witness,
                       "effective_date_upper_bound": old_day, "extraction_strategy": "native-resource-table-v1",
                       "research_flags": [ESTIMATE_DATE_UPPER_BOUND, EFFECTIVE_DATE_BY_PUBLICATION]}
        original = replace(RAW, effective_date=None, original_payload=old_payload)
        original_validation = replace(VALIDATION, temporal_decision_id=old.decision_id, temporal_evidence=(old_proof,))

        new_content = CONTENT + b" edition 2"
        new_sha = sha256(new_content).hexdigest()
        new_day = "2026-09-20"
        new_source = replace(SOURCE, source_key="synthetic-restatement", source_version="v2",
                             sha256=new_sha, publication_date=new_day, available_date=new_day)
        new_proof = TemporalEvidence(new_sha, "PUBLISHER_EDITION_RECORD", new_day, "restatement", "b" * 64)
        decision = evaluate_temporal(
            source_sha256=new_sha, cutoff=VALIDATION.cutoff, publication_date=new_day, available_date=new_day,
            acquired_at=new_source.acquired_at, reacquired_at=new_source.reacquired_at, evidence=(new_proof,),
            historical_date_upper_bound=old_day, historical_bound_publication_rule=EFFECTIVE_DATE_PUBLICATION_RULE,
            historical_bound_origin=old,
        )
        self.assertEqual(decision.status, "ELIGIBLE")
        self.assertEqual(decision.historical_date_upper_bound, old_day)
        self.assertEqual(decision.historical_bound_origin_decision_id, old.decision_id)
        self.assertEqual(decision.earliest_proven_public_date, new_day)
        self.assertIsNone(decision.effective_date)
        with self.assertRaises(ValueError):
            evaluate_temporal(
                source_sha256=new_sha, cutoff=VALIDATION.cutoff, publication_date=new_day,
                historical_date_upper_bound=old_day, historical_bound_publication_rule=EFFECTIVE_DATE_PUBLICATION_RULE,
                historical_bound_origin=replace(old, cutoff="2026-11-04"), evidence=(new_proof,),
            )

        bridge = {"policy_sha256": RESOURCE_POLICY_V4_SHA256, "source_sha256": new_sha,
                  "original_source_sha256": SOURCE.sha256, "original_statement_id": original.statement_id,
                  "original_temporal_decision": old.to_dict(), "original_estimate_date_evidence": witness,
                  "effective_date": None, "measurements": [{"variable": RAW.variable, "unit": CANDIDATE.unit,
                      "normalized_value": CANDIDATE.value, "reported_value": RAW.raw_value, "reported_unit": RAW.raw_unit,
                      "original_reported_value": RAW.raw_value, "original_reported_unit": RAW.raw_unit,
                      "original_validation_id": original_validation.validation_id}]}
        payload = {**old_payload, "reaffirmed_estimate_evidence": {**bridge, "proof_sha256": digest(bridge)}}
        new_anchor = replace(ANCHOR, anchor_id="restated-anchor", source_key=new_source.source_key, source_sha=new_sha)
        new_raw = replace(RAW, observation_id="restated-observation", native_raw_id=None,
                          source_key=new_source.source_key, source_sha=new_sha, anchor_id=new_anchor.anchor_id,
                          statement_id="restated-statement", effective_date=None, original_payload=payload)
        new_candidate = replace(CANDIDATE, candidate_id="restated-candidate", observation_id=new_raw.observation_id)
        new_validation = replace(VALIDATION, validation_id="restated-validation", candidate_id=new_candidate.candidate_id,
                                 evidence_anchor_ids=(new_anchor.anchor_id,), temporal_decision_id=decision.decision_id,
                                 temporal_evidence=(new_proof,))
        ids = tuple(sorted((old_proof.evidence_id, new_proof.evidence_id)))
        with TemporaryDirectory() as temporary:
            with Store(Path(temporary) / "bound.sqlite", trusted_temporal_evidence_ids=ids) as store, store.transaction():
                persist_observation(store, raw=original)
                store.add_source(new_source, new_content)
                for record in (new_anchor, new_raw, new_candidate):
                    store.add(record)
                with self.assertRaises(ContractViolation):
                    store.add(new_validation)
                store.add(original_validation)
                store.add(new_validation)
                formal = replace(RELEASE, release_mode="FORMAL", validation_status="PASS",
                                 temporal_decision_ids=(decision.decision_id,), temporal_evidence_ids=ids,
                                 result_fingerprints={"on": "a" * 64})
                store.add(formal)
                self.assertEqual(store.require_temporal_eligible(new_validation, formal), json.loads(json.dumps(decision.to_dict())))
                unpinned = replace(formal, release_id="missing-original-reference", temporal_evidence_ids=(new_proof.evidence_id,))
                store.add(unpinned)
                with self.assertRaises(ContractViolation):
                    store.require_temporal_eligible(new_validation, unpinned)

    def test_splinter_original_passes_without_assigning_an_estimate_day(self):
        manifest_path = os.environ.get("AU_REE_RESOURCE_PUBLICATION_MANIFEST")
        cas_path = os.environ.get("AU_REE_RESOURCE_PUBLICATION_ASSETS")
        if not (manifest_path and cas_path):
            self.skipTest("Exact D30 source manifest and CAS are required")
        manifest = json.loads(Path(manifest_path).read_bytes())
        spec = json.loads(Path("config/research_profiles/resource_bindings_v13.json").read_bytes())
        spec["cutoff"] = manifest["cutoff"]
        spec["bindings"] = [row for row in spec["bindings"] if row["case_id"] == "splinter-rock-reported-base-cutoff-resource"]
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            bindings = root / "bindings.json"
            bindings.write_text(json.dumps(spec), encoding="utf-8")
            result = extract_sources(
                bindings, Path(manifest_path), Path(cas_path), root / "research.sqlite", root / "out",
                code_commit="a" * 40, resource_policy_sha256=RESOURCE_POLICY_V4_SHA256,
                census_derivation_registry_sha256=FORMULA_REGISTRY_SHA256,
            )
            relevant, = result["census_resource_admission"]
            self.assertEqual(relevant["verdict"], "SELECTED")
            self.assertIsNone(relevant["effective_date"])
            self.assertEqual(relevant["effective_date_upper_bound"], "2024-05-29")
            self.assertIn(EFFECTIVE_DATE_BY_PUBLICATION, relevant["research_flags"])
            self.assertFalse(relevant["mcda_r1_s1_use"])
            self.assertEqual({row["variable"]: row["value"] for row in relevant["observations"]},
                             {"ore_mt": "682", "grade": "1338"})
            proof_ids = relevant["temporal_decision"]["matching_evidence_ids"]
            with Store(root / "research.sqlite", trusted_temporal_evidence_ids=proof_ids) as store:
                release = store.get(ResearchRelease, result["release_id"])
                derived, = assess_census_treo(store, release)
            self.assertEqual((derived.status, derived.value, derived.rounding_interval),
                             ("APPROVED", "912.516", ("911.50625", "913.52625")))
            self.assertTrue(verify_derivation_assessment(derived.to_dict()))
