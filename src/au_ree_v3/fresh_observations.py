"""Coordinate resource extraction, evidence binding, and governed persistence."""

import json
from pathlib import Path

from . import component_derivations as components
from .contracts import AcceptedResearchValue, ResearchRelease
from .contracts.temporal import TEMPORAL_POLICY_VERSION
from .documents import DocumentCache
from .derivations import RELEASE_REGISTRY_PIN
from .observations import digest
from .oxide_derivations import OXIDE_FORMULA_REGISTRY_SHA256, OXIDE_RELEASE_PIN, REVIEW, verify_reviewed_mreo_document
from .research_inputs import CENSUS_RESOURCE_USE, RESOURCE_RULE as RULE, checked_research_inputs
from .resource_audit import complete_report, prepare_report, write_report
from .resource_context import BoundStatement, Measurement, bind_context
from .resource_policy import (
    RECEIPT_PIN as R1_POLICY_RECEIPT_PIN, RELEASE_PIN as R1_POLICY_RELEASE_PIN, RESOURCE_POLICY_SHA256,
    RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256, resource_flags, resource_method_context,
)
from .resource_selection import SelectionProposal, native_resource_verdict as _native_resource_verdict
from .resource_selection import propose_selections, select_reported_resources as _select
from .resource_sources import SCHEMA, ResourceSourceReader, SourcePlan, matched_editions as _matched_editions, plan_sources
from .store import Store


def _oxide_registry_pin(requested, documents, result):
    if requested is None:
        return None
    if requested != OXIDE_FORMULA_REGISTRY_SHA256:
        raise ValueError("Unknown Census oxide formula registry")
    source = REVIEW["source_sha256"]
    document = documents.get(source)
    reviewed = document is not None and verify_reviewed_mreo_document(document)
    result["census_oxide_source_review"] = {
        "source_sha256": source,
        "status": "EXACT_NATIVE_CONTEXT" if reviewed else "SOURCE_UNAVAILABLE" if document is None else "EVIDENCE_INSUFFICIENT",
    }
    return requested if reviewed else None


def _selection_proof_ids(item):
    ids = {proof.evidence_id for proof in item.validation.temporal_evidence}
    context = json.loads(item.raw.original_payload).get("reaffirmed_estimate_evidence") or {}
    if context.get("original_estimate_date_evidence"):
        ids.update(context["original_temporal_decision"]["matching_evidence_ids"])
    return ids


