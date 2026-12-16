"""Candidate-only row geometry and source-aligned PDF table columns."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
from math import isfinite
import re
from typing import Callable, Iterator

from .documents import DocumentError
from .normalization import KNOWN_OXIDE_SPECIES
from .pdf_parse_cache import PDFViewKey, active_pdf_parse_cache, parser_source_fingerprint
from .resource_table_binding import (
    candidate_header_role, candidate_header_unit, candidate_number_match, has_held_resource_header,
    has_non_resource_material_header, normalize_table_label, resource_heading_type,
)

RULE = "resource-table-coordinate-layout-v1"
METHODS = ("pymupdf", "pdfplumber")
PDFBox = tuple[float, float, float, float]
_NUMBERED_TITLE = re.compile(r"^(?:table|appendix)\s+[A-Z]?\d+(?:[.-]\d+)*\b", re.I)
_NAMED_RESOURCE = re.compile(r"^(?:[\w’'/-]+\s+){0,8}mineral resources?"
                             r"(?:\s+(?:estimates?|statement|summary|table))?[:.]?$", re.I)
_RARE_EARTH = re.compile(r"\b(?:TREO|REO|rare[ -]earths?|REE|Nd2O3|Pr6O11)\b", re.I)
_TOTAL = re.compile(r"\b(?:totals?|overall|combined|global)\b", re.I)
_SUBTOTAL = re.compile(r"\bsub[ -]?total\b", re.I)
_CLASS = re.compile(r"\b(?:measured|indicated|inferred|ind|inf)\b", re.I)
_CATEGORY = {"measured": "MEASURED", "indicated": "INDICATED", "inferred": "INFERRED",
             "ind": "INDICATED", "inf": "INFERRED"}
_UNIT_ONLY = re.compile(r"\s*[([\s]*(?:ppm|(?:k|m)?g\s*/\s*t|Bt|Mt|kt|t|%|[‘’']?000|billion|million|thousand)"
                        r"(?:\s+tonnes?)?[\])\s]*", re.I)
_SCALE = re.compile(r"^\s*\(?(?:million|billion|thousand|[‘’']?000)\)?\s*$", re.I)
_GRAMS_PER_TONNE = re.compile(r"(?<!\w)(?:g|mg)\s*/\s*t(?!\w)", re.I)
_BODY = re.compile(r"\b(?:will|could|expects|has been|we have|released|announced|published)\b", re.I)
_FORMULAS = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    + "|".join(r"\s*".join(re.escape(char) for char in part) for part in sorted(KNOWN_OXIDE_SPECIES))
    + r")(?![A-Za-z0-9])", re.I,
)


@dataclass(frozen=True, slots=True)
class PositionedText:
    """Original PDF text and its top-left coordinate rectangle."""

    text: str
    bbox: PDFBox


@dataclass(frozen=True, slots=True)
class GeometryCell:
    """One original number with optional local, source-derived column witnesses."""

    physical_page: int
    text: str
    bbox: PDFBox
    raw_text: str
    role: str | None = None
    unit: str | None = None
    header: str | None = None
    header_bbox: PDFBox | None = None
    unit_text: str | None = None
    unit_bbox: PDFBox | None = None
    chemical_basis: str | None = None

    @property
    def locator(self) -> str:
        return _locator(self.physical_page, self.bbox)


@dataclass(frozen=True, slots=True)
class GeometryRow:
    """Source-only detection. A printed aggregate can have unspecified class."""

    physical_page: int
    bbox: PDFBox
    text: str
    cells: tuple[GeometryCell, ...]
    category: str | None = None
    row_label: str | None = None
    caption: str | None = None
    caption_bbox: PDFBox | None = None
    table_kind: str | None = None

    @property
    def locator(self) -> str:
        return _locator(self.physical_page, self.bbox)


def _locator(page, rect):
    return f"PDF page {page}, top-left points [{', '.join(map(str, rect))}]"


def _box(values):
    return tuple(round(float(part), 3) for part in values)


def _extent(fragments):
    boxes = [part.bbox for part in fragments]
    return min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes)


def join_positioned_text(parts):
    """Join source text in caller-supplied order and retain its envelope."""
    return PositionedText(" ".join(x.text for x in parts), _extent(parts))


def same_word_lane(first, second):
    """Check horizontal overlap between two original PDF word boxes."""
    return min(first.bbox[2], second.bbox[2]) > max(first.bbox[0], second.bbox[0])


def box_midpoint(box, low, high):
    """Return the midpoint of two edges on the requested box axis."""
    return (box[low] + box[high]) / 2


def group_words_by_line(words):
    """Merge nearly level native words independent of the PDF content order."""
    ordered = sorted(words, key=lambda word: (box_midpoint(word.bbox, 1, 3), word.bbox[0], word.text))
    groups = []
    for word in ordered:
        center = box_midpoint(word.bbox, 1, 3)
        # Center distance with a fixed maximum avoids chaining adjacent rows
        # when the first/last letters use small superscripts or varied fonts.
        if not groups or abs(center - box_midpoint(groups[-1][0].bbox, 1, 3)) > 2.1:
            groups.append([])
        groups[-1].append(word)
    return tuple(tuple(sorted(line, key=lambda word: (word.bbox[0], word.bbox[1], word.text))) for line in groups)


def group_line_cells(line):
    """Combine nearby words while retaining boundaries between numeric cells."""
    groups = []
    for word in line:
        if groups:
            previous = groups[-1][-1]
            gap = word.bbox[0] - previous.bbox[2]
            if gap <= 6.0 and not (_number(previous) and _number(word)):
                groups[-1].append(word)
                continue
        groups.append([word])
    return tuple(join_positioned_text(group) for group in groups)


def mupdf_words(page):
    """Read finite, unrotated original words with their physical boxes."""
    import pymupdf

    text = page.get_textpage(flags=pymupdf.TEXTFLAGS_WORDS)
    upright = {(block["number"], index) for block in text.extractDICT()["blocks"]
               for index, line in enumerate(block.get("lines", ()))
               if line["dir"][0] > .99 and abs(line["dir"][1]) < .01}
    for entry in text.extractWORDS():
        box = _box(entry[:4])
        if ((entry[5], entry[6]) in upright and entry[4].strip() and all(isfinite(part) for part in box)
                and box[0] < box[2] and box[1] < box[3]):
            yield PositionedText(entry[4], box)


def mupdf_vertical_labels(page):
    """Read intact vertical glyph runs, retaining their native orientation and location."""
    import pymupdf

    text = page.get_textpage(flags=pymupdf.TEXTFLAGS_WORDS)
    for block in text.extractDICT()["blocks"]:
        for line in block.get("lines", ()):
            if abs(line["dir"][0]) >= .01 or abs(line["dir"][1]) <= .99:
                continue
            label = "".join(span["text"] for span in line["spans"]).strip()
            box = _box(line["bbox"])
            if label and all(isfinite(part) for part in box) and box[0] < box[2] and box[1] < box[3]:
                yield PositionedText(label, box)


def _plumber_fragments(page):
    for word in page.extract_words():
        box = _box((word["x0"], word["top"], word["x1"], word["bottom"]))
        if (word["upright"] and word["text"].strip() and all(isfinite(part) for part in box)
                and box[0] < box[2] and box[1] < box[3]):
            yield PositionedText(word["text"], box)


def _plumber_rows(page, lines):
    """Use pdfplumber's grid, assigning original glyphs by cell and row."""
    lattice = _plumber_grid_rows(page.find_tables(), lines)
    if any(len(_numbers(row)) >= 2 for row in lattice):
        return lattice
    settings = {"vertical_strategy": "text", "horizontal_strategy": "text"}
    return _plumber_grid_rows(page.find_tables(settings), lines)


