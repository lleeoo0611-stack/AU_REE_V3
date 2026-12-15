"""Locate a selected estimate's dated release from its issuer's unchanged JORC table.

Audit witnesses only. The issuer's quoted release date is not a publisher
timestamp for the captured bytes or an effective date for formal selection.
"""

from dataclasses import asdict
from zoneinfo import ZoneInfo
import re
from unicodedata import normalize

from au_ree_v3.census_display_evidence import source_anchor
from au_ree_v3.census_scoped_restatements import read_jorc_panel
from au_ree_v3.contracts.temporal import HISTORICAL_RESOURCE_PUBLICATION_RULE, TemporalDecision, evaluate_temporal
from au_ree_v3.researcher_resource_rules import DATES, date_receipt, publication_bound
from au_ree_v3.sources import validate_capture_proof, validate_edition_proofs
from au_ree_v3.resource_statement_binding import discover_first_publication_witness, first_publication_upper_bound
from au_ree_v3.resource_statement_text import original_resource_quote
from au_ree_v3.resource_table_binding import original_line_span
from research.census_recovery.evidence_links import explicit_day, folded, printed_notice
from research.census_recovery.statement_review import eligibility

CAPTION = re.compile(r"(.+?) (?:REE )?Mineral Resource Estimate in accordance with the JORC \(2012\) Code", re.I)
CITATION = re.compile(
    r"\bInformation on the REE JORC Mineral Resources? [^.]{1,150}is contained in the ASX "
    r"announcement released on (\d{1,2} [A-Za-z]+ 20\d\d)\. "
    r"The Company confirms that it is not aware of any new information or data that materially affects "
    r"[^.]{1,300}have not been materially modified from the original announcements?\.", re.I,
)
ABN = re.compile(r"\bABN\s*(\d{2}\s?\d{3}\s?\d{3}\s?\d{3})\b", re.I)


def issuer(page):
    numbers = {"".join(number.split()) for number in ABN.findall(page)}
    return numbers.pop() if len(numbers) == 1 else None


def matching_inputs(cells, scope, panel):
    """Keep the existing, single statement and all four class measurements."""
    required = {"mre_cutoff": (panel.cutoff["amount"], panel.cutoff["unit"], panel.cutoff["analyte"])}
    for prefix, (_, (ore, grade, *_)) in zip(("mi", "inf"), panel.rows[:2], strict=True):
        required[prefix + "_ore_mt"] = ore, "Mt"
        required[prefix + "_treo_grade"] = grade, "ppm"
    for field, target in required.items():
        values = cells[field]["entries"]
        if len(values) != 1:
            return False
        item, = values
        value = (item["value"], item["unit"]) if field != "mre_cutoff" else tuple(item["value"].split())
        if (value != target or not scope["statement_id"] or item["statement_id"] != scope["statement_id"]
                or any(item["evidence"][k] != scope["evidence"][k] for k in ("sha256", "page"))):
            return False
    return True


def definition(lines):
    basis = [normalize("NFKC", folded(line)).lstrip("• ") for line in lines]
    definitions = [s for s in basis if s.startswith("Total Rare Earth Oxides (TREO) defined as ")]
    return definitions[0] if len(definitions) == 1 else None


def cited_table(project, doc, scope):
    ev = scope["evidence"]
    page = ev["page"]
    quote = original_resource_quote(doc, page, ev["quote"])
    if not quote or quote.locator != ev["locator"]:
        return
    heading = int(quote.locator.rsplit(" ", 1)[-1]) if re.fullmatch(r"PDF page \d+, line \d+", quote.locator) else 0
    title = CAPTION.fullmatch(quote.text)
    if not heading or not title or not re.search(rf"\b{re.escape(title[1])}\b", project["name"], re.I):
        return
    panel = read_jorc_panel(doc, page, heading)
    if not panel or not matching_inputs(project["cells"], scope, panel):
        return
    after = doc.pages[page-1].splitlines()[heading:]
    body = folded(" ".join(after))
    references = list(CITATION.finditer(body))
    if len(references) != 1 or any(CAPTION.fullmatch(folded(t)) for t in after):
        return
    ref, = references
    citation = original_resource_quote(doc, page, ref[0])
    basis = definition(after)
    if not (citation and basis and "Annual Report" in folded(doc.pages[0])):
        return
    try:
        day = explicit_day(ref[1])
    except ValueError:
        return
    return panel, title[1], day, citation, basis


