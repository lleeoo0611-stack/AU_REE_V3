"""Separate absent upstream statements, missing components, blocked derivatives and context gaps."""

from collections import Counter, defaultdict

from export_grid import labels, name, short

MASS = frozenset(
    ("mi_ore_mt", "inf_ore_mt", "mi_treo_grade", "inf_treo_grade", "mi_treo_kt", "inf_treo_kt")
)
AGG = frozenset(("hree_dytb", "ndpr", "magnet_reo", "elements_reported"))
PLAN = frozenset(("product", "forecast_annual_output", "planned_start"))
TASKS = {
    "未見同案資源聲明": "先取同案首份 REE 估算、估算日與附表。排除勘探目標、支付條款及鄰案類比。",
    "同案範圍待核對": "對照權號、商品及礦床邊界，取同一估算的標題、表頭及總列，排除同頁他案。",
    "歷史來源鏈待補": "按舊 SHA 追原件與公告索引。新版另立聲明，不能替代歷史版次。",
    "分類量與品位": "取同版資源分類噸位、TREO 原礦品位、截止品位及有效日，核算分級與 Total 捨入區間。",
    "氧化物分項": "取涵蓋資源整體的原礦分析表，核對化學式、分母與分域權重。不得用精礦或試驗代替。",
    "組成彙總": "按聲明 ID 取齊各組分、分母與精度，再按同版公式重算。跨版分項不能相加。",
    "完成研究": "按專案找出已發布結果的 Scoping、PFS 或 DFS，核對發布日和範圍。計畫書不足。",
    "生產計畫缺研究": "先取得已完成的同案研究，再定位各情境的產品、年產與投產時程。",
    "生產計畫缺細項": "追同版生產計畫原表，區分產品基準、穩態與年均、首產與試車。",
    "礦床型態": "核對賦存原文與礦物學，優先找地質剖面和試驗結論。探勘潛力不證明礦床類型。",
    "開發階段": "查具日期的同案已發生活動或結果公告。單憑年報封面日期無法認定作業日。",
    "位置": "用官方專案碼、礦址碼與發行人證據比對。無礦址時另查完整有效權號及法定範圍。",
    "礦權": "查官署歷史權號、授予日、轉讓及持有人，要求明確專案連結。",
    "主體與公告": "回查法人登記、交易所及發行人原公告，點名同一主體與專案。私人公司不得憑後綴判定。",
}


def task(i, f, group, projects):
    if group == "A":
        return "未見同案資源聲明"
    if group in {"B", "D"}:
        return "同案範圍待核對"
    if group == "C":
        return "歷史來源鏈待補"
    if f in MASS:
        return "分類量與品位"
    if f.startswith("el_"):
        return "氧化物分項"
    if f in AGG:
        return "組成彙總"
    if f in PLAN:
        return "生產計畫缺細項" if projects[i]["cells"]["latest_study"]["entries"] else "生產計畫缺研究"
    return {
        "latest_study": "完成研究",
        "deposit_type": "礦床型態",
        "development_stage": "開發階段",
        "coordinates": "位置",
        "tenements": "礦權",
    }.get(f, "主體與公告")


def diagnose(work, projects):
    groups, cases, columns = defaultdict(list), defaultdict(Counter), defaultdict(Counter)
    for (i, f), r in work.items():
        if r["added"]:
            continue
        label = task(i, f, r["group"], projects)
        groups[label].append((i, f))
        cases[i][label] += 1
        columns[f][label] += 1
        r["task"] = label
        r["next"] = TASKS[label] if r["group"] in {"A", "B"} else r["next"]
    return groups, cases, columns


def issue_rows(groups, work):
    for label, pairs in sorted(groups.items(), key=lambda x: -len(x[1])):
        counts = Counter(i for i, _ in pairs)
        status = Counter(work[k]["category"] for k in pairs)
        yield [
            label,
            len(pairs),
            len(counts),
            *[status[k] for k in ("DATA_GAP", "ACCESS_BLOCK", "ENGINEERING", "RULE_LIMIT")],
            "、".join(f"{name(i)}（{n}）" for i, n in counts.most_common(3)),
            TASKS[label],
        ]


