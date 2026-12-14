"""Bind report-native qualifiers to an exact row in a replayed resource statement."""

from calendar import monthrange
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
import re
import unicodedata

from .documents import DocumentError, PDFDocument
from .normalization import reported_interval
from .observations import NUMBER
from .resource_statement_text import (
    CUTOFF_ANALYTE, CUTOFF_LITERAL, CUTOFF_TERM, cutoff_analyte_continues, cutoff_note_groups,
    explicit_cutoff_literals, has_jorc_2012_statement, numbered_table_note, original_resource_quote, reported_treo_species, row_note_marker,
)
from .resource_table_binding import Span, column_spans_overlap, layout_line_spans, original_line_span

RULE_VERSION = "resource-statement-qualifiers-v1"
_TABLE_ID = r"[A-Z]?\d+(?:[.\-−–]\d+)*"
_TABLE = re.compile(rf"^\s*(?P<kind>table|figure|appendix)\s+(?P<id>{_TABLE_ID})\b", re.I)
_PARTITION_LABEL = re.compile(r"(Measured|Indicated|Inferred|Sub[- ]?totals?|Totals?)(?:\s*\(\d+\))?", re.I)
_PROJECT_TOTAL = re.compile(rf"^Table\s+(?P<id>{_TABLE_ID})\s*[:.\-–—]\s*Total\s+(?P<name>.+?)\s+Project\b", re.I)
_CONTINUATION = re.compile(r"\s*[:.\-–—]?\s*\(?cont(?:inued|['’]?d)\)?\s*\.?\s*$", re.I)
_DETACHED = re.compile(
    r"^\s*(?:Sensitivity\s+(?:to|analysis)\b|Cut[\s\-−–]?off\s+(?:grade\s+)?sensitivity\b|"
    r"(?:Previous|Historical)\s+(?:Mineral\s+)?Resource\b)", re.I,
)
_EFFECTIVE = re.compile(
    r"\b(?:as\s+at|as\s+of|effective(?:\s+date)?|(?:mineral\s+resources?|estimate)\s+at)"
    r"\s*[:(]?\s*(?P<date>(?:\d{1,2}\s+)?[A-Za-z]+\s+\d{4}|\d{4}-\d{2}(?:-\d{2})?)\b", re.I,
)
_CAPTION_ESTIMATE_DATE = re.compile(
    rf"^\s*Table\s+{_TABLE_ID}\b.*?\bMineral Resource Estimate\s*"
    r"\((?P<date>(?:\d{1,2}\s+)?[A-Za-z]+\s+\d{4})\)(?:\d+)?[.]?\s*$",
    re.I,
)
_PUBLICATION_WORDING = re.compile(r"\b(?:announced|published|publication)\b", re.I)
_MONTHS = dict(zip(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"),
    range(1, 13),
))
_DIRECT_NOTES = re.compile(
    r"^\s*(?:Tonnages?\s+(?:are|is|reported)\b|(?:Grades?|Resources?)\s+(?:are|is)\s+(?:reported|expressed)\b"
    r"|Mineral Resources?\s+(?:are\s+)?classified\b|TREO\s*=|Parameters\s*:)", re.I,
)
_TABLE_WIDE_NOTE = re.compile(r"^Mineral Resources?\s+(?:are\s+)?reported\s+at\s+(?:a\s+)?cut[\s\-−–]?off\b", re.I)
_DRY_TONNAGE = re.compile(r"\b(?:dry\s+(?:metric\s+)?tonnes|tonnages?[^.]{0,38}dry\s+basis)\b", re.I)
_MATERIAL = {
    "WHOLE_ORE": re.compile(r"\b(?:whole[ -]ore|grades?\s+(?:in|of|based on)\s+(?:in[ -]situ|undiluted)\s+ore)\b", re.I),
    "CONCENTRATE": re.compile(r"\b(?:(?:grades?|resources?)\s+(?:in|of|based on)\s+(?:the\s+)?concentrate|concentrate\s+grades?)\b", re.I),
    "HEAVY_MINERAL": re.compile(r"\b(?:grades?\s+(?:in|of|based on)\s+(?:the\s+)?heavy mineral|heavy mineral\s+grades?)\b", re.I),
}
_GRADE_DENOMINATOR = {
    "DRY_MASS": re.compile(r"\bgrades?[^.;]{0,35}dry\s+(?:mass|weight|basis|ore|metric tonnes)\b", re.I),
    "WET_MASS": re.compile(r"\bgrades?[^.;]{0,35}wet\s+(?:mass|weight|basis|ore|metric tonnes)\b", re.I),
}
_OPERATOR = re.compile(r"(?:[<>]=?|[≥≤])\s*$")
_ABOVE_BELOW = re.compile(r"\b(?P<op>above|below)\s+(?:an?\s+)?$", re.I)
_CUTOFF_IS = re.compile(rf"\b{CUTOFF_TERM}\s+is\s+{CUTOFF_LITERAL}", re.I)
_CUTOFF_AFTER_DEFINITION = re.compile(
    rf"{CUTOFF_LITERAL}\s*\((?:TREO|total rare earth oxides?)\s+(?:minus|excluding|less)\s+cerium oxide\)"
    rf"\s+(?:(?:lower|upper)\s+)?{CUTOFF_TERM}", re.I,
)
_TREO_MINUS_CERIUM = re.compile(r"^TREO\s*[-−–]\s*Ce(?:O2)?$", re.I)
_CUTOFF_COMPARATOR = re.compile(
    rf"\bMineral Resource Estimate\s*[,;:]\s*(?P<analyte>{CUTOFF_ANALYTE})\s*"
    rf"(?P<operator>[<>]=?|[≥≤])\s*(?P<amount>{NUMBER})\s*(?P<unit>ppm\b|%)", re.I,
)
_SCOPED_RESOURCE_CUTOFF = re.compile(
    rf"\bInferred Mineral Resources?\s+at\s+[^.;]+?\s+above\s+{CUTOFF_LITERAL}", re.I,
)
_RESOURCE_BLOCK_THRESHOLD = re.compile(
    rf"\bMineral Resource\s+(?:is\s+)?reported\s+from\s+all\s+blocks[^.!?]{{0,130}}?"
    rf"\bwhere\s+(?:interpolated\s+)?block\s+grade\s+is\s*"
    rf"(?P<operator>[<>]=?|[≥≤])\s*(?P<amount>{NUMBER})\s*(?P<unit>ppm\b|%)\s*(?P<analyte>{CUTOFF_ANALYTE})",
    re.I,
)
_ECONOMIC_LITERAL = r"(?P<currency>US\$|A\$|AUD\s*|USD\s*)\s*(?P<amount>\d+(?:\.\d+)?)\s*/\s*(?:tonnes?\b|t\b)"
_ECONOMIC = (
    re.compile(rf"\b(?:{CUTOFF_TERM})(?:\s*\(cog\))?\s*(?:of|at|=|:)?\s*{_ECONOMIC_LITERAL}", re.I),
    re.compile(rf"{_ECONOMIC_LITERAL}\s+(?:cog\b|{CUTOFF_TERM})", re.I),
)
_ROLES = (
    "CUTOFF", "ESTIMATE_EFFECTIVE_DATE", "REPORTING_STANDARD", "MATERIAL_BASIS",
    "TONNAGE_BASIS", "GRADE_DENOMINATOR", "CHEMICAL_SPECIES",
)
_ROLE_ALIAS = {"EFFECTIVE_DATE": "ESTIMATE_EFFECTIVE_DATE", "JORC": "REPORTING_STANDARD",
               "CHEMICAL_DEFINITION": "CHEMICAL_SPECIES"}
