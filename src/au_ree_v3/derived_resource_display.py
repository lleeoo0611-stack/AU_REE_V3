"""Replay source-bound arithmetic into a candidate-only Census evidence preview."""

from decimal import Decimal
import re

from .comparability import TOTAL_REO_15
from .derivations import FORMULA_REGISTRY_SHA256, registered_formula
from .development import bind_native_quote, reported_calendar_date
from .observations import digest, exact_value
from .resource_statement_text import reported_treo_species
from .resource_statement_qualifiers import qualifier_display_context

RULE = "derived-contained-treo-preview-v1"
ROLE = "DERIVED_RESOURCE"
COLUMN = "contained_treo_kt"
_DRY_TONNAGE = re.compile(r"Tonnages? (?:are|is) (?:estimated|reported) on a dry basis\.", re.I)
_JORC_CONTINUATION = re.compile(r"CRITERIA\s+JORC CODE EXPLANATION\s+COMMENTARY", re.I)


def _original_anchor(document, edition, spec, role):
    return bind_native_quote(document, edition["source_key"], spec["page"], spec["quote"], role)


def _rounding_digits(token, value):
    # An integer's trailing zeros alone do not evidence a significant digit.
    return len(value.as_tuple().digits if "." in token else value.normalize().as_tuple().digits)


def _amounts(mass, grade, formula):
    raw_mass, raw_grade = (entry["value_anchor"]["text"] for entry in (mass, grade))
    mass_value, grade_value = exact_value(raw_mass), exact_value(raw_grade)
    if mass_value <= 0 or grade_value <= 0:
        raise ValueError("Candidate TREO arithmetic requires positive original inputs")
    nominal = mass_value * grade_value * Decimal(formula.factor)
    digits = min(_rounding_digits(raw_mass, mass_value), _rounding_digits(raw_grade, grade_value))
    approximate = nominal.quantize(Decimal(1).scaleb(nominal.adjusted() - digits + 1))
    return format(nominal, "f"), format(approximate, "f")


def _joined_inputs(spec, statements, editions, review):
    mass_id, grade_id = spec["input_candidate_ids"]
    mass, grade = (statements.positions[key] for key in (mass_id, grade_id))
    formula = registered_formula(spec["formula_id"])
    if (mass["statement_id"] != grade["statement_id"] or formula is None
            or (mass["variable"], mass["native_unit"]) != ("ore_mt", "Mt")
            or (grade["variable"], grade["native_unit"], grade["chemical_basis"]) != ("grade", formula.grade_unit, "TREO")):
        raise ValueError("Candidate derivation inputs do not bind the same resource statement and registered formula")
    statement = statements.rows[mass["statement_id"]]
    edition = editions[spec["source_capture_sha256"]]
    cutoff = qualifier_display_context(statement["qualifiers"])
    project, source = statement["project_id"], statement["source_sha256"]
    known = {(entry["context"].get("candidate_id"), entry["locator"])
             for entry in review if entry["project_id"] == project and entry["source_sha256"] == source
             and entry["source_capture_sha256"] == edition["receipt_sha256"]}
    if (project != spec["project_id"] or source != edition["sha256"] or project not in edition["project_ids"]
            or statement["scope"] != spec["caption"] or statement["row_label"] != spec["row_label"]
            or statement["context"].get("reported_resource_category") != spec["reported_resource_category"]
            or cutoff.get("reported_cutoff") != spec["reported_cutoff"]
            or edition["temporal_decision"]["status"] != "ELIGIBLE"
            or not {(mass_id, mass["value_anchor"]["locator"]), (grade_id, grade["value_anchor"]["locator"])} <= known):
        raise ValueError("Candidate derivation requires the exact eligible capture and source-bound resource scope")
    return statement, edition, mass, grade, formula


