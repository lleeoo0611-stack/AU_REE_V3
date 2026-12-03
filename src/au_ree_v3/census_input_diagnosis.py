"""Identify missing operands and Project attribution in the frozen Census worklist."""

from collections import Counter, defaultdict
import csv
from dataclasses import replace
from functools import lru_cache
from gzip import decompress
from hashlib import sha256
import json
from pathlib import Path
import re
from tarfile import open as open_tar
from zoneinfo import ZoneInfo

from .census_applicability import applies_to, review_applicability
from .census_composition_formulas import (
    BY_GROUP, BY_ID, REGISTRY_V2_SHA256, historical_recipe, required_candidate_operands,
)
from .documents import DocumentCache, DocumentError
from .development import bind_native_quote
from .contracts import ContractViolation
from .contracts.temporal import evaluate_temporal
from .fresh_research import verify_source_manifest
from .government_title_editions import review_title_editions, verify_native_title_scope
from .issuer_status import index_scope_aliases
from .native_table_discovery import discover_page_rows
from .ocr_evidence_census import census_cell_key, frozen_blockers, receipt_csv, row_citations
from .project_scope_evidence import discover_original_scope_aliases, discover_project_sections, verify_registered_scope
from .project_attributes import review_attributes, validate_attribute_cell
from .resource_statement_binding import discover_first_publication_witness, first_publication_upper_bound
from .resource_measurements import PRINTED_PRECISION_EVIDENCE
from .resource_statement_qualifiers import bind_statement_qualifiers, discover_cited_estimate_dates
from .resource_statement_text import registered_resource_scope
from .registry import load_registry
from .sources import ContentStore, IntegrityError, validate_edition_proofs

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
    def __init__(self, editions, cas, *, research_timezone=None):
        self.editions = defaultdict(list)
        self.editions_by_capture = {}
        for edition in editions:
            self.editions[edition["sha256"]].append(edition)
            if capture := edition.get("receipt_sha256"):
                self.editions_by_capture[capture] = edition
        self.research_timezone = research_timezone
        self.cache = DocumentCache()
        self.cas = ContentStore(cas)

    @lru_cache(maxsize=None)
    def document(self, digest):
        if not any(entry["kind"] == "pdf" for entry in self.editions[digest]):
            return None
        try:
            return self.cache.pdf(self.cas.read(digest), digest)
        except (DocumentError, OSError, IntegrityError):
            return None

    def pages(self, digest):
        document = self.document(digest)
        return document.pages if document else ()

    @lru_cache(maxsize=None)
    def native_rows(self, digest, *, include_classified=False):
        document = self.document(digest)
        if document is None:
            return ()
        return tuple(row for page in range(1, len(document.pages) + 1)
                     for row in discover_page_rows(document, page=page, include_classified=include_classified))

    @lru_cache(maxsize=128)
    def resource_rows(self, digest, project):
        return tuple(survey_resource_rows(self, digest, project))

    @lru_cache(maxsize=64)
    def date_candidates(self, digest):
        return tuple(discover_cited_estimate_dates(self.document(digest)))

    @lru_cache(maxsize=32)
    def readable_pages(self, digest):
        document = self.document(digest)
        if document is None:
            return ()
        try:
            import pymupdf
        except ImportError:
            return ()
        with pymupdf.open(stream=self.cas.read(digest), filetype="pdf") as original:
            if len(original) != len(document.pages):
                return ()
            # A native text layer may be just a cover, caption, or footer on an
            # image table. Exclude every page with an unresolved raster region.
            return tuple(i for i, page in enumerate(original, 1)
                         if document.pages[i - 1].strip() and not page.get_image_info())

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


def frozen_data_gap_rows(docs):
    """Recover the R101 keys from the frozen ledger and its recorded amendments."""
    def load(number):
        return json.loads((docs / f"blocker_forecast_r{number}.json").read_bytes())

    rows = {census_cell_key(row): row for row in frozen_blockers(docs, load(88))}
    for number in (89, 90, 99, 101):
        for key in load(number)["resolved_cells_this_round"]:
            rows.pop(tuple(key), None)
    for project, column in load(91)["newly_blocked_keys"]:
        rows[project, column] = {**rows.get((project, column), {}), "project_id": project, "column_id": column,
                                 "blocking_reason": "CURRENT_LISTING_STATUS_NOT_ESTABLISHED",
                                 "blocking_gate": "VALIDATION"}
    forecast = load(101)
    if Counter(row["blocking_reason"] for row in rows.values()) != {
        item["blocking_reason"]: item["cells"] for item in forecast["blocking_reasons"]
    }:
        raise ValueError("Reconstructed blocker keys differ from the frozen R101 forecast")
    data_gaps = {item["blocking_reason"] for item in forecast["blocking_reasons"] if item["category"] == "DATA_GAP"}
    return [rows[key] for key in sorted(rows) if rows[key]["blocking_reason"] in data_gaps]


