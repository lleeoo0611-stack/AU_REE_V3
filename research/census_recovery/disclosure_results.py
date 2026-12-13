"""Reconcile resource prerequisites and their individual dependent keys with reviewed originals."""

from disclosure_positions import *
from disclosure_followthrough import year_report
from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_recalculation import recalculate
import time
from collections import Counter, defaultdict


def condition(f):
    if f.startswith("el_"):
        return f"{f[3:]} 缺同版聲明中該氧化物的表頭、單位與原礦分母"
    if f.startswith(("mi_", "inf_")):
        lane = "Measured + Indicated" if f.startswith("mi_") else "Inferred"
        return (
            lane
            + " "
            + {
                "ore_mt": "缺分類噸位",
                "treo_grade": "缺分類 TREO 品位與化學定義",
                "treo_kt": "缺原報含量或同分類噸位與品位，不能重算",
            }[f.split("_", 1)[1]]
        )
    return dict(
        mre_scope="缺可定位到同案礦床或分區的原報資源聲明",
        mre_status="缺同案已估算 REE 資源的確認文字",
        mre_date="缺可附日期的同版估算聲明，公告日期不能單獨代表一筆估算",
        mre_cutoff="缺與本案估算同表或明確相連的截值及物種",
        ndpr="缺同一資源範圍的 Nd、Pr 氧化物",
        magnet_reo="缺同版四種磁材氧化物量或直接揭露",
        hree_dytb="缺同一估算的 Dy、Tb 基準及含量",
        elements_reported="無已定位資源氧化物清單，不能填 0",
    )[f]


def read_case_documents(i, fields, scoped, verified, checks, positions):
    extra = []
    listed = []
    seen = []
    independent = []
    hist = Counter()
    issue = []
    hits = []
    options = defaultdict(list)
    for h, e in scoped.items():
        d = verified[h]
        hcase = d["projects"][i]
        doc = hcase["documents"][0]
        words = positions.get(i, {}).get(h, [])
        hist.update(t["why"] for t in words)
        for a in words:
            if a["why"] in ("EXTRA_OCR_REQUIRES_REVIEW", "OCR_UNREADABLE") or a.get("positioned", {}).get(
                "status"
            ) in ("OCR_UNREADABLE", "LABEL_NOT_SAFELY_BOUND"):
                issue.append([h, a["page"], a["why"]])
        strict = (
            h in P[i]["cells"]["mre_scope"].get("reviewed_sha256", [])
            or h in old[i]["new_qualified_shas"]
            or i in checks.get(h, {}).get("witnesses", {})
            or bool(hcase["witness"])
            or P[i]["cells"]["mre_scope"]["status"] == "NEEDS_VERIFICATION"
            and h in old[i]["eligible_sha256"]
        )
        if not doc["pages"]:
            issue.append([h, None, "UNREADABLE_FILE"])
        was_reviewed = bool(doc["pages"]) and not any(q[0] == h for q in issue)
        if strict and was_reviewed:
            listed.append(h)
        if not strict and was_reviewed:
            extra.append(h)
        seen.append(
            dict(
                sha256=h,
                receipt_sha256=hcase["receipt_sha256"],
                url=hcase["url"],
                temporal_decision=hcase["temporal_decision_id"],
                pages=d["pages"],
                reviewed=was_reviewed,
                short_name_route_only=not strict,
                aliases=hcase["aliases"],
                ree_pages=hcase["ree_mentions"],
                table_pages=doc["table_pages"],
                raw_ocr_pages=doc["image_pages"],
                ambiguous=words,
                excluded={t["role"]: t for t in hcase["excluded"]},
                native_rows=hcase["native_rows"],
                temporal_status=e["temporal_decision"]["status"],
            )
        )
        for a in hcase["candidates"]:
            hits.append(a)
            if (
                strict
                and "mre_status" in fields
                and REE.search(a["context_quote"])
                and pat[i].search(a["context_quote"])
            ):
                options["mre_status"].append(a["entry"])
        if not independent:
            independent = next(
                (
                    [
                        dict(
                            sha256=h,
                            page=t["page"],
                            locator=t["locator"],
                            quote=t["quote"],
                            role=t["role"],
                        )
                    ]
                    for t in hcase["ambiguous"] + hcase["excluded"]
                ),
                [],
            )
    return extra, listed, seen, independent, hist, issue, hits, options