_NOTE_HEADING = re.compile(r"^\s*notes?\s*:", re.I)
_SPACED_NOTE = re.compile(r"^(\s*\d{1,2})(?=\s{2,}[A-Za-z])")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
_RESOURCE_STATEMENT = re.compile(r"(?<![A-Za-z])(?:mineral resources?|resource estimate)\b", re.I)
_OTHER_ESTIMATE = re.compile(r"\b(?:ore reserves?|exploration targets?)\b", re.I)

_REVIEWED_DAY = re.compile(
    r"^Table\s+[\w.-]+[:.\s–-].{0,130}\bMineral Resources?(?: Estimate)?\b[^.!?]{0,105}?"
    r"\bat\s+(?P<day>\d{1,2})\s+(?P<month>[A-Za-z]{3})\s+(?P<year>\d{4})\b", re.I,
)
_REVIEWED_MONTH = re.compile(
    r"^Table\s+[\w.-]+[:.\s–-].{0,130}\bMineral Resource Estimates?\s+[-–—]\s+"
    r"(?P<date>[A-Za-z]+\s+\d{4})\s*$", re.I,
)
_NON_ESTIMATE_REVIEW_DATE = re.compile(r"\b(?:published|announced|publication|anticipated|expected|ore reserves?|exploration targets?)\b", re.I)


@dataclass(frozen=True, slots=True)
class _Witness:
    physical_page: int
    first_line: int
    last_line: int
    quote: str
    link_kind: str

    def evidence(self, source_sha256):
        line = (f"line {self.first_line}" if self.first_line == self.last_line
                else f"lines {self.first_line}-{self.last_line}")
        return {"physical_page": self.physical_page, "locator": f"PDF page {self.physical_page}, {line}",
                "quote": self.quote, "link_kind": self.link_kind, "source_sha256": source_sha256}


def _flat(text: str) -> str:
    return " ".join(text.split())


def _table_key(match):
    if match is None:
        return None
    return (match["kind"].casefold(), match["id"].casefold().translate(str.maketrans("−–", "--")))


def _cutoff_operator(text, start):
    prefix = text[max(0, start - 18):start]
    if found := _OPERATOR.search(prefix):
        return found[0].strip()
    if found := _ABOVE_BELOW.search(prefix):
        return ">" if found["op"].casefold() == "above" else "<"
    return ""


