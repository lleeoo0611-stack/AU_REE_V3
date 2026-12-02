"""Measure fixed Census evidence gaps from exact source pages without admission."""

from collections import Counter, defaultdict
import csv
from gzip import open as open_gzip
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
import re

from .development import review_development_language
from .sources import ContentStore, IntegrityError

_PRIORITY = {"MISSING_REQUIRED_INPUT", "EVIDENCE_UNBOUND", "VALUE_NOT_REPORTED"}
_PAGE = re.compile(r"\bPDF\s+(?:physical\s+)?(?:p\.?|pp\.?|pages?)\s*(\d+)(?:\s*[-–]\s*(\d+))?\b", re.I)
_GROUP_PATTERNS = {
    "development": r"\b(?:MRE|Mineral Resource Estimate|scoping study|PFS|DFS|BFS|feasibility study|FID|construction|production)\b",
    "issuer_listing": r"\b(?:listed|unlisted|delisted|ASX|ASIC|securities exchange|listing)\b",
    "deposit_type": r"\b(?:carbonatite|clay|ionic adsorption|hard.rock|placer|heavy mineral sands?)\b",
    "product": r"\b(?:products?|TREO|NdPr|MREC|rare earth (?:carbonate|oxide)|tpa|ktpa|tonnes per annum)\b",
    "other": r"\b(?:announcement|limited|issuer|resources|report)\b",
}
_PATTERNS = {group: re.compile(pattern, re.I) for group, pattern in _GROUP_PATTERNS.items()}
_EXTERNAL = {"issuer_listing": ["ASX issuer list", "ASIC company register"],
             "deposit_type": ["Geoscience Australia OZMIN", "state mineral-occurrence registers"]}
_AMBIGUOUS = re.compile(r"\b(?:no|not|never|may|might|could|planned|potential|preliminary|analogous|targeting)\b", re.I)


def census_cell_key(row):
    return row["project_id"], row["column_id"]


