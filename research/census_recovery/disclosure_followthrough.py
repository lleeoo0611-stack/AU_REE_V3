"""Revisit publisher aliases, schedule precise resource clues and attribute omitted copies."""

from disclosure_archive import *
from au_ree_v3.census_resource_review import page_mentions, other_statement_links
from au_ree_v3.census_table_selection import resource_tables
from au_ree_v3.census_display_evidence import display_temporal
from au_ree_v3.census_applicability import explicit_absence_quotes
from collections import Counter
from datetime import timedelta


def year_report(r):
    return (
        re.search(
            r"(?i)annual report|annual financial report|annual technical report|(?:FY\d+|20\d{2}).{0,16}annual",
            r["title"] or "",
        )
        is not None
    )


def old_route():
    index = {x["sha256"]: x for x in list(inherited()) + editions}
    copies = z.read(S / "archive.json.gz")
    new_scope = read(S / "registration.json")["catalogue_checks"]
    grouped = {
        (i, e["sha256"]) for e in new_scope for i in list(e.get("witnesses", {})) + list(e.get("routing_only", {}))
    }
    planned = []
    for d in copies:
        h = d["sha256"]
        targeted = [
            i
            for i, m in d["projects"].items()
            if h not in old[i]["eligible_sha256"] and (i, h) not in grouped and (m["named"] or m["title_anchors"])
        ]
        if targeted:
            planned.append((index[h], targeted))
    return planned


def recheck():
    supplemental = {}
    for x, ids in old_route():
        h = x["sha256"]
        store = held(h) or C
        s = CensusSourceSurvey([x], store.root, research_timezone=ZONE)
        pages = s.pages(h)
        p = s.document(h)
        readings = {}
        with pymupdf.open(stream=store.read(h), filetype="pdf") as full:
            inv = list(
                resource_tables(h, ((n + 1, [w[:5] for w in p.get_text("words")]) for n, p in enumerate(full)))
            )
        for i in ids:
            links = other_statement_links(pages, reg[i], reg)
            mentions = [
                hit
                for n, t in enumerate(pages)
                for hit in page_mentions(
                    x,
                    n + 1,
                    t,
                    "text_layer",
                    reg[i],
                    reg,
                    cover=pages[0],
                    previous_page=pages[n - 1] if n else "",
                    links=links,
                )
            ]
            proof = next(
                discover_named_project_witnesses(
                    p, x["source_key"], replace(reg[i], name=rootname(i) + " Project")
                ),
                None,
            )
            selection, table, clock = select_table(
                P[i],
                reg[i],
                {h: x},
                {h: inv},
                {x["receipt_sha256"]: TemporalDecision(**x["temporal_decision"])},
                cutoff,
                [k[1] for k in z.keys("disclosure") if k[0] == i],
            )
            readings[i] = dict(
                scoped_rows=[dict(page=t["physical_page"], quote=t["quote"]) for t in s.resource_rows(h, reg[i])],
                roles=Counter(t["role"] for t in mentions),
                affirmative=[t for t in mentions if t["role"] == "SCOPED_MRE"],
                pages=len(pages),
                witness=proof,
                tables=selection,
                statement=table is not None,
            )
        supplemental[h] = dict(
            project_readings=readings,
            url=x["url"],
            receipt_sha256=x["receipt_sha256"],
            temporal_decision=x["temporal_decision"],
        )
        z.save(S / "alternate_originals.json.gz", supplemental)
        s.document.cache_clear()
        s.native_rows.cache_clear()
        s.resource_rows.cache_clear()
    print("alias", len(supplemental), sum(len(q["project_readings"]) for q in supplemental.values()))


def close_leads():
    original = read(S / "original_links.json")
    checked = z.read(S / "archive.json.gz")
    results = []
    for req in leads:
        ref = req["ref"]
        url = original[ref]
        r = routes[url]
        hint = routes[req["url_hint"]]
        archives = [
            x for x in checked if any(c["method"] == "indexed_link" and c["ref"] == ref for c in x["refs"])
        ]
        associated = [
            x["sha256"]
            for x in checked
            if any(c["method"] == "literal_cover_readback" and c["ref"] == ref for c in x["refs"])
        ]
        item = {
            **req,
            "declared_link": url,
            "declared_link_status": r["status"],
            "hint_status": hint["status"],
            "title_mentions": associated,
            "cutoff": cutoff,
        }
        branch = {}
        for i in req["project_ids"]:
            urls = [
                k
                for k, q in routes.items()
                if i in q["projects"] and q["role"] in ("issuer", "weblink", "exchange", "listing", "registry")
            ]
            evidence = [
                dict(
                    sha256=x["sha256"],
                    url=x["url"],
                    receipt_sha256=x["receipt_sha256"],
                    pages=x["pages"],
                    temporal=x["temporal_decision"],
                    project_pages=x["projects"].get(i, {}).get("named", []),
                    scope_mre_ree_pages=x["projects"].get(i, {}).get("coincident", []),
                )
                for x in archives
            ]
            restricted_urls = [k for k in urls if routes[k]["status"] != "FETCHED"]
            branch[i] = dict(
                aliases=bindings[i]["names"],
                tenements=bindings[i]["tenements"],
                routes=urls,
                restrictions={u: routes[u]["status"] for u in restricted_urls},
                evidence=evidence,
            )
        item["by_project"] = branch
        if archives:
            x = archives[0]
            item.update(
                sha256=x["sha256"],
                receipt_sha256=x["receipt_sha256"],
                url=x["url"],
                document_url=x["url"],
                pages=x["pages"],
                temporal_decision=x["temporal_decision"],
                result="READ_NAMED_ISSUER_COPY" if req["named"] else "READ_CROSS_PROJECT_CHECK",
            )
            item["scope_result"] = (
                "NAMED_NOT_A_SELECTED_RESOURCE_STATEMENT"
                if any(d["project_pages"] for a in branch.values() for d in a["evidence"])
                else "NO_TARGET_NAME_OR_TENEMENT_IN_BODY"
            )
        else:
            item.update(
                result="ACCESS_BLOCK",
                reason="ASX 原始公告連結觸發條款確認，依主機限制停止。已查公開替代索引與已存原件，未取得同公告 PDF。推導網址 404 不證明未揭露。",
                sha256=None,
                receipt_sha256=None,
                url=url,
                document_url=None,
            )
        results.append(item)
    save("leads", results)
    print("references", len(results), Counter(r["result"] for r in results))


if __name__ == "__main__":
    close_leads()
    with using_pdf_parse_cache(W / "views"):
        recheck()
