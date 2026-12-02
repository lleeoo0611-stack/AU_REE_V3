"""Replay exact public proofs for recovered Census text and government locations."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from .contracts import canonical_json
from .contracts.temporal import TEMPORAL_POLICY_VERSION, evaluate_temporal
from .geography import SITE_ROLES
from .native_table_work import COHORT_RECOVERY_SCHEMA
from .official_geography import replay_historical_points, review_official_point_candidates
from .sources import ContentStore, IntegrityError, SCHEMA as SOURCE_MANIFEST, validate_edition_proofs

SCHEMA = "historical-route-evidence-v1"
_INVALID_SOURCE_PROOF = "UNVERIFIED_SOURCE_EDITION_PROOF"
_SCOPE_FIELDS = ("cutoff", "timezone")


def _load(path):
    payload = Path(path).read_bytes()
    return json.loads(payload), sha256(payload).hexdigest()


def _gate(decision, **proof):
    status = {"ELIGIBLE": "PASS", "INELIGIBLE": "FAIL", "CONFLICT": "FAIL"}.get(decision["status"], "BLOCKED")
    return {
        "status": status, "reason": decision["reason"], "decision_id": decision["decision_id"],
        "policy_version": TEMPORAL_POLICY_VERSION, "earliest_proven_public_date": decision["earliest_proven_public_date"],
        "matching_evidence_ids": sorted(decision["matching_evidence_ids"]), **proof,
    }


def _manifests(recovery, sources, assets, additional_sources):
    entries = []
    for path, content in ((sources, assets), *additional_sources):
        manifest, fingerprint = _load(path)
        if (manifest.get("schema") != SOURCE_MANIFEST
                or any(manifest.get(key) != recovery[key] for key in _SCOPE_FIELDS)):
            raise IntegrityError("Route proofs require compatible manifests and the exact research cutoff")
        entries.append((manifest, fingerprint, ContentStore(Path(content))))
    if entries[0][1] != recovery["source_manifest_sha256"] or any(
        manifest["profile_id"] != entries[0][0]["profile_id"] for manifest, _, _ in entries
    ):
        raise IntegrityError("Route proofs differ from the fixed recovery manifest and profile")
    return entries


def _edition_decision(edition, cutoff, proofs):
    return evaluate_temporal(
        source_sha256=edition["sha256"], cutoff=cutoff, observation_role="DOCUMENT",
        publication_date=edition["publication_date"], acquired_at=edition["acquired_at"],
        reacquired_at=edition["reacquired_at"], evidence=proofs,
    )


def _verified_editions(wanted, manifests, cutoff, timezone):
    valid, issues = defaultdict(list), defaultdict(set)
    for manifest, manifest_sha, content in manifests:
        editions = sorted(manifest["editions"], key=lambda item: item["receipt_sha256"])
        for edition in editions:
            digest = edition["sha256"]
            if digest not in wanted:
                continue
            receipt = edition["receipt_sha256"]
            try:
                evidence = validate_edition_proofs(content, edition, timezone)
                decision = _edition_decision(edition, cutoff, evidence)
                if not evidence or canonical_json(decision.to_dict()) != canonical_json(edition["temporal_decision"]):
                    raise IntegrityError("Source temporal evidence does not replay")
            except (OSError, KeyError, TypeError, ValueError):
                issues[digest].add((manifest_sha, receipt, _INVALID_SOURCE_PROOF))
                continue
            proof = {
                "manifest_sha256": manifest_sha, "source_capture_sha256": receipt, "source_edition_id": edition["edition_id"],
                "source_url": edition["url"], "project_ids": sorted(edition["project_ids"]),
                "temporal_status": decision.status, "proof_reference_sha256": sorted({item.reference_sha256 for item in evidence}),
            }
            valid[digest].append((proof, evidence, decision.to_dict()))
    return valid, issues


def _source_refs(validated):
    return [proof for proof, _, _ in validated]


def _text_review(cell, validated, issues, cutoff):
    text = cell["candidate_text_evidence"]
    digest = text["source_sha256"]
    previous = text["temporal_decision"]
    evidence = [
        item for proof, proofs, _ in validated if proof["temporal_status"] not in {"CONFLICT", "INELIGIBLE"}
        for item in proofs
    ]
    decision = evaluate_temporal(
        source_sha256=digest, cutoff=cutoff, observation_role="DOCUMENT", evidence=evidence,
        publication_date=previous["publication_date"], available_date=previous["available_date"],
        availability_role=previous["availability_role"], acquired_at=previous["acquired_at"],
        reacquired_at=previous["reacquired_at"], reported_publication_date=previous["reported_publication_date"],
    ).to_dict()
    # Without new proof, retain the exact old decision and its established reason.
    check = _gate(decision if evidence else previous, proof_editions=_source_refs(validated))
    if issues:
        check["unverified_editions"] = [
            {"manifest_sha256": manifest, "receipt_sha256": receipt, "reason": reason}
            for manifest, receipt, reason in sorted(issues)
        ]
    return {
        "project_id": cell["project_id"], "column": cell["column"], "source_sha256": digest,
        "locators": [anchor["locator"] for anchor in text["anchors"]], "checks": {"CUTOFF": check},
        "previous_temporal_decision_id": previous["decision_id"],
    }


def _point_identity(value):
    return value["project_id"], str(value["native_id"]), value["capture_crs"]


def _point_capture(point, captures):
    candidates = captures[point["source_sha256"]]
    if len(candidates) != 1:
        dataset, separator, _ = point["historical_locator"].partition("; feature ")
        candidates = [row for row in candidates if separator and row["dataset"] == dataset]
    if len(candidates) != 1:
        raise IntegrityError("Historical point capture identity is ambiguous or unavailable")
    return candidates[0]


def _historical_points(recovery, prior, v2_root, store):
    recorded, fingerprint = _load(prior)
    if fingerprint != recovery["government_replay"]["input_receipt_sha256"]:
        raise IntegrityError("Historical locations require their exact recovery input")
    replay = replay_historical_points(v2_root, store, prior=recorded)
    if any(replay[key] != recovery[key] for key in _SCOPE_FIELDS) or (
        replay["counts"] != recovery["government_replay"]["counts"]
    ):
        raise IntegrityError("Historical government queries differ from cohort recovery")
    by_sha = defaultdict(list)
    for row in replay["captures"]:
        by_sha[row["source_sha256"]].append(row)
    points = {_point_identity(row): row for row in replay["points"]}
    return points, by_sha, fingerprint


def _official_candidates(recovery, resources, fixed_assets):
    if resources is None:
        return {}, None
    bindings, original_fixed_manifest, expanded, content = resources
    report = review_official_point_candidates(bindings, original_fixed_manifest, fixed_assets, expanded, content)
    if any(report[key] != recovery[key] for key in _SCOPE_FIELDS):
        raise IntegrityError("Official alternate proof uses a different cutoff or timezone")
    matches = defaultdict(list)
    for case in report["cases"]:
        if case.get("state") == "SHADOW":
            key = case["project_id"], str(case["native_locator"]["native_id"]), case["crs"]
            matches[key].append(case)
    return matches, {
        "bindings_sha256": report["bindings_sha256"], "fixed_manifest_sha256": report["fixed_manifest_sha256"],
        "expanded_manifest_sha256": report["expanded_manifest_sha256"], "status": report["status"],
        "verified_context_cases": sum(map(len, matches.values())),
    }


def _alternate_point(case, original):
    same_point = canonical_json(case["geometry"]) == canonical_json(original["geometry"])
    decision = case["document_temporality"]
    return {
        "case_id": case["case_id"], "source_sha256": case["source_sha256"], "source_url": case["source_url"],
        "dataset": case["dataset"], "capture_receipt_sha256": case["receipt_sha256"], "native_locator": case["native_locator"],
        "source_link": case["project_link"], "location_role": case["location_role"], "crs": case["crs"],
        "same_coordinates": same_point, "same_location_role": case["location_role"] == original["location_role"],
        "feature_effective_date": case["feature_effective_date"], "open_issues": case["open_issues"],
        "document_cutoff": _gate(decision, receipt_sha256=case["receipt_sha256"]),
        "scope_status": "ISSUER_NATIVE_SITE_LINK_REPLAYED" if case["project_link"] else "DISCOVERY_ASSOCIATION_ONLY",
    }


def _geographic_review(cell, original, capture, alternates, verified):
    point = cell["candidate_government_point"]
    if point != original or point["source_sha256"] != capture["source_sha256"]:
        raise IntegrityError("Replayed point is detached from its exact historical route")
    digest = point["source_sha256"]
    candidates = [
        _alternate_point(case, original) for case in alternates if case["dataset"] == capture["dataset"]
    ]
    decision = capture["temporal_decision"]
    exact = [
        case for case in candidates if case["source_sha256"] == digest and case["same_coordinates"]
        and case["same_location_role"] and case["document_cutoff"]["status"] == "PASS"
    ]
    eligible_editions = [row for row in verified if row[0]["temporal_status"] == "ELIGIBLE"]
    if exact:
        cutoff = exact[0]["document_cutoff"]
    elif eligible_editions:
        proof, _, alternate_decision = min(eligible_editions, key=lambda row: row[2]["earliest_proven_public_date"])
        cutoff = _gate(alternate_decision, receipt_sha256=proof["source_capture_sha256"])
    else:
        cutoff = _gate(decision, receipt_sha256=capture["receipt_sha256"], capture_at=capture["acquired_at"])
    if eligible_editions:
        cutoff["verified_additional_editions"] = _source_refs(eligible_editions)
    scope = {"status": "BLOCKED", "reason": "APPROVED_CURRENT_PROJECT_FEATURE_BINDING_MISSING"}
    if point["location_role"] not in SITE_ROLES:
        scope = {"status": "FAIL", "reason": "NATIVE_ROLE_OUTSIDE_MINE_OR_DEPOSIT_POINT"}
    elif any(case["source_link"] and case["same_coordinates"] and case["same_location_role"] for case in candidates):
        scope = {"status": "BLOCKED", "reason": "REPRESENTATIVE_RESEARCH_SITE_APPLICABILITY_UNBOUND"}
    return {
        "project_id": cell["project_id"], "column": cell["column"], "source_sha256": digest,
        "locators": [point["historical_locator"]], "checks": {"CUTOFF": cutoff, "SCOPE": scope},
        "native_feature": {
            "dataset": capture["dataset"], "id": point["native_id"], "id_field": point["native_id_field"],
            "location_role": point["location_role"], "crs": point["capture_crs"], "geometry": point["geometry"],
            "feature_effective_date": point["feature_effective_date"],
            "precision_comparison": point["comparison"], "project_site_identity": scope["reason"],
        },
        "alternate_official_evidence": candidates,
    }


def _counts(rows, gate):
    return dict(sorted(Counter(row["checks"][gate]["reason"] for row in rows).items()))


def assess_route_evidence(
    *, recovery, sources, assets, v2_root, geography_receipt, geography_assets, additional_sources=(),
    official_geography=None,
):
    """Check publication and site scope separately, without editing a historical result."""
    recovered, recovery_sha = _load(recovery)
    if recovered.get("schema") != COHORT_RECOVERY_SCHEMA or recovered.get("status") != "PASS":
        raise IntegrityError("Route evidence requires a successful cohort recovery receipt")
    manifests = _manifests(recovered, sources, assets, additional_sources)
    cells = sorted(recovered["cells"], key=lambda row: (row["project_id"], row["column"]))
    text = [row for row in cells if row.get("candidate_text_evidence")
            and row["candidate_text_evidence"]["temporal_decision"]["status"] != "ELIGIBLE"]
    geographic = [row for row in cells if row.get("candidate_government_point")]
    cutoff, timezone = recovered["cutoff"], ZoneInfo(recovered["timezone"])
    wanted = {row["candidate_text_evidence"]["source_sha256"] for row in text}
    wanted.update(row["candidate_government_point"]["source_sha256"] for row in geographic)
    validated, issues = _verified_editions(wanted, manifests, cutoff, timezone)
    text_rows = [
        _text_review(row, validated[digest], issues[digest], cutoff)
        for row in text for digest in (row["candidate_text_evidence"]["source_sha256"],)
    ]
    points, captures, geography_sha = _historical_points(recovered, geography_receipt, v2_root, geography_assets)
    alternates, official = _official_candidates(recovered, official_geography, assets)
    geographic_rows = [
        _geographic_review(row, points[_point_identity(point)], _point_capture(point, captures),
                           alternates.get(_point_identity(point), ()), validated[point["source_sha256"]])
        for row in geographic for point in (row["candidate_government_point"],)
    ]
    return {
        "schema": SCHEMA, "status": "PASS", "recovery_sha256": recovery_sha,
        "cutoff": cutoff, "timezone": timezone.key, "temporal_policy_version": TEMPORAL_POLICY_VERSION,
        "source_manifest_sha256": manifests[0][1], "additional_source_manifest_sha256": [value[1] for value in manifests[1:]],
        "historical_geography_sha256": geography_sha, "approved_official_geography_inputs": official,
        "counts": {
            "text_cells": len(text_rows), "text_cutoff": _counts(text_rows, "CUTOFF"),
            "geographic_cells": len(geographic_rows), "geographic_cutoff": _counts(geographic_rows, "CUTOFF"),
            "geographic_scope": _counts(geographic_rows, "SCOPE"),
            "geographic_cells_with_official_alternate": sum(bool(row["alternate_official_evidence"]) for row in geographic_rows),
        },
        "text": text_rows, "geography": geographic_rows,
    }
