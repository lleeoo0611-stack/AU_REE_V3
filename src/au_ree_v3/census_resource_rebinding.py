"""Apply researcher rules to the fixed residual Census cohort using original PDF bindings."""

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from gzip import decompress
from hashlib import sha256
import json
from pathlib import Path
import re

from .census_rebinding_review import scan_project_originals
from .census_restatement_review import compare_restatements
from .contracts import canonical_json
from .census_display_evidence import source_anchor
from .development import reported_calendar_date
from .researcher_resource_rules import (
    CUTOFF, DATES, LABEL, RESTATEMENT, SCOPE, SCREENS, cutoff_receipt, date_receipt, label_receipt,
    restatement_receipt, scope_receipt, validate_decisions,
)
from .resource_table_binding import candidate_header_role

LEDGER = "census_remaining_cells_r317.json.gz"
POLICY = "researcher_rule_decisions.json"
RECEIPT = "researcher_rebinding.json.gz"
_DATE_REFERENCE = re.compile(r"\b\d{1,2}\s+[A-Za-z]{3,9}\s+20\d{2}\b")
_DEPOSIT = re.compile(r"\b(?P<name>[A-Z][\w-]*(?: [A-Z][\w-]*){0,5})\s+[Dd]eposit\b")


def load_rebinding(policy_path, ledger_path, cutoff, timezone):
    policy_bytes, ledger_bytes = policy_path.read_bytes(), ledger_path.read_bytes()
    policy = json.loads(policy_bytes)
    validate_decisions(policy, cutoff, timezone)
    ledger = json.loads(decompress(ledger_bytes))
    if ledger["schema"] != "census-display-residual-audit-v1" or ledger["cutoff"] != cutoff:
        raise ValueError("Census residual cohort does not match the researcher decision")
    rows = defaultdict(dict)
    for pid, field, _, status, reason, classification, witness in ledger["rows"]:
        if field in rows[pid]:
            raise ValueError("Duplicate Census residual cell")
        rows[pid][field] = (status, reason, classification, witness)
    pins = {policy_path.name: sha256(policy_bytes).hexdigest(), ledger_path.name: sha256(ledger_bytes).hexdigest()}
    return rows, pins


def _location(proof):
    return {key: proof.get(key) for key in ("sha256", "page", "quote", "locator", "published_at")}


def _is_selected(row, current):
    return any(item["statement_id"] == row["statement_id"]
               or (item["evidence"].get("sha256"), item["evidence"].get("page"), item["scope"] or item["value"])
               == (row["evidence"]["sha256"], row["evidence"]["page"], row["scope"])
               for item in current)


def _rule_candidates(row, cutoff):
    proof, witnesses = row["evidence"], row["witnesses"]
    dates, date_error = date_receipt(proof, row["roles"], witnesses, cutoff)
    restated = (row["roles"].get("ESTIMATE_EFFECTIVE_DATE", {}).get("value") or {}).get("date")
    return {
        SCOPE: scope_receipt(witnesses), DATES: dates, CUTOFF: cutoff_receipt(witnesses),
        RESTATEMENT: restatement_receipt(row["cover"], witnesses, proof, restated),
    }, date_error


def _label_for_item(row, item):
    header, tiers = item["header"], item["tiers"]
    # Require semantic inheritance, rather than counting an ordinary separate units row.
    if not tiers or candidate_header_role(header["text"], item["fields"]["raw_unit"]):
        return None
    semantic = [part["text"] for part in tiers if part != header]
    if not any(candidate_header_role(" ".join((part, header["text"])), item["fields"]["raw_unit"])
               or candidate_header_role(" ".join((header["text"], part)), item["fields"]["raw_unit"])
               for part in semantic):
        return None
    result = label_receipt(row["row_label"], header["text"], inherited=semantic)
    if result:
        result["label_text_as_read"]["column"] = [part["text"] for part in tiers]
        result["label_anchors"] = tiers
    return result


def _try_calendar_day(token):
    try:
        return reported_calendar_date(token)
    except ValueError:
        return None


def _comparison_identity(row, item):
    fields = item["fields"]
    return (row["scope"].casefold(), fields["category"], fields["unit"], fields["basis"],
            fields["material"], canonical_json(row["cutoff"]))


