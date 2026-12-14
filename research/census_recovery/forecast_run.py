"""Reconcile every pending production key from dated project evidence, without changing selection."""

from collections import Counter, defaultdict
import json, os, time, resource, re
from hashlib import sha256
from pathlib import Path
from au_ree_v3.census_display_development import positioned_exploration_quote
from au_ree_v3.census_display_recovery import planned_start_tokens
from au_ree_v3.census_resource_review import exploration_proof
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.development import read_exploration_evidence, exploration_event_timing
from au_ree_v3.documents import DocumentError
from au_ree_v3.forecast import PRODUCTION_SCENARIOS
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.sources import validate_capture_proof, ContentStore
from au_ree_v3.table_geometry import open_table_geometry
from forecast_scan import AREA, groups, sources, panels, START, RATE, PRODUCT, FIELDS, z
from forecast_evidence import (
    RULE,
    ZONE,
    norm,
    reported_card_rate,
    design_production,
    issuer_schedule,
    public_target,
    issuer_supply,
)
from forecast_images import assess

DESCRIP = z.W / "descriptive/gains.json"
NEW = z.read(DESCRIP) if DESCRIP.exists() else []
TIMING = re.compile(
    r"\b(?:first (?:commercial )?(?:MREC )?production|production (?:targeted|scheduled|commencing|starts?)|start of production|operational by)\b.{0,50}?\b(?:Q[1-4] )?(?:CY|FY)?20\d\d\b",
    re.I,
)
SCOPING = re.compile(r"\b(?:scoping study|feasibility study|PFS|DFS|BFS)\b", re.I)
DESIGN = re.compile(r"DFS parameters and basis of design", re.I)
PENDING = re.compile(
    r"\b(?:study (?:targeted|underway)|targeting completion|conceptual in nature|pending completion|preliminary test|pilot.scale|test.work|pilot plant|supply deficit|market demand)\b",
    re.I,
)
PLANNED = re.compile(
    r"\b(?:first production|production commencing|production targeted)\b[^.]{0,55}?\b20\d{2}\b", re.I
)


def typed_stage(pid, survey, editions):
    """Resolve a previously projected exploration code and two-column native witness."""
    cells = z.pr[pid]["cells"]
    if any(cells[f]["entries"] for f in (*FIELDS, "latest_study")):
        return
    if any(r["project_id"] == pid and r["column_id"] in ("latest_study", "development_stage") for r in NEW):
        return
    rows = cells["development_stage"]["entries"]
    if len(rows) != 1 or rows[0]["origin"] != "PUBLISHED_EXPLORATION":
        return
    item = rows[0]
    proof = item["evidence"]
    h = proof["sha256"]
    meta = proof.get("metadata", {})
    history = item.get("legacy_snapshot_values", [])
    code = meta.get("exploration_code") or (
        history[0] if len(history) == 3 and history[-1] == item["value"] else None
    )
    if not code or h not in editions:
        return
    doc = survey.document(h)
    folder = Path("config/research_profiles")
    cards = z.read(folder / "census_positioned_exploration_v1.json")["bindings"]
    standard = z.read(folder / "development_milestone_bindings_v16.json")["exploration_bindings"]
    matched = [
        b
        for b in cards + standard
        if b["project_id"] == pid and b["source_sha256"] == h and b["scope"] == item["scope"]
    ]
    if len(matched) != 1:
        return
    (binding,) = matched
    receipt = binding["receipt_sha256"]
    cap = validate_capture_proof(z.store, receipt, h, ZONE)
    source = json.loads(z.store.read(receipt))
    source.update(
        reacquired_at=editions[h]["temporal_decision"].get("reacquired_at"),
        publication_date=editions[h]["temporal_decision"].get("publication_date"),
    )
    if pid not in source["project_ids"]:
        return
    positioned = binding in cards
    if positioned:
        result = positioned_exploration_quote(doc, binding, z.registry[pid])
        if not result:
            return
        quote, token, scoped = result
        if any(meta.get(k) != v for k, v in scoped.items()):
            return
        day, _, decision = exploration_event_timing(token, source, (cap,), z.board["cutoff"])
    else:
        day, token, _, anchors, decision = read_exploration_evidence(
            binding, source, doc, (cap,), z.board["cutoff"]
        )
        quote = anchors[0].quote
    if decision.status != "ELIGIBLE" or day != item["statement_date"] or quote != proof["quote"]:
        return

    class Reader:
        def witness(self, sha, page, text):
            if positioned and (sha, page, text) == (h, binding["physical_page"], quote):
                return True
            return survey.witness(sha, page, text)

    checked = dict(cells, development_stage={"entries": [dict(item, code=code)]})
    if accepted := exploration_proof(checked, Reader()):
        return dict(
            accepted,
            rule_id="census-display-standard-v1:COMPLETED_SCOPING_OR_ABOVE",
            receipt_sha256=receipt,
            temporal_decision=decision.to_dict(),
            readback_role="VERIFIED_EXPLORATION_ACTIVITY",
        )


