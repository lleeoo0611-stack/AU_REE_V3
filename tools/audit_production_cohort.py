"""Join fixed Census production reviews to an executed admission replay."""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path

from au_ree_v3.fresh_census import FORMAL_CENSUS_ORIGINS
from au_ree_v3.registry import SHA256


PURPOSES = ("formal", "display", "mcda")
FIXED_COHORT_SIZE = 475
LANE_SIZES = {"issuer": 122, "jorc": 32, "milestone": 31}
WOLVERINE_KEY = ("AU-9bd8e5ed8408cd84d876", "dy2o3_kt")
OPEN = {"BLOCKED", "FAIL", "NOT_RUN", "NOT_APPLICABLE"}
REVIEW_STATUSES = OPEN | {"PASS"}
CONFLICT_REASON = "CONFLICTING_ORIGINAL_OXIDE_PRECISION"
REPLAY_STAGES = {"review-status.tsv", "timeline.json", "statement.json", "text.json", "numeric.json", "funnel.json"}


def _read(path):
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    return json.loads(data), sha256(data).hexdigest()


def _keyed(rows):
    by_key = {(row["project_id"], row["column_id"]): row for row in rows}
    if len(by_key) != len(rows) or any(not all(key) for key in by_key):
        raise ValueError("Review rows must have distinct Project × column keys")
    return by_key


def _terminal(formal, projection, raw_display):
    if projection["value_origin"] in FORMAL_CENSUS_ORIGINS:
        if formal["status"] != "PASS":
            raise ValueError("A formal projection has no joined admission route")
        return "FORMAL_SCIENCE"
    if projection["evidence_state"] == "VALIDATED_DESCRIPTIVE":
        return "VALIDATED_DESCRIPTIVE"
    if raw_display:
        return "SOURCE_EVIDENCE_DISPLAY"
    if formal["status"] not in OPEN:
        raise ValueError("A terminal route passed without a recorded scientific or display purpose")
    return formal["status"]


def _replays(baseline, current, summary, manifest, current_sha):
    frozen = baseline["funnel"]["input_sha256"]["frozen_cohort"]
    keys_before, keys_after = _keyed(baseline["rows"]), _keyed(current["cells"])
    cutoff = baseline["cutoff"], baseline["timezone"]
    if (len(keys_before) != FIXED_COHORT_SIZE or keys_before.keys() != keys_after.keys()
            or current["coverage"]["fixed_cohort_cells"] != FIXED_COHORT_SIZE
            or current["input_sha256"]["fixed_cohort"] != frozen
            or current["input_sha256"]["current_build"] != manifest["build_receipt_sha256"]
            or (current["cutoff"], current["timezone"]) != cutoff
            or (manifest["cutoff"], manifest["timezone"]) != cutoff
            or manifest["release_mode"] != "RESEARCH_CANDIDATE"):
        raise ValueError("Candidate replay does not bind the immutable fixed Census, cutoff and build")
    if (summary["coverage"]["traced_keys"] != FIXED_COHORT_SIZE
            or summary["input_sha256"]["candidate_funnel"] != current_sha
            or summary["input_sha256"]["frozen_cohort"] != frozen):
        raise ValueError("Replay summary does not match the pinned candidate replay")
    for key, baseline_row in keys_before.items():
        if baseline_row["historical_candidate_cell"] != keys_after[key]["historical_candidate_cell"]:
            raise ValueError(f"Changed historical/supplemental designation for {key!r}")
    return keys_before, keys_after


def _dual_replay(path, funnel_sha):
    data = path.read_bytes()
    lines = data.decode().splitlines()
    stages = {file: digest for digest, file in (line.split() for line in lines)}
    if (len(lines) != len(REPLAY_STAGES) or stages.keys() != REPLAY_STAGES
            or not all(SHA256.fullmatch(digest) for digest in stages.values()) or stages["funnel.json"] != funnel_sha):
        raise ValueError("The six matched replay checksums must include the exact candidate funnel")
    return {"file": path.name, "sha256": sha256(data).hexdigest(), "stages": stages}


def _lane_keys(baseline, baseline_issuer, baseline_jorc):
    issuer = _keyed(baseline_issuer["current_issuer_targets"])
    incumbents = {key for key, row in issuer.items() if row["status"] == "PASS"}
    lanes = {
        "issuer": set(issuer) - incumbents,
        "jorc": set(_keyed(baseline_jorc["inferred_census_cells"])),
        "milestone": set(map(tuple, baseline["funnel"]["fixed_method_populations"]["current_stage_rules"]["keys"])),
    }
    if ({lane: len(keys) for lane, keys in lanes.items()} != LANE_SIZES or len(incumbents) != 1
            or len(set.union(*lanes.values())) != sum(LANE_SIZES.values())):
        raise ValueError("The pinned issuer, JORC and milestone denominators changed")
    return lanes, incumbents


