"""Replay exact V2 Census leads offline into a diagnostic receipt only."""

import argparse
from collections import Counter, defaultdict
import csv
from decimal import Decimal, InvalidOperation
import gzip
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
from time import perf_counter
from zoneinfo import ZoneInfo

from au_ree_v3.census_composition_formulas import GROUP_MEMBERS
from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.development import review_development_language
from au_ree_v3.documents import DocumentCache, DocumentError
from au_ree_v3.resource_statement_text import flatten_report_text
from au_ree_v3.resource_table_binding import bind_page_row, is_numbered_table_caption
from au_ree_v3.sources import ContentStore, validate_edition_proofs

BASE = "census_v2_recovery_baseline_v1.csv.gz"
ROWS = {"ore_mt": "ore_mt", "treo_grade_pct": "grade", "contained_treo_kt": "contained_treo_kt"}
SCALES = {"Mt": Decimal(1), "t": Decimal("0.000001"), "kt": Decimal("0.001")}
STAGES = {"development_stage", "development_stage_code", "development_stage_category"}
PURPOSE_RULES = {"DEPOSIT_CLASSIFICATION_UNSUPPORTED", "FORECAST_PRODUCT_MISMATCH", "RULE_USE_UNSUPPORTED",
                 "EXPLORATION_CLAIM_UNSUPPORTED", "FORMAL_SCOPE_MISMATCH"}
NUMERICAL = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w.])")
DERIVATION = re.compile(r"(?:SUM_|COUNT_|MATCHED_HM_|DERIVED_|ORE_MT_X_|TREO_KT_X_|COMBINED_NDPR_OXIDE_PPM_X_|DIFFERENCE_KT|DIV_|DIVIDED_|X_PRODUCT_|X_CONCENTRATE_)")
RESULTS = ("ACCEPT_UNDER_CURRENT_RULES", "REJECTED_BY_RULE", "V2_VALUE_NOT_SUPPORTED",
           "V2_DERIVED_FROM_REJECTED_INPUT", "SOURCE_MISSING")


def archive(path):
    data = path.read_bytes()
    return gzip.decompress(data) if path.suffix == ".gz" else data


def csv_rows(path):
    return list(csv.DictReader(StringIO(archive(path).decode("utf-8-sig"))))


def key(row):
    return row["project_id"], row["column_id"]


def decimal(value):
    try:
        return Decimal(value.replace(",", ""))
    except (AttributeError, InvalidOperation):
        return None


def normalize(text):
    return flatten_report_text(str(text)).casefold()


def pages(row):
    return tuple(dict.fromkeys(int(page) for page in re.findall(r"[0-9]+", row["v2_page"]) if int(page)))


def source_inputs(root, census, release, store):
    release_bytes = release.read_bytes()
    manifest = json.loads(release_bytes)
    if sha256(census.read_bytes()).hexdigest() != manifest["output_hashes"]["census/cell_status.csv"]:
        raise ValueError("R83 candidate Census differs from the immutable release")
    active = json.loads(store.read(manifest["source_manifest_hash"]))
    if (active["cutoff"], active["timezone"]) != (manifest["cutoff"], manifest["timezone"]):
        raise ValueError("Candidate release and source manifest have different temporal scope")
    diagnoses = {x["project_id"]: x for x in csv_rows(root / "mre_diagnosis_r83_v1.csv")}
    current = {key(row): row for row in csv_rows(census)}
    ledger = {key(x): x for x in json.loads(archive(root / "census_rolling_cutoff_ledger_v3.json.gz"))["cells"]}
    rows = [r for r in csv_rows(root / BASE) if r["project_id"] in diagnoses
            or (r["edition_status"] == "IN_CURRENT_MANIFEST" and current[key(r)]["value_state"] == "UNKNOWN")]
    if sum(r["project_id"] in diagnoses for r in rows) != 662 or len({key(r) for r in rows}) != len(rows):
        raise ValueError("V2 replay does not match the fixed 662 primary keys")
    return rows, diagnoses, current, ledger, active, sha256(release_bytes).hexdigest()


