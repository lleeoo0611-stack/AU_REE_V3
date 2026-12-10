"""Positioned OCR candidates for the Census preview and their separate provenance."""

from collections import defaultdict
from dataclasses import asdict
from functools import lru_cache
import re
from statistics import median

from .census_display_evidence import display_temporal
from .census_evidence_locations import positioned_table_locations, resource_attempts_from_text
from .census_field_binding import resolve_binding
from .documents import DocumentError, PDFDocument
from .issuer_status import index_scope_aliases
from .native_table_discovery import discover_page_rows
from .region_ocr import load_region_ocr_policy, open_region_ocr

OCR_UNCHECKED = "OCR_UNCHECKED"
_LINE = re.compile(r"\bline (\d+)")
_NUMBER = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_STATEMENT = re.compile(r"\b(?:mineral resources?|MRE)\b", re.I)
_MATERIAL = re.compile(r"\b(?:in[ -]situ|whole ore|whole rock|dry (?:basis|tonnes)|dry weight|run of mine)\b", re.I)
_EXCLUDED = re.compile(r"\b(?:ore reserves?|concentrates?|testwork|flotation|exploration target)\b", re.I)
_POSSIBLE_TABLE = re.compile(r"\b(?:measured|indicated|inferred|total)\b.*\d[\d,.]*\s+\d[\d,.]*", re.I)


def _layout(result):
    grouped = defaultdict(list)
    for word in result.words:
        grouped[word.hierarchy[:3]].append(word)
    lines, words_at = [], []
    for words in sorted(grouped.values(), key=lambda line: min(word.bbox[1] for word in line)):
        ordered = sorted(words, key=lambda word: word.bbox[0])
        pitch = median((word.bbox[2] - word.bbox[0]) / len(word.text) for word in ordered)
        line = ""
        for word in ordered:
            start = round(word.bbox[0] / pitch)
            line += " " * max(1, start - len(line)) + word.text
        lines.append(line)
        words_at.append(ordered)
    return lines, words_at


def _named_statement(location, project):
    scope = location.get("scope_text") or ""
    return (scope if _STATEMENT.search(scope) and not _EXCLUDED.search(scope)
            and any(re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", scope, re.I)
                    for alias in index_scope_aliases(project)) else "")


def _contextual_measurement(location, project, lines):
    scope = _named_statement(location, project)
    if not (scope and location["classification"] and location["unit"]
            and _NUMBER.fullmatch(location["candidate_value"] or "")
            and location["label_text_as_read"]["column"]):
        return None
    label = " ".join(location["label_text_as_read"]["column"])
    if _EXCLUDED.search(label):
        return None
    anchor = next((line.strip() for line in lines if _MATERIAL.search(line) and not _EXCLUDED.search(line)), "")
    if not anchor or not any(location["classification"].casefold() in line.casefold() for line in lines):
        return None
    return {"value": location["candidate_value"], "unit": location["unit"], "scope": scope,
            "classification": location["classification"], "material_quote": anchor, "quantity_header": label}


def _evidence(result, location, words_at, edition, day):
    locator = location.get("table_row_locator", location["locator"])
    match = _LINE.search(locator)
    if not match or not 1 <= (index := int(match[1])) <= len(words_at):
        return None
    words = words_at[index - 1]
    x0, y0 = (min(word.bbox[index] for word in words) for index in (0, 1))
    x1, y1 = (max(word.bbox[index] for word in words) for index in (2, 3))
    return {
        "sha256": edition["sha256"], "url": edition.get("final_url") or edition["url"],
        "page": result.physical_page, "locator": locator, "quote": location["quote"], "published_at": day,
        "region": {"space": result.point_coordinate_space, "bbox": [x0, y0, x1, y1], "image_sha256": result.image_sha256},
        "confidence": [word.confidence for word in words], "raw_ocr_text": " ".join(word.text for word in words),
        "labels": location["label_text_as_read"],
        "ocr": asdict(result.runtime) | {"engine_sha256": result.engine_fingerprint, "policy_sha256": result.policy_sha256},
    }


def positioned_ocr_candidates(result, edition, day, project, fields):
    """Qualify anchored image reads for display, including physical OCR evidence."""
    lines, words_at = _layout(result)
    page = result.physical_page
    text = "\n".join(lines)
    document = PDFDocument(edition["sha256"], ("",) * (page - 1) + (text,), "positioned_region_ocr")
    positioned = discover_page_rows(document, page=page, include_classified=True)
    for field, location in positioned_table_locations(edition, document, positioned):
        if field not in fields:
            continue
        if (value := _contextual_measurement(location, project, lines)) and (
                proof := _evidence(result, location, words_at, edition, day)):
            yield field, {**value, "status": OCR_UNCHECKED, "evidence": proof}
    if "coordinates" not in fields:
        return
    seen = set()
    for field, location in resource_attempts_from_text(edition, page, text, "ocr"):
        if field != "coordinates" or location["quote"] in seen:
            continue
        quote = location["quote"]
        seen.add(quote)
        value, _ = resolve_binding(field, quote, quote, project, edition, day)
        if value and (proof := _evidence(result, location, words_at, edition, day)):
            yield field, {"value": value["value"], "unit": value.get("native_crs", "degrees"),
                          "scope": project.name, "location": value, "status": OCR_UNCHECKED, "evidence": proof}


class OCRPreviewReader:
    """Reuse positioned OCR across related columns and projects for relevant image pages."""

    def __init__(self, survey, model, path):
        self.survey = survey
        self.model = model
        self.policy = load_region_ocr_policy(path)
        self.attempts = {}

    @lru_cache(maxsize=128)
    def _positioned(self, sha, page):
        try:
            with open_region_ocr(self.survey.cas.read(sha), sha, model_path=self.model, policy=self.policy) as reader:
                result = reader.recognize(page)
        except (ValueError, OSError, DocumentError):
            self.attempts[sha, page] = "OCR_UNREADABLE"
            return None
        self.attempts[sha, page] = "READ" if result.words else "OCR_UNREADABLE"
        return result

    def candidates(self, edition, qualified, project, fields, pages):
        timestamp = display_temporal(qualified, edition)
        if not timestamp or timestamp.status != "ELIGIBLE" or not timestamp.publication_date:
            return
        for page, text in sorted(pages.items()):
            if not _POSSIBLE_TABLE.search(text) and not ("coordinates" in fields and "coordinates" in text.casefold()):
                continue
            if result := self._positioned(edition["sha256"], page):
                for field, candidate in positioned_ocr_candidates(result, edition, timestamp.publication_date, project, fields):
                    yield field, {**candidate, "temporal_decision_id": timestamp.decision_id}


def attach_ocr_previews(board, marks, chosen):
    """Attach candidates without changing terminal states, display counts or CSV fields."""
    groups = {row["project_id"]: row["cells"] for row in board["projects"]}
    for (pid, field), mark in marks.items():
        if (pid, field) in chosen:
            continue
        candidates = mark.get("ocr_candidates", ())
        if not candidates or mark.get("selection_blocker") or any(
                item["blocking_reason"] in {"VALUE_CONFLICT", "RESOURCE_STATEMENT_CONFLICT"}
                for item in mark["binding_attempts"]):
            continue
        latest = max(item["evidence"]["published_at"] for item in candidates)
        same_day = [item for item in candidates if item["evidence"]["published_at"] == latest]
        if len({(item["value"], item["unit"], item["scope"], item.get("classification")) for item in same_day}) == 1:
            groups[pid][field]["ocr_candidate"] = min(same_day, key=lambda item: (
                item["evidence"]["sha256"], item["evidence"]["page"], item["evidence"]["locator"]))
