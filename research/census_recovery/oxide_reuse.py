"""Read whole-project individual oxide grids from earlier ASX annual report captures."""

from pathlib import Path
import os
import re
import resource
import time
from datetime import datetime
from decimal import Decimal
from au_ree_v3.census_public_disclosures import exact_dated_asx_pdf
from au_ree_v3.census_display_evidence import source_anchor
from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_display_recovery import select_readback_items
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.census_discovery import ZONE
from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.observations import digest
from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.sources import ContentStore
from au_ree_v3.normalization import reported_interval
from oxide_distribution import one, single, spans
from oxide_settlement import lineage
from au_ree_v3.census_binding_resources import OXIDE_GROUPS
from au_ree_v3.census_recalculation import GROUPS, calculate
import inputs as z

ROOT = Path(os.environ["T"])
OUT = ROOT / "oxide"
RULE = "annual-resource-oxide-grid-v1"


def typed_grid(lines, page, start, stop):
    head = one(lines, page, r"La2O3\s+CeO2\s+Pr6O11\s+Nd2O3")
    if not head or not start < head.line < stop:
        return
    columns = spans(lines, page, head.line)
    row = single(
        (j, r)
        for j in range(head.line + 1, stop)
        if len(r := spans(lines, page, j)) == len(columns) + 1 and r[0].text.casefold().startswith("infer")
    )
    if not row:
        return
    num, data = row
    category = data[0].text + "".join(lines[num].split())
    if category.casefold() != "inferred":
        return
    positions = {}
    for j, (name, val) in enumerate(zip(columns, data[1:], strict=True)):
        upper = columns[j + 1].start_column if j + 1 < len(columns) else 10000
        if not name.start_column <= val.start_column <= val.end_column < upper:
            return
        heading = "".join(
            "".join(t[name.start_column - 1 : upper - 1].split()) for t in lines[head.line - 1 : num - 1]
        )
        role = re.fullmatch(r"([A-Z][a-z]?\d*O\d+)\(ppm\)", heading)
        if (
            not role
            or role[1] not in TOTAL_REO_15
            or role[1] in positions
            or not re.fullmatch(r"\d+(?:\.\d+)?", val.text)
        ):
            return
        positions[role[1]] = (
            val,
            dict(heading=heading, start=name.to_dict(), unit_lines=[head.line + 1, num - 1]),
        )
    if set(positions) == set(TOTAL_REO_15):
        return positions, lines[num - 1].strip()


def statement(lines, pg):
    cap = one(lines, pg, r"Inferred Mineral Resource individual REO grades")
    if not cap:
        return
    summary = one(lines[: cap.line - 1], pg, r"Inferred Mineral Resource summary for .+\.$")
    jorc = one(lines, pg, r"Mineral Resource is classified in accordance with the JORC Code")
    cut = one(lines, pg, r"Reported above a [\d,]+ ppm \w+ cut-off")
    if not all((cap, summary, jorc, cut)) or not summary.line < jorc.line < cap.line < cut.line:
        return
    name = re.search(r"Table (\d+): (.+) Inferred Mineral Resource", cap.text)
    if not name or name[2] not in summary.text:
        return
    intro = " ".join(" ".join(lines[: summary.line - 1]).split())
    origin = re.search(
        r"A total Inferred Mineral Resource for the "
        + re.escape(name[2])
        + r" Project of ~?([\d.]+)Mt of (?:[A-Za-z -]+) at (\d+)ppm (\w+) for ([\d,]+)t on contained \3 .*?using a cut-off grade of (\d+)ppm \3 \(Table (\d+) and Table (\d+)\)",
        intro,
    )
    if not origin or origin[7] != name[1] or not summary.text.startswith("Table " + origin[6] + ":"):
        return
    if f"{origin[5]} ppm {origin[3]} cut-off" not in cut.text:
        return
    note = " ".join(" ".join(lines[cut.line - 1 : cut.line + 1]).split())
    if set(note.split("=")[-1].replace(" ", "").rstrip(".").split("+")) != set(TOTAL_REO_15):
        return
    quantity = single(
        t
        for j in range(summary.line + 1, jorc.line)
        if (t := spans(lines, pg, j)) and t[0].text == "Inferred"
    )
    if not quantity or [t.text for t in quantity[1:4]] != [origin[5], origin[1], origin[2]]:
        return
    if Decimal(origin[1]) * Decimal(origin[2]) != Decimal(origin[4].replace(",", "")):
        return
    grid = typed_grid(lines, pg, cap.line, cut.line)
    if not grid:
        return
    return (
        name[2],
        origin,
        grid,
        dict(
            header=cap.to_dict(),
            jorc=jorc.to_dict(),
            summary=summary.to_dict(),
            summary_cells=[v.to_dict() for v in quantity],
            whole_project_basis=origin[0],
            definition=note,
            cutoff=dict(value=origin[5], basis=origin[3], anchor=cut.to_dict()),
        ),
    )


