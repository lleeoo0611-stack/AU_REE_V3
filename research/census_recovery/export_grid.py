"""Human-readable survey export. Keep dates and high-precision literals as text."""

from datetime import datetime
import json, csv
from collections import Counter
from pathlib import Path
import xlsxwriter
import inputs as z
from projection import labels, key, group, entries, project, NO
from au_ree_v3.census_display_exports import csv_bytes


def text(x):
    if isinstance(x, (dict, list, tuple)):
        return json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)
    return "" if x is None else str(x)


def short(x, n=360):
    t = " ".join(text(x).split())
    return t[:n] + "…" if len(t) > n else t


def code(t):
    if t["entry"].get("material") == "INDICATIVE_MIX":
        return "歷史礦床示意組成"
    if t["entry"].get("material") == "REPORTED_TREO_VALUATION_BASKET":
        return "原報估值組成"
    if t["column_id"] == "coordinates":
        return "位置"
    if t["method"] == "forecast":
        return "工程預測"
    if t["column_id"] == "tenements" or t["method"] in ("descriptive", "study", "deposit"):
        return "描述與識別"
    return "衍生" if "CALCULATED" in t["entry"]["badges"] else "原報數值"


def report_labels(v, ctx, out, month):
    if ctx.get("historical_mix"):
        out += f"〔{ctx['historical_mix']}〕"
    if ctx.get("alternate_estimate_month"):
        out += f" {v['basis']}〔僅 {ctx['alternate_estimate_month']} 版，{ctx['unresolved_parent_date']} 版仍缺〕"
    if ctx.get("reported_area"):
        out += f"〔{ctx['reported_area']} · {ctx['schedule_date']}〕"
    if ctx.get("qualification") and ctx.get("scenario"):
        if ctx["qualification"].startswith("Model assumption"):
            out += "〔研究情境假設〕"
        elif ctx["qualification"].startswith("Target only"):
            out += "〔發行人目標，待審批〕"
    if ctx.get("valuation_basket_label"):
        out += f"〔{ctx['valuation_basket_label']} · {ctx['historical_publication_upper_bound']}〕"
    elif ctx.get("historical_publication_upper_bound"):
        if v["evidence"]["metadata"].get("approximate"):
            out = "約 " + out
        out += "〔歷史估算，日期不晚於 " + ctx["historical_publication_upper_bound"] + "〕"
    if ctx.get("historical_estimate_month") and v.get("category") == "INDICATED_ONLY":
        out += "〔僅 Indicated〕"
    if v.get("evidence", {}).get("metadata", {}).get("native_registered_title"):
        out += "〔公告所列範圍〕"
    if ctx.get("scenario") == "Historical disclosure":
        out += "〔歷史目標，非實產〕"
    if month:
        out += "〔歷史 " + month + "〕"
    elif ctx.get("cited_release"):
        out += "〔引述公告 " + ctx["cited_release"] + "〕"
    if v["origin"] in ("ENGINEERING_PLAN", "FORECAST") and v.get("statement_date"):
        out += "〔預測版本 " + v["statement_date"] + "〕"
    return out


def show(v):
    ctx = v.get("context") or {}
    month = ctx.get("historical_estimate_month") if isinstance(ctx, dict) else ""
    out = " ".join(str(w) for w in (v["value"], v.get("unit")) if w not in (None, ""))
    out = report_labels(v, ctx if isinstance(ctx, dict) else {}, out, month)
    if "DISPLAY_ROUNDING_SENSITIVITY_ONLY" == v.get("evidence", {}).get("metadata", {}).get(
        "precision_status"
    ):
        out += "〔捨入敏感〕"
    if v.get("geometry_role") and "REPRESENTATIVE" in v["geometry_role"]:
        interval = v["evidence"].get("metadata", {}).get("historical_interval")
        out += "〔歷史礦權代表點 " + "–".join(interval) + "〕" if interval else "〔代表點〕"
    return out


def formatted(c):
    if c.get("display_label"):
        return c["display_label"]
    if c["entries"]:
        return " | ".join(dict.fromkeys(show(v) for v in c["entries"]))
    if c["status"] == NO:
        return "已查原件未見 MRE"
    return "不適用" if c["status"] == "NOT_APPLICABLE" else ""


