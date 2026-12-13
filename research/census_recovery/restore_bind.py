"""Determine what was actually recovered, read archival rows and keep original time roles."""

from collections import defaultdict
from copy import deepcopy
from zoneinfo import ZoneInfo
import re
from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_display_statement_context import oxide_disclosure_counts
from au_ree_v3.census_archived_oxides import archived_resource_oxide_cells
from au_ree_v3.census_estimate_dates import display_estimate_dates
from au_ree_v3.contracts.temporal import TemporalDecision, evaluate_temporal, HISTORICAL_RESOURCE_PUBLICATION_RULE
from au_ree_v3.sources import validate_edition_proofs
from au_ree_v3.resource_statement_binding import discover_first_publication_witness, first_publication_upper_bound
from au_ree_v3.resource_table_binding import original_line_span
from au_ree_v3.development import publication_calendar_date
from au_ree_v3.observations import digest
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
import inputs as z
from restore_read import folder, C


def count(project):
    profile = "census_archived_oxide_panels_v1"
    cloned = deepcopy(project)
    prior = {f: c["entries"] for f, c in project["cells"].items() if f.startswith("el_") and c["entries"]}
    for f in prior:
        cloned["cells"][f].update(entries=[], status="NOT_REPORTED")
    items = defaultdict(list)
    for f, v, a, extra in archived_resource_oxide_cells(
        cloned, {}, z.survey, {}, {profile: z.read("config/research_profiles/" + profile + ".json")}, cutoff=C
    ):
        if not any(
            (x["value"], x["statement_id"], x["evidence"]["sha256"]) == (v, extra["statement_id"], a["sha256"])
            for x in prior.get(f, ())
        ):
            continue
        items[f].append(entry(v, "AS_REPORTED_RESOURCE", a, **extra))
    if not items or set(prior) != set(items):
        return
    for value, proof, fields in oxide_disclosure_counts(items):
        ops = [
            dict(
                column=f,
                source=x["evidence"]["sha256"],
                value=x["value"],
                locator=x["evidence"]["locator"],
                unit=x["unit"],
                statement=x["statement_id"],
            )
            for f, vals in items.items()
            for x in vals
            if x["statement_id"] == fields["statement_id"]
        ]
        src = items[ops[0]["column"]][0]
        proof["metadata"].update(
            rule="census_display_statement_context.oxide_disclosure_counts",
            operands=ops,
            input_ids=list(map(digest, ops)),
            time_and_scope=src["evidence"]["metadata"],
            formula="distinct published oxide fields / 15",
            precision="INTEGER_COUNT",
        )
        copy = entry(value, "REVIEWED_ORIGINALS", proof, **fields, context=src["context"])
        yield dict(
            project_id=project["project_id"],
            column_id="elements_reported",
            entry=copy,
            note="限 " + copy["statement_date"] + " 歷史估算逐欄複核，分母為 15 個氧化物欄。新版未沿用。",
        )


def reassess_date(i, eds):
    p = z.pr[i]
    project = dict(entries={f: c["entries"] for f, c in p["cells"].items()}, mre_details=p["mre_details"])
    scope = {e["sha256"]: e for e in z.editions if i in e["project_ids"]}
    qualified = {
        e.get("display_temporal_key", e["receipt_sha256"]): TemporalDecision(**e["temporal_decision"])
        for e in scope.values()
    }
    result = {
        "direct": list(display_estimate_dates(project, z.registry[i], scope, z.survey, qualified)),
        "witnesses": [],
    }
    for e in eds:
        h = e["sha256"]
        doc = z.survey.document(h)
        token = re.search(r"ASX Announcement:\s*(\d{1,2} [A-Za-z]+ \d{4})", doc.pages[0])
        if not token:
            continue
        day = publication_calendar_date(token[1])
        name = z.registry[i].name.partition(" — ")[2].removesuffix(" resource scope")
        wit = discover_first_publication_witness(doc, name, day) if name else None
        if not wit:
            continue
        for page, s in enumerate(doc.pages, 1):
            for n, line in enumerate(s.splitlines(), 1):
                if "Mineral Resource Estimate" not in line or "JORC" not in line or name not in line:
                    continue
                cap = (original_line_span(s.splitlines(), n, page),)
                bound = first_publication_upper_bound(
                    doc, {"first_publication": wit, "publication_date": day}, cap, effective_date=None
                )
                if not bound:
                    continue
                decision = evaluate_temporal(
                    source_sha256=h,
                    cutoff=C,
                    publication_date=day,
                    historical_date_upper_bound=day,
                    historical_bound_publication_rule=HISTORICAL_RESOURCE_PUBLICATION_RULE,
                    acquired_at=e["acquired_at"],
                    reacquired_at=e["reacquired_at"],
                    evidence=validate_edition_proofs(z.store, e, ZoneInfo("Asia/Taipei")),
                )
                result["witnesses"].append(
                    dict(caption=cap[0].to_dict(), bound=bound, decision=decision.to_dict())
                )
    return result