def _receipt_json(path):
    with open_gzip(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def receipt_csv(path):
    with open_gzip(path, "rt", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def frozen_blockers(docs, forecast):
    excluded = {census_cell_key(json.loads(row["after_cell"]))
                for row in receipt_csv(docs / "census_ocr_formulas_delta_v1.csv.gz")
                if row["change"] == "FORMAL_DERIVED_ADDED"}
    ledger = _receipt_json(docs / "census_rolling_cutoff_ledger_v3.json.gz")["cells"]
    blockers = [row for row in ledger if row["blocking_reason"]
                and census_cell_key(row) not in excluded]
    expected = {row["blocking_reason"]: row["cells"] for row in forecast["blocking_reasons"]}
    if Counter(row["blocking_reason"] for row in blockers) != expected:
        raise ValueError("The frozen OCR worklist does not match the R87 blocker forecast")
    return blockers


def _add_page_ref(refs, digest, page, origin, *, clip=None, raster_table=False):
    if digest and str(page).isdigit() and 0 < int(page):
        key = digest, int(page)
        witness = {"origin": origin}
        if clip:
            witness["clip"] = clip
        if raster_table:
            witness["reviewed_raster_table"] = True
        if witness not in refs[key]:
            refs[key].append(witness)


def row_citations(historical, current):
    refs = defaultdict(list)
    for item in json.loads(historical.get("readback") or "[]"):
        _add_page_ref(refs, item.get("source_sha256"), item.get("physical_page"), "R85_EXACT_READBACK")
    evidence = json.loads(historical.get("replay_cause_evidence") or "{}") or {}
    for position in evidence.get("placements", []):
        _add_page_ref(refs, position["source_sha256"], position["physical_page"], "R85_BOUND_POSITION",
                      clip=position.get("clip"), raster_table=position["position_status"] == "RASTER_TABLE_POSITION")
    hashes = json.loads(historical.get("v2_source_sha256") or "[]")
    if len(hashes) == 1:
        _add_page_ref(refs, hashes[0], historical.get("v2_page"), "V2_EDITION_PAGE_ADDRESS")
        _locator_citations(refs, hashes[0], historical.get("v2_locator", ""), "V2_EDITION_LOCATOR")
    after = current.get("after", {})
    _locator_citations(refs, after.get("source_sha256"), after.get("locator", ""), "V3_EXACT_LOCATOR")
    return refs


def _locator_citations(refs, digest, locator, origin):
    for start, stop in _PAGE.findall(locator):
        for page in range(int(start), int(stop or start) + 1):
            _add_page_ref(refs, digest, page, origin)


def _vector_glyphs(page):
    import pymupdf

    return [pymupdf.Rect(char[3]) for span in page.get_texttrace()
            if span["type"] != 3 and span["opacity"] > 0
            for char in span["chars"] if not chr(char[0]).isspace()]


def _page_evidence(page, witnesses):
    import pymupdf

    bounds = page.rect * page.derotation_matrix
    glyphs = _vector_glyphs(page)
    images = []
    for item in page.get_image_info(hashes=True):
        box = pymupdf.Rect(item["bbox"]) & bounds
        if box.is_empty:
            continue
        images.append({"bbox": tuple(box), "pixel_digest": item["digest"].hex(),
                       "pixel_dimensions": [item["width"], item["height"]], "area_fraction": round(box.get_area() / bounds.get_area(), 7),
                       "visible_vector_chars": sum((g.tl + g.br) / 2 in box for g in glyphs)})
    clips = {tuple(item["clip"]) for item in witnesses if item.get("reviewed_raster_table") and item.get("clip")}
    confirmed = sorted(clip for clip in clips
                       if any((image_box := pymupdf.Rect(i["bbox"])).intersects(pymupdf.Rect(clip))
                              and not any(g.intersects(image_box & pymupdf.Rect(clip)) for g in glyphs)
                              for i in images))
    visible_phrases = []
    for line in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for item in line.get("lines", []):
            text = " ".join(span["text"] for span in item["spans"]).strip()
            if text:
                visible_phrases.append(text)
    return {"status": "READ", "visible_vector_chars": len(glyphs),
            "text_layer_sha256": sha256("\n".join(visible_phrases).encode()).hexdigest(),
            "text_layer_characters": sum(len(line) for line in visible_phrases),
            "raster_images": images, "reviewed_raster_table_clips": confirmed}, visible_phrases


def _inspect_citations(refs, editions, store):
    import pymupdf

    by_source = defaultdict(list)
    for (digest, page), witnesses in refs.items():
        by_source[digest].append((page, witnesses))
    pages, lines = {}, {}
    for digest, targets in sorted(by_source.items()):
        edition = editions.get(digest)
        try:
            if not edition or edition["kind"] != "pdf":
                status = "EXACT_PDF_NOT_PINNED"
                raise ValueError(status)
            payload = store.read(digest)
            status = "PDF_UNREADABLE"
            with pymupdf.open(stream=payload, filetype="pdf") as doc:
                for page, witnesses in sorted(targets):
                    key = digest, page
                    if page > len(doc):
                        pages[key] = {"status": "PHYSICAL_PAGE_OUT_OF_RANGE"}
                    else:
                        pages[key], lines[key] = _page_evidence(doc[page - 1], witnesses)
        except (FileNotFoundError, IntegrityError):
            status = "CAS_INTEGRITY_OR_BYTES_MISSING"
        except (ValueError, RuntimeError, pymupdf.FileDataError):
            if any((digest, page) in pages for page, _ in targets):
                raise
        for page, _ in targets:
            pages.setdefault((digest, page), {"status": status})
    return pages, lines


def visual_decisions(pages, reviews):
    """Verify human-readable table witnesses against source identity and measured geometry."""
    decisions = {}
    for review in reviews:
        key = review["source_sha256"], review["physical_page"]
        if not any(item["pixel_digest"] == review["pixel_digest"] and tuple(item["bbox"]) == tuple(review["bbox"])
                   and not item["visible_vector_chars"] for item in pages.get(key, {}).get("raster_images", ())):
            raise ValueError("Raster review does not identify a measured original image")
        classification = review["classification"]
        if classification not in {"RASTER_TABLE", "NON_TABLE"}:
            raise ValueError("Unknown raster review classification")
        if decisions.setdefault(review["pixel_digest"], classification) != classification:
            raise ValueError("Raster review contains conflicting classifications")
    return decisions


def _page_class(refs, pages, visual_review):
    read = [pages[key] for key in refs if pages[key]["status"] == "READ"]
    if not refs:
        return "NO_CITED_PAGE"
    if any(tuple(item["clip"]) in pages[key].get("reviewed_raster_table_clips", ())
           for key, witnesses in refs.items() for item in witnesses if item.get("reviewed_raster_table")):
        return "CITED_RASTER_TABLE_CONFIRMED"
    decisions = {image["pixel_digest"]: visual_review.get(image["pixel_digest"])
                 for page in read for image in page["raster_images"] if image["visible_vector_chars"] == 0}
    if "RASTER_TABLE" in decisions.values():
        return "CITED_RASTER_TABLE_CONFIRMED"
    if any(decision is None for decision in decisions.values()):
        return "CITED_RASTER_AREA_TABLE_UNCONFIRMED"
    if len(read) < len(refs):
        return "CITATION_UNVERIFIED"
    if all(page["visible_vector_chars"] for page in read):
        return "CITED_VECTOR_TEXT_NO_RASTER_ONLY_AREA"
    return "CITED_PAGE_NO_MEASURABLE_TEXT_OR_RASTER_TABLE"


def _text_group(column):
    if column.startswith("development_"):
        return "development"
    if column == "unlisted_company":
        return "issuer_listing"
    if column.startswith("deposit_type"):
        return "deposit_type"
    if column.startswith("forecast_") or column == "product_output":
        return "product"
    return "other"


def _phrase_witnesses(group, refs, lines):
    for digest, page in sorted(refs):
        native = lines.get((digest, page), [])
        for number, phrase in enumerate(native):
            if not _PATTERNS[group].search(phrase):
                continue
            context = " ".join(native[max(0, number - 1):number + 2])
            event = (tuple(review_development_language(context)) if group == "development" else ())
            mismatch = (bool(event) and all(item[1] in {"PLANNED", "NOT_COMPLETED", "ONGOING", "EARLY_WORKS"}
                                            for item in event)) or (group != "development" and _AMBIGUOUS.search(phrase))
            yield {"source_sha256": digest, "physical_page": page, "excerpt": phrase,
                   "context": context, "development_language_roles": event, "context_limit": bool(mismatch)}


def _text_disposition(group, refs, pages, lines):
    witnesses = list(_phrase_witnesses(group, refs, lines))
    no_full_context = witnesses and all(item["context_limit"] for item in witnesses)
    complete = bool(refs) and all(pages[key].get("visible_vector_chars", 0) for key in refs)
    if no_full_context:
        kind = "KEYWORDS_WITH_CONTEXT_LIMIT"
    elif group in _EXTERNAL:
        kind = "EXTERNAL_STRUCTURED_DATA_MAY_HELP"
    elif witnesses:
        kind = "KEYWORDS_PRESENT_CONTEXT_UNRESOLVED"
    else:
        kind = "NO_KEYWORDS_ON_VERIFIED_CITED_PAGES" if complete else "TEXT_EVIDENCE_UNVERIFIED"
    return {"failure_type": kind, "keyword_hits": len(witnesses), "all_cited_pages_have_vector_text": complete,
            "external_dataset_options": _EXTERNAL.get(group, []),
            "witnesses": sorted(witnesses, key=lambda item: not item["context_limit"])[:3]}


def _counts(rows, field):
    return dict(sorted(Counter(row[field] for row in rows).items()))


def _reachability_matrix(rows):
    buckets = defaultdict(Counter)
    for row in rows:
        buckets[(row["column_id"], row["blocking_reason"])][row["page_class"]] += 1
    return [{"column_id": column, "blocking_reason": reason, "classes": dict(counts),
             "potential_raster_upper_bound": sum(count for label, count in counts.items()
                                                 if label.startswith("CITED_RASTER_"))}
            for (column, reason), counts in sorted(buckets.items())]


def census_ocr_evidence(docs, source_manifest, source_root, *, visual_review=(), timing=None):
    start = perf_counter()
    docs, source_manifest = Path(docs), Path(source_manifest)
    forecast = json.loads((docs / "blocker_forecast_r87.json").read_bytes())
    blockers = frozen_blockers(docs, forecast)
    current = {census_cell_key(row): row for row in blockers}
    historical = {census_cell_key(row): row for row in receipt_csv(docs / "v2_replay_r85_reclassified_v1.csv.gz")}
    categories = {row["blocking_reason"]: row["category"] for row in forecast["blocking_reasons"]}
    historical_text = {key for key, row in historical.items() if row["replay_cause"] == "TEXT_JUDGMENT"}
    if len(historical_text) != 282:
        raise ValueError("The frozen R85 text census must include exactly 282 cells")
    reachability, combined = {}, defaultdict(list)
    for key in sorted(set(current) | historical_text):
        citations = row_citations(historical.get(key, {}), current.get(key, {}))
        reason = current.get(key, {}).get("blocking_reason")
        if reason in _PRIORITY or (categories.get(reason) == "DATA_GAP" and citations):
            reachability[key] = citations
        if key in reachability or key in historical_text:
            for page_key, witnesses in citations.items():
                combined[page_key].extend(item for item in witnesses if item not in combined[page_key])
    manifest_bytes = source_manifest.read_bytes()
    editions = {item["sha256"]: item for item in json.loads(manifest_bytes)["editions"]}
    pages, lines = _inspect_citations(combined, editions, ContentStore(Path(source_root)))
    decisions = visual_decisions(pages, visual_review)
    rows = [{"project_id": key[0], "column_id": key[1], "blocking_reason": current[key]["blocking_reason"],
             "page_class": _page_class(refs, pages, decisions), "citations": sorted(refs)}
            for key, refs in sorted(reachability.items())]
    census_seconds = perf_counter() - start
    text_start = perf_counter()
    text_rows = []
    for key in sorted(historical_text):
        refs = row_citations(historical[key], current.get(key, {}))
        group = _text_group(key[1])
        text_rows.append({"project_id": key[0], "column_id": key[1], "group": group, "citations": sorted(refs),
                          **_text_disposition(group, refs, pages, lines)})
    classes = _counts(rows, "page_class")
    if timing is not None:
        timing.update(reachability=census_seconds, text_grouping=perf_counter() - text_start)
    return {"schema": "ocr-census-evidence-audit-v1", "source_manifest_sha256": sha256(manifest_bytes).hexdigest(),
            "forecast_cells": len(blockers), "reachable_scope": len(rows),
            "visual_review_images": len(decisions),
            "scope_by_blocker": _counts(rows, "blocking_reason"), "page_classes": classes,
            "confirmed_raster_table_cells": classes.get("CITED_RASTER_TABLE_CONFIRMED", 0),
            "potential_raster_upper_bound": sum(v for k, v in classes.items() if k.startswith("CITED_RASTER_")),
            "matrix": _reachability_matrix(rows), "reachability": rows,
            "pages": [{"source_sha256": digest, "physical_page": page, **details, "witnesses": combined[digest, page]}
                      for (digest, page), details in sorted(pages.items())],
            "text_cells": text_rows, "text_groups": _counts(text_rows, "group"),
            "text_dispositions": _counts(text_rows, "failure_type"),
            "text_group_dispositions": {group: _counts([row for row in text_rows if row["group"] == group],
                                                       "failure_type") for group in _PATTERNS}}
