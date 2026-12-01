"""Identify missing operands and Project attribution in the frozen Census worklist."""

from collections import Counter, defaultdict
import csv
from functools import lru_cache
from gzip import decompress
from hashlib import sha256
import json
from pathlib import Path
import re
from tarfile import open as open_tar

from .census_composition_formulas import (
    BY_GROUP, REGISTRY_V2_SHA256, historical_recipe, required_candidate_operands,
)
from .documents import DocumentCache, DocumentError
from .issuer_status import index_scope_aliases
from .ocr_evidence_census import census_cell_key, frozen_blockers, receipt_csv, row_citations
from .registry import load_registry
from .sources import ContentStore, IntegrityError

FORMULA_REASON = "MISSING_REQUIRED_INPUT"
SCOPE_REASON = "PROJECT_SCOPE_UNBOUND"
_MASS = re.compile(r"\b(?:tonnes?|tonnage|ore mass|Mt)\b", re.I)
_GRADE = re.compile(r"\bTREO\b", re.I)
_CUTOFF = re.compile(r"\bcut[- ]?off\b", re.I)
_TENEMENT = re.compile(r"\b(?:EL|E|ML|M|RL|PL|P|MEL|MGA|EPM|MDL|ELA|MPLA)\s*\d{1,5}(?:\s*/\s*\d{1,6})?\b")
_LABELS = {
    "ore_mt": _MASS, "grade": _GRADE, "contained_treo_kt": re.compile(r"\bcontained\b.*\bTREO\b", re.I),
    "grade_ex_ceo2": re.compile(r"\bTREO\s*[-−–]\s*CeO2\b|\bTREO\b.*\bexcl\.?\s+CeO2\b", re.I),
    "reported_ndpr_ppm": re.compile(r"\bNd\s*Pr\b|\bNd2O3\s*[+&]\s*Pr6O11\b", re.I),
    "any_disclosed_oxide": re.compile(r"\b(?:La2O3|Nd2O3|Dy2O3|CeO2|Tb4O7)\b", re.I),
}
_NO_POLICY = {"SOURCE_TREO_PLUS_Y_MINUS_CE2O3_PLUS_CEO2", "TREO_KT_X_MAGNET_SHARE_PERCENT"}
_REGISTRY_GROUPS = {
    "magnet_oxide_kt": "COMPLETE_MAGNET4_MASS", "magnet_pct_of_treo": "MAGNET_SHARE_MATCHED_TREO",
    "recalculated_magnet_oxide_kt": "COMPLETE_MAGNET4_MASS", "ceo2_kt": "CERIUM_MASS_FROM_PAIRED_TREO_GRADES",
}
_ROUTE_REQUIREMENTS = {
    "issuer_status.py:index": "Issuer index and an independent same-edition Project declaration or verified title link",
    "issuer_status.py:operator": "Issuer's own dated operator assertion with the exact Project or lease scope",
    "attribute_batches.py:development": "Same-section dated milestone and literal Project or deposit heading",
    "deposit_classification.py": "Exact local deposit classification with the scoped Project or deposit identified",
    "government_point_dataset.py": "Official mine/deposit point linked to the scoped Project and role",
    "table_role_trials.py": "Authorized resource statement and same-edition project/scope",
    "unlocated": "Exact source-local context identifying the Project and the claim purpose",
}


def _scope_route(column, historical):
    if column == "unlisted_company":
        return ("issuer_status.py:operator" if "DATED_LISTED_DEVELOPER" in historical.get("v2_method", "")
                else "issuer_status.py:index")
    if column.startswith("development_"):
        return "attribute_batches.py:development"
    if column.startswith("deposit_type"):
        return "deposit_classification.py"
    if column in {"latitude", "longitude"}:
        return "government_point_dataset.py"
    return "unlocated"


def _operands(column, method):
    formula = historical_recipe({"column_id": column, "historical_method": method}, registry=REGISTRY_V2_SHA256)
    if method in _NO_POLICY:
        formula = None
    if method == "ORE_MT_X_REPORTED_NDPR_OXIDE_GROUP_PPM_X_0_001":
        formula = BY_GROUP["REPORTED_NDPR_AGGREGATE_MASS"]
    if method == "REVIEWED_IMAGE_ROW_CEO2_DIFFERENCE_KT":
        formula = BY_GROUP["CERIUM_MASS_FROM_PAIRED_TREO_GRADES"]
    if method == "SUM_COMPLETE_MATCHED_MAGNET_OXIDES_AFTER_CE_CANONICALIZATION":
        formula = BY_GROUP[_REGISTRY_GROUPS[column]]
    if formula:
        return formula.id, required_candidate_operands(formula, column)
    if column in _REGISTRY_GROUPS and method not in _NO_POLICY:
        formula = BY_GROUP[_REGISTRY_GROUPS[column]]
        return formula.id, required_candidate_operands(formula, column)
    return None, ("source_declared_species_and_denominator",)


