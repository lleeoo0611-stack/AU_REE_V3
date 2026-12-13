"""Read selected scope and independent aggregate evidence before class arithmetic."""

import re
from functools import lru_cache
from decimal import Decimal as D
from au_ree_v3.census_class_disclosure import inferred_only_evidence
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.issuer_status import index_scope_aliases
from mass_sources import selected, sources, norm, proof, ref, row, NOTE, CLASS, TREO, TECH, CUTOFF
from mass_panels import unique_match, coordinates, line, box
import inputs as z


def table_basis(body):
    keep = []
    for n, s in enumerate(body.splitlines(), 1):
        t = norm(s)
        if (
            CLASS.search(t)
            or TECH.search(t)
            or TREO.search(t)
            or CUTOFF.search(t)
            or "M+Ind+Inf" in t
            or re.search(
                r"^(TOTAL|Table \d)|^(Classification|Category|Resource) |estimate|Category|In[ -]situ|[A-Z]\w+ Mineral Resources",
                t,
                re.I,
            )
        ):
            keep.append(row(n, t))
    return keep


def recover_anchor(pid, scope):
    ed = sources(pid)
    loaded = {}
    for field, item in scope.items():
        ev = item["evidence"]
        h, pg = ev.get("sha256"), ev.get("page")
        if not h or not pg:
            continue
        doc = z.survey.document(h) if h in ed else z.survey.cache.pdf(z.store.read(h), h)
        q = norm(ev.get("quote", ""))
        same = bool(q and q in norm(doc.pages[pg - 1]))
        loaded[field] = dict(
            sha256=h,
            page=pg,
            url=ev.get("url"),
            quote=q,
            locator=ev.get("locator"),
            value=item["value"],
            statement_id=item["statement_id"],
            native_quote=same,
            linked_role="current-eligible" if h in ed else "preserved-cross-check-only",
            temporal_decision_id=(ev.get("metadata") or {}).get("temporal_decision_id"),
        )
    return loaded


def exclusive_class(pid, sel):
    fields = {k: c["entries"] for k, c in z.pr[pid]["cells"].items()}
    previous = inferred_only_evidence(fields, z.registry[pid], z.survey)
    if previous:
        return previous
    ore = sel.get("inf_ore_mt")
    if not ore or any(k.startswith("mi_") for k in sel) or ore.get("category") != "INFERRED_ONLY":
        return
    ev = ore["evidence"]
    pg = ev["page"]
    h = ev["sha256"]
    if sel["mre_scope"]["evidence"]["sha256"] != h or h not in sources(pid):
        return
    doc = z.survey.document(h)
    lines = doc.pages[pg - 1].splitlines()
    alias = tuple(a.casefold() for a in index_scope_aliases(z.registry[pid]) if len(a) > 3)
    for i, s in enumerate(lines, 1):
        if not re.match(r"^Table\s+\d+[.:]", norm(s)) or "mineral resource" not in s.lower():
            continue
        if not any(a in s.casefold() for a in alias):
            continue
        stop = next((j for j, t in enumerate(lines[i:], i) if re.match(r"^Table\s+\d+[.:]", norm(t))), len(lines))
        body = norm(" ".join(lines[i - 1 : stop]))
        if re.search(r"\b(?:measured|indicated)\b", body, re.I):
            continue
        header = unique_match(
            (j, norm(t))
            for j, t in enumerate(lines[i - 1 : stop], i)
            if re.search(r"Inferred Mineral Resource Estimate|^Inferred\s+M\s*Tonnes", norm(t), re.I)
        )
        if not header or norm(ev["quote"]) not in body or ore["raw_value"] not in ev["quote"]:
            continue
        amounts = [
            (n, v)
            for n, band in enumerate(coordinates(h, pg))
            for v in band
            if v.text == ore["raw_value"] and any(w.text in ("TOTAL", ore["raw_value"]) for w in band)
        ]
        if not amounts:
            continue
        edition = sources(pid)[h]
        return dict(
            **proof(edition),
            page=pg,
            quote=norm(s),
            locator=f"PDF page {pg}, line {i}",
            declaration=dict(line=header[0], quote=header[1]),
            ore_witness=ev["quote"],
            ore_bbox=[box(v) for n, v in amounts],
            field="inf_ore_mt",
            scope=sel["mre_scope"]["value"],
            statement_id=ore["statement_id"],
            category="INFERRED_ONLY",
            rule="R-MI-NA-INFERRED-ONLY",
        )


