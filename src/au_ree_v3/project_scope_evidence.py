"""Validate Project name, lease, and section anchors in an exact source edition."""

import json
from pathlib import Path
import re

from .development import bind_native_quote
from .documents import DocumentError

_KIND_SCHEMAS = {"aliases": "project-scope-aliases-v1", "tenements": "project-tenement-anchors-v1"}
_ALIAS_ROLES = {"FORMER_PROJECT_NAME", "REGISTERED_PROJECT_NAME", "DEPOSIT_WITHIN_PROJECT"}
_FORMER_NAME = re.compile(
    r"(?P<current>[^.;()]{3,100}?\s+Project)\s*\(formerly\s+(?:known\s+as|called)\s+"
    r"(?P<former>[^()\n.;]{3,70})\)", re.I,
)


def _words(text):
    return " ".join(text.split())


def _literal_in(value, quote):
    return bool(re.search(r"(?<!\w)" + re.escape(_words(value)) + r"(?!\w)", _words(quote), re.I))


def _tenement(text):
    return re.sub(r"\s+", "", text).upper()


def read_scope_register(path, kind):
    payload = json.loads(Path(path).read_bytes())
    if payload["schema"] != _KIND_SCHEMAS[kind]:
        raise ValueError("Unrecognised project scope register")
    rows = payload["entries"]
    keys = {(r["project_id"], r["source_sha256"], r["physical_page"], r["name"]) for r in rows}
    if len(keys) != len(rows):
        raise ValueError("Duplicate project scope register evidence")
    return rows


def verify_registered_scope(document, edition, project, entry, kind):
    """Return native citation proof, without implying issuer, geology, or resource acceptance."""
    source, project_id = document.source_sha256, project.project_id
    if (entry["source_sha256"], entry["project_id"]) != (source, project_id) or (
        edition["sha256"] != source or project_id not in edition["project_ids"]
    ):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    name, quote = entry["name"], entry["quote"]
    scope_name = entry["original_project_name"]
    if not _literal_in(scope_name, quote):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    if kind == "aliases":
        present = entry["role"] in _ALIAS_ROLES and _literal_in(name, quote)
    else:
        present = any(_tenement(token) == _tenement(name) for token in
                      re.findall(r"(?<!\w)[A-Z]{1,4}\s*\d{1,6}(?:\s*/\s*\d{1,6})?(?!\w)", quote))
    if not present:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    return bind_native_quote(document, edition["source_key"], entry["physical_page"], quote, "PROJECT_SCOPE_WITNESS")


def discover_original_scope_aliases(document, edition, project, current_names):
    """Find only express renamings of an exact registered name in the same edition."""
    known = {_words(name).casefold() for name in current_names}
    for page, text in enumerate(document.pages, 1):
        for match in _FORMER_NAME.finditer(_words(text)):
            printed = _words(match["current"]).casefold()
            current = next((name for name in sorted(known) if printed in {name, "the " + name}), None)
            former = _words(match["former"])
            if current is None or former.casefold() in known:
                continue
            # Retain the exact terminal project name, excluding surrounding narrative.
            start = match.end("current") - len(current)
            quote = _words(text)[start:match.end()]
            entry = {"project_id": project.project_id, "source_sha256": document.source_sha256,
                     "physical_page": page, "name": former, "original_project_name": quote[:len(current)],
                     "role": "FORMER_PROJECT_NAME", "quote": quote, "rule": "F-19"}
            try:
                verify_registered_scope(document, edition, project, entry, "aliases")
            except DocumentError:
                continue
            yield entry


def bind_project_section(document, source_key, page, *, start, end, subject, quote, neighboring_subjects=(), region=None):
    """Pin a claim to a bounded original section with an exclusive subject anchor."""
    if not _literal_in(subject, start):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    citations = ((start, "PROJECT_SECTION_START"), (end, "PROJECT_SECTION_BOUNDARY"), (quote, "PROJECT_SECTION_CLAIM"))
    if region is None:
        view = _words(document.locate(page).text)
        open_anchor, close_anchor, claim = (
            bind_native_quote(document, source_key, page, text, role) for text, role in citations
        )
    else:
        if region.page != page:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
        view = region.text(document)
        open_anchor, close_anchor, claim = (
            region.anchor(document, source_key, text, role) for text, role in citations
        )
    if not (open_anchor.text_span["end"] <= claim.text_span["start"]
            and claim.text_span["end"] <= close_anchor.text_span["start"]):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    window = view[open_anchor.text_span["start"]:close_anchor.text_span["start"]]
    if any(other.casefold() != subject.casefold() and _literal_in(other, window) for other in neighboring_subjects):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    return open_anchor, claim, close_anchor


def discover_project_sections(document, source_key, names, neighboring_names):
    """Replay sections with literal project headings and an in-page boundary."""
    names = {_words(name).casefold() for name in names if len(name) >= 4}
    neighbors = {_words(name).casefold() for name in neighboring_names if len(name) >= 4} - names
    for page, text in enumerate(document.pages, 1):
        lines = [_words(line) for line in text.splitlines() if line.strip()]
        headings = [(position, line) for position, line in enumerate(lines)
                    if line.casefold() in names | neighbors]
        for (start, heading), (end, boundary) in zip(headings, headings[1:]):
            if heading.casefold() not in names or not 1 < end - start <= 12:
                continue
            claim = " ".join(lines[start + 1:end])
            try:
                witnesses = bind_project_section(document, source_key, page, start=heading, end=boundary,
                                                 subject=heading, quote=claim, neighboring_subjects=neighbors)
            except DocumentError:
                continue
            yield tuple(item.to_dict() for item in witnesses)