def registered(project, subject, text):
    stem = re.sub(r"\s+(?:heavy |light )?(?:rare earths?|ree|project)\b.*", "", project.name, flags=re.I)
    return stem.casefold() == subject.casefold() and project.developer.casefold() in text.casefold()


def sources(cas):
    if (OUT / "pins.json").exists():
        yield from z.read(OUT / "pins.json")
        return
    selection = []
    for folder in os.environ["OXIDE_ARCHIVES"].split(os.pathsep):
        folder = Path(folder)
        receipt = folder / "intake/public_source_intake.json"
        archive = ContentStore(folder / "new-source-cas")
        for d in z.read(receipt)["entries"]:
            h = (d.get("response") or {}).get("sha256")
            if not h or not archive.path(h).is_file() or d["status"] != "FETCHED":
                continue
            if not d["url"].startswith("https://announcements.asx.com.au/asxpdf/"):
                continue
            raw = archive.read(h)
            if not raw.startswith(b"%PDF"):
                continue
            pin = dict(
                source_sha256=cas.put(raw), url=d["url"], intake_sha256=cas.put(receipt.read_bytes())
            )
            selection.append(pin)
    z.save(OUT / "pins.json", selection)
    yield from selection


def estimate_month(pid, subject, origin, reported):
    from oxide_recovery import inputs

    scopes, _, survey = inputs()
    assessor = re.search(r"\([“\"]([A-Z]{2,})[”\"]\)", origin[0])
    if not assessor:
        return
    pattern = (
        r"The "
        + re.escape(assessor[1])
        + r" (\w+ 20\d\d) MRE economic cut-off grade was ≥"
        + re.escape(origin[5])
        + r"\s*$"
    )
    out = {}
    for h, e in sorted(scopes[pid].items()):
        if not e["temporal_decision"].get("publication_date"):
            continue
        pages = survey.pages(h)
        if not pages or subject.casefold() not in " ".join(pages[0].split()).casefold():
            continue
        for pg, page in enumerate(survey.pages(h), 1):
            lines = page.splitlines()
            for j, s in enumerate(lines):
                m = re.search(pattern, s)
                if not m or j + 1 >= len(lines) or "ppm TREO, inclusive of Yttrium" not in lines[j + 1]:
                    continue
                month = datetime.strptime(m[1], "%B %Y").strftime("%Y-%m")
                if reported[:4] == month[:4] and month <= reported[:7]:
                    out.setdefault(
                        month,
                        dict(
                            sha256=h,
                            url=e["url"],
                            page=pg,
                            locator=f"PDF page {pg}, lines {j + 1}-{j + 2}",
                            quote=" ".join((s + " " + lines[j + 1]).split()),
                            time=e["temporal_decision"],
                        ),
                    )
    return single(out.items())


def extract(pid, ed, clock, pg, item):
    subject, origin, (grid, quote), meta = item
    temporal = estimate_month(pid, subject, origin, clock["publication_sort_day"])
    if not temporal:
        return
    month, witness = temporal
    raw_sum = sum(reported_interval(v.text)[0] for v, _ in grid.values())
    anchor = meta["header"]
    identifier = digest([ed["sha256"], pid, anchor, meta["cutoff"]])
    for species, (token, heading) in grid.items():
        val, lo, hi = reported_interval(token.text)
        if not 0 <= val <= Decimal(origin[2]):
            return
        proof = source_anchor(
            ed,
            page=pg,
            quote=quote,
            locator=token.locator,
            **meta,
            rule=RULE,
            material="WHOLE_ORE",
            date_role="CITED_ESTIMATE_MONTH",
            historical_scope=witness,
            oxide_header=heading,
            value_anchor=token.to_dict(),
            temporal_decision_id=clock["temporal_decision_id"],
            intake_sha256=ed["receipt_sha256"],
            printed_species_sum=str(raw_sum),
            reported_total=origin[2],
        )
        value = entry(
            token.text,
            "AS_REPORTED_RESOURCE",
            {**proof, **clock},
            basis=species,
            unit="ppm",
            raw_unit="ppm",
            material="WHOLE_ORE",
            category="INFERRED_ONLY",
            statement_id=identifier,
            statement_date=month,
            context=dict(historical_estimate_month=month),
            native_precision=[str(lo), str(hi)],
            scope=anchor["text"]
            + " · "
            + origin[1]
            + " Mt · "
            + origin[5]
            + " ppm "
            + origin[3]
            + " · "
            + month,
        )
        field = "el_" + species.lower()
        if select_readback_items(field, [value]):
            yield field, lineage(value)


