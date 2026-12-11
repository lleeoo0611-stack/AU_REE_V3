"""Evidence requirements, auditing and the continuation state for the Census binding loop."""

from collections import Counter, defaultdict
from hashlib import sha256
from math import ceil
from random import Random

from .contracts import canonical_json
from .researcher_resource_rules import DECISION_SCREENS, SCREENS

TERMINALS = ("PRESENT", "NOT_IN_SOURCES", "NOT_APPLICABLE", "NEEDS_RESEARCHER_DECISION")
UNSETTLED = "UNRESOLVED"
MISSING = "UNRESOLVED_ORIGINAL_MISSING"
AUDITED_STATES = ("NOT_IN_SOURCES", "NEEDS_RESEARCHER_DECISION")
RULES = tuple(DECISION_SCREENS)
CHECKS = {"ORIGINAL", "PUBLICATION_DATE", "PROJECT_SCOPE", "COLUMN_ROLE", "JORC_CATEGORY",
          "MATERIAL_BASIS", "CHEMICAL_BASIS", "ARITHMETIC", "CUTOFF", "COMPATIBILITY"}
EXCLUSIONS = {"OTHER_COMMODITY", "OTHER_PROJECT", "HISTORICAL_SUPERSEDED", "NOT_A_VALUE"}


def snapshot_hash(value):
    return sha256(canonical_json(value).encode()).hexdigest()


def _has_origin(evidence):
    return all(evidence.get(field) for field in ("sha256", "quote", "locator")) and bool(
        evidence.get("page") or (evidence.get("metadata", {}).get("availability_basis") == "GOV_LAYER_REQUERY"
                                 and evidence["locator"].startswith("feature=")))


def validate_terminal(state, evidence):
    """Reject definitive labels when one of their mandatory evidence classes is missing."""
    if state == "PRESENT":
        return _has_origin(evidence) and bool(evidence.get("rule_id") or evidence.get("rule_ids"))
    if state == "NOT_APPLICABLE":
        return _has_origin(evidence) and bool(evidence.get("rule_id"))
    if state == "NOT_IN_SOURCES":
        documents = evidence.get("documents", ())
        attempts = evidence.get("attempts", ())
        return bool(documents and attempts and evidence.get("keywords_sha256")) and all(
            set(document["methods"]) >= {"text_layer", "ocr"} and document["all_pages_read"] and document["attempt_result"]
            for document in documents
        ) and all(
            item.get("status") == "NO_MATCH" or (item.get("exclusion") in EXCLUSIONS and _has_origin(item))
            for item in attempts
        )
    if state == "NEEDS_RESEARCHER_DECISION":
        checks = evidence.get("checks", {})
        draft = evidence.get("draft", {})
        return (_has_origin(evidence) and evidence.get("candidate_value") is not None
                and (set(SCREENS) | CHECKS) <= checks.keys()
                and all(result.get("status") in {"PASS", "FAIL", "NOT_APPLICABLE"} and result.get("detail")
                        for result in checks.values())
                and any(result["status"] == "FAIL" for result in checks.values())
                and bool(draft.get("proposal")) and draft.get("changes_approved_rule") is False
                and bool(draft.get("simulation_sha256")) and bool(set(map(tuple, draft.get("unlocks", ())))))
    if state == MISSING:
        return bool(evidence.get("missing_sha256"))
    return state == UNSETTLED


def build_decision_queue(cells):
    """Deduplicate assessed rule proposals by the rule condition they would change."""
    by_rule = {}
    for row in cells:
        if row["state"] != "NEEDS_RESEARCHER_DECISION":
            continue
        evidence = row["evidence"]
        if not validate_terminal(row["state"], evidence):
            raise ValueError("A rule proposal is missing mandatory source or dry-run evidence")
        draft = evidence["draft"]
        key = draft["failure_condition"], draft["proposal"]
        item = by_rule.setdefault(key, {**draft, "unlocks": [], "examples": []})
        if item["simulation_sha256"] != draft["simulation_sha256"]:
            raise ValueError("Repeated draft has conflicting dry runs")
        item["unlocks"].extend(draft["unlocks"])
        if len(item["examples"]) < 3:
            item["examples"].append({k: evidence[k] for k in ("sha256", "page", "quote", "candidate_value")})
    for draft in by_rule.values():
        draft["unlocks"] = sorted({tuple(key) for key in draft["unlocks"]})
        draft["unlock_count"] = len(draft["unlocks"])
    return sorted(by_rule.values(), key=lambda item: (-item["unlock_count"], item["failure_condition"], item["proposal"]))


def audit_sample(cells, seed, *, full=False):
    """Deterministically sample new terminal labels, or a final cross-column holdout."""
    rng = Random(seed)
    buckets = defaultdict(list)
    for row in cells:
        if row["state"] in AUDITED_STATES and (full or row["changed"]):
            key = row["column_id"] if full else row["state"]
            buckets[key].append((row["project_id"], row["column_id"]))
    sampled = []
    for key, items in sorted(buckets.items()):
        n = min(len(items), 5 if full else max(10, ceil(len(items) * .10)))
        sampled.extend(rng.sample(sorted(items), n))
    return sampled[:200] if full else sampled


def diagnostic_sample(cells, attempts, seed):
    """Choose original candidates across field families for a separate diagnostic audit."""
    rng = Random(seed)
    pools = defaultdict(list)
    for row in cells:
        if row["state"] != UNSETTLED:
            continue
        pid, field = row["project_id"], row["column_id"]
        traces = attempts.get((pid, field), {}).get("binding_attempts", ())
        if not any(item.get("page") and item.get("sha256") for item in traces):
            continue
        family = field if field in {"coordinates", "tenements"} else (
            "composition" if field.startswith("el_") else "resources" if field.startswith(("mi_", "inf_", "mre_")) else "other")
        pools[family].append((pid, field))
        if any(item["blocking_reason"] == "PUBLICATION_DATE_UNBOUND" for item in traces):
            pools["publication"].append((pid, field))
        if any("ocr" in item.get("read_method", ()) for item in traces):
            pools["ocr"].append((pid, field))
    samples = {family: rng.sample(sorted(keys), min(3, len(keys))) for family, keys in sorted(pools.items())}
    return samples

