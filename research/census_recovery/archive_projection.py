"""Reconcile the incremental archive review against the immutable 93 × 45 parent."""

from collections import Counter
from copy import deepcopy
import argparse
import json
from pathlib import Path
import re
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from contrast_read import empty_layer_checks
from oxide_reuse import group_reviews
import resource
from materialize import rebuild
import time

from archive_inventory import U, verified_documents, parent_delivery
from export_grid import writer, code
from archive_scope import review_records
from gap_diagnosis import diagnostics, compare_sources, trace_sheets
from projection import as_json, digest, indexed, project, standard_coverage
from reuse_projection import PARENT, apply, attribution, check_files, reconcile, STORE as prior_store
import inputs as z

OUT = U / "output"
STORE = z.ContentStore(U / "cas")
LANES = ("resources", "oxides", "traits", "plans", "locations", "titles", "wa", "scope")


def frozen(tag="r344", store=prior_store):
    report = z.read(PARENT / f"round_summary_{tag}.json")
    for path, h in report["artifacts"].items():
        if digest((PARENT / path).read_bytes()) != h:
            raise ValueError("baseline fingerprint mismatch", path)
    candidate = f"census_candidate_{tag}.json.gz"
    delivery = report["engineering"]["delivery"]
    if candidate in report["artifacts"]:
        parent = z.read(PARENT / candidate)
    else:
        import gzip

        parent = json.loads(gzip.decompress(store.read(delivery["files"][candidate])))
    proof = z.read(PARENT / f"census_evidence_{tag}.json.gz")
    if not parent["candidate_id"] == report["candidate_id"] == proof["candidate_id"]:
        raise ValueError("different parent candidate")
    prior = json.loads(store.read(delivery["ledger"]))
    work = indexed([r for r in prior if r["outcome"] == "BLOCKED"])
    keys = {
        (i, f)
        for i, p in project(parent).items()
        for f, c in p["cells"].items()
        if c["status"] not in {"PRESENT", "NOT_APPLICABLE"}
    }
    if len(keys) != report["remaining"] or keys != work.keys():
        raise ValueError("parent disposition mismatch")
    for d in work.values():
        if "recheck" in d:
            d["prior_review"] = d.pop("recheck")
        d["reason"] = re.sub(r"^(?:沿用 R[0-9]+ · )+", "", d["reason"])
    return parent, work, proof


def merge(work, root=U, lanes=LANES):
    gains, reviewed, counts = {}, {}, {}
    for lane in lanes:
        folder = root / lane
        rows = indexed(
            list(review_records(folder)) if lane == "scope" else z.read(folder / "findings.json")
        )
        additions = indexed(z.read(folder / "gains.json")) if lane != "scope" else {}
        if not additions.keys() <= rows.keys() <= work.keys() or gains.keys() & additions.keys():
            raise ValueError("unmatched claim or repeated addition", lane)
        for k, r in rows.items():
            if not r["evidence"] or not r["reason"]:
                raise ValueError("incomplete review", k)
            if k in reviewed:
                if lane != "wa" or reviewed[k]["lane"] != "locations" or k in gains:
                    raise ValueError("duplicate uncoordinated reviews", lane, k)
                r["evidence"]["site_review"] = reviewed[k]
            if lane == "scope" and root == U:
                r["reason"] += " 前版判定：" + work[k]["reason"]
            reviewed[k] = dict(r, lane=lane)
        counts[lane] = dict(reviews=len(rows), added=len(additions))
        gains.update(additions)
    return gains, reviewed, counts


def archive_index():
    documents = verified_documents()
    pins = {}
    pages = z.read(U / "scope/pages.json")
    for h, e in documents.items():
        td = e["temporal_decision"]
        if not pages[h]["pages"] or not STORE.read(h) or not STORE.read(e["receipt_sha256"]):
            raise ValueError("unresolved PDF", h)
        pins[h] = dict(
            receipt=e["receipt_sha256"],
            public_on=td["publication_date"],
            bound=td["earliest_proven_public_date"],
            decision=td["decision_id"],
            **pages[h],
        )
    for h, n in z.read(U / "traits/metrics.json")["archive_unbound"].items():
        if h in pins:
            raise ValueError("inconsistent evidence status")
        attempts = z.read(U / "other/findings.json")[h]
        pins[h] = dict(
            pages=n, receipt=None, prior_captures=[x["receipt"] for x in attempts if "receipt" in x]
        )
    if pins.keys() != z.read(U / "archive_inventory.json").keys():
        raise ValueError("missing archive member")
    return pins


def archive_inputs(root=U, store=STORE):
    paths = [p for p in root.glob("*/*.json") if p.parent.name not in {"output", "pages"}]
    if root == U:
        paths += [U / "editions.json", U / "archive_inventory.json"]
    else:
        paths.extend(root.glob("sources/*/routes.json"))
    pins = {}
    for path in sorted(paths):
        if path.name in {"warm.json", "metrics.json", "missing.json"}:
            continue
        pins[str(path.relative_to(root))] = store.put(path.read_bytes())
    return store.put(as_json(pins))


def review_pages(work, reviewed, cache):
    pages = empty_layer_checks(work, z.survey, cache)
    for k, records in pages.items():
        item = work[k]
        review = reviewed.setdefault(
            k, dict(project_id=k[0], column_id=k[1], lane="pages", evidence={}, reason=item["reason"])
        )
        review["evidence"]["empty_layer_checks"] = records
        source = item["evidence"]
        if not (
            all(r["background_only"] for r in records)
            and not source.get("blocked_refs")
            and not source.get("counts", {}).get("unreadable")
            and all(code == "OCR_UNREADABLE" for _, _, code in source.get("issues", []))
        ):
            continue
        if review["evidence"].get("candidates") or review["evidence"].get("ambiguous"):
            continue
        details = source.get("required", review["reason"])
        review["reason"] = "回讀空文字層頁，僅見重複底圖或簡單色塊。" + details
        item.update(
            category="DATA_GAP",
            prior_category=item["category"],
            next="取同案已完成研究的產品、產量與首產時程。",
        )
    return len(pages)


