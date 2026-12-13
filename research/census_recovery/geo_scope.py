"""Re-read issuer project/title anchors and nearby schedules from the shared survey."""

import re
from collections import defaultdict
from au_ree_v3.census_government_requery import STATE_PREFIXES
from au_ree_v3.government_title_editions import title_scope_aliases
from au_ree_v3.geography import quoted_title_ids
from geo_register import titlelist
from geo_fetch import save, read, base
import inputs as z


def entries(pid):
    old = list(z.pr[pid]["cells"]["tenements"]["entries"])
    path = z.W / "descriptive/gains.json"
    if path.exists():
        old.extend(a["entry"] for a in read(path) if a["project_id"] == pid and a["column_id"] == "tenements")
    return old


def aliases(pid):
    reg = z.registry[pid]
    values = set(title_scope_aliases(reg))
    if "resource scope" not in reg.name.lower():
        values.add(
            re.split(
                r"\s+(?:kaolin|copper|heavy|ree|critical minerals?)(?:\W|$)", reg.name, maxsplit=1, flags=re.I
            )[0]
        )
    sub = re.search(r" — (.+?) resource scope$", reg.name, re.I)
    if sub:
        values.add(sub[1])
    for name in list(values):
        if re.search(r"\bBlocks? \d+ and \d+", name):
            values.add(name.replace(" and ", "and "))
    return sorted((a for a in values if len(a) >= 4), key=lambda a: (-len(a), a))


def has_scope(text, pid):
    for name in aliases(pid):
        if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w|[-–](?:east|west)\b)", text, re.I):
            return name


def links(pid):
    linked = {}
    state = STATE_PREFIXES[z.registry[pid].state]
    extract = quoted_title_ids if state == "WA" else titlelist
    for e in entries(pid):
        anchor = e["evidence"]
        origin = anchor.get("metadata", {}).get("scope")
        if isinstance(origin, dict) and origin.get("source_sha256"):
            anchor = origin
        digest = anchor.get("source_sha256", anchor.get("sha256"))
        page = anchor.get("page")
        if not page or not digest:
            continue
        ed = next(
            (
                x
                for x in z.survey.editions[digest]
                if pid in x["project_ids"] and x["temporal_decision"]["status"] == "ELIGIBLE"
            ),
            None,
        )
        if not ed or not z.survey.witness(digest, page, anchor.get("quote")):
            continue
        text = z.survey.pages(digest)[page - 1]
        quote = anchor["quote"]
        span = " ".join(text.split())
        marker = has_scope(quote, pid)
        if not marker and len(set(extract(span))) == 1:
            for line in text.splitlines():
                if re.search(r"\b(?:project|deposit)\b", line, re.I) and (m := has_scope(line, pid)):
                    marker = m
                    start = span.index(" ".join(line.split()))
                    hit = span.index(" ".join(quote.split()))
                    quote = span[
                        min(start, hit) : max(
                            start + len(" ".join(line.split())), hit + len(" ".join(quote.split()))
                        )
                    ]
                    break
        if not marker:
            continue
        allowed = set(extract(e["value"]))
        for title in set(extract(quote)) & allowed:
            linked[title] = dict(
                sha256=digest,
                url=ed["url"],
                page=page,
                quote=quote,
                scope_marker=marker,
                receipt_sha256=ed["receipt_sha256"],
                temporal_decision=ed["temporal_decision"],
            )
    return linked


def run():
    previous = read(base / "scope.json") if (base / "scope.json").exists() else {}
    result = {}
    for p, k in z.keys("geo"):
        reg = z.registry[p]
        region = STATE_PREFIXES[reg.state]
        extract = quoted_title_ids if region == "WA" else titlelist
        expected = sorted({t for e in entries(p) for t in extract(e["value"])})
        bound = links(p)
        old = previous.get(p, {}) if previous.get(p, {}).get("titles") == expected else {}
        source_pages = old.get("originals", {})
        schedules = old.get("schedules", [])
        for sha in z.survey.sources(p, (), None):
            if sha in source_pages:
                continue
            pages = z.survey.pages(sha)
            if not pages:
                continue
            source_pages[sha] = len(pages)
            for n, page in enumerate(pages, 1):
                for line in page.splitlines():
                    titles = sorted(extract(line))
                    marker = titles and has_scope(line, p)
                    if not marker:
                        continue
                    event = dict(
                        titles=titles, page=n, sha256=sha, quote=" ".join(line.split()), scope_marker=marker
                    )
                    schedules.append(event)
                    if region != "WA" and len(titles) == 1 and titles[0] in expected and titles[0] not in bound:
                        if re.search(r"\b(?:granted|current|active)\b", line, re.I):
                            ed = next(
                                x
                                for x in z.survey.editions[sha]
                                if p in x["project_ids"] and x["temporal_decision"]["status"] == "ELIGIBLE"
                            )
                            bound[titles[0]] = dict(
                                event,
                                url=ed["url"],
                                receipt_sha256=ed["receipt_sha256"],
                                temporal_decision=ed["temporal_decision"],
                            )
        result[p] = dict(region=region, originals=source_pages, titles=expected, linked=bound, schedules=schedules)
        print(reg.name[:14], len(expected), len(bound), len(schedules), flush=True)
    save("scope.json", result)


if __name__ == "__main__":
    run()