def _review_index(paths, lanes, incumbents):
    reviews = {}
    source_pins = {}
    for lane, path in paths.items():
        receipt, digest = _read(path)
        field = "current_issuer_targets" if lane == "issuer" else "rows"
        rows = _keyed(receipt[field])
        expected = lanes[lane] | (incumbents if lane == "issuer" else set())
        if rows.keys() != expected or any(not _reason_codes(row.get("reason")) or row.get("status") not in REVIEW_STATUSES
                                          for row in rows.values()):
            raise ValueError(f"{lane} review must contain every fixed key with an explicit disposition and reason")
        source_pins[lane] = {"file": path.name, "sha256": digest, "rows": field}
        for key, row in rows.items():
            reviews[key] = {name: row[name] for name in ("status", "reason", "gate", "source_sha256", "capture_sha256")
                            if name in row}
            reviews[key]["receipt"] = lane
    return reviews, source_pins


def _reason_codes(reason):
    if isinstance(reason, str) and reason:
        return (reason,)
    if isinstance(reason, list) and all(isinstance(code, str) and code for code in reason):
        return tuple(dict.fromkeys(reason))
    return ()


def _independent_conflict(path, baseline):
    if path is None:
        return None
    review, digest = _read(path)
    if (review.get("project_id"), review.get("column_id")) != WOLVERINE_KEY:
        raise ValueError("Independent conflict review belongs to a different fixed key")
    if review.get("status") != "BLOCKED" or review.get("reason") != CONFLICT_REASON:
        return {"file": path.name, "sha256": digest, "confirmed_conflict": False}
    prior = baseline[WOLVERINE_KEY]["formal_terminal"]
    readings = review.get("readings", [])
    locators = [row["locator"] for row in readings]
    if (review.get("review_execution") != "PASS" or review.get("source_sha256") != prior["source_sha256"]
            or len(set(locators)) != 2 or locators != review.get("original_locators")
            or {row["table"] for row in readings} != {2, 5}):
        raise ValueError("Independent conflict disposition must cite both re-read tables from the pinned original")
    intervals = sorted(tuple(map(Decimal, row["precision_interval_ppm"])) for row in readings)
    (first_low, first_high), (second_low, second_high) = intervals
    if not first_low <= first_high < second_low <= second_high:
        raise ValueError("An independent precision conflict requires two non-overlapping original intervals")
    return {"file": path.name, "sha256": digest, "confirmed_conflict": True, "locators": locators}


def _route(row):
    return {
        **{key: row[key] for key in (
            "kind", "source_sha256", "locators", "candidate_id", "selection_id", "derived_value_id", "display_selection_id",
        ) if key in row},
        "checks": {
            purpose: {gate: {key: check[key] for key in ("status", "reason", "decision_id", "proof_locators") if key in check}
                      for gate, check in row[purpose]["checks"].items()}
            for purpose in ("formal", "display")
        },
    }


def _route_checks(routes):
    counts = {purpose: defaultdict(Counter) for purpose in ("formal", "display")}
    for route in routes:
        for purpose, gates in counts.items():
            for gate, check in route[purpose]["checks"].items():
                gates[gate][check["status"]] += 1
    return counts


def _row(key, before, after, reviews, conflict):
    previous, current = before["after"], {purpose: after[purpose] for purpose in PURPOSES}
    old_projection, new_projection = before["projection"], after["checked_projection"]
    raw_before = _terminal(previous["formal"], old_projection["after"], old_projection["reported_display_after"])
    raw_after = _terminal(current["formal"], new_projection["after"], new_projection["reported_display_after"])
    effective_before = raw_before
    effective_after = raw_after
    if key == WOLVERINE_KEY:
        if raw_before == "NOT_RUN" and before["formal_terminal"]["reason"] == CONFLICT_REASON:
            effective_before = "BLOCKED"
        if raw_after == "NOT_RUN" and conflict:
            effective_after = "BLOCKED"
    row = {
        "project_id": key[0], "column_id": key[1], "historical_candidate_cell": before["historical_candidate_cell"],
        "before": {purpose: {name: row[name] for name in ("status", "reason", "first_open_gate")}
                   for purpose, row in previous.items()},
        "after": {purpose: {name: row[name] for name in ("status", "reason", "first_open_gate")}
                  for purpose, row in current.items()},
        "projection": {side: {name: value for name, value in projection["after"].items() if value not in ("", None)}
                       for side, projection in (("before", old_projection), ("after", new_projection))},
        "raw_terminal": {"before": raw_before, "after": raw_after},
        "terminal_with_independent_conflict": {"before": effective_before, "after": effective_after},
        "route_check_counts": _route_checks(after["routes"]),
    }
    if key in reviews:
        row["review"] = reviews[key]
    if row["before"] != row["after"]:
        row["changed_routes"] = [_route(route) for route in after["routes"]]
    return row