def reported_cutoff_values(text: str) -> tuple[dict, ...]:
    """Read thresholds explicitly labelled as cutoffs, retaining the original analyte and comparator."""
    literal = unicodedata.normalize("NFKC", _flat(text))
    searchable = re.sub(r"[<>]=?|[≥≤]", lambda match: " " * len(match[0]), literal)
    values = []
    for pattern, match in explicit_cutoff_literals(searchable, (_CUTOFF_IS, _CUTOFF_AFTER_DEFINITION)):
        if pattern is _CUTOFF_AFTER_DEFINITION and not _TREO_MINUS_CERIUM.fullmatch(match["analyte"]):
            continue
        prefix = literal[max(0, match.start("amount") - 5):match.start("amount")]
        if prefix.endswith(("−", "–", "-")) or prefix.rstrip().endswith(("~", "≈")):
            continue
        values.append({"kind": "GRADE", "amount": match["amount"], "unit": match["unit"].lower(),
                       "analyte": literal[match.start("analyte"):match.end("analyte")],
                       "operator": _cutoff_operator(literal, match.start("amount"))})
    for grammar in (_CUTOFF_COMPARATOR, _RESOURCE_BLOCK_THRESHOLD):
        for match in grammar.finditer(literal):
            if not cutoff_analyte_continues(literal, match.end("analyte")):
                values.append({"kind": "GRADE", "amount": match["amount"], "unit": match["unit"].lower(),
                               "analyte": match["analyte"], "operator": match["operator"]})
    for pattern in _ECONOMIC:
        for match in pattern.finditer(literal):
            currency = "USD" if match["currency"].strip().upper() in {"US$", "USD"} else "AUD"
            values.append({"kind": "ECONOMIC", "amount": match["amount"], "unit": f"{currency}/t",
                           "analyte": None, "operator": _cutoff_operator(literal, match.start("currency"))})
    unique = {}
    for value in values:
        unique.setdefault(_value_key("CUTOFF", value), value)
    return tuple(unique.values())


def resource_area_caption_cutoff(caption):
    """Read the declared abundance threshold in a classified area table title."""
    text = _flat(caption)
    matches = [match for match in _SCOPED_RESOURCE_CUTOFF.finditer(text)
               if not cutoff_analyte_continues(text, match.end("analyte"))]
    if len(matches) != 1:
        return None
    match, = matches
    return {"kind": "GRADE", "amount": match["amount"], "unit": match["unit"].casefold(),
            "analyte": match["analyte"], "operator": ">"}


def _estimate_dates(text):
    # Dates that qualify publications, deals or forecasts are not estimate dates.
    for clause in _SENTENCE_BREAK.split(text):
        if not _RESOURCE_STATEMENT.search(clause):
            continue
        yield from _printed_estimate_dates(clause)


def _printed_estimate_dates(clause):
    for match in _EFFECTIVE.finditer(clause):
        if parsed := _estimate_date_value(match["date"]):
            yield parsed


def _estimate_date_value(token):
    if "-" in token:
        parts = [int(part) for part in token.split("-")]
    else:
        words = token.casefold().split()
        month = _MONTHS.get(words[-2])
        if not month:
            return None
        parts = [int(words[-1]), month, *([int(words[0])] if len(words) == 3 else [])]
    try:
        parsed = date(*parts) if len(parts) == 3 else date(*parts, 1)
    except ValueError:
        return None
    day = len(parts) == 3
    return {"date": parsed.isoformat()[:10 if day else 7],
            "precision": "DAY" if day else "MONTH", "as_reported": token}


def reported_estimate_caption_date(caption):
    """Read a date attached to the estimate in a numbered mineral-resource table title."""
    caption = _flat(caption)
    match = _CAPTION_ESTIMATE_DATE.search(caption)
    if match and not (_OTHER_ESTIMATE.search(caption) or _PUBLICATION_WORDING.search(caption)):
        return _estimate_date_value(match["date"])
    return None


def resource_table_effective_date(caption):
    """Resolve one explicitly dated resource table heading for display evidence."""
    caption = _flat(caption)
    heading = _TABLE.match(caption)
    if (not heading or heading["kind"].casefold() != "table" or _OTHER_ESTIMATE.search(caption)
            or _PUBLICATION_WORDING.search(caption)):
        return None
    reported = reported_estimate_caption_date(caption)
    values = {(value["date"], value["precision"]): value for value in _estimate_dates(caption)}
    if reported:
        values[reported["date"], reported["precision"]] = reported
    return next(iter(values.values())) if len(values) == 1 else None


def reviewed_resource_effective_date(caption):
    """Read an explicit full or abbreviated estimate date in a numbered table caption."""
    if parsed := resource_table_effective_date(caption):
        return parsed
    if _NON_ESTIMATE_REVIEW_DATE.search(caption):
        return None
    if match := _REVIEWED_DAY.search(caption):
        month = next((word for word in _MONTHS if word[:3] == match["month"].lower()), None)
        if month:
            token = f"{match['day']} {month} {match['year']}"
            if parsed := _estimate_date_value(token):
                return {**parsed, "as_reported": " ".join(match.groups())}
    elif match := _REVIEWED_MONTH.fullmatch(caption):
        return _estimate_date_value(match["date"])
    return None


def resource_effective_by_cutoff(value, cutoff):
    """Require the whole reported estimate date precision to precede or equal the cutoff."""
    day = value["date"]
    if value["precision"] == "MONTH":
        year, month = map(int, day.split("-"))
        day = f"{day}-{monthrange(year, month)[1]}"
    return day <= cutoff


