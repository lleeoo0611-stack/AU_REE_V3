"""Audit a new Census cutoff against the frozen work ledger and value holdout."""

import argparse
from collections import Counter, defaultdict
from datetime import date
import gzip
import json
from pathlib import Path

from au_ree_v3.contracts.temporal import TemporalDecision, evaluate_temporal
from au_ree_v3.fresh_research import verify_source_manifest
from au_ree_v3.issuer_publication import current_window_start
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.sources import ContentStore, validate_edition_proofs

from tools.census_v2_coverage_diagnostic import (
    csv_input, hash_bytes, json_bytes, keyed_recovery_rows, purpose_followup_input, read_json, site_core_cells,
    v3_data, verified_release,
)

KEY = ("project_id", "column_id")
R80 = "5fab2514325c5f96b44f67e43d08a770f30b65c3da1bf189e0c2e948ad36d6d8"
HOLDOUT = "691c4f7afb3222f2ad5a526aedbc5581177742eb5cb814cd75618fa238982daf"
DECISION_INPUTS = (
    "source_sha256", "observation_role", "publication_date", "available_date", "availability_role",
    "acquired_at", "reacquired_at", "effective_date", "event_date", "reported_publication_date",
    "historical_date_upper_bound", "historical_bound_publication_rule",
)
ORDER_ONLY = "DISPLAY_ORDER_CHANGED_WITH_IDENTICAL_REPORTED_FACTS"
OPTIONAL_SERIALIZED_FIELDS = (
    "historical_date_upper_bound", "historical_bound_publication_rule", "historical_bound_origin_decision_id",
    "archived_publication_upper_bound", "relies_on_archived_publication",
)


def pinned_inputs(history):
    stem = "census_holder_purpose_release"
    release_path = history / f"{stem}_manifest_v1.json"
    receipt, _ = read_json(history / f"{stem}_receipt_v1.json")
    if hash_bytes(release_path.read_bytes()) != R80 or receipt["release_id"] != R80:
        raise ValueError("R80 release identity changed")
    disposition = history / "census_purpose_gap_dispositions_v1.csv.gz"
    content = disposition.read_bytes()
    if hash_bytes(content) != receipt["files"][disposition.name]["sha256"]:
        raise ValueError("R80 disposition is not the frozen receipt artifact")
    old = keyed_recovery_rows(csv_input(gzip.decompress(content))[1], KEY)
    _, _, historical, _, _, _ = purpose_followup_input(history)
    cohort = keyed_recovery_rows(historical["cells"], KEY)
    frozen, digest = read_json(history / "census_method_decisions_r76_fixed_cohort_v1.json.gz")
    holdout = {tuple(item[part] for part in KEY) for item in frozen["cells"]}
    if len(old) != 1180 or cohort.keys() != old.keys() or digest != HOLDOUT or len(holdout) != 475:
        raise ValueError("Frozen Census work or holdout keys changed")
    return release_path, cohort, old, holdout


INCREMENTAL_ROUNDS = {
    "r81": ("census_rolling_cutoff_release", "c345711259d025dd9b86c0f0ff1f5bf0cf2730852c82586aeac99bff1df95a75", 1),
    "r82": ("census_capture_edition_release", "b61ca9bb9ff4bcb521976f5df311270b341faf9a5b61d3ff228a013bd0764b3c", 2),
}


