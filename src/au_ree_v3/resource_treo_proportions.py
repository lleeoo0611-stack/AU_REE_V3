"""Read a resource statement's explicitly linked table of oxide shares of TREO."""

import re

from .census_display_evidence import source_anchor
from .normalization import KNOWN_OXIDE_SPECIES, reported_interval
from .observations import NUMBER, digest
from .resource_statement_qualifiers import reported_cutoff_values
from .resource_statement_text import original_resource_quote, registered_resource_scope
from .resource_table_binding import column_spans_overlap, is_numbered_table_caption, layout_line_spans, original_line_span

_TITLE = re.compile(r"Percentage (?:Proportion|Composition) of TREO in the Mineral Resources?", re.I)
_TABLE = re.compile(r"Table (?P<number>\d+(?:[.-]\d+)*)\s*[:.]?", re.I)
_LINK = re.compile(r"The proportion of each rare earth oxide is presented in Table (?P<number>\d+(?:[.-]\d+)*)\.", re.I)
_CONFIDENCE = re.compile(r"The major oxides estimate has a best confidence level equivalent to the Inferred Resources category", re.I)
_OXIDES = {species.casefold(): species for species in KNOWN_OXIDE_SPECIES}
_CLASSIFICATIONS = {"measured", "indicated", "inferred"}


def _prior_statement(document, previous, project, number):
    lines = document.pages[previous - 1].splitlines()
    links = [i for i, line in enumerate(lines, 1) if (match := _LINK.fullmatch(" ".join(line.split())))
             and match["number"] == number]
    if len(links) != 1:
        return None
    link, = links
    tables = [i for i, line in enumerate(lines[:link - 1], 1) if is_numbered_table_caption(line)]
    if not tables:
        return None
    first = tables[-1]
    heading = lines[first - 1].strip()
    if not heading.casefold().startswith("table "):
        return None
    last = first + bool(_TABLE.fullmatch(heading))
    if last + 1 >= link or not all(line.strip() for line in lines[first - 1:last + 1]):
        return None
    anchors = [original_line_span(lines, i, previous) for i in range(first, last + 1)]
    scope = registered_resource_scope({"caption_anchors": [anchor.to_dict() for anchor in anchors]}, project)
    cutoff_anchor = original_line_span(lines, last + 1, previous)
    cutoffs = reported_cutoff_values(cutoff_anchor.text)
    if scope is None or len(cutoffs) != 1:
        return None
    return scope, cutoff_anchor, cutoffs[0], original_line_span(lines, link, previous)


def _heading(lines, page, title):
    for number in range(title + 1, len(lines) + 1):
        line = lines[number - 1]
        if not line.strip() or line.strip().casefold() == "for personal use only":
            continue
        spans = layout_line_spans(line, page, number, disjoint=True)
        labels = [span.text.casefold() for span in spans]
        if (3 <= len(labels) <= 4 and labels[-1] == "total"
                and len(set(labels[:-1]) & _CLASSIFICATIONS) == len(labels) - 1):
            return number, spans
        return None
    return None


def _shares(lines, page, heading):
    header, columns = heading
    shares = {}
    seen = set()
    for number in range(header + 1, len(lines) + 1):
        line = lines[number - 1]
        if not line.strip():
            continue
        label, *values = layout_line_spans(line, page, number, disjoint=True)
        species = _OXIDES.get(label.text.casefold())
        if species is None:
            break
        if species in seen:
            return {}
        seen.add(species)
        total = [value for value in values if column_spans_overlap(columns[-1], value)]
        if len(total) != 1 or any(column_spans_overlap(column, total[0]) for column in columns[:-1]):
            continue
        cell, = total
        if not re.fullmatch(NUMBER, cell.text):
            continue
        point, low, high = reported_interval(cell.text)
        if 0 <= point <= 100:
            shares[species] = cell, (format(low, "f"), format(high, "f"))
    return shares


def linked_treo_proportions(project, edition, temporal, document, needed):
    """Project the printed Total column with its TREO denominator and original resource scope."""
    for page, text in enumerate(document.pages[1:], 2):
        if "of treo in the mineral resource" not in " ".join(text.split()).casefold():
            continue
        lines = text.splitlines()
        for number, line in enumerate(lines[1:], 2):
            if not _TITLE.fullmatch(" ".join(line.split())):
                continue
            table = _TABLE.fullmatch(" ".join(lines[number - 2].split()))
            binding = table and _prior_statement(document, page - 1, project, table["number"])
            heading = _heading(lines, page, number)
            if binding and heading:
                yield from _panel_values(edition, temporal, document, lines, page, number, binding, heading, needed)


def _panel_values(edition, temporal, document, lines, page, number, binding, heading, needed):
    scope, cutoff_anchor, cutoff, link = binding
    caption = original_line_span(lines, number, page)
    statement = digest([edition["sha256"], scope.page, scope.locator, caption.locator, "% of TREO"])
    confidence = _CONFIDENCE.search(" ".join(" ".join(lines).split()))
    note = original_resource_quote(document, page, confidence[0]) if confidence else None
    for species, (cell, precision) in _shares(lines, page, heading).items():
        field = "el_" + species.lower()
        if field not in needed:
            continue
        proof = source_anchor(
            edition, page=page, quote=" ".join(lines[cell.line - 1].split()), locator=cell.locator,
            published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
            rule="census-linked-resource-treo-proportion-v1", material="REPORTED_TREO", unit_label="% of TREO",
            cutoff=cutoff, resource_statement_anchor={"page":scope.page,"quote":scope.text,"locator":scope.locator},
            cutoff_anchor=cutoff_anchor.to_dict(), interpretation_anchor=link.to_dict(), table_anchor=caption.to_dict(),
            category_header=heading[1][-1].to_dict(),
            oxide_estimate_confidence={"page":note.page,"quote":note.text,"locator":note.locator} if note else None,
        )
        yield field, cell.text, proof, {
            "raw_value":cell.text, "raw_unit":"%", "unit":"% of TREO", "basis":species,
            "category":"TOTAL", "scope":scope.text, "statement_id":statement, "material":"REPORTED_TREO",
            "native_precision":precision,
        }