def _role_values(role, quote):
    text = _flat(quote)
    if role == "CUTOFF":
        return reported_cutoff_values(text)
    if role == "ESTIMATE_EFFECTIVE_DATE":
        return _estimate_dates(text)
    if role == "REPORTING_STANDARD":
        return ({"standard": "JORC_2012"},) if has_jorc_2012_statement(text) else ()
    if role == "TONNAGE_BASIS":
        return ({"basis": "DRY_MASS"},) if _DRY_TONNAGE.search(text) else ()
    if role == "CHEMICAL_SPECIES":
        # An individual native note can also define NdPr and other sums after the TREO definition.
        definition = re.sub(r"^\s*(?:\(\d+\)|\d+[.)])\s+", "", quote)
        definition = re.split(r"\.\s|\n\s*\w+\s*=", definition, maxsplit=1)[0]
        members = reported_treo_species((_flat(definition),))
        return ({"analyte": "TREO", "members": list(members)},) if members else ()
    patterns = _MATERIAL if role == "MATERIAL_BASIS" else _GRADE_DENOMINATOR
    return ({"basis": key} for key, pattern in patterns.items() if pattern.search(text))


def _value_key(role, value):
    if role == "ESTIMATE_EFFECTIVE_DATE":
        return value["date"], value["precision"]
    if role != "CUTOFF":
        return tuple((key, tuple(item) if isinstance(item, list) else item) for key, item in value.items())
    analyte = re.sub(r"\s+", "", (value["analyte"] or "").upper()).translate(str.maketrans("−–", "--"))
    operator = value["operator"].replace("≥", ">=").replace("≤", "<=")
    return value["kind"], Decimal(value["amount"].replace(",", "")), value["unit"], analyte, operator


def _anchor_line(document, span):
    result = document.locate(span.physical_page, line=span.line,
                             column=span.start_column, end_column=span.end_column)
    return result.text == span.text


def _row_note(line):
    row_label = re.split(r"\s{2,}", line.strip(), maxsplit=1)[0]
    return row_note_marker(row_label)


def _layout(document, caption, physical_page, row_line, row_text, trailing_headers=()):
    if not caption or not all(_anchor_line(document, span) for span in caption):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "QUALIFIER_CAPTION_DOES_NOT_REPLAY")
    first = caption[0]
    if any(span.physical_page != first.physical_page for span in caption) or tuple(
        span.line for span in caption
    ) != tuple(range(first.line, first.line + len(caption))):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "QUALIFIER_CAPTION_NOT_CONTIGUOUS")
    if document.locate(physical_page, line=row_line).text.strip() != row_text.strip():
        raise DocumentError("EVIDENCE_INSUFFICIENT", "QUALIFIER_ROW_DOES_NOT_REPLAY")
    page_lines = tuple(document.locate(physical_page).text.splitlines())
    marker = _table_key(_TABLE.match(first.text))
    start, header_end = first.line, caption[-1].line
    if trailing_headers:
        return _trailing_layout(document, caption, physical_page, row_line, trailing_headers, marker, page_lines)
    if first.physical_page != physical_page:
        if physical_page != first.physical_page + 1 or marker is None:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "QUALIFIER_CONTINUATION_NOT_ESTABLISHED")
        preceding = [(line, match) for line, raw in enumerate(page_lines[:row_line - 1], start=1)
                     if (match := _TABLE.match(raw))]
        if (not preceding or _table_key(preceding[-1][1]) != marker
                or not _CONTINUATION.fullmatch(page_lines[preceding[-1][0] - 1][preceding[-1][1].end():])):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "QUALIFIER_CONTINUATION_NOT_ESTABLISHED")
        start = header_end = preceding[-1][0]
    end = next((line for line in range(header_end + 1, len(page_lines) + 1)
                if _TABLE.match(page_lines[line - 1]) or _DETACHED.match(page_lines[line - 1])), len(page_lines) + 1)
    if not header_end < row_line < end:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "QUALIFIER_ROW_OUTSIDE_CAPTION_TABLE")
    return marker, start, header_end, end, page_lines


def inferred_table_header(document, row, caption):
    """Verify an explicit Inferred header attached to the only number row in its local grid."""
    if not caption or caption[-1].physical_page != row.physical_page or caption[-1].line >= row.row_line:
        return None
    by_role = {cell.variable: cell.header for cell in row.cells if cell.header}
    tonnes, grade = by_role.get("ore_mt"), by_role.get("grade")
    if not tonnes or not grade or tonnes.line != grade.line or tonnes.line <= caption[-1].line:
        return None
    page = row.physical_page
    native = document.locate(page).text.splitlines()
    printed = layout_line_spans(native[tonnes.line - 1], page, tonnes.line)
    if not printed or printed[0].text.casefold() != "inferred" or printed[0].end_column >= tonnes.start_column:
        return None
    line = native[row.row_line - 1]
    if not re.match(r"^\s*TOTALS?\s{2,}", line, re.I):
        return None
    _, _, _, end, _ = _layout(document, caption, page, row.row_line, line)
    table_rows = []
    for number in range(tonnes.line + 1, end):
        parts = layout_line_spans(native[number - 1], page, number)
        if sum(re.fullmatch(NUMBER, part.text) is not None for part in parts) >= 2:
            table_rows.append(number)
    if table_rows == [row.row_line]:
        return original_line_span(native, tonnes.line, page)
    return None


