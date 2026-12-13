"""Reconcile the entire frozen complement and propagate changes in the candidate display only."""

import hashlib, json
from collections import Counter, defaultdict
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import inputs as z
from au_ree_v3.census_display_standard import cell, entry
from au_ree_v3.census_display import standard_coverage
from au_ree_v3.census_display_exports import digest, as_json
from au_ree_v3.census_display_statement_context import oxide_disclosure_counts
from au_ree_v3.census_recalculation import recalculate
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from prepare import freeze
from au_ree_v3.observations import digest as fingerprint

LANES = ("mass", "oxide", "descriptive", "forecast", "geo", "restore", "disclosure")
labels = {x["id"]: x["label_zh"] for x in z.board["columns"]}
base = z.read(z.base / "round_summary_r342.json")
cut = z.board["cutoff"]
NO = "NO_MRE_IN_REVIEWED_SOURCES"


def get(group, f, default=None):
    p = z.W / group / f
    return z.read(p) if p.exists() else default


def key(r):
    return r["project_id"], r["column_id"]


def group(k):
    i, f = k
    g = z.lane(k)
    if g == "restore":
        return "C" if "editions" in z.miss[k]["details"] else "D"
    if g == "disclosure":
        return "A" if z.pr[i]["cells"]["mre_scope"]["status"] == NO else "B"
    return dict(mass="E", oxide="E", descriptive="F", forecast="G", geo="H")[g]


def indexed(rows):
    mapped = {key(r): r for r in rows}
    if len(mapped) != len(rows):
        raise ValueError("duplicate disposition or cell", Counter(map(key, rows)).most_common(2))
    return mapped


@lru_cache(None)
def verified(h):
    return digest(z.store.read(h)) == h


def require_origin(e):
    a = e["evidence"]
    if not (
        verified(a["sha256"]) and a.get("url") and a.get("locator") and a.get("quote") and str(e["value"]).strip()
    ):
        raise ValueError("unresolved evidence", a.keys(), str(e["value"])[:90])
    if "VERIFIED" in e["badges"]:
        raise ValueError("formal promotion outside scope")


def entries(row):
    return [row["entry"], *row.get("extra_entries", [])]


def project(doc):
    result = {p["project_id"]: p for p in doc["projects"]}
    if len(result) != 93 or any(set(p["cells"]) != set(labels) for p in result.values()):
        raise ValueError("grid")
    return result


def integrate():
    disp = {}
    added = {}
    na = {}
    extras = []
    for lane in LANES:
        d = indexed(z.read(z.W / lane / "dispositions.json"))
        if set(d) != set(z.keys(lane)):
            raise ValueError(lane, set(d) ^ set(z.keys(lane)))
        for k, item in d.items():
            if k in disp and k[1] == "coordinates":
                disp[k]["evidence"]["edition_recovery"] = item["evidence"]
                continue
            if k in disp:
                raise ValueError("duplicate", k)
            disp[k] = dict(
                item,
                group=group(k),
                method=lane,
                prior_action=z.miss[k]["prior_action"],
                prior_state=z.miss[k]["prior_state"],
            )
        for target, file in ((added, "gains.json"), (na, "na.json")):
            inc = indexed(get(lane, file, []))
            if target.keys() & inc.keys() or not inc.keys() <= d.keys():
                raise ValueError(lane, file)
            target.update({k: dict(v, method=lane) for k, v in inc.items()})
        extras.extend(dict(v, lane=lane) for v in get(lane, "supplements.json", []))
    if set(disp) != set(z.miss) or set(added) & set(na):
        raise ValueError("incomplete or ambiguous ledger")
    return disp, added, na, extras


def propagate(pr, disp, added, extras):
    audits = {}
    for i, p in pr.items():
        if not any(pid == i for pid, f in z.miss):
            continue
        scope = {e["sha256"]: e for e in z.editions if i in e["project_ids"]}
        eligible = {
            e.get("display_temporal_key", e["receipt_sha256"]): TemporalDecision(**e["temporal_decision"])
            for e in scope.values()
        }
        log = {}
        for field, v, a, extra in recalculate(p, scope, z.survey, eligible, cut, log):
            if (i, field) not in disp or (i, field) in added or not v:
                continue
            e = entry(v, "DISPLAY_DERIVATION", a, **dict({"badges": ["CALCULATED"]}, **extra))
            require_origin(e)
            added[i, field] = dict(
                project_id=i,
                column_id=field,
                entry=e,
                note="同聲明、同類別與材料重算，精度詳見輸入。",
                method="recalculation",
            )
            p["cells"][field] = cell([e])
        audits[i] = log["recalculation"]
    return audits


