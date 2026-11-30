"""Scientific-use identifiers and versioned R1 resource admission policy."""

from .contracts.temporal import HISTORICAL_RESOURCE_PUBLICATION_RULE
from .observations import digest

CENSUS_RESOURCE_USE = "CENSUS_RESOURCE_OBSERVATION"
CENSUS_RESOURCE_RULE = "approved-census-resource-observation-v1"
RESOURCE_RULE = "approved-whole-ore-jorc-resource-v1"
MCDA_RESOURCE_USE = "MCDA_R1/S1"
NATIVE_RESOURCE_CANDIDATE = "NATIVE_RESOURCE_CANDIDATE"
VERSION = "approved-r1-resource-selection-v2"
RELEASE_PIN = "r1_resource_selection_policy"
RECEIPT_PIN = RELEASE_PIN + "_sha256"
INFERRED_ONLY = "INFERRED_ONLY"
TREO_EXCL_CEO2 = "TREO_EXCL_CEO2"
CERIUM_EXCLUDED_ANALYTE = "TREO-CeO2"
ESTIMATE_DATE_UPPER_BOUND = "ESTIMATE_DATE_UPPER_BOUND_PUBLICATION"
CUTOFF_BASIS_NON_TREO = "CUTOFF_BASIS_NON_TREO"
CERIUM_SPECIES_CONVERTED = "SPECIES_CONVERTED_CE2O3_TO_CEO2"
TREO_EXCLUDES_Y2O3 = "TREO_EXCLUDES_Y2O3"
CONVERTED_FROM_HM_BASIS = "CONVERTED_FROM_HM_BASIS"
FIRST_PUBLIC_RESOURCE_RULE = "first-public-resource-statement-v1"
FIRST_PUBLICATION_UPPER_BOUND = "FIRST_PUBLICATION_UPPER_BOUND"
EFFECTIVE_DATE_BY_PUBLICATION = "EFFECTIVE_DATE_BY_PUBLICATION"
EFFECTIVE_DATE_PUBLICATION_RULE = HISTORICAL_RESOURCE_PUBLICATION_RULE
NON_TREO_CUTOFF_ANALYTES = frozenset(("MREO", "NdPr", "Nb2O5", "P2O5", "THM", "TREO+Y2O3"))
LINKED_RESOURCE_RULE = "reviewed-native-linked-resource-v1"
CITED_CUTOFF_TABLE_RULE = "reviewed-cited-cutoff-tables-v1"
_LINKED_CUTOFF_WITNESSES = {
    LINKED_RESOURCE_RULE: ("cutoff", "summary_cutoff", "cutoff_value"),
    CITED_CUTOFF_TABLE_RULE: ("citation", "grade_cutoff", "inventory_cutoff"),
}
LINKED_RESOURCE_RULES = frozenset(_LINKED_CUTOFF_WITNESSES)
RESOURCE_POLICY_SHA256 = digest({
    "version": VERSION,
    "additional_jorc_category": INFERRED_ONLY,
    "additional_cutoff_analyte": CERIUM_EXCLUDED_ANALYTE,
    "cutoff_units": ["%", "ppm"],
    "cutoff_basis_label": TREO_EXCL_CEO2,
    "grade_chemistry": "EXACT_REPORTED_WHOLE_ORE_FIFTEEN_MEMBER_TREO",
    "scope": "RELEASE_BOUND_SAME_STATEMENT_DIRECT_REPORTED_R1",
    "s1_admission": "UNCHANGED",
})


RESOURCE_POLICY_V3_SHA256 = digest({
    "version": "approved-r1-resource-selection-v3",
    "base": RESOURCE_POLICY_SHA256,
    "method_decisions": [8, 9, 12],
    "estimate_date_upper_bound": ESTIMATE_DATE_UPPER_BOUND,
    "non_treo_cutoff": [CUTOFF_BASIS_NON_TREO, sorted(NON_TREO_CUTOFF_ANALYTES)],
    "cerium_species_normalization": CERIUM_SPECIES_CONVERTED,
})

RESOURCE_POLICY_V4_SHA256 = digest({
    "version": "approved-r1-resource-selection-v4",
    "base": RESOURCE_POLICY_V3_SHA256,
    "method_decisions": [22, 23, 24, 25, 26],
    "reported_yttrium_exclusion": TREO_EXCLUDES_Y2O3,
    "heavy_mineral_normalization": CONVERTED_FROM_HM_BASIS,
    "s1_admission": "UNCHANGED",
})


def supports_inferred_resource(policy_sha) -> bool:
    """Identify versions that admit the R73 Inferred-only and Ce-excluded cases."""
    return policy_sha in (RESOURCE_POLICY_SHA256, RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256)


def resource_research_flags(category, cutoff_analyte, additional=()):
    """Expose method qualifiers without changing reported chemistry or scope."""
    flags = set(additional)
    if category == INFERRED_ONLY:
        flags.add(INFERRED_ONLY)
    if cutoff_analyte == CERIUM_EXCLUDED_ANALYTE:
        flags.add("CUTOFF_TREO_EXCL_CE")
    elif cutoff_analyte in NON_TREO_CUTOFF_ANALYTES:
        flags.add(CUTOFF_BASIS_NON_TREO)
    return sorted(flags)


def resource_method_context(payload, category):
    """Return disclosed resource method metadata for Census and MCDA."""
    flags = set(payload.get("research_flags", ()))
    if payload.get("effective_date_upper_bound"):
        flags.add(ESTIMATE_DATE_UPPER_BOUND)
    return {
        **{key: payload[key] for key in (
            "effective_date_upper_bound", "estimate_date_evidence", "reported_cutoff_evidence", "chemical_reconciliation",
            "printed_precision_reconciliation", "resource_chemistry_evidence", "heavy_mineral_conversion",
            "reaffirmed_estimate_evidence", "reported_base_cutoff_evidence",
        ) if key in payload},
        "research_flags": resource_research_flags(category, payload.get("cutoff_analyte"), flags),
    }


def resource_flags(category, cutoff_analyte):
    """Classify reported confidence and cutoff without changing the grade basis."""
    return {
        "resource_confidence": category,
        "cutoff_basis": TREO_EXCL_CEO2 if cutoff_analyte == CERIUM_EXCLUDED_ANALYTE else cutoff_analyte,
    }


def linked_report_cutoff_evidence(proof):
    """Publish original threshold witnesses according to the bound statement rule."""
    roles = _LINKED_CUTOFF_WITNESSES[proof["rule"]]
    return {**proof["cutoff"], "source_sha256": proof["source_sha256"],
            "witnesses": [proof["witnesses"][role] for role in roles]}
