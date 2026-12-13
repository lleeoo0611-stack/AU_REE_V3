"""Record keyed exceptions, captured alternatives and individual dependencies for display."""

from oxide_recovery import *
from oxide_distribution import spans, single
from au_ree_v3.census_recalculation import GROUPS
from au_ree_v3.census_binding_resources import OXIDE_GROUPS
from au_ree_v3.resource_table_binding import column_spans_overlap, original_line_span
from au_ree_v3.normalization import reported_interval
from hashlib import sha256
from pathlib import Path
import pymupdf


def subdomains(h, page, entry):
    lines = z.survey.pages(h)[page - 1].splitlines()
    captions = [
        (k, t.strip())
        for k, t in enumerate(lines, 1)
        if re.match(r"\s*Table\s+\d+:.*MRE.*within the .* domain", t, re.I)
    ]
    link = single(
        original_line_span(lines, k, page)
        for k, t in enumerate(lines, 1)
        if re.search("domain.*exclusive of", t, re.I)
    )
    if len(captions) < 2 or not link:
        return []
    records = []
    for (n, t), stop in zip(captions, [i for i, v in captions[1:]] + [len(lines) + 1]):
        a = single(k for k in range(n, stop) if re.search(r"\bTONNES\b.*TREO.*HREO", lines[k - 1]))
        b = single(k for k in range(n, stop) if re.match(r"^\s*TOTAL\s+\d", lines[k - 1]))
        if not a or not b:
            return []
        header = spans(lines, page, a)
        row = spans(lines, page, b)
        unit = spans(lines, page, a + 2)
        chem = {}
        for label in header:
            if label.text not in TOTAL_REO_15:
                continue
            val = single(v for v in row if column_spans_overlap(label, v))
            q = single(v for v in unit if column_spans_overlap(label, v) and v.text == "(ppm)")
            if not val or not q:
                continue
            chem["el_" + label.text.lower()] = dict(header=label.to_dict(), unit=q.to_dict(), value=val.to_dict())
        if not chem:
            return []
        records.append(
            dict(
                heading=t,
                columns=chem,
                quote=lines[b - 1].strip(),
                scope=link.to_dict(),
                position=original_line_span(lines, b, page).to_dict(),
            )
        )
    return records


def evidence_rows(pid, field, review):
    rows = review["species_review"].get(field, {}).get("pages", [])
    inspected = []
    for pg in rows:
        for cell in pg["positions"]:
            if cell["result"] != "inspect_statement":
                continue
            heading = cell["heading"]
            h = pg["sha256"]
            p = pg["page"]
            t = z.survey.pages(h)[p - 1]
            flat = re.sub(r"\s+", "", heading).casefold()
            if "domain by classification" in t or "within the" in t and "domain" in t and "HREO" in t:
                why = "DOMAIN"
            elif "mixed carbonate product" in t:
                why = "PRODUCT"
            elif re.search(r"(?:nd2o3\+pr6o11|treo\+y2o3|treo[−–-]ceo2|\+pr6o11|nd2o3\+)", flat):
                why = "COMBINED"
            elif "=" in heading:
                why = "DEFINITION"
            elif "TREO" in heading or "total" in heading.casefold():
                why = "NO_STANDALONE_GRADE"
            else:
                why = "NO_CONFIRMED_LINK"
            inspected.append(dict(sha256=h, page=p, role=why, heading=heading, row=cell["row"]))
    return inspected


def raster_coverage():
    image = z.read(out / "image.json.gz")
    for item in image["items"]:
        if item["record"]["status"] != "OCR_UNREADABLE":
            continue
        with pymupdf.open(stream=z.store.read(item["sha256"]), filetype="pdf") as pdf:
            pg = pdf[item["page"] - 1]
            shapes = pg.get_drawings()
            if (
                not pg.get_images()
                and not pg.get_text().strip()
                and len(shapes) == 1
                and len(shapes[0]["items"]) == 1
                and shapes[0]["items"][0][0] == "re"
            ):
                item.update(content="BACKGROUND_RECTANGLE_ONLY", shape=str(shapes[0]["items"][0]))
            elif not pg.get_images() and not pg.get_text().strip() and len(shapes) < 10:
                item.update(content="VECTOR_DECORATION_NO_TEXT_OR_IMAGE", shapes=len(shapes), page_count=len(pdf))
    return image