def issuer_pages(survey):
    store = ContentStore(AREA / "cas")
    seen = set()
    docs = defaultdict(dict)
    for ed in z.read(AREA / "editions.json"):
        if ed["kind"] != "html" or ed["temporal_decision"]["status"] != "ELIGIBLE":
            continue
        h = ed["sha256"]
        text = survey.cache.html(store.read(h), h)
        joined = norm(" ".join(f.text for f in text.fragments))
        for pid in ed["project_ids"]:
            report = dict(url=ed["url"], sha256=h, receipt=ed["receipt_sha256"], fragments=len(text.fragments))
            refs = []
            for frag in text.fragments:
                q = norm(frag.text)
                if not PLANNED.search(q):
                    continue
                name = re.split(r" (?:Rare Earths?|Mineral Sands|Project|—)", z.registry[pid].name)[0]
                if name.lower() not in q.lower():
                    continue
                refs.append(
                    dict(
                        quote=q,
                        locator=frag.locator,
                        role="ISSUER_WEBSITE_TARGET",
                        study_pending=bool(PENDING.search(joined)),
                    )
                )
            report.update(references=refs)
            docs[pid][h] = report
            seen.add(h)
    return docs, len(seen)


def inspect(survey, ed, h):
    doc = survey.document(h)
    pages = doc.pages if doc else ()
    result = dict(
        supply=[],
        sha256=h,
        pages=len(pages),
        empty_pages=[],
        study_mentions=[],
        hits=defaultdict(list),
        scenarios=[],
        designs=[],
    )
    for p, b in enumerate(pages, 1):
        if not b.strip():
            result["empty_pages"].append(p)
            continue
        text = norm(b)
        if SCOPING.search(text):
            result["study_mentions"].append(p)
        if re.search(
            r"definitive feasibility study production parameters contemplate supply|^rare earth concentrate supply",
            text,
            re.I,
        ):
            result["supply"].append(p)
        if DESIGN.search(text):
            result["designs"].append(p)
        for a in panels(b):
            for kind in a["hints"]:
                quote = a["text"]
                if kind == START:
                    if not (match := TIMING.search(a["after"])):
                        continue
                    quote = a["after"][: match.end()]
                result["hits"][kind].append(
                    dict(
                        page=p,
                        line=a["line"],
                        quote=quote,
                        qualifier="NONCOMMERCIAL_OR_PENDING" if PENDING.search(a["after"]) else None,
                    )
                )
        if any(k in text.lower() for k in ("tpa", "per annum", " t pa", "per year", "annual production")):
            for scenario, r in PRODUCTION_SCENARIOS.items():
                if m := r.pattern.search(text):
                    result["scenarios"].append(dict(scenario=scenario, page=p, quote=m[0]))
    return result


