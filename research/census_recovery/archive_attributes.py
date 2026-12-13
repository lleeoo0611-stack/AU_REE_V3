"""Bind registered issuer, named scope and independent activity/host spans from the archived PDFs."""

from collections import Counter, defaultdict
import os
from pathlib import Path
import re
import resource
import time
from types import SimpleNamespace

import inputs as z
from au_ree_v3.census_field_binding import FIELD_RULES, resolve_binding
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.deposit_classification import (
    APPROVED_LABELS,
    INTERPRETED_SHA,
    INTERPRETED_VERSION,
    reported_geological_host,
)
from au_ree_v3.development import (
    EXPLORATION_POLICY_SHA,
    exploration_activity_matches,
    exploration_date_role,
)
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from deposit_reuse import locate, EXCLUDE
from descriptive_evidence import DATES, REE, clean, names, publication, publication_calendar_date, proof_day
from descriptive_run import as_entry, selection, NEED, HINTS

ROOT = Path(os.environ["U"])
OUT = ROOT / "traits"
DEP = "deposit_type"
DEV = "development_stage"
ABN = re.compile(r"\bABN\s*:?\s*(\d{2}\s*\d{3}\s*\d{3}\s*\d{3})\b", re.I)
ASX = re.compile(r"\bASX\s*:\s*([A-Z0-9]{3,6})\b")
HOST = re.compile(r"\b(?:clay[s]?|heavy mineral sands?|hard[- ]rock|placer|carbonatite)\b", re.I)
DECLARED = re.compile(
    r"\b(?:is pleased to (?:report|announce|advise)|ASX (?:release|announcement))\b", re.I
)
ACTUAL = re.compile(
    r"\b(?:rock chips?|soil samples?|assays?|drilling)\b.{0,145}\b(?:returned|intersected|identified|confirmed)\b",
    re.I,
)
HOLD = re.compile(
    r"\b(?:analogu\w*|regional|adjoining|other|nearby|previous|proposed|historical|targeting|adjacent|no|not|planned|expected|peers?)\b",
    re.I,
)


def number(head):
    numbers = {re.sub(r"\s+", "", n) for n in ABN.findall(head)}
    return next(iter(numbers)) if len(numbers) == 1 else None


def company(i, head):
    reg = z.registry[i]
    return bool(
        reg.developer
        and reg.developer.casefold() in head.casefold()
        and reg.listing_code in ASX.findall(head)
    )


def provenance(ed, ref):
    return dict(
        sha256=ed["sha256"],
        receipt=ed["receipt_sha256"],
        temporal_decision=ed["temporal_decision"]["decision_id"],
        **ref,
    )


def ownership(view, registered, keys):
    """The same ABN is required on both issuer covers. The child must also belong to the named parent."""
    owner, relation = {}, {}
    for h, i, ed in registered:
        if (i, DEP) not in keys:
            continue
        pages = view.pages(h)
        if not pages:
            continue
        head = clean(pages[0])[:1900]
        abn = number(head)
        if not abn:
            continue
        if company(i, head):
            ref = locate(clean(pages[0]), 1, head[: min(400, len(head))])
            if (
                ref
                and number(ref["quote"]) == abn
                and company(i, ref["quote"])
                and view.witness(h, 1, ref["quote"])
            ):
                owner[i, abn] = provenance(ed, ref)
        parts = z.registry[i].name.split(" — ")
        if len(parts) != 2 or not parts[1].endswith(" resource scope"):
            continue
        parent, child = parts[0], parts[1].removesuffix(" resource scope")
        relation_phrase = rf"\b{re.escape(child)}\b[^.•]{{0,85}}\bdeposit, located (?:on|within|in) (?:its |the )?{re.escape(parent)} project\b"
        m = re.search(relation_phrase, head, re.I)
        if (
            m
            and (ref := locate(clean(pages[0]), 1, head[: m.end()]))
            and number(ref["quote"]) == abn
            and view.witness(h, 1, ref["quote"])
        ):
            relation[i, abn] = dict(project=parent, child=child, proof=provenance(ed, ref))
    return {k: dict(abn=k[1], issuer=owner[k], **v) for k, v in relation.items() if k in owner}


