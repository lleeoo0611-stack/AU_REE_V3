"""Collect exhaustive two-method negative evidence for held Census originals."""

from collections import defaultdict
import re

from .census_binding_loop import UNSETTLED, validate_terminal
from .census_field_binding import FIELD_RULES, descriptive_value, reported_tenement_numbers
from .census_evidence_locations import is_resource_definition, resource_attempts_from_text
from .census_rule_trial import is_resource_field
from .normalization import KNOWN_OXIDE_SPECIES


_SEARCH_FAMILIES = {
    "coordinates": "coordinates", "tenements": "tenements", "deposit_type": "descriptive",
    "development_stage": "descriptive", "latest_study": "descriptive", "planned_start": "descriptive",
    "forecast_annual_output": "descriptive", "product": "descriptive",
}
_EXTRAS = {
    "coordinates": re.compile(r"\b(?:lat\.?|long\.?|locati\w+|UTM|GPS|projection)\b|\d(?:\.\d+)?\s*(?:°|[NSEW]\b)", re.I),
}
_COORDINATE_META = re.compile(r"\b(?:coordinate reference system|grid system|datum used|datum name|projection|"
                              r"MGA\s*Zone|UTM\s*Zone|specification of the grid)\b", re.I)
_POSSIBLE_POSITION = re.compile(
    r"\b(?:longitude|latitude|easting|northing|centre|centroid|collar|site|chart|diagram|map|figure)\b|"
    r"(?<![\d,.])[+-]?\d{1,3}\.\d{2,}\b|(?<![\d,.])\d{5,7}\b|"
    r"(?<![\d,.])\d{1,3}(?:,\d{3}){1,2}\b|[°′″]", re.I,
)


_ELEMENT_NAMES = {"la": "lanthanum", "ce": "cerium", "pr": "praseodymium", "nd": "neodymium",
                  "sm": "samarium", "eu": "europium", "gd": "gadolinium", "tb": "terbium", "dy": "dysprosium",
                  "ho": "holmium", "er": "erbium", "tm": "thulium", "yb": "ytterbium", "lu": "lutetium", "y": "yttrium"}
_SUBS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


def _oxide_patterns():
    result = {}
    for chemical in KNOWN_OXIDE_SPECIES:
        element = re.match(r"[A-Za-z]+", chemical)[0].casefold()
        if element.endswith("o"):
            element = element[:-1]
        if element in _ELEMENT_NAMES:
            names = (chemical, _ELEMENT_NAMES[element], element)
            result[f"el_{chemical.casefold()}"] = re.compile(r"(?<![A-Za-z])(?:" + "|".join(names) + r")(?![A-Za-z])", re.I)
    return result


_OXIDE_PATTERNS = _oxide_patterns()