def _persist_release(
    database: Path, plan: SourcePlan, statements: list[BoundStatement], proposal: SelectionProposal,
    originals: dict[str, bytes], fingerprint: str, code_commit: str,
    *, census_derivation_registry_sha256: str | None = None,
    census_oxide_derivation_registry_sha256: str | None = None,
    census_component_derivation_registry_sha256: str | None = None,
    resource_policy_sha256: str | None = None,
    census_composition_formula_registry_sha256: str | None = None,
    printed_precision_policy_sha256: str | None = None,
) -> tuple[ResearchRelease, dict]:
    selected = proposal.selected
    decisions = tuple(sorted({item.validation.temporal_decision_id for item in selected.values()}))
    proofs = tuple(sorted({proof for item in selected.values() for proof in _selection_proof_ids(item)}))
    identity = [SCHEMA, code_commit, plan.rules_sha, plan.manifest_sha, fingerprint]
    fingerprints = {"admission_plan": fingerprint}
    for key, pin in ((RELEASE_REGISTRY_PIN, census_derivation_registry_sha256),
                     (OXIDE_RELEASE_PIN, census_oxide_derivation_registry_sha256),
                     (components.RELEASE_PIN, census_component_derivation_registry_sha256),
                     ("printed_resource_precision_policy", printed_precision_policy_sha256),
                     (R1_POLICY_RELEASE_PIN, resource_policy_sha256)):
        if pin is not None:
            fingerprints[key] = pin
            identity.append(pin)
    if census_composition_formula_registry_sha256 is not None:
        from .census_composition_formulas import RELEASE_PIN as COMPOSITION_FORMULA_PIN

        fingerprints[COMPOSITION_FORMULA_PIN] = census_composition_formula_registry_sha256
        identity.append(census_composition_formula_registry_sha256)
    release = ResearchRelease(
        release_id=digest(identity),
        input_sha=plan.manifest_sha, code_commit=code_commit, rules_sha=plan.rules_sha,
        cutoff=plan.cutoff, temporal_policy_version=TEMPORAL_POLICY_VERSION,
        temporal_decision_ids=decisions, temporal_evidence_ids=proofs,
        cohort=tuple(sorted({item.project.entity_id for item in statements})),
        validation_status="PASS" if selected else "NOT_RUN",
        release_mode="FORMAL" if selected else "EXPERIMENTAL",
        result_fingerprints=fingerprints,
    )
    database.parent.mkdir(parents=True, exist_ok=True)
    with Store(database, trusted_temporal_evidence_ids=proofs) as store:
        with store.transaction():
            for item in statements:
                store.add(item.project)
                store.add(item.scope)
                store.add_source(item.source, originals[item.source.sha256])
                for measurement in item.measurements:
                    for record in (measurement.anchor, measurement.raw, measurement.candidate, measurement.validation):
                        store.add(record)
            store.add(release)
            for measurement in selected.values():
                store.add(AcceptedResearchValue(
                    acceptance_id=digest(["fresh-resource-selection-v1", release.release_id,
                                          measurement.validation.validation_id]),
                    validation_id=measurement.validation.validation_id, release_id=release.release_id,
                    selection_key=f"{measurement.raw.project_id}:{measurement.raw.variable}",
                    reason=proposal.selection_rule(measurement.raw.observation_id),
                ))
            emitted = checked_research_inputs(store, release, purpose="CENSUS")
            if len(emitted) != len(selected):
                raise RuntimeError("Census does not see the complete governed selection")
        return release, store.integrity()


def bind_source_plan(plan, reader, *, method_decisions, extended_methods, classified_oxide=False):
    """Bind all authorized original statements under the current extraction policy."""
    cases = plan.unmatched_cases()
    statements = []
    originals = {}
    matches = sorted(plan.matches, key=lambda entry: "reaffirmed_estimate" in entry[0]) if extended_methods else plan.matches
    for binding, edition, project in matches:
        case, capture = reader.read(binding, edition, project)
        cases.append(case)
        if capture is None:
            continue
        decoded = bind_context(
            binding, project, capture, case, cutoff=plan.cutoff, rules_sha=plan.rules_sha,
            method_decisions=method_decisions, extended_methods=extended_methods, original_cases=originals,
            classified_oxide=classified_oxide,
        )
        statements.extend(decoded)
        if extended_methods and "reaffirmed_estimate" not in binding:
            originals.setdefault(binding["case_id"], []).extend(item for item in decoded if item.statement.primary)
    return cases, statements