def audit_result(sample, outcomes, seed):
    misses = [x for x in outcomes if x["status"] == "MISSED_COMPATIBLE_VALUE"]
    completed = sum(x["status"] in {"CHECKED", "MISSED_COMPATIBLE_VALUE"} for x in outcomes)
    rate = len(misses) / completed if completed else None
    return {
        "seed": seed, "sample_size": len(sample), "sample": sample, "completed": completed,
        "missed": len(misses), "missed_cells": misses, "outcomes": outcomes, "miss_rate": rate,
        "status": (
            "FAIL" if rate is not None and rate > .05
            else "PASS" if sample and completed == len(sample)
            else "BLOCKED" if sample else "NOT_RUN"
        ),
    }


def stop_check(cells, history, audit, final, *, require_audit=True):
    requirement = {"all_cells_settled": not any(cell["state"] == UNSETTLED for cell in cells),
                   "last_two_rounds_zero_numeric": len(history) >= 2 and history[-2:] == [0, 0]}
    if require_audit:
        requirement |= {"last_audit_at_most_five_percent": audit["status"] == "PASS" and audit["miss_rate"] <= .05,
                        "final_audit_at_most_five_percent": final["status"] == "PASS" and final["miss_rate"] <= .05}
    return requirement


def final_binding_report(report, missing):
    """Generate the final report only after all four stopping criteria succeed."""
    if not report["stop_check"] or not all(report["stop_check"].values()):
        return None
    lines = ["# Census evidence binding final report", "", "| Column | " + " | ".join(TERMINALS) + " |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for field, counts in sorted(report["terminal_states"]["by_column"].items()):
        lines.append("| " + " | ".join((field, *(str(counts[state]) for state in TERMINALS))) + " |")
    lines.extend(["", "## Researcher decisions", ""])
    for item in report["decision_queue"][:20]:
        lines.append(f"- {item['proposal']} (simulated unlocks {item['unlock_count']})")
        for example in item["examples"][:3]:
            quote = " ".join(example["quote"].split())
            lines.append(f"  - SHA-256 `{example['sha256']}`, PDF page {example['page']}, {quote}")
    lines.extend(["", "## Missing originals", ""])
    for item in missing:
        links = " · ".join(item["urls"])
        lines.append(f"- SHA-256 `{item['sha256']}`, {item['affected_cells']} affected cells. {links}")
    audit = report["final_audit"]
    lines.extend(["", "## Independent audit", "",
                  f"Seed {audit['seed']}, {audit['completed']} checked, {audit['missed']} missed." ])
    for item in audit["missed_cells"]:
        lines.append(f"- `{item['project_id']} / {item['column_id']}`")
    return ("\n".join(lines) + "\n").encode()


def terminal_summary(cells):
    counts = dict.fromkeys((*TERMINALS, UNSETTLED), 0)
    if any(row["state"] == MISSING for row in cells):
        counts[MISSING] = 0
    by_column = defaultdict(lambda: dict.fromkeys(counts, 0))
    for row in cells:
        counts[row["state"]] += 1
        by_column[row["column_id"]][row["state"]] += 1
    return {"total": len(cells), "counts": counts, "by_column": dict(by_column)}


def prioritize_bindings(open_rows, previous, *, cas_sha, policy_sha):
    """Requeue only unattempted work or work affected by a new CAS/policy stamp."""
    active = []
    for row in open_rows:
        key = row["column_id"], row["blocking_reason"]
        old = previous.get(key, {})
        unchanged = (old.get("cas_sha256"), old.get("policy_sha256")) == (cas_sha, policy_sha)
        if unchanged and old.get("locations") == old.get("writes") == 0:
            continue
        active.append(row)
    return sorted(active, key=lambda row: (-row["cells_with_cas_originals"], row["column_id"], row["blocking_reason"]))


def ablation(pending, chooser):
    modes = {"A": frozenset(RULES), "B0": frozenset(), **{
        f"B{i}": frozenset(RULES) - {rule} for i, rule in enumerate(RULES, 1)
    }}
    out = {mode: {key: value for key, items in pending.items() if (value := chooser(items, enabled))}
           for mode, enabled in modes.items()}
    active = out["A"]
    return out, {
        "scenarios": {mode: {"enabled": sorted(modes[mode]), "written": sum(
            value["state"] == "PRESENT" for value in selected.values()), "terminalized": len(selected),
            "selection_sha256": snapshot_hash([[*key, value] for key, value in sorted(selected.items())])}
                      for mode, selected in out.items()},
        "by_rule": {rule: {"independent_writes": sum(value["state"] == "PRESENT"
                                                          and out[f"B{i}"].get(key, {}).get("state") != "PRESENT"
                                                          for key, value in active.items()),
                           "independent_non_present": sum(value["state"] != "PRESENT" and key not in out[f"B{i}"]
                                                               for key, value in active.items())}
                    for i, rule in enumerate(RULES, 1)},
        "active_increment": sum(value["state"] == "PRESENT" for value in active.values()) - sum(
            value["state"] == "PRESENT" for value in out["B0"].values()),
        "overlaps": dict(Counter("+".join(value["rules"]) for value in active.values() if len(value["rules"]) > 1)),
    }