class NegativeSourceSurvey:
    """Publish absence only when every registered page has two searchable views."""

    def __init__(self, originals, ocr, keywords, extra, policy_sha256):
        self.originals = originals
        self.ocr = ocr
        self.policy_sha256 = policy_sha256
        self.patterns = _OXIDE_PATTERNS | {
            field: re.compile("|".join(re.escape(term) for term in (*keywords["families"][family], *extra.get(field, ()))), re.I)
            for field, family in _SEARCH_FAMILIES.items()
        }

    def editions(self, trial, scopes, pid):
        expected = {*trial["source_reviews"][pid], *(e["sha256"] for e in scopes[pid])}
        return sorted(expected)

    def complete_groups(self, candidates, trial, scopes, *, native_coverage=False):
        result = {}
        for pid, fields in candidates.items():
            allowed = FIELD_RULES.keys() | _OXIDE_PATTERNS.keys() if native_coverage else FIELD_RULES.keys()
            selected = sorted(allowed & fields.keys())
            if not selected:
                continue
            editions = self.editions(trial, scopes, pid)
            if native_coverage:
                editions = [sha for sha in editions if any(e["kind"] == "pdf" for e in self.originals.editions[sha])]
            if not editions or any(not self.originals.cas.path(sha).is_file() for sha in editions):
                continue
            native = {sha: self.originals.document(sha) for sha in editions}
            if any(not d or not d.pages for d in native.values()):
                continue
            reviewed = {sha: (sorted(set(self.ocr.image_pages(sha, tuple(d.pages), ("",))) |
                                      {i for i,text in enumerate(d.pages,1) if not text.strip()}) if native_coverage
                              else tuple(range(1, len(d.pages) + 1))) for sha, d in native.items()}
            pending = sum((sha, page) not in self.ocr.records for sha, pages in reviewed.items() for page in pages)
            result[pid] = pending, native, selected, reviewed
        return result

    def _has_any_match(self, field, page):
        return (self.patterns[field].search(page.translate(_SUBS)) or (field in _EXTRAS and _EXTRAS[field].search(page))
                or (field == "coordinates" and _POSSIBLE_POSITION.search(page))
                or (field == "tenements" and reported_tenement_numbers(page)))

    def exclusions(self, field, sources, method, *, native_coverage=False):
        """List literal metadata-only hits or hold the whole field for additional evidence."""
        records = []
        for sha, pages in sorted(sources.items()):
            for page, text in enumerate(pages, 1):
                if not self._has_any_match(field, text):
                    continue
                positions = bool(_POSSIBLE_POSITION.search(text))
                if not native_coverage and (field != "coordinates" or positions):
                    return None
                for line, quote in enumerate(text.splitlines(), 1):
                    if not self._has_any_match(field, quote):
                        continue
                    if not self.excluded_hit(field, quote, text, native_coverage):
                        return None
                    records.append({"sha256": sha, "page": page, "quote": quote.strip(),
                                    "locator": f"{method} PDF page {page}, line {line}", "read_method": method,
                                    "status": "EXCLUDED", "exclusion": "NOT_A_VALUE"})
        return records

    def excluded_hit(self, field, quote, source, native_coverage):
        if field == "coordinates":
            return bool(_COORDINATE_META.search(quote)) and not _POSSIBLE_POSITION.search(source)
        if not native_coverage:
            return False
        if is_resource_definition(quote):
            return True
        if field == "tenements":
            return not reported_tenement_numbers(quote)
        if is_resource_field(field):
            return False
        if descriptive_value(field, quote) is not None:
            return False
        # A heading or literal without a value is excludable only for the
        # current typed field. Future plans, numbers and product mentions stay open.
        if len(quote.split()) <= 4 and re.fullmatch(r"[A-Z][A-Za-z /-]+", quote.strip()):
            return not list(resource_attempts_from_text({"sha256": ""}, 1, quote, "text_layer"))
        return False

    def complete(self, candidates, trial, scopes, *, native_coverage=False):
        negative = defaultdict(dict)
        queue = self.complete_groups(candidates, trial, scopes, native_coverage=native_coverage)
        for pid, (pending, native, selected, reviewed) in sorted(queue.items(), key=lambda pair: (pair[1][0], pair[0])):
            if not native_coverage and pending > self.ocr.remaining:
                continue
            native_pages = {sha: d.pages for sha, d in native.items()}
            native_results = {field: hits for field in selected
                              if (hits := self.exclusions(field, native_pages, "text_layer", native_coverage=native_coverage)) is not None}
            if not native_results:
                continue
            present = {sha: [self.ocr.read(sha, i) if i in reviewed[sha] else "" for i in range(1, len(d.pages) + 1)]
                       for sha, d in native.items()}
            if any(not present[sha][i - 1].strip() and not (native_coverage and native_pages[sha][i - 1].strip())
                   for sha, pages in reviewed.items() for i in pages):
                continue
            if any(not native_pages[sha][i - 1].strip() for sha, pages in native_pages.items()
                   for i in range(1,len(pages) + 1) if i not in reviewed[sha]):
                continue
            if native_coverage:
                for sha in native:
                    self.originals.native_rows(sha, include_classified=True)
            docs = [{"sha256": sha, "pages": len(pages), "all_pages_read": True,
                     "methods": ["text_layer", "ocr", "table_structure"], "image_pages": list(reviewed[sha]),
                     "attempt_result": "NOT_IN_SOURCE"}
                    for sha, pages in present.items()]
            for field, existing in native_results.items():
                hits = self.exclusions(field, present, "ocr", native_coverage=native_coverage)
                if hits is None:
                    continue
                exclusions = existing + hits
                matched_shas = {item["sha256"] for item in exclusions}
                misses = [{"sha256": doc["sha256"], "status": "NO_MATCH"} for doc in docs if doc["sha256"] not in matched_shas]
                evidence = {"documents": docs, "attempts": exclusions + misses,
                            "keywords_sha256": self.policy_sha256,
                            "binding_detail": "ALL_REGISTERED_ORIGINALS_CHECKED_BY_TWO_METHODS",
                            "native_coverage": native_coverage}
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
                pages = ["\n".join(block[4] for block in page.get_text("blocks", sort=True)) for page in original]
            checked = self.exclusions(field, {sha: pages}, "layout_blocks", native_coverage=evidence.get("native_coverage", False))
            if checked is None:
                next_hit, text = next((i, page) for i, page in enumerate(pages, 1) if self._has_any_match(field, page))
                return outcome | {"status": "BLOCKED", "detail": "ALTERNATE_KEYWORD_NEEDS_CONTEXT_REVIEW",
                                  "sha256": sha, "page": next_hit, "quote": text[:400].strip()}
        return outcome


def _located_hits_were_excluded(mark, evidence):
    if not mark["had_located_candidate"]:
        return True
    recorded = defaultdict(set)
    for item in evidence["attempts"]:
        if item.get("status") == "EXCLUDED":
            recorded[item["sha256"], item["page"]].add(" ".join(item["quote"].split()))
    leads = mark["binding_attempts"]
    return bool(leads) and all(
        not (item.get("clause") or item.get("entry")) and
        " ".join((item.get("quote") or "").split()) in recorded[item.get("sha256"), item.get("page")]
        for item in leads
    )


def settle_proven_absence(states, marks, negatives):
    for pid, fields in negatives.items():
        for field, evidence in fields.items():
            key = pid, field
            if key in marks and states[key]["state"] == UNSETTLED and _located_hits_were_excluded(marks[key], evidence):
                states[key] = {"state": "NOT_IN_SOURCES", "evidence": evidence, "changed": True, "numeric": False}