def cells_by_case(projects, cases, work):
    for i in sorted(projects, key=lambda i: (-sum(cases[i].values()), name(i))):
        c = cases[i]
        sub = [r for (j, _), r in work.items() if i == j and not r["added"]]
        states = Counter(x["status"] for x in projects[i]["cells"].values())
        label = c.most_common(1)[0][0] if c else ""
        example = next((r for r in sub if r["column_id"] == "mre_scope"), None)
        if not example:
            example = next((r for r in sub if r["task"] == label), None)
        yield [
            name(i),
            states["PRESENT"],
            states["NOT_APPLICABLE"],
            sum(c.values()),
            sum("recheck" in r for r in sub),
            "、".join(f"{k} {n}" for k, n in c.most_common()),
            short(example["reason"], 210) if example else "",
            TASKS.get(label),
            i,
        ]


def cells_by_field(projects, columns, work):
    for f in sorted(labels, key=lambda f: -sum(columns[f].values())):
        c = columns[f]
        states = Counter(p["cells"][f]["status"] for p in projects.values())
        yield [
            labels[f],
            states["PRESENT"],
            states["NOT_APPLICABLE"],
            sum(c.values()),
            sum(r["added"] for (_, k), r in work.items() if k == f),
            "、".join(f"{k} {n}" for k, n in c.most_common()),
            f,
        ]


def diagnostics(projects, work):
    groups, cases, columns = diagnose(work, projects)
    sheets = [
        (
            "缺格處理方案",
            "缺口 格數 案數 資料缺口 取得受阻 工程未解 規則限制 受影響案例 建議取得證據".split(),
            issue_rows(groups, work),
            [25, 10, 10, 13, 13, 13, 13, 51, 63],
            1,
            77,
            2,
        ),
        (
            "逐案缺口",
            "專案 有值 不適用 仍缺 回查仍缺 缺口組成 代表格原因 優先取得證據 Project_ID".split(),
            cells_by_case(projects, cases, work),
            [37, 10, 10, 10, 13, 42, 72, 54, 28],
            1,
            93,
            2,
        ),
        (
            "逐欄缺口",
            "欄位 有值 不適用 仍缺 新增 缺口組成 欄位ID".split(),
            cells_by_field(projects, columns, work),
            [31, 11, 11, 11, 11, 67, 25],
            1,
            52,
            2,
        ),
    ]
    return sheets, {
        label: dict(cells=len(pairs), projects=len(set(i for i, f in pairs)))
        for label, pairs in groups.items()
    }


def compare_sources(evidence, identify):
    rows, metrics = [], {}
    for label, gains in evidence.items():
        batch = identify(gains)
        metrics[label] = dict(
            added=len(gains),
            projects=len({r["project_id"] for r in gains}),
            **{k: batch[k] for k in ("primary_sha", "multi_cell_sha", "multi_cell_contribution")},
        )
        rows.append(
            [
                label,
                *metrics[label].values(),
                batch["rows"][0][0] if gains else "",
                batch["rows"][0][3] if gains else 0,
                "每格只歸給第一項原件，輔證不重數。",
            ]
        )
    sheet = (
        "歷輪來源比較",
        "輪次 新增有值 受益案 主要SHA 多格SHA 多格貢獻 貢獻最高的原件SHA 該原件格數 計數方式".split(),
        rows,
        [13, 13, 13, 13, 13, 13, 62, 15, 39],
        1,
        49,
        1,
    )
    return sheet, metrics