def indicated_resource_partition(document, row, caption):
    """Verify an Indicated row from a complete local Indicated/Inferred tonnage partition."""
    mass = next((cell for cell in row.cells if cell.variable == "ore_mt" and cell.header), None)
    page = row.physical_page
    if not mass or not caption or caption[-1].physical_page != page or mass.header.physical_page != page:
        return {}
    line = document.locate(page, line=row.row_line).text
    _, _, header_end, end, native = _layout(document, caption, page, row.row_line, line)
    if not header_end < mass.header.line < row.row_line:
        return {}
    witnesses = []
    for n in range(mass.header.line + 1, end):
        pieces = layout_line_spans(native[n - 1], page, n)
        if not pieces or not (label := _PARTITION_LABEL.fullmatch(pieces[0].text)):
            continue
        values = [cell for cell in pieces[1:] if column_spans_overlap(cell, mass.header) and re.fullmatch(NUMBER, cell.text)]
        if len(values) != 1:
            return {}
        witnesses.append((label[1].casefold().removesuffix("s"), values[0]))
    if [label for label, _ in witnesses] != ["indicated", "inferred", "total"] or witnesses[0][1] != mass.value:
        return {}
    indicated, inferred, total = (reported_interval(part.text) for _, part in witnesses)
    if max(total[1], indicated[1] + inferred[1]) > min(total[2], indicated[2] + inferred[2]):
        return {}
    return {"indicated_partition": {"unit": mass.unit, "mass_header": mass.header.to_dict(),
                                     "rows": [{"category": label, **part.to_dict()} for label, part in witnesses]}}


def _cutoff_partition_header(native, page, start, end, value):
    anchors = [span for number in range(start, end) for span in layout_line_spans(native[number - 1], page, number)
               if column_spans_overlap(span, value) and value.start_column - 2 <= span.start_column
               and span.end_column <= value.end_column + 2 and not re.fullmatch(NUMBER, span.text)]
    text = " ".join(span.text for span in anchors)
    if re.search(r"\bcut\s*[-–]?\s*off\b", text, re.I) and any(span.text.casefold().strip("()") in {"ppm", "%"} for span in anchors):
        return [span.to_dict() for span in anchors]
    return []


def _trailing_indicated_partition(document, row, caption):
    """Verify three same-cutoff ALL rows when their original caption follows the grid."""
    mass = next((cell for cell in row.cells if cell.variable == "ore_mt" and cell.header and cell.unit), None)
    page = row.physical_page
    if (not mass or not caption or caption[0].physical_page != page or mass.header.physical_page != page
            or not mass.header.line < row.row_line < caption[0].line):
        return {}
    native = document.locate(page).text.splitlines()
    pattern = re.compile(r"^\s*ALL\s+(Indicated|Inferred|Ind\s*\+\s*Inf)\s{2,}", re.I)
    witnesses = []
    for number in range(mass.header.line + 1, caption[0].line):
        line = native[number - 1]
        if not (label := pattern.match(line)):
            continue
        spans = layout_line_spans(line, page, number)
        values = [span for span in spans if column_spans_overlap(span, mass.header) and re.fullmatch(NUMBER, span.text)]
        cutoffs = [span for span in spans if label.end() < span.end_column < mass.header.start_column
                   and re.fullmatch(NUMBER, span.text)]
        if len(values) != 1 or len(cutoffs) != 1:
            return {}
        witnesses.append((label[1].casefold().replace(" ", ""), values[0], cutoffs[0]))
    if ([label for label, _, _ in witnesses] != ["indicated", "inferred", "ind+inf"]
            or witnesses[0][1] != mass.value or len({span.text for _, _, span in witnesses}) != 1):
        return {}
    headers = _cutoff_partition_header(native, page, max(1, mass.header.line - 8), row.row_line, witnesses[0][2])
    if not headers or not all(column_spans_overlap(witnesses[0][2], cutoff) for _, _, cutoff in witnesses):
        return {}
    indicated, inferred, total = (reported_interval(part.text) for _, part, _ in witnesses)
    if max(total[1], indicated[1] + inferred[1]) > min(total[2], indicated[2] + inferred[2]):
        return {}
    return {"indicated_partition": {"unit": mass.unit, "mass_header": mass.header.to_dict(), "cutoff_header": headers,
                                     "rows": [{"category": kind, "cutoff_anchor": cutoff.to_dict(), **value.to_dict()}
                                              for kind, value, cutoff in witnesses]}}