def notes(pid, data):
    anchor = selected(pid)["mre_scope"]["evidence"]
    h = anchor["sha256"]
    doc = z.survey.document(h)
    if not data["assay"]:
        return []
    value = data["rows"][-1]["grade"]["text"]
    unit = data["assay"]["unit"]
    match_grade = re.compile(
        r"(?<![+A-Z])\b"
        + re.escape(data["assay"]["chemical_label"])
        + r"\s+"
        + re.escape(value)
        + r"\s*"
        + re.escape(unit)
        + r"\s+([\d,]+)\b"
    )
    hits = []
    selected_subject = anchor.get("metadata", {}).get("scope_witness", "")
    subject = re.search(r"MINERAL RESOURCE STATEMENT\s*[–—-]\s*(.+)", selected_subject, re.I)
    selector = selected(pid)
    names = tuple(index_scope_aliases(z.registry[pid])) + ((subject[1],) if subject else ())
    for n, b in enumerate(doc.pages, 1):
        if not NOTE.search(b) or not any(s.casefold() in norm(b).casefold() for s in names if len(s) > 3):
            continue
        if selector["mre_cutoff"]["value"] not in norm(b) or not any(
            y in b for y in re.findall(r"20\d\d", selector["mre_date"]["value"])
        ):
            continue
        for l, s in enumerate(b.splitlines(), 1):
            if not match_grade.match(norm(s)):
                continue
            foot = [row(i, t) for i, t in enumerate(b.splitlines(), 1) if NOTE.search(t)]
            if not foot or not re.search(r"(rounded|rounding)", norm(b), re.I):
                continue
            hits.append(dict(page=n, **row(l, s), notes=foot))
    return hits


def additional(pid, ed):
    extras = []
    for t in ref(pid):
        h, pg = t["sha256"], t["page"]
        if h not in ed:
            continue
        page = z.survey.pages(h)[pg - 1]
        keep = [
            row(n, l)
            for n, l in enumerate(page.splitlines(), 1)
            if re.search(
                r"\b(?:Resources? as at|Measured and Indicated Resource|TREO Cut-off|Rounding|Updated.*[Rr]esource)\b",
                l,
                re.I,
            )
        ]
        extra = dict(**proof(ed[h]), page=pg, ref=t["ref"], rows=keep)
        if h != selected(pid)["mre_scope"]["evidence"]["sha256"]:
            extra.update(
                same_edition=False,
                columns=table_basis(page),
                purpose="Version comparison only, no mixing of estimates.",
            )
        extras.append(extra)
    return extras


def context(pid, reading):
    sel = selected(pid)
    ed = sources(pid)
    current = sel["mre_scope"]
    proof0 = current["evidence"]
    h, pg = proof0["sha256"], proof0["page"]
    edition = ed[h]
    clock = publication_bound(TemporalDecision(**edition["temporal_decision"]), z.ev["cutoff"])
    body = z.survey.pages(h)[pg - 1]
    traces = [{k: v for k, v in d.items() if k != "witness"} for d in reading]
    same_source = [s for s in reading if s["sha256"] == h]
    related = []
    for e in same_source:
        related.extend(
            x
            for x in e.get("witness", [])
            if x["page"] != pg
            and re.search(
                r"\bMeasured and Indicated Resource|content in the HM|reported as a percentage|in[- ]situ TREO|cut[- ]off grade|tonnes are derived from|rounded and may not sum",
                x["quote"],
                re.I,
            )
        )
    return dict(
        **proof(edition),
        page=pg,
        quote=proof0["quote"],
        locator=proof0["locator"],
        selected_scope=current["value"],
        use="Census display only",
        cutoff=z.ev["cutoff"],
        publication=clock,
        scope_and_version=recover_anchor(pid, sel),
        physical_page_review=table_basis(body),
        other_statements=additional(pid, ed),
        referred_witnesses=related,
        survey=traces,
        method="Examine classified rows, header geometry, units, denominator and estimate boundaries in the registered PDF corpus. Historical-only reference documents are cross-checks, never substituted.",
    )
