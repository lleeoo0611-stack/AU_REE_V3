"""Project explicit scope dates and verified first disclosures to the display-only grid."""

from datetime import date
import json
import re
from types import SimpleNamespace

from .census_display_evidence import display_temporal, reported_resource_row_category, source_anchor
from .census_public_disclosures import exact_public_response, public_intake_rows as _receipt_rows, replay_weblink_publication
from .contracts.temporal import HISTORICAL_RESOURCE_PUBLICATION_RULE, TemporalEvidence, evaluate_temporal
from .development import publication_calendar_date
from .documents import DocumentError
from .issuer_publication import PUBLICATION_SCHEMA, archive_index_url, parse_archive_index, verify_publisher_edition
from .issuer_status import index_scope_aliases
from .observations import NUMBER, digest, exact_value
from .resource_display_layout import reviewed_resource_scope
from .resource_statement_binding import discover_first_publication_witness, first_publication_upper_bound
from .resource_statement_qualifiers import (
    bind_statement_qualifiers, reported_cutoff_values, resource_effective_by_cutoff, reviewed_resource_effective_date,
)
from .resource_statement_text import is_mineral_resource_statement, original_resource_quote, registered_resource_scope
from .resource_table_binding import candidate_numeric_spans, column_spans_overlap, is_numbered_table_caption, layout_line_spans, original_line_span
from .source_link_discovery import replay_pdf_link_pages
from .sources import validate_edition_proofs
from .table_geometry import open_table_geometry, word_center_within

_DATED_SCOPE = re.compile(r"^(As at .+?) resource scope$", re.I)
_LOCAL_DATE = re.compile(r"^As at\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})(?:\s+\d{1,2})?$", re.I)
_DATE_ROLE = "ESTIMATE_EFFECTIVE_DATE"
_PUBLICATION_ROLE = "PUBLICATION_UPPER_BOUND"
_PUBLICATION_PROFILE = "census-issuer-archive-bounds-v1"
_ISSUER_ARCHIVE_LABEL = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})\s+(.+)$")
_ABBREVIATED_RESOURCE_MONTH = re.compile(
    r"^Mineral Resources? as at (?P<month>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[-–]\d{2})"
    r"(?=\s*(?:\(|:|[.]?$))", re.I,
)
_YEAR_CAPTIONS = (
    re.compile(r"^(?P<year>20\d{2}) [\w -]+ Mineral Resource Estimate\s*:?$", re.I),
    re.compile(r"^Table \d+[:]? (?:Global )?Mineral Resource Estimate for .+? (?P<year>20\d{2})\s*:?$", re.I),
)
_OTHER_YEAR_ROLE = re.compile(r"\b(?:proposed|planned|expected|historical|target|reserves?|publication|published|announced|released)\b", re.I)
_EFFECTIVE_RESOURCE_NOTE = re.compile(
    r"\d+\.\s+The effective date of the Mineral Resource estimate is (\d{1,2} [A-Za-z]+ \d{4})\.", re.I,
)
_REFERENCED_ESTIMATE_PROFILE = "census-referenced-estimate-publications-v1"
_REFERENCED_ESTIMATE = re.compile(
    r'^The Mineral Resources as of (?P<day>\d{1,2} [A-Za-z]+ \d{4}) '
    r'\(ASX Announcement [“"](?P<title>.+?)[”"]\)', re.I,
)
_TABLE_NUMBER = re.compile(r"^Table (?P<number>[A-Z]?\d+(?:[.-]\d+)*):", re.I)
_GLOBAL_TABLE = re.compile(r"\s+[-–—]\s+Global\s+\(([^()]+)\)\.?$", re.I)
_ESTIMATE_PANEL = re.compile(r"^Table [A-Z]?\d+(?:[.-]\d+)*[:.]\s+(.+?)\s+Mineral Resource Estimate\b", re.I)
_RESTATED_RELEASE = re.compile(r"^The updated Mineral Resource Estimate was announced by .+? on (?P<day>\d{1,2} [A-Za-z]+ \d{4})\b.+\s(?P<note>\d+)\.$", re.I)
_RELEASE_NOTE = re.compile(r"^(?P<note>\d+) ASX Announcement (?P<day>\d{1,2} [A-Za-z]+ \d{4}):\s*(?P<title>.+)$", re.I)
_UNCHANGED_ESTIMATE = re.compile(r"\ball material assumptions and technical parameters underpinning the estimates in that announcement continue to apply and have not materially changed\.", re.I)
_NUMERIC_RESOURCE_MONTH = re.compile(r"\bMineral Resources?\s+[-–—]\s+(?P<month>0?[1-9]|1[0-2])/(?P<year>[1-9]\d{3})\s*$", re.I)
_ORIGIN_CITATION_PROFILE = "census-original-estimate-citations-v1"
_INFERRED_THM = re.compile(rf"\bInferred(?: Mineral Resource(?: estimate)?(?: \(MRE\))?|\))? of "
                          rf"(?P<ore>{NUMBER})\s*Mt\s*@\s*(?P<grade>{NUMBER})% "
                          r"(?:Total Heavy Mineral \()?THM\)? grade\b", re.I)
_NEW_INFERRED_TABLE = re.compile(
    r"^Table (?P<number>[1-9]\d*) presents the new JORC 2012 Resource Estimate(?: \(JORC 2012\))? "
    r"for the Inferred category, applying a ", re.I,
)
_BLOCK_SCOPE = re.compile(r"\bBlocks?\s+(\d+)\s*(?:and|&)\s*(\d+)\b", re.I)
_DATED_ASX_COVER = re.compile(r"^ASX Release / (\d{1,2} [A-Za-z]+ \d{4})$", re.I)


def reported_estimate_year(caption, cutoff):
    """Read the year in a reviewed estimate caption without supplying a calendar date."""
    text = " ".join(caption.split())
    if _OTHER_YEAR_ROLE.search(text):
        return None
    for pattern in _YEAR_CAPTIONS:
        if (match := pattern.fullmatch(text)) and int(match["year"]) <= date.fromisoformat(cutoff).year:
            return match["year"]
    return None


def reviewed_original_estimate_year(inputs, project, scoped, survey, qualified):
    """Replay the exact issuer caption for a registered display-only estimate-year binding."""
    profile = inputs.get("census_estimate_year_bindings_v1", {})
    if profile.get("schema") != "census-estimate-year-bindings-v1":
        return None
    matches = [item for item in profile["bindings"] if item["project_id"] == project.project_id]
    if len(matches) != 1:
        return None
    case, = matches
    edition = scoped.get(case["source_sha256"])
    temporal = display_temporal(qualified, edition) if edition else None
    if (not temporal or temporal.status != "ELIGIBLE" or project.project_id not in edition["project_ids"]
            or edition["sha256"] != case["source_sha256"]):
        return None
    document = survey.document(case["source_sha256"])
    if not document:
        return None
    try:
        anchor, = reviewed_resource_scope(document, case, project)
    except (OSError, ValueError):
        return None
    year = reported_estimate_year(anchor["text"], temporal.cutoff)
    if not year:
        return None
    proof = source_anchor(edition, page=anchor["physical_page"], quote=anchor["text"], locator=anchor["locator"],
                          published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                          date={"as_reported": year, "precision": "YEAR"}, rule=profile["schema"])
    fields = {"scope": anchor["text"], "date_basis": "REPORTED_ESTIMATE_YEAR",
              "statement_id": digest([project.project_id, edition["sha256"], (anchor,)])}
    return year, proof, fields