def compare(original, title, day, report, basis):
    header = printed_notice(original.pages[0])
    if not header or header["day"] != day:
        return
    claim = discover_first_publication_witness(original, title, day)
    if not claim:
        return
    # Only the original named estimate, never a company-wide annual report date.
    titles = [(pg, j) for pg, page in enumerate(original.pages, 1)
              for j, line in enumerate(page.splitlines(), 1)
              if (match := CAPTION.fullmatch(folded(line))) and match[1].casefold() == title.casefold()]
    if len(titles) != 1:
        return
    (pg, j), = titles
    lines = original.pages[pg-1].splitlines()
    panel = read_jorc_panel(original, pg, j)
    if (not panel or definition(lines[j:]) != basis or panel.rows != report.rows
            or panel.columns != report.columns or panel.cutoff != report.cutoff):
        return
    caption = original_line_span(lines, j, pg)
    proof = first_publication_upper_bound(original, {"first_publication": claim, "publication_date": day},
                                          (caption,), effective_date=None)
    if proof:
        return dict(declaration=proof, panel=asdict(panel), notice=header)


def capture_evidence(survey, edition):
    """A compact ledger stores its clock and the immutable capture, not a reconstructed edition."""
    zone = ZoneInfo("Asia/Taipei")
    if "temporal_evidence" in edition:
        return validate_edition_proofs(survey.cas, edition, zone)
    proof = validate_capture_proof(survey.cas, edition["receipt_sha256"], edition["sha256"], zone)
    if proof.evidence_id not in edition["temporal_decision"]["matching_evidence_ids"]:
        raise ValueError("Capture proof differs from the selected temporal decision")
    return (proof,)


def bound_decision(survey, edition, cutoff, day):
    existing = edition["temporal_decision"]
    return evaluate_temporal(
        source_sha256=edition["sha256"], cutoff=cutoff, publication_date=day,
        historical_date_upper_bound=day, historical_bound_publication_rule=HISTORICAL_RESOURCE_PUBLICATION_RULE,
        acquired_at=existing["acquired_at"], reacquired_at=existing["reacquired_at"],
        evidence=capture_evidence(survey, edition),
    ).to_dict()


def originals(survey, pid, cutoff, subject, day, report, basis, identity):
    for h in sorted(survey.editions):
        candidates = [e for e in survey.editions[h] if eligibility(e, pid, h, cutoff)]
        if not candidates:
            continue
        document = survey.document(h)
        if not document or issuer(document.pages[0]) != identity:
            continue
        if not (witness := compare(document, subject, day, report, basis)):
            continue
        clocks = [TemporalDecision(**e["temporal_decision"]) for e in candidates]
        if any(day > publication_bound(td, cutoff)["publication_sort_day"] or td.publication_date not in (None, day) for td in clocks):
            continue
        for edition in sorted(candidates, key=lambda e: e["receipt_sha256"]):
            yield dict(sha256=h, receipt_sha256=edition["receipt_sha256"], url=edition["url"],
                       decision=bound_decision(survey, edition, cutoff, day), **witness)


