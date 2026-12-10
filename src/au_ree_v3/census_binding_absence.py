"""Collect exhaustive two-method negative evidence for held Census originals."""

from collections import defaultdict
import re

from .census_binding_loop import UNSETTLED, validate_terminal
from .census_field_binding import FIELD_RULES, reported_tenement_numbers


_SEARCH_FAMILIES = {
    "coordinates": "coordinates", "tenements": "tenements", "deposit_type": "descriptive",
    "development_stage": "descriptive", "latest_study": "descriptive", "planned_start": "descriptive",
    "forecast_annual_output": "descriptive", "product": "descriptive",
}
_EXTRAS = {
    "coordinates": re.compile(r"\b(?:lat\.?|long\.?|locati\w+|UTM|GPS|projection)\b|\d(?:\.\d+)?\s*(?:°|[NSEW]\b)", re.I),
}


class NegativeSourceSurvey:
    """Publish absence only when every registered page has two searchable views."""

    def __init__(self, originals, ocr, keywords, extra, policy_sha256):
        self.originals = originals
        self.ocr = ocr
        self.policy_sha256 = policy_sha256
        self.patterns = {
            field: re.compile("|".join(re.escape(term) for term in (*keywords["families"][family], *extra.get(field, ()))), re.I)
            for field, family in _SEARCH_FAMILIES.items()
        }

    def editions(self, trial, scopes, pid):
        expected = {*trial["source_reviews"][pid], *(e["sha256"] for e in scopes[pid])}
        return sorted(expected)

    def complete_groups(self, candidates, trial, scopes):
        result = {}
        for pid, fields in candidates.items():
            selected = sorted(FIELD_RULES.keys() & fields.keys())
            if not selected:
                continue
            editions = self.editions(trial, scopes, pid)
            if not editions or any(not self.originals.cas.path(sha).is_file() for sha in editions):
                continue
            native = {sha: self.originals.document(sha) for sha in editions}
            if any(not d or not d.pages for d in native.values()):
                continue
            pending = sum(not self.ocr.records.get((sha, page), {}).get("text") for sha, d in native.items()
                          for page in range(1, len(d.pages) + 1))
            result[pid] = pending, native, selected
        return result

    def _has_any_match(self, field, page):
        return (self.patterns[field].search(page) or (field in _EXTRAS and _EXTRAS[field].search(page))
                or (field == "tenements" and reported_tenement_numbers(page)))

    def complete(self, candidates, trial, scopes):
        negative = defaultdict(dict)
        queue = self.complete_groups(candidates, trial, scopes)
        for pid, (pending, native, selected) in sorted(queue.items(), key=lambda pair: (pair[1][0], pair[0])):
            if pending > self.ocr.remaining:
                continue
            selected = [f for f in selected if not any(self._has_any_match(f, page)
                                                        for d in native.values() for page in d.pages)]
            if not selected:
                continue
            present = {sha: [self.ocr.read(sha, i) for i in range(1, len(d.pages) + 1)]
                       for sha, d in native.items()}
            if any(not value.strip() for pages in present.values() for value in pages):
                continue
            docs = [{"sha256": sha, "pages": len(pages), "all_pages_read": True,
                     "methods": ["text_layer", "ocr"], "attempt_result": "NOT_IN_SOURCE"}
                    for sha, pages in present.items()]
            for field in selected:
                if any(self._has_any_match(field, page) for pages in present.values() for page in pages):
                    continue
                evidence = {"documents": docs, "attempts": [{"sha256": doc["sha256"], "status": "NO_MATCH"} for doc in docs],
                            "keywords_sha256": self.policy_sha256,
                            "binding_detail": "ALL_REGISTERED_ORIGINALS_CHECKED_BY_TWO_METHODS"}
                if validate_terminal("NOT_IN_SOURCES", evidence):
                    negative[pid][field] = evidence
        return dict(negative)

    def audit(self, evidence, pid, field):
        """Use independently reconstructed PDF blocks to check the two original passes."""
        import pymupdf

        outcome = {"project_id": pid, "column_id": field, "status": "CHECKED",
                   "detail": "INDEPENDENT_ORIGINAL_PDF_BLOCKS_CHECKED"}
        for stored in evidence["documents"]:
            sha = stored["sha256"]
            with pymupdf.open(stream=self.originals.cas.read(sha), filetype="pdf") as original:
                if len(original) != stored["pages"]:
                    return outcome | {"status": "BLOCKED", "detail": "ALTERNATE_PAGE_COVERAGE_MISMATCH"}
                for page in original:
                    text = page.get_text("blocks", sort=True)
                    for block in text:
                        if self._has_any_match(field, block[4]):
                            return outcome | {"status": "BLOCKED", "detail": "ALTERNATE_KEYWORD_NEEDS_CONTEXT_REVIEW",
                                              "sha256": sha, "page": page.number + 1, "quote": block[4].strip()}
        return outcome


def settle_proven_absence(states, marks, negatives):
    for pid, fields in negatives.items():
        for field, evidence in fields.items():
            key = pid, field
            if key in marks and not marks[key]["had_located_candidate"] and states[key]["state"] == UNSETTLED:
                states[key] = {"state": "NOT_IN_SOURCES", "evidence": evidence, "changed": True, "numeric": False}