def scenario_probes(cells, survey, docs):
    raw = []
    for item in cells[RATE]["entries"]:
        h = item["evidence"]["sha256"]
        if h not in docs:
            continue
        for p, page in enumerate(survey.pages(h), 1):
            lines = [norm(x) for x in page.splitlines()]
            for n in range(len(lines)):
                for token, trigger, quote, end in planned_start_tokens(lines, n, item):
                    raw.append(
                        dict(
                            sha256=h,
                            page=p,
                            line=n + 1,
                            token=token,
                            trigger=trigger,
                            quote=quote,
                            scope=item["scope"],
                        )
                    )
    return raw


def disposition(pid, field, docs, records, web, probes):
    cells = z.pr[pid]["cells"]
    name = z.pr[pid]["name"]
    support = cells["latest_study"]["entries"] + [
        r["entry"] for r in NEW if r["project_id"] == pid and r["column_id"] == "latest_study"
    ]
    tally = Counter()
    sources = []
    witnesses = []
    conflicts = []
    evidence = {}
    for h, ed in docs.items():
        r = records[h]
        hits = r["hits"].get(field, [])
        tally["pages"] += r["pages"]
        tally["hits"] += len(hits)
        tally["unreadable"] += not r["pages"]
        tally["study_pages"] += len(r["study_mentions"])
        tally["scenario_rows"] += len(r["scenarios"])
        source = dict(
            sha256=h,
            url=ed["url"],
            receipt_sha256=ed.get("receipt_sha256"),
            pages=r["pages"],
            empty=r["empty_pages"],
            purpose="ADMISSIBLE_EDITION" if "temporal_decision" in ed else "HISTORICAL_READBACK",
            role_hits=sorted(set(a["page"] for a in hits)),
            study_pages=r["study_mentions"],
        )
        sources.append(source)
        if hits:
            snippets = [
                a
                for a in hits
                if a["qualifier"]
                or any(k.lower() in a["quote"].lower() for k in (name.split()[0], "production commencing"))
            ]
            witnesses.append(dict(sha256=h, **(snippets or hits)[0]))
        if field == START:
            dates = {}
            for a in hits:
                if m := re.search(
                    r"\bproject schedule considers [^.!?]{0,85}\bproduction commencing in (20\d{2})",
                    a["quote"],
                    re.I,
                ):
                    dates[m[1]] = a
            if len(dates) > 1:
                conflicts.append(dict(sha256=h, witnesses=dates))
    website = list(web.get(pid, {}).values())
    refs = [
        ref | {"url": r["url"], "sha256": r["sha256"], "receipt_sha256": r["receipt"]}
        for r in website
        for ref in r["references"]
    ]
    evidence.update(
        rule=RULE,
        reviewed=sources,
        counts=dict(tally),
        issuer_pages=website,
        lead_excerpts=witnesses,
        study=[e["evidence"] for e in support],
        same_rate_edition_schedule=probes,
        date_disagreements=conflicts,
        issuer_target_leads=refs,
    )
    category = "DATA_GAP"
    need = {
        PRODUCT: "同案已完成研究的產品名稱與材料基準",
        RATE: "同案產品的原報年產量、單位、期間與情境",
        START: "同版生產計畫內明示的首次投產時程",
    }[field]
    why = f"{name}，回讀 {len(docs)} 份 PDF 共 {tally['pages']} 頁，欄位線索 {tally['hits']} 處。"
    action = "補查同案發行人已完成研究或生產計畫的" + need + "。"
    if not docs or tally["unreadable"]:
        category = "ENGINEERING"
        why += "尚有合格來源未能解碼。"
        action = "重新核對未解碼的 PDF 與替代讀取。"
    elif conflicts:
        why += "同版計畫的投產年份互斥，缺更正聲明。"
        action = "查閱原作者更正、計畫圖或新版時程。"
    elif refs:
        why += "已見官網目標，但缺已完成研究同版年產情境的對應。"
    elif not support and not cells[PRODUCT]["entries"]:
        why += "未綁定已完成的同案概略研究或以上階段，缺" + need + "。"
    elif field == START:
        why += "無法把日期與同一產品情境的首次投產相連。施工、試車、價格年度及既有營運不作預定投產。"
    else:
        why += "未對上" + need + "。"
    return dict(project_id=pid, column_id=field, category=category, evidence=evidence, reason=why, next=action)