def _page_spans(count):
    return [[1, count]] if count else []


def _mentions(line, name):
    return bool(re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, name.split())) + r"(?!\w)", line, re.I))


class CensusSourceSurvey:
    def __init__(self, editions, cas):
        self.editions = defaultdict(list)
        for edition in editions:
            self.editions[edition["sha256"]].append(edition)
        self.cache = DocumentCache()
        self.cas = ContentStore(cas)

    @lru_cache(maxsize=None)
    def pages(self, digest):
        if not any(entry["kind"] == "pdf" for entry in self.editions[digest]):
            return ()
        try:
            return self.cache.pdf(self.cas.read(digest), digest).pages
        except (DocumentError, OSError, IntegrityError):
            return ()

    def sources(self, project, refs, selected):
        exact = {sha for sha, _ in refs if self.pages(sha)}
        paired = {sha for sha, entries in self.editions.items()
                  if any(project in edition["project_ids"] and edition["kind"] == "pdf" for edition in entries)}
        return sorted(exact | paired | ({selected} if selected else set()))

    def witness(self, digest, page, text):
        pages = self.pages(digest)
        if 0 < page <= len(pages) and text and " ".join(text.split()) in " ".join(pages[page - 1].split()):
            return {"source_sha256": digest, "physical_page": page, "quote": " ".join(text.split())}
        return None

    @lru_cache(maxsize=512)
    def operand_leads(self, digest, role):
        pattern = _LABELS.get(role)
        if not pattern and role.endswith("_ppm"):
            pattern = re.compile(r"(?<!\w)" + re.escape(role.removesuffix("_ppm")) + r"(?![A-Za-z0-9])", re.I)
        if pattern is None:
            return []
        results = []
        # Report only actual source label/unit lines. Occurrence alone proves no value or scope.
        for page, native in enumerate(self.pages(digest), 1):
            for line in native.splitlines():
                text = " ".join(line.split()).translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
                if pattern.search(text) and (role in {"ore_mt", "grade"} or len(text) <= 320):
                    results.append({"source_sha256": digest,"physical_page": page, "quote": " ".join(line.split())})
                    break
        return results


def _formula_row(row, old, refs, selected, raster, survey):
    project, column = census_cell_key(row)
    method = old.get("v2_method") or ""
    formula, operands = _operands(column, method)
    measurements = selected.get(project, {})
    native = {role: x for role, x in measurements.items() if x["value_origin"].startswith("FORMAL_")}
    digest = native.get("ore_mt", {}).get("source_sha256")
    available = {role: {"observation_id": native[role]["observation_id"], "source_sha256": native[role]["source_sha256"],
                        "scope_id": native[role]["scope_id"], "locator": native[role]["locator"]}
                 for role in operands if role in native}
    absent = [role for role in operands if role not in available]
    sources = survey.sources(project, refs, digest)
    searches = [{"source_sha256": sha, "physical_page_ranges": _page_spans(len(survey.pages(sha)))}
                for sha in sources]
    leads = {role: [lead for sha in sources for lead in survey.operand_leads(sha, role)[:2]][:12] for role in absent}
    if method in _NO_POLICY:
        route = "NEEDS_DECISION"
    elif raster and any(item["source_sha256"] == digest and item["table_role"] == "RESOURCE_ESTIMATE" for item in raster):
        route = "RECOVERABLE_OCR"
    elif any(lead["source_sha256"] == digest for items in leads.values() for lead in items):
        route = "RECOVERABLE_SAME_SOURCE"
    elif any(leads.values()):
        route = "RECOVERABLE_OTHER_EDITION"
    elif digest and survey.pages(digest) and not raster and all(role in _LABELS or role.endswith("_ppm") for role in absent):
        route = "NOT_REPORTED"
    else:
        route = "UNRESOLVED_EVIDENCE"
    return {"project_id": project, "column_id": column, "formula_id": formula, "route": route,
            "frozen_gate": row["blocking_gate"], "historical_method_reference": method, "missing_operands": absent,
            "formal_inputs": available, "selected_estimate_source_sha256": digest, "source_label_leads": leads,
            "citation_addresses": sorted(refs), "searched_sources": searches, "raster_table_review": raster,
            "establishes_disclosure_absence": False}