def _measured_indicated_subtotal(document, row, caption):
    """Bind a printed subtotal to both preceding classes and the same grid's total."""
    mass = next((cell for cell in row.cells if cell.variable == "ore_mt" and cell.header and cell.unit), None)
    page = row.physical_page
    if (not mass or not caption or caption[-1].physical_page != page or mass.header.physical_page != page
            or not caption[-1].line < mass.header.line < row.row_line):
        return {}
    line = document.locate(page, line=row.row_line).text
    _, _, _, end, native = _layout(document, caption, page, row.row_line, line)
    witnesses = []
    for number in range(mass.header.line + 1, end):
        spans = layout_line_spans(native[number - 1], page, number)
        if not spans or not any(re.fullmatch(NUMBER, span.text) for span in spans[1:]):
            continue
        label = _PARTITION_LABEL.fullmatch(spans[0].text)
        values = [span for span in spans[1:] if column_spans_overlap(span, mass.value) and re.fullmatch(NUMBER, span.text)]
        if not label or len(values) != 1:
            return {}
        witnesses.append((re.sub(r"[- ]", "", label[1].casefold()), values[0]))
    if ([label for label, _ in witnesses] != ["measured", "indicated", "subtotal", "inferred", "total"]
            or witnesses[2][1] != mass.value):
        return {}
    measured, indicated, subtotal, inferred, total = (reported_interval(span.text) for _, span in witnesses)
    if (max(subtotal[1], measured[1] + indicated[1]) > min(subtotal[2], measured[2] + indicated[2])
            or max(total[1], subtotal[1] + inferred[1]) > min(total[2], subtotal[2] + inferred[2])):
        return {}
    return {"measured_indicated_subtotal": {"unit": mass.unit, "mass_header": mass.header.to_dict(),
            "rows": [{"category": label, **span.to_dict()} for label, span in witnesses]}}


def qualify_table_class(document, row, caption, classification):
    """Keep a printed row class, or inherit an explicit class from its own table header."""
    if classification is None:
        return (None, None), {}
    if classification[0] == "UNASSIGNED_SUBTOTAL":
        if proof := _measured_indicated_subtotal(document, row, caption):
            return ("MEASURED_INDICATED_TOTAL", "mi"), proof
        return (None, None), {}
    if classification[0] == "INDICATED_ONLY":
        trailing = caption and caption[0].physical_page == row.physical_page and caption[0].line > row.row_line
        reader = _trailing_indicated_partition if trailing else indicated_resource_partition
        if witness := reader(document, row, caption):
            return classification, witness
        return (None, None), {}
    if classification[0] == "TOTAL" and (witness := inferred_table_header(document, row, caption)):
        return ("INFERRED_ONLY", "inf"), {"classification_header": witness.to_dict()}
    return classification, {}


def whole_project_resource_basis(document, caption):
    """Prove project-wide reporting from a local publisher note naming the same table and project."""
    if not caption or not (title := _PROJECT_TOTAL.match(caption[0].text)):
        return {}
    first = caption[0]
    page = first.physical_page
    prior = _flat(" ".join(document.locate(page).text.splitlines()[max(0, first.line - 30):first.line - 1]))
    table, name = (re.escape(title[label]) for label in ("id", "name"))
    note = re.compile(rf"\bThe Mineral Resources? shown in Table {table} are presented on a 100% {name} Project basis\.", re.I)
    matches = note.findall(prior)
    if len(matches) != 1 or not (proof := original_resource_quote(document, page, matches[0])):
        return {}
    return {"whole_project_basis": {"page": page, "quote": proof.text, "locator": proof.locator}}


def _trailing_layout(document, caption, page, row_line, headers, marker, lines):
    """Bound a same-page native panel whose verified caption follows its aggregate row."""
    first = caption[0]
    start = min(anchor.line for anchor in headers)
    header_end = max(anchor.line for anchor in headers)
    if (marker is None or first.physical_page != page or not 1 <= start <= header_end < row_line < first.line
            or len(set(headers)) < 2
            or any(anchor.physical_page != page or not _anchor_line(document, anchor) for anchor in headers)
            or any(_TABLE.match(raw) or _DETACHED.match(raw) for raw in lines[start - 1:first.line - 1])):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    return marker, start, header_end, first.line, lines


def _local_witnesses(caption, page, page_lines, start, header_end, end, row_line):
    first = caption[0]
    yield _Witness(first.physical_page, first.line, caption[-1].line, "\n".join(span.text for span in caption),
                   "TABLE_CAPTION")
    marker = _row_note(page_lines[row_line - 1])
    table_lines = page_lines[start - 1:end - 1]
    header_length = header_end - start + 1
    first_note = next((index for index, text in enumerate(table_lines) if _NOTE_HEADING.match(text)), len(table_lines))
    used_markers = {_row_note(text) for text in table_lines[header_length:first_note]} - {None}
    # Numeric footnote labels may be separated from prose by Poppler column padding.
    note_layout = (*table_lines[:first_note], *(_SPACED_NOTE.sub(r"\1.", text) for text in table_lines[first_note:]))
    for begin, stop in cutoff_note_groups(note_layout, header_length, None):
        quote = "\n".join(table_lines[begin:stop])
        note = numbered_table_note(note_layout[begin])
        note_marker = note[0] if note else None
        if (note_marker and note_marker != marker and (marker or note_marker in used_markers)
                and not _TABLE_WIDE_NOTE.match(note_layout[begin][note[1] - 1:])):
            continue
        if start + begin > row_line:
            yield _Witness(page, start + begin, start + stop - 1, quote, "TABLE_NOTE")
    for line in range(row_line + 1, end):
        quote = page_lines[line - 1].strip()
        if _DIRECT_NOTES.match(quote):
            yield _Witness(page, line, line, quote, "TABLE_NOTE")