def _plumber_grid_rows(tables, lines):
    groups = []
    for grid in tables:
        if len(grid.rows) < 2 or len(grid.columns) < 3:
            continue
        for row in grid.rows:
            row_words = [word for line in lines for word in line if word_center_within(word, row.bbox)]
            for aligned in group_words_by_line(row_words):
                parts = []
                for cell in row.cells:
                    local = tuple(word for word in aligned if cell and word_center_within(word, cell))
                    if local:
                        parts.append(join_positioned_text(local))
                if parts:
                    groups.append(tuple(parts))
    unique = {tuple((piece.bbox, piece.text) for piece in row): row for row in groups}
    return tuple(sorted(unique.values(), key=lambda row: (row[0].bbox[1], row[0].bbox[0])))


def word_center_within(word, rect):
    """Match a word center to the half-open selection rectangle."""
    center_x = box_midpoint(word.bbox, 0, 2)
    center_y = box_midpoint(word.bbox, 1, 3)
    return rect[0] <= center_x < rect[2] and rect[1] <= center_y < rect[3]


def _number(piece):
    return candidate_number_match(normalize_table_label(piece.text))


def _numbers(parts):
    return tuple((part, match) for part in parts if (match := _number(part)))


def _category(label):
    if not label:
        return None
    names = {_CATEGORY[term.casefold()] for term in _CLASS.findall(label)}
    if re.search(r"\bm\s*\+\s*(?:ind|inf)", label, re.I):
        names.add("MEASURED")
    ordered = tuple(name for name in ("MEASURED", "INDICATED", "INFERRED") if name in names)
    if not ordered:
        if _SUBTOTAL.search(label):
            return "SUBTOTAL_UNSPECIFIED"
        return "TOTAL_UNSPECIFIED" if _TOTAL.search(label) else None
    return "_".join(ordered) + ("_ONLY" if len(ordered) == 1 else "_TOTAL")


