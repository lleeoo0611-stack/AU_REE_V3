"""Find native resource table rows before any Project or science admission."""

from dataclasses import asdict, dataclass, replace
import re

from .documents import DocumentError, PDFDocument
from .pdf_parse_cache import parser_source_fingerprint
from .resource_table_binding import (
    CellBinding, Span, bind_page_row, candidate_caption_type, candidate_numeric_spans, classify_source_row,
    column_spans_overlap, find_first_table_row, find_table_header, is_numbered_table_caption,
    is_reviewed_resource_heading, layout_line_spans, normalize_table_label, original_line_span,
    resource_caption_type, resource_heading_type, table_caption_spans, trailing_grade_footnotes,
)


DISCOVERY_RULE = "native-resource-table-discovery-v3"
_ROW_LABEL = re.compile(
    r"(?:total|(?:grand|global|combined) total|(?:total |global |combined |overall )?"
    r"(?:mineral )?resources?|(?:global|combined|overall)|total (?:mre|measured|indicated|inferred))"
    r"(?:\s*[*†‡]|\s*\([a-z0-9]\))?", re.I,
)
_SHORT_TABLE_TITLE = re.compile(
    r"(?:[\w’'/-]+\s+){0,8}(?:mineral resources?|(?:ore|mineral) reserves?|exploration targets?)"
    r"(?:\s+(?:estimates?|statement|summary|totals?|table))?", re.I,
)
_SECTION_PREFIX = re.compile(r"^\d+(?:\.\d+)*\.?\s+")
_HEADING_CONTEXT = re.compile(
    r"\s*\((?:JORC(?: Code)?\s+20\d{2}|20\d{2}|[\w]+\s+20\d{2})\)\s*$", re.I,
)
_DATED_TITLE = re.compile(
    r"\s*(?:[–—:-]\s*|(?:as at|as of|effective)\s+)(?:\d{1,2}\s+)?[A-Za-z]{3,9}\s+20\d{2}\s*$", re.I,
)
_NAMED_TOTAL = re.compile(
    r"[\w-]+(?: [\w-]+){0,5}\s+mineral resource(?:\s+(?:inventory|estimate|total))?"
    r"\s*\((?:M|Measured)(?:\s*\+\s*(?:I|Ind|Inf|Indicated|Inferred)){1,2}\)", re.I,
)
_RESOURCE_ALIAS = re.compile(r'\bMineral Resource\s*\([\"“]Resource[\"”]\)', re.I)
_CUTOFF = re.compile(r"\bcut[- ]?offs?\b|\bCOG\b", re.I)
_RESERVE_OR_TARGET = re.compile(r"\b(?:ore reserves?|exploration targets?)\b", re.I)
_CONTINUATION = re.compile(r"\b(?:cont\.?|continued|continuation)\b", re.I)
_HEADER_MASS = re.compile(r"\b(?:tonnage|tonnes?|Mt|kt|Bt|t)\b", re.I)
_HEADER_ANALYTE = re.compile(r"\b(?:TREO|rare earth oxides?|REO)\b", re.I)
_HEADER_CLASS = re.compile(r"\b(?:classification|category|jorc|(?:resource )?class|deposit|prospect)\b", re.I)
_CLASS_LABEL = re.compile(r"(?:measured|indicated|inferred|ind\s*[+]\s*inf)", re.I)
_DISPLAY_AGGREGATE = re.compile(
    r"(?:total\s+)?(?:measured\s*(?:[+&]|and)\s*indicated|M\s*[+&]\s*I)(?:\s*\(M\s*[+&]\s*I\))?"
    r"(?:\s+total)?", re.I,
)
_AREA_HEADING = re.compile(r"area|block|deposit|domain|prospect", re.I)
_AREA_NAME = re.compile(r"[A-Za-z][A-Za-z ’'\-]{1,39}")
_AREA_COMPOUND_ID = re.compile(r"[0-9]{1,3}(?:\s*(?:&|and|/)\s*[0-9]{1,3}){1,3}", re.I)
_PROSE = re.compile(r"[.!?;]\s|\b(?:will|could|expects|has been|we have|released|announced|published)\b", re.I)
_MAX_TABLE_LINES = 34
_MAX_CAPTION_GAP = 5


