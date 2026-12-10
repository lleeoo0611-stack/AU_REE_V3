"""Rebind original resource panels through the governed oxide and OCR readers."""

from collections import defaultdict
from decimal import Decimal
from functools import lru_cache
import re
from subprocess import SubprocessError

from .census_display_evidence import display_temporal
from .census_display_oxide_geometry import coordinate_oxide_facts
from .census_evidence_locations import resource_attempts_from_text
from .documents import DocumentError, OCRConfig, run_tesseract
from .normalization import reported_interval
from .researcher_resource_rules import INFERRED_ONLY

MI_FIELDS = frozenset({"mi_ore_mt", "mi_treo_grade", "mi_treo_kt"})
INF_FIELDS = ("inf_ore_mt", "inf_treo_grade", "inf_treo_kt")
_INFERRED = re.compile(r"\bInferred\b", re.I)
_OTHER_CATEGORY = re.compile(r"\b(?:Measured|Indicated)\b", re.I)
_OXIDE_PAGE = re.compile(r"\b(?:TREO|MREO|NdPr|oxide|JORC|Mineral Resource|tenements?|easting|northing|MGA Zone|latitude|longitude)\b", re.I)
_SPECIATION = re.compile(r"\b(?:Ce2O3|CeO2|Dy2O3|Nd2O3|Pr6O11|Y2O3|TREO)\b", re.I)


def inferred_proof(project, survey):
    """Require an already adopted, same-edition inferred estimate and positive class wording."""
    cells = project["cells"]
    if any(cells[field]["entries"] for field in MI_FIELDS):
        return None
    scopes = cells["mre_scope"]["entries"]
    measurements = [p for field in INF_FIELDS for p in cells[field]["entries"]]
    if not scopes or not measurements or any(p["category"] != "INFERRED_ONLY" for p in measurements):
        return None
    original = {item["evidence"].get("sha256") for item in scopes + measurements}
    if len(original) != 1:
        return None
    samples = [p["evidence"] for p in scopes if p["category"] == "INFERRED_ONLY"
               and _INFERRED.search(p["evidence"].get("quote") or "")]
    if not samples or any(_OTHER_CATEGORY.search(item["evidence"].get("quote") or "") for item in scopes):
        return None
    for proof in samples:
        if proof["page"] and survey.witness(proof["sha256"], proof["page"], proof["quote"]):
            return {k: proof.get(k) for k in ("sha256", "page", "locator", "quote", "published_at", "url")} | {
                "rule_id": INFERRED_ONLY, "decision_detail": "INFERRED_ONLY_MRE", "classification": "INFERRED_ONLY",
            }
    return None


def oxide_crosscheck(panel, reported_grade):
    """Retain printed species: check a complete 15-oxide panel against rounded TREO."""
    if len(panel) != 15 or any(fields["raw_unit"].lower() != "ppm" for _, _, fields in panel):
        return {"status": "BLOCKED", "basis": "COMPLETE_SAME_SCOPE_OXIDE_PANEL"}
    sums = tuple(sum((reported_interval(fields["raw_value"])[ndx] for _, _, fields in panel), Decimal(0))
                 for ndx in range(3))
    _, low, high = reported_interval(reported_grade)
    result = "PASS" if max(sums[1], low) <= min(sums[2], high) else "FAIL"
    return {"status": result, "method": "PRINTED_PRECISION_SUM_VS_TREO", "sum_ppm": str(sums[0]),
            "oxide_interval_ppm": [str(sums[1]), str(sums[2])], "treo_interval_ppm": [str(low), str(high)]}


def oxide_panels(registry, edition, survey, temporal, oxide_fields):
    """Collect complete physical panels from the production PDF layout reader."""
    result = defaultdict(dict)
    for field, value, proof, fields in coordinate_oxide_facts(registry, edition, survey, temporal, oxide_fields):
        key = (proof["sha256"], proof["page"], fields["scope"], fields["category"], fields["statement_id"])
        result[key][field] = (value, proof, fields)
    return result