def _table_kind(text):
    kind = resource_heading_type(text)
    return "NON_RESOURCE" if kind in {"ORE_RESERVE", "EXPLORATION_TARGET"} else kind


def _title(line):
    text = normalize_table_label(line.text)
    return bool(_NUMBERED_TITLE.match(text) or _NAMED_RESOURCE.fullmatch(text))


def _caption(lines, row_box):
    previous = [line for line in lines if line.bbox[3] <= row_box[1] and row_box[1] - line.bbox[3] <= 310 and _title(line)]
    if previous:
        return previous[-1]
    # Some printed captions immediately follow the bottom border. In that
    # case use the nearest heading below only within the local table region.
    return next((line for line in lines if 0 <= line.bbox[1] - row_box[3] <= 74 and _title(line)), None)


def _windows(line_parts, row_box, caption):
    start = min(row_box[1], caption.bbox[3]) if caption else row_box[1]
    if start >= row_box[1]:
        start = row_box[1] - 145
    headers = []
    for parts in reversed(line_parts):
        box = _extent(parts)
        center = box_midpoint(box, 1, 3)
        if not start - 1 <= center < box_midpoint(row_box, 1, 3) - 2:
            continue
        if len(_numbers(parts)) >= 2:
            if headers:
                break
            continue
        if box_midpoint(row_box, 1, 3) - center > 145 or _title(join_positioned_text(parts)):
            break
        # A second panel starts a fresh run of headings. A paragraph or a
        # disjoint one-cell note cannot shift columns across panel boundaries.
        if len(parts) >= 2 or any(_UNIT_ONLY.fullmatch(part.text) for part in parts):
            headers.append(parts)
        elif headers:
            break
    return tuple(reversed(headers))


def _rail_distance(piece, value):
    # Use overlap and center, bounded by the width of the value. This allows
    # left/centre/right-aligned text but withholds distant header assignments.
    box, other = piece.bbox, value.bbox
    overlap = min(box[2], other[2]) - max(box[0], other[0])
    center = abs(box_midpoint(box, 0, 2) - box_midpoint(other, 0, 2))
    return center if overlap > -3 or center <= 12 else None


