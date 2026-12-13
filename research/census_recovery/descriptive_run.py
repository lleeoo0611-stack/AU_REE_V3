"""Single read per PDF, all applicable registered projects and purposes."""

import resource, time
from collections import Counter
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from descriptive_evidence import *

HINTS = {
    k: re.compile(r"\b(?:" + v + r")\b", re.I)
    for k, v in {
        "deposit_type": "hosted|placer|heavy mineral sands?|carbonatite|ionic clay|alluvial|deposit type",
        "development_stage": "operating|production|commenced|completed|drill(?:ing|ed)|MRE|estimated|assay results|scoping study",
        "latest_study": "pre[- ]feasibility|scoping study|feasibility study|PFS|BFS|DFS",
        "tenements": r"(?:EL|RL|ML|EPM|MIN|MPL|MDL|ELA|E)\s*\d{1,5}(?:\s*/\s*\d{1,6})?",
        "issuer_website": r"www\.|https?://|website|investor hub",
        "listing": "unlisted|listed|ASX|LSE|private company|public company",
        "latest_announcement": r"announcement|release|public announcement|market release|report|ASX",
    }.items()
}
NEED = {
    "deposit_type": "缺本案正面賦存敘述及適用的核准分類，不能採鄰案、探勘假說或比較材料。",
    "development_stage": "未取得可定位於本案的已發生活動或里程碑及日期；不能將規劃、他案或僅提及研究當作完成。",
    "latest_study": "未取得明確完成的同範圍研究與日期。MRE、研究進度或預告不證明已完成可研。",
    "tenements": "未核實同名句或專屬表所列權號；排除地圖碎字、他案權號及單位。",
    "listing": "缺法定主體及同案上市或未上市直接證據，不依 Pty、發行平台或鄰頁推定。",
    "latest_announcement": "未核實原件公告日期及點名同案證據，不能以權期、研究日期或抓取日代替。",
    "issuer_website": "缺發行人原件、名稱及官網網域的對應。其他法人或檔案寄存主機不作官網。",
}


def collect(h, i, edition, pages, reader, *, requested=None):
    fields = FIELD[i] if requested is None else requested
    clock = proof_day(edition["temporal_decision"])
    d = verified_source_date(pages)
    revision = revised_scope(i, h)
    if revision:
        d = dict(revision["publication"]["release"], day=revision["publication"]["day_taipei"])
    hs = names(i)

    def capture(f, value, a, role, note, **metadata):
        if f not in fields or not z.survey.witness(h, a["page"], a["quote"]):
            return
        bound = clock["published_at"] or clock["published_at_upper_bound"]
        if metadata.get("publication_date", bound) > bound or metadata.get("completed", "") > bound:
            return
        if not all(z.survey.witness(h, row["page"], row["quote"]) for row in metadata.get("column_fragments", ())):
            return
        if not value:
            priority = "supplement"
        else:
            priority = "primary"
        item = dict(
            field=f,
            role=role,
            rule_id=FIELD_RULES.get(f, "R-BIND-DESCRIPTIVE"),
            sha256=h,
            **a,
            **clock,
            value=value,
            candidate_value=value,
            clause={"value": value} if value else {},
            note=note,
            metadata=metadata,
            source_date=d,
            receipt=edition["receipt_sha256"],
            url=edition.get("final_url") or edition["url"],
        )
        reader[priority][i, f].append(item)

    def extra(f, a, role, note):
        capture(f, None, a, role, note)

    if "issuer_website" in fields:
        domain_proof(i, h, capture)
    if "development_stage" in fields and pages:
        mineral_milestone(i, h, pages[0], capture)
        actual_activity(i, h, pages[0], capture)
    if "deposit_type" in fields and pages and i in edition["project_ids"]:
        prospect_descriptions(i, pages, capture)
    for p, body in enumerate(pages, 1):
        raw = body.splitlines()
        lines = [clean(l) for l in raw]
        page_text = clean(body)
        if "tenements" in fields and "tenement" in page_text.lower():
            project_schedule(i, p, body, capture, edition.get("issuer_listing", {}).get(i))
        scoped = hs.search(page_text)
        for f in fields:
            if not HINTS[f].search(page_text):
                continue
            tbl = reader["coverage"][i, f][h]
            tbl["role_pages"].append(p)
            if scoped:
                tbl["name_and_role_pages"].append(p)
                if "sample" not in tbl:
                    row = next(
                        ((j, s) for j, s in enumerate(lines, 1) if HINTS[f].search(s) and hs.search(s)), None
                    )
                    if row:
                        tbl["sample"] = evidence(p, row[0], row[1][:320])
                        if f == "latest_study":
                            related = clean(" ".join(lines[row[0] - 1 : row[0] + 4]))
                            veto = re.search(
                                r"\bno sampling for [^.;]{0,35}(?:rare earths?|REE) (?:has|had) been conducted\.",
                                related,
                                re.I,
                            )
                            if veto and re.search("completed a feasibility study", related, re.I):
                                tbl["different_commodity"] = evidence(p, f"{row[0]} onward", related[: veto.end()])
        if not scoped:
            continue
        page = issuer_office(i, p, lines, capture) if fields & {"listing", "latest_study"} else None
        if "listing" in fields:
            exchange_line(i, p, lines, capture)
        if "latest_study" in fields and HINTS["latest_study"].search(page_text):
            studies(i, p, raw, lines, page, capture)
        if "development_stage" in fields:
            activity(i, p, lines, capture)
        if "tenements" in fields and HINTS["tenements"].search(page_text):
            title_codes(i, p, raw, lines, capture)
        if "deposit_type" in fields and HINTS["deposit_type"].search(page_text):
            geology(i, p, lines, capture, extra)
        if "latest_announcement" in fields:
            latest_announcement(i, h, p, lines, capture, clock)