def _unique_quote(document, page, quote):
    if not isinstance(quote, str) or not (words := _flat(quote).split()):
        return None
    try:
        lines = document.locate(page).text.splitlines()
    except DocumentError:
        return None
    page_quotes = "\n".join(lines)
    phrase = r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)"
    matches = tuple(re.finditer(phrase, page_quotes))
    if len(matches) != 1:
        return None
    match, = matches
    return _Witness(page, page_quotes.count("\n", 0, match.start()) + 1,
                    page_quotes.count("\n", 0, match.end()) + 1, match[0], "EXPLICIT_TABLE_CITATION")


def _mentions_table(quote, marker):
    if marker is None or marker[0] != "table":
        return False
    ids = rf"\bTables?\s+(?P<ids>{_TABLE_ID}(?:(?:,\s*(?:and\s+)?|\s+and\s+)(?:Table\s+)?{_TABLE_ID})*)"
    return any(marker[1] == item.lower().translate(str.maketrans("−–", "--"))
               for reference in re.finditer(ids, quote, re.I)
               for item in re.findall(_TABLE_ID, reference["ids"], re.I))


def _citation_link(document, witness, marker, target):
    quote = _flat(witness.quote)
    if not _mentions_table(quote, marker):
        return False
    # A nearby preceding narrative citation can identify a table even when a
    # different report chapter reuses the same number.
    if (witness.physical_page == target.physical_page and 0 < target.line - witness.last_line <= 8
            and not _OTHER_ESTIMATE.search(target.text) and _RESOURCE_STATEMENT.search(quote)
            and not _OTHER_ESTIMATE.search(quote)):
        lines = document.locate(witness.physical_page).text.splitlines()
        return not any(_TABLE.match(raw) or _DETACHED.match(raw) for raw in lines[witness.last_line:target.line - 1])
    # Otherwise require a unique primary table heading in the replayed source.
    headings = [raw for page in document.pages for raw in page.splitlines()
                if (match := _TABLE.match(raw)) and _table_key(match) == marker
                and not _CONTINUATION.fullmatch(raw[match.end():])]
    return len(headings) == 1


def _reviewed_witnesses(document, reviewed, local, marker, target, table_region):
    table_page, table_first, table_end = table_region
    for entry in reviewed:
        role = _ROLE_ALIAS.get(entry.get("role"), entry.get("role"))
        if role not in _ROLES:
            continue
        page = entry.get("physical_page", entry.get("page"))
        witness = _unique_quote(document, page, entry.get("quote"))
        if witness is None or (entry.get("locator") and entry["locator"] != witness.evidence(document.source_sha256)["locator"]):
            continue
        overlaps = (item for item in local if item.physical_page == page and
                    item.first_line <= witness.first_line <= witness.last_line <= item.last_line and
                    _flat(witness.quote) in _flat(item.quote))
        if (direct := next(overlaps, None)) is not None:
            yield role, _Witness(page, witness.first_line, witness.last_line, witness.quote, direct.link_kind)
            continue
        if page == table_page and table_first <= witness.first_line < table_end:
            # A review cannot detach a table-local quote from another row's footnote.
            continue
        for clause in _SENTENCE_BREAK.split(_flat(witness.quote)):
            if role in {"CUTOFF", "ESTIMATE_EFFECTIVE_DATE"} and (
                not _RESOURCE_STATEMENT.search(clause) or _OTHER_ESTIMATE.search(clause)
            ):
                continue
            if (tuple(_role_values(role, clause)) and (linked := _unique_quote(document, page, clause))
                    and _citation_link(document, linked, marker, target)):
                yield role, linked


def discover_cited_estimate_dates(document):
    """Locate date clauses that explicitly name a resource table for replay by the normal binder."""
    for number, page in enumerate(document.pages, 1):
        if not (_RESOURCE_STATEMENT.search(page) and _EFFECTIVE.search(page)):
            continue
        for block in document.blocks(number):
            for clause in _SENTENCE_BREAK.split(_flat(block.text)):
                if (len(clause) <= 480 and _RESOURCE_STATEMENT.search(clause) and not _OTHER_ESTIMATE.search(clause)
                        and _EFFECTIVE.search(clause) and re.search(r"\bTables?\s+\d", clause, re.I)):
                    yield {"role": "ESTIMATE_EFFECTIVE_DATE", "physical_page": number, "quote": clause}


def _result(document, role, witnesses):
    distinct = {}
    for witness in witnesses:
        values = tuple(_role_values(role, witness.quote))
        if role == "ESTIMATE_EFFECTIVE_DATE" and witness.link_kind == "TABLE_CAPTION":
            if caption_date := reported_estimate_caption_date(witness.quote):
                values += (caption_date,)
        for value in values:
            _, supporting = distinct.setdefault(_value_key(role, value), (value, []))
            evidence = witness.evidence(document.source_sha256)
            if evidence not in supporting:
                supporting.append(evidence)
    if not distinct:
        return {"status": "UNBOUND", "value": None, "witnesses": [], "reason": "NO_LINKED_NATIVE_QUALIFIER"}
    if len(distinct) == 1:
        value, supporting = next(iter(distinct.values()))
        return {"status": "BOUND", "value": value, "witnesses": supporting, "reason": "LINKED_NATIVE_QUALIFIER"}
    return {"status": "CONFLICT", "value": None, "reason": "INCONSISTENT_LINKED_NATIVE_QUALIFIERS",
            "witnesses": [proof for _, supporting in distinct.values() for proof in supporting],
            "alternatives": [{"value": value, "witnesses": witnesses} for value, witnesses in distinct.values()]}


