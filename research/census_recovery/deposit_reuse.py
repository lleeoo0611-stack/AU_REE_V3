"""Re-read issuer geologic assertions, including named prospects under a registered project."""

import os
import re
import resource
import time
from collections import defaultdict
from pathlib import Path

import inputs as z
from au_ree_v3.census_field_binding import FIELD_RULES, newest_binding, resolve_binding
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.deposit_classification import INTERPRETED_SHA, INTERPRETED_VERSION
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from descriptive_evidence import clean, geology, names, proof_day, publication, verified_source_date
from descriptive_run import as_entry

FIELD = "deposit_type"
HOST = re.compile(
    r"\b(?:clays?|regolith|sand[s]? deposit|placer|carbonatites?|alluvial|hard[- ]rock)\b", re.I
)
# A drilling assertion may follow a contrast about the original exploration purpose.
# Keep the complete contextual sentence in addition to the positive clause.
DISCOVERY = re.compile(
    r"(?P<qualifier>Drilling (?:was |had been )?focus+ed on [^.;,]{2,90}, )?"
    r"(?P<claim>(?:however )?(?:clay[- ]hosted|carbonatite[- ]hosted|heavy mineral sands?) "
    r"(?:rare earths?|REE)(?: element)? minerali[sz]ation was discovered in "
    r"(?:several |multiple |\d+ )?drillholes at (?:the )?(?P<prospect>[A-Za-z][\w’ -]{1,44}) prospect)\b",
    re.I,
)
CHILD = re.compile(
    r"\bat (?P<child>[A-Z][A-Za-z’\'-]*(?: [A-Z][A-Za-z’\'-]*){0,3})"
    r"(?: \([^()]{1,40}\))?, within (?:the )?(?:[\d,.]+\s*km[2²] )?"
    r"(?P<parent>[A-Z][A-Za-z’\'-]*(?: [A-Z][A-Za-z’\'-]*){0,5}) Project\b"
)
EXCLUDE = re.compile(
    r"\b(?:peer[s]?|unlike|combined|compared|regional|analogue|conceptual|prospective|"
    r"model|similar|other|targets?|nearby|adjacent|differ|would|denies|not|no)\b",
    re.I,
)
NOTE = "限同版原報的具名礦區或礦點，依既有賦存詞彙展示，不外推至整案或推定離子吸附。"


def aliases(i):
    # Remove commodity qualifiers only for unique names in the same project registry.
    def stem(p):
        return re.split(
            r"\s+(?:Copper|Rare Earths?|Exploration|Mineral Sands?|Li|REE|Project)\b",
            p.name,
            maxsplit=1,
            flags=re.I,
        )[0].strip()

    name = stem(z.registry[i])
    if len(name) >= 4 and sum(stem(p).casefold() == name.casefold() for p in z.registry.values()) == 1:
        return {name.casefold()}
    return set()


def locate(body, p, quote):
    if body.count(quote) == 1:
        start = body.index(quote)
        return dict(
            page=p, quote=quote, locator=f"PDF page {p}, folded characters {start}:{start + len(quote)}"
        )


def relations(i, pages):
    """A section name alone never assigns a prospect to an entire portfolio."""
    result = defaultdict(list)
    distinct = aliases(i)
    for p, raw in enumerate(pages, 1):
        body = clean(raw)
        for m in CHILD.finditer(body):
            if names(i).fullmatch(m["parent"]) or m["parent"].casefold() in distinct:
                witness = locate(body, p, m[0])
                if witness:
                    result[m["child"]].append(witness)
    return result


def claims(i, pages, checks):
    links = relations(i, pages)
    for p, raw in enumerate(pages, 1):
        body = clean(raw)
        if not HOST.search(body):
            continue
        checks["host_pages"].append(p)
        raw_candidates = []

        def keep(f, value, ref, *args, **kwargs):
            raw_candidates.append(ref["quote"])

        if names(i).search(body):
            checks["named_pages"].append(p)
            geology(i, p, [clean(l) for l in raw.splitlines()], keep, lambda *a: None)
        for q in raw_candidates:
            checks["inline_hits"] += 1
            if not EXCLUDE.search(q) and (ref := locate(body, p, q)):
                yield ref, z.pr[i]["name"], {}
        for m in DISCOVERY.finditer(body):
            if EXCLUDE.search(body[max(0, m.start() - 25) : m.start()]) or not m["qualifier"]:
                continue
            claim = locate(body, p, m["claim"])
            if not claim:
                continue
            for child, parents in links.items():
                pos = body.rfind("About " + child, 0, m.start())
                if pos < 0 or m.start() - pos > 400 or "About " in body[pos + 6 : m.start()]:
                    continue
                context = locate(body, p, body[pos : m.end()])
                if context:
                    checks["linked_hits"] += 1
                    yield (
                        claim,
                        child + " / " + m["prospect"],
                        dict(section=context, prospect_in_project=parents),
                    )