def supplemental(panel, ledger, td, survey, cutoff):
    # Cross-cell controls only. Keep all arithmetic out of the newer project's aggregate fields.
    (pid,) = ledger["project_ids"]
    context = pid, {ledger["sha256"]: ledger}, survey, {ledger["receipt_sha256"]: td}, cutoff
    first = next(iter(panel.values()))
    meta = first["evidence"]["metadata"]
    terms = [reported_interval(item["raw_value"]) for item in panel.values()]
    total = [sum(row) for row in zip(*terms, strict=True)]
    control = reported_interval(meta["reported_total"])
    audit = dict(
        project_id=pid,
        statement_id=first["statement_id"],
        published_total=meta["reported_total"],
        individual_sum=list(map(str, total)),
        published_interval=list(map(str, control[1:])),
        intervals_overlap=max(total[1], control[1]) <= min(total[2], control[2]),
        input_ids=[x["lineage_id"] for x in panel.values()],
        unit="ppm",
        note="按原報逐位精度計，總品位與各項加總區間未交疊時，不採用重算總品位。下列同列合計均僅作算術檢查。",
    )
    for field, names in GROUPS.items():
        if not all(k in panel for k in names):
            continue
        value, proof, extra = calculate(field, [panel[k] for k in names], context)
        audit[field] = lineage(entry(value, "DISPLAY_DERIVATION", proof, **extra))
    return audit


def run():
    begin = time.monotonic()
    cas = ContentStore(ROOT / "cas")
    parent = z.read("docs/research/census_evidence_r343.json.gz")
    missing = {
        (x["project_id"], x["column_id"]) for x in parent["dispositions"] if x["outcome"] == "BLOCKED"
    }
    pages = 0
    gains = []
    records = []
    checks = []
    for pin in sources(cas):
        ed, proof = exact_dated_asx_pdf(cas, pin, ZONE)
        ed["kind"] = "pdf"
        td = evaluate_temporal(
            source_sha256=ed["sha256"],
            cutoff=parent["cutoff"],
            observation_role="DOCUMENT",
            acquired_at=ed["acquired_at"],
            publication_date=proof.public_on,
            evidence=(proof,),
        )
        clock = publication_bound(td, parent["cutoff"])
        if not clock:
            continue
        survey = CensusSourceSurvey([ed], cas.root, research_timezone=ZONE)
        for pg, txt in enumerate(survey.pages(ed["sha256"]), 1):
            pages += 1
            if "individual REO grades" not in txt:
                continue
            item = statement(txt.splitlines(), pg)
            if not item:
                continue
            project = single(x for x in z.registry.values() if registered(x, item[0], txt))
            if not project:
                continue
            pid = project.project_id
            panel = dict(extract(pid, ed, clock, pg, item))
            if len(panel) != len(TOTAL_REO_15):
                continue
            ledger = dict(ed, project_ids=[pid], temporal_decision=td.to_dict())
            records.append(ledger)
            checks.append(supplemental(panel, ledger, td, survey, parent["cutoff"]))
            if len(records) > 1:
                raise ValueError("Distinct archival statements require independent reconciliation")
            z.save(OUT / "panel.json", panel)
            for field, v in panel.items():
                if (pid, field) not in missing:
                    continue
                m = v["evidence"]["metadata"]
                note = (
                    v["statement_date"]
                    + " 歷史全案 Inferred 資源，按年報原表保留個別 ppm。分項列數合計 "
                    + m["printed_species_sum"]
                    + " ppm，與原報 "
                    + m["reported_total"]
                    + " ppm 存在差額，原報註明捨入。未用分項取代總品位或合併新版礦化域。"
                )
                gains.append(dict(project_id=pid, column_id=field, entry=v, method="oxide", note=note))
    z.save(OUT / "arithmetic.json", checks)
    z.save(OUT / "editions.json", records)
    z.save(OUT / "gains.json", gains)
    z.save(
        OUT / "findings.json",
        [
            dict(
                project_id=g["project_id"],
                column_id=g["column_id"],
                reason=g["note"],
                evidence=g["entry"]["evidence"],
            )
            for g in gains
        ],
    )
    z.save(
        OUT / "metrics.json",
        dict(
            gains=len(gains),
            pages=pages,
            elapsed=time.monotonic() - begin,
            max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        ),
    )
    print(pages, [(g["column_id"], g["entry"]["value"]) for g in gains])


