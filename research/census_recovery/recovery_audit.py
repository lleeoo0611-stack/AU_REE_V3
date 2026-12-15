"""Join the frozen source readers, formula closure and existing Census candidate publisher."""

import argparse
from collections import Counter
import csv
import gzip
import json
from pathlib import Path

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.sources import ContentStore
from research.census_recovery import cue_review, derivation_review, mre_reaffirmation
from research.census_recovery import oxide_historical, reported_context, statement_review
from research.census_recovery import materialize, scope_history


def load(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw)


def save(path, obj):
    payload = gzip.compress(as_json(obj), mtime=0)
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError("use a new destination for changed outputs")
    else:
        path.write_bytes(payload)
    return digest(payload)


def keyed(rows):
    result = {}
    for row in rows:
        key = row["project_id"], row["column_id"]
        if key in result:
            raise ValueError("duplicate evidence key", key)
        result[key] = row
    return result


def verify_science(doc, reference):
    """Check exact authoritative values and lineages. A badge alone is not a selection."""
    expected = {(r["project_id"], r["legacy_column_id"]): (r["formal_value"], r["formal_lineage_id"])
                for r in reference}
    found = {}
    unkeyed = 0
    for project in doc["projects"]:
        groups = [cell["entries"] for cell in project["cells"].values()]
        for entries in [*groups, project["mre_details"], project["review"]]:
            for entry in entries:
                key = entry.get("formal_key")
                verified = "VERIFIED" in entry["badges"]
                if not key:
                    unkeyed += int(verified)
                    continue
                if not verified or key[0] != project["project_id"] or tuple(key) in found:
                    raise ValueError("invalid scientific identity")
                found[tuple(key)] = entry["value"], entry["lineage_id"]
    if expected != found or len(expected) != doc["verified_formal_entries"]:
        raise ValueError("scientific lineage changed")
    return dict(verified=len(found), other_verified_badges=unkeyed,
                fingerprint=digest(as_json(sorted(found.items()))))


def collect(root, out, board, routing, inventory, editions):
    from research.census_recovery.resource_feedback import inventory_options
    from identity_reuse import recover_identity
    from deliver import verify_gains

    _, _, index, _, view = inventory
    projects = {p["project_id"]: p for p in board["projects"]}
    government = {}
    store = ContentStore(out/"cas")
    geo = recover_identity(projects, view, root, store, audit=government)
    facts = reported_context.recover_gaps(board, index, view)
    oxides = oxide_historical.review_oxide_gaps(board, routing, view)
    dates = mre_reaffirmation.review(board, view)
    conflicts = []
    totals = inventory_options(board, view, conflicts=conflicts)
    unregistered = reported_context.legend_exclusions(board, view)
    projected = materialize.project_delta(board, dict(parent_candidate_id=board["candidate_id"],
                                                    cutoff=board["cutoff"], additions=totals))
    incompatible = mre_reaffirmation.material_checks(projected, routing, view)
    items = [*totals, *geo, *facts, *oxides.pop("gains")]
    for row in items:
        row.setdefault("method", "oxide" if row["column_id"].startswith("el_") else "descriptive")
        row.setdefault("note", row["entry"].get("scope") or row["entry"]["origin"])
    verify_gains(keyed(items), view, store, board["cutoff"])
    derived = derivation_review.review_gaps(board, routing, editions, view, items)
    items.extend(derived["additions"])
    if derivation_review.review_gaps(board, routing, editions, view, items)["additions"]:
        raise ValueError("formula replay did not reach closure")
    masked = derivation_review.masked_replay(board, editions, view)
    return items, dict(masked=masked, unregistered=unregistered, overlaps=conflicts, government=government, date_review=dates, incompatibilities=incompatible,
                       oxides=oxides, dependencies=derived)


def diagnose(work, routing, board, gains, review, raw):
    from gap_diagnosis import explain
    from projection import project

    projects = project(board)
    missing = {(pid, f) for pid, p in projects.items() for f, cell in p["cells"].items()
               if cell["status"] not in ("PRESENT", "NOT_APPLICABLE")}
    if missing != work.keys() or not gains.keys() <= missing:
        raise ValueError("must account for all and only missing keys")
    lookup = dict(derived=keyed(review["dependencies"]["rows"]),
                  oxide=keyed(review["oxides"]["reviewed"]), gains=gains,
                  incompatible=keyed(review["incompatibilities"]))
    for row in review["overlaps"]:
        for field in ("mre_scope", "mre_date", "mre_status"):
            lookup["incompatible"][row["project_id"], field] = dict(row, primary="I")
    lookup["other"] = keyed(review["unregistered"] + review["date_review"])
    lookup["government"] = review["government"]
    routes = keyed(routing["cells"])
    return [explain(routes[k], work[k], projects, lookup, raw["documents"]) for k in sorted(missing)]


