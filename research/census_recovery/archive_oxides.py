"""Re-read project-level JORC summaries with a printed component grade in running text."""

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
from au_ree_v3.census_public_disclosures import exact_dated_asx_pdf
from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.normalization import reported_interval
from au_ree_v3.observations import digest
from au_ree_v3.source_inventory import CheckedSourceBody, verify_source_edition
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.researcher_resource_rules import date_receipt, publication_bound
from au_ree_v3.resource_statement_text import original_resource_quote

import inputs as z
from oxide_distribution import single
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
    pin = dict(url=ed["url"], source_sha256=ed["sha256"], intake_sha256=ed["receipt_sha256"])
    edition, proof = exact_dated_asx_pdf(store, pin, ZONE)
    td = evaluate_temporal(
        source_sha256=edition["sha256"],
        cutoff=cutoff,
        observation_role="DOCUMENT",
        acquired_at=edition["acquired_at"],
        publication_date=proof.public_on,
        evidence=(proof,),
    )
    clock = publication_bound(td, cutoff)
    if not clock or td.decision_id != ed["temporal_decision"]["decision_id"]:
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
    from archive_inventory import verified_documents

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
            requested = single(
                k for k in TOTAL_REO_15 if re.split(r"\d", k)[0] == re.split(r"\d", species)[0]
            )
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


if __name__ == "__main__":
    with using_pdf_parse_cache(ROOT / "views"):
        run()