def reason_for(d, i, f, qty, source, ev, gain, conflicts, mistakes, policy, pages, examples):
    category = "DATA_GAP"
    if (i, f) in gain:
        rec = gain[i, f]
        item = rec["entry"]
        proof = item["evidence"]
        reason = rec["note"]
        action = "按原報聲明獨立展示，不進正式選值。"
        category = None
        ev["accepted"] = dict(
            sha256=proof["sha256"],
            page=proof["page"],
            source_locator=proof["locator"],
            rule=proof["metadata"]["rule"],
            quote=proof["quote"],
            statement=item["statement_id"],
            value=item["value"],
            unit=item["unit"],
            lineage_id=item["lineage_id"],
        )
    elif (i, f) in conflicts:
        ev["conflict"] = conflicts[i, f]
        values = "、".join(x["normalized_decimal"] for x in conflicts[i, f]["positions"])
        reason = (
            f"同一估算兩個合計表的 Dy₂O₃ 分別為 {values} ppm，印刷精度區間無交集，不能選擇其一計算磁性氧化物。"
        )
        action = "向發行人查找同版總資源 Dy₂O₃ 更正或調節表。"
    elif (i, f) in mistakes:
        ev["excluded"] = mistakes[i, f]
        reason = "同頁本案表未列獨立 Y₂O₃。原命中列在另一專案的表，後續合格文件亦無可獨立回讀的本案同範圍品位。"
        action = "另取本案原估算的獨立 Y₂O₃ 欄。"
    elif not qty:
        absent = [x[3:] for x, v in ev["upstream"].items() if not v]
        reason = "原報中未取得同一估算、材料及分類的完整物種列，缺 " + "、".join(lookup[x] for x in absent) + "。"
        action = "取得同一原始聲明的氧化物分項及合計後依公開精度重算。"
    elif not pages:
        reason = f"已查 {len(source)} 份相關原件共 {sum(ev['originals'].values())} 頁，沒有能連至此資源估算的 {lookup[f[3:]]} 單項量值。"
        action = "找回該資源估算原始品位附錄或發行人同版分布表。"
    else:
        roles = {e["role"] for e in examples}
        if "DOMAIN" in roles and i in policy:
            ev["domain"] = policy[i]
            reason = "原報分列礦化域合計，未報專案合計。現行政策未授權由兩域的噸位加權重建專案品位。"
            category = "RULE_LIMIT"
            action = "保留分域證據，待發行人補報專案合計，或核准互斥分域的加權及精度公式。"
        elif "COMBINED" in roles:
            reason = (
                "找到組合欄、排除項或截值標籤，無適用的獨立 "
                + lookup[f[3:]]
                + " 原報位置或已核准相減所需的原礦與化學定義。"
            )
            action = "取得分物種原表或補齊同列原料、組成與分母定義。"
        elif "PRODUCT" in roles or any(
            "PRODUCT" in o["mentions"]
            for h, n, _ in pages
            for o in d["sources"][h]["occurrences"]
            if o["page"] == n
        ):
            reason = "檢得產品或試驗組成，未檢得相同估算層級及物料分母的 " + lookup[f[3:]] + " 專案總品位。"
            action = "查同估算全礦或資源 TREO 分布原表，產品留在資料附表。"
        else:
            reason = f"在 {len(pages)} 個頁面有物種字樣，無可確認的專案合計 {lookup[f[3:]]} 獨立欄。化學定義、係數及價格不作原礦品位。"
            action = "取得同案同聲明的分物種資源量表或可驗證的接續頁。"
    return reason, category, action


