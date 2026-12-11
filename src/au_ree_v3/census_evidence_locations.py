"""Index original locations for Census review, using the shared document and table readers."""

from collections import defaultdict
from functools import lru_cache
import re

from .census_display_evidence import display_temporal
from .documents import DocumentError, OCRConfig, PDFDocument
from .native_table_discovery import discover_page_rows
from .positioned_table_text import native_page_rails
from .normalization import KNOWN_OXIDE_SPECIES
from .observations import NUMBER
from .resource_statement_text import CUTOFF_TERM, is_mineral_resource_statement
from .resource_table_binding import candidate_header_role, candidate_header_unit, candidate_numeric_spans

_MRE = re.compile(r"\b(?:JORC|MRE|Mineral Resources?)\b", re.I)
_CATEGORY = re.compile(r"\b(Measured\s*(?:and|&|\+)\s*Indicated|Measured|Indicated|Inferred|Total)\b", re.I)
_MASS = re.compile(rf"(?<![\w.,])(?P<value>{NUMBER})\s*(?P<unit>Mt|kt|t|tonnes|million tonnes)\b", re.I)
_GRADE = re.compile(rf"(?<![\w.,])(?P<value>{NUMBER})\s*(?P<unit>ppm\b|%)\s*(?:TREO\b|Total Rare Earth Oxides?\b)", re.I)
_CONTAINED = re.compile(
    rf"\b(?:for|contains?|contained(?:\s+TREO)?|comprising)\s+(?P<value>{NUMBER})\s*"
    rf"(?P<unit>kt|t|tonnes)\b(?:\s+(?:of\s+)?(?:contained\s+)?(?:TREO|rare earth oxides?))?", re.I,
)
_UNIT = re.compile(r"\bppm\b|%")
_TREO = re.compile(r"\bTREO\b", re.I)
_DEFINITION = re.compile(r"^(?:TREO(?:\s*[-–−]\s*Ce(?:O2)?)?|MREO|REO)\s*(?:=|[:−–-]+)\s*(?:[A-Za-z]|\()", re.I)
_ESTS = {
    "mre_status": _MRE, "mre_scope": _MRE,
    "mre_date": re.compile(r"\b(?:as (?:at|of)|effective(?:\s+date)?|dated|announced)\b", re.I),
    "mre_cutoff": re.compile(rf"(?:{CUTOFF_TERM}|\bCOG\b)", re.I),
}
_STUDY = r"scoping study|pre[- ]?feasibility|definitive feasibility|bankable feasibility|\b(?:PFS|DFS|BFS)\b"
_OTHER = {
    "coordinates": r"\b(?:northing|easting|latitude|longitude|MGA|GDA(?:94|2020)|WGS\s*84)\b",
    "tenements": r"(?<!\w)(?:E|EL|ELA|EPM|ML|MLA|M|MEL|RL)\s*\d{1,6}(?:\s*[/–-]\s*\d{1,6})?\b",
    "deposit_type": r"\b(?:ionic adsorption|ion adsorption|regolith[- ]hosted|clay[- ]hosted|carbonatite|"
                    r"alkaline intrusion|pegmatite|placer|mineral sands?|laterite|xenotime|monazite)\b",
    "development_stage": _STUDY + r"|\b(?:final investment decision|first production|care and maintenance|construction commenced)\b",
    "latest_study": _STUDY,
    "planned_start": r"\b(?:commissioning|construction|first production|commence production|first ore|first shipment)\b",
    "forecast_annual_output": rf"(?P<value>{NUMBER})\s*(?P<unit>(?:k|m)?tpa\b|(?:kt|Mt|t|tonnes)\s*(?:per annum|per year|/y(?:r|ear)?\b))",
    "product": r"\b(?:mixed rare earth carbonate|MREC|mixed rare earth chloride|NdPr oxide|rare earth "
               r"(?:concentrate|oxide product|carbonate product)|saleable concentrate|zircon product)\b",
    "issuer_website": r"(?:https?://|\bwww\.)[a-z0-9.-]+(?:\.[a-z]{2,})\b",
    "listing": r"\b(?:ASX|Australian Securities Exchange)\s*[:–-]\s*(?P<value>[A-Z0-9]{3,6})\b",
    "latest_announcement": r"\b(?:ASX (?:announcement|release)|market announcement|\d{1,2}\s+"
                           r"(?:Jan\w*|Feb\w*|Mar\w*|Apr\w*|May|Jun\w*|Jul\w*|Aug\w*|Sep\w*|Oct\w*|Nov\w*|Dec\w*)\s+20\d\d)\b",
}
_OTHER = {field: re.compile(pattern, re.I) for field, pattern in _OTHER.items()}
_GROUPS = {
    "ndpr": re.compile(r"\bNd\s*(?:\+|/|and)?\s*Pr\b|\bPr\s*\+\s*Nd\b", re.I),
    "hree_dytb": re.compile(r"\bDy\s*(?:\+|/|and)?\s*Tb\b|\bTb4O7\s*\+\s*Dy2O3\b", re.I),
    "magnet_reo": re.compile(r"\b(?:MREO|magnet rare earth oxides?)\b", re.I),
}
_OXIDES = re.compile(r"(?<!\w)(?:" + "|".join(sorted(KNOWN_OXIDE_SPECIES, key=str.casefold)) + r")(?!\w)", re.I)
_OXIDE_FIELDS = frozenset(x.lower() for x in KNOWN_OXIDE_SPECIES)
_SUBS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_OTHER_COMMODITY = re.compile(r"\b(?:gold|copper|uranium|coal|lithium|iron ore|nickel)\s+(?:mineral\s+)?resources?\b", re.I)