def read_claims(i, h, ed, pages, survey, checks):
    clock = proof_day(ed["temporal_decision"])
    for ref, scope, links in claims(i, pages, checks):
        witnesses = [ref, *links.get("prospect_in_project", [])]
        if links:
            witnesses.append(links["section"])
        if not all(survey.witness(h, row["page"], row["quote"]) for row in witnesses):
            continue
        meaning, issue = resolve_binding(
            FIELD,
            ref["quote"],
            links.get("section", ref)["quote"],
            z.registry[i],
            ed,
            clock,
            registry=z.registry,
        )
        if issue or not meaning:
            continue
        checks["bound_hits"] += 1
        yield dict(
            **clock,
            **ref,
            sha256=h,
            receipt=ed["receipt_sha256"],
            url=ed.get("final_url") or ed["url"],
            rule_id=FIELD_RULES[FIELD],
            role="CONTROLLED_GEOLOGICAL_DESCRIPTION",
            source_date=verified_source_date(pages),
            metadata=dict(
                rule_ref="F-6/F-19",
                classification_version=INTERPRETED_VERSION,
                rules_sha256=INTERPRETED_SHA,
                meaning=meaning,
                scope=scope,
                **links,
            ),
            value=meaning["value"],
            note=NOTE,
        )


def prior_rejection(row):
    """Retain the old cue as a negative control, without deciding host from an isolated term."""
    original = row["evidence"].get("prior_quote") or {}
    q = original.get("quote", "")
    if not q:
        return ""
    for pattern, label in (
        (
            r"\b(?:chairman|directors?|previously working|past experience|qualification)\b",
            "原引文涉及任職或履歷",
        ),
        (
            r"\b(?:nearby|peers?|comparable|different from|similar type|province)\b",
            "原引文含比較、區域或鄰案語境",
        ),
        (
            r"\b(?:could|might|may|potential|prospective|thought|suspected|likely|targeting)\b",
            "原引文含假設或探勘目標",
        ),
        (r"\b(?:remaining in circuit|processing of|testwork)\b", "原引文含加工或流程語境"),
    ):
        if re.search(pattern, q, re.I):
            return label + "，不能單獨確立礦床類型。"
    return "原引文未能同時綁定本案明確的賦存主張及受控分類。"


def main():
    root = Path(os.environ["T"]) / "deposit"
    work = z.read("docs/research/census_evidence_r343.json.gz")["dispositions"]
    prior = {r["project_id"]: r for r in work if r["column_id"] == FIELD and r["outcome"] == "BLOCKED"}
    ids = set(prior)
    candidates, audits = defaultdict(list), defaultdict(dict)
    start = time.monotonic()
    with using_pdf_parse_cache(root / "views") as cache:
        survey = CensusSourceSurvey(z.editions, z.store.root)
        for h, i, ed in publication(z.editions):
            if i not in ids:
                continue
            pages = survey.pages(h)
            checks = dict(
                pages=len(pages),
                host_pages=[],
                named_pages=[],
                inline_hits=0,
                linked_hits=0,
                bound_hits=0,
                receipt=ed["receipt_sha256"],
                temporal_decision=ed["temporal_decision"]["decision_id"],
            )
            candidates[i].extend(read_claims(i, h, ed, pages, survey, checks))
            audits[i][h] = checks
    findings, gains = [], []
    for i in sorted(ids):
        identity = dict(project_id=i, column_id=FIELD)
        item, issue = newest_binding(candidates[i])
        details = dict(documents=audits[i], conflict=issue, rule=FIELD_RULES[FIELD])
        reason = f"本次回查 {len(audits[i])} 份同案文件，尚缺可獨立定位且符合既有礦床分類的肯定句。"
        reason += prior_rejection(prior[i])
        if item:
            details["corroboration"] = [
                dict(
                    sha256=a["sha256"],
                    page=a["page"],
                    locator=a["locator"],
                    quote=a["quote"],
                    role=a["role"],
                    scope=a["metadata"]["scope"],
                    value=a["value"],
                )
                for a in candidates[i]
                if a != item
            ]
            value = as_entry(i, FIELD, item)
            value["scope"] = item["metadata"]["scope"]
            details["selected"] = value["evidence"]
            gains.append(dict(**identity, entry=value, note=NOTE, method="deposit"))
            reason = NOTE
            print(i, item["page"], item["sha256"][:8], item["quote"][:250])
        findings.append(dict(**identity, reason=reason, evidence=details))
    z.save(root / "gains.json", gains)
    z.save(root / "findings.json", findings)
    stats = dict(
        seconds=time.monotonic() - start,
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        cache=cache.statistics(),
        documents=len({h for docs in audits.values() for h in docs}),
        keys=len(findings),
        gains=len(gains),
    )
    z.save(root / "metrics.json", stats)
    print(stats)


if __name__ == "__main__":
    main()