def extract_sources(
    bindings: Path, receipt: Path, assets: Path, database: Path, out: Path, *, code_commit: str,
    census_derivation_registry_sha256: str | None = None,
    census_oxide_derivation_registry_sha256: str | None = None,
    census_component_derivation_registry_sha256: str | None = None,
    resource_policy_sha256: str | None = None,
    census_composition_formula_registry_sha256: str | None = None,
) -> dict:
    """Rebuild typed observation and selection records from the V3 acquisition store."""
    if resource_policy_sha256 not in (None, RESOURCE_POLICY_SHA256, RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256):
        raise ValueError("Unknown R1 resource selection policy")
    classified_oxide = False
    if census_composition_formula_registry_sha256 is not None:
        from .census_composition_formulas import RECEIPT_PIN as COMPOSITION_FORMULA_RECEIPT_PIN, REGISTRIES, REGISTRY_V2_SHA256

        classified_oxide = census_composition_formula_registry_sha256 == REGISTRY_V2_SHA256
        if census_composition_formula_registry_sha256 not in REGISTRIES:
            raise ValueError("Unknown Census composition formula registry")
    plan = plan_sources(bindings, receipt, database, out)
    extended_methods = resource_policy_sha256 == RESOURCE_POLICY_V4_SHA256
    method_decisions = resource_policy_sha256 in {RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256}
    if plan.spec.get("resource_method_policy_sha256") != (resource_policy_sha256 if method_decisions else None):
        raise ValueError("Resource method bindings must match the release-pinned policy")
    required_pages = {}
    if census_oxide_derivation_registry_sha256 is not None:
        required_pages = {REVIEW["source_sha256"]: REVIEW["dry_basis"]["physical_page"]}
    if census_component_derivation_registry_sha256 is not None:
        if census_component_derivation_registry_sha256 != components.REGISTRY_SHA256:
            raise ValueError("Unknown Census component formula registry")
        required_pages[components.REVIEW["source_sha256"]] = components.REVIEW["dry_basis"]["physical_page"]
    reader = ResourceSourceReader(assets, plan, DocumentCache(), required_pages=required_pages)
    cases, statements = bind_source_plan(plan, reader, method_decisions=method_decisions,
                                               extended_methods=extended_methods, classified_oxide=classified_oxide)
    proposal = propose_selections(statements, r1_v2=resource_policy_sha256 is not None, method_decisions=method_decisions,
                                  extended_methods=extended_methods)
    result, rows = prepare_report(plan, reader, cases, statements, proposal)
    if resource_policy_sha256 is not None:
        for admission in result.get("census_resource_admission", ()):
            if "category" in admission:
                admission.update(resource_flags(admission["category"], admission["cutoff"][2]))
                if method_decisions:
                    admission.update(resource_method_context(
                        {**admission, "cutoff_analyte": admission["cutoff"][2]}, admission["category"],
                    ))
                admission[R1_POLICY_RECEIPT_PIN] = resource_policy_sha256
    if rows:
        oxide_pin = _oxide_registry_pin(census_oxide_derivation_registry_sha256, reader.documents, result)
        component_pin = None
        if census_component_derivation_registry_sha256 is not None:
            source = components.REVIEW["source_sha256"]
            document = reader.documents.get(source)
            reviewed = document is not None and components.verify_reviewed_document(document)
            result["census_component_source_review"] = {
                "source_sha256": source,
                "status": "EXACT_NATIVE_CONTEXT" if reviewed else "SOURCE_UNAVAILABLE" if document is None else "EVIDENCE_INSUFFICIENT",
            }
            if reviewed:
                component_pin = census_component_derivation_registry_sha256
        pin = census_derivation_registry_sha256 if any(
            binding.get("research_use") == CENSUS_RESOURCE_USE for binding in plan.native_bindings
        ) else None
        release, integrity = _persist_release(
            database, plan, statements, proposal, reader.originals, result["scientific_fingerprint"], code_commit,
            census_derivation_registry_sha256=pin,
            census_oxide_derivation_registry_sha256=oxide_pin,
            census_component_derivation_registry_sha256=component_pin,
            resource_policy_sha256=resource_policy_sha256,
            census_composition_formula_registry_sha256=census_composition_formula_registry_sha256,
            printed_precision_policy_sha256=plan.spec.get("printed_precision_policy_sha256"),
        )
        if precision_pin := plan.spec.get("printed_precision_policy_sha256"):
            result["printed_precision_policy_sha256"] = precision_pin
        if pin is not None:
            result["census_derivation_registry_sha256"] = pin
        if oxide_pin is not None:
            result["census_oxide_derivation_registry_sha256"] = oxide_pin
        if component_pin is not None:
            result[components.RECEIPT_PIN] = component_pin
        if resource_policy_sha256 is not None:
            result[R1_POLICY_RECEIPT_PIN] = resource_policy_sha256
        if census_composition_formula_registry_sha256 is not None:
            result[COMPOSITION_FORMULA_RECEIPT_PIN] = census_composition_formula_registry_sha256
        complete_report(result, plan, proposal, release, integrity)
    return write_report(out, result, rows)
