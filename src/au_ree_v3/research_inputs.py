"""Resolve temporally eligible selections for release-bound consumers."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import Literal, Protocol, TypeVar

from .contracts import (
    AcceptedResearchValue,
    ContractViolation,
    DerivedValue,
    EvidenceAnchor,
    NormalizedObservation,
    RawObservation,
    Record,
    ResearchRelease,
    ResourceScope,
    Source,
    ValidatedObservation,
    canonical_json,
)

from .resource_policy import (
    CENSUS_RESOURCE_RULE,
    CENSUS_RESOURCE_USE,
    MCDA_RESOURCE_USE,
    NATIVE_RESOURCE_CANDIDATE,
    RESOURCE_RULE,
)


ResearchPurpose = Literal["CENSUS", "MCDA", "PUBLICATION"]
_ACTUAL_ROLES = {"HISTORICAL_MEASUREMENT", "HISTORICAL_EVENT"}
R = TypeVar("R", bound=Record)


class ResearchInputReader(Protocol):
    """Read immutable selections and their exact-source evidence from a ledger."""

    def get(self, record_type: type[R], key: str | tuple[str, ...]) -> R | None: ...

    def accepted_for_release(self, release_id: str) -> list[AcceptedResearchValue]: ...

    def validation_temporal_trace(self, validation_id: str) -> dict | None: ...

    def raw_for_candidate(self, candidate_id: str) -> RawObservation: ...


class DerivationLedger(ResearchInputReader, Protocol):
    """Access selected input records and persist their verified derivations."""

    def records(self, record_type: type[R]) -> list[R]: ...

    def derivations_for_release(self, release_id: str) -> tuple[DerivedValue, ...]: ...

    def derivation_input_keys(self, derived_id: str) -> tuple[str, ...]: ...

    def add(self, record: Record) -> bool: ...


@dataclass(frozen=True)
class ResearchInput:
    accepted: AcceptedResearchValue
    validation: ValidatedObservation
    candidate: NormalizedObservation
    raw: RawObservation
    source: Source
    scope: ResourceScope
    anchor: EvidenceAnchor
    temporal_trace: dict

    def lineage(self) -> dict:
        """Record the selected edition and its current temporal decision."""
        return {
            "release_id": self.accepted.release_id,
            "selection_id": self.accepted.acceptance_id,
            "validation_id": self.validation.validation_id,
            "candidate_id": self.candidate.candidate_id,
            "observation_id": self.raw.observation_id,
            "raw_record_id": self.raw.raw_record_id,
            "project_id": self.raw.project_id,
            "scope_id": self.scope.scope_id,
            "source_key": self.source.source_key,
            "source_sha256": self.source.sha256,
            "anchor_id": self.anchor.anchor_id,
            "temporal_decision": self.temporal_trace,
        }


def checked_research_inputs(
    store: ResearchInputReader, release: ResearchRelease, *, purpose: ResearchPurpose,
) -> tuple[ResearchInput, ...]:
    """Verify release selections for consumers of actual results."""
    if purpose not in {"CENSUS", "MCDA", "PUBLICATION"}:
        raise ValueError(f"Unknown research input purpose {purpose!r}")
    if store.get(ResearchRelease, release.release_id) != release:
        raise ContractViolation("research inputs require the exact stored release")
    if not release.temporal_policy_version:
        raise ContractViolation("research inputs require a temporally governed release")
    formal = purpose in {"MCDA", "PUBLICATION"}
    if formal and (
        release.release_mode != "FORMAL" or release.validation_status != "PASS"
    ):
        raise ContractViolation(f"{purpose} requires a verified formal release")

    records = []
    for accepted in store.accepted_for_release(release.release_id):
        validation = store.get(ValidatedObservation, accepted.validation_id)
        trace = store.validation_temporal_trace(accepted.validation_id)
        if validation is None or trace is None:
            raise ContractViolation("research input requires a persisted temporal decision")
        candidate = store.get(NormalizedObservation, validation.candidate_id)
        if candidate is None:
            raise ContractViolation("research input is missing the bound candidate")
        raw = store.raw_for_candidate(candidate.candidate_id)
        if raw.observation_role not in _ACTUAL_ROLES:
            raise ContractViolation(f"{purpose} actual results cannot use {raw.observation_role} as an observation")
        source = store.get(Source, (raw.source_key, raw.source_sha))
        scope = store.get(ResourceScope, raw.scope_id)
        anchor = store.get(EvidenceAnchor, raw.anchor_id)
        if source is None or scope is None or anchor is None:
            raise ContractViolation("research input lineage is incomplete")
        records.append(ResearchInput(accepted, validation, candidate, raw, source, scope, anchor, trace))
    if formal:
        if not records or not release.temporal_evidence_ids:
            raise ContractViolation(f"{purpose} requires accepted selections and temporal proof pins")
        consumed = {record.temporal_trace["decision_id"] for record in records}
        if consumed != set(release.temporal_decision_ids):
            raise ContractViolation(f"{purpose} selections must cover the exact temporal decision pins")
    if purpose == "MCDA":
        records = [record for record in records if record.accepted.reason != CENSUS_RESOURCE_RULE]
    return tuple(records)


def publication_temporal_lineage(store: ResearchInputReader, release: ResearchRelease) -> dict:
    """Resolve the exact temporal lineage needed when preparing a formal seal."""
    inputs = checked_research_inputs(store, release, purpose="PUBLICATION")
    snapshot = [
        {
            "accepted": item.accepted.to_dict(),
            "validation": item.validation.to_dict(),
            "candidate": item.candidate.to_dict(),
            "raw": item.raw.to_dict(),
            "source": item.source.to_dict(),
            "scope": item.scope.to_dict(),
            "anchor": item.anchor.to_dict(),
            "decision": item.temporal_trace,
        }
        for item in inputs
    ]
    return {
        "release_id": release.release_id,
        "cutoff": release.cutoff,
        "temporal_policy_version": release.temporal_policy_version,
        "temporal_decision_ids": list(release.temporal_decision_ids),
        "temporal_evidence_ids": list(release.temporal_evidence_ids),
        "accepted_selection_count": len(inputs),
        "selection_snapshot_sha256": sha256(canonical_json(snapshot).encode("utf-8")).hexdigest(),
        "inputs": [entry.lineage() for entry in inputs],
    }


def archived_decision_inputs(db, snapshot: str) -> tuple[ResearchInput, ...]:
    """Resolve only the selection witnesses in an immutable historical snapshot.

    These are replay references, separate from current accepted_values. A missing
    publisher listing precludes a new decision even when historical replay agrees.
    """
    sql = """SELECT b.fact_id,b.selection_rule,b.validation_sha,
                    v.payload,c.payload,r.payload,s.payload,q.payload,a.payload,t.payload,
                    f.status,f.project_id,f.quantity,f.value,f.unit,f.normalized_value,f.normalized_unit,
                    e.sha256,f.statement_id
             FROM decision_binding b
             JOIN validations v ON v.validation_id=b.validation_id
             JOIN candidates c ON c.candidate_id=v.candidate_id
             JOIN raw_observations r ON r.raw_record_id=c.raw_record_id
             JOIN temporal_decisions t ON t.validation_id=v.validation_id
             JOIN sources s ON s.source_key=r.source_key AND s.sha256=r.source_sha
             JOIN anchors a ON a.anchor_id=r.anchor_id
             JOIN scopes q ON q.scope_id=r.scope_id
             JOIN fact f ON f.id=b.fact_id JOIN evidence_anchor e ON e.id=f.anchor_id
             WHERE b.snapshot=? AND b.selection_rule IS NOT NULL ORDER BY b.fact_id"""
    import json

    results = []
    for fact_id, rule, witness, *fields in db.execute(sql, (snapshot,)):
        validation, candidate, raw, source, scope, anchor = (
            cls.from_dict(json.loads(payload)) for cls, payload in zip(
                (ValidatedObservation, NormalizedObservation, RawObservation, Source, ResourceScope, EvidenceAnchor),
                fields[:6], strict=True,
            )
        )
        trace = json.loads(fields[6])
        expected = ["verified", raw.project_id, raw.variable, raw.raw_value, raw.raw_unit,
                    candidate.value, candidate.unit, raw.source_sha, raw.statement_id]
        if (validation.outcome != "VALIDATED" or trace["status"] != "ELIGIBLE"
                or trace["decision_id"] != validation.temporal_decision_id or raw.observation_id != fact_id
                or fields[7:] != expected or witness != decision_witness(snapshot, rule, fields[:7])):
            raise ContractViolation("decision input differs from its immutable evidence")
        selected = AcceptedResearchValue(
            acceptance_id=witness, validation_id=validation.validation_id, release_id=snapshot,
            selection_key=f"{raw.project_id}:{raw.variable}", reason=rule,
        )
        results.append(ResearchInput(selected, validation, candidate, raw, source, scope, anchor, trace))
    return tuple(results)


def decision_witness(snapshot, rule, payloads):
    return sha256(canonical_json([snapshot, rule, *payloads]).encode()).hexdigest()
