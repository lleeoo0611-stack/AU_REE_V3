"""Replay a scope-specific estimate restatement back to its issuer archive."""

from dataclasses import dataclass
import json
import re
from urllib.parse import urlsplit

from .census_display_evidence import display_temporal, source_anchor
from .census_public_disclosures import exact_dated_asx_pdf, exact_public_response, public_intake_rows
from .contracts.temporal import HISTORICAL_RESOURCE_PUBLICATION_RULE, TemporalEvidence, evaluate_temporal
from .development import publication_calendar_date
from .issuer_publication import (
    PUBLICATION_SCHEMA, parse_weblink_archive, verify_publisher_edition, weblink_archive_feed,
)
from .resource_statement_qualifiers import bind_statement_qualifiers, reported_cutoff_values
from .resource_statement_text import numbered_table_note, original_resource_quote, row_note_marker
from .resource_table_binding import column_spans_overlap, is_numbered_table_caption, layout_line_spans, original_line_span
from .sources import validate_edition_proofs


SCHEMA = "census-referenced-estimate-publications-v1"
_CAPTION = re.compile(
    r"Table \d+: Inferred Mineral Resources at (?P<scope>.+?) above (?P<cutoff>\d+(?:\.\d+)?)% TREO"
    r"(?: \((?P<date>\d{1,2} [A-Za-z]+ \d{4})\))?", re.I,
)
_AMOUNT = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?")
_UNIT = re.compile(r"\((?:Mt|kt|t|%|ppm)\)", re.I)
_ASX_CHANGE = re.compile(r"\bASX ticker code will change from [‘']([A-Z0-9]+)[’'] to [‘']([A-Z0-9]+)[’']\.")
_UNCHANGED = re.compile(r"\bmineral resource estimates announced on (\d{1,2} [A-Za-z]+ \d{4}) continue to apply"
                        r" and have not materially changed\.", re.I)
_CLASS = re.compile(r"(?:measured|indicated|inferred|total)(?:\(\d+\))?", re.I)
_PRIMARY_RELEASE = re.compile(r"\b(?:maiden Mineral Resource estimate|announce a significant Resource increase and upgrade)\b", re.I)
_ORIGINAL_UPDATE = re.compile(r"\b(?:an update to the .+? mineral resource estimate is summarised below|"
                              r"is pleased to announce revised Mineral Resource estimates|"
                              r"advises that an updated Mineral Resource estimate for|"
                              r"have completed an updated resource estimation of|"
                              r"are pleased to advise that a JORC-compliant estimate of Indicated and Inferred Resources has been completed)\b", re.I)
_RELEASE_CITATION = re.compile(r"\bMineral Resources previously reported to the ASX on (\d{1,2} [A-Za-z]+ \d{4})", re.I)


def _aligned(rails, cells):
    return len(rails) == len(cells) and all(
        [cell for cell in cells if column_spans_overlap(rail, cell)] == [expected]
        for rail, expected in zip(rails, cells)
    )


def read_scoped_subrow(document, table, project_name):
    """Match a split row label, its caption, and the native header and unit rails."""
    name, separator, scope = project_name.partition(" — ")
    scope = scope.removesuffix(" resource scope")
    page, start = table["page"], table["caption_line"]
    lines = tuple(document.locate(page).text.splitlines())
    block = lines[start - 1:start + 6]
    if start < 1 or not separator or not scope or len(block) != 7:
        return None
    caption, _, stub, _, upper_label, _, lower_label = block
    caption = _CAPTION.fullmatch(" ".join(caption.split()))
    if not caption or (caption["scope"], stub.strip(), upper_label.strip(), lower_label.strip()) != (name, "Area", name, scope):
        return None
    header, column_stub, units, upper, values, lower = (
        layout_line_spans(line, page, index, disjoint=True) for index, line in enumerate(block[1:], start + 1)
    )
    if (not header or not _aligned(header, units) or not _aligned(header, values)
            or not _aligned(column_stub, upper) or not _aligned(column_stub, lower)
            or any(column_spans_overlap(column_stub[0], span) for span in (*header, *units, *values))
            or not all(_UNIT.fullmatch(span.text) for span in units)
            or not all(_AMOUNT.fullmatch(span.text) for span in values)):
        return None
    roles = bind_statement_qualifiers(document, (original_line_span(lines, start, page),), physical_page=page,
                                     row_line=start + 5, row_text=block[5])["roles"]
    if (roles["ESTIMATE_EFFECTIVE_DATE"]["status"] != "UNBOUND"
            or roles["TONNAGE_BASIS"]["value"] != {"basis": "DRY_MASS"}):
        return None
    quote = original_resource_quote(document, page, " ".join(" ".join(line.split()) for line in block))
    ordered = tuple((label.text.casefold(), unit.text.casefold(), value.text) for label, unit, value in zip(header, units, values))
    return (quote, publication_calendar_date(caption["date"]), (caption["cutoff"], ordered), caption[0]) if quote else None