def parent_ranking(project, title, day, panel, sources, cutoff, survey):
    """A wider government summary can corroborate a release, not date a narrower deposit."""
    from research.census_recovery.resource_feedback import comparison, checked_total, official_tables, project_rows

    parent, sep, narrow = project["name"].partition(" — ")
    holders = [item["value"] for item in project["cells"].get("developer", {}).get("entries", ())]
    if (not sep or title not in narrow or len(holders) != 1
            or not all(parent in candidate["declaration"]["quote"] for candidate in sources)):
        return
    ore, grade = panel.rows[-1][1][:2]
    for ed, pages in official_tables(survey, cutoff):
        h = ed["sha256"]
        clock = publication_bound(TemporalDecision(**ed["temporal_decision"]), cutoff)
        if not clock or ed["temporal_decision"]["source_sha256"] != h:
            continue
        for pg in pages:
            for line, quote, heading, columns, row in project_rows(survey.pages(h)[pg-1], parent):
                checked = checked_total(row, clock["publication_sort_day"])
                if not checked or checked[0] != day or row["owner"] != holders[0]:
                    continue
                result = comparison({k:row[k] for k in ("ore", "grade", "mass")}, ore, grade, "Mt")
                if result and capture_evidence(survey, ed):
                    yield dict(sha256=h, page=pg, line=line, quote=quote, header=heading, columns=columns,
                               reported_resource_date=day, project=parent, usable_as_effective_date=False,
                               temporal_decision_id=clock["temporal_decision_id"], **result)


def read_date(project, scope, cutoff, survey):
    pid, src = project["project_id"], scope["evidence"]
    h = src["sha256"]
    if not src.get("metadata", {}).get("temporal_decision_id"):
        return
    captures = [e for e in survey.editions.get(h, ())
                if eligibility(e, pid, h, cutoff) == src["metadata"].get("temporal_decision_id")]
    if not captures or not (document := survey.document(h)) or not (identity := issuer(document.pages[0])):
        return
    release = cited_table(project, document, scope)
    if not release:
        return
    panel, subject, day, quote, basis = release
    report = captures[0]
    capture_evidence(survey, report)
    temporal = TemporalDecision(**report["temporal_decision"])
    clock = publication_bound(temporal, cutoff)
    if day >= clock["publication_sort_day"]:
        return
    sources = list(originals(survey, pid, cutoff, subject, day, panel, basis, identity))
    if not sources:
        return
    proof = source_anchor(report, page=quote.page, locator=quote.locator, quote=quote.text,
                          published_at=clock["published_at"], temporal_decision_id=temporal.decision_id,
                          rule=DATES, display_only=True, mcda_eligible=False)
    proof.update(clock)
    receipt, error = date_receipt(proof, {}, [proof], cutoff)
    if error or receipt["value"] != "NOT_DISCLOSED":
        return
    return dict(project_id=pid, column_id="mre_date", statement_id=scope["statement_id"],
                issuer_release_date=day, proof=proof, date_receipt=receipt, issuer_abn=identity,
                primary_copies=sources, statement=asdict(panel), treo_definition=basis,
                broader_scope_checks=list(parent_ranking(project, subject, day, panel, sources, cutoff, survey)))


def review(board, survey):
    """Keep the matched statements and C-30 decisions out of the grid and formula inputs."""
    result = []
    for project in board["projects"]:
        cells = project["cells"]
        scopes = cells["mre_scope"]["entries"]
        if len(scopes) != 1 or cells["mre_date"]["entries"] or cells["mre_date"]["status"] != "NO_SOURCE":
            continue
        if trace := read_date(project, scopes[0], board["cutoff"], survey):
            result.append(trace)
    return result


def grade_conflict(panel, lines):
    """Replay selected row locators and use the existing interval arithmetic, never repair by averaging."""
    from au_ree_v3.census_resource_quantity_lanes import grade_weight_envelope
    from au_ree_v3.derivation_math import contained_mass
    from au_ree_v3.derivations import registered_formula
    from au_ree_v3.normalization import reported_interval
    from decimal import Decimal

    rows = panel.get("rows", ())
    if (not rows or (panel.get("assay") or {}).get("unit") != "ppm"
            or (panel.get("ore") or {}).get("unit") != "Mt"):
        return
    for row in rows:
        n = row["line"]
        if not 0 < n <= len(lines) or folded(row["quote"]) != lines[n-1]:
            return
        if not all(row[k]["text"] in lines[n-1].split() for k in ("ore", "grade")):
            return
    labels = tuple(r["role"] for r in rows)
    if labels == ("Indicated", "Inferred", "Indicated+Inferred", "Inferred", "Total"):
        lower, upper = grade_weight_envelope(*([r[k]["text"] for r in rows[:2]] for k in ("ore", "grade")))
        _, lo, hi = reported_interval(rows[2]["grade"]["text"])
        reason = "The deposit subtotal grade conflicts with the class grades at printed precision."
        unit = "ppm"
    elif labels == ("Measured", "Indicated", "Inferred", "Total"):
        factor = registered_formula("contained-treo-from-mt-ppm-v1").factor
        bounds = [contained_mass(reported_interval(r["ore"]["text"]), reported_interval(r["grade"]["text"]),
                                 factor)[1] for r in rows]
        lower, upper = (sum(map(Decimal, col)) for col in zip(*bounds[:-1], strict=True))
        lo, hi = map(Decimal, bounds[-1])
        reason = "Contained TREO from class rows conflicts with the same table's total at printed precision."
        unit = "kt"
    else:
        return
    if lower > hi or upper < lo:
        return dict(primary="I", reason=reason, rows=rows, unit=unit,
                    calculated=[str(lower), str(upper)], printed=[str(lo), str(hi)])