def _tier_fragments(tiers, value, numeric):
    results = []
    for parts in tiers:
        if len(_numbers(parts)) >= 2:
            continue
        candidates = []
        for piece in parts:
            if _number(piece):
                continue
            distances = [(gap, number.bbox[0]) for number, _ in numeric if (gap := _rail_distance(piece, number)) is not None]
            distances.sort()
            if distances and distances[0][1] == value.bbox[0]:
                if len(distances) == 1 or distances[1][0] - distances[0][0] > 2.0:
                    candidates.append((distances[0][0], piece))
        candidates.sort(key=lambda item: item[0])
        if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > 2.0):
            results.append(candidates[0][1])
    return tuple(results)


def _unit_choice(pieces, match):
    inline = match["unit"] or match["percent"]
    found = [(piece, unit) for piece in pieces if (unit := _column_unit(piece.text))]
    if not found:
        return None
    piece, unit = found[-1]
    alternatives = {candidate for _, candidate in found}
    if len(alternatives) > 1 and not (alternatives == {"t", unit} and (unit != "t") and _UNIT_ONLY.fullmatch(piece.text)):
        return None
    if inline and candidate_header_unit(inline) != unit:
        return None
    return piece, unit


def _column_unit(label):
    if rates := _GRAMS_PER_TONNE.findall(normalize_table_label(label)):
        distinct = {"".join(unit.lower().split()) for unit in rates}
        return next(iter(distinct)) if len(distinct) == 1 else None
    return candidate_header_unit(label)


def _lexical_binding(pieces, match):
    if not (unit_match := _unit_choice(pieces, match)):
        return None
    anchor, unit = unit_match
    labels = tuple(part for part in pieces if not _UNIT_ONLY.fullmatch(part.text) or _SCALE.fullmatch(part.text))
    if not labels:
        return None
    headline = join_positioned_text(labels)
    # pdfminer may split chemical subscripts into successive words. Resolve
    # the registered species for comparison while retaining the source text.
    semantic_text = _FORMULAS.sub(lambda part: "".join(part[0].split()), normalize_table_label(headline.text))
    role = None if has_held_resource_header(semantic_text) else candidate_header_role(semantic_text, unit)
    return headline, anchor, unit, role


def _raw_cell(page, value, match):
    return GeometryCell(page, match["number"], value.bbox, value.text)


def _semantic_cell(page, value, match, numeric, tiers):
    fragments = _tier_fragments(tiers, value, numeric)
    if binding := _lexical_binding(fragments, match):
        header, unit_anchor, unit, recognized = binding
        role, chemistry = recognized or (None, None)
        return GeometryCell(page, match["number"], value.bbox, value.text, role, unit, header.text, header.bbox,
                            unit_anchor.text, unit_anchor.bbox, chemistry)
    return _raw_cell(page, value, match)


def _row_context(parts, numeric):
    first = numeric[0][0].bbox[0]
    label = " ".join(part.text for part in parts if part.bbox[2] <= first)
    return label or None, _category(label)


def geometry_rows(page, groups, line_parts):
    """Project aligned word groups and local headers into candidate evidence rows."""
    lines = tuple(join_positioned_text(parts) for parts in line_parts)
    for parts in groups:
        numbers = _numbers(parts)
        if len(numbers) < 2 or sum(len(part.text.split()) for part in parts) > 3 * len(numbers) + 12:
            continue
        rect = _extent(parts)
        label, category = _row_context(parts, numbers)
        caption = _caption(lines, rect)
        tiers = _windows(line_parts, rect, caption)
        header_text = " ".join(part.text for tier in tiers if len(_numbers(tier)) < 2 for part in tier)
        table_kind = _table_kind(caption.text) if caption else None
        allowed = (table_kind == "MINERAL_RESOURCE" and category is not None and _RARE_EARTH.search(header_text)
                   and not has_non_resource_material_header(header_text) and not _BODY.search(label or ""))
        cells = tuple(_semantic_cell(page, value, match, numbers, tiers) if allowed else _raw_cell(page, value, match)
                      for value, match in numbers)
        yield GeometryRow(page, rect, " ".join(part.text for part in parts), cells, category, label,
                          caption.text if caption else None, caption.bbox if caption else None, table_kind)