def _identity_notice(survey, pin, project, original, restatement, day, cutoff):
    store = survey.cas
    identity = pin["identity"]
    edition, publisher = exact_dated_asx_pdf(store, {**identity, "source_sha256": identity["sha256"]}, survey.research_timezone)
    sha, intake = edition["sha256"], edition["receipt_sha256"]
    notice = survey.cache.pdf(store.read(sha), sha)
    abn = identity["abn"]
    site = "https://" + urlsplit(pin["issuer_page_url"]).netloc + "/"
    cover = " ".join(notice.locate(1).text.split())
    change = _ASX_CHANGE.search(cover)
    identity_quotes = tuple(original_resource_quote(document, 1, abn) for document in (original, restatement, notice))
    if (not day < publisher.public_on <= cutoff or not change or change.groups() != (pin["historic_code"], project.listing_code)
            or not all(identity_quotes) or site not in cover.split()):
        raise ValueError("The historical and current issuer relationship is unbound")
    quote = original_resource_quote(notice, 1, change[0])
    if not quote:
        raise ValueError("The issuer ticker change needs a unique original passage")
    return source_anchor(edition, page=1, quote=quote.text, locator=quote.locator, published_at=publisher.public_on, abn=abn,
                         abn_locators=[proof.locator for proof in identity_quotes], issuer_site=site, intake_sha256=intake)


def _archive_release(survey, pin, edition):
    store = survey.cas
    issuer_url = pin["issuer_page_url"]
    issuer = exact_public_response(store, public_intake_rows(store, pin["issuer_page_intake_sha256"]), issuer_url, "text/html")
    year = pin["year"]
    feed_url, account = weblink_archive_feed(store.read(issuer["sha256"]), pin["frame_url"], year, search=pin["search"])
    feed = exact_public_response(store, public_intake_rows(store, pin["feed_intake_sha256"]), feed_url, "application/json")
    rows = parse_weblink_archive(store.read(feed["sha256"]), pin["historic_code"], account, year, survey.research_timezone)
    links = public_intake_rows(store, pin["locator_intake_sha256"])
    matches = [(row, entry) for row in rows for entry in links if entry["url"] == row["url"]
               and entry["publisher_reference"] == feed_url and entry["response"]["http_status"] == 302
               and entry["response"]["final_url"] == edition["url"] == edition["final_url"]
               and row["bytes"] == edition["bytes"]]
    if len(matches) != 1 or edition.get("same_url_predecessor_sha256"):
        raise ValueError("The issuer archive locator does not identify one frozen source edition")
    row, link = matches[0]
    proof = TemporalEvidence(edition["sha256"], "PUBLISHER_EDITION_RECORD", row["archive_day"], row["url"], feed["sha256"])
    return proof, row, {"issuer_page_sha256": issuer["sha256"], "feed_sha256": feed["sha256"], "feed_url": feed_url,
                        "issuer_record": row, "locator_response": link["response"], "capture_sha256": edition["receipt_sha256"],
                        "intake_sha256s": {key: value for key, value in pin.items() if key.endswith("_intake_sha256")}}