@dataclass(frozen=True, slots=True)
class NativeResourceRow:
    physical_page: int
    caption_line: int
    row_line: int
    strategy: str
    cells: tuple[CellBinding, ...]
    context_anchors: tuple[Span, ...] = ()

    @property
    def row_locator(self) -> str:
        return f"PDF page {self.physical_page}, line {self.row_line}"


def _short_caption(raw: str) -> bool:
    title = _DATED_TITLE.sub("", _HEADING_CONTEXT.sub("", _SECTION_PREFIX.sub("", normalize_table_label(raw).rstrip(":"))))
    return bool(is_reviewed_resource_heading(title)
                or _SHORT_TABLE_TITLE.fullmatch(title) and not _PROSE.search(title))


def is_measured_indicated_label(label: str) -> bool:
    """Recognize a printed M&I row label, without treating individual classes as totals."""
    return bool(_DISPLAY_AGGREGATE.fullmatch(normalize_table_label(label)))


def _row_kind(raw: str, page: int, line: int, *, include_classified=False) -> str | None:
    spans = layout_line_spans(raw, page, line)
    if len(spans) < 3:
        return None
    tokens = candidate_numeric_spans(raw, page, line)
    if len(tokens) < 2:
        return None
    label = normalize_table_label(spans[0].text)
    if include_classified and label.casefold() == "totals" and tokens[0] == spans[1]:
        return "TOTAL"
    if (include_classified and label.casefold() in {"total", "totals"}
            and len(spans) > 2 and spans[1].text.casefold() == "inferred" and tokens[0] == spans[2]):
        return "CLASSIFIED_AGGREGATE"
    if include_classified and is_measured_indicated_label(label) and tokens[0] == spans[1]:
        return "CLASSIFICATION"
    if include_classified and re.fullmatch(r"sub[- ]?total", label, re.I) and tokens[0] == spans[1]:
        return "CLASSIFIED_AGGREGATE"
    if _ROW_LABEL.fullmatch(label) and tokens[0] == spans[1]:
        return "TOTAL"
    if label.casefold() == "all" and _CLASS_LABEL.fullmatch(normalize_table_label(spans[1].text)):
        return "TOTAL"
    if _NAMED_TOTAL.fullmatch(label):
        return "NAMED_SCOPE"
    if _CLASS_LABEL.fullmatch(label):
        return "CLASSIFICATION"
    if tokens[0] == spans[0]:
        return "CUTOFF" if len(spans) >= 4 else "UNLABELLED_BODY"
    return None


def _total_row(raw: str, page: int, line: int) -> bool:
    return _row_kind(raw, page, line) in {"TOTAL", "NAMED_SCOPE"}


def _registered_header(lines: tuple[str, ...], page: int, start: int, end: int, *, numbered_notes=None) -> bool:
    if start >= end:
        return False
    header = " ".join(lines[line - 1] for line in range(start, end))
    return bool(_HEADER_MASS.search(header) and (_HEADER_ANALYTE.search(header) or numbered_notes)
                and any(len(layout_line_spans(lines[i - 1], page, i)) >= 2 for i in range(start, end)))


def _numbered_row(document, page, row_line, caption_line, strategy, *, classified_aggregate=False):
    try:
        cells = bind_page_row(document, page=page, row_line=row_line, caption_line=caption_line)
    except DocumentError:
        return None
    # Continuations can use the previous grid. A local same-page structure
    # without bound roles is reported separately by the inventory review.
    bound = [cell for cell in cells if cell.variable]
    if len(bound) >= 2 or classified_aggregate and _separate_contained_panel(bound, cells):
        return NativeResourceRow(page, caption_line, row_line, strategy, cells)
    return None


def _separate_contained_panel(bound, cells):
    """Accept a standalone TREO mass alongside explicitly labelled non-TREO aggregates."""
    return (len(bound) == 1 and bound[0].variable == "contained_treo_kt" and bound[0].unit_label is not None
            and all(cell is bound[0] or cell.reason == "REPORTED_AGGREGATE_OR_ENRICHMENT_REQUIRES_OWN_CHEMICAL_CONTEXT"
                    for cell in cells))


