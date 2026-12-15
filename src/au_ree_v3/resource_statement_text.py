"""Printed resource-statement vocabulary shared by native and reviewed readers."""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
import re
import unicodedata

from .normalization import KNOWN_OXIDE_SPECIES
from .observations import NUMBER, exact_value

_JORC_2012 = re.compile(
    r"\b(?:JORC(?:\s+Code)?[^.;]{0,30}2012|2012[^.;]{0,35}JORC(?:\s+Code)?|"
    r"2012 Edition of the Australasian Code for Reporting of Exploration Results, Mineral Resources and Ore Reserves)\b",
    re.I,
)
_CONTEXT_DATE_ROLE = re.compile(r"\b(?:as\s+at|as\s+of|effective(?:\s+date)?|(?:mineral\s+resources?|estimate)\s+at)\b", re.I)
CUTOFF_TERM = r"cut[\s\-−–]?off\b(?:\s+grade\b)?"
_CUTOFF_CONTINUATION = re.compile(r"\s*(?:[+\-−–]\s*\w|including\b|excluding\b|plus\b|minus\b)", re.I)
CUTOFF_ANALYTE = r"TREO(?:\s*[+\-−–]\s*(?:Ce(?:O2)?|Y(?:2O3)?|Sc(?:2O3)?))?|Nb2O5|P2O5|NdPr|MREO|THM"
CUTOFF_LITERAL = (
    rf"(?<![\w.,\-−–])(?P<amount>{NUMBER})(?:[-−–](?=ppm\b))?\s*"
    rf"(?P<unit>ppm\b|%)\s+(?P<analyte>{CUTOFF_ANALYTE})(?!\w)"
)
_CUTOFF_BEFORE = re.compile(rf"\b{CUTOFF_TERM}\s*(?:of|at|=|:)?\s*{CUTOFF_LITERAL}", re.I)
_CUTOFF_AFTER = re.compile(rf"{CUTOFF_LITERAL}\s+(?:(?:lower|upper)\s+)?{CUTOFF_TERM}", re.I)
_NO_CUTOFF = re.compile(r"^(?:Notes?:\s*)?No cut[ -]?off grade (?:has been|was) applied to (?:the|this) estimate\.", re.I)
_CUTOFF_NOTES = re.compile(r"^\s*notes?\s*:", re.I)
_NUMBERED_NOTE = re.compile(r"^\s*(?:\((\d{1,2})\)|(\d{1,2})[.)]|([*†‡]))\s+\S")
_ROW_NOTE = re.compile(r"\s*(?:\((\d{1,2})\)|([*†‡]))\s*$")
_OXIDE_NAMES = {species.upper(): species for species in KNOWN_OXIDE_SPECIES}
_TREO_DEFINITION = re.compile(
    r"TREO(?:\s*\(Total Rare Earth Oxides?\))?\s*=\s*"
    r"(?:Total Rare Earth Oxides?\s*(?:[–—-]\s*)?)?(.*)", re.I,
)


_SCOPE = re.compile(r"(?<![A-Za-z])Mineral Resource(?:s| Estimate| Statement)?\b", re.I)
_NON_RESOURCE = re.compile(r"\b(?:Ore Reserve|Exploration Target)\b", re.I)
_REGISTRY_QUALIFIER = re.compile(r"\s+(?:rare earths?|niobium|ree|project)\b.*", re.I)


def flatten_report_text(text: str) -> str:
    """Collapse PDF whitespace and normalize the fi ligature for exact-quote search."""
    return " ".join(text.split()).replace("ﬁ", "fi")


def reported_date_matches(quote, expected, *, effective):
    """Check the printed month or day and the required effective-date role."""
    if not isinstance(expected, str) or not re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", expected):
        return False
    parsed = date.fromisoformat(expected + "-01" if len(expected) == 7 else expected)
    month_year = rf"\b{parsed:%B},?\s+{parsed.year}\b"
    if len(expected) == 7:
        return bool(re.search(month_year, quote, re.I) and (not effective or "resourc" in quote.casefold()))
    return bool(re.search(rf"\b{parsed.day:02d}\s+{month_year}|\b{parsed.day}\s+{month_year}", quote, re.I)
                and (not effective or _CONTEXT_DATE_ROLE.search(quote)))


