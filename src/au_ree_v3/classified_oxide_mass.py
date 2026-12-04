"""Read and reconcile exhaustive, originally reported JORC category oxide rows."""

from dataclasses import replace
from decimal import Decimal
import re

from .derivation_math import converted_reported_interval
from .observations import NUMBER, digest

CLASSIFIED_OXIDE_EVIDENCE = "classified_oxide_category_readings"
GROUP = "CLASSIFIED_CATEGORY_OXIDE_MASS"
EXPRESSION = "sum(category_ore_Mt × same_category_native_oxide_ppm × 0.001)"
MEMBERS = ("La2O3", "CeO2", "Pr6O11", "Nd2O3", "Sm2O3", "Eu2O3", "Gd2O3", "Tb4O7", "Dy2O3",
           "Ho2O3", "Er2O3", "Tm2O3", "Yb2O3", "Lu2O3", "Y2O3")

# This review pins the source definition and scope, never the printed value tokens.
JUPITER_REVIEW = {
    "project_id": "AU-dac3c8e40326b8244cdb",
    "source_sha256": "bc93c9d96bccf1d5badff0508915633117c723f7858ccddbfedb8a3be938ef7e",
    "source_capture_sha256": "3df5436d06eafadbddcfd59b12401b47f19de724394f19bedb9245c9ecb4e9d2",
    "scope": "Jupiter Mineral Resource September 2026 Total",
    "category": "INDICATED_INFERRED_TOTAL",
    "effective_date": "2026-09",
    "cutoff": ["1000", "ppm", "TREO"],
    "physical_page": 19,
    "table": "Table 8",
    "caption": "Table 8 | Jupiter Mineral Resource tonnages and key element grades by TREO cut-offs September 2026.",
    "scope_witness": {
        "physical_page": 18,
        "quote": "Indicated Resources comprise 160 million tonnes at 1,700 ppm TREO and Inferred Resources comprise "
                 "1.5 billion tonnes at 1,700 ppm TREO, for a combined Mineral Resource of 1.7 billion tonnes at 1,700 ppm TREO.",
    },
    "dry_basis_witness": {"physical_page": 35, "quote": "The resource estimates are expressed on a dry tonnage basis."},
    "precision_quote": "Grades and tonnages are rounded to 2 significant figures in accordance with the JORC Code (2012 Edition)",
    "sections": {"Indicated Resources": "INDICATED", "Inferred Resources": "INFERRED"},
}
REVIEWS = {JUPITER_REVIEW["source_sha256"]: JUPITER_REVIEW}
REVIEW_SHA256 = digest(JUPITER_REVIEW)
HEADER = ("Cut-", "Million", "TREO", "MREO", *MEMBERS, "Sc2O3", "Ga2O3", "Fe")
UNITS = ("off", "Tonnes", *("ppm",) * (len(HEADER) - 3), "%")
_NAMED_SECTION = re.compile(r"(?:Measured|Indicated|Inferred) Resources\Z")


def _one_line(page, line):
    indices = [index for index, text in enumerate(page, 1) if tuple(text.split()) == line]
    if len(indices) != 1:
        raise ValueError("Classified composition table field is absent or ambiguous")
    return indices[0]


def _verified_quote(document, witness):
    page = document.pages[witness["physical_page"] - 1]
    if " ".join(page.split()).replace(" - ", "-").count(witness["quote"]) != 1:
        raise ValueError("Classified composition source witness is absent or ambiguous")


def classified_cutoff_rows(lines, review, *, column_count=len(HEADER), first_line=1):
    """Find exactly one original numeric row per declared resource class at the cutoff."""
    groups = {}
    active = None
    for index, line in enumerate(lines, first_line):
        text = " ".join(line.split())
        if _NAMED_SECTION.fullmatch(text):
            if text not in review["sections"] or text in groups:
                raise ValueError("Classified composition partition is absent or ambiguous")
            groups[text] = None
            active = text
        if not active or not line.split() or not re.fullmatch(NUMBER, line.split()[0]):
            continue
        tokens = tuple(line.split())
        if Decimal(tokens[0].replace(",", "")) != Decimal(review["cutoff"][0]):
            continue
        if (groups[active] is not None or len(tokens) != column_count
                or not all(re.fullmatch(NUMBER, token) for token in tokens)):
            raise ValueError("Classified composition cutoff row is absent or ambiguous")
        groups[active] = {"category": review["sections"][active], "category_heading": active,
                          "tokens": list(tokens), "line": index, "quote": text}
    if set(groups) != review["sections"].keys() or any(item is None for item in groups.values()):
        raise ValueError("Classified composition lacks an exhaustive set of cutoff rows")
    return list(groups.values())