def survey_resource_rows(survey, digest, project):
    """Return physically replayed rows attributed to the exact registered resource scope."""
    document = survey.document(digest)
    for row in survey.native_rows(digest):
        caption = row.cells[0].caption
        scope = registered_resource_scope({"caption_anchors": [anchor.to_dict() for anchor in caption]}, project)
        if scope is None:
            continue
        quote = document.locate(row.physical_page, line=row.row_line).text
        try:
            qualifiers = bind_statement_qualifiers(document, caption, physical_page=row.physical_page,
                                                   row_line=row.row_line, row_text=quote,
                                                   reviewed=survey.date_candidates(digest))
        except (DocumentError, ValueError):
            continue
        yield {"source_sha256": digest, "physical_page": row.physical_page, "locator": row.row_locator,
               "quote": " ".join(quote.split()), "scope": scope.text, "caption": caption,
               "variables": sorted({cell.variable for cell in row.cells if cell.variable}),
               "roles": qualifiers["roles"]}


def disclosure_absence(document, scoped_rows, missing, species, *, readable_pages):
    """An absent species needs complete text coverage and a located target statement."""
    if not scoped_rows or not missing or document is None:
        return ()
    if set(readable_pages) != set(range(1, len(document.pages) + 1)):
        return ()
    text = "\n".join(document.pages).translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
    absent = []
    for role in missing:
        name = role.removesuffix("_ppm")
        if not role.endswith("_ppm") or name not in species:
            continue
        # A short elemental symbol or a chemically different oxide also precludes
        # a negative claim. Such a mention must be adjudicated as a possible lead.
        if re.search(species[name], text, re.I) is None:
            absent.append(role)
    return tuple(absent)


def _exact_markers(survey, project, historical, refs):
    markers = tuple(sorted(set(json.loads(historical.get("v2_markers") or "[]"))))
    reports = []
    for digest, page in sorted(refs):
        document = survey.document(digest)
        if not document or page > len(document.pages):
            continue
        edition = next((e for e in survey.editions[digest] if project.project_id in e["project_ids"]), None)
        if edition is None:
            continue
        anchors = []
        for marker in markers:
            if not marker.strip():
                continue
            try:
                anchor = bind_native_quote(document, edition["source_key"], page, marker, "CENSUS_CELL_LOCATION")
            except DocumentError:
                continue
            anchors.append(anchor.to_dict())
        literal = historical.get("v2_value", "").strip()
        identifying = any(
            (literal and _mentions(proof["quote"], literal))
            or any(_mentions(proof["quote"], name) for name in index_scope_aliases(project) if len(name) >= 4)
            for proof in anchors
        )
        reports.append({"source_sha256": digest, "physical_page": page, "distinct_markers": len(anchors),
                        "candidate_markers": len(markers), "location_replayed": len(anchors) >= 2 and identifying,
                        "anchors": anchors})
    return reports


@lru_cache(maxsize=256)
def _source_timing(survey, digest, cutoff, timezone, project_id):
    for edition in survey.editions[digest]:
        if project_id not in edition["project_ids"]:
            continue
        try:
            proofs = validate_edition_proofs(survey.cas, edition, timezone)
        except (OSError, ValueError, KeyError):
            continue
        common = {"source_sha256": digest, "cutoff": cutoff, "acquired_at": edition["acquired_at"],
                  "reacquired_at": edition["reacquired_at"], "evidence": proofs}
        if evaluate_temporal(observation_role="DOCUMENT", **common).status == "ELIGIBLE":
            return edition, proofs, common
    return None