def project_and_check(parent, work, audit, gains, store, bindings):
    from reuse_projection import witness, reconcile
    from projection import entries
    from gap_diagnosis import CAUSES

    routes = keyed(audit["cells"])
    for k, item in work.items():
        old = routes[k]
        reason = old["failure"]
        if k in gains:
            addition = gains[k]
            for e in entries(addition):
                witness(e, store)
                if e.get("formal_key") or e["evidence"]["metadata"].get("mcda_eligible"):
                    raise ValueError("display cannot promote an observation")
            reason = addition["note"]
        item.update(added=k in gains, prior_state=item["display_status"], prior_action=item["method"],
                    display_status="PRESENT" if k in gains else item["display_status"],
                    category=None if k in gains else old["primary"]+" · "+CAUSES[old["primary"]],
                    outcome="PRESENT" if k in gains else "BLOCKED", group=old["primary"],
                    reason=reason, next=old["next_action"], recheck=dict(reason=reason))
    delta = dict(parent_candidate_id=parent["candidate_id"], cutoff=parent["cutoff"],
                 additions=[gains[k] for k in sorted(gains)], **bindings)
    doc = materialize.project_delta(parent, delta)
    delta["changes"] = reconcile(doc, parent, work, gains, [])
    if doc["science"] != parent["science"]:
        raise ValueError("formal input fingerprint changed")
    delta["candidate_id"] = digest(as_json(dict(display=doc, proof=delta)))
    doc["candidate_id"] = delta["candidate_id"]
    if materialize.rebuild(parent, json.loads(as_json(delta))) != json.loads(as_json(doc)):
        raise ValueError("public replay changed")
    return doc, delta


def run(args):
    from export_grid import writer
    from reuse_projection import check_files, attribution

    out, root = args.out, args.workspace
    out.mkdir(parents=True, exist_ok=True)
    routing, raw, previous = map(load, (args.routing, args.pages, args.reference))
    with using_pdf_parse_cache(args.cache):
        inventory = statement_review.verified_inventory(root)
        state, board, _, corpus, view = inventory
        if not (raw["candidate"] == routing["candidate"] == previous["candidate_id"] == state["candidate"]
                and raw["ledger"] == routing["ledger"] and corpus["cutoff"] == previous["cutoff"]):
            raise ValueError("input identity mismatch")
        board["candidate_id"] = state["candidate"]
        store = view.cas
        work = cue_review.ledger_rows(store, routing)
        sizes = {h: x["pages"] for h, x in inventory[2].items()}
        requests = cue_review.requests(work, sizes)
        for h, pages in requests.items():
            if sorted(pages) != raw["documents"][h]["direct"]:
                raise ValueError("wrong direct page set")
        editions = store.read(corpus["editions"])
        editions = json.loads(gzip.decompress(editions) if editions.startswith(b"\x1f\x8b") else editions)
        items, review = collect(root, out, board, routing, inventory, editions)
        gains = keyed(items)
        cells = diagnose(work, routing, board, gains, review, raw)
        history = scope_history.scope_history(root, previous["evidence"], inventory)
        plans = {"public": history["citations"]["queue"],
                 "publisher": scope_history.publisher_search(history, inventory)}
        history["fresh_search"] = {
            role: scope_history.supplemental_review(args.supplement/role, requests, board["cutoff"], inventory)
            for role, requests in plans.items()
        }
        for (pid, field), gain in gains.items():
            if field == "mre_scope":
                case = history["cases"][pid]
                case["recovered_total"] = gain["entry"]["evidence"]
                case["limitation"] = "Government total located. Primary class schedule not verified."
                case["next_document"] = "Issuer class schedule dated " + gain["entry"]["statement_date"]
    columns = Counter(x["primary"] for x in cells)
    remaining = Counter(x["remaining"] for x in cells if x["remaining"])
    for conflict in review["overlaps"]:
        case = history["cases"][conflict["project_id"]]
        case["unresolved_overlap"] = conflict["overlapping_project"]
        case["next_document"] = "Issuer reconciliation by deposit, excluding duplicate project totals"
    affected = set(view.editions)
    catalogue = {h: [dict(project_ids=sorted(e["project_ids"]), edition=e.get("edition_id"), receipt=e["receipt_sha256"],
                          publication=e["temporal_decision"]["publication_date"],
                          bound=e["temporal_decision"]["earliest_proven_public_date"])
                     for e in view.editions[h]] for h in sorted(affected)}
    audit = dict(cells=cells, versions=catalogue, diagnosis=columns, remaining=remaining, history=history, **review)
    pins = {name: digest(getattr(args, name).read_bytes()) for name in ("reference", "routing", "pages", "formal")}
    pins.update(inputs=state["inputs"], ledger=routing["ledger"], code=args.code,
                audit=save(out/"audit.json.gz", audit))
    doc, delta = project_and_check(board, work, audit, gains, store, pins)
    with args.formal.open(encoding="utf-8-sig") as file:
        authoritative = list(csv.DictReader(file))
    checked = verify_science(doc, authoritative)
    if verify_science(board, authoritative) != checked:
        raise ValueError("formal verification scope changed")
    tag = args.tag
    save(out/f"census_candidate_{tag}.json.gz", doc)
    save(out/f"census_evidence_{tag}.json.gz", delta)
    writer(out, doc, work, gains, {}, [], {}, tag=tag, previous=board,
           analysis=attribution(load(next((root/"generations"/state["candidate"]).glob("census_evidence_*.json.gz")))["additions"])["rows"])
    check_files(doc, out, tag)
    print(json.dumps(dict(candidate=doc["candidate_id"], formal=checked, diagnosis=columns,
                          remaining=remaining, gains=len(items), proof=pins["audit"])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for option in ("workspace", "reference", "routing", "pages", "cache", "out", "formal", "supplement"):
        parser.add_argument("--"+option, type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--code", required=True)
    run(parser.parse_args())