def _linked_originals(row, field, item, rule, candidates):
    if not rule:
        return ()
    citations = {_try_calendar_day(match[0]) for match in _DATE_REFERENCE.finditer(rule["restatement_witness"]["quote"])}
    citations.discard(None)
    return tuple((other, other["measurements"][field]) for other in candidates
                 if field in other["measurements"] and other["evidence"]["sha256"] != row["evidence"]["sha256"]
                 and other["evidence"]["published_at"] in citations
                 and _comparison_identity(other, other["measurements"][field]) == _comparison_identity(row, item))


def _quantity_value(item):
    token = item["value"]
    try:
        return Decimal(token.replace(",", ""))
    except InvalidOperation:
        return token


def reconcile_restatement(row, field, item, rule, candidates):
    """Prefer a linked original edition and retain literal conflicts."""
    originals = _linked_originals(row, field, item, rule, candidates)
    comparison = {"restatement": _location(item["proof"]) | {"value": item["value"]},
                  "originals": [_location(a["proof"]) | {"value": a["value"]} for _, a in originals]}
    if any(_quantity_value(a) != _quantity_value(item) for _, a in originals):
        return item, None, comparison
    if originals:
        _, source = min(originals, key=lambda pair: pair[1]["proof"]["sha256"])
        return source, {**rule, "primary_source_role": "ORIGINAL", **comparison}, None
    return item, {**rule, "primary_source_role": "RESTATEMENT"}, None


def _locations_by_deposit(rows):
    grouped = defaultdict(dict)
    for row in rows:
        for match in _DEPOSIT.finditer(row["scope"]):
            proof = _location(row["evidence"])
            grouped[match["name"]][canonical_json(proof)] = proof
    return {name: list(locations.values()) for name, locations in sorted(grouped.items())}


def _metadata_item(row, field, value, detail, edition):
    if field == "mre_date":
        witnesses = detail.get("estimate_date_witnesses") or ()
        witness = witnesses[0] if witnesses else None
    else:
        witness = detail.get("cutoff_witness") or detail.get("scope_witness")
    proof = row["evidence"]
    if witness:
        proof = source_anchor(edition, page=witness["physical_page"], quote=witness["quote"],
                              locator=witness["locator"], published_at=proof["published_at"], **proof["metadata"])
    return {"value": value, "proof": proof, "fields": {
        "scope": row["scope"], "statement_id": row["statement_id"], "statement_date": "",
        **{name: detail[name] for name in ("date_basis", "scope_basis", "cutoff_basis", "raw_unit") if name in detail},
    }}


def _measurements_for_cell(row, field, results, editions):
    if field == "mre_date" and results[DATES]:
        return _metadata_item(row, field, results[DATES]["value"], results[DATES], editions[row["evidence"]["sha256"]])
    if field == "mre_cutoff" and results[CUTOFF]:
        return _metadata_item(row, field, results[CUTOFF]["value"], results[CUTOFF], editions[row["evidence"]["sha256"]])
    if field == "mre_scope" and results[SCOPE]:
        return _metadata_item(row, field, row["scope"], results[SCOPE], editions[row["evidence"]["sha256"]])
    return row["measurements"].get(field)


def _required_rules(field, existing_scope, item, results, special_reason):
    applicable = set()
    if field == "mre_date":
        applicable.add(DATES)
    if field == "mre_cutoff":
        applicable.add(CUTOFF)
    if field == "mre_scope" or not existing_scope:
        applicable.add(SCOPE)
    if results[RESTATEMENT]:
        applicable.add(RESTATEMENT)
    if item and item.get("header") and results[LABEL]:
        applicable.add(LABEL)
    applicable.update(rule for rule, screens in SCREENS.items() if special_reason in screens)
    return applicable