def _estimate_dates(survey, project, rows, cutoff, timezone):
    reports = []
    for row in rows:
        digest = row["source_sha256"]
        page = row["physical_page"]
        timing = _source_timing(survey, digest, cutoff, timezone, project.project_id)
        if timing is None:
            continue
        _, proofs, common = timing
        date_role = row["roles"]["ESTIMATE_EFFECTIVE_DATE"]
        printed = date_role["value"]
        if date_role["status"] == "CONFLICT":
            reports.append({"status": "CONFLICT", "source_sha256": digest, "physical_page": page, "locator": row["locator"],
                            "witnesses": date_role["witnesses"]})
            continue
        if printed:
            decision = evaluate_temporal(effective_date=printed["date"], **common)
            reports.append({"status": decision.status, "source_sha256": digest, "physical_page": page, "locator": row["locator"],
                            "effective_date": printed["date"], "witnesses": date_role["witnesses"],
                            "temporal_decision": decision.to_dict()})
            continue
        public_days = sorted({proof.public_on for proof in proofs if proof.kind in {
            "ARCHIVED_PUBLIC_CAPTURE", "PUBLISHER_EDITION_RECORD",
        }})
        if not public_days:
            continue
        day = public_days[0]
        for alias in index_scope_aliases(project):
            document = survey.document(digest)
            original = discover_first_publication_witness(document, alias, day)
            bound = first_publication_upper_bound(document, {"publication_date": day, "first_publication": original},
                                                   row["caption"], effective_date=None)
            if bound:
                decision = evaluate_temporal(publication_date=day, historical_date_upper_bound=day, **common)
                reports.append({"status": decision.status, "source_sha256": digest, "physical_page": page, "locator": row["locator"],
                                "effective_date": None, "upper_bound": day, "rule": "C-8", "witnesses": bound,
                                "temporal_decision": decision.to_dict()})
                break
    return reports


_TASKS = {
    SCOPE_REASON: "T1", FORMULA_REASON: "T2", "VALUE_NOT_REPORTED": "T2", "ESTIMATE_DATE_UNBOUND": "T3",
    "NO_VERIFIED_MINE_OR_DEPOSIT_POINT": "T4", "CHEMICAL_BASIS_UNBOUND": "T5", "MATERIAL_BASIS_UNBOUND": "T5",
    "EVIDENCE_UNBOUND": "T6", "SOURCE_NOT_ACQUIRED": "T7", "SOURCE_INDEX_UNBOUND": "T7",
    "NO_ISSUER_ANNOUNCEMENT": "T7",
}
_REQUIREMENTS = {
    "T1": ("exact_project_or_deposit", "same_section_and_purpose"),
    "T3": ("original_estimate_date_or_c8_same_edition_first_publication",),
    "T4": ("official_site_and_title_geometry_or_verified_g15_title_group",),
    "T5": ("same_table_chemical_species_and_material_denominator",),
    "T6": ("two_unique_original_markers_including_the_target_value_or_name",),
    "T7": ("exact_source_edition_or_verified_issuer_index_for_the_column_purpose",),
    "T8": ("verified_source_and_governed_purpose_projection",),
}


def _census_rows_for_sources(survey, project, sources):
    return [row for digest in sources for row in survey.resource_rows(digest, project)]


def _resource_details(rows, roles):
    return [{key: row[key] for key in ("source_sha256", "physical_page", "locator", "quote", "scope", "variables")}
            | {"qualifiers": {role: row["roles"][role] for role in roles}} for row in rows]


def _scope_checks(survey, project, sources, cutoff, timezone, tenement_anchors, known_aliases, official_titles, projects):
    titles, aliases, attempted, sections = [], [], [], []
    for digest in sources:
        document = survey.document(digest)
        if document is None:
            continue
        attempted.append(digest)
        if not (timing := _source_timing(survey, digest, cutoff, timezone, project.project_id)):
            continue
        edition = timing[0]
        for entry in tenement_anchors:
            if (entry["source_sha256"], entry["project_id"]) == (digest, project.project_id):
                try:
                    titles.append(verify_registered_scope(document, edition, project, entry, "tenements").to_dict())
                except DocumentError:
                    continue
        for entry in known_aliases:
            if (entry["source_sha256"], entry["project_id"]) == (digest, project.project_id):
                try:
                    verify_registered_scope(document, edition, project, entry, "aliases")
                except DocumentError:
                    continue
                aliases.append(entry)
        aliases.extend(discover_original_scope_aliases(document, edition, project, (
            project.name, *index_scope_aliases(project),
        )))
        if len(edition["project_ids"]) > 1:
            neighbors = [name for pid in edition["project_ids"] if pid != project.project_id
                         for name in index_scope_aliases(projects[pid])]
            names = [project.name, *index_scope_aliases(project),
                     *(entry["name"] for entry in aliases if entry["source_sha256"] == digest)]
            sections.extend(discover_project_sections(document, edition["source_key"], names, neighbors))
    return {"attempted_sources": attempted, "issuer_tenement_mentions": titles, "official_title_checks": official_titles,
            "original_aliases": aliases, "matched_project_sections": sections, "resource_section_rows": _resource_details(
                _census_rows_for_sources(survey, project, sources), (),
            )}