def board_rows(b):
    return [["Project ID", *labels]] + [
        [p["project_id"], *(formatted(p["cells"][f]) for f in labels)] for p in b["projects"]
    ]


def name(i):
    return z.pr[i]["name"]


def location(e):
    return e.get("locator") or e.get("object_id") or e.get("page", "")


def row_value(t):
    return " | ".join(show(v) for v in entries(t)) if t else ""


def gains_list(added):
    for (i, f), t in sorted(added.items()):
        for n, v in enumerate(entries(t), 1):
            e = v["evidence"]
            m = e.get("metadata", {})
            yield [
                name(i),
                labels[f],
                code(t),
                show(v),
                n,
                v["basis"],
                v.get("material") or v.get("geometry_role"),
                v["category"],
                v["statement_date"],
                short(v["scope"]),
                t["note"],
                location(e),
                e["sha256"],
                e["url"],
                i,
                f,
            ]


def origins(added):
    for (i, f), t in sorted(added.items()):
        for v in entries(t):
            a = v["evidence"]
            m = a.get("metadata", {})
            clock = (
                a.get("temporal_decision_id")
                or m.get("temporal_decision_id")
                or m.get("time_and_scope", {}).get("temporal_decision_id")
                or (m.get("temporal_decision") or {}).get("decision_id")
            )
            yield [
                name(i),
                labels[f],
                show(v),
                a["sha256"],
                a["url"],
                location(a),
                short(a["quote"], 1600),
                clock,
                m.get("rule") or m.get("rule_id") or m.get("policy"),
                v.get("statement_id"),
                m.get("formula") or m.get("calculation"),
                m.get("input_ids") or v.get("input_observation_ids"),
                v.get("native_precision") or m.get("precision") or m.get("rounding_interval"),
                i,
                f,
            ]


def focus(added, disp):
    pins = {}
    for x in z.anchors:
        for f in x["column_ids"]:
            pins.setdefault((x["project_id"], f), []).append(x)
    for (i, f), sources in pins.items():
        d = disp[i, f]
        num = int(sources[0]["ref"][1:])
        yield [
            " / ".join(x["ref"] for x in sources),
            "優先" if num <= 11 else "疑義" if num <= 21 else "錯配",
            name(i),
            labels[f],
            d["outcome"],
            row_value(added.get((i, f))),
            d["category"],
            d["reason"],
            " / ".join(str(x["page"]) for x in sources),
            " / ".join(dict.fromkeys(x["sha256"] for x in sources)),
            i,
            f,
        ]


def ledger(disp, added):
    for (i, f), d in sorted(disp.items(), key=lambda kv: (kv[1]["group"], kv[0])):
        yield [
            d["group"],
            name(i),
            labels[f],
            d["outcome"],
            row_value(added.get((i, f))),
            d["category"],
            d["reason"],
            d["next"],
            d["prior_action"],
            d["prior_state"],
            d["display_status"],
            i,
            f,
        ]


def changes(doc, added, na, parent=None):
    for p in doc["projects"]:
        i = p["project_id"]
        for f, c in p["cells"].items():
            old = (parent or z.pr)[i]["cells"][f]
            if old == c:
                continue
            what = (
                "新增有值"
                if (i, f) in added
                else "適用性"
                if (i, f) in na
                else "另版條目"
                if old["entries"] != c["entries"]
                else "更新查閱"
            )
            yield [
                name(i),
                labels[f],
                what,
                old["status"],
                c["status"],
                short(formatted(old)),
                short(formatted(c)),
                i,
                f,
            ]


def extras(sups):
    for row in sups:
        i = row.get("project_id")
        f = row.get("column_id", "")
        item = row.get("entry") or {}
        a = item.get("evidence") or row.get("evidence") or row
        if not isinstance(a, dict):
            a = row
        yield [
            row["lane"],
            name(i) if i in z.pr else i,
            row.get("kind", row.get("role")),
            labels.get(f, f),
            show(item) if "value" in item else short(row.get("value", row.get("grade", row.get("values")))),
            row.get("note", row.get("reason")),
            a.get("sha256"),
            location(a),
            short(a.get("quote", a.get("source_quote"))),
            short(row, 1650),
        ]