def foreign(hit):
    lines = [" ".join(line.split()) for line in z.survey.pages(hit["sha256"])[hit["page"] - 1].splitlines()]
    names = re.compile(r"\b([A-Z]{2,5}) recently announced .*?Mineral Resource for the (.+?) deposit(\d+)\.", re.I)
    for n, line in enumerate(lines):
        m = names.search(" ".join(lines[n : n + 2]))
        if (
            m
            and any(re.search(r"\b" + m[3] + r"\s+" + m[1] + r"\b", q) for q in [" ".join(lines[n + 1 :])])
            and m[1] in hit["context_quote"]
        ):
            return dict(hit, linking_quote=m[0], issuer=m[1], other_deposit=m[2], role="FOREIGN_FOOTNOTE")


def source_audit():
    scan = z.read(folder / "scan.json")
    routes = z.read(folder / "routes.json")
    for e in z.read(z.base / "lost.json"):
        ids = sorted(x["project_id"] for x in z.read(z.base / "C.json") if e["sha256"] in x["missing_sha256"])
        replacement = routes[e["url"]]
        h = e["sha256"]
        yield dict(
            e,
            project_ids=ids,
            receipt_recovered=e["receipt_sha256"] in scan["verified"],
            exact_restored=h in scan["verified"] or replacement.get("sha256") == h,
            reacquired_sha256=replacement.get("sha256"),
            response=replacement["status"],
            acquired_at=replacement["at"],
            alternative_routes=[
                u
                for u, x in routes.items()
                if x["role"] != "registered" and set(x["project_ids"]).intersection(ids)
            ],
        )


def assign(f, proof):
    if f == "mre_date" and proof.get("comparison"):
        return (
            "同版首發證據不足，封面日期與轉述無法取代出版者同版時間證明",
            "依 C-24/C-30 取得首發版的官方索引或原報估算有效日",
        )
    if f == "latest_study":
        return "重登原件未取得範圍相符的已完成研究里程碑", "追同範圍可研結果或研究完成原文"
    if f == "coordinates":
        return "原件無可綁定的礦址點", "查核官方權籍與位置"
    if "review" in proof:
        return "已查同案資料未辨識可用的本案 REE 資源聲明，缺 " + f + " 的上游聲明" + (
            "，剔除他案腳註" if proof["review"]["foreign"] else ""
        ), "追補本案首份同範圍資源量表及 " + f + " 的欄位證據"
    if f.startswith("el_"):
        return (
            "有物種文字，未取得同聲明的資源數值列" if proof["labels"] else "未定位同範圍原報物種欄"
        ) + " · " + f[3:], "追該資源估算個別氧化物表，排除頂切、換算係數及插值方法列"
    if f in ("mi_treo_grade", "inf_treo_grade"):
        return "重礦物資源未取得同類別原礦 TREO 品位，HM 不能代替", "補同類別 TREO 與材料分母"
    return "同聲明缺少必要輸入，不能計算 " + f, "追原礦 TREO 與完整物種量測"


def run():
    audit = list(source_audit())
    z.save(folder / "lost_audit.json", audit)
    readings = z.read(folder / "readings.json")
    reviews = z.read(folder / "mre.json")
    data = []
    gains = []
    for ref in z.read(z.base / "C.json"):
        i = ref["project_id"]
        fields = [f for j, f in z.keys("restore") if j == i]
        docs = [a for a in readings if a["project_id"] == i]
        base = dict(
            old_sha256=ref["missing_sha256"], replacements=[a["source"] for a in docs], work="restore/readings"
        )
        if i in reviews:
            r = reviews[i]
            base["review"] = dict(
                foreign=[a for h in r["ambiguous"] if (a := foreign(h))],
                coverage=r["documents"],
                excluded=len(r["excluded"]),
                raw_ambiguous=len(r["ambiguous"]),
            )
        if "mre_date" in fields and i not in reviews:
            base["comparison"] = reassess_date(
                i, [x for x in z.read(folder / "editions.json") if i in x["project_ids"]]
            )
        if "elements_reported" in fields:
            gains.extend(count(z.pr[i]))
        for f in fields:
            proof = dict(base, labels={a["source"]: a["labels"][f] for a in docs if a["labels"].get(f)})
            reason, action = assign(f, proof)
            got = next((x for x in gains if (x["project_id"], x["column_id"]) == (i, f)), None)
            data.append(
                dict(
                    project_id=i,
                    column_id=f,
                    reason=got["note"] if got else reason,
                    category=None if got else "DATA_GAP",
                    evidence=proof,
                    next=None if got else action,
                )
            )
    z.save(folder / "gains.json", gains)
    z.save(folder / "dispositions.json", data)


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        run()