def trace_sheets(review):
    historic, foreign, reports, images = [], [], [], {}
    for (i, f), row in review.items():
        ev = row["evidence"]
        for rec in ev.get("historical_reports", []):
            for t in rec["rows"]:
                reports.append(
                    [
                        name(i),
                        rec["anumber"],
                        rec["released"],
                        t["registered"],
                        t["operator"],
                        t["report_from"],
                        t["report_to"],
                        t["granted"],
                        t["surrendered"],
                        t["title"],
                        t["wamex"]["source_sha256"],
                        t["historical"]["source_sha256"],
                        t["issuer"].get("source_sha256"),
                        row["reason"],
                        i,
                    ]
                )
        for r in ev.get("empty_layer_checks", []):
            k = i, r["sha256"], r["page"]
            images.setdefault(
                k,
                [
                    name(i),
                    r["sha256"],
                    r["page"],
                    r["visible_operators"],
                    r.get("shared_with"),
                    r["background_only"],
                    0,
                    r["pixels_sha256"],
                ],
            )[6] += 1
        for title, refs in ev.get("retired", {}).items():
            for hit in refs:
                historic.append(
                    [name(i), title, hit["title"], hit["reason"], hit["ended"], hit["sha256"], i]
                )
        if f == "mre_scope":
            for hit in ev.get("candidates", []):
                foreign.append(
                    [
                        name(i),
                        name(hit["matched"]) if hit["matched"] else "尚未確認",
                        hit["role"],
                        hit["page"],
                        hit["locator"],
                        short(hit["quote"], 240),
                        hit["sha256"],
                    ]
                )
    return [
        (
            "交回權號逐報",
            "專案 報告號 公開日 歷史權號 業者 起日 迄日 授予日 交回日 標題 報告來源SHA 歷史登記SHA 業者來源SHA 限制 Project_ID".split(),
            reports,
            [36, 14, 18, 20, 37, 16, 16, 16, 16, 58, 40, 40, 40, 55, 28],
            2,
            76,
            1,
        ),
        (
            "影像覆核",
            "專案 原件SHA 頁次 可見圖元 相同影像所在頁 僅背景 牽動格數 像素SHA".split(),
            list(images.values()),
            [37, 55, 10, 27, 20, 15, 13, 62],
            1,
            55,
            1,
        ),
        (
            "西澳歷史礦權",
            "專案 原權號 官方權號 終止原因 終止日 登記SHA Project_ID".split(),
            historic,
            [42, 19, 19, 22, 18, 49, 28],
            1,
            49,
            2,
        ),
        (
            "原件案名辨析",
            "查找專案 原文對應案 判定 頁 定位 片段 文件SHA".split(),
            foreign,
            [23, 36, 22, 8, 26, 75, 44],
            1,
            86,
            2,
        ),
    ]


# The letters here are recovery causes. The archived work["group"] is a
# different classification and remains unchanged for replay.
CAUSES = {
    "A": "原件已有可讀資訊，舊讀取或投影漏接",
    "B": "數值缺欄義或單位綁定",
    "C": "待連結同估算文件",
    "D": "核准計算未執行",
    "E": "原件版本已知但未取得",
    "F": "有存取受阻紀錄",
    "G": "明確證實未揭露",
    "H": "證實不適用",
    "I": "用途不合或證據矛盾",
    "J": "證據不足，仍未知",
}


def explain(route, row, projects, lookup, documents):
    from research.census_recovery.cue_review import cause, reading_summary

    pid, field = key = route["project_id"], route["column_id"]
    ev = row["recheck"]["evidence"]
    review = reading_summary(field, ev["signals"], documents)
    formula, oxide = lookup["derived"].get(key), lookup["oxide"].get(key)
    gain = lookup["gains"].get(key)
    incompatibility = lookup["incompatible"].get(key)
    other = lookup["other"].get(key)
    geography = lookup["government"].get(pid) if field == "coordinates" else None
    previous = row["evidence"]
    why = cause(route, previous, gain=gain, formula=formula, oxide=oxide, conflict=incompatibility)
    needed = TASKS[task(pid, field, row["group"], projects)]
    missing = formula["missing"] if formula else route["missing_inputs"]
    failure = route["reason"]
    if incompatibility:
        failure = incompatibility["reason"]
    elif oxide and oxide.get("reason"):
        failure = oxide["reason"]
    methods = list(ev["preselection"]["by_reader"])
    if geography:
        methods.append("issuer schedule and government title geometry")
    if other:
        if other.get("issuer_release_date"):
            failure = "僅能證實發行人引用的日期，缺同版首次公開日證據。"
            needed = "補同版發行人公開紀錄，並核對版本。"
            methods.append("class alignment and temporal decision")
        else:
            failure = other["reason"]
            needed = "核對官方圖例原件與本案的登錄關係。"
            methods.append("government row and colour legend")
    if gain:
        methods.append(gain["method"])
    if incompatibility:
        methods.append("published scope and quantity cross-check")
    if review["checked"]:
        methods.append("PDF bands and adjacent pages")
    if formula:
        methods.append("dependency replay")
    return dict(project_id=pid, column_id=field, primary=why, before=route["gate"],
                remaining=None if gain else why, decision=route["decision"], required=needed,
                failure=failure, method=methods or ["source and scope inventory"],
                formula=formula and formula["formula"], missing=missing,
                historical_versions=route["historical_gaps"], blocked_refs=previous.get("blocked_refs", []),
                source_inventory=ev["project_sources"], source_read_count=len(ev["readings"]),
                prior_state=row["display_status"],
                next_action="保留逐格證據，來源更新再核對" if gain else needed,
                result=gain["note"] if gain else "BLOCKED", **review)
