"""Inventory and read the fixed Census candidate image pages without a global cap."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from .census_field_binding import DESCRIPTIVE_FIELDS


def field_keywords(field, keywords):
    if field in DESCRIPTIVE_FIELDS:
        return keywords["descriptive"]
    if field in {"coordinates", "tenements"}:
        return keywords[field]
    if field.startswith("el_") or field in {"ndpr", "hree_dytb", "magnet_reo", "elements_reported"}:
        return [*keywords["mre"], *keywords["oxide"]]
    if field.startswith(("mi_", "inf_", "mre_")):
        return keywords["mre"]
    return keywords["identity"]


def candidate_image_pages(grouped, scope, reviews, survey, ocr, keywords):
    """Share one OCR job across all fields/projects that cite the exact edition."""
    terms = defaultdict(set)
    reviewed = defaultdict(set)
    explicit = defaultdict(set)
    for pid, fields in grouped.items():
        if not fields:
            continue
        for sha in sorted({e["sha256"] for e in scope[pid]} | reviews[pid].keys()):
            info = reviews[pid].get(sha, {})
            terms[sha].update(k.casefold() for field in fields for k in field_keywords(field, keywords))
            reviewed[sha].update(info.get("resource_table_pages", ()))
            explicit[sha].update(info.get("unbound_resource_table_pages", ()))
            explicit[sha].update(info.get("unreadable_pages", ()))
    work = {}
    for sha, literals in sorted(terms.items()):
        original = survey.pages(sha)
        if not original:
            continue
        images = ocr.image_pages(sha, original, tuple(sorted(literals)))
        work[sha] = tuple(sorted(({*images, *explicit[sha]} - reviewed[sha]) & set(range(1, len(original) + 1))))
    return work


def prefetch_image_pages(queue, ocr, workers=4):
    scheduled = [(sha, page) for sha, pages in queue.items() for page in pages]
    pending = [key for key in scheduled if key not in ocr.records]
    if ocr.remaining is not None:
        pending = pending[:ocr.remaining]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(ocr.recognize, *key) for key in pending]
        for key, future in zip(pending, futures, strict=True):
            ocr.records[key] = future.result()
    if ocr.remaining is not None:
        ocr.remaining -= len(pending)
    counts = Counter(ocr.records.get(key, {}).get("status", "NOT_RUN") for key in scheduled)
    return {"candidate_pages": len(scheduled), "read": counts["READ"], "unreadable": counts["OCR_UNREADABLE"],
            "not_run": counts["NOT_RUN"], "newly_attempted": len(pending), "reused": len(scheduled) - len(pending) - counts["NOT_RUN"]}
