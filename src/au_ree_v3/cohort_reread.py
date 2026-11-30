"""Exhaustive exact-source discovery for a fixed historical Census work cohort."""

from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
import io
import json
import re
from zipfile import BadZipFile, ZipFile

from .development import review_development_language
from .documents import DocumentError
from .issuer_status import index_scope_aliases
from .native_table_discovery import DISCOVERY_RULE, discover_page_rows
from .registry import load_registry
from .sources import IntegrityError


SCHEMA = "historical-cohort-native-reread-v1"
_GEOMETRY = frozenset({"resource", "formula"})
_CUES = {
    "deposit": r"\b(?:carbonatite|clay|ionic adsorption|alluvial|placer|laterite|regolith|monazite|hard[- ]rock|alkaline)\b",
    "forecast": r"\b(?:tpa|ktpa|per annum|per year|annual production|steady[- ]state)\b",
    "geography": r"\b(?:latitude|longitude|coordinates?|easting|northing|GDA(?:94|2020)|MGA(?:94|2020)?|"
                 r"tenements?|(?:exploration|mining) licen[cs]e)\b",
    "issuer": r"\b(?:ASX|LSE|TSX|AIM|listed|unlisted|operator|manager|tenement interest|ownership interest)\b",
    "resource": r"\b(?:JORC|MRE|(?:mineral|ore) resources?|TREO|cut[- ]?off)\b",
    "stage": r"\b(?:drill\w*|exploration|trial|assay\w*|study|commission\w*|production|DFS|PFS|FID)\b",
}
_TEXT_CUES = {key: re.compile(value, re.I) for key, value in _CUES.items()}
_NATIVE_VARIABLES = {
    "ore_mt": ("ore_mt",), "treo_grade_pct": ("grade",), "contained_treo_kt": ("contained_treo_kt",),
    "has_treo_resource": ("ore_mt", "grade", "contained_treo_kt"),
}
_MAX_LOCATORS = 3


def _alias_patterns(project):
    return [re.compile(r"(?<!\w)" + re.escape(alias).replace(r"\ ", r"\s+") + r"(?!\w)", re.I)
            for alias in index_scope_aliases(project) if len(alias.strip()) >= 3]


def _role_signal(family, quote):
    detector = _TEXT_CUES.get(family)
    if not detector or not detector.search(quote):
        return None
    if family == "stage" and (language := review_development_language(quote)):
        return {"signal": "DEVELOPMENT_LANGUAGE", "language": [list(item) for item in language]}
    return {"signal": "UNVALIDATED_ROLE_LANGUAGE"}


def _text_signals(fragments, scopes, counts, witnesses):
    for fragment in fragments:
        quote = " ".join(fragment.text.split())
        if not quote:
            continue
        for project, families, aliases in scopes:
            if not any(alias.search(quote) for alias in aliases):
                continue
            for family in families:
                signal = _role_signal(family, quote)
                if signal is None:
                    continue
                key = (project, family)
                counts[key] += 1
                if len(witnesses[key]) < _MAX_LOCATORS:
                    witnesses[key].append({**signal, "locator": fragment.locator, "method": fragment.method,
                                           "quote": quote[:440]})


def _table_signals(rows, variables, examples):
    for row in rows:
        for cell in row.cells:
            variable = cell.variable
            if not variable:
                continue
            variables[variable] += 1
            if len(examples[variable]) < _MAX_LOCATORS:
                examples[variable].append({
                    "value": cell.value.text, "locator": cell.value.locator, "native_unit": cell.unit,
                    "chemical_basis": cell.chemical_basis, "row": row.row_locator, "strategy": row.strategy,
                    "caption": [item.to_dict() for item in cell.caption],
                    "header": cell.header.to_dict() if cell.header else None,
                })


def _pdf_fragments(pdf, page, text, ocr_pages):
    if text.strip():
        return pdf.blocks(page)
    if page in ocr_pages and ocr_pages[page].status == "CANDIDATE":
        return (pdf.locate(page, use_ocr=True),)
    return ()


