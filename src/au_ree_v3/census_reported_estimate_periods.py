"""Read explicitly dated resource statements at their printed precision."""

import re
from datetime import date

from .census_display_evidence import display_temporal, source_anchor
from .census_public_disclosures import exact_dated_asx_pdf
from .census_resource_quantity_lanes import bound_line_anchor, unique_match
from .census_scoped_restatements import bound_scope_statement_id
from .contracts.temporal import HISTORICAL_RESOURCE_PUBLICATION_RULE, evaluate_temporal
from .development import publication_calendar_date
from .documents import DocumentError
from .normalization import reported_interval
from .resource_statement_qualifiers import reported_cutoff_values, resource_effective_by_cutoff
from .resource_statement_text import is_mineral_resource_statement
from .resource_table_binding import candidate_number_match, is_numbered_table_caption, layout_line_spans

_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December) 20\d{2}"
_CLASS = re.compile(r"^(Measured|Indicated|Inferred|Total)\b", re.I)
_LINE = re.compile(r"PDF page \d+, lines? (\d+)(?:-\d+)?")
_NUMBERED_NOTE = re.compile(r"^\((?P<note>\d+)\) Mineral Resources? reported at a cut[- ]off grade of ", re.I)


def _verified_panel_threshold(pdf, spec, title, lines):
    anchor = bound_line_anchor(pdf, spec["cutoff"])
    if not anchor or anchor["page"] != title["page"] or len(reported_cutoff_values(anchor["quote"])) != 1:
        raise ValueError("The printed cutoff is missing or ambiguous")
    if anchor == title:
        return anchor
    first, last = spec["rows"]
    caption = _LINE.fullmatch(title["locator"])
    note = _NUMBERED_NOTE.match(anchor["quote"])
    position = _LINE.fullmatch(anchor["locator"])
    if not (note and position and last < int(position[1]) <= last + 4):
        raise ValueError("The cutoff is not a numbered note adjoining this resource table")
    if (any(line.strip() for line in lines[last:int(position[1]) - 1])
            or not any(re.search(rf"Mineral Resources?\s*\({note['note']}\)", line, re.I)
                       for line in lines[int(caption[1]):first - 1])):
        raise ValueError("The numbered cutoff note lacks an in-table footnote marker")
    return anchor


def _verified_panel(pdf, spec):
    title = bound_line_anchor(pdf, spec["caption"])
    header = bound_line_anchor(pdf, spec["header"])
    if not title or not header or not is_mineral_resource_statement(title["quote"]):
        raise ValueError("An exact original resource caption and column header are required")
    first, last = spec["rows"]
    page = title["page"]
    lines = pdf.locate(page).text.splitlines()
    caption_line = _LINE.fullmatch(title["locator"])
    header_line = _LINE.fullmatch(header["locator"])
    if (not caption_line or not header_line or header["page"] != page
            or not int(caption_line[1]) < int(header_line[1]) < first <= last <= len(lines)
            or any(is_numbered_table_caption(line.strip()) for line in lines[int(caption_line[1]):last])):
        raise ValueError("The resource statement crosses its table boundary")
    signature, rows = {}, []
    for number in range(first, last + 1):
        text = " ".join(lines[number - 1].split())
        if not text:
            continue
        label = _CLASS.match(text)
        spans = layout_line_spans(lines[number - 1], page, number, disjoint=True)
        tokens = [match["number"] for span in spans if (match := candidate_number_match(span.text))]
        if not label or not tokens or label[1].casefold() in signature:
            raise ValueError("The resource statement requires unique and typed class rows")
        signature[label[1].casefold()] = tuple(reported_interval(token)[0] for token in tokens)
        rows.append({"quote": text, "locator": f"PDF page {page}, line {number}"})
    if set(signature) not in ({"total"}, {"indicated", "inferred", "total"}, {"measured", "indicated", "inferred", "total"}):
        raise ValueError("Incomplete resource partition")
    cutoff = _verified_panel_threshold(pdf, spec, title, lines) if "cutoff" in spec else None
    return {**title, "header": header}, signature, rows, cutoff


def _historical_origin(pin, scoped, survey, qualified, cutoff):
    sha = pin["source_sha256"]
    if recorded := scoped.get(sha):
        temporal = display_temporal(qualified, recorded)
        return recorded, temporal
    edition, publisher = exact_dated_asx_pdf(survey.cas, pin, survey.research_timezone)
    temporal = evaluate_temporal(source_sha256=sha, cutoff=cutoff, publication_date=publisher.public_on,
                                 acquired_at=edition["acquired_at"], evidence=(publisher,),
                                 historical_date_upper_bound=publisher.public_on,
                                 historical_bound_publication_rule=HISTORICAL_RESOURCE_PUBLICATION_RULE)
    return edition, temporal