def per_field_status(i, fields, gains, project, category, scoped, independent):
    report = project["estimate_tables"]
    hist = project["mentions"]
    extra = project["short_name_review_only"]
    issue = project["verification_gaps"]
    blocked = project["blocked"]
    fingerprint = project["record_sha256"]
    new = project["eligible_additions"]
    statuses = []
    for f in fields:
        added = any(x["column_id"] == f for x in gains)
        potentials = [r for r in report["tables"] if f in r["potential_fields"]]
        fail = Counter(r["blocking_reason"] for r in potentials)
        why = condition(f)
        base = f"{P[i]['name']}，覆核 {len(scoped)} 份 PDF，{len(report['tables'])} 個表格區塊中 {len(potentials)} 個有相關欄位。"
        if issue:
            base += "仍有缺少可讀證據的版面。"
        elif blocked:
            base += "點名公告未獲同版公開副本，交易所要求條款確認。"
        elif category == "ACCESS_BLOCK":
            base += "發行人索引未成功讀取，其他已查來源無合格估算。"
        elif hist["CONTINGENT_MILESTONE"]:
            base += "未來股份條件不能證明估算已完成。"
        elif hist["NON_REE_QUANTITY"]:
            base += "其他商品的估算不得轉作稀土估算。"
        elif hist["VERIFY_TIMELINE_LAYOUT"]:
            base += "圖內案名與資源聲明在不同欄。"
        statuses.append(
            dict(
                project_id=i,
                column_id=f,
                category=None if added else category,
                reason="原件重查通過" if added else base + why + "。",
                next="保留原件"
                if added
                else "補取列明的公開副本或發行人原報，再核對同版聲明與欄位"
                if category == "ACCESS_BLOCK"
                else "取得可定位的原始版面並重新驗讀"
                if issue
                else "追蹤本案正式估算與同版技術附表",
                evidence=dict(
                    record_sha256=fingerprint,
                    source_sha256=sorted(scoped),
                    alias_only=extra,
                    reviewed_additions=new,
                    refs=project["index_refs"],
                    blocked_refs=blocked,
                    gate="REE_STATEMENT_AND_SCOPE",
                    required=why,
                    table_fields=len(potentials),
                    reject=fail,
                    documented_reasons=hist,
                    issues=issue,
                    sample=independent,
                    methods=[
                        "CensusSourceSurvey",
                        "assess_mre",
                        "BlankPageOCR",
                        "resource_tables",
                        "select_table",
                    ],
                    purpose="DISPLAY_ONLY",
                ),
            )
        )
    return statuses


def project_history(i, archives):
    cases = defaultdict(list)
    for row in archives:
        if i not in row["projects"]:
            continue
        if row["projects"][i]["named"]:
            cases["named"].append(row["sha256"])
        if row["projects"][i]["title_anchors"]:
            cases["title_anchors"].append(row["sha256"])
        if row["projects"][i]["history"]:
            cases["history"].append(row["sha256"])
        if row["projects"][i]["explicit_absence"]:
            cases["explicit_absence"].append(row["sha256"])
    return cases