def _original_context(spec, statement, edition, document):
    cover, dry, section, chemistry = (
        _original_anchor(document, edition, spec[field], role) for field, role in (
            ("publication", "ISSUER_PUBLICATION_DATE"), ("tonnage_basis", "DRY_RESOURCE_TONNAGE"),
            ("jorc_section", "RESOURCE_MOISTURE_SECTION"), ("chemical_basis", "TREO_COMPOSITION"),
        )
    )
    date_token = spec["publication"]["date_token"]
    published = reported_calendar_date(date_token)
    dry_line = next((line for line in document.pages[dry.page - 1].splitlines() if dry.quote in line), "")
    if (cover.page != 1 or date_token not in cover.quote or "ASX Announcement" not in cover.quote
            or len(published) != 10 or published > edition["temporal_decision"]["cutoff"]
            or not statement["physical_page"] == chemistry.page < section.page < dry.page
            or not section.quote.startswith("Section 3 Estimation and Reporting of Mineral Resources")
            or not _DRY_TONNAGE.fullmatch(dry.quote) or not dry_line.lstrip().startswith("Moisture ")
            or not all(_JORC_CONTINUATION.search(document.pages[page - 1]) for page in range(section.page, dry.page + 1))
            or set(reported_treo_species((chemistry.quote,))) != set(TOTAL_REO_15)
            or (edition["publication_date"] is not None and edition["publication_date"] != published)):
        raise ValueError("Candidate derivation original date, dry resource basis or TREO composition did not replay")
    return published, {
        "reported_publication_locator": cover.locator,
        "tonnage_basis": "DRY_IN_SITU_RESOURCE_TONNAGE", "tonnage_basis_locator": dry.locator,
        "tonnage_basis_quote": dry.quote, "jorc_section_locator": section.locator,
        "chemical_basis": "TREO", "treo_definition": chemistry.quote, "treo_definition_locator": chemistry.locator,
    }


def derived_resource_reviews(specs, statements, editions, review, content, cache):
    """Return approximate values eligible solely for the read-only Census preview."""
    direct_projects = {entry["project_id"] for entry in review if entry["data_role"] == "REPORTED_RESOURCE"
                       and entry["context"].get("census_column_id") == COLUMN}
    results = []
    for spec in specs:
        statement, edition, mass, grade, formula = _joined_inputs(spec, statements, editions, review)
        project, source = statement["project_id"], statement["source_sha256"]
        if project in direct_projects:
            continue
        document = cache.pdf(content.read(source), source)
        published, proof = _original_context(spec, statement, edition, document)
        nominal, approximate = _amounts(mass, grade, formula)
        cutoff = qualifier_display_context(statement["qualifiers"])
        subject = mass["statement_id"]
        label = f"≈{approximate} {formula.output_unit}"
        context = {
            "display_rule": RULE, "census_column_id": COLUMN, "display_value": label,
            "candidate_id": digest([RULE, subject, formula.sha256, *spec["input_candidate_ids"]]),
            "resource_relationship_id": subject, "formula_id": formula.formula_id, "formula_sha256": formula.sha256,
            "formula_registry_sha256": FORMULA_REGISTRY_SHA256, "formula_expression": formula.expression,
            "nominal_arithmetic": nominal, "approximate_token": approximate, "derived_unit": formula.output_unit,
            "precision": "APPROXIMATE_AT_INPUT_DISPLAY_RESOLUTION", "formal_admission": "NO",
            "temporal_decision_id": edition["temporal_decision"]["decision_id"],
            "reported_resource_category": spec["reported_resource_category"], "reported_cutoff": cutoff["reported_cutoff"],
            "reported_cutoff_locator": cutoff["reported_cutoff_locator"],
            "reported_category_locator": statement["context"]["reported_category_locator"],
            "estimate_effective_date": "UNKNOWN_CONTEXT", **proof,
        }
        for kind, position, observation_id in zip(("ore", "grade"), (mass, grade), spec["input_candidate_ids"], strict=True):
            context.update({f"{kind}_input_id": observation_id, f"{kind}_input_token": position["value_anchor"]["text"],
                            f"{kind}_input_unit": position["native_unit"], f"{kind}_input_locator": position["value_anchor"]["locator"]})
        results.append({
            "project_id": project, "data_role": ROLE, "state": "SHADOW", "label": label,
            "reason": "SAME_DRY_RESOURCE_ROW_ARITHMETIC_DISPLAY_ONLY", "source_sha256": source,
            "source_capture_sha256": edition["receipt_sha256"], "source_url": edition["url"],
            "publication_date": published, "locator": statement["row_locator"], "quote": statement["row_text"],
            "scope": statement["scope"], "context": context,
        })
        direct_projects.add(project)
    return tuple(results)


# Public entry points for evidence-bound Census readback.
rounding_digits = _rounding_digits
