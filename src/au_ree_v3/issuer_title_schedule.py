"""Read dated project holdings and historical title registers from issuer reports."""

import re

from .development import reported_calendar_date
from .exchange_listing import same_registered_issuer
from .issuer_status import index_scope_aliases
from .resource_statement_text import original_resource_quote

_QUARTER_END = re.compile(
    r"^(?P<issuer>.+?)\s+[–—-]\s+Activities Report for the Period ending (?P<day>\d{1,2} [A-Za-z]+ \d{4})$",
    re.I,
)
_QUARTER_LABEL = re.compile(r"^Tenement Information \(Listing Rule 5\.3\.3\)$", re.I)
_QUARTER_TABLE = re.compile(r"^Project Tenement Current Holding Holder Comments$", re.I)
_ANNUAL_LABEL = re.compile(r"^Schedule of Tenements$", re.I)
_AS_OF = re.compile(r"^As at (?P<day>\d{1,2} [A-Za-z]+ \d{4})$", re.I)
_PROPERTY_TABLE = re.compile(r"^Property Tenement Location Registered Owner Ownership$", re.I)
_RELINQUISHED_TABLE = re.compile(r"^Holder Project Tenement Location Lease Status$", re.I)
_TITLE = re.compile(r"(?:EL|E|L|RL|ML)\s*\d{1,5}/\d{1,5}", re.I)
_POSITIVE_HOLDING = re.compile(r"(?:100(?:\.0+)?|[1-9]\d?(?:\.\d+)?)(?:\s+\w+[,.]?\s+\d+(?:\.\d+)?)?")
_WITHDRAWN = re.compile(r"Relinquished(?:/Forfeited)?|Forfeited", re.I)


def _day(part, latest):
    if part:
        try:
            date = reported_calendar_date(part["day"])
        except ValueError:
            return None
        if date and len(date) == 10 and date <= latest:
            return date
    return None


def _actual_rows(lines, header, title_index):
    title_column = lines[header].casefold().index("tenement")
    for pos, raw in enumerate(lines[header + 1:], header + 1):
        literal = " ".join(raw.split())
        if not literal or re.fullmatch(r"(?:Description|\(%\)|For personal use only)", literal, re.I):
            continue
        cells = re.split(r"\s{2,}", raw.strip())
        if len(cells) <= title_index or not _TITLE.fullmatch(cells[title_index]):
            if len(cells) == 1 and raw.index(cells[0]) >= title_column and not re.search(r"[\d():]", literal):
                continue
            break
        yield pos, cells


def _quarterly_panel(lines, project, latest):
    match = _QUARTER_END.fullmatch(" ".join(lines[0].split())) if lines else None
    if not match or not same_registered_issuer(match["issuer"], project.developer) or not (date := _day(match, latest)):
        return None
    headings = [i for i, line in enumerate(lines) if _QUARTER_LABEL.fullmatch(line.strip())]
    if len(headings) != 1:
        return None
    start, = headings
    header = next((i for i in range(start + 1, min(start + 5, len(lines)))
                   if _QUARTER_TABLE.fullmatch(" ".join(lines[i].split()))), None)
    if header is not None and header + 1 < len(lines) and lines[header + 1].strip() == "(%)":
        return header, date, lines[0], lines[start]


def quarterly_issuer_title_rows(document, project, temporal):
    """Return explicit positive holding rows, with the raw schedule date and wording."""
    if not document or not (proven := getattr(temporal, "earliest_proven_public_date", None)):
        return
    names = {value.casefold() for value in index_scope_aliases(project)}
    for page, body in enumerate(document.pages, 1):
        lines = body.splitlines()
        panel = _quarterly_panel(lines, project, min(temporal.cutoff, proven))
        if not panel:
            continue
        header, date, date_anchor, heading = panel
        for pos, cells in _actual_rows(lines, header, 1):
            if len(cells) < 4 or cells[0].casefold() not in names or not _POSITIVE_HOLDING.fullmatch(cells[2]):
                continue
            if quote := original_resource_quote(document, page, lines[pos]):
                yield cells[1], date, quote, {"scope": cells[0], "reported_holding": cells[2], "reported_party": cells[3],
                    "role": "ISSUER_REPORTED_TENEMENT_AS_OF_SCHEDULE",
                    "printed_heading": " ".join(heading.split()), "printed_header": " ".join(lines[header].split()),
                    "period_anchor": " ".join(date_anchor.split())}