def _species_patterns():
    vocab = json.loads(Path(__file__).with_name("semantic_vocabulary_v1.json").read_bytes())
    names = {"La": "lanthanum", "Ce": "cerium", "Pr": "praseodymium", "Nd": "neodymium", "Sm": "samarium",
             "Eu": "europium", "Gd": "gadolinium", "Tb": "terbium", "Dy": "dysprosium", "Ho": "holmium",
             "Er": "erbium", "Tm": "thulium", "Yb": "ytterbium", "Lu": "lutetium", "Y": "yttrium"}
    variants = defaultdict(list)
    for formula in vocab["oxide_species"]:
        symbol = re.match(r"[A-Z][a-z]?", formula)[0]
        if symbol in names:
            variants[symbol].append(r"\s*".join(map(re.escape, formula)))
    return {formula.lower(): rf"(?<![\w])(?:{'|'.join([symbol, names[symbol], *variants[symbol]])})(?![\w])"
            for formula in vocab["oxide_species"] if (symbol := re.match(r"[A-Z][a-z]?", formula)[0]) in names}


def _formula_disposition(survey, project, work, source_rows, selected, species):
    formula, required = work["formula_id"], work["required_items"]
    native = selected.get(project.project_id, {})
    missing = [role for role in required if role not in native]
    ore = native.get("ore_mt", {})
    digest = ore.get("source_sha256")
    same_sha = [row for row in source_rows if row["source_sha256"] == digest]
    locator = ore.get("locator", "").split(";", 1)[0].split(", columns ", 1)[0]
    exact = [row for row in same_sha if row["locator"] == locator]
    document = survey.document(digest) if digest else None
    # Retain all positive leads, including a named species in a different
    # row or basis. They cannot be used to derive a selected Census value.
    leads = {role: [item for item in survey.operand_leads(digest, role)[:8]] for role in missing} if digest else {}
    readable = survey.readable_pages(digest) if exact else ()
    proven_absent = disclosure_absence(document, exact, missing, species, readable_pages=readable)
    conflicts = {role: native[role][PRINTED_PRECISION_EVIDENCE] for role in required if role in native
                 and native[role].get(PRINTED_PRECISION_EVIDENCE, {}).get("selected_reading", False) is None}
    conflicts.update({role: item for role, item in native.get("_held", {}).items() if role in required})
    return {"formula": formula, "missing_operands": missing, "selected_source_sha256": digest,
            "formula_covers_target_column": work["column_id"] in BY_ID[formula].outputs if formula in BY_ID else False,
            "selected_scope_id": ore.get("scope_id"), "selected_statement_id": ore.get("statement_id"),
            "governed_operand_ids": {role: native[role].get("observation_id") for role in required if role in native},
            "governed_operand_conflicts": conflicts,
            "same_edition_rows": _resource_details(same_sha, ("CUTOFF", "MATERIAL_BASIS", "CHEMICAL_SPECIES")),
            "same_edition_label_leads": leads, "selected_row_relocated": bool(exact),
            "same_row_candidate_operands": sorted({role for row in exact for role in row["variables"] if role in missing}),
            "selected_edition_physical_pages": len(document.pages) if document else 0,
            "readable_native_pages": len(readable), "species_proven_absent": proven_absent}


def _work_row(survey, row, historical, selected):
    project, column = census_cell_key(row)
    reason = row["blocking_reason"]
    task = _TASKS.get(reason, "T8")
    formula, required = _operands(column, historical.get("v2_method", "")) if task == "T2" else (None, _REQUIREMENTS[task])
    refs = row_citations(historical, row)
    selected_edition = selected.get(project, {}).get("ore_mt", {}).get("source_sha256")
    sources = sorted({sha for sha, _ in refs}
                     | set(survey.sources(project, refs, selected_edition))
                     | set(json.loads(historical.get("v2_source_sha256") or "[]")))
    return {"project_id": project, "column_id": column, "task": task,
            "blocking_reason": reason, "blocking_gate": row["blocking_gate"], "source_sha256": sources,
            "original_citations": sorted(refs), "formula_id": formula, "required_items": required}


