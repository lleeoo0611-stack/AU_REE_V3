"""Retain a native heavy-mineral resource statement as Census display context."""

from itertools import pairwise
import re

from .census_display_evidence import source_anchor
from .issuer_status import index_scope_aliases
from .observations import NUMBER, digest
from .resource_statement_text import is_mineral_resource_statement
from .resource_table_binding import is_numbered_table_caption, layout_line_spans, original_line_span

_RULE = "census-heavy-mineral-statement-context-v1"
_TITLE = re.compile(r"^Table\s+[\w.-]+\s*[:.]\s*(?P<scope>.+?)\s+Mineral Resource Estimate\b", re.I)
_COMPONENT = re.compile(r"^(?:north|south|east|west|central|northern|southern|eastern|western)\s+", re.I)
_HM_HEADER = re.compile(r"(?<!\w)(?:HM|THM|heavy minerals?)\b", re.I)
_TREO = re.compile(r"\b(?:TREO|total rare earth oxides?)\b", re.I)
_CLASS = re.compile(r"(?:Measured|Indicated|Inferred|Total)(?:\s+Resources?)?", re.I)
_CUTOFF = re.compile(
    rf"\b(?:Mineral Resources?\s+(?:are\s+)?reported\s+at\s+(?:a\s+)?cut[ -]?off\s+grade\s+of\s+)"
    rf"(?P<amount>{NUMBER})\s*%\s+(?P<analyte>THM|HM)\b(?!\s*[+\-−–])", re.I,
)


def _matching_context_scope(caption, project):
    if not is_mineral_resource_statement(caption):
        return None
    found = _TITLE.match(caption)
    if not found or " — " in project.name:
        return None
    scope = found["scope"]
    aliases = {alias.casefold() for alias in index_scope_aliases(project) if len(alias) > 3}
    return scope if scope.casefold() in aliases or _COMPONENT.sub("", scope).casefold() in aliases else None


def _classified_rows(lines, page, caption, boundary):
    for index in range(caption + 1, boundary):
        spans = layout_line_spans(lines[index - 1], page, index, disjoint=True)
        if len(spans) < 3 or not _CLASS.fullmatch(spans[0].text):
            continue
        if sum(bool(re.fullmatch(NUMBER, span.text)) for span in spans[1:]) >= 2:
            yield index, spans[0].text.casefold()


def _statement_regions(document, project):
    for page, text in enumerate(document.pages, 1):
        if not _HM_HEADER.search(text):
            continue
        lines = tuple(text.splitlines())
        captions = [i for i, line in enumerate(lines, 1) if is_numbered_table_caption(line)]
        for start, end in pairwise((*captions, len(lines) + 1)):
            heading = original_line_span(lines, start, page)
            scope = _matching_context_scope(heading.text, project)
            if not scope:
                continue
            rows = tuple(_classified_rows(lines, page, start, end))
            if not rows or len({name for _, name in rows}) < 2:
                continue
            first, last = rows[0][0], rows[-1][0]
            header = " ".join(lines[start:first - 1])
            if _HM_HEADER.search(header) and not _TREO.search(header):
                yield heading, scope, lines, last, min(end, last + 10)


def heavy_mineral_context(project, edition, temporal, document):
    """Display scope and a printed HM threshold without populating TREO quantities."""
    if document is None:
        return
    for heading, scope, lines, last, boundary in _statement_regions(document, project):
        page = heading.physical_page
        notes = [(number, _CUTOFF.search(lines[number - 1])) for number in range(last + 1, boundary)]
        matches = [(number, match) for number, match in notes if match]
        if len(matches) != 1:
            continue
        (line, match), = matches
        note = original_line_span(lines, line, page)
        cutoff = {"amount": match["amount"], "unit": "%", "analyte": match["analyte"].upper(), "kind": "GRADE"}
        published = temporal.publication_date or ""
        ctx = {"scope": scope, "category": "", "statement_id": digest([edition["sha256"], page, heading.line]),
               "context": {"report_basis": "HEAVY_MINERAL", "published_at": published}}
        proof = source_anchor(edition, page=page, quote=" ".join(heading.text.split()), locator=heading.locator,
                              published_at=published, temporal_decision_id=temporal.decision_id, rule=_RULE,
                              cutoff_anchor=note.to_dict(), cutoff=cutoff)
        yield "mre_status", "有 MRE（重礦物）", proof, ctx
        yield "mre_scope", scope, proof, ctx
        note_proof = {**proof, "quote": " ".join(note.text.split()), "locator": note.locator}
        cutoff_ctx = {**ctx, "unit": "%", "raw_unit": "%", "basis": cutoff["analyte"], "raw_value": cutoff["amount"]}
        yield "mre_cutoff", f"{cutoff['amount']} % {cutoff['analyte']}", note_proof, cutoff_ctx