def case_result(
    i,
    fields,
    editions,
    verified,
    clocks,
    ledger,
    checks,
    positions,
    archives,
    secondary,
):
    scoped = {h: e for h, e in editions.items() if h in verified and i in verified[h]["projects"]}
    keys = [x for x in ledger if i in x["project_ids"]]
    blocked = [x["ref"] for x in keys if x["named"] and x["result"] == "ACCESS_BLOCK"]
    links = [r for r in routes.values() if i in r["projects"]]
    obstacles = [
        r["url"] for r in links if r["role"] == "issuer" and r["status"] not in ("FETCHED", "PUBLIC_CAPTURED")
    ]
    inv = {h: verified[h]["native"] + verified[h]["prior_ocr_tables"] for h in scoped}
    report, selected, clock = select_table(P[i], reg[i], scoped, inv, clocks, cutoff, fields)
    extra, listed, seen, independent, hist, issue, hits, options = read_case_documents(
        i, fields, scoped, verified, checks, positions
    )
    if selected and selected["method"] == "native" and selected["sha256"] in listed:
        for f, a in table_options(selected, clock, scoped[selected["sha256"]], fields, None):
            options[f].append(a["entry"])
    gains = []
    for f, items in options.items():
        if len({(v["value"], v.get("scope", "")) for v in items}) != 1:
            issue.append([None, None, "CONFLICTING_SAME_PURPOSE_STATEMENTS"])
            continue
        a = items[0]
        gains.append(
            dict(
                project_id=i,
                column_id=f,
                entry=a,
                note="由既有同範圍資源條款重新核對，限展示用途",
            )
        )
    new = (
        sorted(
            {h for h in listed if h in old[i]["new_qualified_shas"] or i in checks.get(h, {}).get("witnesses", {})}
            - set(P[i]["cells"]["mre_scope"].get("reviewed_sha256", []))
        )
        if P[i]["cells"]["mre_scope"]["status"] == "NO_MRE_IN_REVIEWED_SOURCES"
        else []
    )
    cases = project_history(i, archives)
    fresh = sorted(set(old[i]["new_qualified_shas"]) & set(listed))
    before = P[i]["cells"]["mre_scope"]["status"]
    category = (
        "ENGINEERING"
        if issue
        else "ACCESS_BLOCK"
        if blocked or (obstacles and not extra and not fresh)
        else "DATA_GAP"
    )
    project = dict(
        project_id=i,
        name=P[i]["name"],
        previous_scope=before,
        documentation=seen,
        registered_for_review=listed,
        short_name_review_only=extra,
        eligible_additions=new,
        previously_acquired_rechecked=fresh,
        project_history=cases,
        archive_checks=[h for h, t in secondary.items() if i in t["project_readings"]],
        blocked=blocked,
        restrictions=obstacles,
        verification_gaps=issue,
        index_refs=[r["ref"] for r in keys],
        routes=[r["url"] for r in links],
        annual_reports=[r["url"] for r in links if year_report(r)],
        estimate_tables=report,
        mentions=hist,
        uppers=hits,
    )
    fingerprint = sha256(json.dumps(project, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    project["record_sha256"] = fingerprint
    statuses = per_field_status(i, fields, gains, project, category, scoped, independent)
    return project, statuses, gains, new


def summary_metrics(
    verified,
    archives,
    allrows,
    adds,
    pending,
    ledger,
    results,
    reviewed,
    checks,
    secondary,
    start,
    positions,
):
    scanned = {h: v["pages"] for h, v in verified.items()}
    scanned.update({s["sha256"]: s["pages"] for s in archives})
    readings = {p.name: read(p) for p in S.glob("*scan*.json")}
    newh = {e["sha256"] for e in editions if held(e["sha256"]) is None}
    metrics = dict(
        cutoff=cutoff,
        case_count=len(P),
        keys=len(allrows),
        new_values=len(adds),
        by_cause=Counter(r["category"] for r in allrows),
        pending=pending,
        lead_statuses=Counter(r["result"] for r in ledger),
        routes=Counter(r["status"] for r in routes.values()),
        unique_capture_sha256=len({e["sha256"] for e in editions}),
        new_capture_sha256=len(newh),
        rechecked_r342_pdf=len({h for i in P for h in old[i]["eligible_sha256"] if h in verified}),
        all_checked_pdf=len(scanned),
        native_pages=sum(scanned.values()),
        table_and_ocr_pdf=len(verified),
        table_and_ocr_pages=sum(d["pages"] for d in verified.values()),
        ocr_pages=sum(d["ocr_records"] for d in verified.values()),
        ocr_reused=sum(d["ocr_reused"] for d in verified.values()),
        native_tables=sum(len(d["native"]) for d in verified.values()),
        original_qualified_projects=sum(
            bool(v["previously_acquired_rechecked"])
            for v in results.values()
            if v["previous_scope"] == "NO_MRE_IN_REVIEWED_SOURCES"
        ),
        reviews_extended=sum(bool(v) for v in reviewed.values()),
        reviews_added=sum(len(v) for v in reviewed.values()),
        strictly_scoped_pdf=len({h for r in results.values() for h in r["registered_for_review"]}),
        alias_review_only_pdf=len({h for r in results.values() for h in r["short_name_review_only"]}),
        witness_checks=Counter(q["status"] for q in checks.values()),
        distinct_archive_rechecks=len(secondary),
        runtime=readings,
        summary_seconds=time.monotonic() - start,
        rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        position_retries=Counter(r["why"] for p in positions.values() for arr in p.values() for r in arr),
    )
    metrics["verified_body_check"] = sum(1 for d in archives if d["temporal_decision"].get("decision_id"))
    metrics["reviews_preexisting"] = sum(
        len(set(old[i]["new_qualified_shas"]) & set(hs)) for i, hs in reviewed.items()
    )
    metrics["resolved_by_public_copy"] = sum(
        bool(r.get("sha256")) for r in ledger if r.get("url_hint") != r.get("document_url")
    )
    metrics["checked_by_scope"] = Counter(r["previous_scope"] for r in results.values())
    metrics["total_review_files"] = len(verified)
    metrics["term_blocked_host"] = restricted
    metrics["timing_note"] = (
        "Receipt durations are per reader process and overlap. Counts by SHA and page are deduplicated."
    )
    return metrics


def result():
    start = time.monotonic()
    scoped, missing, extras = candidates(True)
    if missing:
        raise RuntimeError(missing)
    checks = {r["sha256"]: r for r in read(S / "registration.json")["catalogue_checks"]}
    verified = {d["sha256"]: d for d in (z.read(f) for f in (S / "verified").glob("*.json.gz"))}
    pending = sorted(
        (i, h)
        for i, group in scoped.items()
        for h in group
        if h not in verified or i not in verified[h]["projects"]
    )
    save("remaining", pending)
    with using_pdf_parse_cache(W / "views"):
        process()
    positions = z.read(S / "positioned.json.gz")
    ledger = read(S / "leads.json")
    archives = z.read(S / "archive.json.gz")
    secondary = z.read(S / "alternate_originals.json.gz")
    clocks = {
        e.get("display_temporal_key", e["receipt_sha256"]): TemporalDecision(**e["temporal_decision"])
        for group in scoped.values()
        for e in group.values()
    }
    results = {}
    allrows = []
    adds = []
    reviewed = {}
    for i in sorted(P):
        fields = [f for pid, f in z.keys("disclosure") if pid == i]
        case, rows, gains, new = case_result(
            i,
            fields,
            scoped[i],
            verified,
            clocks,
            ledger,
            checks,
            positions,
            archives,
            secondary,
        )
        results[i] = case
        allrows.extend(rows)
        adds.extend(gains)
        if case["previous_scope"] == "NO_MRE_IN_REVIEWED_SOURCES":
            reviewed[i] = new
        if any(k == i for k, h in pending):
            for r in rows:
                r.update(
                    category="ENGINEERING",
                    reason="新原件完成全文核對，尚在執行掃描頁與表格逐頁回查。",
                    next="等待該案所有新增原件完成重查。",
                )
        if new:
            print("additional reviewed", i, len(new), rootname(i))
    save("scoped", scoped)
    save("reviewed", reviewed)
    z.save(S / "case_review.json.gz", results)
    save("gains", adds)
    save("dispositions", allrows)
    save("na", [])
    metrics = summary_metrics(
        verified,
        archives,
        allrows,
        adds,
        pending,
        ledger,
        results,
        reviewed,
        checks,
        secondary,
        start,
        positions,
    )
    save("metrics", metrics)
    print(
        "pending",
        len(pending),
        "outcomes",
        metrics["by_cause"],
        "new",
        len(adds),
        "reviewed",
        metrics["reviews_added"],
    )


if __name__ == "__main__":
    with using_pdf_parse_cache(W / "views"):
        result()