def _check_cell(task, work, context):
    survey, project = (context[name] for name in ("survey", "project"))
    cutoff, timezone = context["cutoff"], context["timezone"]
    project_id = project.project_id
    if task == "T1":
        return context["scope"][project_id]
    if task == "T2":
        return _formula_disposition(survey, project, work, context["resource_rows"],
                                    context["selected"], context["species"])
    if task == "T3":
        return {"date_checks": _estimate_dates(survey, project, context["resource_rows"], cutoff, timezone),
                "policy": "C-8"}
    if task == "T4":
        return context["geography"].get(project_id, {})
    if task == "T5":
        return {"basis_checks": _resource_details(context["resource_rows"],
                                                  ("CHEMICAL_SPECIES", "MATERIAL_BASIS", "GRADE_DENOMINATOR"))}
    if task == "T6":
        return {"marker_checks": _exact_markers(survey, project, context["historical"], work["original_citations"])}
    if task == "T7":
        if work["blocking_reason"] == "SOURCE_NOT_ACQUIRED":
            return {"missing_historical_editions": [sha for sha in json.loads(
                context["historical"].get("v2_source_sha256") or "[]") if survey.document(sha) is None],
                    "historical_url": context["historical"].get("v2_source_url", "")}
        return {"h16_column_applicable": applies_to(context["definitions"][work["column_id"]]),
                "issuer_index_review": context["applicability"][project_id]}
    return {"governed_attribute_checks": context["attributes"].get(project_id, ()),
            "replayed_resource_rows": _resource_details(context["resource_rows"], ("ESTIMATE_EFFECTIVE_DATE",))}


def _eligible_attribute_cells(cells, attributes, work_keys, baseline):
    incomplete = {row["project_id"] for row in attributes["cases"] if row.get("verdict") == "SOURCE_UNAVAILABLE"}
    passed = {}
    for key, cell in cells.items():
        if key not in work_keys or key[0] in incomplete or baseline[key]:
            continue
        try:
            validate_attribute_cell({**cell, "project_id": key[0], "column_id": key[1]})
        except ContractViolation as error:
            attributes["cases"].append({"project_id": key[0], "verdict": "FAIL", "source_sha256": cell["source_sha256"],
                                        "detail": str(error), "column_id": key[1]})
            continue
        passed[key] = cell
    return passed


def _available_attributes(settings, registry, manifest, manifest_sha, receipt, assets, release_id, selections):
    inputs = (registry, manifest, manifest_sha, receipt, assets, release_id)
    try:
        return review_attributes(settings, *inputs, resource_selections=selections), None
    except FileNotFoundError as error:
        digest = Path(error.filename).name if error.filename else ""
        if not settings.issuer_status_path or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise
        partial = review_attributes(replace(settings, issuer_status_path=None), *inputs, resource_selections=selections)
        return partial, digest