def _admit_restatement(survey, pin, project, scope, origin, report, validity):
    original, restatement = (survey.document(edition["sha256"]) for edition in (origin, report))
    if not original or not restatement:
        return None
    before = read_scoped_subrow(original, pin["original_table"], project.name)
    after = read_scoped_subrow(restatement, pin["report_table"], project.name)
    source = scope["evidence"]
    if (not before or not after or before[1] is not None or before[2] != after[2]
            or (after[0].page, after[0].text, after[0].locator) != (source["page"], source["quote"], source["locator"])):
        return None
    publisher, row, archive = _archive_release(survey, pin, origin)
    day = publisher.public_on
    title = original_resource_quote(original, 1, row["headline"])
    cover_day = original_resource_quote(original, 1, pin["cover_date"])
    page = pin["unchanged_page"]
    unchanged = original_resource_quote(restatement, page, pin["unchanged_quote"])
    matched = _UNCHANGED.search(unchanged.text) if unchanged else None
    if (not title or not cover_day or not matched or not validity.publication_date
            or not day == after[1] == publication_calendar_date(cover_day.text) == publication_calendar_date(matched[1])
            or day >= validity.publication_date):
        return None
    identity = _identity_notice(survey, pin, project, original, restatement, day, validity.cutoff)
    bound = {"cutoff": validity.cutoff, "historical_date_upper_bound": day,
             "historical_bound_publication_rule": HISTORICAL_RESOURCE_PUBLICATION_RULE}
    origin_decision = evaluate_temporal(source_sha256=origin["sha256"], publication_date=day, acquired_at=origin["acquired_at"],
                                       reacquired_at=origin["reacquired_at"],
                                       evidence=(*validate_edition_proofs(survey.cas, origin, survey.research_timezone), publisher), **bound)
    decision = evaluate_temporal(source_sha256=report["sha256"], publication_date=validity.publication_date,
                                 acquired_at=report["acquired_at"], reacquired_at=report["reacquired_at"],
                                 historical_bound_origin=origin_decision,
                                 evidence=validate_edition_proofs(survey.cas, report, survey.research_timezone), **bound)
    if decision.status != "ELIGIBLE":
        return None
    original_proof = source_anchor(origin, page=before[0].page, quote=before[0].text, locator=before[0].locator,
                                   published_at=day, publication_archive=archive, issuer_identity=identity,
                                   cover_title=title.text, cover_date=cover_day.text)
    proof = source_anchor(report, page=page, quote=unchanged.text, locator=unchanged.locator,
                          published_at=validity.publication_date, rule=SCHEMA, table_caption=after[3],
                          table_reference={"quote": after[0].text, "locator": after[0].locator, "page": after[0].page},
                          temporal_decision_id=decision.decision_id,
                          temporal_decision=decision.to_dict(), original_temporal_decision=origin_decision.to_dict(),
                          original_resource_release=original_proof)
    return f"≤ {day}", proof, {"scope": scope["scope"], "statement_id": scope["statement_id"], "statement_date": day,
                               "date_basis": "PUBLICATION_UPPER_BOUND", "context": {"effective_date_upper_bound": day,
                               "method": "EFFECTIVE_DATE_BY_PUBLICATION"}}