@dataclass(frozen=True, slots=True)
class GeometryReader:
    method: str
    document: object
    page_count: int
    cached_page: Callable[[int], tuple[GeometryRow, ...]] | None = None
    cached_word_lines: Callable[[int], tuple[tuple[PositionedText, ...], ...]] | None = None
    cached_vertical_labels: Callable[[int], tuple[PositionedText, ...]] | None = None

    def _check_number(self, number):
        if type(number) is not int or not 1 <= number <= self.page_count:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "PHYSICAL_PAGE_MISSING")

    def word_lines(self, number: int) -> tuple[tuple[PositionedText, ...], ...]:
        """Read original word boxes in physical line order before table-role inference."""
        self._check_number(number)
        if self.cached_word_lines is not None:
            return self.cached_word_lines(number)
        if self.method == "pymupdf":
            return group_words_by_line(mupdf_words(self.document[number - 1]))
        page = self.document.pages[number - 1]
        try:
            return group_words_by_line(_plumber_fragments(page))
        finally:
            page.close()

    def vertical_labels(self, number: int) -> tuple[PositionedText, ...]:
        """Read vertical native labels without changing the horizontal word API."""
        self._check_number(number)
        if self.cached_vertical_labels is not None:
            return self.cached_vertical_labels(number)
        if self.method != "pymupdf":
            return ()
        return tuple(mupdf_vertical_labels(self.document[number - 1]))

    def page(self, number: int) -> tuple[GeometryRow, ...]:
        self._check_number(number)
        if self.cached_page is not None:
            return self.cached_page(number)
        if self.method == "pymupdf":
            lines = tuple(group_line_cells(line) for line in self.word_lines(number))
            return tuple(geometry_rows(number, lines, lines))
        page = self.document.pages[number - 1]
        try:
            aligned = group_words_by_line(_plumber_fragments(page))
            groups = _plumber_rows(page, aligned)
            return tuple(geometry_rows(number, groups, tuple(group_line_cells(line) for line in aligned)))
        finally:
            page.close()


@contextmanager
def _open_original_geometry(body: bytes, method: str) -> Iterator[GeometryReader]:
    """Read original PDF pages with a locally installed geometry backend."""
    if method == "pymupdf":
        import pymupdf

        try:
            document = pymupdf.open(stream=body, filetype="pdf")
        except (RuntimeError, ValueError) as error:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "GEOMETRY_PDF_UNREADABLE") from error
        with document:
            if document.needs_pass:
                raise DocumentError("EVIDENCE_INSUFFICIENT", "GEOMETRY_PDF_ENCRYPTED")
            yield GeometryReader(method, document, document.page_count)
    elif method == "pdfplumber":
        import pdfplumber
        from pdfminer.pdfdocument import PDFPasswordIncorrect
        from pdfminer.pdfparser import PDFSyntaxError

        try:
            document = pdfplumber.open(BytesIO(body))
        except (PDFSyntaxError, ValueError, PDFPasswordIncorrect) as error:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "GEOMETRY_PDF_UNREADABLE") from error
        with document:
            yield GeometryReader(method, document, len(document.pages))
    else:
        raise ValueError(f"Unknown PDF table geometry backend {method!r}")


def _cached_count(value):
    if type(value) is not int or value < 0:
        raise ValueError("Invalid geometry page count")
    return value


def _box_fields(value, *fields):
    return {field: tuple(value[field]) if value[field] is not None else None for field in fields}


def _restored_geometry_rows(payload):
    return tuple(GeometryRow(
        **{**row, **_box_fields(row, "bbox", "caption_bbox"), "cells": tuple(GeometryCell(
            **{**cell, **_box_fields(cell, "bbox", "header_bbox", "unit_bbox")},
        ) for cell in row["cells"])},
    ) for row in payload)


def _restored_word_lines(payload):
    return tuple(tuple(PositionedText(word["text"], tuple(word["bbox"])) for word in line) for line in payload)