def reported_treo_species(quotes):
    """Resolve a single explicit TREO composition from compatible reported definitions."""
    definitions = []
    quotes = tuple(unicodedata.normalize("NFKC", quote) for quote in quotes)
    all_quotes = " ".join(quotes)
    if re.search(r"\bTREO and MREO estimates were derived by summing the individual kriged REO grades\b", all_quotes, re.I):
        for quote in quotes:
            match = re.search(r"\bTREO,\s+MREO,\s+([^.]*)", quote, re.I)
            if match:
                labels = re.split(r"\s*,\s*|\s+and\s+", match[1].strip())
                if len(labels) == 15 and len(set(part.upper() for part in labels)) == 15 and all(
                    label.upper() in _OXIDE_NAMES for label in labels
                ):
                    definitions.append(tuple(sorted(_OXIDE_NAMES[label.upper()] for label in labels)))
    for quote in quotes:
        match = _TREO_DEFINITION.fullmatch(quote.rstrip("."))
        if not match:
            continue
        labels = [part.strip().upper() for part in re.split(r"[, +]+", match[1].strip("() "))]
        if not labels or any(label not in _OXIDE_NAMES for label in labels) or len(labels) != len(set(labels)):
            return ()
        definitions.append(tuple(sorted(_OXIDE_NAMES[label] for label in labels)))
    return definitions[0] if definitions and len(set(definitions)) == 1 else ()


def reported_cutoff_matches(cutoff, quotes):
    """Verify the literal value, unit and named analyte as one original phrase."""
    fields = ("value", "unit", "analyte", "reported")
    if not all(isinstance(cutoff.get(field), str) and cutoff[field].strip() for field in fields):
        return False
    unit, analyte, reported, expected = (unicodedata.normalize("NFKC", cutoff[field])
                                        for field in ("unit", "analyte", "reported", "value"))
    literal = rf"(?<![\w.,\-−–])(?P<amount>{NUMBER})(?:[-−–](?=ppm\b))?\s*{re.escape(unit)}\s+{re.escape(analyte)}(?!\w)"
    match = re.fullmatch(literal, reported, re.I)
    if match is None or not re.fullmatch(NUMBER, expected) or exact_value(match["amount"]) != exact_value(expected):
        return False
    witness = rf"(?P<threshold>(?<![\w.,\-−–]){re.escape(reported)}(?!\w))"
    patterns = (re.compile(rf"\b{CUTOFF_TERM}\s*(?:of|at|=|:)?\s*{witness}", re.I),
                re.compile(rf"{witness}\s+(?:(?:lower|upper)\s+)?{CUTOFF_TERM}", re.I))
    for quote in quotes:
        normalized = unicodedata.normalize("NFKC", quote)
        if any(not _CUTOFF_CONTINUATION.match(normalized, item.end("threshold"))
               for pattern in patterns for item in pattern.finditer(normalized)):
            return True
    return False


def explicitly_unapplied_cutoff(text):
    """Read the original phrase stating that no cutoff was applied."""
    match = _NO_CUTOFF.match(text.strip())
    return match[0] if match else None


def cutoff_note_groups(lines, caption_length, marker):
    """Yield caption-relative slices of source notes with matching citation marks."""
    starts = [index for index in range(caption_length, len(lines)) if _CUTOFF_NOTES.match(lines[index])]
    if len(starts) != 1:
        return
    section, = starts
    if marker is None and lines[section].partition(":")[2].strip():
        yield section, section + 1
    boundary = next((index for index in range(section + 1, len(lines)) if not lines[index].strip()), len(lines))
    notes = {index: next(group for group in entry.groups() if group is not None)
             for index in range(section + 1, boundary) if (entry := _NUMBERED_NOTE.match(lines[index]))}
    for start, end in zip(notes, (*tuple(notes)[1:], boundary)):
        if (marker is None or notes[start] == marker) and end - start <= 6:
            yield start, end




def has_jorc_2012_statement(text: str) -> bool:
    """Return whether the report text names the 2012 JORC Code."""
    return bool(_JORC_2012.search(text))


def row_note_marker(label: str) -> str | None:
    """Return the trailing printed footnote marker on a table row label."""
    match = _ROW_NOTE.search(label)
    return next((part for part in match.groups() if part is not None), None) if match else None


def numbered_table_note(line: str) -> tuple[str, int] | None:
    """Read a printed note marker and its match end offset."""
    match = _NUMBERED_NOTE.match(line)
    if not match:
        return None
    return next(part for part in match.groups() if part is not None), match.end()


def cutoff_analyte_continues(text: str, offset: int) -> bool:
    """Reject a truncated match when the printed cutoff basis continues."""
    return bool(_CUTOFF_CONTINUATION.match(text, offset))