def reviewed_scoped_restatement_date(inputs, project, entries, scoped, survey, qualified):
    """Use a pinned archive only for the already bound, reaffirmed resource subrow."""
    profile = inputs.get("census_referenced_estimate_publications_v1", {})
    scopes = entries.get("mre_scope", ())
    if entries.get("mre_date") or len(scopes) != 1 or profile.get("schema") != SCHEMA:
        return None
    scope, = scopes
    source = scope["evidence"]
    pins = [pin for pin in profile.get("scoped_subrows", ()) if (pin["project_id"], pin["report_sha256"])
            == (project.project_id, source.get("sha256"))]
    if len(pins) != 1 or scope.get("category") != "INFERRED_ONLY" or not scope.get("statement_id"):
        return None
    pin, = pins
    original, report = (scoped.get(pin[key]) for key in ("source_sha256", "report_sha256"))
    validity = display_temporal(qualified, report) if report else None
    if (not validity or validity.status != "ELIGIBLE" or validity.decision_id != source["metadata"].get("temporal_decision_id")
            or not original or original["receipt_sha256"] != pin["capture_sha256"]):
        return None
    try:
        return _admit_restatement(survey, pin, project, scope, original, report, validity)
    except (OSError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class ClassifiedPanel:
    """Comparable native header and classification rows of an exact estimate panel."""

    caption: str
    locator: str
    columns: tuple[str, ...]
    rows: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]
    cutoff: dict
    evidence_rows: tuple[dict, ...]


def _panel_columns(lines, page, first, unit_line):
    unit_header = layout_line_spans(lines[unit_line - 1], page, unit_line, disjoint=True)
    rails = tuple(span for span in unit_header if re.search(r"\((?:Mt|kt|t|%|ppm)\)$", span.text, re.I))
    if not rails or unit_header[-len(rails):] != rails:
        return None
    labels = [[] for _ in rails]
    for number in range(first, unit_line):
        for span in layout_line_spans(lines[number - 1], page, number, disjoint=True):
            if span.end_column < rails[0].start_column:
                continue  # Native classification or material stub, left of the amount rails.
            indices = [i for i, rail in enumerate(rails) if column_spans_overlap(span, rail)]
            if len(indices) != 1:
                return None
            labels[indices[0]].append(span.text)
    if not all(labels):
        return None
    columns = tuple(re.sub(r"\s*[-–−]\s*", "-", " ".join([*fragments, rail.text]).casefold())
                    for fragments, rail in zip(labels, rails))
    return (rails, columns) if len(set(columns)) == len(rails) else None


def _panel_rows(document, lines, page, caption, rails, listed, unit_line, end):
    rows, evidence = [], []
    for number in range(unit_line + 1, end + 1):
        raw = lines[number - 1]
        if not raw.strip() or raw.strip() == "For personal use only":
            continue
        cells = layout_line_spans(raw, page, number, disjoint=True)
        classes, values = cells[:-len(rails)], cells[-len(rails):]
        if (not classes or not _CLASS.fullmatch(classes[0].text) or classes[-1].end_column >= rails[0].start_column
                or not _aligned(rails, values) or not all(_AMOUNT.fullmatch(value.text) for value in values)):
            return None
        name = tuple(cell.text.casefold() for cell in classes)
        rows.append((name, tuple(cell.text for cell in values)))
        evidence.append({"quote": " ".join(raw.split()), "locator": f"PDF page {page}, line {number}"})
    if tuple(name for name, _ in rows) != listed or not evidence:
        return None
    # The table-local resolver also checks dates in the linked caption, notes and surrounding declaration.
    roles = bind_statement_qualifiers(document, (caption,), physical_page=page, row_line=end, row_text=lines[end - 1])["roles"]
    if roles["ESTIMATE_EFFECTIVE_DATE"]["status"] != "UNBOUND":
        return None
    return tuple(rows), tuple(evidence)


def read_classified_panel(document, table, classes):
    """Replay every row and its column semantics before comparing two estimates."""
    page, heading, first, units, end, cutoff_line = (table[key] for key in (
        "page", "caption_line", "header_line", "unit_line", "last_row_line", "cutoff_line",
    ))
    lines = tuple(document.locate(page).text.splitlines())
    if not (0 < heading < first < units < end <= len(lines) and heading <= cutoff_line <= len(lines)):
        return None
    caption = original_line_span(lines, heading, page)
    if any(is_numbered_table_caption(text) for text in lines[heading:max(end, cutoff_line)]):
        return None
    if cutoff_line != heading:
        notes = [note[0] for raw in lines[end:cutoff_line] if (note := numbered_table_note(raw))]
        total = layout_line_spans(lines[end - 1], page, end, disjoint=True)
        if not total or not 0 < cutoff_line - end <= 8 or notes != [row_note_marker(total[0].text)]:
            return None
    cutoffs = reported_cutoff_values(lines[cutoff_line - 1])
    if len(cutoffs) != 1 or not (header := _panel_columns(lines, page, first, units)):
        return None
    rails, columns = header
    result = _panel_rows(document, lines, page, caption, rails, tuple(map(tuple, classes)), units, end)
    if not result:
        return None
    rows, evidence = result
    return ClassifiedPanel(" ".join(caption.text.split()), f"PDF page {page}, line {heading}", columns, rows, cutoffs[0], evidence)