def append_oxide_details(pr, extras, check_origin=require_origin):
    affected = set()
    for t in extras:
        if t.get("kind") != "HISTORICAL_STATEMENT" or "entry" not in t:
            continue
        i, f = key(t)
        v = t["entry"]
        c = pr[i]["cells"][f]
        if c["status"] != "PRESENT" or v in c["entries"]:
            continue
        check_origin(v)
        c["entries"].append(v)
        affected.add((i, v["statement_id"]))
    for i, statement in sorted(affected):
        cells = pr[i]["cells"]
        target = cells["elements_reported"]
        for value, a, x in oxide_disclosure_counts({f: s["entries"] for f, s in cells.items()}):
            if (
                x["statement_id"] != statement
                or target["status"] != "PRESENT"
                or any(t["statement_id"] == statement for t in target["entries"])
            ):
                continue
            components = [
                e
                for f, c in cells.items()
                if f.startswith("el_")
                for e in c["entries"]
                if e["statement_id"] == statement
            ]
            a["metadata"].update(
                input_ids=[fingerprint(e) for e in components],
                time_and_scope=components[0]["evidence"]["metadata"],
                rule="oxide_disclosure_counts",
                formula="distinct published oxide fields / 15",
                precision="INTEGER_COUNT",
            )
            v = entry(value, "REVIEWED_ORIGINALS", a, **x, context=components[0].get("context", {}))
            check_origin(v)
            target["entries"].append(v)
            extras.append(
                dict(
                    project_id=i,
                    column_id="elements_reported",
                    kind="HISTORICAL_STATEMENT",
                    entry=v,
                    lane="oxide",
                    note="按歷史聲明單獨揭露，未與其他估算合計。",
                )
            )


def review_update(pr, reviewed):
    for i, p in pr.items():
        if z.pr[i]["cells"]["mre_scope"]["status"] != NO:
            continue
        a = p["cells"]["mre_status"]
        if a["status"] == NO or any(e["value"] == "已查原件未見 MRE" for e in a["entries"]):
            a["display_label"] = "已查原件未見 MRE"
        if reviewed.get(i):
            hashes = reviewed[i]
            for c in p["cells"].values():
                if c["status"] == NO:
                    c["reviewed_sha256"] = sorted(set(c.get("reviewed_sha256", [])) | set(hashes))
            a["additional_reviewed_sha256"] = sorted(set(hashes))


def finalise(disp, added, na, pr):
    for k, v in disp.items():
        i, f = k
        outcome = "PRESENT" if k in added else "NOT_APPLICABLE" if k in na else "BLOCKED"
        if outcome == "BLOCKED":
            if (
                v["category"] not in ("RULE_LIMIT", "ENGINEERING", "DATA_GAP", "ACCESS_BLOCK", "NOT_RUN")
                or not v["evidence"]
                or not v["reason"]
            ):
                raise ValueError(k, "missing evidence")
        else:
            v.update(category=None, reason=added[k]["note"] if k in added else na[k]["reason"])
        v.update(outcome=outcome, added=k in added, display_status=pr[i]["cells"][f]["status"])


def snapshot():
    freeze(z.W)
    doc = deepcopy(z.board)
    pr = project(doc)
    disp, added, na, extras = integrate()
    for k, t in added.items():
        for v in entries(t):
            m = v["evidence"].get("metadata", {})
            day = m.get("cross_page", {}).get("reference_day_text")
            if day and m.get("date_role") == "CITED_MRE_RELEASE_ONLY":
                v["context"] = dict(v.get("context") or {}, cited_release=day)
            if m.get("historical_scope"):
                v["context"] = dict(v.get("context") or {}, historical_estimate_month=v["statement_date"])
        i, f = k
        for v in entries(t):
            require_origin(v)
        pr[i]["cells"][f] = cell(entries(t))
    for (i, f), r in na.items():
        pr[i]["cells"][f] = dict(
            cell(status="NOT_APPLICABLE", reason=r["reason"]), applicability_evidence=r["evidence"]
        )
    for record in get("oxide", "unlabelled.json", []):
        extras.append(dict(record, lane="oxide", kind="UNLABELLED", note=record["reason"]))
    append_oxide_details(pr, extras)
    with using_pdf_parse_cache(z.W / "views") as cache:
        audits = propagate(pr, disp, added, extras)
    review_update(pr, get("disclosure", "reviewed.json", {}))
    finalise(disp, added, na, pr)
    doc["coverage"] = standard_coverage(doc["projects"], doc["columns"])
    doc["parent_candidate_id"] = doc.pop("candidate_id")
    doc["purpose"] = "CANDIDATE_DISPLAY_ONLY"
    for i, p in z.pr.items():
        for f, c in p["cells"].items():
            new = pr[i]["cells"][f]
            if (i, f) not in z.miss and (
                new["status"] != c["status"] or new["entries"][: len(c["entries"])] != c["entries"]
            ):
                raise ValueError(i, f)
    if set(added) & set(na) or doc["coverage"]["include_reviewed_no_mre"]["full_grid_present"] != [
        1833 + len(added),
        4185,
    ]:
        raise ValueError("net count")
    return doc, disp, added, na, extras, audits