def _dispositions(rows, field):
    return {
        **{direction: dict(Counter(row[field][direction] for row in rows)) for direction in ("before", "after")},
        "transitions": [
            {"before": before, "after": after, "cells": count}
            for (before, after), count in sorted(Counter((row[field]["before"], row[field]["after"]) for row in rows).items())
        ],
    }


def _first_formal_gate(rows):
    def first(row, side):
        check = row[side]["formal"]
        return check["first_open_gate"] or check["status"], check["reason"]

    counts = Counter((first(row, "before"), first(row, "after")) for row in rows)
    return [
        {"before": list(before), "after": list(after), "cells": count}
        for (before, after), count in sorted(counts.items())
    ]


def _report(args):
    prior, prior_sha = _read(args.baseline)
    old_issuer, old_issuer_sha = _read(args.baseline_issuer)
    old_jorc, old_jorc_sha = _read(args.baseline_jorc)
    prior_source_pins = {row["sha256"] for row in prior["baseline_source_checks"]}
    if not {old_issuer_sha, old_jorc_sha} <= prior_source_pins:
        raise ValueError("Issuer and JORC input bytes differ from the archived baseline checks")
    current, current_sha = _read(args.funnel)
    summary, summary_sha = _read(args.summary)
    manifest, release_id = _read(args.manifest)
    dual_replay = _dual_replay(args.dual_replay, current_sha)
    baseline, candidate = _replays(prior, current, summary, manifest, current_sha)
    lanes, incumbents = _lane_keys(prior, old_issuer, old_jorc)
    if not (set.union(*lanes.values()) | incumbents | {WOLVERINE_KEY}) <= baseline.keys():
        raise ValueError("A work lane contains an axis outside the fixed replay")
    reviews, evidence_pins = _review_index({lane: getattr(args, lane) for lane in lanes}, lanes, incumbents)
    conflict = _independent_conflict(args.conflict_review, baseline)
    rows = [_row(key, baseline[key], candidate[key], reviews, conflict and conflict["confirmed_conflict"])
            for key in sorted(baseline)]
    indexed = _keyed(rows)
    raw = _dispositions(rows, "raw_terminal")
    if (raw["before"] != prior["funnel"]["terminal"]["current_terminal"]
            or raw["after"] != summary["terminal"]["current_terminal"]):
        raise ValueError("Reported terminal counts differ from the pinned raw replay summaries")
    stages = {}
    for lane, keys in lanes.items():
        group = [indexed[key] for key in sorted(keys)]
        stages[lane] = {
            "fixed_keys": len(keys),
            "review_status": dict(Counter(row["review"]["status"] for row in group)),
            "review_reason_cell_counts": dict(Counter(code for row in group for code in _reason_codes(row["review"]["reason"]))),
            "terminal": _dispositions(group, "raw_terminal"),
            "first_formal_gate_transitions": _first_formal_gate(group),
        }
    not_run = sum(review["status"] == "NOT_RUN" for key, review in reviews.items() if key not in incumbents)
    status = "PASS" if not not_run and current["status"] == summary["status"] == "PASS" else "BLOCKED"
    return {
        "schema": "census-evidence-production-cohort-v1", "status": status,
        "baseline_release_id": prior["release_id"], "candidate_release_id": release_id,
        "candidate_code_commit": manifest["code_commit"], "cutoff": manifest["cutoff"], "timezone": manifest["timezone"],
        "candidate_build_receipt_sha256": manifest["build_receipt_sha256"],
        "source_manifest_sha256": manifest["source_manifest_hash"], "policy_versions": current["policy_versions"],
        "input_sha256": {"prior_production": prior_sha, "prior_issuer": old_issuer_sha, "prior_jorc": old_jorc_sha,
                         "current_funnel": current_sha, "current_replay_summary": summary_sha},
        "coverage": {"fixed_replay": len(rows), "production_core": sum(LANE_SIZES.values()),
                     "unexecuted_core_reviews": not_run, "issuer_incumbents_rechecked": len(incumbents)},
        "review_receipts": evidence_pins, "review_lanes": stages,
        "dual_replay": dual_replay,
        "raw_terminal": raw, "terminal_with_independent_conflict": _dispositions(rows, "terminal_with_independent_conflict"),
        "independent_conflict_receipt": conflict,
        "first_formal_gate_transitions": _first_formal_gate(rows), "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "baseline-issuer", "baseline-jorc", "funnel", "summary", "manifest", "dual-replay",
                 "issuer", "jorc", "milestone", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--conflict-review", type=Path, help="Optional independent Wolverine conflict disposition")
    args = parser.parse_args()
    report = _report(args)
    rows = report.pop("rows")
    header = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2)[:-2]
    row_lines = ",\n".join(f"    {json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'))}" for row in rows)
    payload = (header + ',\n  "rows": [\n' + row_lines + "\n  ]\n}\n").encode()
    with args.out.open("xb") as stream:
        stream.write(gzip.compress(payload, mtime=0) if args.out.suffix == ".gz" else payload)
    print(json.dumps({"status": report["status"], **report["coverage"]}, sort_keys=True))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