def incremental_pinned_inputs(history, prior_round="r81"):
    """Keep the work cohort fixed while comparing to the exact earlier decisions."""
    _, cohort, _, holdout = pinned_inputs(history)
    stem, release, version = INCREMENTAL_ROUNDS[prior_round]
    path = history / f"{stem}_manifest_v1.json"
    receipt, _ = read_json(history / f"{stem}_receipt_v1.json")
    if hash_bytes(path.read_bytes()) != release or receipt["release_id"] != release:
        raise ValueError(f"{prior_round.upper()} release identity changed")
    source = history / f"census_rolling_cutoff_ledger_v{version}.json.gz"
    payload = source.read_bytes()
    if hash_bytes(payload) != receipt["files"][source.name]["sha256"]:
        raise ValueError(f"{prior_round.upper()} ledger fingerprint differs from its release receipt")
    prior = json.loads(gzip.decompress(payload))
    previous = keyed_recovery_rows(prior["cells"], KEY)
    if prior["after_release"] != release or cohort.keys() != previous.keys():
        raise ValueError("Incremental research ledger must use the fixed release and work cohort")
    return path, cohort, previous, holdout


def checked_build(build, release_file, display):
    release_id, release = verified_release(build, release_file)
    _, _, _, census, build_receipt, census_receipt = v3_data(build)
    if release["cutoff"] != build_receipt["research_cutoff"] or release["cutoff"] != census_receipt["research_cutoff"]:
        raise ValueError("Release and scientific reports disagree on study cutoff")
    site, display_hash = site_core_cells(display, release["build_receipt_sha256"], release_id)
    cells = keyed_recovery_rows(census.values(), KEY)
    return cells, site, census_receipt, build_receipt, release_id, display_hash


def capture_decisions(profile, prior_cutoff, source_manifest, cas):
    registry = load_registry(profile.registry_path)
    verified = verify_source_manifest(profile, source_manifest, registry, cas)
    captures, projects, proof_by_id = {}, defaultdict(list), {}
    verified_receipts = set(verified["verified_capture_sha256"])
    failures = {record["receipt_sha256"]: record for record in verified["failures"]}
    for edition in source_manifest["editions"]:
        key = edition["receipt_sha256"]
        source = edition["sha256"]
        captured = {"source_sha256": source, "edition_id": edition["edition_id"]}
        if key in verified_receipts:
            proofs = validate_edition_proofs(cas, edition, profile.timezone)
            proof_by_id.update((item.evidence_id, item) for item in proofs)
            previous = recheck(edition["temporal_decision"], prior_cutoff, proofs)
            captured.update(evaluation="RECOMPUTED_FROM_EXACT_CAPTURE", current=edition["temporal_decision"],
                            old_cutoff=previous)
        else:
            captured.update(evaluation=failures[key]["status"], reason=failures[key]["reason"])
        captures[key] = captured
        for project in edition["project_ids"]:
            projects[project].append(key)
    return captures, projects, proof_by_id, verified


def recheck(decision, cutoff, proofs, bound_origin=None):
    inputs = {name: decision[name] for name in DECISION_INPUTS if name in decision}
    return evaluate_temporal(cutoff=cutoff, evidence=proofs, historical_bound_origin=bound_origin, **inputs).to_dict()


def typed_temporal_records(node, *, project=None):
    """Walk already hash-verified research artifacts, preserving typed provenance."""
    if isinstance(node, list):
        for child in node:
            yield from typed_temporal_records(child, project=project)
    elif isinstance(node, dict):
        project = node.get("project_id", project)
        if {"decision_id", "evidence_ids", "observation_role", "cutoff"} <= node.keys():
            yield project, node
            return
        for key, child in node.items():
            yield from typed_temporal_records(child, project=key if key.startswith("AU-") else project)