def _attempt(row, field, current, reason, candidates, cutoff, editions, resolved):
    results, date_error = _rule_candidates(row, cutoff)
    if resolved:
        results[SCOPE] = resolved
    item = _measurements_for_cell(row, field, results, editions)
    results[LABEL] = _label_for_item(row, item) if item and item.get("header") else None
    required = _required_rules(field, current, item, results, reason)
    if not required:
        return None
    passed = {rule: results[rule] for rule in sorted(required) if results[rule]}
    conflict = None
    if item and results[RESTATEMENT] and field in row["measurements"]:
        item, rule, conflict = reconcile_restatement(row, field, item, results[RESTATEMENT], candidates)
        if rule:
            passed[RESTATEMENT] = rule
        else:
            passed.pop(RESTATEMENT, None)
    if item:
        required.add(DATES)  # Each write also needs an eligible edition and a coherent estimate time.
        if results[DATES]:
            passed[DATES] = results[DATES]
    proof = item["proof"] if item else row["evidence"]
    evidence = _location(proof) | {"read_method": (results[LABEL] or {}).get("read_method", ["text_layer", "table_structure"])}
    attempts = {
        "required": sorted(required), "passed": passed, "evidence": evidence,
        "value": item["value"] if item else None,
        "first_blocking_reason": ("VALUE_CONFLICT" if conflict else date_error if date_error else
                                  next((("COLUMN_ROLE" if rule == LABEL else SCREENS[rule][0])
                                        for rule in sorted(required) if rule not in passed), "")),
    }
    if conflict:
        attempts["restatement_conflict"] = conflict
    if item and required == passed.keys() and not conflict and not date_error:
        if not current and field != "mre_scope" and not resolved:
            attempts["first_blocking_reason"] = "PROJECT_SCOPE_UNBOUND"
        elif field not in {"mre_date", "mre_cutoff", "mre_scope"} and not ({LABEL, RESTATEMENT, SCOPE} & required):
            attempts["first_blocking_reason"] = "FIELD_BINDING_UNBOUND"
        else:
            return attempts, item
    return attempts, None


def _candidate_pool(rows, selected):
    chosen = [row for row in rows if _is_selected(row, selected)]
    if chosen or selected:
        return chosen, None
    resolved = [(row, scope_receipt(row["witnesses"])) for row in rows]
    scoped = [(row, result) for row, result in resolved if result]
    pools = {basis: [row for row, proof in scoped if proof["scope_basis"] == basis]
             for basis in ("PROJECT_TOTAL", "SINGLE_DEPOSIT")}
    for basis, pool in pools.items():
        if pool and len({row["scope"].casefold() for row in pool}) == 1:
            proof = next(result for row, result in scoped if row is pool[0])
            return pool, proof
    return [], None


def _originals_in_store(witness, originals, cas):
    expected = {*witness.get("missing_source_sha256", ()), *witness.get("previous_missing_source_sha256", ()),
                *(item["source_sha256"] for item in witness.get("restored_sources", ()) if "source_sha256" in item)}
    # If the ledger identifies an edition, an unrelated same-project document does not substitute for it.
    return sorted(h for h in (expected or originals) if cas.path(h).is_file())


def _write_options(options):
    contexts = {}
    for attempt, item in options:
        if item:
            context = (item["value"], item["fields"].get("scope"), item["fields"].get("category"),
                       item["fields"].get("unit"), item["fields"].get("basis"))
            contexts.setdefault(context, []).append((attempt, item))
    if len(contexts) != 1:
        return None
    return min(next(iter(contexts.values())), key=lambda option: (
        option[0]["passed"].get(RESTATEMENT, {}).get("primary_source_role") == "RESTATEMENT",
        canonical_json(option[1]["proof"]),
    ))


def _confirm_selected_context(project, field, witness_for):
    """Recheck located pre-existing scope and cutoff proofs without altering their entries."""
    if witness_for is None or field not in {"mre_scope", "mre_cutoff"}:
        return ()
    selections = project["cells"][field]["entries"]
    rule, predicate = (SCOPE, scope_receipt) if field == "mre_scope" else (CUTOFF, cutoff_receipt)
    results = []
    for item in selections:
        proof = item["evidence"]
        if not proof.get("sha256") or not proof.get("page") or not proof.get("quote"):
            continue
        located = witness_for(proof["sha256"], proof["page"], proof["quote"])
        if not located:
            continue
        witness = {**located, "locator": proof["locator"]}
        if detail := predicate([witness]):
            results.append({"required": [rule], "passed": {rule: detail}, "review_only": True,
                            "value": item["value"], "evidence": _location(proof) | {"read_method": ["text_layer"]},
                            "first_blocking_reason": ""})
    return results


def _report_row(column, baseline, originals, cas):
    status, reason, classification, witness = baseline
    return {
        "column_id": column, "before_status": status, "before_reason": reason, "before_classification": classification,
        "originals_in_cas": _originals_in_store(witness, originals, cas), "attempts": [],
        "disposition": "PRESERVED" if status == "PRESENT" else "UNRESOLVED",
        "blocking_reason": reason,
    }