def _location(edition, page, locator, quote, method, *, label="", value=None, unit=None, category=None, scope=None):
    return {
        "sha256": edition["sha256"], "page": page, "locator": locator, "quote": quote,
        "read_method": [method], "label_text_as_read": {"column": [label] if label else [], "row": category or ""},
        "candidate_value": value, "unit": unit, "classification": category, "scope_text": scope,
        "source_role": None, "published_at": edition.get("publication_date") or None, "attempt_result": "LOCATED",
    }


def is_resource_definition(text):
    return bool(_DEFINITION.search(text.strip().translate(_SUBS)))


def _matches_for_line(text, resource_zone):
    for field, pattern in _OTHER.items():
        for match in pattern.finditer(text):
            yield field, match
    if not resource_zone or is_resource_definition(text):
        return
    for field, pattern in _ESTS.items():
        if match := pattern.search(text):
            if field not in {"mre_scope", "mre_status"} or is_mineral_resource_statement(text):
                yield field, match
    for field, pattern in _GROUPS.items():
        for match in pattern.finditer(text):
            yield field, match
    oxides = list(_OXIDES.finditer(text))
    for match in oxides:
        yield f"el_{match[0].lower()}", match
    if oxides and _UNIT.search(text):
        yield "elements_reported", oxides[0]
    category = _CATEGORY.search(text)
    if category and _TREO.search(text):
        prefix = "inf" if category[0].casefold() == "inferred" else "mi" if category[0].casefold() != "total" else None
        if prefix:
            for suffix, pattern in (("ore_mt", _MASS), ("treo_grade", _GRADE), ("treo_kt", _CONTAINED)):
                if match := pattern.search(text):
                    yield f"{prefix}_{suffix}", match


def resource_attempts_from_text(edition, physical, text, method):
    """Return original layout or OCR locations without assigning them to the Census."""
    original = text.splitlines()
    windows = tuple(bool(_MRE.search(line)) for line in original)
    for index, source in enumerate(original):
        if not source.strip():
            continue
        quote = " ".join(source.split())
        adjacent = any(windows[max(0, index - 9):index + 10])
        if _OTHER_COMMODITY.search(quote) and not _TREO.search(quote):
            continue
        category = _CATEGORY.search(quote)
        for field, match in _matches_for_line(quote.translate(_SUBS), adjacent):
            pieces = match.groupdict()
            yield field, _location(
                edition, physical,
                f"{'OCR' if method == 'ocr' else 'PDF'} page {physical}, line {index + 1}, folded span {match.start()}:{match.end()}",
                quote,
                method, label=quote[match.start():match.end()],
                value=pieces.get("value") or (quote[match.start():match.end()] if field in _OTHER else None), unit=pieces.get("unit"), category=category[0] if category else None,
            )


def positioned_table_locations(edition, doc, rows):
    """Normalize original table cells while preserving physical row and column witnesses."""
    for row in rows:
        quote = doc.locate(row.physical_page, line=row.row_line).text.strip()
        category = _CATEGORY.search(quote)
        prefix = "inf" if category and category[0].casefold() == "inferred" else "mi"
        scope = " ".join(part.text for part in row.cells[0].caption)
        for item in row.cells:
            variable = item.variable
            if not variable or not item.header:
                continue
            unit = item.unit or candidate_header_unit(item.header.text)
            if variable in {"ore_mt", "grade", "contained_treo_kt"}:
                if not category or category[0].casefold() == "total":
                    continue
                field = f"{prefix}_{ {'ore_mt':'ore_mt','grade':'treo_grade','contained_treo_kt':'treo_kt'}[variable]}"
            elif variable.removesuffix("_ppm") in _OXIDE_FIELDS:
                field = f"el_{variable.removesuffix('_ppm')}"
            else:
                continue
            evidence = _location(edition, row.physical_page, item.value.locator, quote, "table_structure",
                                 label=item.header.text, value=item.value.text, unit=unit,
                                 category=category[0] if category else None, scope=scope)
            evidence["table_row_locator"] = row.row_locator
            evidence["scope_anchors"] = [part.to_dict() for part in item.caption]
            if item.header_tiers and not candidate_header_role(item.header.text, unit):
                evidence["read_method"].append("header_inheritance")
                evidence["label_text_as_read"]["column"] = list(dict.fromkeys(part.text for part in item.header_tiers))
            yield field, evidence