def load_originals(rows, manifest, store):
    extents = defaultdict(int)
    editions = defaultdict(list)
    for r in rows:
        for digest in json.loads(r["v2_source_sha256"]):
            extents[digest] = max(extents[digest], max(pages(r), default=0))
    for e in manifest["editions"]:
        if e["sha256"] in extents and e["integrity"] == "EXACT_SHA":
            editions[e["sha256"]].append(e)
    cache, docs = DocumentCache(), {}
    for digest, options in sorted(editions.items()):
        kind = options[0]["kind"]
        content = store.read(digest)
        try:
            if kind == "pdf":
                docs[digest] = cache.pdf(content, digest, extents[digest] or None)
            else:
                docs[digest] = content.decode("utf-8-sig")
        except (DocumentError, UnicodeError):
            docs[digest] = None
    proofs = {e["receipt_sha256"]: validate_edition_proofs(store, e, ZoneInfo(manifest["timezone"]))
              for options in editions.values() for e in options}
    return editions, docs, proofs


def native_role(document, page, line, variable, value, cache):
    if variable is None or value is None or not getattr(document, "pages", None):
        return None
    lines = document.pages[page - 1].splitlines()
    prefix = [n for n, text in enumerate(lines[:line - 1], 1) if is_numbered_table_caption(text)]
    if not prefix:
        return None
    position = document.source_sha256, page, line
    if position not in cache:
        try:
            cache[position] = bind_page_row(document, page=page, row_line=line, caption_line=prefix[-1])
        except DocumentError:
            cache[position] = ()
    for cell in cache[position]:
        scale = ({"%": Decimal(1), "ppm": Decimal("0.0001")} if variable == "grade" else
                 {"kt": Decimal(1), "t": Decimal("0.001")} if variable == "contained_treo_kt" else SCALES)
        if cell.variable == variable and cell.unit in scale and decimal(cell.value.text) * scale[cell.unit] == value:
            return {"locator": cell.value.locator, "token": cell.value.text, "unit": cell.unit,
                    "header": cell.header.text, "chemical_basis": cell.chemical_basis}
    return None


def witness(row, digest, document, page, bindings):
    physical = getattr(document, "pages", None)
    if document is None or physical and not 1 <= page <= len(physical):
        return {"source_sha256": digest, "physical_page": page or None, "quote": "", "status": "BLOCKED"}
    text = physical[page - 1] if physical else document
    values = decimal(row["v2_value"])
    markers = [normalize(x) for x in json.loads(row["v2_markers"]) if normalize(x)]
    matched = [marker for marker in markers if marker in normalize(text)]
    literal = normalize(row["v2_value"])
    lines = text.splitlines()
    hits = [(n, line) for n, line in enumerate(lines, 1)
            if any(m in normalize(line) for m in matched)
            or (literal and values is None and literal in normalize(line))
            or (values is not None and any(decimal(token) == values for token in NUMERICAL.findall(line)))]
    roles = [(n, role) for n, _ in hits if (role := native_role(document, page, n, ROWS.get(row["column_id"]), values, bindings))]
    focus = dict(hits).get(roles[0][0]) if roles else max(
        (line for _, line in hits), key=lambda line: sum(marker in normalize(line) for marker in matched), default="")
    literal_found = values is None and bool(literal) and literal in normalize(text)
    return {"source_sha256": digest, "physical_page": page or None,
            "quote": flatten_report_text(focus)[:420], "matching_marker_count": len(matched),
            "marker_count": len(markers), "literal_text": literal_found, "native_positions": [role for _, role in roles],
            "reported_token_on_page": values is not None and any(decimal(token) == values for token in NUMERICAL.findall(text)),
            "status": "PASS" if roles or literal_found or matched else "FAIL"}


def check_time(chunk, proof_sets, cutoff):
    proof = defaultdict(list)
    for edition in chunk:
        digest = edition["sha256"]
        eligible = evaluate_temporal(source_sha256=digest, cutoff=cutoff, observation_role="DOCUMENT",
                                     acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"],
                                     evidence=proof_sets[edition["receipt_sha256"]])
        if eligible.status == "ELIGIBLE":
            proof[digest].append(eligible.decision_id)
    return proof