def run():
    begin = time.monotonic()
    d = z.read(out / "reread.json.gz")
    loc = z.read(out / "locations.json.gz")
    r = z.read(out / "material.json.gz")
    gain = {(x["project_id"], x["column_id"]): x for x in z.read(out / "gains.json")}
    image = raster_coverage()
    conflicts = {(v["project_id"], v["column_id"]): v["record"] for v in r["conflicts"]}
    mistakes = {(v["project_id"], v["column_id"]): v["record"] for v in r["special"]}
    old = collections.Counter()
    rows = []
    categories = collections.Counter()
    domains = {}
    policy = {}
    for i, f in z.keys("oxide"):
        originals = z.pr[i]["cells"]["mre_scope"]["entries"]
        ref = originals[0]["evidence"]
        pid = i
        review = loc["reviews"][pid]
        qty = f in fields
        source = d["scope"][i]
        ev = dict(
            selected_resource=dict(sha256=ref["sha256"], page=ref.get("page"), scope=originals[0]["scope"]),
            originals={h: d["sources"][h]["pages"] for h in sorted(source)},
            rule=["R-SCOPE-PROJECT-TOTAL", "R-EVID-LABEL-IMAGE", "R-DATE-UPPER-BOUND", "R-SRC-RESTATEMENT"],
            receipt="oxide/reread.json.gz",
            review="oxide/locations.json.gz",
            expected=[lookup[f[3:]]] if qty else list(OXIDE_GROUPS[f]),
        )
        if z.miss[i, f]["prior_action"] == "bind_statement":
            ev["reopened"] = review["history"][f]
            old[ev["reopened"]["prior_position"]] += 1
        if qty:
            v = review["species_review"][f]
            pages = review["species_pages"].get(f, [])
            examples = evidence_rows(i, f, review)
            ev.update(
                candidate_pages=[[h, pg] for h, pg, excerpt in pages],
                mentions=pages[:3],
                outcomes=v["outcomes"],
                checked_totals=examples[:6],
            )
            for e in examples:
                if e["role"] == "DOMAIN":
                    k = e["sha256"], e["page"]
                    if k not in domains:
                        domains[k] = subdomains(*k, e)
                    if domains[k]:
                        policy[i] = dict(sha256=k[0], page=k[1], panels=domains[k])
        else:
            ev["recalculation"] = r["audit"][pid]["recalculation"][f]
            ev["upstream"] = {
                x: [
                    dict(
                        sha256=e["evidence"].get("sha256"),
                        page=e["evidence"].get("page"),
                        statement=e["statement_id"],
                        value=e["value"],
                        unit=e.get("unit"),
                    )
                    for e in z.pr[i]["cells"][x]["entries"]
                ]
                for x in GROUPS[f]
            }
        reason, category, action = reason_for(
            d,
            i,
            f,
            qty,
            source,
            ev,
            gain,
            conflicts,
            mistakes,
            policy,
            pages if qty else [],
            examples if qty else [],
        )
        rows.append(dict(project_id=i, column_id=f, reason=reason, category=category, evidence=ev, next=action))
        categories[category or "FILLED"] += 1
    choices = []
    for i, v in policy.items():
        keys = [a["column_id"] for a in rows if a["project_id"] == i and a["category"] == "RULE_LIMIT"]
        choices.append(
            dict(
                project_id=i,
                column_ids=keys,
                proof=v,
                rule="R-SCOPE-PROJECT-TOTAL",
                policy_options=[
                    dict(effect=0, option="維持發行人原報合計，附表展示分域讀數。"),
                    dict(
                        maximum_direct=len(keys),
                        option="研究者另核准互斥礦化域全覆蓋、同截值、同一物種及材料後的噸位加權與精度傳遞。",
                    ),
                ],
            )
        )
    z.save(out / "policies.json", choices)
    z.save(out / "dispositions.json", rows)
    routes = z.read(out / "routes.json")
    caps = z.read(out / "captures.json")
    other = z.read(out / "unbound.json.gz")
    further = z.read(out / "appendices.json")
    late = z.read(out / "crosslinks.json")
    network = list(routes.values()) + further + [v["request"] for v in late if "request" in v]
    caps += [e["edition"] for e in further if e.get("edition")]
    caps += [e["edition"] for e in late if "request" in e and e.get("edition")]
    metrics = dict(
        keys=len(rows),
        projects=len(requested),
        binding_reopened=dict(old),
        categories=dict(categories),
        direct=sum(f in fields for i, f in gain),
        derived=sum(f in GROUPS for i, f in gain),
        new_requests=len(network),
        request_outcomes=dict(collections.Counter(x["status"] for x in network)),
        capture_count=len(caps),
        unique_captures=len({v["sha256"] for v in caps}),
        scoped_captures=len(z.read(out / "editions.json")),
        unscoped_originals=len(other),
        unscoped_pages=sum(v["pages"] for v in other.values()),
        source_sha_count=len(d["sources"]),
        source_pages=sum(x["pages"] for x in d["sources"].values()),
        layout_pages=loc["pages"],
        tables=loc["tables"],
        table_positions=loc["cells"],
        ocr_tables_reused=loc["ocr_tables"],
        image_recovery=image["items"],
        receipts={
            f: sha256((out / f).read_bytes()).hexdigest()
            for f in (
                "locations.json.gz",
                "reread.json.gz",
                "image.json.gz",
                "material.json.gz",
                "unbound.json.gz",
                "catalogue.json",
                "captures.json",
                "routes.json",
                "policies.json",
                "appendices.json",
                "crosslinks.json",
            )
        },
        latest_stage_seconds=[v["seconds"] for v in (d, loc, r, image)] + [time.monotonic() - begin],
        latest_peak_kib=max(
            [v["peak_kib"] for v in (d, loc, r, image)] + [resource.getrusage(resource.RUSAGE_SELF).ru_maxrss]
        ),
    )
    z.save(out / "metrics.json", metrics)
    print(str(metrics)[:650], flush=True)


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        run()
