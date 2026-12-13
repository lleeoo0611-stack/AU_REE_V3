"""Publish candidate entries, not-applicable evidence and field-level refusal receipts."""

from pathlib import Path
import hashlib, os, resource, time, re
from decimal import Decimal as D
from au_ree_v3.census_display_standard import entry
from au_ree_v3.derivation_math import decimal_text
from au_ree_v3.observations import digest
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from mass_hm import hm
from mass_panels import panel, unique_match
from mass_measurements import compute, weighted
from mass_sources import OUT, inventory, reread_images, selected, sources, regional_inputs, norm
from mass_review import exclusive_class, notes, context
import inputs as z

RULE = "display-resource-class-rails-v1"


def version_key():
    return digest(
        {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in Path(__file__).parent.glob("mass_*.py")}
    )


def render(pid, ctx, data, field, result):
    bounds, formula, rows = result
    val, lo, hi = map(decimal_text, bounds)
    first = rows[0]
    selected_inputs = ctx["scope_and_version"]
    if not all(selected_inputs[k]["native_quote"] for k in ("mre_scope", "mre_cutoff", "mre_date")):
        raise ValueError("Missing printed scope, cutoff or date reference")
    if not all(z.survey.witness(ctx["sha256"], r["physical_page"], r["quote"]) for r in rows):
        raise ValueError("Not a native row")
    if not ctx["publication"] or len({r["physical_page"] for r in rows}) != 1:
        raise ValueError("Page or time mismatch")
    cat = "INFERRED_ONLY" if field.startswith("inf_") else "MEASURED_INDICATED_TOTAL"
    ore = field.endswith("ore_mt")
    basis = "ORE" if ore else data["assay"]["chemical_label"]
    unit = "Mt" if ore else "kt" if field.endswith("_kt") else data["assay"]["unit"]
    raw_unit, raw_value = unit, val
    if not formula:
        raw_unit = data["ore"]["unit"] if ore else data["assay"]["unit"]
        raw_value = first["ore" if ore else "grade"]["text"]
    page = first["physical_page"]
    date = selected_inputs["mre_date"]["value"]
    scope = ctx["selected_scope"]
    effective = "" if date.startswith("≤") else date
    sid = (
        selected_inputs.get(field.split("_")[0] + "_ore_mt", {}).get("statement_id")
        or selected_inputs["mre_scope"]["statement_id"]
    )
    if not sid:
        raise ValueError("Missing parent statement")
    meta = dict(
        rule=RULE,
        display_only=True,
        temporal_decision_id=ctx["temporal_decision_id"],
        cutoff=selected_inputs["mre_cutoff"]["value"],
        declared_date_or_bound=date,
        source_role="selected MRE",
        context={k: selected_inputs[k] for k in ["mre_scope", "mre_cutoff", "mre_date"]},
        panel=data,
        rounding_interval=[lo, hi],
        operand_rows=rows,
        **(formula or {}),
    )
    ev = dict(
        sha256=ctx["sha256"],
        receipt_sha256=ctx["receipt_sha256"],
        page=page,
        url=ctx["url"],
        quote=first["quote"],
        locator=f"PDF page {page}, line {first['line']}, class {first['role']}; all column boxes and additional row locators in metadata",
        metadata=meta,
        **ctx["publication"],
    )
    reason = "同一資源表的分類原報，保留原始化學標示。"
    if formula:
        reason = "同表互斥類別，按原報精度和同一材料計算。"
        if "mineral_basis" in data:
            reason = "C-23 同列 THM 占原礦比例 × THM 中原報氧化物比例，原件分類分表及註腳交叉核對。"
        elif data.get("partition"):
            reason = "同一截值下，原報專案 Total 及礦床小計均與分類噸位相符。品位衝突另列。"
        elif not data.get("ore_check", {}).get("printed_precision_overlap", True):
            reason = "發布者明示總量捨入差，採整數末尾 0 非已證有效位數的展示區間。另列逐位精度差。"
        elif "significant_kt" in data.get("treo_check", {}):
            reason = "由同版原表分類值推算，原報另載品位及總量均經捨入。保留逐位重算差額與整數有效位數區間。"
    if not data.get("ore_check", {}).get("printed_precision_overlap", True) and cat == "INFERRED_ONLY":
        reason = (
            "由同列 Inferred 噸位及品位換算。" if formula else "直接取自 Inferred 列。"
        ) + "全案噸位與三類合計不同，未將全案值作為本列運算元。"
    if basis != "ORE":
        reason += " 原報物種標籤為 " + basis + "。"
    if formula and (
        not data.get("ore_check", {}).get("printed_precision_overlap", True)
        and cat != "INFERRED_ONLY"
        or "significant_kt" in data.get("treo_check", {})
    ):
        meta.update(
            precision_status="DISPLAY_ROUNDING_SENSITIVITY_ONLY",
            strict_overlap=False,
            integer_trailing_zero_overlap=True,
        )
    output = entry(
        val,
        "DISPLAY_DERIVATION" if formula else "AS_REPORTED_RESOURCE",
        ev,
        raw_value=raw_value,
        raw_unit=raw_unit,
        unit=unit,
        basis=basis,
        material="WHOLE_ORE",
        category=cat,
        scope=scope,
        statement_id=sid,
        statement_date=effective,
        date_basis="PUBLICATION_UPPER_BOUND" if not effective else "AS_REPORTED",
        native_precision=[lo, hi],
        badges=["CALCULATED"] if formula else [],
        context={"product_label": reason},
        lineage_id=digest([pid, field, sid, ctx["sha256"], page, first["line"], val, RULE]),
    )
    return dict(project_id=pid, column_id=field, entry=output, note=reason)


