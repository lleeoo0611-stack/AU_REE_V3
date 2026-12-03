"""Bind paired oxide grade and TREO-share columns in a scoped original estimate."""

from decimal import Decimal
from itertools import pairwise
import re

from .census_display_evidence import display_temporal, source_anchor
from .comparability import TOTAL_REO_15
from .normalization import reported_interval
from .observations import NUMBER, digest
from .resource_statement_text import original_resource_quote, registered_resource_scope
from .resource_table_binding import column_spans_overlap, is_numbered_table_caption, layout_line_spans, original_line_span

_LINK = r" at (?P<cutoff>\d+(?:\.\d+)?)% cut[- ]off[;,] for full results refer to Appendix (?P<appendix>\d+)\.?$"
_PRIMARY = re.compile(r"^Table \d+: (?P<scope>.+?) Mineral Resource" + _LINK, re.I)
_PAIRED = re.compile(r"^Table \d+: (?P<scope>.+?) Magnet(?:ic)? Rare Earth assemblage" + _LINK, re.I)
_IN_SITU = re.compile(r"^In[- ]Situ Grades\s*[-–—:]\s*Magnetic Rare Earth Oxides$", re.I)
_OXIDES = {item.lower(): item for item in TOTAL_REO_15}
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_RULE = "census-paired-in-situ-oxide-grades-v1"


def _linked_cutoff(entries, primary, edition, document):
    scope = re.compile(rf"^Appendix {primary['appendix']}: {re.escape(primary['scope'])} (?:Maiden )?Mineral Resource Estimate$", re.I)
    matches = []
    for item in entries.get("mre_cutoff", ()):
        proof = item["evidence"]
        cutoff = proof.get("metadata", {}).get("cutoff", {})
        amount = cutoff.get("amount", "")
        if (proof["sha256"] == edition["sha256"] and proof["page"] and scope.fullmatch(item["scope"])
                and cutoff.get("unit") == "%" and cutoff.get("analyte", "").casefold() == "total heavy minerals (hm)"
                and re.fullmatch(r"\d+(?:\.\d+)?", amount) and Decimal(amount) == Decimal(primary["cutoff"])
                and original_resource_quote(document, proof["page"], proof["quote"])):
            matches.append(proof)
    return matches[0] if len(matches) == 1 else None


def _center(span):
    return (span.start_column + span.end_column) / 2


def _grade_columns(headings, units, row):
    oxides = [part for part in headings if part.text.translate(_SUBSCRIPTS).casefold() in _OXIDES]
    pairs = [(grade, share) for grade, share in pairwise(units)
             if (grade.text.casefold(), share.text.casefold()) == ("ppm", "% treo")]
    if len(pairs) < 3 or len(pairs) != len(oxides):
        return ()
    records = []
    for grade, share in pairs:
        labels = [part for part in oxides if _center(grade) < _center(part) < _center(share)]
        values = [part for part in row if column_spans_overlap(part, grade) and re.fullmatch(NUMBER, part.text)]
        shares = [part for part in row if column_spans_overlap(part, share) and re.fullmatch(rf"{NUMBER}%", part.text)]
        if len(labels) != 1 or len(values) != 1 or len(shares) != 1:
            return ()
        records.append((labels[0], grade, share, values[0], shares[0]))
    if len({part[0].text.translate(_SUBSCRIPTS).casefold() for part in records}) != len(pairs):
        return ()
    return records


def _table_panel(lines, physical_page, caption):
    stop = next((idx for idx in range(caption.line, len(lines)) if is_numbered_table_caption(lines[idx])), len(lines))
    panel = [original_line_span(lines, idx, physical_page) for idx in range(caption.line + 1, stop + 1) if lines[idx - 1].strip()]
    totals = [part for part in panel if re.match(r"^Total\s+\d", part.text, re.I)]
    units = [part for part in panel if "% TREO" in part.text and "ppm" in part.text]
    grades = [part for part in panel if _IN_SITU.fullmatch(part.text)]
    if len(totals) != 1 or len(units) != 1 or len(grades) != 1:
        return None
    total, unit, basis = totals[0], units[0], grades[0]
    if not basis.line + 1 == unit.line - 1 < total.line:
        return None
    preceding = layout_line_spans(lines[unit.line - 2], physical_page, unit.line - 1, disjoint=True)
    unit_columns = layout_line_spans(lines[unit.line - 1], physical_page, unit.line, disjoint=True)
    row = layout_line_spans(lines[total.line - 1], physical_page, total.line, disjoint=True)
    return basis, total, _grade_columns(preceding, unit_columns, row)