def _reported_period(quote, role, subject, table_caption, signature, cutoff):
    if role == "LINKED_ESTIMATE_YEAR":
        table = re.match(r"Table \d+", table_caption)
        pattern = (rf"^{re.escape(table[0])} presents a JORC compliant Mineral Resource for the current "
                   rf"{re.escape(subject)} orebodies that was undertaken by .+? in (20\d{{2}}).*?"
                   rf"total Mineral Resource of (\d+(?:\.\d+)?)\s*Mt\b") if table else None
        match = re.search(pattern, quote, re.I) if pattern else None
        if match and int(match[1]) <= date.fromisoformat(cutoff).year and reported_interval(match[2])[0] == signature["total"][0]:
            return match[1], "REPORTED_ESTIMATE_YEAR", {"precision": "YEAR", "as_reported": match[1]}
        return None
    if role == "PREPARED_MONTH":
        match = re.fullmatch(rf"The JORC 2012 Mineral Resource estimate for the {re.escape(subject)} main deposit "
                             rf"was prepared in ({_MONTH})\.", quote, re.I)
    elif role == "CAPTION_MONTH":
        match = re.search(rf"\b(?:at|as at) ({_MONTH})$", quote, re.I)
    else:
        return None
    if match and subject.casefold() in quote.casefold():
        token = match[1]
        month = publication_calendar_date("1 " + token)
        period = {"date": month[:7], "precision": "MONTH", "as_reported": token} if month else None
        if period and resource_effective_by_cutoff(period, cutoff):
            return period["date"], "REPORTED_ESTIMATE_MONTH", period
    return None


def _read_period(pin, project, scope, entries, current, temporal, scoped, survey, qualified):
    subject = pin["subject"]
    if not project.name.casefold().startswith(subject.casefold()):
        return None
    current_pdf = survey.document(current["sha256"])
    if not current_pdf:
        return None
    caption, signature, rows, local_cutoff = _verified_panel(current_pdf, pin["report_table"])
    source = scope["evidence"]
    source_line = _LINE.match(source["locator"])
    if (not source_line or not (caption["quote"] == source["quote"] or source["quote"].startswith(caption["quote"] + " "))
            or source_line[1] != _LINE.fullmatch(caption["locator"])[1]
            or source["page"] != caption["page"]
            or subject.casefold() not in scope["scope"].casefold()):
        return None
    if not (statement := bound_scope_statement_id(entries, scope, rows, source, temporal)):
        return None
    origin, valid, original_pdf = current, temporal, current_pdf
    first_caption, first_cutoff = caption, local_cutoff
    if earlier := pin.get("original"):
        origin, valid = _historical_origin(earlier, scoped, survey, qualified, temporal.cutoff)
        if not valid or valid.status != "ELIGIBLE":
            return None
        original_pdf = survey.cache.pdf(survey.cas.read(origin["sha256"]), origin["sha256"])
        first_caption, prior_rows, _, first_cutoff = _verified_panel(original_pdf, earlier["table"])
        if signature != prior_rows or subject.casefold() not in first_caption["quote"].casefold():
            return None
    if local_cutoff and first_cutoff and reported_cutoff_values(local_cutoff["quote"]) != reported_cutoff_values(first_cutoff["quote"]):
        return None
    anchor = bound_line_anchor(original_pdf, pin["date"])
    if not anchor:
        return None
    value = _reported_period(anchor["quote"], pin["role"], subject, caption["quote"], signature, temporal.cutoff)
    if not value:
        return None
    text, basis, details = value
    reference = {**caption, "sha256": current["sha256"], "url": current["final_url"]}
    proof = source_anchor(origin, **anchor, published_at=valid.publication_date or "", rule="census-reviewed-estimate-period-v1",
                          temporal_decision_id=valid.decision_id, temporal_decision=valid.to_dict(),
                          source_table=first_caption, table_reference=reference, parent_scope=source,
                          report_temporal_decision_id=temporal.decision_id, cutoff_witness=first_cutoff)
    fields = {"scope": scope["scope"], "statement_id": statement, "date_basis": basis, "context": details}
    return text, proof, fields


def reviewed_estimate_period(entries, inputs, project, scoped, survey, qualified, cutoff):
    if not cutoff or entries.get("mre_date"):
        return None
    profile = inputs.get("census_estimate_year_bindings_v1", {})
    matches = [pin for pin in profile.get("linked_periods", ()) if pin["project_id"] == project.project_id]
    if len(matches) != 1:
        return None
    pin, = matches
    current = scoped.get(pin["report_sha256"])
    temporal = display_temporal(qualified, current) if current else None
    if not temporal or temporal.status != "ELIGIBLE" or temporal.cutoff != cutoff:
        return None
    scope = unique_match(item for item in entries.get("mre_scope", ()) if item["evidence"].get("sha256") == current["sha256"]
                         and item["evidence"]["metadata"].get("temporal_decision_id") == temporal.decision_id)
    if not scope:
        return None
    try:
        return _read_period(pin, project, scope, entries, current, temporal, scoped, survey, qualified)
    except (DocumentError, IndexError, KeyError, OSError, ValueError):
        return None


def cutoff_from_reviewed_period(period):
    """Project the threshold already verified as part of the matched resource table."""
    date, proof, fields = period
    metadata = proof["metadata"]
    if not (anchor := metadata.get("cutoff_witness")):
        return None
    matches = reported_cutoff_values(anchor["quote"])
    if len(matches) != 1:
        return None
    cutoff, = matches
    label = " ".join(str(cutoff[key]) for key in ("operator", "amount", "unit", "analyte") if cutoff[key])
    return label, {**proof, **anchor, "metadata": {**metadata, "rule": "census-matched-resource-cutoff-v1",
                                                  "cutoff": cutoff}}, {
        "scope": fields["scope"], "statement_id": fields["statement_id"], "statement_date": date,
    }
