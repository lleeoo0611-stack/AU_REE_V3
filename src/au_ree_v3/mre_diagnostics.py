"""Replay a source-bound diagnosis of missing selected Mineral Resource Estimates."""

from collections import Counter, defaultdict
import argparse
import csv
import gzip
import json
from pathlib import Path

from .documents import DocumentCache
from .resource_statement_text import flatten_report_text
from .sources import ContentStore


GATES = (
    "ORIGINAL", "CUTOFF", "PROJECT_SCOPE", "RESOURCE_STATEMENT", "EFFECTIVE_DATE", "COLUMN_ROLE",
    "JORC_CATEGORY", "RESOURCE_CUTOFF", "MATERIAL_BASIS", "CHEMICAL_BASIS", "ARITHMETIC",
    "SELECTION", "FORMULA_INPUTS", "CENSUS_PROJECTION",
)
CATEGORIES = frozenset({"DATA_GAP", "RULE_LIMIT", "ACCESS_BLOCK", "ENGINEERING"})


def missing_resource_keys(ledger):
    """Identify the frozen population from the projected result of each cell."""
    keys = defaultdict(set)
    for row in ledger["cells"]:
        if row["after"]["reason"] == "NO_SELECTED_MRE":
            columns = keys[row["project_id"]]
            if row["column_id"] in columns:
                raise ValueError("The Census worklist repeats a project and column")
            columns.add(row["column_id"])
    return keys


def verify_diagnoses(reviews, baseline, edition_manifest, store):
    """Join review witnesses to exact offline originals and the fixed cell keys."""
    work = missing_resource_keys(baseline)
    by_project = {review["project_id"]: review for review in reviews}
    if len(by_project) != len(reviews) or work.keys() != by_project.keys():
        raise ValueError("MRE reviews must cover each fixed scope exactly once")
    editions = defaultdict(list)
    for edition in edition_manifest["editions"]:
        editions[edition["sha256"]].append(edition)
    prepared = _prepare_documents(reviews, editions, store)
    for project, columns in sorted(work.items()):
        yield _verify_review(by_project[project], columns, editions, prepared)


def _prepare_documents(reviews, editions, store):
    cache = DocumentCache()
    extent = {}
    for review in reviews:
        for witness in review["witnesses"]:
            digest, page = witness["source_sha256"], witness["physical_page"]
            if digest not in editions or type(page) is not int or page < 1:
                raise ValueError("MRE witness lacks a fixed source digest or physical page")
            extent[digest] = max(extent.get(digest, 0), page)
    return {digest: cache.pdf(store.read(digest), digest, page) for digest, page in sorted(extent.items())}


def _verify_review(review, columns, editions, documents):
    first, next_step = (review[key] for key in ("first", "next"))
    if first["gate"] not in GATES or first["category"] not in CATEGORIES or not first["reason"]:
        raise ValueError("MRE review has an invalid first gate")
    if first["category"] == "RULE_LIMIT" and not first.get("decision_or_policy"):
        raise ValueError("A rule limit must identify the governing decision or policy")
    if next_step["gate"] not in GATES or not next_step["reason"]:
        raise ValueError("MRE review has no next gate")
    if not 0 <= review["potential_unlock_cells"] <= len(columns):
        raise ValueError("Potential unlock estimate exceeds the fixed missing cells")
    project = review["project_id"]
    witnesses = [_verify_witness(project, item, editions, documents) for item in review["witnesses"]]
    candidate = review["candidate"]
    if candidate and not any(_is_candidate_witness(candidate, item) for item in witnesses):
        raise ValueError(f"Candidate edition has no verified quotation for {project}")
    if first["category"] == "RULE_LIMIT" and not witnesses:
        raise ValueError(f"Rule-limited scope has no exact original quote for {project}")
    trace = _gate_trace(first, next_step, review.get("passed_gates", ()))
    return {**review, "witnesses": witnesses, "affected_columns": sorted(columns),
            "affected_cells": len(columns), "gate_trace": trace}