def activity(i, head, clock):
    """A release title may introduce a separate result bullet. Require real assays in that bullet."""
    date = DATES.search(head[:340])
    if not date or not clock["published_at"]:
        return
    try:
        day = publication_calendar_date(date[0])
    except ValueError:
        return
    if day != clock["published_at"]:
        return
    text = head[date.end() : 1400].strip()
    first = text.split("•")[0].strip()
    mark = names(i).search(first)
    if not (mark and DECLARED.search(first) and company(i, first) and REE.search(first)):
        return
    if head.count(first) != 1:
        return

    def span(q, role, offset=None):
        start = head.index(q) if offset is None else offset
        return SimpleNamespace(page=1, text_span=dict(start=start, end=start + len(q)), quote=q, role=role)

    prefix = "DEVELOPMENT_"
    release = span(date[0], prefix + "EXPLORATION_RESULTS_DATE")
    assertion = span(first, prefix + "STAGE_CLAIM")
    scope = span(mark[0], prefix + "PROJECT_SCOPE", head.index(first) + mark.start())
    for clause in text.split("•")[1:]:
        q = clause.strip()
        if not ACTUAL.search(q) or not REE.search(q) or head.count(q) != 1:
            continue
        result = span(q, prefix + "EXPLORATION_RESULT")
        context = head[date.start() : result.text_span["end"]]
        if HOLD.search(context) or any(names(j).search(context) for j in z.registry if i != j):
            continue
        anchors = [release, result]
        if exploration_activity_matches(date[0], assertion, scope, anchors):
            note = "具名發行人公布已取得的稀土探勘檢測結果。日期為原報發布日，不代表作業日期、現況或後續研究完成。"
            yield (
                context,
                "探勘（結果公布 " + day + "）",
                "DATED_EXPLORATION_EVENT",
                note,
                dict(
                    rule_ref="E-5",
                    policy_sha256=EXPLORATION_POLICY_SHA,
                    publication_date=day,
                    date_role=exploration_date_role(date[0], assertion, anchors),
                    anchors=[vars(span) for span in (assertion, scope, *anchors)],
                ),
            )


def geological(i, body, ed, clock, linked):
    for m in re.finditer(r"[^.;•]{10,510}(?:\.|;|•|$)", body):
        q = m[0].strip()
        if not HOST.search(q) or not names(i).search(q) or EXCLUDE.search(q) or HOLD.search(q):
            continue
        code = reported_geological_host(q)
        if linked:
            if not re.search(r"\bat " + re.escape(linked["child"]) + r"\b", q, re.I):
                continue
            if not code:
                continue
            scope = linked["child"]
            proof = dict(issuer_scope=linked)
        else:
            if not (
                REE.search(q)
                and re.search(r"\b(?:confirmed|hosts|hosted|discovered|identified)\b", q, re.I)
            ):
                continue
            if not code:
                bound, error = resolve_binding(DEP, q, q, z.registry[i], ed, clock, registry=z.registry)
                if not bound or error:
                    continue
                code = bound["code"]
            scope = z.registry[i].name
            proof = {}
        yield (
            q,
            APPROVED_LABELS[code],
            "CONTROLLED_GEOLOGICAL_DESCRIPTION",
            "原報具名礦床的賦存描述，僅限該範圍，不推定離子吸附或處理特性。",
            dict(
                rule_ref="F-6/F-19",
                scope=scope,
                classification_version=INTERPRETED_VERSION,
                rules_sha256=INTERPRETED_SHA,
                interpretation=code,
                **proof,
            ),
        )