@contextmanager
def open_table_geometry(body: bytes, method: str) -> Iterator[GeometryReader]:
    """Read source-aligned geometry, opening the backend only for missing views."""
    cache = active_pdf_parse_cache()
    if cache is None or method not in METHODS:
        with _open_original_geometry(body, method) as reader:
            yield reader
        return
    runtime = version(method)
    implementation = parser_source_fingerprint("table_geometry.py", "resource_table_binding.py", "normalization.py")
    digest = sha256(body).hexdigest()
    engine_parameters = {"pdfminer.six": version("pdfminer.six")} if method == "pdfplumber" else {}

    def lookup(parameters, compute, encode, decode):
        key = PDFViewKey(digest, method, runtime, implementation, {"view": RULE, **engine_parameters, **parameters})
        return cache.get_or_build(key, compute, encode, decode)

    with ExitStack() as stack:
        @lru_cache(maxsize=1)
        def reader():
            return stack.enter_context(_open_original_geometry(body, method))

        def cached_page(number):
            return lookup(
                {"page": number}, lambda: reader().page(number),
                lambda rows: [asdict(row) for row in rows], _restored_geometry_rows,
            )

        def cached_word_lines(number):
            return lookup({"word_lines": number}, lambda: reader().word_lines(number),
                          lambda lines: [[asdict(word) for word in line] for line in lines], _restored_word_lines)

        def cached_vertical_labels(number):
            return lookup({"vertical_labels": number}, lambda: reader().vertical_labels(number),
                          lambda words: [[asdict(word) for word in words]],
                          lambda payload: _restored_word_lines(payload)[0])

        page_count = lookup({"page_count": True}, lambda: reader().page_count, int, _cached_count)
        yield GeometryReader(method, None, page_count, cached_page, cached_word_lines, cached_vertical_labels)


# Original spellings used by the column-role experiment and geometry tests.
_Fragment = PositionedText
_join = join_positioned_text
_line_groups = group_words_by_line
_mupdf_fragments = mupdf_words
_pieces = group_line_cells

# Additional, question-time geometry. No repair here can change a Store measurement.
def incompatible_total_header(label: str) -> bool:
    """A split modifier or a composition ratio cannot name whole-ore TREO."""
    return bool(re.search(r"\b(?:ratios?|perm(?:anent)?[ -]?mag(?:net)?|tb\s*\+\s*dy|dy\s*\+\s*tb)\b"
                          r"|\bTREO\s*[-−]\s*(?:$|Ce)|\bTREO\s*\+\s*$",normalize_table_label(label),re.I))


def _query_header(lines, row):
    """Keep the latest uninterrupted header panel before this block of numeric rows."""
    start = row.caption_bbox[3]-1 if row.caption_bbox else row.bbox[1]-310
    if row.caption and re.search(r"\btotal mineral resource",row.caption,re.I):
        start=row.bbox[1]-330
    tiers = []
    for line in reversed(lines):
        y = line[0].bbox[1]
        if y >= row.bbox[1]-2:
            continue
        if y < start:
            break
        if len(_numbers(line))>=2:
            if tiers:
                break
            continue
        text = " ".join(w.text for w in line)
        if re.search(r"\breported above\b|\bcut[ -]?off on\b|[.;]$",text,re.I):
            break
        if _title(join_positioned_text(line)):
            if _NUMBERED_TITLE.match(text):
                break
            continue
        if re.search(r"\b(?:tonnes?|tonnage|material|grade|TREO\d*|HREO|MREO|ppm|Mt|kt|classification|resource class)\b|%",text,re.I):
            if len(text)<190 and not _BODY.search(text) and not _NUMBERED_TITLE.match(text):
                tiers.append(line)
        elif tiers and len(line)>5 and not re.search(r"\b(?:total|JORC|domain)\b",text,re.I):
            break
    return tiers[::-1]