def rebind_project(project, cohort, rows, editions, cas, cutoff, *, entry, cell, original_shas,
                   located=None, known_deposits=None, comparisons=None, witness_for=None):
    """Account for all residual cells, and update only jointly qualified blank cells."""
    selected = project["cells"]["mre_scope"]["entries"]
    pool, scope = _candidate_pool(rows, selected)
    binder_deposits = _locations_by_deposit(rows) if not pool else {}
    # Multiple named panels must be visible in the same original before rejecting a project total.
    per_edition = defaultdict(set)
    for name, locations in (known_deposits or {}).items():
        for location in locations:
            per_edition[location["source_sha256"]].add(name)
    grouped_sha = {sha for sha, names in per_edition.items() if len(names) > 1}
    reviewed_deposits = {name: [loc for loc in locs if loc["source_sha256"] in grouped_sha]
                         for name, locs in (known_deposits or {}).items()}
    deposits = binder_deposits or {name: locs for name, locs in reviewed_deposits.items() if locs}
    for field, baseline in cohort.items():
        report = _report_row(field, baseline, original_shas | editions.keys(), cas)
        yield report
        report["attempts"].extend(_confirm_selected_context(project, field, witness_for))
        report["attempts"].extend((located or {}).get(field, ()))
        comparison = (comparisons or {}).get(field)
        if comparison and comparison["comparison"] == "CONFLICT":
            report["attempts"].append({
                "required": [RESTATEMENT], "passed": {}, "evidence": comparison["restatement"] | {"read_method": ["text_layer"]},
                "value": comparison["restatement"]["value"], "first_blocking_reason": "VALUE_CONFLICT",
                "restatement_conflict": comparison,
            })
            report["blocking_reason"] = "VALUE_CONFLICT"
            continue
        if project["cells"][field]["entries"] or not field.startswith(("mre_", "mi_", "inf_", "el_")):
            continue
        proposals = []
        for row in (pool or rows):
            if field not in row["measurements"] and field not in {"mre_date", "mre_scope", "mre_cutoff"}:
                continue
            result = _attempt(row, field, selected, baseline[1], rows, cutoff, editions, scope)
            if result:
                attempt, item = result
                report["attempts"].append(attempt)
                proposals.append((attempt, item))
        if not selected and not pool and len(deposits) > 1 and field in {"mre_scope", "mre_date", "mre_cutoff"}:
            report["blocking_reason"] = "PROJECT_SCOPE_UNBOUND"
            report["scope_outcome"] = "MULTI_DEPOSIT_NO_REPORTED_TOTAL"
            report["deposit_locations"] = deposits
            continue
        if any(a.get("restatement_conflict") for a in report["attempts"]):
            report["blocking_reason"] = "VALUE_CONFLICT"
            continue
        if not (chosen := _write_options(proposals if pool else ())):
            if sum(item is not None for _, item in proposals) > 1:
                report["blocking_reason"] = "VALUE_CONFLICT"
            elif attempts := [a["first_blocking_reason"] for a in report["attempts"] if a["first_blocking_reason"]]:
                # Keep the earliest located blocking screen when no atomic proposal passed.
                report["blocking_reason"] = attempts[0]
            continue
        attempt, item = chosen
        proof = item["proof"]
        receipts = attempt["passed"]
        if not cas.path(proof["sha256"]).is_file() or attempt["evidence"]["page"] is None:
            raise ValueError("An adopted researcher rule must retain a CAS original and original page")
        evidence = {**proof, "metadata": {**proof["metadata"], "researcher_rules": receipts}}
        fields = {**item["fields"], **({"scope_basis": scope["scope_basis"]} if scope else {})}
        project["cells"][field] = cell([entry(item["value"], "AS_REPORTED_RESOURCE", evidence, **fields)])
        report.update(disposition="WRITTEN", write=attempt, blocking_reason="")


def _example_set(ordered):
    unique = {}
    for sample in ordered:
        unique.setdefault((sample["project_id"], sample["column_id"]), sample)
    return list(unique.values())[:3]


