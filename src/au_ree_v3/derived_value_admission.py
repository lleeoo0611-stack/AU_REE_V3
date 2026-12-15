"""Revalidate scientific calculations against governed selections before storage."""

from .composition_formulas import ASSESSMENT_SCHEMA
from .component_derivations import MEMBERS, validate_component_derivation
from .contracts import DerivedValue, ResearchRelease
from .derivations import validate_census_derivation
from .oxide_derivations import OXIDE_VARIABLE, validate_census_oxide_derivation
from .research_inputs import DerivationLedger


def validate_scientific_derivation(ledger: DerivationLedger, release: ResearchRelease, record: DerivedValue) -> None:
    """Replay the rule that governs an assessed or formal derived value."""
    if record.assessment is not None and record.assessment.get("schema_version") == ASSESSMENT_SCHEMA:
        # This version identifies a signed, historical disclosure assessment only.
        from .census_composition_formulas import validate_derivation
        validate_derivation(ledger, release, record)
    elif record.variable == OXIDE_VARIABLE:
        validate_census_oxide_derivation(ledger, release, record)
    elif record.variable in MEMBERS:
        validate_component_derivation(ledger, release, record)
    else:
        validate_census_derivation(ledger, release, record)
