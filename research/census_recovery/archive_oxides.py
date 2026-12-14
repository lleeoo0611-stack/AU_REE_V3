"""Re-read project-level JORC summaries with a printed component grade in running text."""

from collections import Counter, defaultdict
from decimal import Decimal
import os
from pathlib import Path
import re
import resource
import time

from au_ree_v3.census_discovery import ZONE
from au_ree_v3.census_display_evidence import source_anchor
from au_ree_v3.census_display_recovery import select_readback_items
from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from archive_inventory import (
    verify_intake,
    predecessor,
    estimate_fields,
    fresh_editions,
    verified_documents,
)
from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.normalization import reported_interval
from au_ree_v3.observations import digest
from au_ree_v3.source_inventory import CheckedSourceBody, verify_source_edition
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.researcher_resource_rules import date_receipt, publication_bound
from au_ree_v3.resource_statement_text import original_resource_quote

import inputs as z
from oxide_distribution import one, single, spans
from oxide_recovery import record_page
from oxide_unlabelled import unlabelled
from au_ree_v3.resource_table_binding import column_spans_overlap
from oxide_settlement import lineage

ROOT = Path(os.environ["U"])
OLD = Path(os.environ["T"]) / "oxide"
OUT = ROOT / "oxides"
NUM = r"\d+(?:\.\d+)?"
SPECIES = "|".join(TOTAL_REO_15)
GRADE = re.compile(rf"\b({NUM})\s*(%|ppm)\s*({SPECIES})\b(?!\s*\+)")
TOTAL = re.compile(
    r"\bThe (?P<name>[A-Z][\w-]*(?: [A-Z][\w-]*){0,4}) Project hosts JORC "
    r"Indicated and Inferred Resources totall?ing "
    rf"(?P<mt>{NUM}) (?P<mass>million tonnes|Mt) at (?P<grade>{NUM})(?P<unit>%| ppm) TREO, "
    rf"including (?P<raw>{NUM})(?P=unit) (?P<oxide>{SPECIES}) "
    rf"\(comprising (?P<mi>{NUM}) (?P=mass) at (?P<mg>{NUM})(?P=unit) TREO Indicated Resources "
    rf"and (?P<inf>{NUM}) (?P=mass) at (?P<ig>{NUM})(?P=unit) TREO in Inferred Resources\)\."
)


def same_element(formula):
    return single(k for k in TOTAL_REO_15 if re.split(r"\d", k)[0] == re.split(r"\d", formula)[0])


def checks(m):
    """Require both sub-tonnages to close and the reconstructed grade to round as printed."""
    mt, mi, inf, mg, ig, raw = (reported_interval(m[k])[0] for k in ("mt", "mi", "inf", "mg", "ig", "raw"))
    total, low, high = reported_interval(m["grade"])
    if mi <= 0 or inf <= 0 or mi + inf != mt or not 0 < raw <= total:
        return
    weighted = (mi * mg + inf * ig) / mt
    if low <= weighted <= high:
        return dict(tonnes_mt=str(mt), weighted_grade=str(weighted), printed_interval=[str(low), str(high)])


def bind(m, page, doc):
    # Only unambiguous, unrestricted registry names. Do not infer a new project from issuer alone.
    names = [
        p
        for p in z.registry.values()
        if " — " not in p.name
        and re.sub(
            r"\s+(?:(?:Rare Earths?|REE)(?: and \w+)?)?\s*Project$", "", p.name, flags=re.I
        ).casefold()
        == m["name"].casefold()
    ]
    project = single(names)
    if not project:
        return
    witness = single(re.findall(r"(?m)^\s*About ([\w &.-]+?)\s*$", doc.pages[page - 1]))
    if witness and re.search(r"\b" + re.escape(witness.split()[0]) + r"\b", project.developer, re.I):
        return project, witness