def reviewed_estimate_label(quote, cutoff):
    """Read a reviewed resource date with the calendar precision in its caption."""
    if resolved := reviewed_resource_effective_date(quote):
        if resource_effective_by_cutoff(resolved, cutoff):
            return resolved["date"], {"date": resolved}
        return None
    if match := _ABBREVIATED_RESOURCE_MONTH.match(" ".join(quote.split())):
        label = match["month"]
        as_reported = {"as_reported": label, "precision": "MONTH", "calendar_year_resolved": False}
        return label, {"date": as_reported, "role": "REPORTED_ESTIMATE_MONTH_ABBREVIATED"}
    return None


def _original_single_line(document, page, anchor):
    if anchor["physical_page"] != page or (proof := original_resource_quote(document, page, anchor["text"])) is None:
        return None
    line = re.fullmatch(rf"PDF page {page}, line (\d+)", proof.locator)
    return int(line[1]) if line and proof.locator == anchor["locator"] else None


def reviewed_resource_note_date(document, record, cutoff):
    """Read an explicitly dated note belonging to the reviewed table's resource total."""
    heading, *_ = record["caption_anchors"]
    row = record["row_anchor"]
    if (reported_resource_row_category(row["text"]) != "TOTAL"
            or not is_numbered_table_caption(heading["text"]) or not is_mineral_resource_statement(heading["text"])):
        return None
    page = record["physical_page"]
    start, end = (_original_single_line(document, page, anchor) for anchor in (heading, row))
    if start is None or end is None or start >= end:
        return None
    lines = document.locate(page).text.splitlines()
    if any(is_numbered_table_caption(line) for line in lines[start:end - 1]):
        return None
    notes = [(number, " ".join(line.split())) for number, line in enumerate(lines[end:end + 14], end + 1) if line.strip()]
    if not notes or notes[0][1].casefold() != "notes:":
        return None
    matches = []
    for number, text in notes[1:]:
        if is_numbered_table_caption(text) or text.casefold() == "notes:":
            break
        if match := _EFFECTIVE_RESOURCE_NOTE.fullmatch(text):
            matches.append((number, text, match[1]))
    if len(matches) != 1:
        return None
    (number, text, token), = matches
    if not (day := publication_calendar_date(token)) or day > cutoff:
        return None
    return day, {"physical_page": page, "text": text, "locator": f"PDF page {page}, line {number}"}, {
        "date": {"date": day, "precision": "DAY", "as_reported": token},
        "table_note_heading": f"PDF page {page}, line {notes[0][0]}",
        "table_total_locator": row["locator"],
    }


def reviewed_resource_panel_date(dates, record, cutoff):
    """Reuse the date already bound to the same original reviewed table caption."""
    eligible = []
    for item in dates:
        proof = item["evidence"]
        metadata = proof.get("metadata", {})
        if (item["date_basis"] != _DATE_ROLE or metadata.get("rule") != "census-dated-resource-panel-v1"
                or (proof.get("sha256"), proof.get("page")) != (record["source_sha256"], record["physical_page"])):
            continue
        if not (printed := _LOCAL_DATE.fullmatch(proof["quote"])):
            continue
        caption = f"{metadata['scope_witness']} As at {printed[1]}"
        day = item["statement_date"]
        if (caption.casefold() == record["display_scope"].casefold() and day
                and day == publication_calendar_date(printed[1]) and day <= cutoff):
            eligible.append((day, proof))
    return eligible[0] if len(eligible) == 1 else None


def _table_measurement_line(item, scope):
    evidence = item["evidence"]
    fixed = scope["evidence"]
    if (item["scope"] == scope["scope"] and evidence.get("sha256") == fixed.get("sha256")
            and evidence.get("page") == fixed.get("page")
            and evidence.get("metadata", {}).get("temporal_decision_id") == fixed["metadata"]["temporal_decision_id"]
            and (found := re.fullmatch(rf"PDF page {fixed['page']}, line (\d+), columns \d+-\d+", evidence["locator"]))):
        return int(found[1])
    return None


def _reported_month_in_footer_table(document, project, footer, measurements, cutoff):
    page = footer.page
    match = re.fullmatch(rf"PDF page {page}, line (\d+)", footer.locator)
    if not match or not _TABLE_NUMBER.match(footer.text):
        return None
    end = int(match[1])
    lines = document.locate(page).text.splitlines()
    candidates = []
    for number in range(end - 1, max(0, end - 45), -1):
        text = " ".join(lines[number - 1].split())
        if is_numbered_table_caption(text):
            break
        if (found := _NUMERIC_RESOURCE_MONTH.search(text)) and any(number < line < end for line in measurements):
            anchor = {"physical_page": page, "locator": f"PDF page {page}, line {number}", "text": text}
            if registered_resource_scope({"caption_anchors": [anchor]}, project):
                candidates.append((found, anchor))
    if len(candidates) != 1:
        return None
    (found, anchor), = candidates
    month = f"{found['year']}-{int(found['month']):02d}"
    return (month, found[0].split()[-1], anchor) if resource_effective_by_cutoff({"date": month, "precision": "MONTH"}, cutoff) else None


def reviewed_footer_table_month(entries, registered, scoped, survey, qualified):
    """Read the printed month of a verified resource panel with a trailing table caption."""
    if entries.get("mre_date") or len(scopes := entries.get("mre_scope", ())) != 1:
        return None
    scope, = scopes
    source = scope["evidence"]
    meta = source.get("metadata", {})
    edition = scoped.get(source.get("sha256"))
    if not edition or meta.get("rule") != "census-display-original-facts-v1" or not source.get("page"):
        return None
    temporal = display_temporal(qualified, edition)
    if (not temporal or temporal.status != "ELIGIBLE" or temporal.decision_id != meta.get("temporal_decision_id")
            or not (document := survey.document(edition["sha256"]))):
        return None
    footer = original_resource_quote(document, source["page"], source["quote"])
    if not footer or footer.locator != source["locator"].split(", columns", 1)[0]:
        return None
    measurements = [line for column in ("mi_ore_mt", "inf_ore_mt") for item in entries.get(column, ())
                    if (line := _table_measurement_line(item, scope))]
    if not (reported := _reported_month_in_footer_table(document, registered, footer, measurements, temporal.cutoff)):
        return None
    value, raw, witness = reported
    proof = source_anchor(edition, page=witness["physical_page"], quote=witness["text"], locator=witness["locator"],
                          published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                          rule="census-reported-footer-table-month-v1", footer={"quote": footer.text, "locator": footer.locator},
                          date={"as_reported": raw, "precision": "MONTH", "date": value})
    statement = scope["statement_id"] or digest([registered.project_id, edition["sha256"], witness, footer.locator])
    return value, proof, {"scope": scope["scope"], "statement_id": statement, "date_basis": "REPORTED_ESTIMATE_MONTH"}