def settle(doc, work, reviewed, gains, store, root, counts):
    required = {k for k, row in work.items() if row["group"] == "E"}
    with using_pdf_parse_cache(root / "views") as cache:
        groups, additions = group_reviews(project(doc), required, gains, store)
        n = review_pages(work, reviewed, cache)
    if groups.keys() & reviewed.keys() or not required <= reviewed.keys() | groups.keys():
        raise ValueError("missing or repeated source review")
    for k, row in groups.items():
        if row["evidence"].get("missing"):
            work[k]["next"] = "補同版同分母原報分項：" + "、".join(row["evidence"]["missing"])
    reviewed.update(groups)
    gains.update(additions)
    counts.update(
        aggregates=dict(reviews=len(groups), added=len(additions)), pages=dict(reviews=n, added=0)
    )


def main(root=U, number=345, lanes=LANES):
    tag, prev = f"r{number}", f"r{number - 1}"
    out, store = root / "output", z.ContentStore(root / "cas")
    incremental = root != U
    start = time.monotonic()
    out.mkdir(exist_ok=True)
    parent, work, prior = frozen(prev, store if incremental else prior_store)
    if incremental and parent_delivery()[0]["candidate"] != parent["candidate_id"]:
        raise ValueError("Readers were run against a different parent")
    gains, reviewed, counts = merge(work, root, lanes)
    doc = deepcopy(parent)
    if incremental:
        settle(doc, work, reviewed, gains, store, root, counts)
    projects = apply(doc, work, gains, reviewed, store=store, predecessor=prev.upper())
    diff = reconcile(doc, parent, work, gains, [])
    doc["coverage"] = standard_coverage(doc["projects"], doc["columns"])
    doc["parent_candidate_id"] = doc.pop("candidate_id")
    sheets, groups = diagnostics(projects, work)
    pending = Counter(d["category"] for d in work.values() if not d["added"])
    if sum(pending.values()) + len(gains) != len(work):
        raise ValueError("incomplete gap accounting")
    additions = [gains[k] for k in sorted(gains)]
    sources = attribution(prior["additions"])
    comparison, history = compare_sources(
        {
            "R342": z.ev["additions"],
            **{
                f"R{r}": z.read(PARENT / f"census_evidence_r{r}.json.gz")["additions"]
                for r in range(343, number - 1)
            },
            prev.upper(): prior["additions"],
            tag.upper(): additions,
        },
        attribution,
    )
    sheets.append(comparison)
    sheets.extend(sheet for sheet in trace_sheets(reviewed) if sheet[2])
    ledger = store.put(as_json([work[k] for k in sorted(work)]))
    inputs = archive_inputs(root, store)
    delta = dict(
        parent_candidate_id=parent["candidate_id"],
        cutoff=doc["cutoff"],
        additions=additions,
        changes=diff,
        remaining=pending,
        scope=counts,
        prior_sources=sources,
        new_sources=attribution(additions),
        gap_groups=groups,
        history=history,
        ledger=ledger,
        inputs=inputs,
    )
    if incremental:
        delta["reviewed_blockers"] = [
            dict(
                project_id=i,
                column_id=f,
                category=r["category"],
                reason=r["reason"],
                previous_category=r.get("prior_category"),
            )
            for (i, f), r in sorted(work.items())
            if "recheck" in r and not r["added"]
        ]
        delta["recheck_sha256"] = store.put(as_json([reviewed[k] for k in sorted(reviewed)]))
    else:
        delta.update(
            rechecked=[reviewed[k] for k in sorted(reviewed)],
            archived=archive_index(),
            terminal_pages=z.read(U / "scope/terminal_pages.json"),
        )
    doc["candidate_id"] = delta["candidate_id"] = digest(as_json(dict(display=doc, proof=delta)))
    z.save(out / f"census_candidate_{tag}.json.gz", doc)
    z.save(out / f"census_evidence_{tag}.json.gz", delta)
    restored = rebuild(parent, z.read(out / f"census_evidence_{tag}.json.gz"))
    if restored != z.read(out / f"census_candidate_{tag}.json.gz"):
        raise ValueError("lossy serialization")
    writer(
        out,
        doc,
        work,
        gains,
        {},
        [],
        {},
        tag=tag,
        previous=parent,
        analysis=sources["rows"],
        diagnostics=sheets,
    )
    check_files(restored, out, tag)
    pins = {}
    for p in out.glob(f"census_*{tag}.*"):
        pins[p.name] = store.put(p.read_bytes())
        store.read(pins[p.name])
    result = dict(
        ledger=ledger,
        inputs=inputs,
        files=pins,
        candidate=doc["candidate_id"],
        keys=len(work),
        rechecked=len(reviewed),
        added=len(gains),
        remaining=pending,
        counts=counts,
        types=Counter(code(t) for t in additions),
        seconds=time.monotonic() - start,
        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(out / "balance.json", result)
    print(result["counts"], result["types"], pending)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--workspace", type=Path, default=U)
    cli.add_argument("--round", type=int, default=345)
    cli.add_argument("--readers", nargs="+", default=LANES)
    args = cli.parse_args()
    if (args.round == 345) != (args.workspace.resolve() == U.resolve()):
        cli.error("choose a separate workspace for each new projection")
    main(args.workspace, args.round, args.readers)