def typed_decisions(build, census_receipt, proof_by_id, cutoff):
    records = {
        "CENSUS_TYPED_VALIDATORS": census_receipt,
        "OBSERVATION_EXTRACTION": read_json(build / "observations/extraction.json")[0],
        "MCDA_SELECTION": read_json(build / "decision/mcda_inputs.json")[0],
    }
    admission_path = build / "observations/admission_decisions.jsonl"
    admission_sha = records["OBSERVATION_EXTRACTION"]["admission_artifact_sha256"][admission_path.name]
    if hash_bytes(admission_path.read_bytes()) != admission_sha:
        raise ValueError("Admission judgments disagree with the exact extraction receipt")
    records["RESOURCE_ADMISSION"] = [json.loads(line) for line in admission_path.read_text().splitlines()]
    decisions, projects = {}, defaultdict(set)
    work = [(origin, project, decision) for origin, record in records.items()
            for project, decision in typed_temporal_records(record)]
    known = {decision["decision_id"]: decision for _, _, decision in work}
    for origin, project, decision in work:
        decision_id = decision["decision_id"]
        if project:
            projects[project].add(decision_id)
        if decision_id not in decisions:
            bound_origin = checked_bound_origin(decision, known, proof_by_id, cutoff)
            decisions[decision_id] = checked_typed_decision(decision, proof_by_id, cutoff, origin, bound_origin)
    return decisions, projects


def checked_bound_origin(decision, known, proof_by_id, cutoff):
    key = decision.get("historical_bound_origin_decision_id")
    if key is None:
        return None
    original = known.get(key)
    if original is None or original.get("historical_bound_origin_decision_id") is not None:
        raise ValueError("Reaffirmation has no independent authenticated origin decision")
    verified = checked_typed_decision(original, proof_by_id, cutoff, "OBSERVATION_EXTRACTION")
    return TemporalDecision(**verified["decision"])


def checked_typed_decision(decision, proof_by_id, cutoff, origin, bound_origin=None):
    if decision["cutoff"] != cutoff:
        raise ValueError("Typed evidence was evaluated at a different study cutoff")
    proof_ids = set(decision["evidence_ids"])
    if proof_ids <= proof_by_id.keys():
        proofs = [proof_by_id[key] for key in sorted(proof_ids)]
        replayed = recheck(decision, cutoff, proofs, bound_origin)
        # JSON normalizes the TemporalDecision's tuple fields to arrays.
        serialized = {key: value for key, value in decision.items()
                      if value is not None or key not in OPTIONAL_SERIALIZED_FIELDS}
        if json.loads(json_bytes(replayed)) != serialized:
            raise ValueError("Typed temporal evaluation differs from verified exact-edition proof")
        return {"evaluation": "RECOMPUTED_FROM_EXACT_CAPTURE", "origin": origin, "decision": replayed}
    # Government and exchange publisher records have distinct non-document
    # verification contracts. Here the authenticated execution result is used.
    if origin != "CENSUS_TYPED_VALIDATORS":
        raise ValueError(f"Unexpected external temporal proof in {origin}")
    return {"evaluation": "EXECUTED_BY_TYPED_VALIDATOR_IN_VERIFIED_BUILD", "origin": origin, "decision": decision}


def cell_value(cell, site):
    return (cell["value"], site["value"] if cell["value_state"] == "UNKNOWN" and site else cell["value"])


def reported_value_member(record):
    """Hash the reported fact without release-dependent temporal decision IDs."""
    context = {key: value for key, value in record["context"].items() if key != "temporal_decision_id"}
    return hash_bytes(json_bytes({**record, "context": context}))


def projection(cell, site):
    fields = ("value", "value_state", "value_origin", "reason", "source_sha256", "locator",
              "temporal_status", "temporal_decision_id", "data_role", "rules_sha256")
    result = {key: cell[key] for key in fields}
    result["website_value"] = cell_value(cell, site)[1]
    if cell["value_origin"] == "METADATA_SUMMARY" and cell["metadata_evidence"]:
        metadata = json.loads(cell["metadata_evidence"])
        result["verified_source_count"] = metadata.get("verified_distinct_source_count")
    if site and cell["value_state"] == "UNKNOWN":
        result["website_source_sha256"] = sorted({r["source_sha256"] for r in site["reported"] if r.get("source_sha256")})
        result["website_locators"] = sorted({r["locator"] for r in site["reported"] if r.get("locator")})
        result["website_reported_members"] = sorted(reported_value_member(row) for row in site["reported"])
    return result