def _query_binding(label, unit):
    if has_non_resource_material_header(label) or "/" in label:
        return None
    # Keep the explicit in-situ aggregate's original basis distinct, including yttrium.
    if re.fullmatch(r"in[- ]situ TREO \+ Y2O3(?: grade(?:\(\d+\))?)?",label,re.I):
        if unit in {"ppm","%"} and "grade" in label.lower():
            return "grade", "TREO + Y2O3"
        if unit in {"t","kt","Mt"} and "grade" not in label.lower():
            return "contained_treo_kt", "TREO + Y2O3"
        return None
    if has_held_resource_header(label):
        return None
    if label.lower()=="material" and unit in {"t","kt","Mt"}:
        return "ore_mt",None
    return candidate_header_role(label,unit)


def _aligned_header(centres,i,tiers):
    selected=[]
    for line in tiers:
        for word in line:
            x=box_midpoint(word.bbox,0,2)
            ordered=sorted((abs(x-c),j) for j,c in enumerate(centres))
            if ordered[0][1]!=i or ordered[0][0]+1>=ordered[1][0]:
                continue
            width=min(abs(centres[i]-c) for j,c in enumerate(centres) if i!=j)
            if ordered[0][0]<min(68,.48*width):
                selected.append(word)
    return selected


def _group_unit(tiers):
    # A parent "Grade (ppm)" applies only to a continuous bank of oxide headings.
    if len(tiers)<2:
        return None
    upper=join_positioned_text(tiers[-2])
    if not re.fullmatch(r"cut[ -]?off (?:tonnes?|tonnage) grades? [(]ppm[)]",upper.text,re.I):
        return None
    bank=" ".join(w.text for w in tiers[-1])
    if not re.fullmatch(r"TREO ppm (?:million|mt) TREO(?: [A-Za-z0-9-]+){3,}",bank,re.I):
        return None
    return tiers[-2][-1]


def _query_cell(cell, words, parent, explicit_resource):
    if cell.role or not words:
        return cell
    unit_parts = [(w, u) for w in words if (u:=_column_unit(w.text))]
    if not unit_parts and parent:
        unit_parts=[(parent,"ppm")]
    if not unit_parts:
        return cell
    source,unit=unit_parts[-1]
    if explicit_resource and len(words)==2 and _SCALE.fullmatch(words[0].text) and re.fullmatch("tonnes?",words[1].text,re.I):
        source = join_positioned_text(words)
        unit = candidate_header_unit(source.text)
    if any(u not in {unit,"t"} for _,u in unit_parts):
        return cell
    if unit=="t" and source.text.casefold() in {"tonne","tonnes"}:
        return cell  # a bare group name may have a different scale in each cell
    inline=_number(PositionedText(cell.raw_text,cell.bbox))
    if inline and (suffix:=inline["unit"] or inline["percent"]) and candidate_header_unit(suffix)!=unit:
        return cell
    labels=[w for w in words if not _UNIT_ONLY.fullmatch(w.text)]
    label=" ".join(w.text for w in labels)
    if not label and unit=="Mt" and explicit_resource:
        labels=[source]
        label="Mineral Resource Mt"
    if re.fullmatch(r"Total REO TREO\d",label,re.I):
        label="Total REO TREO"
    pair=_query_binding(label,unit)
    if pair is None or not labels:
        return cell
    role,chemical=pair
    return GeometryCell(cell.physical_page,cell.text,cell.bbox,cell.raw_text,role,unit,
                        " ".join(w.text for w in labels),_extent(labels),source.text,source.bbox,chemical)


def _scope_stub(lines, row):
    """A vertically centred pair of short labels may straddle a single numeric row."""
    if row.row_label or not row.cells or row.table_kind!="MINERAL_RESOURCE":
        return None
    x,y=row.bbox[:2]
    height=row.bbox[3]-y
    nearby=[line for line in lines if abs(line[0].bbox[1]-y)<1.3*height and line[-1].bbox[2]<x]
    if len(nearby)!=2 or not nearby[0][0].bbox[1]<y<nearby[1][0].bbox[1]:
        return None
    first,last=map(join_positioned_text,nearby)
    if (not re.fullmatch(r"[\w -]{2,30}",first.text) or not first.text[0].isalpha()
        or not re.fullmatch(r"\d+(?:\s*(?:&|and|-)\s*\d+)+",last.text)
        or abs(box_midpoint(first.bbox,0,2)-box_midpoint(last.bbox,0,2))>6):
        return None
    return [first.text+" "+last.text,_extent([first,last])]