def _visual_text(content, digest, kind, scopes, cache, ocr, *, archived_html=False):
    count, witnesses, variables, examples = Counter(), defaultdict(list), Counter(), defaultdict(list)
    pages, blank, native_rows = 0, 0, 0
    ocr_report = []
    article_report = {}
    if kind == "pdf":
        pdf = cache.pdf(content, digest, ocr=ocr)
        pages = len(pdf.pages)
        ocr_pages = {page.page: page for page in pdf.ocr_pages}
        tables_required = any(_GEOMETRY.intersection(families) for _, families, _ in scopes)
        for page, native_text in enumerate(pdf.pages, start=1):
            blank += not bool(native_text.strip())
            _text_signals(_pdf_fragments(pdf, page, native_text, ocr_pages), scopes, count, witnesses)
            if tables_required and _TEXT_CUES["resource"].search(native_text):
                rows = discover_page_rows(pdf, page=page)
                native_rows += len(rows)
                _table_signals(rows, variables, examples)
        ocr_report = [{"physical_page": page.page, "status": page.status, "reason": page.reason,
                       "runtime": asdict(page.runtime) if page.runtime else None} for page in pdf.ocr_pages]
    else:
        _text_signals(cache.html(content, digest).fragments, scopes, count, witnesses)
        if archived_html:
            try:
                article = cache.embedded_html(content, digest)
            except DocumentError as error:
                article_report = {"embedded_article": {"status": "BLOCKED", "reason": str(error)}}
            else:
                _text_signals(article.fragments, scopes, count, witnesses)
                article_report = {"embedded_article": {"status": "PASS", "fragments": len(article.fragments)}}
    return {
        "pages": pages, "blank_pdf_pages": blank, "native_rows": native_rows, "ocr_pages": ocr_report, **article_report,
        "scope_signals": [{"project_id": project, "family": family, "count": total,
                           "witnesses": witnesses[project, family]} for (project, family), total in sorted(count.items())],
        "table_role_counts": dict(variables), "table_examples": dict(examples),
    }


def _structured_original(content, digest, kind, cache):
    if kind in {"json", "geojson"}:
        raw = json.loads(content)
        return {"top_level_fields": sorted(raw) if isinstance(raw, dict) else [],
                "rows": len(raw.get("features", [])) if isinstance(raw, dict) and isinstance(raw.get("features"), list)
                else len(raw) if isinstance(raw, list) else None}
    if kind == "csv":
        records = cache.csv(content, digest).rows
        return {"header": records[0] if records else (), "rows": max(len(records) - 1, 0)}
    if kind == "zip":
        with ZipFile(io.BytesIO(content)) as archive:
            return {"members_count": len(archive.infolist())}
    raise DocumentError("CONTRACT_UNSUPPORTED", f"UNSUPPORTED_REREAD_DOCUMENT_KIND: {kind}")


def _original_kind(content, registered):
    head = content[:4096].lstrip()
    if head.startswith(b"%PDF-"):
        return "pdf"
    if registered:
        return registered
    if head.lower().startswith((b"<!doctype html", b"<html")):
        return "html"
    if head.startswith((b"{", b"[")):
        return "json"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if re.match(rb'^"[^"]+"(?:,"[^"]+")+', head):
        return "csv"
    return "unknown"


def _scan(digest, editions, scopes, read_exact, cache, ocr):
    kind = next(iter(sorted({edition["kind"] for edition in editions})), "")
    try:
        content = read_exact(digest)
        if sha256(content).hexdigest() != digest:
            raise DocumentError("SCIENTIFIC_CONFLICT", "EXACT_SOURCE_SHA256_MISMATCH")
    except (DocumentError, IntegrityError, OSError) as error:
        reason = str(error) if isinstance(error, DocumentError) else type(error).__name__
        return {"kind": kind, "status": "BLOCKED", "byte_status": "BLOCKED", "reason": reason}
    try:
        kind = _original_kind(content, kind)
        archived_html = kind == "html" and any("archived_publication_reference_sha256" in edition for edition in editions)
        result = (_visual_text(content, digest, kind, scopes, cache, ocr, archived_html=archived_html) if kind in {"pdf", "html"}
                  else _structured_original(content, digest, kind, cache))
    except (DocumentError, OSError, ValueError, BadZipFile) as error:
        reason = str(error) if isinstance(error, DocumentError) else type(error).__name__
        return {"kind": kind, "status": "BLOCKED", "byte_status": "PASS", "bytes_checked": len(content), "reason": reason}
    return {"kind": kind, "status": "PASS", "byte_status": "PASS", "bytes_checked": len(content), **result}