def change_reason(before, current, edition_checks, prior_profile, current_profile, issuer):
    if (before["value"], before["website_value"]) == (current["value"], current["website_value"]):
        return None
    members = current.get("website_reported_members")
    if (before["value"] == current["value"] and members and members == before.get("website_reported_members")
            and Counter(before["website_value"].split(" | ")) == Counter(current["website_value"].split(" | "))):
        return ORDER_ONLY
    if (before.get("verified_source_count") != current.get("verified_source_count")
            and current.get("verified_source_count") is not None):
        return "VERIFIED_SOURCE_INVENTORY_COUNT_CHANGED"
    source = current["source_sha256"]
    related = [check for check in edition_checks if check["source_sha256"] == source
               and check["evaluation"] == "RECOMPUTED_FROM_EXACT_CAPTURE"]
    if any(check["current"]["status"] == "ELIGIBLE" and check["old_cutoff"]["status"] != "ELIGIBLE"
           for check in related):
        return "RESEARCH_CUTOFF_ADVANCED"
    publication = issuer.get("verified_announcement", {}).get("public_on")
    if publication and issuer.get("source_sha256") != source:
        publication = None
    if publication:
        publication_day = date.fromisoformat(publication)
        current_window = current_window_start(current_profile.research_cutoff, current_profile.issuer_announcement_window_months)
        window_start = current_window_start(prior_profile.research_cutoff, prior_profile.issuer_announcement_window_months)
        if current_window <= publication_day < window_start:
            return "ISSUER_WINDOW_EXPANDED"
        if prior_profile.research_cutoff < publication_day <= current_profile.research_cutoff:
            return "RESEARCH_CUTOFF_ADVANCED"
    if before["source_sha256"] != source and source:
        return "NEW_OR_UPDATED_VERIFIED_EVIDENCE"
    if before.get("website_source_sha256") != current.get("website_source_sha256") and current.get("website_source_sha256"):
        return "NEW_OR_UPDATED_VERIFIED_DISPLAY_EVIDENCE"
    if before["rules_sha256"] != current["rules_sha256"] and current["rules_sha256"]:
        return "VERSIONED_PROJECTION_RULE_CHANGE"
    if not current["value"] and not current["website_value"]:
        return "PRIOR_PROJECTION_LOST_REQUIRES_EXPLANATION"
    if before["value_origin"] != current["value_origin"] and current["value_origin"]:
        return "EVIDENCE_ROLE_TRANSITION"
    if before["reason"] != current["reason"]:
        return "REPLAYED_PROJECTION_OUTCOME_CHANGED"
    return "UNEXPLAINED_VALUE_CHANGE"


def exact_history_checks(row, project_checks, captures):
    historical_sha = set(row.get("v2_source_sha256", ())) | set(row.get("exact_project_edition_sha256", ()))
    matches = [key for key in project_checks if captures[key]["source_sha256"] in historical_sha]
    if not historical_sha:
        reason = "HISTORICAL_CELL_HAS_NO_EXACT_DOCUMENT_IDENTIFIER"
    elif not matches:
        reason = "HISTORICAL_EXACT_EDITION_NOT_LINKED_AT_NEW_CUTOFF"
    elif any(captures[key].get("current", {}).get("status") == "ELIGIBLE" for key in matches):
        reason = "EXACT_EDITION_TIME_ELIGIBLE_SUBJECT_TO_TYPED_PURPOSE"
    elif any(captures[key]["evaluation"] in {"BLOCKED", "FAIL"} for key in matches):
        reason = "HISTORICAL_EXACT_CAPTURE_CANNOT_BE_VERIFIED"
    else:
        reason = "EXACT_HISTORICAL_EDITION_NOT_TIME_ELIGIBLE"
    return matches, reason