def read_original(document, review):
    """Witness every category, header, unit and cutoff from exact original bytes."""
    if document.source_sha256 != review["source_sha256"]:
        raise ValueError("Classified composition source edition differs")
    for witness in (review["scope_witness"], review["dry_basis_witness"]):
        _verified_quote(document, witness)
    page = document.pages[review["physical_page"] - 1].splitlines()
    caption = _one_line(page, tuple(review["caption"].split()))
    header = _one_line(page, HEADER)
    units = _one_line(page, UNITS)
    if (not caption < header < units or " ".join(" ".join(page).split()).count(review["precision_quote"]) != 1):
        raise ValueError("Classified composition units or publisher precision are unverified")
    rows = classified_cutoff_rows(page, review)
    if any(row["line"] <= units for row in rows):
        raise ValueError("Classified composition rows do not belong to the required header")
    return {"review_sha256": digest(review), "source_sha256": document.source_sha256,
            "physical_page": review["physical_page"], "table": review["table"],
            "source_capture_sha256": review["source_capture_sha256"],
            "material_basis": "WHOLE_ORE", "cutoff": review["cutoff"],
            "ore_unit": "Mt", "grade_unit": "ppm", "significant_figures": 2,
            "header": {"line": header, "quote": " ".join(HEADER)},
            "units": {"line": units, "quote": " ".join(UNITS)},
            "scope_witness": review["scope_witness"], "dry_basis_witness": review["dry_basis_witness"],
            "rows": rows}


def selected_operand_evidence(statement, project_id, document, capture_sha256):
    """Attach the typed original rows only to the exact selected Total claim."""
    review = REVIEWS.get(document.source_sha256)
    if not review or (project_id, capture_sha256, statement.scope, statement.effective_date, statement.category) != (
        review["project_id"], review["source_capture_sha256"], review["scope"], review["effective_date"], review["category"],
    ):
        return statement
    if (not statement.primary or statement.resource_class != "MINERAL_RESOURCE"
            or statement.reporting_standard != "JORC 2012" or set(statement.treo_members) != set(MEMBERS)
            or [statement.cutoff, statement.cutoff_unit, statement.cutoff_analyte] != review["cutoff"]):
        return statement
    try:
        evidence = read_original(document, review)
    except (IndexError, ValueError):
        return statement
    cells = tuple(replace(cell, evidence_context={**(cell.evidence_context or {}), CLASSIFIED_OXIDE_EVIDENCE: evidence})
                  if cell.variable == "grade" else cell for cell in statement.measurements)
    return replace(statement, measurements=cells)


def native_quantities(evidence, species):
    """Replay each typed selected operand with the publisher’s original precision."""
    review = REVIEWS[evidence["source_sha256"]]
    if (evidence["review_sha256"] != digest(review) or evidence["physical_page"] != review["physical_page"]
            or evidence["table"] != review["table"] or evidence["cutoff"] != review["cutoff"]
            or evidence["source_capture_sha256"] != review["source_capture_sha256"]
            or evidence["material_basis"] != "WHOLE_ORE" or evidence["ore_unit"] != "Mt"
            or evidence["grade_unit"] != "ppm" or evidence["significant_figures"] != 2
            or evidence["header"]["quote"].split() != list(HEADER)
            or evidence["units"]["quote"].split() != list(UNITS)
            or evidence["scope_witness"] != review["scope_witness"] or evidence["dry_basis_witness"] != review["dry_basis_witness"]):
        raise ValueError("Classified composition typed evidence differs from the approved original")
    if species not in MEMBERS or len(evidence["rows"]) != len(review["sections"]):
        raise ValueError("Classified composition lacks exact canonical species and exhaustive categories")
    categories = []
    seen = set()
    for row in evidence["rows"]:
        category = review["sections"][row["category_heading"]]
        if (row["category"] != category or category in seen or row["quote"].split() != row["tokens"]
                or row["line"] <= evidence["units"]["line"] or len(row["tokens"]) != len(HEADER)
                or Decimal(row["tokens"][0].replace(",", "")) != Decimal(review["cutoff"][0])):
            raise ValueError("Classified composition role, cutoff or native token differs")
        seen.add(category)
        tonnage, treo = row["tokens"][1:3]
        components = {member: converted_reported_interval(row["tokens"][HEADER.index(member)], "ppm", "ppm", 2)
                      for member in MEMBERS}
        categories.append((converted_reported_interval(tonnage, "Mt", "Mt", 2),
                           converted_reported_interval(treo, "ppm", "ppm", 2), components))
    return tuple(categories)
