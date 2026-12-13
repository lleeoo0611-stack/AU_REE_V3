"""Reopen classified resources and keep other editions' reported limits strictly separate."""

from datetime import datetime
from pathlib import Path
import os
import re
import resource
import time
from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.census_resource_quantity_lanes import unique_match, verify_printed_group
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.normalization import reported_interval
from au_ree_v3.observations import digest
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.resource_statement_qualifiers import reported_cutoff_values
from mass_measurements import compute
from mass_panels import panel, coordinates, line, box
from mass_review import notes, recover_anchor
from mass_sources import sources, norm, proof, selected, CLASS, TREO
import inputs as z


CAPTION = re.compile(r"Mineral Resources? as at ([A-Za-z]{3}-\d{2}) \(([^()]+)\):", re.I)
HEAVY = re.compile(r"(\d+(?:\.\d+)?)\s*% (HM|THM|TVHM) cut[- ]off(?: grade)?", re.I)
CLASS_ROW = re.compile(r"^(Measured|Indicated|Inferred|Total) ([0-9][\d,.]*) (\d+(?:\.\d+)?) ")
OUT = Path(os.environ["T"]) / "resource"


def identity(pid, lines):
    project = z.registry[pid]
    aliases = {re.sub(r" Mineral Sands$", "", n, flags=re.I) for n in index_scope_aliases(project)}
    company = norm(project.developer).casefold()
    if not company or not any(l.casefold() == company for l in lines[:10]):
        return None
    return unique_match(
        a
        for a in aliases
        if len(a) >= 4
        and any(l.split("  ")[0].strip().casefold() == a.casefold() for l in lines[:10])
        and any(re.search(r"\b" + re.escape(a) + r" Project\b", t, re.I) for t in lines)
    )


def capture_rows(lines, start):
    """A cutoff belongs to this classified MRE only. Keep malformed units out of arithmetic."""
    panel_rows = []
    for i in range(start, min(start + 14, len(lines))):
        s = norm(lines[i])
        if re.match(r"^(?:Ore Reserves?|Table |Mineral Resources? |Contained )", s, re.I):
            break
        if s:
            panel_rows.append({"line": i + 1, "quote": s})
    matches = [CLASS_ROW.match(x["quote"]) for x in panel_rows]
    rows = [m for m in matches if m]
    if not rows or rows[-1][1] != "Total" or len({m[1] for m in rows}) != len(rows):
        return None
    if not {"Indicated", "Inferred"} <= {m[1] for m in rows}:
        return None
    if not any(re.search(r"Resource Tonnes Total HM\b", x["quote"]) for x in panel_rows):
        return None
    # Check the positional column sums, without assigning an unprinted physical unit.
    try:
        verify_printed_group(rows[-1][2], [m[2] for m in rows[:-1]], ceiling=None)
    except ValueError:
        return None
    return panel_rows


def reported_limit(quote, text):
    raw = unique_match(reported_cutoff_values(quote))
    if raw:
        return raw
    if match := HEAVY.fullmatch(text):
        return dict(kind="GRADE", amount=match[1], analyte=match[2], unit="%", operator="")


