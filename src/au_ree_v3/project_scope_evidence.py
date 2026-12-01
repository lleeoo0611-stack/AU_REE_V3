"""Validate Project name, lease, and section anchors in an exact source edition."""

import json
from pathlib import Path
import re

from .development import bind_native_quote
from .documents import DocumentError

_KIND_SCHEMAS = {"aliases": "project-scope-aliases-v1", "tenements": "project-tenement-anchors-v1"}
_ALIAS_ROLES = {"FORMER_PROJECT_NAME", "REGISTERED_PROJECT_NAME", "DEPOSIT_WITHIN_PROJECT"}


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


def bind_project_section(document, source_key, page, *, start, end, subject, quote, neighboring_subjects=()):
    """Pin a claim to a bounded original section with an exclusive subject anchor."""
    if not _literal_in(subject, start):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    open_anchor = bind_native_quote(document, source_key, page, start, "PROJECT_SECTION_START")
    close_anchor = bind_native_quote(document, source_key, page, end, "PROJECT_SECTION_BOUNDARY")
    claim = bind_native_quote(document, source_key, page, quote, "PROJECT_SECTION_CLAIM")
    if not (open_anchor.text_span["end"] <= claim.text_span["start"]
            and claim.text_span["end"] <= close_anchor.text_span["start"]):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    window = _words(document.locate(page).text)[open_anchor.text_span["start"]:close_anchor.text_span["start"]]
    if any(other.casefold() != subject.casefold() and _literal_in(other, window) for other in neighboring_subjects):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    return open_anchor, claim, close_anchor