class BlankPageOCR:
    """Re-read bounded image pages with the existing Tesseract engine, leaving raw leads in shadow."""

    def __init__(self, survey, model, budget, prior=()):
        self.survey = survey
        self.config = OCRConfig(model, dpi=170)
        self.remaining = budget
        self.records = {(row["sha256"], row["page"]): {k: v for k, v in row.items() if k not in {"sha256", "page"}}
                        for row in prior if row["status"] == "READ" and row.get("text")}

    @lru_cache(maxsize=32)
    def image_pages(self, sha, text_pages):
        import pymupdf

        result = []
        with pymupdf.open(stream=self.survey.cas.read(sha), filetype="pdf") as original:
            for index, text in enumerate(text_pages):
                if not _OXIDE_PAGE.search(text) and text.strip():
                    continue
                page = original[index]
                if any((item["bbox"][2] - item["bbox"][0]) * (item["bbox"][3] - item["bbox"][1])
                       >= 0.10 * page.rect.get_area() for item in page.get_image_info()):
                    result.append(index + 1)
        return tuple(result)

    @lru_cache(maxsize=None)
    def read(self, sha, page):
        prior = self.records.get((sha, page), {})
        if prior.get("text"):
            return prior["text"]
        if self.remaining <= 0:
            self.records[sha, page] = {"status": "NOT_RUN", "detail": "RUNTIME_PAGE_BUDGET"}
            return ""
        import pymupdf

        self.remaining -= 1
        body = self.survey.cas.read(sha)
        try:
            with pymupdf.open(stream=body, filetype="pdf") as original:
                image = original[page - 1].get_pixmap(dpi=self.config.dpi, alpha=False).tobytes("png")
            text = run_tesseract(image, self.config)
        except (DocumentError, SubprocessError, OSError, ValueError):
            self.records[sha, page] = {"status": "OCR_UNREADABLE"}
            return ""
        self.records[sha, page] = {"status": "READ", "text": text} if text.strip() else {"status": "OCR_UNREADABLE"}
        return text

    def candidates(self, edition, pages, located_pages, fields, *, explicit_pages=()):
        sha = edition["sha256"]
        relevant = set(explicit_pages) | set(self.image_pages(sha, tuple(pages)))
        for page in sorted(relevant - set(located_pages)):
            raw = self.read(sha, page)
            if not raw:
                continue
            for field, attempt in resource_attempts_from_text(edition, page, raw, "ocr"):
                if field in fields:
                    yield field, attempt


def eligible_oxide_edition(edition, eligibility):
    temporal = display_temporal(eligibility, edition)
    return temporal if temporal and temporal.status == "ELIGIBLE" else None


def native_printed_oxide_controls(project, survey):
    """Check a non-canonical reported species in an already selected original oxide panel.

    A literal Ce2O3 contributes only to the issuer's reported TREO sum. It is
    never assigned to the CeO2 display column by this check.
    """
    from .resource_table_binding import candidate_numeric_spans, column_spans_overlap, layout_line_spans

    grades = project["cells"]["inf_treo_grade"]["entries"]
    if len(grades) != 1 or grades[0]["raw_unit"].lower() != "ppm":
        return []
    grade = grades[0]
    grade_source = grade["evidence"]
    sha, page = grade_source.get("sha256"), grade_source.get("page")
    if not sha or not page or not (document := survey.document(sha)):
        return []
    lines = document.pages[page - 1].splitlines()
    if not any(candidate["evidence"].get("sha256") == sha
               and candidate["evidence"].get("page") == page and "Ce2O3" in candidate["scope"]
               for column, cells in project["cells"].items() if column.startswith("el_") for candidate in cells["entries"]):
        return []
    cutoff = grade_source.get("metadata", {}).get("cutoff") or {}
    threshold, unit = cutoff.get("amount"), cutoff.get("unit")
    if not threshold or not unit:
        return []
    checks = []
    for line_number, header in enumerate(lines, 1):
        if "Ce2O3" not in header or not line_number < len(lines):
            continue
        context = " ".join(lines[max(0, line_number - 6):line_number])
        if not (_INFERRED.search(context) and re.search(rf"(?<!\d){re.escape(str(threshold))}\s*{re.escape(unit)}\b", context, re.I)):
            continue
        headers = [span for span in layout_line_spans(header, page, line_number)
                   if re.fullmatch(r"(?:[A-Z][a-z]?\d*){1,2}O\d+", span.text)]
        units = layout_line_spans(lines[line_number], page, line_number + 1)
        if len(headers) != 15 or len(units) != 15 or any(span.text != "ppm" for span in units):
            continue
        for number in range(line_number + 2, min(len(lines), line_number + 9) + 1):
            if not re.match(r"\s*Total\s{2,}", lines[number - 1]):
                continue
            values = candidate_numeric_spans(lines[number - 1], page, number)
            if len(values) != 15 or not all(column_spans_overlap(head, val) and column_spans_overlap(head, measure)
                                            for head, val, measure in zip(headers, values, units, strict=True)):
                continue
            raw = {head.text: val.text for head, val in zip(headers, values, strict=True)}
            proof = [{"species": head.text, "header": head.to_dict(), "value": val.to_dict(), "unit": measure.to_dict()}
                     for head, val, measure in zip(headers, values, units, strict=True)]
            result = oxide_crosscheck([(v, {}, {"raw_unit": "ppm", "raw_value": v}) for v in raw.values()], grade["raw_value"])
            checks.append({"project_id": project["project_id"], "sha256": sha, "page": page, "scope": context.strip(),
                           "classification": grade["category"], "species_count": len(raw), "values": raw,
                           "original_anchors": proof, "value_check": result, "location": values[0].locator})
    return checks