def collect(pid, fs, survey, docs, records):
    cells = z.pr[pid]["cells"]
    choices = defaultdict(list)
    extra = []
    for h, ed in docs.items():
        if "temporal_decision" not in ed or not records[h]["pages"]:
            continue
        for item in cells[PRODUCT]["entries"]:
            if h != item["evidence"]["sha256"]:
                continue
            if RATE in fs and (rate := reported_card_rate(survey, ed, item)):
                choices[RATE].append(rate)
            if START in fs and (target := public_target(survey, ed, item, pid)):
                extra.append(target)
        if RATE in fs:
            for p in records[h]["supply"]:
                if target := issuer_supply(survey, ed, pid, p, survey.pages(h)[p - 1]):
                    extra.append(target)
        if RATE in fs and records[h]["designs"]:
            with open_table_geometry(z.store.read(h), "pymupdf") as reader:
                for p in records[h]["designs"]:
                    choices[RATE].extend(design_production(survey, ed, pid, p, survey.pages(h)[p - 1], reader))
        if (
            START in fs
            and records[h]["hits"].get(START)
            and (start := issuer_schedule(survey, ed, pid, survey.pages(h)))
        ):
            choices[START].append(start)
    return choices, extra


def select(values):
    latest = max(v["statement_date"] for v in values)
    winners = [v for v in values if v["statement_date"] == latest]
    if len({(v["evidence"]["sha256"], v["scope"]) for v in winners}) > 1:
        return []
    return winners if len(winners) == len({v["basis"] for v in winners}) else []