def read_jorc_panel(document, page, heading):
    """Replay a two-row JORC heading with bare units and a local resource cut-off note.

    The narrow unit and a short number can occupy opposite ends of the same
    label. Require unique overlap of each with the label, in printed order.
    """
    lines = document.locate(page).text.splitlines()
    if not 0 < heading <= len(lines):
        return None
    caption = original_line_span(lines, heading, page)
    if not re.search(r"\bMineral Resource Estimate\b.*\bJORC\b", caption.text, re.I):
        return None
    ids = [n for n in range(heading + 1, min(len(lines), heading + 10) + 1) if lines[n-1].strip()]
    if len(ids) < 5:
        return None
    first, units, _, _, end = ids[:5]
    labels, rails = (layout_line_spans(lines[n-1], page, n, disjoint=True) for n in (first, units))
    if (len(labels) < 3 or not _aligned(labels, rails)
            or [x.text.casefold() for x in labels[:3]] != ["jorc", "tonnes", "treo"]
            or [x.text for x in rails[:3]] != ["Classification", "Mt", "ppm"]
            or not all(r.text.casefold() == "ppm" for r in rails[3:])):
        return None
    columns = tuple(f"{l.text} ({r.text})".casefold() for l, r in zip(labels[1:], rails[1:], strict=True))
    if len(set(columns)) != len(columns):
        return None
    classes = (("indicated",), ("inferred",), ("total",))
    result = _panel_rows(document, lines, page, caption, labels[1:], classes, units, end)
    if not result:
        return None
    rows, evidence = result
    block = lines[end:end+12]
    if any(re.match(r"\s*(?:Measured|Indicated|Inferred|Total)\s+\d", t, re.I) for t in block):
        return None
    notes = [(n, line) for n, line in enumerate(block, end+1)
             if re.search(r"\bRare Earth Mineral Resources? reported (?:above|at) a cut[- ]off", line, re.I)]
    if len(notes) != 1 or len(cutoffs := reported_cutoff_values(notes[0][1])) != 1:
        return None
    note_line, _ = notes[0]
    stem = re.split(r"\s+(?:REE )?Mineral Resource Estimate\b", " ".join(caption.text.split()), flags=re.I)[0]
    same = re.compile(rf"\b{re.escape(stem)}\s+(?:REE )?MRE\b", re.I)
    if any(is_numbered_table_caption(t) and not same.search(" ".join(t.split())) for t in lines[end:note_line]):
        return None
    locator = f"PDF page {page}, line {heading}"
    return ClassifiedPanel(" ".join(caption.text.split()), locator, columns, rows, cutoffs[0], evidence)


def bound_scope_statement_id(entries, scope, rows, source, validity):
    """Use the existing statement ID or recover it from two matched inferred readings."""
    if statement := scope.get("statement_id"):
        return statement
    # Some table captions predate statement IDs. Recover the ID from a matched quantitative pair in the panel.
    proofs = []
    for column in ("inf_ore_mt", "inf_treo_grade"):
        items = [item for item in entries.get(column, ()) if item["scope"] == scope["scope"] and item.get("statement_id")
                 and item["evidence"]["sha256"] == source["sha256"]
                 and item["evidence"]["metadata"].get("temporal_decision_id") == validity.decision_id
                 and any(item["evidence"]["locator"].split(", columns", 1)[0] == row["locator"]
                         and item["evidence"]["quote"] == row["quote"] for row in rows)]
        if len(items) != 1:
            return None
        proofs.append(items[0]["statement_id"])
    return proofs[0] if len(set(proofs)) == 1 else None