REJECTIONS = {
    DEP: [
        (
            r"\b(?:prospective for|potential|conceptual model|may host|exploration model|targeting)\b.{0,95}\b(?:clay|carbonatite|hard rock|heavy mineral sands?)\b",
            "僅見探勘模型或潛力，不能據此認定賦存。",
        ),
        (
            r"\b(?:adjacent|nearby|unlike|compared|peers|other)\b.{0,75}\b(?:clay|carbonatite|hard rock|heavy mineral sands?)\b",
            "同段的賦存用語涉及比較或相鄰礦床。",
        ),
    ],
    DEV: [
        (
            r"\bno (?:fieldwork|drilling|sampling) (?:was )?(?:conducted|completed)\b",
            "原文明示當期未完成該活動。",
        ),
        (
            r"\b(?:rock chip|soil sampling) programs? (?:have been |was )?completed at:",
            "列名的採樣完成清單無活動日期，不取年報結帳日或刊發日代替。",
        ),
        (
            r"\b(?:completed|conducted) a [^.•]{0,40}soil sampling program at",
            "同段已完成採樣未綁定活動日期或具日期的探勘結果公告。",
        ),
        (
            r"\b(?:planned exploration|proposed exploration program|plans to engage|will include surface mapping)\b",
            "計畫或待辦工作不能視為已發生活動。",
        ),
        (
            r"\bhistorical (?:auger |shallow |gold )?drilling\b",
            "過往鑽探線索不足以確立本案有日期的探勘結果。",
        ),
    ],
}


def hold_example(i, f, body, n):
    for mark in names(i).finditer(body):
        unit = body[max(0, mark.start() - 190) : mark.end() + 190]
        for pattern, label in REJECTIONS[f]:
            if re.search(pattern, unit, re.I) and (ref := locate(body, n, unit)):
                return dict(**ref, reason=label)


def shortfall(f, docs):
    cited = next((d["excluded"]["reason"] for d in docs.values() if "excluded" in d), None)
    if cited:
        return cited
    if not any(d["named"] for d in docs.values()):
        return "未在可讀原頁找到案名，需有名稱或礦權對照的原件。"
    if not any(d["signals"] for d in docs.values()):
        return "具名原頁未見本欄線索，需補同範圍的發行人資料。"
    return NEED[f]


def check(i, f, ed, view, linked, choices):
    h = ed["sha256"]
    clock = proof_day(ed["temporal_decision"])
    pages = view.pages(h)
    audit = dict(
        pages=len(pages),
        receipt=ed["receipt_sha256"],
        decision=clock["temporal_decision_id"],
        named=[],
        signals=[],
        bound=0,
    )
    for n, raw in enumerate(pages, 1):
        body = clean(raw)
        if not names(i).search(body):
            continue
        audit["named"].append(n)
        if not HINTS[f].search(body) and not (f == DEP and HOST.search(body)):
            continue
        audit["signals"].append(n)
        if "excluded" not in audit and (sample := hold_example(i, f, body, n)):
            if view.witness(h, n, sample["quote"]):
                audit["excluded"] = sample
        if f == DEV and n != 1:
            continue
        hits = activity(i, body, clock) if f == DEV else geological(i, body, ed, clock, linked)
        for q, value, role, note, info in hits:
            ref = locate(body, n, q)
            if not ref or not view.witness(h, n, q):
                continue
            if linked or ed.get("project_ids") == [i]:
                cover = clean(pages[0])[:1300]
                info["source_cover"] = locate(clean(pages[0]), 1, cover)
                if not info["source_cover"] or not view.witness(h, 1, cover):
                    continue
            audit["bound"] += 1
            choices[i, f].append(
                dict(
                    **clock,
                    **ref,
                    sha256=h,
                    receipt=ed["receipt_sha256"],
                    url=ed.get("final_url") or ed["url"],
                    rule_id=FIELD_RULES[f],
                    value=value,
                    candidate_value=value,
                    role=role,
                    note=note,
                    metadata=info,
                    source_date=None,
                )
            )
    return audit