def run():
    started = time.monotonic()
    tasks = groups()
    docs = sources(tasks)
    records = {}
    gains = []
    rows = []
    na = []
    sup = []
    with using_pdf_parse_cache(z.W / "views") as cache:
        survey = CensusSourceSurvey([ed for d in docs.values() for ed in d.values()], z.store.root)
        web, html_count = issuer_pages(survey)
        for pid, fs in tasks.items():
            for h, ed in docs[pid].items():
                if h not in records:
                    records[h] = inspect(survey, ed, h)
            available, other = collect(pid, fs, survey, docs[pid], records)
            sup.extend(other)
            proof = typed_stage(pid, survey, docs[pid]) if not available else None
            probes = scenario_probes(z.pr[pid]["cells"], survey, docs[pid])
            for f in fs:
                row = disposition(pid, f, docs[pid], records, web, probes)
                if available.get(f) and (winner := select(available[f])):
                    note = (
                        "歷史發行人投產目標，有融資與投資決策前提；不與其他版次年產數併算。"
                        if f == START
                        else "同版設計參數，各精礦按原報單獨列示，不加總或換算成可售氧化物。"
                        if winner[0]["origin"] == "ENGINEERING_PLAN"
                        else "同頁產品年產表與正文一致，僅指精礦設計年產，未公示乾濕基。"
                    )
                    gains.append(
                        dict(project_id=pid, column_id=f, entry=winner[0], extra_entries=winner[1:], note=note)
                    )
                    row.update(reason=note, category=None, next="保留版次與情境，不作 MCDA 輸入。")
                    row["evidence"].update(selected=[e["evidence"] for e in winner])
                elif proof:
                    why = "已重新驗證有日期的探勘活動與原件範圍，未達已完成概略研究之適用階段。"
                    na.append(dict(project_id=pid, column_id=f, evidence=proof, reason=why))
                    row.update(reason=why, category=None, next="若有新研究成果，再重判適用性。")
                    row["evidence"].update(applicability=proof)
                elif other and f == START:
                    row["evidence"].update(non_issuer_targets=other)
                    row["reason"] = "政府列出的投產目標非發行人研究承諾，另列附表。"
                rows.append(row)
        images, ocr = assess(survey, records, cache)
        for row in rows:
            unresolved = []
            evidence = row["evidence"]
            for source in evidence["reviewed"]:
                h = source["sha256"]
                if h not in images:
                    continue
                source["raster_pages"] = images[h]
                unresolved.extend((h, n) for n, r in images[h].items() if r["page_role"] == "UNREADABLE_IMAGE")
            if unresolved and row["category"]:
                row.update(
                    category="ENGINEERING",
                    reason=row["reason"] + "另有非空影像經三種文字辨識模式仍無可核對文字。",
                    next="取得同版文字稿或可讀取影像。",
                )
                evidence["unresolved_images"] = unresolved
            refs = evidence["issuer_target_leads"]
            if row["column_id"] == START and refs and all(r["study_pending"] for r in refs):
                dates = {m[0] for ref in refs for m in re.finditer(r"20\d{2}", ref["quote"])}
                if len(dates) == 1:
                    sup.append(
                        dict(
                            project_id=row["project_id"],
                            column_id=START,
                            role="PRE_STUDY_ISSUER_TARGET",
                            value=next(iter(dates)),
                            evidence=refs[0] | {"supporting_fragments": refs[1:]},
                            note="官網揭露時更新中的概略研究尚未完成。保留投產目標，不與後版年產數字拼接。",
                        )
                    )
        z.save(AREA / "images.json", images)
        ocr.update(roles=dict(Counter(i["page_role"] for pages in images.values() for i in pages.values())))
        measures = dict(
            ocr=ocr,
            cache=cache.statistics(),
            documents=len(records),
            pages=sum(x["pages"] for x in records.values()),
            html=html_count,
            links=sum(len(x) for x in docs.values()),
            elapsed_s=round(time.monotonic() - started, 3),
            peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            partial=18,
            other=99,
            fields=dict(Counter(x["column_id"] for x in gains)),
            classification=dict(Counter(x["category"] or "RESOLVED" for x in rows)),
            gains=len(gains),
            entries=sum(1 + len(x["extra_entries"]) for x in gains),
            inapplicable=len(na),
            supplement=len(sup),
            intake=dict(Counter(x["status"] for x in z.read(AREA / "routes.json").values())),
        )
    if len(rows) != len(z.keys("forecast")) or {(r["project_id"], r["column_id"]) for r in rows} != set(
        z.keys("forecast")
    ):
        raise ValueError("unprocessed key")
    for name, value in [
        ("gains", gains),
        ("supplements", sup),
        ("na", na),
        ("dispositions", rows),
        ("metrics", measures),
    ]:
        z.save(AREA / (name + ".json"), value)
    z.save(AREA / "originals.json.gz", records)
    print(measures)
    for x in gains:
        print(z.pr[x["project_id"]]["name"], x["column_id"], x["entry"]["value"])


if __name__ == "__main__":
    run()


def plan_review(pid, raw, hits, fields):
    """Independently retain the project, product, rate and schedule evidence for each panel."""
    from forecast_scan import ANNUAL, MATERIAL, TIME
    from descriptive_evidence import names
    from reported_context import STUDY, PLAN
    alias = names(pid)
    for field in sorted(set(fields).intersection(hits)):
        for hit in hits[field]:
            page, line = hit["page"], hit["line"]
            text = raw[page - 1].splitlines()[line - 1]
            if not text.strip():
                continue
            yield dict(fields=[field], page=page, line=line, quote=text, role=field,
                       issue="FIELD_BINDING_UNBOUND", qualified=bool(hit.get("qualifier")),
                       named=bool(alias.search(text)), materials=MATERIAL.findall(text),
                       periods=TIME.findall(text), annual=ANNUAL.findall(text),
                       studies=STUDY.findall(text), proposed=bool(PLAN.search(text)))