def work_disposition(previous, current, temporal_reason, has_eligible_routes):
    if current["value_state"] != "UNKNOWN" or current["website_value"]:
        return "PASS", "CURRENT_REPLAYED_PROJECTION"
    if previous["execution_status"] == "PASS":
        return "BLOCKED", "PRIOR_PROJECTION_ABSENT_AFTER_CURRENT_REPLAY"
    if temporal_reason == "EXACT_HISTORICAL_EDITION_NOT_TIME_ELIGIBLE" and not has_eligible_routes:
        return "BLOCKED", temporal_reason
    # Retain source/semantic blockers from the executed R80 purpose review if
    # a cutoff change did not establish a new admissible projection.
    return previous["execution_status"], previous["reason"]


def issuer_rows(census):
    return {(row["project_id"], row["column_id"]): row
            for row in census["attribute_assessments"]["issuer_current_attributes"]}


def domain_scope(old_census, census, old_cells, cells):
    issuer = issuer_rows(census)
    issuer_keys = set(issuer) | issuer_rows(old_census).keys()
    applicability = {key for key, row in cells.items() if row["value_state"] == "NOT_APPLICABLE"
                     or old_cells[key]["value_state"] == "NOT_APPLICABLE"}
    holder = {(row["project_id"], "has_treo_resource")
              for row in census["attribute_assessments"]["project_holder_review"]["rows"]}
    return issuer, issuer_keys | applicability | holder


def compare_cells(cohort, previous, holdout, baselines, candidate, captures, projects, typed_projects, profiles):
    old_cells, old_site, old_census = baselines[:3]
    cells, site, census = candidate[:3]
    issuers, domain_keys = domain_scope(old_census, census, old_cells, cells)
    values = {}
    for key in sorted(set(cohort) | holdout | domain_keys):
        site_key = ":".join(key)
        before = projection(old_cells[key], old_site.get(site_key))
        after = projection(cells[key], site.get(site_key))
        values[key] = (before, after, change_reason(before, after, (captures[x] for x in projects[key[0]]),
                                                    *profiles, issuers.get(key, {})))
    rows = []
    for key, row in sorted(cohort.items()):
        project = key[0]
        prior, current, change = values[key]
        exact, temporal = exact_history_checks(row, projects[project], captures)
        status, reason = work_disposition(previous[key], current, temporal, any(
            captures[item].get("current", {}).get("status") == "ELIGIBLE" for item in projects[project]
        ))
        rows.append({"project_id": project, "column_id": key[1], "family": row["family"], "before": prior,
                     "after": current, "exact_historical_capture_refs": exact, "historical_time_result": temporal,
                     "project_capture_refs": projects[project], "typed_time_decision_refs": sorted(typed_projects[project]),
                      "r80_first_open_gate": previous[key].get("first_open_gate", previous[key].get("r80_first_open_gate")),
                     "r80_purpose_reason": previous[key].get("r80_purpose_reason", previous[key]["reason"]),
                     **({"prior_work_disposition": previous[key]["reason"]}
                        if "first_open_gate" not in previous[key] else {}),
                     "execution_status": status, "reason": reason, "change": change})
    return rows, {key: values[key] for key in holdout}, {key: values[key] for key in domain_keys}


def differences(values):
    return [{"project_id": key[0], "column_id": key[1], "before": before, "after": after, "reason": reason}
            for key, (before, after, reason) in sorted(values.items()) if reason]