def _scope_row(row, old, refs, project, survey):
    route = _scope_route(row["column_id"], old)
    sources = survey.sources(project.project_id, refs, None)
    matched, company, tenements, shared = [], [], [], []
    for sha in sources:
        editions = survey.editions[sha]
        if any(len(edition["project_ids"]) > 1 for edition in editions):
            shared.append(sha)
        for number, page in enumerate(survey.pages(sha), 1):
            # Binding requires local context, so retain the original physical line.
            for line in page.splitlines():
                quote = " ".join(line.split())
                exact = any(_mentions(quote, alias) for alias in index_scope_aliases(project) if len(alias) >= 4)
                if exact and len(matched) < 12:
                    matched.append({"source_sha256": sha,"physical_page": number,"quote": quote})
                if exact and _TENEMENT.search(quote) and len(tenements) < 12:
                    tenements.append({"source_sha256": sha,"physical_page": number,"quote": quote,
                                      "identifier": _TENEMENT.search(quote)[0]})
                if not exact and number == 1 and project.developer and len(company) < 6 and _mentions(quote, project.developer):
                    company.append({"source_sha256": sha,"physical_page": number,"quote": quote})
    kind = ("TENEMENT" if tenements else "MULTI_PROJECT_SOURCE" if shared else "ALIAS" if matched
            else "COMPANY_LEVEL" if company and route.startswith("issuer_status") else "OTHER")
    return {"project_id": project.project_id, "column_id": row["column_id"], "assignment": kind, "route": route,
            "needed_evidence": _ROUTE_REQUIREMENTS[route], "frozen_gate":row["blocking_gate"], "citation_addresses":sorted(refs),
            "sources_examined": sources, "local_mentions": matched, "tenement_mentions": tenements,
            "company_mentions": company, "multi_project_sources": shared}


def scan_census_inputs(docs, registry_path, manifest_path, assets, census):
    docs, cas = Path(docs), Path(assets)
    summary = json.loads((docs / "round_summary_r88.json").read_bytes())
    ledger_input = Path(census)
    ledger_sha = sha256(ledger_input.read_bytes()).hexdigest()
    if ledger_sha != summary["verification"]["scientific_rebuild"]["verified_scientific_artifacts"]["census/cell_status.csv"]:
        raise ValueError("Census diagnostic requires the frozen R88 cell status")
    roles = {"ore_mt": "ore_mt", "treo_grade_pct": "grade", "contained_treo_kt": "contained_treo_kt"}
    selected = defaultdict(dict)
    with ledger_input.open(encoding="utf-8", newline="") as stream:
        for item in csv.DictReader(stream):
            if item["column_id"] in roles:
                selected[item["project_id"]][roles[item["column_id"]]] = item
    projects = {entry.project_id: entry for entry in load_registry(registry_path).projects}
    forecast = json.loads((docs / "blocker_forecast_r88.json").read_bytes())
    old = {census_cell_key(row): row for row in receipt_csv(docs / "v2_replay_r85_reclassified_v1.csv.gz")}
    archive_path = docs / "ocr_gate_attribution_r88_v1.tar.gz"
    if sha256(archive_path.read_bytes()).hexdigest() != summary["evidence"]["sha256"]:
        raise ValueError("R88 OCR archive failed its SHA-256 check")
    with open_tar(archive_path) as archive:
        raster_rows = json.loads(archive.extractfile("visual-review.json").read())["reviews"]
        reviewed = json.loads(decompress(archive.extractfile("evidence-census.json.gz").read()))
    rasters = defaultdict(list)
    for image in raster_rows:
        if image["classification"] == "RASTER_TABLE":
            rasters[image["source_sha256"], image["physical_page"]].append(image)
    r88_citations = {census_cell_key(row): row["citations"] for row in reviewed["reachability"]}
    manifest = Path(manifest_path).read_bytes()
    manifest_sha = sha256(manifest).hexdigest()
    if manifest_sha != reviewed["source_manifest_sha256"]:
        raise ValueError("R89 diagnostic source inventory differs from R88")
    survey = CensusSourceSurvey(json.loads(manifest)["editions"], cas)
    formula_rows, scope_rows = [], []
    for row in frozen_blockers(docs, forecast):
        key = census_cell_key(row)
        if row["blocking_reason"] not in {FORMULA_REASON, SCOPE_REASON}:
            continue
        history = old.get(key, {})
        refs = row_citations(history, row)
        if row["blocking_reason"] == FORMULA_REASON:
            raster = [image for pair in r88_citations.get(key, []) for image in rasters[tuple(pair)]]
            item = _formula_row(row, history, refs, selected, raster, survey)
            formula_rows.append(item)
        else:
            item = _scope_row(row, history, refs, projects[key[0]], survey)
            scope_rows.append(item)
        item["project_name"] = projects[key[0]].name
    if (len(formula_rows), len(scope_rows)) != (177, 163):
        raise ValueError("R89 frozen worklist counts differ")
    dependants = Counter((r["project_id"], operand) for r in formula_rows for operand in r["missing_operands"])
    for row in formula_rows:
        row["dependent_targets_upper_bound"] = {operand: dependants[row["project_id"], operand]
                                                for operand in row["missing_operands"]}
    return {"schema": "census-input-scope-diagnosis-v1", "source_manifest_sha256": manifest_sha,
            "baseline_cell_status_sha256": ledger_sha, "formula_cells": formula_rows, "scope_cells": scope_rows}