def selection(i, f, options):
    if not options:
        return None, ""
    if f == "tenements":
        # Where every eligible row has an issuer listing, rank by its explicit publication day.
        # Keep capture dates and the Temporal Gate intact, and let the existing selector reject ties.
        if all(t["metadata"].get("issuer_index") for t in options):
            last = max(t["metadata"]["issuer_index"]["day"] for t in options)
            options = [t for t in options if t["metadata"]["issuer_index"]["day"] == last]
        item = latest_title_list(options, PROJECTS[i])
        if not item:
            return None, "TITLE_LIST_CONFLICT"
        item["value"] = item["candidate_value"]
        item["metadata"]["originals"] = item["clause"]["title_witnesses"]
        return item, ""
    if f == "latest_study":
        most = max(a["metadata"].get("completed", "") for a in options)
        options = [a for a in options if a["metadata"].get("completed", "") == most]
    if f == "development_stage" and any(a["role"] == "DIRECT_OPERATING_ASSERTION" for a in options):
        options = [a for a in options if a["role"] == "DIRECT_OPERATING_ASSERTION"]
    if f == "development_stage":
        latest = max(
            q["metadata"].get("publication_date") or q["metadata"].get("event_date") or q["publication_sort_day"]
            for q in options
        )
        options = [
            q
            for q in options
            if (
                q["metadata"].get("publication_date")
                or q["metadata"].get("event_date")
                or q["publication_sort_day"]
            )
            == latest
        ]
    return newest_binding(options)


def as_entry(i, f, item):
    role = item["role"]
    raw = dict(sha256=item["sha256"], final_url=item["url"], receipt_sha256=item["receipt"])
    proof = source_anchor(
        raw,
        page=item["page"],
        locator=item["locator"],
        quote=item["quote"],
        published_at=item["published_at"] or "",
        published_at_upper_bound=item["published_at_upper_bound"],
        temporal_decision_id=item["temporal_decision_id"],
        temporal_check=item["temporal_check"],
        capture_sha256=item["receipt"],
        subject_project=i,
        rule=item["rule_id"],
        role=role,
        source_date=item["source_date"],
        purpose="CENSUS_DISPLAY_ONLY",
        **item["metadata"],
    )
    origin = {"issuer_website": "ORIGINAL_ISSUER_REFERENCE", "tenements": "ORIGINAL_TENEMENT_REFERENCE"}.get(
        f, "SOURCE_EVIDENCE"
    )
    statement = (
        item["metadata"].get("completed")
        or item["metadata"].get("event_date")
        or item["metadata"].get("publication_date")
        or item["published_at"]
        or ""
    )
    return entry(item["value"], origin, proof, scope=z.pr[i]["name"], statement_date=statement, basis=item["note"])