def read_summary(m, pg, doc, ed, store, cutoff):
    match = bind(m, pg, doc)
    check = checks(m)
    original = original_resource_quote(doc, pg, m[0])
    if not (
        match
        and check
        and original
        and ed
        and ed["url"].startswith("https://announcements.asx.com.au/asxpdf/")
    ):
        return
    project, issuer = match
    edition, td, clock = dated(ed, store, cutoff)
    if not clock:
        return
    if any(re.search(r"\bcut[ -]?off\b", text, re.I) for text in doc.pages):
        return  # A possible separate threshold requires a statement-level binding.
    proof = source_anchor(
        edition,
        page=pg,
        quote=original.text,
        locator=original.locator,
        rule="jorc-prose-total-component-v1",
        whole_project_basis=original.text,
        issuer=issuer,
        quantity_roles=m.groupdict(),
        arithmetic=check,
        temporal_decision_id=td.decision_id,
        intake_sha256=edition["receipt_sha256"],
        cutoff=None,
        material="WHOLE_ORE",
        cutoff_status="NOT_DISCLOSED_IN_THIS_RELEASE",
    )
    proof.update(clock)
    dates, reason = date_receipt(proof, {}, [{"quote": page} for page in doc.pages], cutoff)
    if reason:
        return
    proof["metadata"]["date_receipt"] = dates
    bound = clock["publication_sort_day"]
    ctx = {"historical_publication_upper_bound": bound}
    _, lo, hi = reported_interval(m["raw"])
    value = entry(
        m["raw"],
        "AS_REPORTED_RESOURCE",
        proof,
        basis=m["oxide"],
        category="TOTAL",
        material="WHOLE_ORE",
        unit=m["unit"].strip(),
        raw_unit=m["unit"].strip(),
        statement_id=digest([project.project_id, edition["sha256"], original.locator, m[0]]),
        native_precision=[str(lo), str(hi)],
        context=ctx,
        scope=f"{m['name']} Project · JORC Indicated + Inferred · {m['mt']} Mt · 歷史 MRE，公告日上界 {bound}，該公告未載截值",
    )
    field = "el_" + m["oxide"].lower()
    if select_readback_items(field, [value]):
        note = "歷史全案原報合計，已核對分類噸位及加權 TREO。公告日僅為估算日上界，未與新版合併或衍生。"
        return dict(
            project_id=project.project_id, column_id=field, method="oxide", entry=lineage(value), note=note
        )