def bound_asx_estimate(survey, pin, project, validity, *, subject=None):
    """Bind an original estimate declaration to its pinned official PDF date."""
    store, zone = survey.cas, survey.research_timezone
    edition, publisher = exact_dated_asx_pdf(store, pin, zone)
    pdf = survey.cache.pdf(store.read(edition["sha256"]), edition["sha256"])
    native_day = original_resource_quote(pdf, 1, pin["cover_date"])
    declaration = original_resource_quote(pdf, pin.get("declaration_page", 1), pin["declaration"])
    _, _, target = project.name.partition(" — ")
    target = subject or target.removesuffix(" resource scope")
    grammar = _ORIGINAL_UPDATE if subject else _PRIMARY_RELEASE
    day = publisher.public_on
    if (not native_day or publication_calendar_date(re.sub(r"^ASX ANNOUNCEMENT ", "", native_day.text, flags=re.I)) != day
            or not declaration or not grammar.search(declaration.text) or not target
            or not re.search(rf"\b{re.escape(target)}\b", declaration.text, re.I)):
        return None
    decision = evaluate_temporal(source_sha256=edition["sha256"], cutoff=validity.cutoff, publication_date=day,
                                 historical_date_upper_bound=day, acquired_at=edition["acquired_at"], evidence=(publisher,),
                                 historical_bound_publication_rule=HISTORICAL_RESOURCE_PUBLICATION_RULE)
    return (edition, pdf, declaration, decision) if decision.status == "ELIGIBLE" else None


def _verified_reaffirmation(survey, pin, edition, document, original, last_row, validity):
    citation = original_resource_quote(document, pin["page"], pin["quote"])
    day = _RELEASE_CITATION.search(citation.text) if citation else None
    line = re.fullmatch(r"PDF page \d+, lines? (\d+)(?:-\d+)?", citation.locator) if citation else None
    if (not day or not re.search(r"\bestimates continue to apply and have not materially changed\b", citation.text, re.I)
            or publication_calendar_date(day[1]) != original.publication_date or not line or not 0 < int(line[1]) - last_row <= 6):
        return None
    decision = verified_asx_reaffirmation(survey, edition, original, validity.cutoff)
    return (citation, decision) if decision.status == "ELIGIBLE" else None


def verified_asx_reaffirmation(survey, edition, original, cutoff):
    """Qualify a previously matched ASX restatement under the original decision."""
    sha, capture = edition["sha256"], edition["receipt_sha256"]
    if edition.get("display_disclosure_capture_sha256") == capture:
        verified, proof = exact_dated_asx_pdf(survey.cas, {
            "url": edition["final_url"], "source_sha256": sha, "intake_sha256": capture,
        }, survey.research_timezone)
        if verified["acquired_at"] != edition["acquired_at"]:
            raise ValueError("The ASX report acquisition differs from the qualified display edition")
        evidence = (proof,)
    else:
        proof = verify_publisher_edition({"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH",
                                          "source_sha256": sha, "capture_sha256": capture},
                                         receipt=json.loads(survey.cas.read(capture)), edition=edition,
                                         timezone=survey.research_timezone, reference_sha=capture)
        evidence = (*validate_edition_proofs(survey.cas, edition, survey.research_timezone), proof)
    return evaluate_temporal(source_sha256=sha, cutoff=cutoff, publication_date=proof.public_on,
                                 historical_date_upper_bound=original.publication_date, acquired_at=edition["acquired_at"],
                                 reacquired_at=edition["reacquired_at"], historical_bound_origin=original,
                                 evidence=evidence,
                                 historical_bound_publication_rule=HISTORICAL_RESOURCE_PUBLICATION_RULE)