def survey_frozen_data_gaps(*, docs, settings, registry, manifest, manifest_sha, assets, baseline, selected,
                            definitions, geography, government_cells, tenement_anchors, known_aliases, title_spec):
    """Run the existing, purpose-specific evidence checks over one immutable cohort."""
    cutoff, timezone = manifest["cutoff"], ZoneInfo(manifest["timezone"])
    release_id = json.loads((docs / "blocker_forecast_r101.json").read_bytes())["release_id"]
    survey = CensusSourceSurvey(manifest["editions"], assets)
    receipt = verify_source_manifest(settings, manifest, registry, survey.cas)
    historical = {census_cell_key(row): row for row in receipt_csv(docs / "v2_replay_r85_reclassified_v1.csv.gz")}
    projects = {project.project_id: project for project in registry.projects}
    worklist = [_work_row(survey, row, historical.get(census_cell_key(row), {}), selected) for row in frozen_data_gap_rows(docs)]
    resource_selections = {pid: row.get("ore_mt") for pid, row in selected.items() if row.get("ore_mt")}
    (cells, attribute_receipt), missing_index = _available_attributes(
        settings, registry, manifest, manifest_sha, receipt, assets, release_id, resource_selections,
    )
    verified_cells = _eligible_attribute_cells(cells, attribute_receipt, {census_cell_key(row) for row in worklist},
                                               baseline) | government_cells
    attributes = defaultdict(list)
    for row in attribute_receipt["cases"]:
        attributes[row["project_id"]].append({k: row[k] for k in (
            "case_id", "source_sha256", "page", "verdict", "reason", "selection", "detail", "column_id",
        ) if k in row})
    applicable, index_receipt = review_applicability(settings, registry, manifest, manifest_sha, receipt, assets, cells,
                                                    resource_selections)
    index_results = {row["project_id"]: {**row, "missing_exchange_directory_object": missing_index}
                     for row in index_receipt["rows"]}
    source_groups = {census_cell_key(row): tuple(row["source_sha256"]) for row in worklist}
    scope_sources = defaultdict(set)
    for row in worklist:
        if row["task"] == "T1":
            scope_sources[row["project_id"]].update(row["source_sha256"])
    known_editions = {edition["receipt_sha256"]: edition for edition in manifest["editions"]}
    verified_captures = set(receipt["verified_capture_sha256"])
    def resolve_title(binding, _title, project):
        return verify_native_title_scope(binding, project, known_editions, verified_captures, survey.cas, survey.cache)

    official_titles = review_title_editions(title_spec, settings, projects, resolve_title, survey.cas)
    scope = {pid: _scope_checks(survey, projects[pid], sorted(sources), cutoff, timezone, tenement_anchors,
                                known_aliases, official_titles.get(pid, ()), projects)
             for pid, sources in sorted(scope_sources.items())}
    species, dispositions = _species_patterns(), []
    for row in worklist:
        key = census_cell_key(row)
        project, sources = projects[key[0]], source_groups[key]
        resource_rows = _census_rows_for_sources(survey, project, sources) if row["task"] in {"T2", "T3", "T5", "T8"} else ()
        context = {"survey": survey, "project": project, "sources": sources, "cutoff": cutoff, "timezone": timezone,
                   "scope": scope, "resource_rows": resource_rows, "selected": selected, "species": species,
                   "historical": historical.get(key, {}), "geography": geography, "definitions": definitions,
                   "applicability": index_results, "attributes": attributes}
        details = _check_cell(row["task"], row, context)
        details["checked_original_sha256"] = [digest for digest in sources if survey.document(digest) is not None]
        details["required_unavailable_sha256"] = [digest for digest, _ in row["original_citations"]
                                                  if survey.document(digest) is None]
        dispositions.append(_disposition(row, key, details, baseline, verified_cells, applicable))
    return worklist, dispositions, receipt


def _disposition(row, key, details, baseline, verified, applicable):
    reason = row["blocking_reason"]
    gate = row["blocking_gate"]
    result = "OUT_OF_SCOPE" if reason == "SOURCE_NOT_ACQUIRED" else "STILL_BLOCKED"
    cell = None
    if baseline[key]:
        details["retained_candidate_baseline_value"] = baseline[key]
    elif key in verified and result != "OUT_OF_SCOPE":
        result, cell = "RESOLVED", verified[key]
    elif details.get("h16_column_applicable") and key[0] in applicable:
        result, reason = "RECLASSIFIED", "NOT_APPLICABLE"
        details["applicability_evidence"] = applicable[key[0]]
    elif reason == FORMULA_REASON and details.get("governed_operand_conflicts"):
        gate, reason = "VALIDATION", "ROUNDING_CONFLICT"
    elif row["blocking_reason"] == FORMULA_REASON and details.get("species_proven_absent"):
        result, reason = "RECLASSIFIED", "VALUE_NOT_REPORTED"
    elif reason == FORMULA_REASON and details.get("missing_operands") == []:
        gate, reason = "CENSUS_PROJECTION", "NO_APPROVED_SELECTION"
    elif any(check["location_replayed"] for check in details.get("marker_checks", ())):
        gate, reason = "VALIDATION", "NO_APPROVED_SELECTION"
    elif not key[1].startswith("development_") and any(
        check["status"] == "ELIGIBLE" and (check["source_sha256"], check.get("physical_page")) in row["original_citations"]
        for check in details.get("date_checks", ())
    ):
        # The date evidence is independent of the JORC, cutoff and operand selection.
        gate, reason = "VALIDATION", "NO_APPROVED_SELECTION"
    return {"project_id": key[0], "column_id": key[1], "task": row["task"], "result": result,
            "blocking_gate": None if result in {"RECLASSIFIED", "RESOLVED"} else gate,
            "blocking_reason": None if result == "RESOLVED" else reason, "new_cell": cell, "evidence": details}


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