def direct(row, witnesses, time_ids, now, diagnosis, frozen):
    column = row["column_id"]
    supported = [w for w in witnesses if w["status"] == "PASS"]
    if not witnesses:
        return "SOURCE_MISSING", "ORIGINAL", "SOURCE_UNAVAILABLE", "Original SHA absent from the active manifest."
    if not supported:
        return "V2_VALUE_NOT_SUPPORTED", "ORIGINAL", "EVIDENCE_UNBOUND", "No recorded-page marker or typed value was reproduced."
    exact = {w["source_sha256"] for w in supported}
    if not (exact & time_ids.keys()):
        return "REJECTED_BY_RULE", "PROJECT_SCOPE", "PROJECT_SCOPE_UNBOUND", "No exact edition that reproduced the lead also qualified for the named Project and cutoff."
    exact &= time_ids.keys()
    value = row["v2_value"]
    if (now["value_state"] == "PRESENT" and now["source_sha256"] in exact
            and (value == now["value"] or decimal(value) is not None and decimal(value) == decimal(now["value"]))):
        return "ACCEPT_UNDER_CURRENT_RULES", "", "", "The exact original and value already pass the R83 projection."
    if column in ROWS and diagnosis and diagnosis["source_sha256"] in exact:
        reason = diagnosis["first_reason"]
        exact_role = any(w["native_positions"] or w["reported_token_on_page"] for w in supported)
        if reason == "SOURCE_RESTATES_ESTIMATE" and diagnosis["next_reason"] == "CUTOFF_CONFLICT":
            return "REJECTED_BY_RULE", "RESOURCE_CUTOFF", "CUTOFF_CONFLICT", diagnosis["why"] + " " + diagnosis["next_why"]
        if diagnosis["category"] == "RULE_LIMIT" or (reason == "SOURCE_RESTATES_ESTIMATE" and exact_role):
            return "REJECTED_BY_RULE", diagnosis["first_gate"], reason, diagnosis["why"]
    if frozen.get("blocking_reason") in PURPOSE_RULES and any(
        w["literal_text"] or w["marker_count"] >= 2 and w["matching_marker_count"] == w["marker_count"] for w in supported
    ):
        return "REJECTED_BY_RULE", frozen["blocking_gate"], frozen["blocking_reason"], "Exact lead reproduced; the scoped current typed assessment rejected this purpose."
    if column in STAGES:
        quote = " ".join(w["quote"] for w in supported)
        meanings = review_development_language(quote)
        if meanings and all(status not in {"ATTAINED", "COMPLETED"} for _, status, _ in meanings):
            return "REJECTED_BY_RULE", "RESOURCE_STATEMENT", "EVIDENCE_UNBOUND", "The original does not show the completed milestone required by current policy."
    return "V2_VALUE_NOT_SUPPORTED", frozen.get("blocking_gate") or "PROJECT_SCOPE", "EVIDENCE_UNBOUND", (
        "The original lead was reproduced. The value and exact purpose were not jointly verified by the eligible source and current gate evidence."
    )


def upstream(row, project_rows):
    column = row["column_id"]
    if column == "has_treo_resource":
        required = ("ore_mt", "treo_grade_pct")
    elif column == "contained_treo_kt":
        required = ("ore_mt", "treo_grade_pct")
    elif column in {"ndpr_kt", "hree8_kt", "recalculated_magnet_oxide_kt", "magnet_oxide_kt", "magnet_pct_of_treo"}:
        group = "COMPLETE_NdPr_MASS" if column == "ndpr_kt" else "COMPLETE_HREE8_MASS" if column == "hree8_kt" else "COMPLETE_MAGNET4_MASS"
        required = ("ore_mt", "treo_grade_pct", *(f"{x.lower()}_kt" for x in GROUP_MEMBERS[group]))
    else:
        required = ("ore_mt", "treo_grade_pct")
    source_ids = set(json.loads(row["v2_observation_ids"]))
    return [name for name in required if name != column and name in project_rows
            and source_ids.intersection(json.loads(project_rows[name]["v2_observation_ids"]))]