def deficit(ctx, data, field):
    label = "M&I" if field.startswith("mi_") else "Inferred"
    q = norm(" ".join(r["quote"] for r in ctx["physical_page_review"]))
    missing = "不足以計算含量。" if field.endswith("_kt") else "無法代替同類別全礦 TREO 品位。"
    if field == "mre_cutoff" and "pit shell" in q:
        return (
            "原表按礦化區間、礦化域及收益坑殼列報，包含低品位夾層。未聲明整體適用的單一截值，另版 HM 截值不能移入。",
            "核對該年度採用的原始 JORC 整體門檻或另建新版全表。",
        )
    if data.get("failed") == "PRINTED_SUBTOTAL_GRADE_MISMATCH":
        return (
            "同截值及不重疊礦床的分類噸數吻合，礦床小計原報品位超出同表兩列加權品位的精度區間，隔離受影響的推算。",
            "取得同聲明更正表或未捨入分類原始噸位與品位。",
        )
    if data.get("failed") == "COMBINED_GRADE_OUTSIDE_INPUT_ENVELOPE":
        return (
            "同版合併類別敘述的 M&I 品位和分類表的加權區間互斥。原表分列兩類，未直接刊列 M&I 品位，不以 Measured 或總案替代。",
            "查找同一估算的發行人修正公告或具明示 M&I 品位的表。",
        )
    if label == "M&I" and data.get("ore_check") and not data["ore_check"]["printed_precision_overlap"]:
        return (
            "同版三類礦量之和與原報 Total 按逐位印刷區間不相交，僅以整數末零推測精度才相容。未見發布者捨入說明或獨立 M&I 原報合計。",
            "取得同範圍未捨入總量、精度說明或原報 M&I 分類表。",
        )
    if re.search(r"M\+Ind\+Inf", q, re.I) and not re.search(r"\bInferred\s+\d", q, re.I):
        return (
            "原表分列 Measured、Indicated、Total，總量標籤中的 Inf 沒有獨立的 Inferred 原報列。不得相減反推為零。",
            "取得同範圍 Inferred 列或明示該類不適用的核准依據。",
        )
    if "Nb2O5" in q and not re.search(r"\bTREO\b", q):
        return label + " 原表是鈮與磷氧化物資源欄，" + missing, "取得同範圍同截值的 REE 全礦分類化驗。"
    if re.search(r"M \+ X", q, re.I):
        return (
            label + " 原報 M + X 是獨居石與磷釔礦，不等於 TREO。" + missing,
            "取得同版稀土氧化物品位及材料分母。",
        )
    if any("content in the HM" in a["quote"] for a in ctx["referred_witnesses"]):
        return (
            label
            + " 的礦量表只報 HM，另表為 HM 內各氧化物比例，未見同一列適用的 TREO 總量與全礦轉換對。"
            + missing,
            "取得同版分類全礦 TREO 或分母明確的同列 HM 加總。",
        )
    if "within -" in q or "Slimes" in q or "Particle classification" in q:
        return (
            label + " 只有粒級或 HM 中的礦物組成，和原礦氧化物量別不同。" + missing,
            "取得同版全礦分類 TREO 品位或有同列分母的化驗。",
        )
    return (
        label + " 原報礦物組成或 HM 比例無同版原礦 TREO 或明示換算關係。" + missing,
        "取得同年度同類別的原礦稀土氧化物分析。",
    )