def _accepted_caption(local, page, start, numbered, caption, first, data):
    kind = candidate_caption_type(local, page, caption, first, data)
    if kind is not None:
        return kind
    raw = " ".join(part.text for part in caption)
    if numbered and _CUTOFF.search(raw) and re.search(r"\bresource\b", raw, re.I):
        preceding = " ".join(normalize_table_label(line) for line in local[max(0, start - 13):start - 1])
        if _RESOURCE_ALIAS.search(preceding) and not _RESERVE_OR_TARGET.search(raw):
            return "MINERAL_RESOURCE_CUTOFF_ALIAS"
    return None


def _preceding_grid(local, page, row, first, data):
    """Start a separately captioned table panel only after exact prior body rows."""
    prior = next((line for line in range(row - 1, data - 1, -1)
                  if len(candidate_numeric_spans(local[line - 1], page, line)) >= 2), None)
    if prior is None:
        return first, data
    new_header = find_table_header(local, page, prior + 1, row)
    return (new_header, row) if _registered_header(local, page, new_header, row) else (first, data)


def _cutoff_anchors(local, page, first, data, row):
    cutoff = candidate_numeric_spans(local[row - 1], page, row)[0]
    headings = tuple(span for line in range(first, data) for span in layout_line_spans(local[line - 1], page, line)
                     if column_spans_overlap(span, cutoff))
    has_threshold = any(_CUTOFF.search(span.text) for span in headings)
    has_basis = any(_HEADER_ANALYTE.search(span.text) and re.search(r"%|\bppm\b", span.text, re.I) for span in headings)
    return (*headings, cutoff) if has_threshold and has_basis else ()


def _wrapped_area_anchors(local, page, first, data, row):
    """Recover a divided area label from the two lines adjoining its numbers."""
    if not first < row < len(local):
        return ()
    above = layout_line_spans(local[row - 2], page, row - 1)
    below = layout_line_spans(local[row], page, row + 1)
    if (len(above) != 1 or len(below) != 1 or not _AREA_NAME.fullmatch(above[0].text)
            or _ROW_LABEL.fullmatch(above[0].text) or _CLASS_LABEL.fullmatch(above[0].text)
            or _RESERVE_OR_TARGET.search(above[0].text)
            or not _AREA_COMPOUND_ID.fullmatch(below[0].text)
            or not column_spans_overlap(above[0], below[0])):
        return ()
    anchors = tuple(span for line in range(first, min(data, row - 1))
                    for span in layout_line_spans(local[line - 1], page, line)
                    if _AREA_HEADING.fullmatch(span.text) and column_spans_overlap(span, above[0]))
    values = candidate_numeric_spans(local[row - 1], page, row)
    if len(anchors) != 1 or not values or max(s.end_column for s in (*above, *below, *anchors)) >= values[0].start_column:
        return ()
    return (*anchors, *above, *below)


def _preceding_threshold(local, page, start, header):
    for line in range(header - 1, max(start - 1, header - 7), -1):
        label = local[line - 1]
        if candidate_numeric_spans(label, page, line) or is_numbered_table_caption(label):
            break
        if _CUTOFF.search(label) and re.search(r"\d\s*(?:%|ppm)\s+\w", label, re.I):
            return (original_line_span(local, line, page),)
    return ()


def _row_candidates(local, page, first_data, end, include_classified=False):
    kinds = [(line, kind) for line in range(first_data, end)
             if (kind := _row_kind(local[line - 1], page, line, include_classified=include_classified))]
    if include_classified:
        return tuple(kinds)
    # A single classified inventory may be the only printed row of its table.
    # Keep multi-row estimates anchored to their explicit total or cutoff series.
    classified = sum(kind == "CLASSIFICATION" for _, kind in kinds)
    primary = any(kind in {"TOTAL", "NAMED_SCOPE"} for _, kind in kinds)
    return tuple((line, kind) for line, kind in kinds if kind != "CLASSIFICATION" or (not primary and classified == 1))