def run():
    start = time.monotonic()
    reader = {"coverage": defaultdict(dict), "primary": defaultdict(list), "supplement": defaultdict(list)}
    counts = {}
    for h, i, ed in publication(z.editions):
        pages = z.survey.pages(h)
        counts[h] = len(pages)
        for f in FIELD[i]:
            reader["coverage"][i, f][h] = dict(
                pages=len(pages),
                receipt=ed["receipt_sha256"],
                url=ed["url"],
                temporal_decision=ed["temporal_decision"]["decision_id"],
                role_pages=[],
                name_and_role_pages=[],
            )
        collect(h, i, ed, pages, reader)
    historical = historical_studies()
    for i, items in issuer_news().items():
        reader["primary"][i, "latest_announcement"].extend(items)
    prior = z.read(ROOT / "witnesses.json.gz")
    quoted = {(q["project_id"], q["column_id"]): q for q in prior["records"]}
    rows = []
    gains = []
    supp = []
    for i, f in KEYS:
        key = dict(project_id=i, column_id=f)
        checks = reader["coverage"][i, f]
        prior_check = quoted.get((i, f), {})
        options = reader["primary"][i, f]
        extras = reader["supplement"][i, f]
        item, conflict = selection(i, f, options)
        evidence = dict(
            registered_pdfs=checks,
            scope_aliases=names(i).pattern,
            method="CensusSourceSurvey; typed attribute/role; project; publication_bound; newest binding",
            prior_quote=prior_check.get("prior"),
            prior_read=prior_check.get("read_result"),
            rule=FIELD_RULES.get(f, "R-BIND-DESCRIPTIVE"),
            observed_candidates=len(options),
            conflict=conflict,
        )
        if f == "latest_announcement":
            evidence["comparable_dated_news"] = [(v["sha256"], v["published_at"], v["locator"]) for v in options]
            evidence["registered_pages"] = sorted(
                set(
                    ed["sha256"]
                    for ed in z.read(ROOT / "editions.json")
                    if ed["kind"] == "html" and i in ed["project_ids"]
                )
            )
        if i in historical and f == "development_stage":
            evidence["historical_only"] = historical[i]
        if extras:
            evidence["original_clauses"] = [
                dict(quote=a["quote"], sha256=a["sha256"], page=a["page"], locator=a["locator"], role=a["role"])
                for a in extras
            ]
            for a in extras:
                supp.append(dict(**key, note=a["note"], evidence=as_entry(i, f, a)["evidence"]))
        if item:
            value = as_entry(i, f, item)
            gains.append(dict(**key, entry=value, note=item["note"]))
            evidence["selected"] = value["evidence"]
            category = None
            reason = item["role"]
            action = "僅限展示，保留原件當時的範圍和角色。"
            print(z.pr[i]["name"][:18], f, item["sha256"][:8], item["page"], item["value"], flush=True)
        else:
            n = sum(len(q["name_and_role_pages"]) for q in checks.values())
            reason = f"回讀 {len(checks)} 份同案文件，{n} 頁同時含案名與欄義線索。" + NEED[f]
            category = "DATA_GAP"
            prior_row = prior_check.get("prior", {})
            if prior_row.get("binding_detail") == "VOCABULARY_UNMATCHED" and f == "deposit_type":
                category = "RULE_LIMIT"
                reason += " 原有賦存詞命中未能通過 F-6／F-19 的受控欄義與正面陳述檢查。"
            if f == "tenements" and "ocr" in prior_row.get("read_method", []) and n:
                category = "ENGINEERING"
                reason += " 原有 OCR 線索仍需明確權號字形及同案版面對應。"
            if (
                f == "latest_study"
                and n
                and any(
                    re.search(
                        r"\b(?:published|completed|announced|released)\b",
                        x.get("sample", {}).get("quote", ""),
                        re.I,
                    )
                    for x in checks.values()
                )
            ):
                if any(q.get("different_commodity") for q in checks.values()):
                    reason += " 所引歷史可研明示未做稀土取樣，排除該項他礦種研究。"
                else:
                    category = "ENGINEERING"
                    reason += " 尚需解開研究範圍、歧義或發行人的綁定。"
            if extras:
                category = "RULE_LIMIT"
                reason += extras[0]["note"]
            if conflict:
                category = "RULE_LIMIT"
                reason += conflict
                evidence["conflicting_candidates"] = options
            if not checks or any(not x["pages"] for x in checks.values()):
                category = "ENGINEERING"
                reason += "來源或全文尚待恢復。"
            action = NEED[f]
        rows.append(dict(**key, evidence=evidence, reason=reason, next=action, category=category))
    metrics = dict(
        issuer_documents=len(z.read(ROOT / "editions.json")),
        issuer_sha=len({t["sha256"] for t in z.read(ROOT / "editions.json")}),
        status=Counter(x["category"] or "GAIN" for x in rows),
        pdfs=len(counts),
        pages=sum(counts.values()),
        pdf_bytes=sum(z.store.path(h).stat().st_size for h in counts),
        projects=len(FIELD),
        keys=len(KEYS),
        gains=Counter(x["column_id"] for x in gains),
        prior=Counter(x["read_result"] for x in prior["records"]),
        ocr=prior["ocr"],
        supplements=len(supp),
        elapsed=round(time.monotonic() - start, 3),
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    print(metrics, flush=True)
    for name, data in [("metrics", metrics), ("gains", gains), ("supplements", supp), ("dispositions", rows)]:
        z.save(ROOT / (name + ".json"), data)


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        z.survey = CensusSourceSurvey(z.editions, z.store.root)
        run()
