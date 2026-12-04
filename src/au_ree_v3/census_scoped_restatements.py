"""Replay a scope-specific estimate restatement back to its issuer archive."""

import re
from urllib.parse import urlsplit

from .census_display_evidence import display_temporal, source_anchor
from .census_public_disclosures import exact_public_response, public_intake_rows
from .contracts.temporal import HISTORICAL_RESOURCE_PUBLICATION_RULE, TemporalEvidence, evaluate_temporal
from .development import publication_calendar_date
from .issuer_publication import (
    PUBLICATION_SCHEMA, parse_weblink_archive, verify_publisher_edition, weblink_archive_feed,
)
from .resource_statement_qualifiers import bind_statement_qualifiers
from .resource_statement_text import original_resource_quote
from .resource_table_binding import column_spans_overlap, layout_line_spans, original_line_span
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
    sha, url, intake = (identity[key] for key in ("sha256", "url", "intake_sha256"))
    response = exact_public_response(store, public_intake_rows(store, intake), url, "application/pdf")
    if response["sha256"] != sha:
        raise ValueError("The public identity notice differs from the pinned edition")
    edition = {"sha256": sha, "url": url, "final_url": url, "receipt_sha256": intake}
    publisher = verify_publisher_edition(
        {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH", "source_sha256": sha, "capture_sha256": intake},
        receipt={"requested_url": url, "final_url": url}, edition=edition, timezone=survey.research_timezone, reference_sha=intake,
    )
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