def _candidate_panels(document, primary):
    # Avoid inspecting product or assay panels based on element labels alone.
    candidate = primary["scope"].casefold()
    for page, text in enumerate(document.pages, 1):
        lines = text.splitlines()
        for idx, raw in enumerate(lines, 1):
            match = _PAIRED.fullmatch(" ".join(raw.split()))
            if (match and match["scope"].casefold() == candidate and match["appendix"] == primary["appendix"]
                    and Decimal(match["cutoff"]) == Decimal(primary["cutoff"])):
                caption = original_line_span(lines, idx, page)
                if panel := _table_panel(lines, page, caption):
                    yield caption, panel


def _parent_matches_registry(parent, witness, project):
    anchor = {"text": witness["quote"], "physical_page": witness["page"], "locator": witness["locator"]}
    evidence = witness.get("metadata", {})
    return bool(registered_resource_scope({"caption_anchors": [anchor]}, project) or (
        parent["origin"] == "ESTIMATE_CONTEXT" and evidence.get("rule") == "reviewed-resource-statement-context-v1"
        and tuple(evidence.get("scope_anchors", ())) == (anchor,)
    ))


def paired_original_oxide_grades(entries, project, scoped, survey, eligibility):
    """Expose original ppm lanes only, with the adjoining TREO share kept as evidence."""
    scopes = entries.get("mre_scope", ())
    if len(scopes) != 1:
        return
    parent, = scopes
    witness = parent["evidence"]
    primary = _PRIMARY.fullmatch(witness.get("quote", ""))
    edition = scoped.get(witness.get("sha256"))
    temporal = display_temporal(eligibility, edition) if edition else None
    if not (primary and witness.get("page") and temporal and temporal.status == "ELIGIBLE"
            and temporal.source_sha256 == edition["sha256"] and project.project_id in edition["project_ids"]):
        return
    document = survey.document(edition["sha256"])
    if not document or not original_resource_quote(document, witness["page"], witness["quote"]):
        return
    if not _parent_matches_registry(parent, witness, project):
        return
    cutoff = _linked_cutoff(entries, primary, edition, document)
    panels = tuple(_candidate_panels(document, primary)) if cutoff else ()
    if len(panels) != 1:
        return
    (caption, (basis, total, columns)), = panels
    statement = digest([edition["sha256"], caption.to_dict(), total.to_dict(), _RULE])
    for label, unit, ratio, reading, share in columns:
        species = _OXIDES[label.text.translate(_SUBSCRIPTS).casefold()]
        field = f"el_{species.lower()}"
        if entries.get(field):
            continue
        point, low, high = reported_interval(reading.text)
        if not 0 <= point <= 1_000_000:
            continue
        proof = source_anchor(edition, page=caption.physical_page, quote=total.text, locator=reading.locator,
                              published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              rule=_RULE, caption=caption.to_dict(), header=label.to_dict(), unit_anchor=unit.to_dict(),
                              material={"basis": "IN_SITU_ORE", "denominator": "REPORTED_IN_SITU_ORE"},
                              material_anchor=basis.to_dict(), adjacent_treo_share=share.to_dict(),
                              adjacent_treo_share_header=ratio.to_dict(), parent_scope=witness,
                              cutoff=cutoff["metadata"]["cutoff"], cutoff_anchor=cutoff)
        yield field, reading.text, proof, {"raw_value": reading.text, "raw_unit": "ppm", "unit": "ppm", "basis": species,
                                          "category": "TOTAL", "scope": caption.text, "statement_id": statement,
                                          "material": "原報原地礦石品位", "native_precision": (format(low, "f"), format(high, "f"))}