def summarize_rebinding(project_audits):
    funnels = {rule: dict(candidate=0, passed=0, written=0) for rule in SCREENS}
    overlap, work, conflicts, deposits = defaultdict(list), Counter(), [], []
    examples, controls, unwritten = defaultdict(list), defaultdict(list), defaultdict(list)
    for project in project_audits:
        pid, name = project["project_id"], project["name"]
        for control in project.get("previously_displayed_controls", ()):
            field = control["column_id"]
            for rule, detail in control["passed"].items():
                controls[rule].append({"project_id": pid, "name": name, "column_id": field, **control["evidence"],
                                       "value": None, "reported_candidate": control["value"], "rule_evidence": detail,
                                       "prior_disposition": "CONTROL_ALREADY_DISPLAYED"})
        for row in project["cells"]:
            key = {"project_id": pid, "name": name, "column_id": row["column_id"]}
            needed = {rule for a in row["attempts"] for rule in a["required"]}
            passed = {rule for a in row["attempts"] for rule in a["passed"]}
            used = row.get("write", {}).get("passed", {})
            if len(needed) > 1:
                overlap[tuple(sorted(needed))].append(key)
            for rule in sorted(needed):
                if rule not in used and len(unwritten[rule]) < 3:
                    relevant = [a for a in row["attempts"] if rule in a["required"]]
                    attempt = min(relevant, key=lambda a: rule not in a["passed"])
                    unwritten[rule].append({**key, **attempt["evidence"], "value": None,
                                            "blocking_reason": attempt["first_blocking_reason"] or row["blocking_reason"],
                                            "reported_candidate": attempt["value"],
                                            "rule_evidence": attempt["passed"].get(rule),
                                            "prior_disposition": row["disposition"]})
                funnels[rule]["candidate"] += 1
                funnels[rule]["passed"] += rule in passed
                funnels[rule]["written"] += rule in used
                if rule in used and len(examples[rule]) < 3:
                    examples[rule].append({**key, **row["write"]["evidence"], "value": row["write"]["value"],
                                           "rule_evidence": used[rule]})
            if row["disposition"] == "UNRESOLVED":
                work[row["column_id"], row["blocking_reason"]] += bool(row["originals_in_cas"])
            for attempt in row["attempts"]:
                if conflict := attempt.get("restatement_conflict"):
                    conflicts.append({**key, **conflict})
            if row.get("deposit_locations"):
                deposits.append({**key, "locations": row["deposit_locations"]})
    priority = [{"column_id": column, "blocker": blocker, "cells_with_originals_in_cas": count}
                for (column, blocker), count in sorted(work.items(), key=lambda pair: (-pair[1], *pair[0]))[:20]]
    return {"funnel": funnels, "multi_rule_overlaps": [{"rule_ids": ids, "cells": keys} for ids, keys in sorted(overlap.items())],
            "worklist_r318": priority, "examples": {
                rule: _example_set(examples[rule] + unwritten[rule] + controls[rule]) for rule in SCREENS
            }, "restatement_conflicts": conflicts,
            "multi_deposit_no_reported_total": deposits}


def load_rebinding_inputs(config, docs, manifest, inputs, evidence_pins):
    rule_path = config.parent / POLICY
    if not rule_path.is_file() or manifest["cutoff"] != "2026-12-01":
        return
    inputs["researcher_rebinding"], pins = load_rebinding(
        rule_path, docs / LEDGER, manifest["cutoff"], manifest["timezone"],
    )
    profile = config / "census_restatement_comparisons_v1.json"
    payload = profile.read_bytes()
    inputs["census_restatement_comparisons"] = json.loads(payload)
    evidence_pins.update(pins | {profile.name: sha256(payload).hexdigest()})
    for name in (Path(__file__).name, "researcher_resource_rules.py", "resource_statement_qualifiers.py",
                 "census_rebinding_review.py", "census_restatement_review.py"):
        evidence_pins[name] = sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()


def scoped_originals(manifest):
    result = defaultdict(set)
    for edition in manifest["editions"]:
        for pid in edition["project_ids"]:
            result[pid].add(edition["sha256"])
    return result


def review_project(project, registry, cohort, rule_rows, scoped, all_shas, survey, qualified,
                   cutoff, labels, profile, *, entry, cell):
    located, deposits, originals = scan_project_originals(registry, cohort, all_shas, scoped, qualified, survey, cutoff)
    for field, attempts in labels.items():
        located.setdefault(field, []).extend(attempts)
    comparisons = dict(compare_restatements(profile, survey, registry.project_id))
    cells = list(rebind_project(
        project, cohort, rule_rows, scoped, survey.cas, cutoff, entry=entry, cell=cell,
        original_shas=all_shas, located=located, known_deposits=deposits, comparisons=comparisons,
        witness_for=survey.witness,
    ))
    controls = [dict(control, column_id=field)
                for field in ("mre_scope", "mre_cutoff") if field not in cohort
                for control in _confirm_selected_context(project, field, survey.witness)]
    return {"project_id": registry.project_id, "name": project["name"], "cells": cells, "originals_reviewed": originals,
            "previously_displayed_controls": controls}