def extras(pid, data, ctx):
    base = {k: ctx[k] for k in ["sha256", "page", "url", "locator", "selected_scope", "temporal_decision_id"]}
    reason = data.get("failed")
    if reason or data.get("ore_check", {}).get("printed_precision_overlap") is False:
        for r in data["rows"]:
            if r["role"] == "Total" or "+" in r["role"]:
                continue
            if not r.get("grade"):
                continue
            yield dict(
                project_id=pid,
                **base,
                kind="AS_REPORTED_CLASS_DETAIL",
                quote=r["quote"],
                line=r["line"],
                category=r["role"],
                ore=r["ore"],
                unit=data["ore"]["unit"],
                grade=r["grade"],
                assay=data["assay"],
                deposit=r.get("deposit"),
                reason=reason or "ORE_ROUNDING_CHECK",
                count_as_cell=False,
            )
    for other in ctx["other_statements"]:
        if other.get("same_edition") is False:
            yield dict(project_id=pid, kind="SEPARATE_ESTIMATE_REVIEW", count_as_cell=False, **other)


def reduce_pid(pid, fields, reading):
    ctx = context(pid, reading)
    sel = selected(pid)
    details = unique_match(panel(pid))
    values = {}
    if details:
        details["notes_for_grade"] = notes(pid, details)
        values = compute(pid, details)
    else:
        details, values = hm(pid) or ({}, {})
    decision = exclusive_class(pid, sel)
    ctx["class_evidence"] = details
    out = dict(gains=[], na=[], dispositions=[], supplements=list(extras(pid, details, ctx)))
    for field in sorted(fields):
        cat = None
        if field in values:
            offer = render(pid, ctx, details, field, values[field])
            out["gains"].append(offer)
            reason = offer["note"]
            action = "保留展示用途與原始證據，不變更正式選值。"
        elif decision and field.startswith("mi_"):
            reason = "選定同一範圍原件明示僅有 Inferred，依 R-MI-NA-INFERRED-ONLY，M&I 不適用。"
            out["na"].append(dict(project_id=pid, column_id=field, reason=reason, evidence=decision))
            ctx["inferred_only"] = decision
            action = "新版原件若明示 Measured 或 Indicated，重審適用性。"
        else:
            reason, action = deficit(ctx, details, field)
            cat = "DATA_GAP"
        out["dispositions"].append(
            dict(project_id=pid, column_id=field, reason=reason, category=cat, next=action, evidence=ctx)
        )
    return out


def run():
    started = time.monotonic()
    with using_pdf_parse_cache(z.W / "views") as cache:
        z.survey = CensusSourceSurvey(z.editions, z.store.root)
        review = inventory()
        ocr = reread_images(review)
        z.save(OUT / "reading.json.gz", review)
        cats = {"gains": [], "na": [], "dispositions": [], "supplements": []}
        jobs = z.keys("mass")
        for pid in sorted({p for p, f in jobs}):
            rows = reduce_pid(pid, [f for p, f in jobs if p == pid], review[pid])
            for k, v in rows.items():
                cats[k].extend(v)
            print(
                z.pr[pid]["name"].split()[0],
                [(x["column_id"], x["entry"]["value"]) for x in rows["gains"]],
                len(rows["na"]),
                flush=True,
            )
        if sorted((x["project_id"], x["column_id"]) for x in cats["dispositions"]) != jobs:
            raise ValueError("ledger drift")
        for k, v in cats.items():
            z.save(OUT / (k + ".json"), v)
        pages = {x["sha256"]: x["pages"] for docs in review.values() for x in docs if x.get("pages")}
        stats = dict(
            sha_count=len(pages),
            native_pages=sum(pages.values()),
            ocr_page_receipts=ocr,
            parsed_view_requests=cache.hits + cache.misses,
            parse_cache_hits=cache.hits,
            parse_cache_misses=cache.misses,
            profile=RULE,
            inputs=regional_inputs(),
            code=version_key(),
            elapsed_s=time.monotonic() - started,
            max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            **{k: len(v) for k, v in cats.items()},
        )
        z.save(OUT / "metrics.json", stats)
        print(stats)


if __name__ == "__main__":
    run()