def separate_limit(pid, edition, pg, raw, previous, cutoff):
    lines = raw.splitlines()
    authors = [s.strip() for s in lines]
    subject = identity(pid, authors)
    if not subject:
        return None
    heading = unique_match((i, m) for i, t in enumerate(lines) if (m := CAPTION.fullmatch(norm(t))))
    if not heading:
        return None
    j, m = heading
    quote = norm(lines[j])
    clock = publication_bound(TemporalDecision(**edition["temporal_decision"]), cutoff)
    try:
        month = datetime.strptime(m[1], "%b-%y").strftime("%Y-%m")
    except ValueError:
        return None
    original = previous.get("mre_date", {}).get("value", "")
    if not previous.get("mre_scope", {}).get("native_quote") or not original:
        return None
    if not clock or not re.fullmatch(r"\d{4}", original) or not original < month[:4]:
        return None
    if month > clock["publication_sort_day"][:7]:
        return None
    value = reported_limit(quote, m[2])
    rows = capture_rows(lines, j + 1)
    if not rows or not value or value["analyte"] != "HM" or value["unit"] != "%" or value["operator"]:
        return None
    h = edition["sha256"]
    bounds = reported_interval(value["amount"])
    if not 0 < bounds[0] <= 100 or not z.survey.witness(h, pg, quote):
        return None
    native = unique_match(b for b in coordinates(h, pg) if line(b) == quote)
    if not native:
        return None
    scope = f"{subject} Project • {quote}"
    sid = digest([pid, h, pg, scope, month])
    context = dict(alternate_estimate_month=month, unresolved_parent_date=original)
    meta = dict(
        rule="R-CUTOFF-AS-REPORTED",
        scope=scope,
        source_role="SEPARATE_EDITION",
        temporal_decision_id=clock["temporal_decision_id"],
        cutoff=value,
        parent_scope=previous["mre_scope"],
        retained_unknown_year=original,
        issuer=z.registry[pid].developer,
        original_month=m[1],
        project=subject,
        caption_tokens=list(map(box, native)),
        resource_rows=rows,
        quantity_use="Context only. Do not infer ore masses or calculate with this table.",
        display_only=True,
        mcda_eligible=False,
        usable_as_parent_operand=False,
    )
    ev = dict(proof(edition), page=pg, quote=quote, locator=f"PDF page {pg}, line {j + 1}", metadata=meta)
    ev.update(clock)
    item = entry(
        value["amount"],
        "ESTIMATE_CONTEXT",
        ev,
        raw_unit=value["unit"],
        unit=value["unit"],
        basis=value["analyte"],
        scope=scope,
        statement_date=month,
        statement_id=sid,
        native_precision=[str(x) for x in bounds[1:]],
        material="WHOLE_ORE",
        badges=["MULTI_STATEMENT"],
        context=context,
    )
    ambiguity = "分類表噸位單位印為百分比，" if any(x["quote"].startswith("Category (%)") for x in rows) else ""
    return dict(
        project_id=pid,
        column_id="mre_cutoff",
        entry=item,
        method="mass",
        note=f"僅屬 {month} 的原報 HM 截值，{original} 年版仍缺。{ambiguity}隔離該表噸位，不與其他版本混算。",
    )


def reopen(pid, fields, cutoff):
    sel = selected(pid)
    scope = recover_anchor(pid, sel)
    data = unique_match(panel(pid))
    available = {}
    if data:
        data["notes_for_grade"] = notes(pid, data)
        available = compute(pid, data)
    details = []
    candidates = []
    for h, ed in sorted(sources(pid).items()):
        pages = z.survey.pages(h)
        if not pages:
            raise ValueError("Unresolved PDF", h)
        matching = []
        for pg, raw in enumerate(pages, 1):
            if CLASS.search(raw) and TREO.search(raw):
                matching.append(pg)
            if "mre_cutoff" in fields and re.search("Mineral Resources? as at", raw, re.I):
                date_cut = separate_limit(pid, ed, pg, raw, scope, cutoff)
                if date_cut:
                    candidates.append(date_cut)
        details.append(dict(sha256=h, pages=len(pages), category_rare_earth_pages=matching))
    calculations = {
        k: data[k] for k in ("ore_check", "failed", "cross_checks", "narrative") if data and k in data
    }
    return dict(
        sources=details,
        current=scope,
        fields_supported_by_current_arithmetic=sorted(available),
        checks=calculations,
    ), unique_match(candidates)


def run():
    start = time.monotonic()
    baseline = z.read("docs/research/census_candidate_r343.json.gz")
    proof0 = z.read("docs/research/census_evidence_r343.json.gz")
    if baseline["candidate_id"] != proof0["candidate_id"]:
        raise ValueError("Candidate identity mismatch")
    z.pr = {p["project_id"]: p for p in baseline["projects"]}
    jobs = [r for r in proof0["dispositions"] if r["outcome"] == "BLOCKED" and r["method"] == "mass"]
    gains, findings, pages = [], [], {}
    with using_pdf_parse_cache(OUT.parent / "views") as cache:
        z.survey = CensusSourceSurvey(z.editions, z.store.root)
        for pid in sorted({r["project_id"] for r in jobs}):
            fields = {r["column_id"]: r for r in jobs if r["project_id"] == pid}
            info, gain = reopen(pid, fields, proof0["cutoff"])
            pages.update({r["sha256"]: r["pages"] for r in info["sources"]})
            if gain:
                gains.append(gain)
            for f, r in fields.items():
                reason = r["reason"]
                evidence = dict(info)
                if gain and f == gain["column_id"]:
                    reason = gain["note"]
                    evidence["independent_statement"] = gain["entry"]["evidence"]
                findings.append(dict(project_id=pid, column_id=f, reason=reason, evidence=evidence))
        metrics = dict(
            cache.statistics(),
            pdf=len(pages),
            pages=sum(pages.values()),
            fields=len(jobs),
            gains=len(gains),
            seconds=time.monotonic() - start,
            peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )
    for name, obj in (("findings", findings), ("gains", gains), ("metrics", metrics)):
        z.save(OUT / f"{name}.json", obj)
    print(metrics)


if __name__ == "__main__":
    run()