def value_assessment(witnesses):
    if any(item.get("native_positions") for item in witnesses):
        return "Typed original value reproduced. Other scientific gates are evaluated independently."
    if any(item.get("reported_token_on_page") or item.get("literal_text") for item in witnesses):
        return "Literal reproduced. Exact scientific role and scope are not implied by a token match."
    if any(item.get("matching_marker_count") for item in witnesses):
        return "Provenance markers reproduced. The exact value or its typed semantic binding is unverified."
    return "No confirming original text found in the available native views. Image or scope ambiguity may remain."

def classify(rows, diagnoses, current, ledger, manifest, sources):
    editions, docs, proofs = sources
    bindings, output = {}, []
    for row in rows:
        identity = key(row)
        p, column = identity
        digests = json.loads(row["v2_source_sha256"])
        witnesses = [witness(row, digest, docs[digest], page, bindings) for digest in digests
                     if digest in docs for page in (pages(row) if getattr(docs[digest], "pages", None) else (0,)) or (0,)]
        scoped = [e for digest in digests for e in editions.get(digest, ()) if p in e["project_ids"]]
        time_ids = check_time(scoped, proofs, manifest["cutoff"])
        verdict, gate, reason, detail = direct(row, witnesses, time_ids, current[identity], diagnoses.get(p), ledger.get(identity, {}))
        output.append({**row, "v3_state_r83": current[identity]["value_state"],
                       "v3_value_r83": current[identity]["value"], "v3_reason_r83": current[identity]["reason"],
                       "population": "PRIMARY" if p in diagnoses else "EXPANDED",
                       "result": verdict, "first_open_gate": gate, "blocking_reason": reason, "detail": detail,
                       "readback": witnesses, "value_assessment": value_assessment(witnesses),
                       "temporal_decision_ids": time_ids, "upstream_cells": [],
                       "next_gate": (diagnoses.get(p, {}).get("next_gate") or "") if column in ROWS else "",
                       "next_reason": (diagnoses.get(p, {}).get("next_reason") or "") if column in ROWS else ""})
    projects = defaultdict(dict)
    for row in output:
        projects[row["project_id"]][row["column_id"]] = row
    for row in output:
        if row["result"] in {"SOURCE_MISSING", "ACCEPT_UNDER_CURRENT_RULES"}:
            continue
        derived = DERIVATION.search(row["v2_method"]) or row["v2_method"] == "COMPLETE_SOURCE_BOUND_RESOURCE_PAIR"
        if not derived:
            continue
        inputs = projects[row["project_id"]]
        dependencies = upstream(row, inputs)
        blockers = [inputs[name] for name in dependencies if inputs[name]["result"] != "ACCEPT_UNDER_CURRENT_RULES"]
        if blockers:
            row.update(result="V2_DERIVED_FROM_REJECTED_INPUT", first_open_gate="FORMULA_INPUTS",
                       blocking_reason="EVIDENCE_UNBOUND", detail="One or more required V2 input cells did not pass replay.",
                       upstream_cells=dependencies)
    return output


def write_rows(path, rows):
    fields = tuple(rows[0])
    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                         if isinstance(value, (dict, list)) else value for key, value in row.items()})
    path.write_bytes(gzip.compress(buffer.getvalue().encode(), mtime=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--research", type=Path, default=Path("docs/research"))
    for flag in ("census", "release", "cas", "out"):
        parser.add_argument(f"--{flag}", type=Path, required=True)
    args = parser.parse_args()
    started = perf_counter()
    store = ContentStore(args.cas)
    rows, diagnoses, current, ledger, manifest, candidate = source_inputs(args.research, args.census, args.release, store)
    originals = load_originals(rows, manifest, store)
    parsed = perf_counter()
    result = classify(rows, diagnoses, current, ledger, manifest, originals)
    compared = perf_counter()
    write_rows(args.out, result)
    counts = {population: {key: tally[key] for key in RESULTS} for population in ("PRIMARY", "EXPANDED")
              for tally in (Counter(r["result"] for r in result if r["population"] == population),)}
    print(json.dumps({"candidate_id": candidate, "counts": counts, "sources": len(originals[1]),
                      "phase_timing": {"parse_seconds": parsed - started, "compare_seconds": compared - parsed,
                                       "report_seconds": perf_counter() - compared}},
                     ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