def corroborate(row, ed, doc, store, cutoff):
    """Use the exact project total, both classes AND the individual grade to link an annual restatement."""
    pid = row["project_id"]
    baseline = row["entry"]
    link = baseline["evidence"]
    q = link["metadata"]["quantity_roles"]
    if pid not in ed["project_ids"] or q["unit"] != "%":
        return
    h = ed["sha256"]
    data = [(" ".join(p.split()), i) for i, p in enumerate(doc.pages, 1)]
    t = rf"Table (\d+) [–-] {re.escape(q['name'])} Project, JORC Resource Summary Total"
    table = (
        rf"All resources were estimated using a ({NUM})% \(([\d,]+)ppm\) Total Rare Earths Oxides "
        r"\(TREO\) cut-off, [^.]+\. Total resources are shown in Table (\d+)\. "
        r"Resource Category Tonnes \(mt\) %TREO %Nd2O3-Eq "
        + " ".join(
            rf"{role} {re.escape(q[mass])} {re.escape(q[grade])} {NUM}"
            for role, mass, grade in (
                ("Indicated", "mi", "mg"),
                ("Inferred", "inf", "ig"),
                ("TOTAL", "mt", "grade"),
            )
        )
        + " "
        + t
        + r" The total resource contains ([\d,]+) tonnes of TREO including approximately "
        + r"((?:[\d,]+ tonnes of [A-Z][a-z]?\d*O\d+(?:, | and )?)+) Resources in individual deposits "
    )
    result = single((pg, m) for text, pg in data for m in re.finditer(table, text))
    if not result:
        return
    pg, m = result
    if m[3] != m[4] or reported_interval(m[1])[0] * 10000 != reported_interval(m[2])[0]:
        return
    products = re.findall(r"([\d,]+) tonnes of ([A-Z][a-z]?\d*O\d+)", m[6])
    parts = {chem: raw for raw, chem in products}
    if len(parts) != len(products) or q["oxide"] not in parts:
        return
    weight = reported_interval(q["mt"])[0]
    for name, amount in ((q["raw"], parts[q["oxide"]]), (q["grade"], m[5])):
        _, lo, hi = reported_interval(name)
        if not lo * weight * 10000 <= reported_interval(amount)[0] <= hi * weight * 10000:
            return
    if sum(reported_interval(v)[0] for v in parts.values()) > reported_interval(m[5])[0]:
        return
    verified = verify_source_edition(ed, CheckedSourceBody(store, h, store.read(h)), cutoff, ZONE)
    anchor = original_resource_quote(doc, pg, m[0].strip())
    if verified["status"] != "ELIGIBLE" or not anchor:
        return
    meta = dict(
        rule="jorc-contained-component-restatement-v1",
        temporal_decision_id=verified["decision_id"],
        intake_sha256=ed["receipt_sha256"],
        material="WHOLE_ORE",
        whole_project_basis=m[0].strip(),
        cutoff=dict(amount=m[1], unit="%", analyte="TREO", ppm=m[2]),
        approximate=True,
        reported_species=parts,
        reported_total_t=m[5],
        date_role="MRE_UPPER_BOUND_BY_MATCHING_RELEASE",
        matched_release=link,
    )
    proof = source_anchor(ed, page=pg, quote=anchor.text, locator=anchor.locator, **meta)
    proof.update(
        temporal_check=ed["temporal_decision"],
        published_at_upper_bound=verified["earliest_proven_public_date"],
    )
    for species, amount in parts.items():
        if species not in TOTAL_REO_15 or species == q["oxide"]:
            continue
        _, lo, hi = reported_interval(amount)
        value = entry(
            amount,
            "AS_REPORTED_RESOURCE",
            proof,
            basis=species,
            category="TOTAL",
            material="WHOLE_ORE",
            unit="t",
            raw_unit="tonnes",
            statement_id=baseline["statement_id"],
            context=baseline["context"],
            native_precision=[str(lo), str(hi)],
            scope=baseline["scope"].split("，該公告")[0] + f"，{m[1]}% TREO 截值 · 全案約含量（噸）",
        )
        field = "el_" + species.lower()
        if select_readback_items(field, [value]):
            note = (
                "年報原報歷史全案約含量，核對另一公告之分類噸位、各級及合計品位、分項含量區間。未換算品位。"
            )
            yield dict(project_id=pid, column_id=field, method="oxide", entry=lineage(value), note=note)