def _referenced_total(document, table):
    page = table["page"]
    heading, total = (original_resource_quote(document, page, table[k]) for k in ("heading", "total"))
    if (not heading or not total or not is_mineral_resource_statement(heading.text)
            or not _TABLE_NUMBER.match(heading.text) or reported_resource_row_category(total.text) != "TOTAL"):
        return None
    start, end = (_original_single_line(document, page, {"physical_page": page, "locator": w.locator, "text": w.text})
                  for w in (heading, total))
    if start is None or end is None or start >= end:
        return None
    raw = document.locate(page).text.splitlines()
    body = raw[start:end - 1]
    if (any(is_numbered_table_caption(line) for line in body)
            or sum(" ".join(line.split()) == table["header"] for line in body) != 1):
        return None
    signature = re.sub(r"\s+", "", table["header"].casefold()), tuple(v.text for v in candidate_numeric_spans(raw[end - 1], page, end))
    if len(signature[1]) < 3 or "%treo" not in signature[0] or "tonnes" not in signature[0]:
        return None
    return signature, heading, total


def _referenced_original(survey, pin, timezone, cutoff):
    original = pin["original"]
    store = survey.cas
    url, sha, intake = (original[k] for k in ("url", "source_sha256", "intake_sha256"))
    response = exact_public_response(store, _receipt_rows(store, intake), url, "application/pdf")
    if response["sha256"] != sha:
        return None
    edition = {"sha256": sha, "url": url, "final_url": url, "receipt_sha256": intake}
    publication = {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH", "source_sha256": sha, "capture_sha256": intake}
    temporal = verify_publisher_edition(publication, receipt={"requested_url": url, "final_url": url},
                                        edition=edition, timezone=timezone, reference_sha=intake)
    decision = evaluate_temporal(source_sha256=sha, cutoff=cutoff, publication_date=temporal.public_on,
                                 historical_date_upper_bound=temporal.public_on, evidence=(temporal,), acquired_at=response["at"],
                                 historical_bound_publication_rule=HISTORICAL_RESOURCE_PUBLICATION_RULE)
    if decision.status != "ELIGIBLE":
        return None
    document = survey.cache.pdf(store.read(sha), sha)
    return edition, decision, document


def _classified_signature(lines, page, header, start):
    labels = layout_line_spans(lines[header - 1], page, header)
    units = layout_line_spans(lines[start - 2], page, start - 1)
    if not labels or len(labels) != len(units):
        return None
    columns = []
    for label, rail in zip(labels, units):
        if [unit for unit in units if column_spans_overlap(label, unit)] != [rail]:
            return None
        if not (unit := re.fullmatch(r"(.*?)\s*\((Mt|kt|t|ppm|%)\)", rail.text, re.I)):
            return None
        columns.append((" ".join(f"{label.text} {unit[1]}".casefold().split()), unit[2].casefold()))
    if len(set(columns)) != len(columns):
        return None
    rows = []
    for line, category in enumerate(("Indicated", "Inferred", "Total"), start):
        cells = layout_line_spans(lines[line - 1], page, line)
        spans = candidate_numeric_spans(lines[line - 1], page, line)
        if (len(cells) != len(columns) + 1 or cells[0].text.casefold() != category.casefold()
                or cells[1:] != spans or not all([c for c in spans if column_spans_overlap(label, c)] == [cell]
                                                for label, cell in zip(labels, spans))):
            return None
        rows.append((category, tuple(span.text for span in spans)))
    return columns, rows


def _classified_global_panel(pdf, pin, *, original):
    """Read two rail headings and all three class rows from one native resource panel."""
    page, header, start = (pin[k] for k in ("page", "header_line", "first_data_line"))
    caption = original_resource_quote(pdf, page, pin["heading"])
    if not caption or not is_mineral_resource_statement(caption.text) or not is_numbered_table_caption(caption.text):
        return None
    caption_line = _original_single_line(pdf, page, {"physical_page": page, "locator": caption.locator, "text": caption.text})
    lines = pdf.locate(page).text.splitlines()
    if (caption_line is None or not caption_line < header < start - 1 < len(lines) - 2
            or any(is_numbered_table_caption(line) for line in lines[caption_line:start + 2])):
        return None
    native = " ".join(lines[header - 1].split())
    if original != native.casefold().startswith("combined "):
        return None
    if original:
        panel_lines = [line.split() for line in lines[caption_line:header] if line.strip()]
        if sum(parts[0].casefold() == "combined" for parts in panel_lines) != 1:
            return None
    elif not _GLOBAL_TABLE.search(caption.text):
        return None
    cutoff = reported_cutoff_values(_GLOBAL_TABLE.sub(r", \1", caption.text))
    if len(cutoff) != 1:
        return None
    # Row labels occupy a separate rail in both layouts. The source can print it
    # alongside either header tier, or on a line of its own between the tiers.
    header_row = lines[header - 1]
    unit_row = lines[start - 2]
    if sum("classification" in line.casefold().split() for line in lines[header - 1:start - 1]) != 1:
        return None
    cleaned = list(lines)
    cleaned[header - 1] = re.sub(r"^\s*Combined\b", lambda m: " " * len(m[0]), header_row, flags=re.I)
    cleaned[start - 2] = re.sub(r"^\s*Classification\b", lambda m: " " * len(m[0]), unit_row, flags=re.I)
    if not (signature := _classified_signature(cleaned, page, header, start)):
        return None
    return caption, cutoff[0], signature


def _classified_reference(document, pin, table):
    page = pin["report_table"]["page"]
    trace, stability, linkage, footnote = (original_resource_quote(document, page, pin[k])
        for k in ("date_quote", "stability_quote", "table_reference", "release_note"))
    if (not all((trace, stability, linkage, footnote)) or not original_resource_quote(
        document, page, " ".join(witness.text for witness in (trace, stability, linkage, table))
    )):
        return None
    dated, note = _RESTATED_RELEASE.fullmatch(trace.text), _RELEASE_NOTE.fullmatch(footnote.text)
    number = _TABLE_NUMBER.match(table.text)
    if (not dated or not note or not number or dated["note"] != note["note"]
            or dated["day"].lstrip("0").casefold() != note["day"].lstrip("0").casefold()
            or not _UNCHANGED_ESTIMATE.search(stability.text)
            or not re.search(rf"\bTable {re.escape(number['number'])}\b", linkage.text, re.I)):
        return None
    try:
        day = publication_calendar_date(dated["day"].lstrip("0"))
    except ValueError:
        return None
    return (trace, stability, linkage, footnote, day, note["title"]) if day else None


def _cited_classified_estimate(document, pin, scope, edition, validity, scoped, survey):
    source = scope["evidence"]
    report = _classified_global_panel(document, pin["report_table"], original=False)
    if not report or (report[0].page, report[0].text, report[0].locator) != (
        source["page"], source["quote"], source["locator"].split(", columns", 1)[0]
    ):
        return None
    reference = _classified_reference(document, pin, report[0])
    original = pin["original"]
    origin = scoped.get(original["source_sha256"])
    if not reference or not origin or origin["receipt_sha256"] != original["capture_sha256"]:
        return None
    try:
        decision = _original_asx_publication(origin, survey, validity.cutoff)
        pdf = survey.document(origin["sha256"])
    except (OSError, ValueError):
        return None
    trace, stability, linkage, footnote, cited_day, cited_title = reference
    day = decision.publication_date
    if (not pdf or decision.status != "ELIGIBLE" or day != cited_day
            or not validity.publication_date or day >= validity.publication_date):
        return None
    title = original_resource_quote(pdf, 1, original["title"])
    panel = _classified_global_panel(pdf, original["table"], original=True)
    if not title or not panel or panel[1:] != report[1:]:
        return None
    captions = [_ESTIMATE_PANEL.match(item[0].text) for item in (panel, report)]
    if not all(captions) or _headline_identity(captions[0][1]) != _headline_identity(captions[1][1]):
        return None
    actual = re.sub(r"\bat\s+(?=\d)", "", title.text, flags=re.I)
    if _headline_identity(actual) != _headline_identity(cited_title):
        return None
    origin_proof = source_anchor(origin, page=panel[0].page, quote=panel[0].text, locator=panel[0].locator, published_at=day,
                                 title=title.text, table_caption=panel[0].text, classified_panel=_classified_panel_evidence(pdf, original["table"]))
    proof = source_anchor(edition, page=trace.page, quote=trace.text, locator=trace.locator,
                          published_at=validity.publication_date, temporal_decision_id=validity.decision_id,
                          rule=_REFERENCED_ESTIMATE_PROFILE, table_caption=report[0].text, cutoff=report[1],
                          classified_panel=_classified_panel_evidence(document, pin["report_table"]),
                          unchanged_estimate={"quote": stability.text, "locator": stability.locator},
                          table_reference={"quote": linkage.text, "locator": linkage.locator},
                          release_note={"quote": footnote.text, "locator": footnote.locator},
                          original_resource_release=origin_proof, original_temporal_decision=decision.to_dict())
    return _referenced_estimate_bound(day, proof, scope)


def _classified_panel_evidence(pdf, pin):
    page, header, start = (pin[k] for k in ("page", "header_line", "first_data_line"))
    lines = pdf.locate(page).text.splitlines()
    return [{"locator": f"PDF page {page}, line {line}", "quote": " ".join(lines[line - 1].split())}
            for line in range(header, start + 3)]


def _referenced_estimate_bound(day, proof, scope):
    return f"≤ {day}", proof, {"scope": scope["scope"], "statement_id": scope["statement_id"], "statement_date": day,
                               "date_basis": _PUBLICATION_ROLE,
                               "context": {"effective_date_upper_bound": day, "method": "EFFECTIVE_DATE_BY_PUBLICATION"}}


def reviewed_referenced_estimate_date(inputs, project, entries, scoped, survey, qualified, timezone):
    """Read an original disclosure day cited by the verified statement with the same reported total."""
    profile = inputs.get("census_referenced_estimate_publications_v1", {})
    if entries.get("mre_date") or len(scopes := entries.get("mre_scope", ())) != 1 or profile.get("schema") != _REFERENCED_ESTIMATE_PROFILE:
        return None
    scope, = scopes
    source = scope["evidence"]
    sha = source.get("sha256")
    pins = [pin for pin in profile["records"] if (pin["project_id"], pin["report_sha256"]) == (project.project_id, sha)]
    if len(pins) != 1 or (edition := scoped.get(sha)) is None:
        return None
    pin, = pins
    validity = display_temporal(qualified, edition)
    if (not validity or validity.status != "ELIGIBLE" or validity.decision_id != source["metadata"].get("temporal_decision_id")
            or not (document := survey.document(edition["sha256"]))):
        return None
    if pin.get("kind") == "CLASSIFIED_GLOBAL_PANEL":
        return _cited_classified_estimate(document, pin, scope, edition, validity, scoped, survey)
    return _cited_total_estimate(document, pin, scope, edition, validity, survey, timezone)


def _cited_total_estimate(document, pin, scope, edition, validity, survey, timezone):
    source = scope["evidence"]
    table = _referenced_total(document, pin["report_table"])
    if not table or (table[1].text, table[1].locator) != (source["quote"], source["locator"]):
        return None
    trace = original_resource_quote(document, pin["reference_page"], pin["date_quote"])
    link = original_resource_quote(document, pin["reference_page"], pin["table_reference"])
    table_number = _TABLE_NUMBER.match(table[1].text)["number"]
    if (not trace or not link or not re.search(rf"\bas shown in Table {re.escape(table_number)}\b", link.text, re.I)
            or not (citation := _REFERENCED_ESTIMATE.match(trace.text))):
        return None
    try:
        original = _referenced_original(survey, pin, timezone, validity.cutoff)
    except (OSError, ValueError):
        return None
    if not original:
        return None
    origin, decision, pdf = original
    day = decision.publication_date
    original_table = _referenced_total(pdf, pin["original"]["table"])
    title = original_resource_quote(pdf, 1, pin["original"]["title"])
    if (not original_table or table[0] != original_table[0] or not title or day != publication_calendar_date(citation["day"])
            or _headline_identity(citation["title"]) != _headline_identity(title.text)):
        return None
    origin_proof = source_anchor(origin, page=original_table[2].page, quote=original_table[2].text,
                                 locator=original_table[2].locator, published_at=day, title=title.text,
                                 table_caption=original_table[1].text, table_header=pin["original"]["table"]["header"],
                                 intake_sha256=origin["receipt_sha256"])
    proof = source_anchor(edition, page=trace.page, quote=trace.text, locator=trace.locator,
                          published_at=validity.publication_date or "", temporal_decision_id=validity.decision_id,
                          rule=_REFERENCED_ESTIMATE_PROFILE, table_caption=table[1].text,
                          report_total={"quote": table[2].text, "locator": table[2].locator},
                          table_reference={"quote": link.text, "locator": link.locator}, original_resource_release=origin_proof,
                          original_temporal_decision=decision.to_dict())
    return _referenced_estimate_bound(day, proof, scope)


def _publisher_label(pages, project_id, source_url):
    labels = [(page, lead["anchor_text"]) for page in pages if page["project_id"] == project_id
              for lead in page["leads"] if lead["url"] == source_url]
    if len(labels) != 1:
        raise ValueError("Publication bound requires one exact issuer archive PDF link")
    (page, label), = labels
    if not (found := _ISSUER_ARCHIVE_LABEL.fullmatch(label)):
        raise ValueError("Publisher archive link does not state its announcement date")
    day, month, year = (int(part) for part in found.groups()[:3])
    return date(year, month, day), found[4], page


def _headline_identity(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


def _archive_publication(pin, profile, plan, project, edition, survey):
    code, digest, url = project.listing_code, edition["sha256"], edition["url"]
    if pin["ticker"] != code or pin["url"] != url or not code:
        raise ValueError("Publication bound changes the registered issuer or original URL")
    store = survey.cas
    pages = replay_pdf_link_pages(plan["entries"], store, pin["issuer_index_intake_sha256"], profile["link_plan_sha256"])
    day, title, issuer = _publisher_label(pages, project.project_id, url)
    locator = archive_index_url(code, day.year)
    exchange = exact_public_response(store, _receipt_rows(store, pin["exchange_index_intake_sha256"]), locator, "text/html")
    records = parse_archive_index(store.read(exchange["sha256"]), code, day.year)
    if not any(row["document_id"] == pin["exchange_document_id"] and row["archive_day"] == day.isoformat()
               and _headline_identity(row["headline"]) == _headline_identity(title) for row in records):
        raise ValueError("Official ASX archive does not corroborate the issuer date and announcement")
    capture = exact_public_response(store, _receipt_rows(store, pin["pdf_intake_sha256"]), url, "application/pdf")
    if capture["sha256"] != digest:
        raise ValueError("The archived announcement URL returned a different edition")
    proof = TemporalEvidence(digest, "PUBLISHER_EDITION_RECORD", day.isoformat(),
                             f"{locator}#{pin['exchange_document_id']}", exchange["sha256"])
    trace = {"issuer_index_url": issuer["page_url"], "issuer_index_html_sha256": issuer["html_sha256"],
             "issuer_index_intake_sha256": pin["issuer_index_intake_sha256"], "issuer_headline": title,
             "exchange_index_intake_sha256": pin["exchange_index_intake_sha256"],
             "exchange_document_id": pin["exchange_document_id"], "pdf_intake_sha256": pin["pdf_intake_sha256"]}
    return day.isoformat(), proof, capture["at"], trace


def _original_archive_heading(document, record):
    for anchor in record["caption_anchors"]:
        locator = re.fullmatch(r"PDF page \d+, line (\d+)", anchor["locator"])
        if locator:
            page = anchor["physical_page"]
            span = original_line_span(document.locate(page).text.splitlines(), int(locator[1]), page)
            if " ".join(span.text.split()) == " ".join(anchor["text"].split()):
                yield span


def reviewed_archive_date(inputs, project, edition, record, survey, cutoff):
    """Apply the existing first-publication bound to a dual-index same-SHA original."""
    profile = inputs.get("census_issuer_archive_bounds_v1", {})
    if profile.get("schema") != _PUBLICATION_PROFILE:
        return None
    pins = [item for item in profile["records"]
            if (item["project_id"], item["source_sha256"]) == (project.project_id, edition["sha256"])]
    if len(pins) != 1 or pins[0]["scope_reference"] not in index_scope_aliases(project):
        return None
    pin, = pins
    try:
        day, publication, acquired, trace = _archive_publication(
            pin, profile, inputs["issuer_link_discovery_v1"], project, edition, survey)
        document = survey.document(edition["sha256"])
        if not document:
            return None
        caption = tuple(_original_archive_heading(document, record))
        if not caption or not re.search(rf"\bASX\s*[:–-]\s*{re.escape(project.listing_code)}\b", document.pages[0], re.I):
            return None
        witness = discover_first_publication_witness(document, pin["scope_reference"], day)
        declared = {"first_publication": witness, "publication_date": day}
        bound = first_publication_upper_bound(document, declared, caption, effective_date=None)
        if not bound:
            return None
        decision = evaluate_temporal(source_sha256=edition["sha256"], cutoff=cutoff, publication_date=day,
                                     historical_date_upper_bound=day, evidence=(publication,), acquired_at=acquired,
                                     historical_bound_publication_rule=HISTORICAL_RESOURCE_PUBLICATION_RULE)
    except (OSError, ValueError, KeyError):
        return None
    if decision.status != "ELIGIBLE":
        return None
    date_witness = bound["date_witness"]
    proof = source_anchor(edition, page=date_witness["physical_page"], quote=date_witness["quote"],
                          locator=date_witness["locator"], published_at=day, temporal_decision_id=decision.decision_id,
                          temporal_decision=decision.to_dict(), publication_archive=trace, first_publication=bound)
    fields = {"scope": record["display_scope"], "statement_date": day, "date_basis": _PUBLICATION_ROLE,
              "context": {"effective_date_upper_bound": day, "method": "EFFECTIVE_DATE_BY_PUBLICATION"}}
    return f"≤ {day}", proof, fields


def _original_asx_publication(edition, survey, cutoff):
    sha, capture = edition["sha256"], edition["receipt_sha256"]
    prior = validate_edition_proofs(survey.cas, edition, survey.research_timezone)
    record = {"kind": "ASX_DATED_EDITION_PATH", "schema": PUBLICATION_SCHEMA, "source_sha256": sha, "capture_sha256": capture}
    receipt = json.loads(survey.cas.read(capture))
    publisher = verify_publisher_edition(record, receipt=receipt, edition=edition, timezone=survey.research_timezone,
                                        reference_sha=capture)
    return evaluate_temporal(source_sha256=sha, cutoff=cutoff, publication_date=publisher.public_on,
                             acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"],
                             historical_date_upper_bound=publisher.public_on, evidence=(*prior, publisher),
                             historical_bound_publication_rule=HISTORICAL_RESOURCE_PUBLICATION_RULE)


def _cited_publication_rows(store, edition, pin):
    """Replay configured fields within one issuer register row and a separate estimate recitation."""
    boxes = pin["register_boxes"]
    if max(box[1] for box in boxes.values()) >= min(box[3] for box in boxes.values()):
        raise ValueError("The issuer citation fields must share a single register row")
    with open_table_geometry(store.read(edition["sha256"]), "pymupdf") as original:
        row_words = original.word_lines(pin["register_page"])
        statement_words = original.word_lines(pin["statement_page"])
    spans = {key: (pin["register_page"], row_words, box) for key, box in boxes.items()}
    spans["restatement"] = pin["statement_page"], statement_words, pin["statement_box"]
    return {key: {"page": page, "bbox": box, "quote": " ".join(word.text for line in lines for word in line
                                                                if word_center_within(word, box))}
            for key, (page, lines, box) in spans.items()}


def _inferred_thm_values(quote):
    readings = tuple(_INFERRED_THM.finditer(quote))
    if len(readings) == 1:
        return tuple(exact_value(readings[0][key]) for key in ("ore", "grade"))
    return None


def _original_citation_witness(document, pin, scope, ore):
    witnesses = {role: original_resource_quote(document, spec["page"], spec["quote"]) for role, spec in pin["original"].items()}
    if any(not item or item.locator != pin["original"][role]["locator"] for role, item in witnesses.items()):
        return None
    caption = witnesses["caption"]
    if (caption.page, caption.locator, caption.text) != tuple(scope["evidence"][k] for k in ("page", "locator", "quote")):
        return None
    if not (witnesses["title"].page == witnesses["date"].page == 1
            <= witnesses["declaration"].page <= witnesses["maiden"].page <= caption.page):
        return None
    values = _inferred_thm_values(witnesses["declaration"].text)
    if not values:
        return None
    if ore and values[0] != exact_value(ore["raw_value"]):
        return None
    alias = re.compile(rf"\b{re.escape(pin['scope_reference'])}\b", re.I)
    if not all(alias.search(witnesses[role].text) for role in ("caption", "declaration", "maiden")):
        return None
    if not re.search(r"\bnew Inferred Mineral Resource\b", witnesses["declaration"].text, re.I):
        return None
    if not re.search(r"\bmaiden Mineral Resource estimate\b", witnesses["maiden"].text, re.I):
        return None
    return witnesses, values


def _matches_cited_original(citation, witnesses, values, alias, day):
    report = _headline_identity(witnesses["title"].text.replace("For the period", "for period"))
    name = _headline_identity(f"{alias} Mineral Resource")
    if (_headline_identity(citation["scope"]["quote"]) != name
            or _headline_identity(citation["title"]["quote"]) != report
            or publication_calendar_date(citation["date"]["quote"]) != day):
        return False
    restatement = citation["restatement"]["quote"]
    return (bool(re.search(rf"\breleased the {re.escape(alias)} Mineral Resource estimate\b", restatement, re.I))
            and _inferred_thm_values(restatement) == values)


def reviewed_original_estimate_citation(inputs, project, entries, scoped, survey, qualified, cutoff):
    """Bind a dated original ASX estimate to its later issuer citation for display."""
    profile = inputs.get(_ORIGIN_CITATION_PROFILE.replace("-", "_"), {})
    scopes = entries.get("mre_scope", ())
    if entries.get("mre_date") or profile.get("schema") != _ORIGIN_CITATION_PROFILE:
        return None
    if linked := _linked_original_asx_bound(profile, project, scopes, scoped, survey, qualified, cutoff):
        return linked
    archive = inputs.get(_PUBLICATION_PROFILE.replace("-", "_"), {})
    if update := _issuer_feed_update_bound(archive, project, scopes, scoped, survey, qualified, cutoff):
        return update
    if len(scopes) != 1:
        return None
    scope, = scopes
    sha = scope["evidence"].get("sha256")
    pins = [pin for pin in profile["bindings"] if (pin["project_id"], pin["source_sha256"]) == (project.project_id, sha)]
    if len(pins) != 1 or not (source := scoped.get(sha)):
        return None
    pin, = pins
    if source["receipt_sha256"] != pin["capture_sha256"] or not survey.research_timezone:
        return None
    eligible = display_temporal(qualified, source)
    if not eligible or eligible.status != "ELIGIBLE" or eligible.cutoff != cutoff:
        return None
    later, cited = _later_publication_citation(pin, scoped, qualified, cutoff)
    if "citation" in pin and not later:
        return None
    measurements = [item for item in entries.get("inf_ore_mt", ()) if item["scope"] == scope["scope"]
                    and item["evidence"].get("sha256") == sha and item["raw_unit"] == "Mt"
                    and item["statement_id"] and item["category"] == "INFERRED_ONLY"]
    if (later and len(measurements) != 1) or not (document := survey.document(sha)):
        return None
    ore = measurements[0] if later else None
    try:
        return _read_original_citation(survey, document, source, later, cited, pin, scope, ore, cutoff)
    except (DocumentError, OSError, ValueError, ImportError):
        return None


def _issuer_update_witness(document, pin, scope, project, day, reviewed):
    anchors = {name: original_resource_quote(document, spec["page"], spec["quote"]) for name, spec in pin["anchors"].items()}
    if any(not item or item.locator != pin["anchors"][name]["locator"] for name, item in anchors.items()):
        return None
    cover = anchors["date"].text.removeprefix("ASX Announcement: ")
    scope_name = pin["scope_reference"]
    caption = anchors["caption"]
    earlier = re.search(r"\bthe (\d{4}) Maiden resource estimate, and provide input to the (\d{4}) update\b", anchors["earlier"].text)
    if (not project.listing_code or not re.search(rf"\bASX:\s*{re.escape(project.listing_code)}\b", anchors["issuer"].text)
            or not (anchors["date"].page == anchors["issuer"].page == anchors["declaration"].page == caption.page == 1)
            or publication_calendar_date(cover) != day or not earlier or not int(earlier[1]) < int(earlier[2]) == int(day[:4])
            or len(scope_name) < 5 or not project.name.casefold().startswith(scope_name.casefold() + " ")
            or not all(scope_name.casefold() in item.text.casefold() for item in (caption, anchors["declaration"]))
            or "an updated Mineral Resource Estimate" not in anchors["declaration"].text
            or (caption.text, caption.locator) != (scope["evidence"]["quote"], scope["evidence"]["locator"])):
        return None
    page = caption.page
    total = anchors["total"]
    start, end = (_original_single_line(document, page, {"physical_page": page, "locator": item.locator, "text": item.text})
                  for item in (caption, total))
    if (start is None or end is None or start >= end or reported_resource_row_category(total.text) != "TOTAL"
            or anchors["appendix"].page != anchors["appendix_total"].page or anchors["appendix"].page <= page):
        return None
    numbers = re.findall(NUMBER, anchors["appendix_total"].text)
    if (len(numbers) != 10 or numbers[:2] + numbers[4:] != re.findall(NUMBER, total.text)
            or "outlined in Table 1" not in anchors["table_reference"].text or "refer to Appendix 1" not in caption.text):
        return None
    lines = document.locate(page).text.splitlines()
    roles = bind_statement_qualifiers(document, (original_line_span(lines, start, page),), physical_page=page,
                                      row_line=end, row_text=lines[end - 1], reviewed=reviewed)["roles"]
    return anchors if roles["ESTIMATE_EFFECTIVE_DATE"]["status"] == "UNBOUND" else None


def _issuer_feed_update_bound(profile, project, scopes, scoped, survey, qualified, cutoff):
    pins = [pin for pin in profile.get("weblink_updates", ()) if pin["project_id"] == project.project_id]
    if profile.get("schema") != _PUBLICATION_PROFILE or len(pins) != 1 or not survey.research_timezone:
        return None
    pin, = pins
    sha = pin["source_sha256"]
    matching = [item for item in scopes if item["evidence"].get("sha256") == sha and item["statement_id"]
                and item["evidence"].get("locator") == pin["anchors"]["caption"]["locator"]]
    edition = scoped.get(sha)
    eligible = display_temporal(qualified, edition) if edition else None
    if not eligible or eligible.status != "ELIGIBLE" or eligible.cutoff != cutoff or len(matching) != 1:
        return None
    scope, = matching
    try:
        publisher, captures, trace = replay_weblink_publication(survey.cas, pin, edition, project.listing_code, survey.research_timezone)
        day = publisher.public_on
        document = survey.document(sha)
        anchors = _issuer_update_witness(document, pin, scope, project, day, survey.date_candidates(sha)) if document else None
        if not anchors:
            return None
        decision = evaluate_temporal(source_sha256=sha, cutoff=cutoff, publication_date=day, acquired_at=edition["acquired_at"],
                                     historical_date_upper_bound=day, evidence=(*captures, publisher),
                                     historical_bound_publication_rule=HISTORICAL_RESOURCE_PUBLICATION_RULE)
    except (DocumentError, KeyError, OSError, TypeError, ValueError):
        return None
    if decision.status != "ELIGIBLE":
        return None
    evidence = {role: {"page": witness.page, "locator": witness.locator, "quote": witness.text} for role, witness in anchors.items()}
    proof = source_anchor(edition, **evidence["date"], published_at=day, temporal_decision=decision.to_dict(),
                          temporal_decision_id=decision.decision_id, rule=_PUBLICATION_PROFILE,
                          first_publication=evidence, publication_archive=trace)
    return _referenced_estimate_bound(day, proof, scope)


def new_inferred_table_link(declaration, caption, scope_text, project_scope, cutoff):
    """Link a newly declared table to the registered block pair and exact printed cutoff."""
    announced = _NEW_INFERRED_TABLE.match(declaration)
    table = re.match(r"^Table ([1-9]\d*)\b", caption, re.I)
    quoted_blocks = _BLOCK_SCOPE.search(scope_text)
    project_blocks = _BLOCK_SCOPE.fullmatch(project_scope.removesuffix(" resource scope"))
    return bool(announced and table and announced["number"] == table[1] and quoted_blocks and project_blocks
                and quoted_blocks.groups() == project_blocks.groups() and cutoff
                and reported_cutoff_values(declaration) == reported_cutoff_values(caption) == (cutoff,))


def _linked_original_roles(document, pin, scope, project, reviewed):
    anchors = {role: original_resource_quote(document, spec["page"], spec["quote"]) for role, spec in pin["original"].items()}
    if any(not item or item.locator != pin["original"][role]["locator"] for role, item in anchors.items()):
        return None
    heading, row, notice = (anchors[key] for key in ("caption", "total", "declaration"))
    if not anchors["date"].page == anchors["issuer"].page == 1 <= anchors["scope"].page == notice.page < heading.page == row.page:
        return None
    if not project.listing_code or not re.search(rf"\bASX:\s*{re.escape(project.listing_code)}\b", anchors["issuer"].text):
        return None
    cap_start, cap_end = pin["caption_lines"]
    row_line = pin["total_line"]
    lines = document.locate(heading.page).text.splitlines()
    if (not cap_start <= cap_end < row_line <= len(lines)
            or " ".join(" ".join(lines[cap_start - 1:row_line]).split()) != scope["evidence"]["quote"]
            or not re.match(r"^Total\s+Inferred\b", row.text, re.I)):
        return None
    caption = tuple(original_line_span(lines, line, heading.page) for line in range(cap_start, cap_end + 1))
    if " ".join(span.text for span in caption) != heading.text or " ".join(lines[row_line - 1].split()) != row.text:
        return None
    roles = bind_statement_qualifiers(document, caption, physical_page=row.page, row_line=row_line,
                                      row_text=lines[row_line - 1], reviewed=reviewed)["roles"]
    _, _, project_scope = project.name.partition(" — ")
    if not new_inferred_table_link(notice.text, heading.text, anchors["scope"].text, project_scope, roles["CUTOFF"]["value"]):
        return None
    return anchors, roles


def _linked_original_asx_bound(profile, project, scopes, scoped, survey, qualified, cutoff):
    pins = [pin for pin in profile.get("linked_originals", ()) if pin["project_id"] == project.project_id]
    if len(pins) != 1 or not survey.research_timezone:
        return None
    pin, = pins
    sha = pin["source_sha256"]
    source = scoped.get(sha)
    eligible = display_temporal(qualified, source) if source else None
    if (not eligible or eligible.status != "ELIGIBLE" or eligible.cutoff != cutoff
            or source["receipt_sha256"] != pin["capture_sha256"] or project.project_id not in source["project_ids"]):
        return None
    matches = [s for s in scopes if s["evidence"].get("sha256") == sha and s["statement_id"]
               and s["category"] == "INFERRED_ONLY" and s["evidence"]["page"] == pin["original"]["caption"]["page"]
               and s["evidence"]["locator"] == pin["scope_locator"]]
    if len(matches) != 1 or not (document := survey.document(sha)):
        return None
    scope, = matches
    try:
        decided = _original_asx_publication(source, survey, cutoff)
        if decided.status != "ELIGIBLE" or not (linked := _linked_original_roles(document, pin, scope, project, survey.date_candidates(sha))):
            return None
        anchors, roles = linked
    except (DocumentError, OSError, ValueError):
        return None
    day = decided.publication_date
    release = _DATED_ASX_COVER.fullmatch(anchors["date"].text)
    if not release or publication_calendar_date(release[1]) != day or roles["ESTIMATE_EFFECTIVE_DATE"]["status"] != "UNBOUND":
        return None
    trace = {role: {"page": item.page, "locator": item.locator, "quote": item.text} for role, item in anchors.items()}
    witness = trace["date"]
    proof = source_anchor(source, **witness, published_at=day, temporal_decision_id=decided.decision_id,
                          temporal_decision=decided.to_dict(), first_publication=trace, resource_qualifiers=roles,
                          rule=_ORIGIN_CITATION_PROFILE, scope_anchor=scope["evidence"])
    return f"≤ {day}", proof, {"scope": scope["scope"], "statement_id": scope["statement_id"], "statement_date": day,
                               "date_basis": _PUBLICATION_ROLE,
                               "context": {"effective_date_upper_bound": day, "method": "EFFECTIVE_DATE_BY_PUBLICATION"}}


def _later_publication_citation(pin, scoped, qualified, cutoff):
    citation = pin.get("citation")
    if citation and (later := scoped.get(citation["source_sha256"])):
        cited = display_temporal(qualified, later)
        if (later["receipt_sha256"] == citation["capture_sha256"] and cited
                and cited.status == "ELIGIBLE" and cited.cutoff == cutoff):
            return later, cited
    return None, None


def _inferred_table_quantities(lines, row, reference, start, end):
    unit_line = reference["unit_line"]
    headers = reference["headers"]
    if not all(start < h["line"] < unit_line < end for h in headers):
        return None
    numbers = layout_line_spans(lines[end - 1], row.page, end, disjoint=True)
    if not numbers or numbers[0].text != "Inferred":
        return None
    units = layout_line_spans(lines[unit_line - 1], row.page, unit_line, disjoint=True)
    measured = []
    for header in headers:
        spans = layout_line_spans(lines[header["line"] - 1], row.page, header["line"], disjoint=True)
        viable = [span for span in spans if span.text == header["text"]]
        if len(viable) != 1:
            return None
        viable_units = [unit for unit in units if unit.text == header["unit"] and column_spans_overlap(viable[0], unit)]
        if len(viable_units) != 1:
            return None
        tokens = [value for value in numbers if column_spans_overlap(viable_units[0], value) and re.fullmatch(NUMBER, value.text)]
        if len(tokens) != 1:
            return None
        measured.append(exact_value(tokens[0].text))
    return tuple(measured)


def _cited_maiden_table(document, witnesses, values, reference):
    """Verify an issuer’s original maiden-estimate declaration expressly refers to the same table."""
    caption = witnesses["caption"]
    row = witnesses.get("resource_row")
    if not row or row.page != caption.page or not (table := _TABLE_NUMBER.match(caption.text)):
        return False
    positions = [re.fullmatch(r"PDF page \d+, line (\d+)", item.locator) for item in (caption, row)]
    if not all(positions):
        return False
    start, end = (int(location[1]) for location in positions)
    lines = document.locate(row.page).text.splitlines()
    return (start < end and not any(is_numbered_table_caption(line) for line in lines[start:end - 1])
            and _inferred_table_quantities(lines, row, reference, start, end) == values
            and bool(re.search(rf"\bMaiden Mineral Resource estimate, Table {re.escape(table['number'])}\.$",
                               witnesses["maiden"].text, re.I)))


def _read_original_citation(survey, document, source, later, cited, pin, scope, ore, cutoff):
    original = _original_citation_witness(document, pin, scope, ore)
    if not original:
        return None
    witnesses, values = original
    decision = _original_asx_publication(source, survey, cutoff)
    day = decision.publication_date
    if decision.status != "ELIGIBLE" or publication_calendar_date(witnesses["date"].text) != day:
        return None
    extra_proof = {}
    if later:
        citation = _cited_publication_rows(survey.cas, later, pin["citation"])
        if not _matches_cited_original(citation, witnesses, values, pin["scope_reference"], day):
            return None
        extra_proof["issuer_citation"] = source_anchor(later, page=citation["restatement"]["page"],
                                                       quote=citation["restatement"]["quote"],
                                                       temporal_decision_id=cited.decision_id, **citation)
    elif not scope["statement_id"] or not _cited_maiden_table(document, witnesses, values, pin["table_reference"]):
        return None
    date_witness = witnesses["date"]
    proof = source_anchor(source, page=date_witness.page, quote=date_witness.text, locator=date_witness.locator,
                          published_at=day, temporal_decision_id=decision.decision_id, temporal_decision=decision.to_dict(),
                          rule=_ORIGIN_CITATION_PROFILE,
                          first_publication={role: {"page": item.page, "locator": item.locator, "quote": item.text}
                                             for role, item in witnesses.items()},
                          **extra_proof)
    return f"≤ {day}", proof, {"scope": scope["scope"], "statement_id": (ore or scope)["statement_id"], "statement_date": day,
                               "date_basis": _PUBLICATION_ROLE,
                               "context": {"effective_date_upper_bound": day, "method": "EFFECTIVE_DATE_BY_PUBLICATION"}}


def _relative_statement_date(document, page, locator, project):
    anchor, _, suffix = project.name.partition(" — ")
    target = _DATED_SCOPE.fullmatch(suffix)
    row = re.match(r"PDF page \d+, line (\d+)\b", locator)
    if not target or not row:
        return None
    lines = document.locate(page).text.splitlines()
    limit = int(row[1]) - 1
    prefixes = []
    parent = SimpleNamespace(name=anchor)
    for number, raw in enumerate(lines[:limit], 1):
        quote = " ".join(raw.split())
        head = {"text": quote, "physical_page": page, "locator": f"PDF page {page}, line {number}"}
        if registered_resource_scope({"caption_anchors": [head]}, parent):
            prefixes.append((number, quote))
    if len(prefixes) != 1:
        return None
    floor, scope = prefixes[0]
    labels = [(number, match) for number, raw in enumerate(lines[floor:limit], floor + 1)
              if (match := _LOCAL_DATE.fullmatch(" ".join(raw.split())))]
    if not labels:
        return None
    line, match = labels[-1]
    if f"As at {match[1]}".casefold() != target[1].casefold():
        return None
    return scope, floor, line, match[1]


def _dated_scope_facts(details, project, edition_by_sha, survey, qualified):
    for row in details:
        evidence = row["evidence"]
        sha = evidence.get("sha256")
        source = edition_by_sha.get(sha)
        if not source or not evidence.get("page"):
            continue
        key = source.get("display_temporal_key", source["receipt_sha256"])
        temporal = qualified.get(key)
        if not temporal or temporal.status != "ELIGIBLE":
            continue
        document = survey.document(sha)
        if not document:
            continue
        page = evidence["page"]
        original = evidence.get("quote")
        quote = original_resource_quote(document, page, original)
        if quote is None or evidence["locator"].split(", columns", 1)[0] != quote.locator:
            continue
        facts = _relative_statement_date(document, page, quote.locator, project)
        if facts:
            yield document, source, temporal, page, facts


def display_estimate_dates(project, registered, edition_by_sha, survey, qualified):
    """Return the original role before the policy-backed public-day upper bound."""
    entries = project["entries"]
    if entries["mre_date"]:
        return
    records = {}
    for document, source, temporal, page, (scope, scope_line, line, text) in _dated_scope_facts(
        project["mre_details"], registered, edition_by_sha, survey, qualified,
    ):
        if not (day := publication_calendar_date(text)) or day > temporal.cutoff:
            continue
        quote = document.locate(page, line=line).text.strip()
        proof = source_anchor(source, page=page, quote=quote, locator=f"PDF page {page}, line {line}",
                              published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                              rule="census-dated-resource-panel-v1", scope_witness=scope,
                              scope_locator=f"PDF page {page}, line {scope_line}")
        item = {"scope": scope, "statement_date": day, "date_basis": _DATE_ROLE}
        records[day, scope] = day, proof, item
    if records:
        if len(records) == 1:
            yield next(iter(records.values()))
        return
    issued = {}
    for item in entries["mre_status"]:
        proof, day = item["evidence"], item["statement_date"]
        if (item["origin"] == "PUBLISHED_MILESTONE" and item["date_basis"] == _PUBLICATION_ROLE
                and day and day == proof.get("published_at") and item["scope"]):
            expires = {"scope": item["scope"], "statement_date": day, "date_basis": _PUBLICATION_ROLE,
                       "context": {"effective_date_upper_bound": day, "method": "EFFECTIVE_DATE_BY_PUBLICATION"}}
            issued[day, item["scope"]] = day, proof, expires
    if len(issued) == 1:
        yield next(iter(issued.values()))