def _layout_row(local, document, page, start, first, data, caption, line, row_kind, numbered, kind, continuation):
    if continuation:
        return _numbered_row(document, page, line, start, "NUMBERED_TABLE_CONTINUED") if row_kind == "TOTAL" else None
    if row_kind in {"CUTOFF", "UNLABELLED_BODY"}:
        context = _cutoff_anchors(local, page, first, data, line) if row_kind == "CUTOFF" else ()
        if not context:
            if numbered and kind == "MINERAL_RESOURCE" and (context := _wrapped_area_anchors(local, page, first, data, line)):
                if result := _numbered_row(document, page, line, start, "WRAPPED_RESOURCE_AREA_LABEL"):
                    return replace(result, context_anchors=context)
            return None
        strategy = "PRINTED_RESOURCE_CUTOFF_GRID"
    elif row_kind == "NAMED_SCOPE":
        first, data = _preceding_grid(local, page, line, first, data)
        context, strategy = (), "NAMED_RESOURCE_SUBTABLE"
    elif numbered and kind in {"MINERAL_RESOURCE", "PRINTED_CLASSIFIED_RESOURCE_CUTOFF"}:
        strategy = ("PRINTED_CLASSIFIED_RESOURCE_CUTOFF" if kind == "PRINTED_CLASSIFIED_RESOURCE_CUTOFF"
                    else "NUMBERED_RESOURCE_TABLE")
        result = _numbered_row(document, page, line, start, strategy,
                               classified_aggregate=row_kind == "CLASSIFIED_AGGREGATE")
        context = tuple(span for span in caption if _CUTOFF.search(span.text))
        return replace(result, context_anchors=context) if result and context else result
    else:
        context, strategy = (), "UNNUMBERED_RESOURCE_HEADING" if not numbered else "NUMBERED_RESOURCE_TABLE"
    if not _registered_header(local, page, first, data):
        return None
    cells = classify_source_row(local, page, line, first, data, caption)
    count = sum(cell.variable is not None for cell in cells)
    named_incompatible_row = (row_kind == "NAMED_SCOPE" and count == 1
                              and any(cell.variable == "ore_mt" for cell in cells)
                              and any(cell.reason == "CHEMICALLY_MODIFIED_TREO_IS_NOT_STANDARD_TREO" for cell in cells))
    if count >= 2 or named_incompatible_row:
        return NativeResourceRow(page, start, line, strategy, cells, context)
    return None


def _leading(local, document, page, start, end, numbered, include_classified=False):
    first_header = find_table_header(local, page, start + 1, end)
    first_data = find_first_table_row(local, page, first_header, end)
    caption = (table_caption_spans(local, page, start, first_header - 1) if numbered else
               (original_line_span(local, start, page),))
    kind = _accepted_caption(local, page, start, numbered, caption, first_header, first_data)
    continuation = numbered and _CONTINUATION.search(" ".join(item.text for item in caption))
    positive = {"MINERAL_RESOURCE", "MINERAL_RESOURCE_CUTOFF_ALIAS", "PRINTED_CLASSIFIED_RESOURCE_CUTOFF"}
    if kind not in positive and not (continuation and kind is None):
        return ()
    hits = []
    for line, row_kind in _row_candidates(local, page, first_data, end, include_classified):
        item = _layout_row(local, document, page, start, first_header, first_data, caption, line,
                           row_kind, numbered, kind, continuation)
        if item:
            hits.append(item)
    return tuple(hits)


def _trailing_row_cells(local, page, caption, headings, row_line):
    eligible = [line for line in headings if line < row_line]
    if not eligible:
        return (), None
    latest = eligible[-1]
    first_data = find_first_table_row(local, page, latest, row_line + 1)
    for header in reversed(eligible):
        if (find_first_table_row(local, page, header, row_line + 1) != first_data
                or any(_PROSE.search(local[line - 1]) for line in range(header, row_line))):
            break
        notes = trailing_grade_footnotes(local, page, header, first_data, caption[0].line)
        if (header != latest and not notes
                or not _registered_header(local, page, header, first_data, numbered_notes=notes)):
            continue
        cells = classify_source_row(local, page, row_line, header, first_data, caption, numbered_notes=notes)
        if sum(cell.variable is not None for cell in cells) >= 2:
            return cells, header
    return (), None