def _is_candidate_witness(candidate, witness):
    return all(candidate[key] == witness[key] for key in ("source_sha256", "physical_page"))


def _gate_trace(first, next_step, passed):
    states = {gate: "REVIEWED" for gate in GATES}
    for gate in passed:
        if gate not in states:
            raise ValueError(f"MRE review contains an invalid gate {gate}")
        states[gate] = "PASS"
    index = GATES.index(first["gate"])
    for gate in GATES[index + 1:]:
        if states[gate] == "REVIEWED":
            states[gate] = "DEPENDENT"
    states[first["gate"]] = "FIRST_BLOCKER"
    if next_step["gate"] != first["gate"]:
        states[next_step["gate"]] = "NEXT_GATE"
    return [{"gate": gate, "status": status} for gate, status in states.items()]


def _verify_witness(project, witness, editions, documents):
    digest, page = witness["source_sha256"], witness["physical_page"]
    text = documents[digest].pages[page - 1]
    quote = flatten_report_text(witness["quote"])
    if not quote or quote not in flatten_report_text(text):
        raise ValueError(f"Original quote does not match {project}, {digest}, PDF page {page}: {quote}")
    scoped = [edition for edition in editions[digest] if project in edition["project_ids"]]
    eligible = [edition for edition in scoped if edition["temporal_decision"]["status"] == "ELIGIBLE"]
    return {**witness, "quote": quote, "verified_in_cas": True,
            "scope_registered": bool(scoped), "exact_source_time_eligible": bool(eligible),
            "eligible_capture_refs": sorted({edition["receipt_sha256"] for edition in eligible})}


def diagnosis_totals(reviews):
    """Summarize distinct cases and explain the full missing-cell population."""
    return {"projects": len(reviews), "fixed_missing_cells": sum(row["affected_cells"] for row in reviews),
            "cases_by_category": dict(Counter(row["first"]["category"] for row in reviews)),
            "cases_by_first_blocker": dict(Counter(row["first"]["reason"] for row in reviews)),
            "cas_witnesses": sum(len(row["witnesses"]) for row in reviews)}


def save_diagnosis(path, reviews):
    fields = ("project_id", "project_name", "affected_cells", "source_sha256", "physical_page", "estimate_name",
              "publication_date", "first_gate", "first_reason", "category", "decision_or_policy", "why", "next_gate",
              "next_reason", "next_why", "potential_unlock_cells", "engineering_status", "remaining_gate",
              "remaining_reason", "gate_trace", "affected_columns", "witnesses")
    with Path(path).open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(_csv_fields(review) for review in reviews)


def _compact(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _csv_fields(review):
    first, following = review["first"], review["next"]
    remaining = review.get("remaining", {})
    return {"project_id": review["project_id"], "project_name": review["project_name"],
            "affected_cells": review["affected_cells"], **(review["candidate"] or {}),
            "first_gate": first["gate"], "first_reason": first["reason"], "category": first["category"],
            "decision_or_policy": first.get("decision_or_policy"), "why": first["detail"],
            "next_gate": following["gate"], "next_reason": following["reason"], "next_why": following["detail"],
            "potential_unlock_cells": review["potential_unlock_cells"],
            "engineering_status": review.get("engineering_status"),
            "remaining_gate": remaining.get("gate"), "remaining_reason": remaining.get("reason"),
            **{key: _compact(review[key]) for key in ("gate_trace", "affected_columns", "witnesses")}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reviews", "ledger", "sources", "cas", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    ledger = json.loads(gzip.decompress(args.ledger.read_bytes()))
    reviews = json.loads(args.reviews.read_bytes())
    sources = json.loads(args.sources.read_bytes())
    verified = list(verify_diagnoses(reviews, ledger, sources, ContentStore(args.cas)))
    save_diagnosis(args.out, verified)
    print(json.dumps(diagnosis_totals(verified), sort_keys=True))


if __name__ == "__main__":
    main()