def run():
    start = time.monotonic()
    board = z.read("docs/research/census_candidate_r344.json.gz")
    missing = {
        (p["project_id"], field)
        for p in board["projects"]
        for field, cell in p["cells"].items()
        if field.startswith("el_") and cell["status"] not in ("PRESENT", "NOT_APPLICABLE")
    }

    editions = {
        e["sha256"]: e for e in z.editions + list(verified_documents().values()) if e["kind"] == "pdf"
    }
    archive = z.read(OLD / "inventory.json")
    keys = sorted(set(archive) | set(editions))
    store = z.ContentStore(ROOT / "cas")
    for h, path in archive.items():
        if not store.path(h).is_file() and store.put(Path(path).read_bytes()) != h:
            raise ValueError("Historical PDF SHA mismatch")
    survey = CensusSourceSurvey([dict(sha256=h, kind="pdf", project_ids=[]) for h in keys], store.root)
    metrics = dict(
        archive=len(archive), pdf=len(keys), pages=0, component_pages=0, summary_hits=0, unreadable=[]
    )
    gains = []
    for h in keys:
        doc = survey.document(h)
        if not doc:
            metrics["unreadable"].append(h)
            continue
        metrics["pages"] += len(doc.pages)
        for pg, page in enumerate(doc.pages, 1):
            if not GRADE.search(page):
                continue
            metrics["component_pages"] += 1
            for m in TOTAL.finditer(" ".join(page.split())):
                metrics["summary_hits"] += 1
                row = read_summary(m, pg, doc, editions.get(h), store, board["cutoff"])
                if row and (row["project_id"], row["column_id"]) in missing:
                    gains.append(row)
    for item in gains.copy():
        for ed in z.read(z.W / "oxide/captures.json"):
            if item["project_id"] not in ed["project_ids"] or ed["sha256"] not in editions:
                continue
            for extra in corroborate(item, ed, survey.document(ed["sha256"]), store, board["cutoff"]):
                if (extra["project_id"], extra["column_id"]) in missing:
                    gains.append(extra)
    if len({(g["project_id"], g["column_id"]) for g in gains}) != len(gains):
        raise ValueError("Reconcile multiple historical statements before display")
    z.save(OUT / "gains.json", gains)
    findings = [
        dict(
            project_id=r["project_id"],
            column_id=r["column_id"],
            evidence=r["entry"]["evidence"],
            reason=r["note"],
        )
        for r in gains
    ]
    reviewed = {(r["project_id"], r["column_id"]) for r in findings}
    for r in gains:
        proof = r["entry"]["evidence"]
        for species, amount in proof["metadata"].get("reported_species", {}).items():
            requested = same_element(species)
            if not requested or requested == species:
                continue
            key = r["project_id"], "el_" + requested.lower()
            if key in missing and key not in reviewed:
                reviewed.add(key)
                reason = f"該歷史全案表原報約 {amount} t {species}。與欄位 {requested} 氧化態不同，未換算或填入。"
                findings.append(dict(project_id=key[0], column_id=key[1], evidence=proof, reason=reason))
    z.save(OUT / "findings.json", findings)
    metrics.update(
        reviewed=len(findings),
        gains=len(gains),
        elapsed=time.monotonic() - start,
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(OUT / "metrics.json", metrics)
    print(metrics)


def dated(ed, store, cutoff):
    original = ed["temporal_decision"]["cutoff"]
    if original > cutoff:
        raise ValueError("Decision after study cutoff")
    edition = verify_intake(store, ed, original)
    td = TemporalDecision(**edition["temporal_decision"])
    clock = publication_bound(td, cutoff)
    if not clock or not td.publication_date:
        raise ValueError("Missing ASX publication date")
    return edition, td, clock


def basket_grid(lines, pg, head, caption):
    """Bind the percentage column only. Control the two different price columns independently."""
    header = spans(lines, pg, head.line)
    if [c.text for c in header[:2]] != ["REOxide", "% of TREO"]:
        return
    rows = {}
    totals = []
    for n in range(head.line + 1, caption.line):
        row = spans(lines, pg, n)
        if len(row) == 2 and all(re.fullmatch(NUM, c.text) for c in row):
            totals.append(row)
        if len(row) != len(header) or not row or row[0].text not in TOTAL_REO_15:
            continue
        label, share, *prices = row
        if (
            label.text in rows
            or not column_spans_overlap(label, header[0])
            or not column_spans_overlap(share, header[1])
            or not re.fullmatch(NUM + "%", share.text)
            or not all(re.fullmatch(NUM, p.text) for p in prices)
        ):
            return
        rows[label.text] = row
    if set(rows) != set(TOTAL_REO_15) or len(totals) != 1 or len(header) != 6:
        return
    expected = ["100", *(p.text for p in totals[0])]
    controls = []
    for i, ref in zip((1, 4, 5), expected, strict=True):
        intervals = [reported_interval(row[i].text.rstrip("%")) for row in rows.values()]
        value, low, high = map(sum, zip(*intervals, strict=True))
        if not low <= Decimal(ref) <= high:
            return
        controls.append(dict(printed=ref, sum=str(value), low=str(low), high=str(high)))
    return rows, controls


def unique_text(doc, pattern):
    matches = (
        original_resource_quote(doc, pg, m[0])
        for pg, text in enumerate(doc.pages, 1)
        for m in re.finditer(pattern, " ".join(text.split()))
    )
    q = single(matches)
    if q:
        return dict(page=q.page, quote=q.text, locator=q.locator)


def basket_context(doc, project, controls, number):
    # Identify the valuation used by the issuer, including the sampling area outside the MRE.
    prices = [re.escape(c["printed"]) for c in controls[1:]]
    link = unique_text(
        doc,
        r"The basket value of the contained TREO in the Indicated and Inferred Resources is US\$"
        + prices[0]
        + r"/kg .{1,300}?this same basket of REO is valued at US\$"
        + prices[1]
        + "/kg",
    )
    basis = unique_text(doc, r"A composite REE grade, .{1,200}?see Table " + number + r"\)")
    outside = unique_text(doc, r"an additional grid at [^,.]+ remains to be estimated")
    units = unique_text(
        doc,
        r"RESOURCE Mass Average Contained(?: Contained){3} Grade TREO .{1,100}? TREO Tonnes PPM Kg Tonnes Tonnes Tonnes",
    )
    if not (link and basis and outside and units):
        return
    totals, statements = [], set()
    for role, key in (("INDICATED", "mi"), ("INFERRED", "inf")):
        row = unique_text(doc, rf"TOTAL {role} RESOURCES [\d,]+ [\d.]+ [\d,]+")
        if not row or row["page"] != units["page"]:
            return
        values = [Decimal(v.replace(",", "")) for v in row["quote"].split()[-3:]]
        for quantity, unit, scale, value in zip(
            ("ore_mt", "treo_grade", "treo_kt"), ("Mt", "ppm", "kt"), (10**6, 1, 10**6), values, strict=True
        ):
            item = single(project["cells"][key + "_" + quantity]["entries"])
            if (
                not item
                or item["unit"] != unit
                or item["category"] != role + "_ONLY"
                or Decimal(item["value"]) * scale != value
            ):
                return
            statements.add(item["statement_id"])
        totals.append(row)
    if len(statements) != 1 or not all(statements):
        return
    return dict(
        interpretation_anchor=link,
        model=basis,
        excluded_from_estimate=outside,
        totals=totals,
        original_units=units,
        resource_statement_id=statements.pop(),
    )


def basket_gains(ed, doc, project, pg, cutoff, store):
    lines = doc.pages[pg - 1].splitlines()
    head = one(lines, pg, r"^\s*REOxide\s+% of TREO\s+FOB")
    caption = one(lines, pg, r"^\s*Table\s*\d+\s*[-–] Average Element Distributions and Basket price")
    if not head or not caption or caption.line >= len(lines):
        return
    name = re.search(r"\((.+?) distribution\)", lines[caption.line])
    samples = one(lines[head.line - 1 : caption.line], pg, r"\d+ aircore")
    if not name or not project["name"].startswith(name[1] + " ") or not samples:
        return
    bound = single(
        v for v in project["cells"]["mre_cutoff"]["entries"] if v["evidence"].get("sha256") == ed["sha256"]
    )
    if not bound or not original_resource_quote(doc, bound["evidence"]["page"], bound["evidence"]["quote"]):
        return
    grid = basket_grid(lines, pg, head, caption)
    if not grid:
        return
    rows, controls = grid
    context = basket_context(doc, project, controls, re.search(r"\d+", caption.text)[0])
    if not context:
        return
    edition, decision, clock = dated(ed, store, cutoff)
    title = " ".join((caption.text + " " + lines[caption.line]).split())
    scope = (
        name[1] + " · " + lines[caption.line].strip() + " · " + re.search(r"\d+ aircore", samples.text)[0]
    )
    label = "歷史估值籃子，含未估區樣本，非原礦品位"
    date = clock["publication_sort_day"]
    statement = digest([ed["sha256"], pg, title, "valuation basket"])
    for species, row in rows.items():
        token = row[1]
        amount = token.text.rstrip("%")
        _, lo, hi = reported_interval(amount)
        material = "REPORTED_TREO_VALUATION_BASKET"
        proof = source_anchor(
            edition,
            page=pg,
            quote=lines[token.line - 1].strip(),
            locator=token.locator,
            temporal_decision_id=decision.decision_id,
            intake_sha256=ed["receipt_sha256"],
            rule="resource-valuation-basket-v1",
            unit_label="% of TREO",
            material=material,
            table_anchor=title,
            header_anchor=" ".join(" ".join(lines[head.line - 1 : head.line + 3]).split()),
            controls=controls,
            cutoff=bound["evidence"]["metadata"]["cutoff"],
            estimate_anchor=bound["evidence"]["locator"],
            display_only=True,
            disclosure_count_eligible=False,
            mcda_eligible=False,
            **context,
        )
        proof.update(clock)
        item = entry(
            amount,
            "AS_REPORTED_RESOURCE",
            proof,
            basis=species,
            material=material,
            raw_unit="%",
            unit="% of TREO",
            category="TOTAL_UNSPECIFIED",
            statement_id=statement,
            context=dict(valuation_basket_label=label, historical_publication_upper_bound=date),
            native_precision=[str(lo), str(hi)],
            scope=f"{scope} · {label} · 公告日上界 {date}",
        )
        field = "el_" + species.lower()
        if select_readback_items(field, [item]):
            yield dict(
                project_id=project["project_id"],
                column_id=field,
                entry=lineage(item),
                method="oxide",
                note=label + "。兩組估值總額與資源章節一致。成分欄按原報樣本平均展示，禁止推算資源含量。",
            )


REASONS = {
    "CHEMISTRY": "原報合計使用不同氧化態。須取得目標物種原始值，不能套用其他物種的含量。",
    "UNIT": "資源合計列有該物種原報數字，但表頭未載該分項單位，不能套用相鄰 TREO 的單位。",
    "DRILL": "查到鑽孔或區間化驗表，未綁定同物種全案估算數值。需有分類及合計的資源表。",
    "PRODUCT": "查到精礦或產品分項，未綁定同物種資源估算值。需同資源範圍的原報組成。",
    "DEFINITION": "有物種定義或換算係數，未綁定同範圍、含單位的資源分項。",
    "PRICE": "有物種價格資料，未綁定估算採用的組成百分比或資源分項。",
    "UNBOUND": "有物種文字，仍缺可連至資源估算且單位明確的個別分項。",
    "NONE": "已綁定原件的原生文字未定位該化學式，需補分項表或查圖像。",
}


def page_role(text, report):
    # These are page-level search leads only. No grade is inferred from a mention.
    if re.search(r"\b(?:BHID|drill\s*hole ID|Sample[_ ]ID|Hole[_ ]ID)\b", text, re.I):
        return "DRILL"
    if "PRODUCT" in report["mentions"] or re.search(r"\b(?:REEC|monazite concentrate)\b", text, re.I):
        return "PRODUCT"
    if "DEFINITION" in report["mentions"] or re.search(r"(?:\+\s*(?:La2O3|Dy2O3)|\b1\.17[23])", text):
        return "DEFINITION"
    if re.search(r"\b(?:price assumptions|price deck|FOB prices)\b", text, re.I):
        return "PRICE"
    return "UNBOUND"


def screen(doc, pid, report, role, fields, hits):
    pg = report["page"]
    text = doc.pages[pg - 1]
    panel = unlabelled(text.splitlines(), pg, z.registry[pid]) if "Grand Total" in text else None
    for formula in report["species"]:
        key = pid, "el_" + formula.lower()
        if key not in fields:
            continue
        item = panel and panel["fields"].get(formula)
        witness = item or next((r for r in report["rows"] if formula.lower() in r["label"].lower()), None)
        hits[key].append((doc.source_sha256, pg, "UNIT" if item else role, witness))


def project_evidence(projects, selected):
    for pid in sorted(selected):
        for cell in projects[pid]["cells"].values():
            for item in cell["entries"]:
                if item["evidence"].get("sha256"):
                    yield pid, item["evidence"]


def project_inventory(root, projects, selected):
    assigned = defaultdict(set)
    for pid, proof in project_evidence(projects, selected):
        assigned[proof["sha256"]].add(pid)
    fresh = fresh_editions(root)
    editions = {}
    for e in z.editions + list(verified_documents().values()) + z.read(z.W / "oxide/captures.json") + fresh:
        if e["kind"] == "pdf" and e["temporal_decision"]["status"] == "ELIGIBLE":
            h = e["sha256"]
            assigned[h].update(e["project_ids"])
            editions.setdefault(h, e)
    return assigned, editions, len(fresh)


def inspect_documents(root, store, projects, fields, cutoff):
    selected = {pid for pid, _ in fields}
    assigned, editions, fresh = project_inventory(root, projects, selected)
    survey = CensusSourceSurvey(editions.values(), store.root, research_timezone=ZONE)
    scans, hits, gains = defaultdict(dict), defaultdict(list), {}
    total = 0
    for h, ed in sorted(editions.items()):
        pages = survey.pages(h)
        total += len(pages)
        ids = assigned[h] & selected
        for pid in ids:
            scans[pid][h] = len(pages)
        for pg, text in enumerate(pages, 1):
            if re.search(r"REOxide\s+% of TREO", text) and ed["url"].startswith(
                "https://announcements.asx.com.au/asxpdf/"
            ):
                for pid in ids:
                    for g in basket_gains(ed, survey.document(h), projects[pid], pg, cutoff, store):
                        key = pid, g["column_id"]
                        if key in gains:
                            raise ValueError("Conflicting basket versions require reconciliation")
                        if key in fields:
                            gains[key] = g
            if not ids or not (report := record_page(text, pg)):
                continue
            role = page_role(text, report)
            for pid in sorted(ids):
                screen(survey.document(h), pid, report, role, fields, hits)
    record_alternatives(selected, projects, editions, fields, survey, hits)
    stats = dict(pdf=len(editions), pages=total, fresh_receipts=fresh, projects=len(scans))
    return gains, scans, hits, stats


def record_alternatives(selected, projects, editions, fields, survey, hits):
    for pid, proof in project_evidence(projects, selected):
        species = proof.get("metadata", {}).get("reported_species")
        if not isinstance(species, dict) or not species:
            continue
        h, pg = proof["sha256"], proof["page"]
        if h not in editions or not original_resource_quote(survey.document(h), pg, proof["quote"]):
            continue
        for raw, amount in species.items():
            alt = same_element(raw)
            if not alt or raw == alt or (pid, "el_" + alt.lower()) not in fields:
                continue
            item = (h, pg, "CHEMISTRY", dict(species=raw, token=amount, locator=proof["locator"]))
            results = hits[pid, "el_" + alt.lower()]
            if item not in results:
                results.append(item)


def review_panels(root):
    """Search project-linked originals once, retaining non-qualifying locations apart from observed values."""
    start = time.monotonic()
    store = z.ContentStore(root / "cas")
    board = predecessor(root)
    fields = estimate_fields("el_")
    projects = {p["project_id"]: p for p in board["projects"]}
    gains, scans, hits, metrics = inspect_documents(root, store, projects, fields, board["cutoff"])
    findings = []
    blocks = Counter()
    for key in sorted(fields):
        pid, field = key
        if key in gains:
            why = gains[key]["note"]
            proof = gains[key]["entry"]["evidence"]
        else:
            pages = hits.get(key, [])
            example = min(pages, key=lambda x: tuple(REASONS).index(x[2]), default=None)
            role = example[2] if example else "NONE"
            blocks[role] += 1
            why = REASONS[role]
            if role == "CHEMISTRY":
                why += f"原表 {example[3]['species']} 與本欄 {field[3:]} 不同。"
            proof = dict(
                scope_pages=scans[pid],
                species_pages=[p[:3] for p in pages],
                example=example,
                species=field[3:],
                review="native-oxide-and-basket-v1",
            )
        findings.append(dict(project_id=pid, column_id=field, evidence=proof, reason=why))
    metrics.update(
        reviewed=len(fields),
        gains=len(gains),
        page_leads=blocks,
        elapsed=time.monotonic() - start,
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    z.save(root / "oxides/gains.json", list(gains.values()))
    z.save(root / "oxides/findings.json", findings)
    z.save(root / "oxides/metrics.json", metrics)
    print(metrics)


if __name__ == "__main__":
    work = Path(os.environ.get("V", ROOT))
    with using_pdf_parse_cache(work / "views"):
        if work == ROOT:
            run()
        else:
            review_panels(work)


def local_oxide_roles(raw, page, fields, previous=""):
    """Classify only the printed occurrence. An adjacent quantity is still a lead, never a grade."""
    from binding_review import oxide_context
    from oxide_recovery import species, digits, formulas, product, test
    from au_ree_v3.resource_table_binding import candidate_numeric_spans

    lines = raw.splitlines()
    for n, line in enumerate(lines, 1):
        text = line.translate(digits)
        matches = [m for m in species.finditer(text) if "el_" + m[0].lower() in fields]
        if not matches:
            continue
        spans = candidate_numeric_spans(text, page, n)
        for m in matches:
            value = adjacent_quantity(text, m)
            nearby = " ".join(lines[max(0, n-5):n])
            role = occurrence_role(text, m, value, formulas, product, test, nearby)
            context = oxide_context(lines, n-1, previous, page) if value and role == "local value and unit" else None
            if context:
                role = context["role"]
            yield dict(context_anchor=context, page=page, line=n, fields=["el_" + m[0].lower()], quote=line,
                       role=role, offset=[m.start(), m.end()], quantity=value,
                       numeric_positions=[x.to_dict() for x in spans],
                       issue="FIELD_BINDING_UNBOUND" if value else "COLUMN_ROLE")


def adjacent_quantity(text, m):
    """Retain the direction and extent of a literal pair, rejecting combined analytes."""
    head, tail = text[:m.start()], text[m.end():]
    if re.search(r"[+−–-]\s*$", head) or re.match(r"\s*[+−–-]", tail):
        return
    num = r"(?P<raw>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?P<unit>ppm|%)(?!\w)"
    before = re.search(r"(?<![\w.,+−-])" + num + r"\s*$", head, re.I)
    after = re.match(r"\s*[:=]?\s*" + num, tail, re.I)
    if bool(before) == bool(after):
        return
    reading = before or after
    pos = reading.start("raw") + (0 if before else m.end())
    return dict(**reading.groupdict(), start=pos, end=pos + len(reading["raw"]))


def occurrence_role(text, match, value, formulas, product, test, nearby):
    if re.search(r"(?i)\b(?:FOB|USD|price|valuation)\b|\$", text):
        return "price"
    if re.search(r"(?i)cut[ -]?off|top[ -]?cut|capping", nearby) or re.search(r"[<>≥≤]\s*\d", text):
        return "threshold"
    if product.search(text):
        return "product"
    if test.search(text) or re.search(r"(?i)rock chip|surface samples?|recovery of|highest.grade stream|intersections?", nearby):
        return "sample or process"
    if formulas.search(text) or re.search(r"\+\s*$", text[:match.start()]) or re.match(r"(?i)\s*(?:\+|and \w+\d.*together)", text[match.end():]):
        return "formula or sum"
    return "local value and unit" if value else "species label"