def write_ledger(args):
    prior_round = getattr(args, "prior_round", "r80")
    if prior_round in INCREMENTAL_ROUNDS:
        prior_release_path, cohort, previous, holdout = incremental_pinned_inputs(args.history, prior_round)
    else:
        prior_release_path, cohort, previous, holdout = pinned_inputs(args.history)
    prior = checked_build(args.prior_build, prior_release_path, args.prior_display)
    current = checked_build(args.build, args.release, args.display)
    profile = load_profile(args.profile)
    old_profile = load_profile(args.prior_profile)
    manifest, manifest_sha = read_json(args.sources)
    if current[3]["input_artifacts"]["sources"] != manifest_sha or current[3]["input_artifacts"]["profile"] != profile.sha256:
        raise ValueError("Candidate capture or profile differs from the verified build inputs")
    if prior[3]["input_artifacts"]["profile"] != old_profile.sha256:
        raise ValueError("Prior comparison profile differs from the frozen baseline")
    old_cutoff = old_profile.research_cutoff.isoformat()
    captures, projects, proof_by_id, verified = capture_decisions(profile, old_cutoff, manifest, ContentStore(args.cas))
    typed, typed_projects = typed_decisions(args.build, current[2], proof_by_id, manifest["cutoff"])
    rows, values, issuer = compare_cells(cohort, previous, holdout, prior, current, captures, projects, typed_projects,
                                         (old_profile, profile))
    changed = differences(values)
    order_changes = [row for row in changed if row["reason"] == ORDER_ONLY]
    changed = [row for row in changed if row["reason"] != ORDER_ONLY]
    issuer_changed = differences(issuer)
    execution = Counter(row["execution_status"] for row in rows)
    statuses = Counter(row["historical_time_result"] for row in rows)
    generic = sum(row["reason"] == "PURPOSE_REVIEW_INSUFFICIENT" for row in rows)
    unexplained = {"UNEXPLAINED_VALUE_CHANGE", "PRIOR_PROJECTION_LOST_REQUIRES_EXPLANATION"}
    status = "PASS" if (verified["status"] == "PASS" and not generic and not execution["NOT_RUN"]
                        and not any(row["reason"] in unexplained for row in changed)) else "BLOCKED"
    ledger = {"schema": "rolling-census-time-ledger-v1", "before_release": prior[4], "after_release": current[4],
              "source_captures": captures, "typed_temporal_decisions": typed, "cells": rows,
              "fixed_value_holdout_changes": changed, "fixed_display_order_changes": order_changes,
              "holder_or_issuer_projection_changes": issuer_changed}
    args.out.mkdir(parents=True, exist_ok=True)
    version = INCREMENTAL_ROUNDS[prior_round][2] + 1 if prior_round in INCREMENTAL_ROUNDS else 1
    output = args.out / f"census_rolling_cutoff_ledger_v{version}.json.gz"
    output.write_bytes(gzip.compress(json_bytes(ledger), mtime=0))
    summary = {"schema": "rolling-census-audit-v1", "status": status, "prior_cutoff": old_cutoff,
               "cutoff": manifest["cutoff"], "prior_release": prior[4], "release_id": current[4],
               "prior_display_sha256": prior[5], "display_sha256": current[5],
               "source_manifest_sha256": manifest_sha, "source_verification": verified["status"],
               "project_scoped_editions": len(captures), "temporal_typed_evaluations": Counter(
                   item["evaluation"] for item in typed.values()), "fixed_work_keys": len(rows), "execution": execution,
               "not_run": execution["NOT_RUN"], "generic_purpose_blockers": generic,
               "historical_scope_temporal_outcomes": statuses, "fixed_holdout_keys": len(values),
               "fixed_holdout_value_changes": len(changed), "fixed_holdout_display_order_changes": len(order_changes),
               "fixed_holdout_reasons": Counter(row["reason"] for row in changed),
               "holder_or_issuer_comparison_keys": len(issuer), "holder_or_issuer_value_changes": len(issuer_changed),
               "files": {output.name: {"bytes": output.stat().st_size, "sha256": hash_bytes(output.read_bytes())}}}
    (args.out / f"census_rolling_cutoff_audit_v{version}.json").write_bytes(json_bytes(summary))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("history", "prior-build", "prior-display", "prior-profile", "build",
                  "release", "display", "profile", "sources", "cas", "out"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    parser.add_argument("--prior-round", choices=("r80", *INCREMENTAL_ROUNDS), default="r80")
    print(json_bytes(write_ledger(parser.parse_args())).decode(), end="")