def _trailing(local, page, caption_line, start):
    # Some editions print the numbered caption below the table in layout text.
    if resource_heading_type(local[caption_line - 1].strip()) != "MINERAL_RESOURCE":
        return ()
    caption: tuple[Span, ...] = (original_line_span(local, caption_line, page),)
    earliest = max(start, caption_line - _MAX_TABLE_LINES)
    totals = [line for line in range(earliest, caption_line) if _total_row(local[line - 1], page, line)]
    if not totals or caption_line - totals[-1] > _MAX_CAPTION_GAP:
        return ()
    # A heading underneath a resource grid must not claim the preceding
    # reserves table. The previous caption is outside the body search window.
    if start > 1 and re.search(r"\b(?:reserves?|exploration targets?)\b", local[start - 2], re.I):
        return ()
    if any(re.search(r"^\s*(?:proved|proven|probable|ore reserves?)\b", line, re.I)
           for line in local[earliest - 1:totals[-1]]):
        return ()
    headings = [line for line in range(earliest, totals[-1])
                if _HEADER_CLASS.search(local[line - 1]) and len(layout_line_spans(local[line - 1], page, line)) >= 2]
    result = []
    for row_line in totals:
        cells, header = _trailing_row_cells(local, page, caption, headings, row_line)
        if cells:
            context = _preceding_threshold(local, page, earliest, header)
            result.append(NativeResourceRow(page, caption_line, row_line, "RESOURCE_CAPTION_BELOW_GRID", cells, context))
    return tuple(result)


def discover_page_rows(document: PDFDocument, *, page: int, include_classified: bool = False) -> tuple[NativeResourceRow, ...]:
    """Discover unambiguous candidate rows, retaining their original page and line."""
    local = tuple(document.locate(page).text.splitlines())
    if document.parse_cache is None:
        return _discover_rows(local, document, page, include_classified)
    parser = parser_source_fingerprint(
        "native_table_discovery.py", "resource_table_binding.py", "resource_table_layout.py", "normalization.py",
    )
    return document.cached_view(
        DISCOVERY_RULE, {"page": page, "layout_fingerprint": parser, "include_classified": include_classified},
        lambda: _discover_rows(local, document, page, include_classified),
        lambda rows: [asdict(row) for row in rows], restore_native_rows,
    )


def restore_native_rows(payload):
    return tuple(NativeResourceRow(
        **{**row, "cells": tuple(CellBinding.from_cache_payload(cell) for cell in row["cells"]),
           "context_anchors": tuple(Span(**span) for span in row["context_anchors"])},
    ) for row in payload)


def _discover_rows(local, document, page, include_classified):
    captions = [(line, is_numbered_table_caption(raw)) for line, raw in enumerate(local, start=1)
                if is_numbered_table_caption(raw) or _short_caption(raw)]
    hits: dict[int, list[NativeResourceRow]] = {}
    bottom_captions = set()
    for index, (caption_line, numbered) in enumerate(captions):
        previous = captions[index - 1][0] + 1 if index else 1
        following = captions[index + 1][0] if index + 1 < len(captions) else len(local) + 1
        end = min(following, caption_line + _MAX_TABLE_LINES + 1)
        for row in _leading(local, document, page, caption_line, end, numbered, include_classified):
            hits.setdefault(row.row_line, []).append(row)
        if not numbered:
            continue
        trailing = _trailing(local, page, caption_line, previous)
        if not trailing:
            continue
        # A grid before the first numbered label signals bottom captions. The
        # next grid cannot turn that label into a heading for another deposit.
        if (bottom_captions or not index or not captions[index - 1][1]
                or any(r.row_line not in hits for r in trailing)):
            bottom_captions.add(caption_line)
        elif len(trailing) == 1:
            header = find_table_header(local, page, caption_line + 1, end)
            data = find_first_table_row(local, page, header, end)
            if header < data < end and _row_candidates(local, page, data, end, True):
                continue
        for row in trailing:
            hits.setdefault(row.row_line, []).append(row)
    return tuple(row for _, items in sorted(hits.items()) if len(items) == 1
                 for row in items if row.caption_line not in bottom_captions or row.row_line < row.caption_line)