def explicit_cutoff_literals(text, additional=()):
    """Yield exact cutoff matches in grammar order, plus supplied local variants."""
    for pattern in (_CUTOFF_BEFORE, _CUTOFF_AFTER, *additional):
        for match in pattern.finditer(text):
            if not cutoff_analyte_continues(text, match.end("analyte")):
                yield pattern, match


@dataclass(frozen=True, slots=True)
class OriginalResourceQuote:
    """Original quote and its physical PDF location."""

    page: int
    locator: str
    text: str


def original_resource_quote(pdf, page, quote):
    """Locate one unique original quote and record its physical PDF lines."""
    if not quote or type(page) is not int or not 1 <= page <= len(pdf.pages):
        return None
    text = pdf.locate(page).text
    lines = text.splitlines()
    offsets = []
    fragments = []
    start = 0
    for line, raw in enumerate(lines, start=1):
        if printed := flatten_report_text(raw):
            offsets.append((start, line))
            fragments.append(printed)
            start += len(printed) + 1
    native = " ".join(fragments)
    matches = list(re.finditer(re.escape(flatten_report_text(quote)), native, re.I))
    if len(matches) != 1:
        return None
    match, = matches
    positions = [offset for offset, _ in offsets]
    first = offsets[bisect_right(positions, match.start()) - 1][1]
    last = offsets[bisect_right(positions, match.end() - 1) - 1][1]
    locator = f"PDF page {page}, line {first}" if first == last else f"PDF page {page}, lines {first}-{last}"
    return OriginalResourceQuote(page, locator, match[0])


def registered_resource_scope(cell, project):
    """Verify that a printed resource heading names the registered Project scope."""
    anchors = cell["caption_anchors"]
    caption = " ".join(part["text"] for part in anchors)
    if not is_mineral_resource_statement(caption):
        return None
    base, separator, specific = project.name.partition(" — ")
    name = re.sub(r"\s+(?:resource )?scope\b$", "", specific, flags=re.I) if separator else _REGISTRY_QUALIFIER.sub("", base)
    target = _scope_words(name)
    if not target or f" {target} " not in f" {_scope_words(caption)} ":
        return None
    locators = "; ".join(part["locator"] for part in anchors)
    return OriginalResourceQuote(anchors[0]["physical_page"], locators, caption)


def _scope_words(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def is_mineral_resource_statement(text: str) -> bool:
    """Match a mineral resource statement and exclude reserve or target wording."""
    return bool(_SCOPE.search(text) and not _NON_RESOURCE.search(text))


def registered_summary_scope(document, project, row, edition, decision, link):
    """Accept a short resource heading only for its exact registered deposit and printed class table."""
    if not link or link.get("lane") != "native":
        return None
    page, line = row.physical_page, row.caption_line
    if (link["project"] != project.project_id or link["page"] != page or link["line"] != row.row_line
            or link["sha256"] != document.source_sha256 or link["sha256"] != edition["sha256"]
            or link["receipt"] != edition["receipt_sha256"] or link["temporal"] != decision.decision_id
            or decision.status != "ELIGIBLE" or decision.source_sha256 != link["sha256"]
            or not 0 < line < row.row_line or link["title"]["line"] != line):
        return None
    if project.project_id not in edition["project_ids"] and not (link["parent"] and link["issuer"]):
        return None
    _, _, scope = project.name.partition(" — ")
    narrow = re.fullmatch(r"(.+?) resource scope", scope, re.I)
    if not narrow or re.search(r"(?i)\b(?:area|block|phase|zone|pit|stage|combined|total)\b",scope):
        return None
    lines = document.pages[page-1].splitlines()
    title = " ".join(lines[line-1].split())
    if title != link["title"]["quote"] or not re.fullmatch(
            rf"Table\s*\d+[a-z]?\s*[:.–-]\s*Summary of (?:[A-Za-z]+ 20\d\d )?{re.escape(narrow[1])} "
            r"Resources at [\d.]+\s*(?:ppm|%)\s*TREO%? cut[- ]?off\.?", title, re.I):
        return None
    block = " ".join(lines[line:min(line+5,row.row_line)])
    if (not re.search(r"\bTREO\b",block,re.I)
            or not re.search(r"\b(?:classification|category|measured|inferred|indicated)\b",block,re.I)
            or re.search(r"\b(?:reserves?|targets?|table\s*\d+)\b",block,re.I)):
        return None
    return original_resource_quote(document,page,title)