def _panel_evidence(panel, table):
    return {"page": table["page"], "quote": panel.caption, "locator": panel.locator}


def _classified_publication(survey, pin, project, entries, scope, current, validity):
    bound = bound_asx_estimate(survey, pin["original"], project, validity)
    later = survey.document(current["sha256"])
    if not bound or not later:
        return None
    edition, pdf, declaration, original_decision = bound
    original_table, report_table = pin["original"]["table"], pin["report_table"]
    before = read_classified_panel(pdf, original_table, pin["classification_rows"])
    after = read_classified_panel(later, report_table, pin["classification_rows"])
    source = scope["evidence"]
    if (not before or not after or not source["quote"].startswith(after.caption)
            or source["locator"].split(", columns", 1)[0] != after.locator
            or (before.columns, before.rows, before.cutoff) != (after.columns, after.rows, after.cutoff)):
        return None
    statement_id = bound_scope_statement_id(entries, scope, after.evidence_rows, source, validity)
    if not statement_id:
        return None
    day = original_decision.publication_date
    origin = source_anchor(edition, **_panel_evidence(before, original_table), published_at=day, rule=SCHEMA,
                           classified_panel=list(before.evidence_rows), cutoff=before.cutoff, intake_sha256=edition["receipt_sha256"],
                           declaration={"quote": declaration.text, "locator": declaration.locator},
                           temporal_decision_id=original_decision.decision_id, temporal_decision=original_decision.to_dict())
    if reaffirmation := pin.get("reaffirmation"):
        if reaffirmation["page"] != report_table["page"]:
            return None
        verified = _verified_reaffirmation(survey, reaffirmation, current, later, original_decision,
                                           report_table["last_row_line"], validity)
        if not verified:
            return None
        citation, decision = verified
        proof = source_anchor(current, page=citation.page, quote=citation.text, locator=citation.locator,
                              published_at=decision.publication_date, rule=SCHEMA, table_caption=after.caption,
                              table_reference=_panel_evidence(after, report_table), classified_panel=list(after.evidence_rows),
                              temporal_decision_id=decision.decision_id, temporal_decision=decision.to_dict(),
                              original_temporal_decision=original_decision.to_dict(), original_resource_release=origin)
    else:
        # A simultaneous rendition does not get the ASX proof's temporal identity.
        cover = pin["original"]["cover_date"]
        if not original_resource_quote(later, 1, cover) or not original_resource_quote(later, 1, declaration.text):
            return None
        proof = origin
        proof["metadata"]["matching_rendition"] = source_anchor(current, **_panel_evidence(after, report_table),
                                                               classified_panel=list(after.evidence_rows),
                                                               temporal_decision_id=validity.decision_id)
    return f"≤ {day}", proof, {"scope": scope["scope"], "statement_id": statement_id, "statement_date": day,
                               "date_basis": "PUBLICATION_UPPER_BOUND", "context": {"effective_date_upper_bound": day,
                               "method": "EFFECTIVE_DATE_BY_PUBLICATION"}}


def reviewed_classified_publication_date(inputs, project, entries, scoped, survey, qualified):
    """Bind a classified panel to an independently verified primary ASX publication."""
    profile = inputs.get("census_referenced_estimate_publications_v1", {})
    scopes = entries.get("mre_scope", ())
    if entries.get("mre_date") or len(scopes) != 1 or profile.get("schema") != SCHEMA:
        return None
    scope, = scopes
    source = scope["evidence"]
    pins = [pin for pin in profile.get("classified_panels", ()) if (pin["project_id"], pin["report_sha256"])
            == (project.project_id, source.get("sha256"))]
    if len(pins) != 1 or not (current := scoped.get(source["sha256"])):
        return None
    validity = display_temporal(qualified, current)
    if not validity or validity.status != "ELIGIBLE" or validity.decision_id != source["metadata"].get("temporal_decision_id"):
        return None
    try:
        return _classified_publication(survey, pins[0], project, entries, scope, current, validity)
    except (OSError, ValueError):
        return None
