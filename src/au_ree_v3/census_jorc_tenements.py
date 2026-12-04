"""Read issuer-reported title references in the JORC exploration-results commentary column."""

import re

from .documents import DocumentError
from .issuer_status import bind_index_scope, discover_named_project_witnesses
from .project_scope_evidence import verify_registered_scope
from .resource_table_binding import layout_line_spans, original_line_span
from .resource_table_layout import Span


_EXPLORATION = re.compile(r"^Section 2[:.]? Reporting of Exploration Results$", re.I)
_HEADERS = ("criteria", "jorc code explanation", "commentary")
_CRITERION = "mineral tenement and land tenure status"
_EXCLUSIVE_RESULT = re.compile(
    r"^Results are reported from solely within (?P<title>(?:EPM|EL|ML|RL|MDL)\s*\d{1,6})\.(?:\s|$)", re.I,
)


def _headings(lines, page, section):
    for i, raw in enumerate(lines[section:], section + 1):
        columns = layout_line_spans(raw, page, i, disjoint=True)
        if tuple(col.text.casefold() for col in columns) == _HEADERS:
            return columns
    return ()


def _reviewed_title_row(lines, page, headings):
    left_stop, right_start = headings[1].start_column, headings[2].start_column
    for i, raw in enumerate(lines[headings[0].line:], headings[0].line + 1):
        if raw[:left_stop - 1].strip().casefold() != "mineral":
            continue
        if i + 5 > len(lines):
            return None
        label = " ".join(" ".join(line[:left_stop - 1].split()) for line in lines[i - 1:i + 5]).split()
        if " ".join(label).casefold() != _CRITERION:
            continue
        commentary = [part for part in layout_line_spans(raw, page, i, disjoint=True) if part.start_column >= right_start]
        if len(commentary) != 1:
            continue
        part, = commentary
        if statement := _EXCLUSIVE_RESULT.match(part.text):
            quote = statement[0].strip()
            return statement["title"], Span(page, i, part.start_column, part.start_column + len(quote) - 1, quote)
    return None


def jorc_report_title_facts(document, edition, project):
    """Tie a literal title to a single-project original and the correct JORC table cell."""
    if not document:
        return
    sections = []
    for page, native in enumerate(document.pages, 1):
        lines = native.splitlines()
        sections.extend((page, lines, i) for i, raw in enumerate(lines, 1) if _EXPLORATION.fullmatch(" ".join(raw.split())))
    if len(sections) != 1 or tuple(edition["project_ids"]) != (project.project_id,):
        return
    (page, lines, section), = sections
    heading = _headings(lines, page, section)
    if not heading or not (record := _reviewed_title_row(lines, page, heading)):
        return
    witness = next(discover_named_project_witnesses(document, edition["source_key"], project, max_pages=1), None)
    if not witness:
        return
    project_anchor = bind_index_scope(document, edition["source_key"], project, witness)
    title, anchor = record
    yield title, anchor, project_anchor, original_line_span(lines, section, page), heading[2]


def reviewed_issuer_title_anchors(project, checked_editions, survey, bindings):
    """Replay exact, scoped issuer title references against the display Temporal Gate."""
    editions = {edition["sha256"]: (edition, time) for edition, time in reversed(checked_editions)}
    for pin in bindings:
        if pin["project_id"] != project.project_id or pin.get("role") != "ISSUER_TITLE_REFERENCE":
            continue
        verified = editions.get(pin["source_sha256"])
        if not verified:
            continue
        edition, time = verified
        if time.status != "ELIGIBLE" or time.source_sha256 != edition["sha256"]:
            continue
        try:
            document = survey.document(edition["sha256"])
            if document is None:
                continue
            anchor = verify_registered_scope(document, edition, project, pin, "tenements")
        except (DocumentError, OSError, ValueError):
            continue
        yield pin["name"], anchor, edition, time