def _annual_scope(document, project):
    if not (project.developer and project.listing_code):
        return False
    publisher = re.escape(project.developer)
    ticker = re.escape(project.listing_code)
    return any(re.search(rf"\b{publisher}\s*\(ASX:\s*{ticker}\)", " ".join(page.split()), re.I)
               for page in document.pages[:8])


def _dated_property_rows(document, page, lines, start, project, states, names, latest):
    if start + 2 >= len(lines) or not _annual_scope(document, project):
        return
    date = _day(_AS_OF.fullmatch(" ".join(lines[start + 1].split())), latest)
    if not date:
        return
    for header in range(start + 2, min(start + 10, len(lines))):
        if not _PROPERTY_TABLE.fullmatch(" ".join(lines[header].split())):
            continue
        for pos, cells in _actual_rows(lines, header, 1):
            if (len(cells) != 5 or cells[0].casefold() not in names or cells[2].casefold() not in states
                    or not re.fullmatch(r"\d{1,3}(?:\.\d+)?%", cells[4])):
                continue
            if quote := original_resource_quote(document, page, lines[pos]):
                yield cells[1], date, quote, {"scope": cells[0], "reported_party": cells[3],
                    "role": "HISTORICAL_ISSUER_REPORTED_TENEMENT",
                    "reported_holding": cells[4], "location": cells[2], "printed_header": " ".join(lines[header].split()),
                    "period_anchor": " ".join(lines[start + 1].split())}


def _withdrawn_title_rows(document, page, lines, start, project, states, names):
    prior = (line.strip().removesuffix(" AND CONTROLLED ENTITIES") for line in lines[:start])
    if not any(same_registered_issuer(line, project.developer) for line in prior):
        return
    header = next((n for n in range(start + 1, min(start + 5, len(lines)))
                   if _RELINQUISHED_TABLE.fullmatch(" ".join(lines[n].split()))), None)
    if header is None:
        return
    for pos, cells in _actual_rows(lines, header, 2):
        if len(cells) != 5 or cells[1].casefold() not in names or not _WITHDRAWN.fullmatch(cells[4]):
            continue
        location = lines[pos - 1].strip().rstrip(",")
        if cells[3] != "Australia" or location.casefold() not in states:
            continue
        if quote := original_resource_quote(document, page, lines[pos - 1] + " " + lines[pos]):
            yield cells[2], "", quote, {"scope": cells[1], "reported_status": cells[4],
                "role": "HISTORICAL_ISSUER_REPORTED_TENEMENT",
                "reported_party": cells[0], "location": location, "printed_header": " ".join(lines[header].split())}


def historical_issuer_title_rows(document, project, temporal, state_names):
    """Read dated holdings or explicit relinquishment, preserving the historical role."""
    if not document or not state_names or not (proven := getattr(temporal, "earliest_proven_public_date", None)):
        return
    names = {name.casefold() for name in index_scope_aliases(project)}
    states = {state.casefold() for state in state_names}
    latest = min(temporal.cutoff, proven)
    for page, body in enumerate(document.pages, 1):
        lines = body.splitlines()
        starts = [n for n, line in enumerate(lines) if _ANNUAL_LABEL.fullmatch(line.strip())]
        if len(starts) == 1:
            start, = starts
            yield from _dated_property_rows(document, page, lines, start, project, states, names, latest)
            yield from _withdrawn_title_rows(document, page, lines, start, project, states, names)