def _plan(fixed_keys, manifest, settings):
    projects = {project.project_id: _alias_patterns(project) for project in load_registry(settings.registry_path).projects}
    families = defaultdict(set)
    for row in fixed_keys.values():
        families[row["project_id"]].add(row["family"])
    editions = defaultdict(list)
    associated = defaultdict(set)
    for edition in manifest["editions"]:
        if edition["integrity"] == "EXACT_SHA":
            digest = edition["sha256"]
            editions[digest].append(edition)
            for project in edition["project_ids"]:
                if project in families:
                    associated[project].add(digest)
    document_projects = defaultdict(set)
    targets = {}
    for key, row in fixed_keys.items():
        project = row["project_id"]
        targets[key] = sorted(associated[project] | set(row["v2_source_sha256"]))
        for digest in targets[key]:
            document_projects[digest].add(project)
    scopes = {digest: [(project, sorted(families[project]), projects[project]) for project in sorted(identities)]
              for digest, identities in document_projects.items()}
    return editions, targets, scopes


def _role_count(row, readback):
    column_id = row["column_id"]
    roles = _NATIVE_VARIABLES.get(column_id, ())
    if row["projection_method"] == "approved_oxide_mass":
        roles = (f"{column_id.removesuffix('_kt')}_ppm",)
    counts = readback.get("table_role_counts", {})
    return sum(counts.get(role, 0) for role in roles)


def _target_results(fixed, targets, sources, editions):
    scopes = {digest: {(signal["project_id"], signal["family"]): signal["count"]
                       for signal in payload.get("scope_signals", ())} for digest, payload in sources.items()}
    return {key: [{
        "source_sha256": digest, "read_status": sources[digest]["status"], "byte_status": sources[digest]["byte_status"],
        "bound_temporal_decision_ids": sorted({entry["temporal_decision"]["decision_id"] for entry in editions[digest]
                                               if key[0] in entry["project_ids"] and entry["temporal_decision"]["status"] == "ELIGIBLE"}),
        "scoped_lexical_signals": scopes[digest].get((key[0], fixed[key]["family"]), 0),
        "native_role_cells": _role_count(fixed[key], sources[digest]),
    } for digest in digests] for key, digests in targets.items()}


def reread_cohort(fixed_keys, manifest, settings, read_exact, cache, ocr=None):
    """Scan exact sources once per edition and retain separate key, scope and rule signals."""
    editions, targets, scopes = _plan(fixed_keys, manifest, settings)
    sources = {digest: _scan(digest, editions[digest], scope, read_exact, cache, ocr) for digest, scope in sorted(scopes.items())}
    successful = [payload for payload in sources.values() if payload["status"] == "PASS"]
    outcomes = _target_results(fixed_keys, targets, sources, editions)
    return outcomes, {
        "schema": SCHEMA, "discovery_rule": DISCOVERY_RULE, "sources": sources,
        "coverage": {"targeted_sources": len(sources), "exact_sources_read": len(successful),
                     "exact_source_bytes_verified": sum(entry["byte_status"] == "PASS" for entry in sources.values()),
                     "native_pages_read": sum(entry.get("pages", 0) for entry in successful),
                     "blank_pdf_pages": sum(entry.get("blank_pdf_pages", 0) for entry in successful),
                     "ocr_attempted_pages": sum(len(entry.get("ocr_pages", ())) for entry in successful),
                     "ocr_candidate_pages": sum(page["status"] == "CANDIDATE" for entry in successful
                                                for page in entry.get("ocr_pages", ())),
                     "native_resource_rows": sum(entry.get("native_rows", 0) for entry in successful),
                     "keys_with_source_read": sum(any(item["read_status"] == "PASS" for item in routes) for routes in outcomes.values())},
    }