def writer(
    out, doc, disp, added, na, sups, aux, *, tag="r343", previous=None, analysis=None, diagnostics=()
):
    parent = project(previous) if previous else z.pr
    before = Counter(c["status"] for p in parent.values() for c in p["cells"].values())
    initial = before["PRESENT"]
    denominator = len(parent) * len(labels)
    initial_na = before["NOT_APPLICABLE"]
    rows = board_rows(doc)
    (out / f"census_fill_{tag}.csv").write_bytes(b"\xef\xbb\xbf" + csv_bytes(rows))
    book = xlsxwriter.Workbook(
        out / f"census_fill_{tag}.xlsx", {"strings_to_formulas": False, "strings_to_urls": False}
    )
    book.set_properties(
        {
            "title": "AU_REE_V3    /    Census 研究展示候選",
            "author": "AU_REE_V3",
            "created": datetime.fromisoformat(doc["cutoff"]),
        }
    )
    shade = ["#103347", "#006D66", "#734A37"]

    def fmt(**kw):
        return book.add_format(
            {"font_name": "Microsoft JhengHei", "font_size": 10, "valign": "vcenter", **kw}
        )

    heads = [fmt(bold=True, font_color="#FFFFFF", bg_color=c, text_wrap=True) for c in shade]
    body = [
        fmt(bg_color=c, font_color="#17374B", text_wrap=True)
        for c in ("#FFFFFF", "#EEF5F7", "#D5F2E7", "#FBF1D9", "#E3E9F8")
    ]

    def sheet(title, header, values, widths, pin=2, height=43, color=0):
        sh = book.add_worksheet(title)
        sh.hide_gridlines(2)
        sh.set_tab_color(shade[color])
        sh.freeze_panes(1, pin)
        sh.write_row(0, 0, header, heads[color])
        sh.set_row(0, 33)
        for c, w in enumerate(widths):
            sh.set_column(c, c, w)
        n = 0
        for n, row in enumerate(values, 1):
            sh.set_row(
                n,
                max(height, 117)
                if title == "Census" and any("估值籃子" in str(s) for s in row)
                else height,
            )
            for c, val in enumerate(row):
                v = text(val)
                style = body[n % 2]
                if (
                    v == "PRESENT"
                    or v == "新增有值"
                    or title == "Census"
                    and c
                    and (row[0], list(labels)[c - 1]) in added
                ):
                    style = body[2]
                if v in ("RULE_LIMIT", "BLOCKED", "ENGINEERING"):
                    style = body[3]
                if v in ("NOT_APPLICABLE", "不適用"):
                    style = body[4]
                sh.write_string(n, c, v[:32766], style)
        if n:
            sh.autofilter(0, 0, n, len(header) - 1)
        sh.set_zoom(85)

    counts = Counter(x["category"] for x in disp.values() if x["outcome"] == "BLOCKED")
    summary = [
        ["版本", doc["candidate_id"], "展示候選，未改正式研究。研究截日 " + doc["cutoff"] + "，台北時間。"],
        [
            "母體",
            "93 × 45 = 4,185",
            f"基準有值 {initial:,}，不適用 {initial_na:,}，原始缺格 {denominator - initial - initial_na:,}。",
        ],
        ["新增有值", len(added), "綠色標示新增格。同格多個條目只算一格。歷史估算及預測以各自的版次為準。"],
        ["目前有值", initial + len(added), f"{(initial + len(added)) / 4185:.2%}。不得由展示層回寫 MCDA。"],
        ["新增不適用", len(na), "僅列適用性異動，不計新增有值。已查原件未見 MRE 不代表無資源。"],
        ["剩餘缺格", sum(counts.values()), " / ".join(f"{k} {n}" for k, n in counts.items())],
        [
            "讀表方式",
            "文件定位",
            "原件證據頁有來源、原文、時間及運算元。逐格結果可用 Project ID 及欄位連回證據 JSON。",
        ],
        ["位置", "展示用途", "礦權代表點有標示，非實測礦址。工程預測並非實產。"],
        [
            "分類改版",
            name(aux["revision"]["project_id"]) if analysis is None else "",
            "分類重分配不增加礦量。對照表收錄整份新聲明，未將其與舊版拼接。",
        ],
    ]
    if analysis is not None:
        summary[-1] = [
            "比對方式",
            "沿用舊證據",
            "逐格結果中「沿用」代表本輪沒有重新查核。另版歷史欄不改現行估算。",
        ]
    if diagnostics:
        summary.extend(
            [
                [
                    "查閱順序",
                    "缺格處理方案 → 逐案缺口",
                    "按來源缺口分組，每格只歸一次。專案可能跨組。受影響格數不能當作可取得數量。",
                ],
                [
                    "版本限制",
                    "估算日期逐項看",
                    "同一列可有不同估算版次。僅 Indicated 的品位不可乘上其他版次的 M&I 噸位。",
                ],
                ["日期", "歷史預定投產", "保留文件當時的預測。不能據此認定已投產或仍為現行目標。"],
                [
                    "原件歸因",
                    "前輪來源貢獻",
                    "『原清冊同案格數』指主要 SHA 與同一 Project ID 在 R342 合格檔案清冊同時出現。",
                ],
            ]
        )
    if any(code(t) == "原報估值組成" for t in added.values()):
        summary.append(
            [
                "估值組成",
                "按樣本估值，分母為 TREO",
                "歷史估值涵蓋未估區，不能作為全案原礦品位。原聲明的已公布元素數、資源加總與正式研究均不受影響。",
            ]
        )
    sheet("總覽", ["指標", "內容", "說明"], summary, [23, 46, 85], 1, 46)
    sheet("Census", ["Project ID", *labels.values()], rows[1:], [29, 39] + [24] * 44, 2, 55)
    sheet(
        "新增值",
        "專案 欄位 用途 數值 條目 化學或產品 材料或位置 類別 聲明日 範圍 限制 定位 原件SHA 來源網址 Project_ID 欄位ID".split(),
        gains_list(added),
        [32, 21, 15, 28, 8, 20, 24, 18, 18, 45, 54, 30, 44, 51, 28, 20],
        height=68,
        color=1,
    )
    if analysis is not None:
        sheet(
            "前輪來源貢獻",
            ["主要來源 SHA", "原件或資料集", "涉及專案", "展示格數", "原清冊同案格數", "欄位"],
            analysis,
            [42, 52, 38, 16, 20, 55],
            1,
            67,
            1,
        )
        sheet(
            "本輪回查",
            ["專案", "欄位", "結果", "本輪證據摘要", "Project ID", "欄位 ID"],
            (
                [name(i), labels[f], d["outcome"], d["recheck"]["reason"], i, f]
                for (i, f), d in sorted(disp.items())
                if "recheck" in d
            ),
            [34, 20, 19, 75, 28, 24],
            2,
            66,
            1,
        )
    else:
        sheet(
            "優先查核",
            "編號 類型 專案 欄位 結果 新值 類別 原因或限定 頁碼 線索SHA Project_ID 欄位ID".split(),
            focus(added, disp),
            [15, 10, 31, 24, 18, 26, 18, 61, 14, 47, 27, 20],
            3,
            76,
            1,
        )
    sheet(
        "原件證據",
        "專案 欄位 值 原件SHA 網址 定位 引文 時間判定ID 規則 聲明ID 公式 輸入ID 精度 Project_ID 欄位ID".split(),
        origins(added),
        [33, 22, 23, 45, 53, 29, 74, 42, 23, 35, 45, 35, 28, 27, 22],
        height=86,
        color=1,
    )
    sheet(
        "版本異動",
        "專案 欄位 異動 原狀態 新狀態 原展示 新展示 Project_ID 欄位ID".split(),
        changes(doc, added, na, parent),
        [33, 19, 16, 22, 22, 42, 42, 27, 20],
    )
    hdr = "組別 專案 欄位 結果 新值 阻礙 原因 後續所需 上輪工作 原狀態 新狀態 Project_ID 欄位ID".split()
    for title, rem in [("逐格結果", False), ("剩餘受阻", True)]:
        sheet(
            title,
            hdr,
            (r for r in ledger(disp, added) if not rem or r[3] == "BLOCKED"),
            [7, 32, 22, 21, 22, 19, 62, 45, 23, 20, 20, 27, 20],
            3,
            69,
            2 if rem else 0,
        )
    if analysis is not None:
        if sups:
            sheet(
                "另版條目",
                "用途 案名 性質 欄位 數值 說明 SHA 定位 引文 補充".split(),
                extras(sups),
                [15, 34, 25, 22, 35, 54, 41, 30, 62, 55],
                2,
                68,
            )
        for args in diagnostics:
            sheet(*args)
        book.close()
        return
    leads = aux["leads"]
    sheet(
        "來源追查",
        "編號 代碼 公告日 標題 點名 取得結果 原因 來源網址 原件SHA 索引SHA".split(),
        (
            [
                r.get(f)
                for f in (
                    "ref",
                    "ticker",
                    "index_time",
                    "title",
                    "named",
                    "result",
                    "reason",
                    "url",
                    "sha256",
                    "index_sha256",
                )
            ]
            for r in leads
        ),
        [10, 10, 17, 49, 9, 31, 56, 51, 43, 43],
        2,
        66,
        2,
    )
    sheet(
        "歷史復原",
        "歷史SHA 案名 歷史收據仍在 精確復原 重新取得SHA 取得時間 原網址 替代路徑數".split(),
        (
            [
                r["sha256"],
                ", ".join(map(name, r["project_ids"])),
                r["receipt_recovered"],
                r["exact_restored"],
                r["reacquired_sha256"],
                r["acquired_at"],
                r["url"],
                len(r["alternative_routes"]),
            ]
            for r in aux["restoration"]
        ),
        [46, 36, 14, 14, 46, 23, 67, 12],
        1,
        64,
        2,
    )
    sheet(
        "附表",
        "組別 案名 性質 欄位 值或摘要 限制或原因 SHA 定位 引文 補充".split(),
        extras(sups),
        [15, 31, 25, 20, 28, 54, 41, 26, 62, 64],
        2,
        72,
    )
    rev = aux["revision"]
    sheet(
        "改版分類",
        "範圍 JORC 礦石噸 TREO_ppm 含TREO噸 噸位及品位原文 含量原文 SHA".split(),
        (
            [
                r["block"],
                r["classification"],
                r["ore_t"],
                r["treo_grade_ppm"],
                r["contained_treo_t"],
                r["table_1"]["quote"],
                r["table_2"]["quote"],
                rev["source"]["sha256"],
            ]
            for r in rev["reported_rows"]
        ),
        [17, 16, 18, 15, 18, 55, 55, 44],
        2,
        46,
        2,
    )
    sheet(
        "改版組成",
        "範圍 JORC 物種 原報ppm 原報噸 反算噸區間 印刷區間相交 品位定位 含量定位".split(),
        (
            [
                r["block"],
                r["classification"],
                r["species"],
                r["reported_ppm"],
                r["reported_t"],
                r["expected_t"],
                r["intersects"],
                r["evidence"]["ppm"]["cell"]["locator"],
                r["evidence"]["t"]["cell"]["locator"],
            ]
            for r in rev["oxides"]
        ),
        [17, 16, 14, 14, 14, 43, 16, 39, 39],
        2,
        36,
        2,
    )
    sheet(
        "方法選項",
        ["欄位", "受影響格數", "維持", "調整", "原件提示"],
        [
            [
                "分域合併",
                len(x.get("column_ids", [])),
                x["policy_options"][0],
                x["policy_options"][1],
                x["proof"]["sha256"] + " p." + str(x["proof"]["page"]),
            ]
            if "proof" in x
            else [
                "賦存分類",
                len(x["keys"]),
                x["policy_options"][0],
                x["policy_options"][1],
                short(x["examples"], 1000),
            ]
            for x in aux["options"]
        ],
        [20, 16, 39, 68, 63],
        1,
        90,
        2,
    )
    book.close()