def _panel_context(lines, row, header, box):
    """Recognise repeated grid panels only with a written subset note and shared caption."""
    if row.table_kind != "MINERAL_RESOURCE" or not row.row_label or not _TOTAL.search(row.row_label):
        return None
    y=row.bbox[1]
    local=[join_positioned_text(l) for l in lines if abs(l[0].bbox[1]-y)<300]
    boundaries=[t for t in local if re.match(r"^\d+(?:\.\d+)?%\s+\S+\s+cut[ -]?off\b",t.text,re.I)]
    if len(boundaries)!=2 or not boundaries[0].bbox[1]<y:
        return None
    main,subset=boundaries
    if not re.search(r"\bsubset of\s+"+re.escape(main.text),subset.text,re.I):
        return None
    titles=[t for t in local if main.bbox[1]<t.bbox[1] and _NUMBERED_TITLE.match(t.text)]
    if len(titles)!=1 or titles[0].bbox[1] <= max(y,subset.bbox[1]) or _table_kind(titles[0].text)!="MINERAL_RESOURCE":
        return None
    if header and _NUMBERED_TITLE.match(header) and box!=titles[0].bbox:
        return None
    partial=y>subset.bbox[1]
    bound=subset if partial else main
    return dict(title=titles[0].text,box=titles[0].bbox,label=bound.text,position=bound.bbox,partial=partial)



def query_geometry(reader,page,rows=None):
    """Expose raw rows, column witnesses and their local context for independent diagnosis."""
    if rows is None:
        rows=reader.page(page)
    lines=reader.word_lines(page) if hasattr(reader,"word_lines") else ()
    for row in rows:
        cutoff=not row.row_label and row.caption and re.search(r"TREO cut[ -]?off\b",row.caption,re.I)
        stub=_scope_stub(lines,row)
        if not row.category and not cutoff and not stub and not re.search(r"\btotal\b",row.text,re.I):
            continue
        resource=row.table_kind=="MINERAL_RESOURCE" or re.search(r"\bmineral resource\b",row.row_label or "",re.I)
        cells=row.cells
        tiers=[]
        if (resource or cutoff) and len(cells)>1 and not all(c.role for c in cells):
            tiers=_query_header(lines,row)
            centres=[box_midpoint(c.bbox,0,2) for c in cells]
            parent=_group_unit(tiers)
            if tiers and len(centres)==len(set(centres)):
                cells=tuple(_query_cell(c,_aligned_header(centres,i,tiers),parent if i>=2 else None,
                                        bool(resource and i==0)) for i,c in enumerate(cells))
        heading, box = _numbered_heading(lines,row) if any(c.role for c in cells) else (None,None)
        panel=_panel_context(lines,row,heading,box)
        if panel:
            heading,box=panel["title"],panel["box"]
        metadata=dict(tiers=[[join_positioned_text(t).text,_extent(t)] for t in tiers],
                      enclosing=heading, table_box=box, panel=panel, scope_stub=stub)
        yield row,cells,bool(cutoff),metadata


def _numbered_heading(lines,row):
    """Find the enclosing table, even if a closer section caption names a deposit."""
    if row.caption and _NUMBERED_TITLE.match(row.caption):
        return row.caption, row.caption_bbox
    if lines:
        for words in reversed(lines):
            if words[0].bbox[1]>=row.bbox[1] or words[0].text.lower() not in {"table","figure"}:
                continue
            title=join_positioned_text(words)
            if re.match(r"^(?:table|figure)\s+\d+",title.text,re.I):
                return title.text,title.bbox
    return row.caption,row.caption_bbox
