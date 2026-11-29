"""Scientific-use identifiers and versioned R1 resource admission policy."""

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


def resource_flags(category, cutoff_analyte):
    """Classify reported confidence and cutoff without changing the grade basis."""
    return {
        "resource_confidence": category,
        "cutoff_basis": TREO_EXCL_CEO2 if cutoff_analyte == CERIUM_EXCLUDED_ANALYTE else cutoff_analyte,
    }
