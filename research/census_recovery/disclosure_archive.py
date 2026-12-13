"""Compare all exchange lead titles with registered issuer originals and same-SHA archives."""

from disclosure_review import *
from au_ree_v3.census_applicability import explicit_absence_quotes
from au_ree_v3.source_inventory import verify_source_edition, CheckedSourceBody
from au_ree_v3.issuer_publication import parse_recent_index


def inherited():
    pin = (D / "discovery.sha").read_text().strip()
    while pin:
        log = json.loads(oldstores[0].read(pin))
        pin = log.get("previous")
        yield from log["editions"]
    for k in ("corporate/editions", "search/editions", "search/supplement/editions"):
        yield from ev["sources"][k]


def documentary_bindings():
    root = Path("config/research_profiles")
    names = read(root / "project_scope_aliases_v1.json")["entries"]
    grants = read(root / "project_tenement_anchors_v1.json")["entries"]
    owners = read(root / "project_holders_v4.json")
    current = read(root / "issuer_current_bindings_v7.json")["cases"]
    for i in P:
        b = bindings[i]
        b["documented_names"] = [x for x in names if x["project_id"] == i]
        b["documented_titles"] = [x for x in grants if i == x["project_id"]]
        b["publisher_matches"] = []
        b["prior_issuer_paths"] = []
        for r in current:
            if r["project_id"] == i:
                b["prior_issuer_paths"].append(
                    {
                        k: r.get(k)
                        for k in (
                            "code",
                            "capture_sha256",
                            "index_lookup_reason",
                            "operator_lookup_reason",
                        )
                    }
                )
        b["holder_references"] = {
            k: [x for x in v if isinstance(x, dict) and x.get("project_id") == i]
            for k, v in owners.items()
            if isinstance(v, list)
        }
        for ticker in b["tickers"]:
            r = routes[index_url(ticker)]
            if r.get("sha256"):
                data = json.loads(C.read(r["sha256"]))["data"]
                b["publisher_matches"].append(
                    dict(
                        sha256=r["sha256"],
                        code=data["symbol"],
                        name=data["displayName"],
                        historical_name=b["issuer"],
                    )
                )
    save("identity_history", bindings)


def archive_project_evidence(i, h, source_key, reader, pages):
    props = bindings[i]
    company = re.compile(
        r"\b(?:formerly|changed (?:its )?name|formerly known as|prior name|previously known|acqui(?:red|sition)|renamed|merged)\b",
        re.I,
    )
    aliases = [n for n, body in enumerate(pages, 1) if pat[i].search(body)]
    formal = [
        n
        for n, body in enumerate(pages, 1)
        if re.search(r"\b(?:MRE|JORC|mineral resource|measured|indicated|inferred)\b", body, re.I)
    ]
    metals = [
        n
        for n, body in enumerate(pages, 1)
        if re.search(r"\b(?:TREO|REO|HREE|REEs?|rare.earths?|NdPr)\b", body, re.I)
    ]
    exact = [
        {"page": p, "tenement": t}
        for t in props["tenements"] + [x["name"] for x in props["documented_titles"]]
        for p, text in enumerate(pages, 1)
        if re.search(
            r"(?<![A-Z0-9])" + re.escape(t.strip()).replace("\\ ", r"\s*") + r"(?![A-Z0-9])",
            text,
            re.I,
        )
    ]
    historical = [
        dict(page=n, quote=" ".join(line.split())[:210])
        for n, text in enumerate(pages, 1)
        for line in text.splitlines()
        if company.search(line) and (pat[i].search(line) or normal(props["issuer"] or "")[:8] in normal(line))
    ]
    negatives = [
        dict(page=n, scope=name, quote=q)
        for n, text in enumerate(pages, 1)
        for name, q in explicit_absence_quotes(text, index_scope_aliases(reg[i]))
    ]
    witness = (
        next(
            discover_named_project_witnesses(reader.document(h), source_key, reg[i]),
            None,
        )
        if pages
        else None
    )
    return dict(
        named=aliases,
        reported_scope=witness,
        statement_pages=formal,
        ree_pages=metals,
        coincident=sorted(set(aliases) & set(formal) & set(metals)),
        title_anchors=exact,
        history=historical,
        explicit_absence=negatives,
    )


def read_archive():
    oldmeta = list(inherited())
    checked = []
    seen = set()
    title_map = {x["ref"]: normal(x["title"]) for x in leads}
    title_routes = {}
    direct = read(S / "candidates.json")
    for u, group in direct.items():
        for hit in group:
            if hit["ref"] and hit["role"] == "pdf":
                title_routes[u] = hit["ref"]
    for r in routes.values():
        if r["status"] == "PUBLIC_CAPTURED" and r["refs"]:
            title_routes[r["url"]] = r["refs"][0]
    extra = defaultdict(list)
    for x in oldmeta + editions:
        h = x["sha256"]
        scope = set(x["project_ids"]) & P.keys()
        if x.get("kind") != "pdf" or not scope:
            continue
        if h in seen and x["url"] not in title_routes:
            continue
        store = held(h) if not C.path(h).exists() else C
        if store is None:
            continue
        if not store.path(x["receipt_sha256"]).exists():
            store = next(
                (s for s in oldstores + [C] if s.path(h).exists() and s.path(x["receipt_sha256"]).exists()),
                None,
            )
        if store is None:
            continue
        temporal = verify_source_edition(x, CheckedSourceBody(store, h, store.read(h)), cutoff, ZONE)
        record = dict(
            sha256=h,
            url=x["url"],
            receipt_sha256=x["receipt_sha256"],
            temporal_decision=temporal,
            projects={},
            refs=[],
        )
        if x["url"] in title_routes:
            record["refs"].append(dict(ref=title_routes[x["url"]], method="indexed_link"))
        reader = CensusSourceSurvey([x], store.root, research_timezone=ZONE)
        pages = reader.pages(h)
        seen.add(h)
        record["pages"] = len(pages)
        title = normal(" ".join(pages[:1]))
        for lead in leads:
            if not set(lead["project_ids"]) & scope:
                continue
            if title_map[lead["ref"]] in title:
                record["refs"].append(
                    dict(
                        ref=lead["ref"],
                        method="literal_cover_readback",
                        page=1,
                        quote=" ".join(pages[0].split())[:230],
                    )
                )
        for i in scope:
            evidence = archive_project_evidence(i, h, x["source_key"], reader, pages)
            record["projects"][i] = evidence
            witness = evidence["reported_scope"]
            if (
                h not in old[i]["eligible_sha256"]
                and witness
                and temporal.get("status") == "ELIGIBLE"
                and x not in editions
            ):
                extra[h].append(x)
        reader.document.cache_clear()
        checked.append(record)
        if len(checked) % 25 == 0:
            print(
                "readback",
                len(checked),
                "titles",
                sum(bool(a["refs"]) for a in checked),
                "new scopes",
                len(extra),
                flush=True,
            )
    z.save(S / "archive.json.gz", checked)
    save("additional_archive", extra)


if __name__ == "__main__":
    documentary_bindings()
    with using_pdf_parse_cache(W / "views"):
        read_archive()