def class_limit(source, field, lines, row):
    meta = source["metadata"]
    if (conflict := grade_conflict(meta.get("panel", {}), lines)):
        return conflict
    before = lines[max(0, row-36):row]
    heading = normalize("NFKC", " ".join(before))
    if meta.get("raw_totals") and "Project Status Owner" in heading and "TREO (kt) date" in heading:
        if not re.search(r"(?i)\b(?:indicated|measured|inferred|cut[- ]?off)\b", heading):
            return dict(primary="J", reason="The ranked government row is a project total without a class breakdown or cutoff.",
                        header=meta["columns"])
    if field.startswith("inf_") and "M+Ind+Inf" in lines[row]:
        if ("Measured" in heading and "Indicated" in heading and "Inferred" not in heading
                and not any("Inferred" in s for s in lines[row+1:])):
            return dict(primary="J", reason="Combined resource heading only. Measured and Indicated are listed, no separate Inferred row on the page.",
                        classes=[s for s in before if re.search(r"\b(?:Measured|Indicated) +\d",s)])
    if not field.endswith(("_treo_grade", "_treo_kt")):
        return
    if re.search(r"\b(?:TREO|REO|REYO|rare earth oxide)\b", heading, re.I):
        return
    if "Nb2O5" in heading and "P2O5" in heading:
        reason = "The selected resource table reports niobium and phosphate, not a TREO assay."
    elif re.search(r"(?i)\b(?:T?HM\d?|total heavy minerals?)\b", heading) and "Zircon" in heading:
        reason = "The selected mineral assemblage and heavy-mineral fraction cannot supply whole-ore TREO."
    else:
        return
    return dict(primary="I", reason=reason, header=[s for s in before if re.search(
        r"(?i)zircon|total heavy|T?HM\d?|Nb2O5|monazite|xenotime", s)])


def material_checks(board, routing, survey):
    """Recheck missing class inputs at the physical locus of each selected ore or scope."""
    selected = {p["project_id"]: p["cells"] for p in board["projects"]}
    result = []
    for gap in routing["cells"]:
        pid, field = gap["project_id"], gap["column_id"]
        cells = selected[pid]
        if (not field.startswith(("mi_", "inf_", "mre_cutoff")) or cells[field]["entries"]
                or len(cells["mre_scope"]["entries"]) != 1):
            continue
        key = field.partition("_")[0] + "_ore_mt"
        entries = cells.get(key, {}).get("entries") or cells["mre_scope"]["entries"]
        if len(entries) != 1:
            continue
        src = entries[0]["evidence"]
        h, pg = src["sha256"], src["page"]
        doc = survey.document(h)
        if not doc or not pg or pg > len(doc.pages) or not src.get("quote"):
            continue
        lines = [folded(t) for t in doc.pages[pg-1].splitlines()]
        hits = [i for i, line in enumerate(lines) if folded(src["quote"]) in line]
        if len(hits) != 1:
            continue
        row, = hits
        if issue := class_limit(src, field, lines, row):
            result.append(dict(project_id=pid, column_id=field, sha256=h, page=pg, line=row+1, quote=lines[row],
                               statement_id=entries[0]["statement_id"], **issue))
    return result