def main():
    started = time.monotonic()
    board = z.read("docs/research/census_candidate_r344.json.gz")
    keys = {
        (p["project_id"], f)
        for p in board["projects"]
        for f in (DEP, DEV)
        if p["cells"][f]["status"] not in ("PRESENT", "NOT_APPLICABLE")
    }
    inventory = z.read(ROOT / "archive_inventory.json")
    extra_registered = z.read(ROOT / "other/supplement.json")
    old = list(publication([*z.editions, *extra_registered]))
    extra = z.read(ROOT / "editions.json") + z.read(ROOT / "other/editions.json")
    docs = {
        e["sha256"]: e
        for e in extra
        if proof_day(e["temporal_decision"]) and e["sha256"] == e["temporal_decision"]["source_sha256"]
    }
    docs.update(
        {
            e["sha256"]: e
            for e in extra_registered
            if proof_day(e["temporal_decision"])
            and e["sha256"] == e["temporal_decision"]["source_sha256"]
            and e["sha256"] not in docs
        }
    )
    blocked = [dict(sha256=h, kind="pdf") for h in sorted(set(inventory) - set(docs))]
    lookup = defaultdict(dict)
    for h, i, ed in old:
        for f in (DEP, DEV):
            if (i, f) in keys:
                lookup[i, f][h] = (ed, None)
    choices = defaultdict(list)
    audits = defaultdict(dict)
    reads = {}
    with using_pdf_parse_cache(ROOT / "views") as cache:
        view = CensusSourceSurvey([*z.editions, *docs.values(), *blocked], ROOT / "cas")
        for raw in blocked:
            h = raw["sha256"]
            reads[h] = len(view.pages(h))
        links = ownership(view, old, keys)
        for h, ed in sorted(docs.items()):
            pages = view.pages(h)
            reads[h] = len(pages)
            if not pages:
                continue
            cover = clean(pages[0])[:1300]
            abn = number(cover)
            for i, f in sorted(keys):
                if h in lookup[i, f] or not names(i).search(cover):
                    continue
                link = links.get((i, abn))
                if company(i, cover):
                    link = None
                elif f != DEP or not link or link["child"].casefold() not in cover.casefold():
                    continue
                lookup[i, f][h] = (dict(ed, project_ids=[i]), link)
        for i, f in sorted(keys):
            for h, (ed, linked) in sorted(lookup[i, f].items()):
                audit = check(i, f, ed, view, linked, choices)
                reads[h] = audit["pages"]
                audits[i, f][h] = audit
    findings, gains = [], []
    for i, f in sorted(keys):
        item, conflict = selection(i, f, choices[i, f])
        result = dict(project_id=i, column_id=f)
        details = dict(documents=audits[i, f], rule=FIELD_RULES[f], conflict=conflict)
        named = sum(len(q["named"]) for q in audits[i, f].values())
        hints = sum(len(q["signals"]) for q in audits[i, f].values())
        reason = f"同案 {len(audits[i, f])} 份，具名 {named} 頁，其中 {hints} 頁有同頁線索。" + shortfall(
            f, audits[i, f]
        )
        if item:
            e = as_entry(i, f, item)
            if "scope" in item["metadata"]:
                e["scope"] = item["metadata"]["scope"]
            details["selected"] = e["evidence"]
            reason = item["note"]
            gains.append(dict(**result, entry=e, method="descriptive", note=reason))
            print(i, f, item["sha256"][:9], item["page"], item["quote"][:220])
        findings.append(dict(**result, reason=reason, evidence=details))
    stats = dict(
        seconds=time.monotonic() - started,
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        cache=cache.statistics(),
        keys=len(findings),
        gains=len(gains),
        documents=len(reads),
        pages=sum(reads.values()),
        archived=len(docs),
        archive_read=sum(reads[h] > 0 for h in inventory),
        archive_unbound={d["sha256"]: reads[d["sha256"]] for d in blocked},
        coverage=dict(Counter(f for i, f in keys)),
    )
    z.save(OUT / "gains.json", gains)
    z.save(OUT / "findings.json", findings)
    z.save(OUT / "metrics.json", stats)
    print(stats)


if __name__ == "__main__":
    main()