def _unbound_table_pages(pages, found):
    """Distinguish a printed class table from a document without a related row."""
    proven = {item["page"] for items in found.values() for item in items if "table_structure" in item["read_method"]}
    possible = []
    for number, text in enumerate(pages, 1):
        if number in proven or not (_MRE.search(text) and _TREO.search(text)):
            continue
        if any(_CATEGORY.match(line.strip()) and len(candidate_numeric_spans(line, number, index)) >= 3
               for index, line in enumerate(text.splitlines(), 1)):
            possible.append(number)
    return sorted(proven), possible


def native_positioned_locations(edition, survey, candidates):
    sha = edition["sha256"]
    for physical, body in native_page_rails(survey.cas.read(sha), candidates):
        page = PDFDocument(sha, ("",) * (physical - 1) + (body,), "positioned_native_pdf")
        rows = discover_page_rows(page, page=physical, include_classified=True)
        for field, evidence in positioned_table_locations(edition, page, rows):
            if not survey.witness(sha, physical, evidence["quote"]):
                continue
            evidence["read_method"].append("word_coordinates")
            yield field, evidence


class OriginalLocationIndex:
    """Only indexes original locations. Semantic validators decide admission afterwards."""

    def __init__(self, survey, eligibility, cutoff, ocr_model):
        self.survey = survey
        self.eligibility = eligibility
        self.cutoff = cutoff
        self.ocr_model = ocr_model

    @lru_cache(maxsize=None)
    def original(self, sha, capture):
        survey = self.survey
        edition = next((e for e in survey.editions[sha] if e["receipt_sha256"] == capture), None)
        if edition is None or not survey.cas.path(sha).is_file():
            return {}, {"status": "SOURCE_NOT_ACQUIRED", "pages": 0}
        stamp = display_temporal(self.eligibility, edition)
        temporal = edition["temporal_decision"]
        day = (stamp.publication_date if stamp else None) or temporal.get("reported_publication_date") or edition.get("publication_date")
        edition = {**edition, "publication_date": day}
        if edition["kind"] != "pdf":
            # Non-PDF formats enter through verified publisher, title and geography adapters.
            survey.cas.read(sha)
            return {}, {"status": "NON_PDF", "pages": 0, "published_at": day}
        return self.pdf(edition)

    def pdf(self, edition):
        survey = self.survey
        sha = edition["sha256"]
        pages = survey.pages(sha)
        if not pages:
            return {}, {"status": "TABLE_PARSE_FAILED", "pages": 0}
        found = defaultdict(list)
        for page, text in enumerate(pages, 1):
            for field, record in resource_attempts_from_text(edition, page, text, "text_layer"):
                found[field].append(record)
        for field, record in positioned_table_locations(edition, survey.document(sha),
                                                        survey.native_rows(sha, include_classified=True)):
            found[field].append(record)
        table_pages, unbound_pages = _unbound_table_pages(pages, found)
        for field, record in native_positioned_locations(edition, survey, unbound_pages):
            found[field].append(record)
        if unbound_pages:
            table_pages, unbound_pages = _unbound_table_pages(pages, found)
        unreadable = self.ocr_empty(edition, pages, found)
        combined = "\n".join(pages)
        status = {"status": "READ", "pages": len(pages), "unreadable_pages": unreadable,
                  "other_commodity": bool(_OTHER_COMMODITY.search(combined) and not _TREO.search(combined)),
                  "published_at": edition.get("publication_date"),
                  "resource_table_pages": table_pages, "unbound_resource_table_pages": unbound_pages}
        return dict(found), status

    def ocr_empty(self, edition, pages, found):
        if all(page.strip() for page in pages):
            return []
        sha = edition["sha256"]
        try:
            original = self.survey.cache.pdf(self.survey.cas.read(sha), sha, ocr=OCRConfig(self.ocr_model))
        except DocumentError:
            return [page for page, text in enumerate(pages, 1) if not text.strip()]
        unreadable = []
        for page in original.ocr_pages:
            if page.text:
                for field, record in resource_attempts_from_text(edition, page.page, page.text, "ocr"):
                    found[field].append(record)
            else:
                unreadable.append(page.page)
        return unreadable