def bind_statement_qualifiers(
    document: PDFDocument,
    caption: tuple[Span, ...],
    *,
    physical_page: int,
    row_line: int,
    row_text: str,
    reviewed: Iterable[Mapping] = (),
    trailing_headers: tuple[Span, ...] = (),
    include_table_witnesses: bool = False,
) -> dict:
    """Replay a table row and resolve each qualifier independently against native PDF evidence."""
    marker, start, header_end, end, lines = _layout(document, caption, physical_page, row_line, row_text, trailing_headers)
    local = tuple(_local_witnesses(caption, physical_page, lines, start, header_end, end, row_line))
    reviewed_evidence = tuple(_reviewed_witnesses(
        document, reviewed, local, marker, caption[0], (physical_page, start, end),
    ))
    roles = {role: _result(document, role, (*local, *(item for key, item in reviewed_evidence if key == role)))
             for role in _ROLES}
    result = {"rule_version": RULE_VERSION, "source_sha256": document.source_sha256,
              "row_locator": document.locate(physical_page, line=row_line).locator, "roles": roles}
    if include_table_witnesses:
        result["table_witnesses"] = [witness.evidence(document.source_sha256) for witness in local]
    return result


def qualifier_display_context(report: dict) -> dict[str, str]:
    """Project bound scope qualifiers while retaining a locator and explicit conflicts."""
    context = {}
    for role, result in report["roles"].items():
        if result["status"] != "BOUND":
            continue
        value = result["value"]
        key = role.lower()
        if role == "CUTOFF":
            key = "reported_cutoff"
            text = " ".join(part for part in (value["operator"] + value["amount"], value["unit"], value["analyte"]) if part)
        elif role == "CHEMICAL_SPECIES":
            text = " + ".join(value["members"])
        elif role == "ESTIMATE_EFFECTIVE_DATE":
            text = value["date"]
        else:
            text = next(iter(value.values()))
        context[key] = text
        context[f"{key}_locator"] = result["witnesses"][0]["locator"]
    conflicts = [role for role, result in report["roles"].items() if result["status"] == "CONFLICT"]
    if conflicts:
        context["qualifier_conflicts"] = ", ".join(conflicts)
    return context


_FIELDS = {"ore_mt": "ore_mt", "grade": "treo_grade", "contained_treo_kt": "treo_kt"}
_UNITS = {"ore_mt": {"mt", "kt", "t"}, "grade": {"ppm", "%"}, "contained_treo_kt": {"kt", "t"}}
_SPLIT_MASS = {"million": "Mt", "thousand": "kt"}
DISPLAY_MASS = {"ore_mt": "Mt", "contained_treo_kt": "kt"}
DISPLAY_OXIDES = frozenset("la2o3 ceo2 pr6o11 nd2o3 sm2o3 eu2o3 gd2o3 tb4o7 dy2o3 ho2o3 er2o3 tm2o3 yb2o3 lu2o3 y2o3".split())


def _split_mass_scale(item):
    """Keep a printed scale split over adjacent native header tiers."""
    tiers = item.header_tiers
    if item.variable != "ore_mt" or item.unit != "t" or len(tiers) != 2:
        return item
    above, below = tiers
    prefix = above.text.casefold().split()[-1]
    if below.text.casefold().split()[-1] == "tonnes" and prefix in _SPLIT_MASS and above.line < below.line:
        return replace(item, unit=_SPLIT_MASS[prefix])
    return item


def measurement_role(item, tag, material):
    """One decision for both extraction and audit. Do not guess the basis or scale of an unlabelled token."""
    variable, unit = item.variable, (item.unit or "").casefold()
    if not item.header or not variable:
        return None, "COLUMN_ROLE"
    if not item.raw_rounding_interval:
        return None, "QUANTITY_INVALID"
    if variable in _FIELDS:
        if not tag:
            return None, "JORC_CLASSIFICATION_UNBOUND"
        if variable == "grade" and item.chemical_basis != "TREO":
            return None, "CHEMICAL_BASIS_MISMATCH"
        scale = item.unit == DISPLAY_MASS.get(variable, item.unit) or item.unit_label is not None
        if variable == "ore_mt" and unit == "t":
            scale = item.unit_label is not None and re.search(r"^\(t\)$|\(t\)\s*$", item.unit_label.text)
        if unit not in _UNITS[variable] or not scale:
            return None, "UNIT_UNBOUND"
        return f"{tag}_{_FIELDS[variable]}", None
    species = variable.removesuffix("_ppm")
    if species not in DISPLAY_OXIDES or (item.chemical_basis or "").casefold() != species:
        return None, "CHEMICAL_BASIS_UNBOUND"
    if unit not in {"ppm", "%"}:
        return None, "UNIT_UNBOUND"
    if not material and unit != "ppm":
        return None, "MATERIAL_BASIS_UNBOUND"
    return f"el_{species}", None


def measurement_items(row, tag, material, checks):
    for original in row.cells:
        item = _split_mass_scale(original)
        field, issue = measurement_role(item, tag, material)
        checks.append(dict(field=field, unit=item.unit, issue=issue))
        if field:
            yield field, item
