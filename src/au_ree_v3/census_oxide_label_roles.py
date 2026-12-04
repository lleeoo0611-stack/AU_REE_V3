"""Attribute non-qualifying oxide search hits to their original PDF evidence."""

import re

from .census_metadata import public_source_url
from .observations import NUMBER
from .resource_statement_text import flatten_report_text
from .resource_table_binding import is_numbered_table_caption

SCHEMA = "census-oxide-label-roles-v1"
_COMPOSITE = re.compile(r"\bComposite Head Grade Characterisation\b", re.I)
_FACTOR = re.compile(r"\bElement Oxide Factor\b", re.I)
_FACTOR_ROW = re.compile(r"[A-Za-z]+\s+[A-Z][a-z]?\d*O\d+\s+1\.\d+\Z")
_DEFINITION = re.compile(
    r"(?:\b(?:TREO|MREO|HREO|LREO|CREO|Total REO)\b.{0,85}?(?:=|\bincludes\b|: the sum of|\brefers to\b)"
    r"|\b(?:Magnetic|Heavy|Light|Critical) Rare Earth Oxides?\s*\([^)]{2,5}\)\s*=)",
    re.I,
)
_COMBINED = re.compile(r"\bTREO\s*[-–−]\s*CeO2\b", re.I)
_CUTOFF = re.compile(r"\bTREO\s+(?:minus|excluding)\s+CeO2\s+cut.?off\b", re.I)
_TOP_CUT_TITLE = re.compile(r"^Table\s+\d+\s*[:.–—-]\s*Top[ -]cuts? applied to\s+", re.I)
_TOP_CUT_ROW = re.compile(rf"[A-Z][a-z]?\d*O\d+(?:\s+{NUMBER}\s*(?:ppm|%))+", re.I)
_ESTIMATE = re.compile(r"\bMineral Resource(?: Estimate| Summary| is reported)\b", re.I)
_EXPLORATION = re.compile(
    r"\b(?:Hole Id|Drill Hole ID|SAMPLE[_ ]ID|Sample MGA|SAMPLE NUMBERS|rock chip assay results|drillhole [A-Z0-9]{4,}"
    r"|assay results showing maximum values|sample [A-Z]{2,5}\d{2,} displays|AC drilling assays"
    r"|drill hole location and significant intersections|Significant RC drilling Intercepts"
    r"|Rock Sample Results|Clay Sample Results|early exploration)\b",
    re.I,
)


def oxide_label_role(label, context):
    """Recognize a diagnostic role without admitting a numeric observation."""
    if match := _COMPOSITE.search(context):
        return "PROCESS_COMPOSITE", match[0]
    if _FACTOR_ROW.fullmatch(label) and (match := _FACTOR.search(context)):
        return "OXIDE_CONVERSION_FACTOR", match[0]
    if _TOP_CUT_ROW.fullmatch(label) and (match := _TOP_CUT_TITLE.match(context)):
        return "ESTIMATION_TOP_CUT", match[0].strip()
    if _ESTIMATE.search(context):
        if match := _CUTOFF.search(label):
            return "ESTIMATE_CUTOFF", match[0]
        if _COMBINED.search(label) and re.search(r"\bJORC Tonnes TREO\b", label, re.I):
            return "COMBINED_GRADE", label
        return None
    if (match := _DEFINITION.search(context)) and (
            _DEFINITION.search(label) or not re.search(r"\d+(?:\.\d+)?\s*(?:ppm|%)", label, re.I)
            and ("+" in label or re.search(r"\bO3\s*\+", label))):
        return "OXIDE_DEFINITION", match[0]
    if match := _EXPLORATION.search(context):
        return "EXPLORATION_ASSAY", match[0]
    return None


def read_oxide_label_panel(document, pin):
    """Reopen a bounded native region and trace each quoted lead to its source line."""
    if document.source_sha256 != pin["sha256"]:
        return {}
    page, (start, end) = pin["page"], pin["lines"]
    if not 1 <= page <= len(document.pages):
        return {}
    lines = document.pages[page - 1].splitlines()
    if not 1 <= start < end <= len(lines) or end - start > 64:
        return {}
    selected = [flatten_report_text(line) for line in lines[start - 1:end]]
    if any(is_numbered_table_caption(line) for line in selected[1:]):
        return {}
    context = " ".join(line for line in selected if line and line.casefold() != "for personal use only")
    review = {}
    for label, fields in pin["leads"]:
        label = flatten_report_text(label)
        matches = [number for number, line in enumerate(selected, start) if label and label in line]
        if len(matches) != 1 or not (resolved := oxide_label_role(label, context)):
            continue
        role, witness = resolved
        if role == "ESTIMATION_TOP_CUT":
            if selected[matches[0] - start] != label:
                continue
            witness = selected[0]
        for field in fields:
            review[field] = {"sha256": pin["sha256"], "page": page, "locator": f"PDF page {page}, line {matches[0]}",
                             "quote": label, "role": role, "role_witness": witness, "panel_lines": [start, end]}
    return review


def oxide_label_reviews(profile, project, survey, entries):
    """Expose why a lead is ineligible while keeping remaining source gaps open."""
    if not profile:
        return {}
    if profile["schema"] != SCHEMA:
        raise ValueError("Unexpected oxide label role review schema")
    result = {}
    for pin in profile["panels"]:
        sha = pin["sha256"]
        if pin["project_id"] != project.project_id:
            continue
        editions = survey.editions.get(sha, ())
        urls = {public_source_url(e["final_url"]) for e in editions if project.project_id in e["project_ids"]}
        if len(urls) != 1 or not (document := survey.document(sha)):
            continue
        url, = urls
        for field, proof in read_oxide_label_panel(document, pin).items():
            if not entries.get(field):
                if field in result:
                    raise ValueError("Oxide label role profile repeats a project-field key")
                result[field] = {**proof, "url": url or ""}
    return result