if __name__ == "__main__":
    with using_pdf_parse_cache(OUT / "views"):
        run()


def group_measurement(i, field, items, project, scope, survey, proof):
    """A historical distribution is not an ore grade, even when every species is printed."""
    from au_ree_v3.contracts.temporal import TemporalDecision
    from au_ree_v3.census_recalculation import resolved_calculation

    if any(v["evidence"].get("metadata", {}).get("disclosure_count_eligible") is False for v in items):
        raise ValueError("歷史展示限定值不得作為合計輸入。")
    if any(v.get("material") == "REPORTED_TREO_VALUATION_BASKET" for v in items):
        raise ValueError("估值樣本涉及未估區，僅展示原報組成。")
    if len({v["statement_id"] for v in items}) != 1:
        raise ValueError("各項不屬同一聲明。")
    edition = scope.get(items[0]["evidence"]["sha256"])
    if not edition:
        raise ValueError("缺同案原件版本。")
    td = TemporalDecision(**edition["temporal_decision"])
    if items[0]["evidence"]["metadata"].get("rule") == RULE:
        panel = {
            k: v
            for k, c in project["cells"].items()
            if k.startswith("el_")
            for v in c["entries"]
            if v["statement_id"] == items[0]["statement_id"]
        }
        audit = supplemental(panel, edition, td, survey, z.board["cutoff"])
        proof["closure"] = {k: v for k, v in audit.items() if k not in GROUPS}
        if not audit["intervals_overlap"]:
            raise ValueError("同版分項合計與原報總品位的捨入區間未交疊。")
    key = edition.get("display_temporal_key", edition["receipt_sha256"])
    value, ev, detail = resolved_calculation(field, items, (i, scope, survey, {key: td}, z.board["cutoff"]))
    return lineage(entry(value, "DISPLAY_DERIVATION", ev, **detail))


def group_reviews(projects, required, gains, store):
    """Recheck each missing aggregate using raw operands, never an already displayed proxy."""
    from archive_inventory import fresh_editions, verified_documents
    from oxide_exclusions import conflicting_entries
    from itertools import product

    editions = (
        fresh_editions(store.root.parent)
        + list(verified_documents().values())
        + z.editions
        + z.read(OUT / "editions.json")
    )
    survey = CensusSourceSurvey(editions, store.root)
    scopes = {i: {e["sha256"]: e for e in editions if i in e["project_ids"]} for i in projects}
    conflicts = conflicting_entries(scopes, survey)
    results, additions = {}, {}
    for i, f in sorted(required):
        if f not in GROUPS:
            continue
        operands = {
            k: ([gains[i, k]["entry"]] if (i, k) in gains else projects[i]["cells"][k]["entries"])
            for k in GROUPS[f]
        }
        missing = [k for k, values in operands.items() if not values]
        proof = dict(
            missing=missing,
            inputs={k: [v["statement_id"] for v in values] for k, values in operands.items()},
        )
        if missing:
            reason = (
                "同版彙總缺少 "
                + "、".join(k for k, s in zip(OXIDE_GROUPS[f], GROUPS[f], strict=True) if s in missing)
                + "。"
            )
        elif (i, f) in conflicts:
            proof["conflict"] = conflicts[i, f]
            species = conflicts[i, f]["identity"]["chemical_basis"]
            reason = f"同版原報 {species} 的兩處印刷精度區間無交集，不能作為合計輸入。"
        else:
            valid = []
            proof["rejected"] = []
            for items in product(*operands.values()):
                try:
                    valid.append(group_measurement(i, f, items, projects[i], scopes[i], survey, proof))
                except ValueError as exc:
                    proof["rejected"].append(str(exc))
            if len(valid) == 1:
                reason = "同一原報、材料與分母，依原報精度合計。"
                additions[i, f] = dict(
                    project_id=i, column_id=f, method="recalculation", entry=valid[0], note=reason
                )
            else:
                reason = (
                    " ".join(dict.fromkeys(proof["rejected"]))
                    if not valid
                    else "存在多筆合計，缺唯一選用依據。"
                )
        results[i, f] = dict(project_id=i, column_id=f, evidence=proof, reason=reason, lane="aggregates")
    return results, additions
