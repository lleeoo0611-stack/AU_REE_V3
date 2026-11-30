"""Bind primary cutoff and reaffirmed estimate decisions to exact publisher evidence."""

from dataclasses import replace
from decimal import Decimal
import re

from .contracts.temporal import TemporalDecision
from .documents import DocumentError
from .normalization import exact_unit_exponent
from .observations import digest, exact_value
from .resource_policy import EFFECTIVE_DATE_PUBLICATION_RULE, RESOURCE_POLICY_V4_SHA256
from .resource_statement_binding import located_statement_quote
from .resource_statement_text import CUTOFF_TERM, explicit_cutoff_literals, flatten_report_text

REAFFIRMED_ESTIMATE = "REAFFIRMED_ESTIMATE"
PRIMARY_REPORTED_CUTOFF = "PRIMARY_REPORTED_CUTOFF"
_ESTIMATE = r"(?:mineral\s+resource(?:s|\s+estimate)?|mre)"
_RESTATE = re.compile(rf"\b{_ESTIMATE}\b[^.]*?\b(?:remains?\s+unchanged|has\s+not\s+changed|"
                      r"has\s+been\s+reaffirmed|was\s+previously\s+reported)\b", re.I)
_DATES_UNBOUND = "ESTIMATE_DATE_EVIDENCE_UNBOUND"
_NOT_DESIGNATED = re.compile(r"\b(?:not|alternatives?|comparison|sensitivity|scenarios?)\b", re.I)


def cutoff_identity(statement):
    """Compare reported cutoff numbers without collapsing analyte or unit."""
    if statement.cutoff is None:
        return None
    return Decimal(statement.cutoff), statement.cutoff_unit, statement.cutoff_analyte


def _has_scope(reference, text):
    return bool(reference and re.search(rf"\b{re.escape(reference)}\b", text, re.I))


def _located(document, spec):
    page, quote = spec.get("page"), spec.get("quote")
    return located_statement_quote(document, page, quote) if type(page) is int else None


def reported_primary_cutoff(document, review, *, scope, cutoff):
    """Prove that an exact source calls this named resource cutoff reported or base case."""
    witness = _located(document, review)
    reference = review.get("scope_reference")
    if not witness or not _has_scope(reference, scope) or not _has_scope(reference, witness["quote"]):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PRIMARY_REPORTED_CUTOFF_SCOPE_UNBOUND")
    quote = witness["quote"].rstrip(".")
    matches = [match for _, match in explicit_cutoff_literals(quote)]
    if len({match.span() for match in matches}) != 1 or _NOT_DESIGNATED.search(quote):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "UNIQUE_REPORTED_BASE_CUTOFF_NOT_ESTABLISHED")
    match = matches[0]
    if (exact_value(match["amount"]), match["unit"].lower(), match["analyte"].casefold()) != (
        exact_value(cutoff["value"]), cutoff["unit"].lower(), cutoff["analyte"].casefold(),
    ):
        raise DocumentError("SCIENTIFIC_CONFLICT", "ISSUER_DESIGNATED_CUTOFF_DIFFERS_FROM_NATIVE_ROW")
    literal = quote[match.start("amount"):match.end("analyte")]
    threshold = rf"{re.escape(literal)}\s+{CUTOFF_TERM}"
    reported = re.compile(
        rf"^(?:the\s+)?{_ESTIMATE}\b[^.;]{{0,100}}\b(?:(?:has\s+been|was|is)\s+)?"
        rf"reported\s+at\s+(?:an?\s+)?{threshold}$", re.I,
    )
    base = re.compile(
        rf"^(?=[^.;]*\b{_ESTIMATE}\b)[^.;]{{0,100}}\b{threshold}\s*\(\s*base[ -]case\s*\)$", re.I,
    )
    headline = re.compile(
        rf"\b{re.escape(literal)}\s+(?:lower\s+|upper\s+)?{CUTOFF_TERM}"
        r"\s+(?:used|selected)\s+for\s+headline\s+reporting\b", re.I,
    )
    if not (reported.fullmatch(quote) or base.fullmatch(quote)
            or (re.search(rf"\b{_ESTIMATE}\b", quote, re.I) and headline.search(quote))):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "UNIQUE_REPORTED_BASE_CUTOFF_NOT_ESTABLISHED")
    return {
        "policy_sha256": RESOURCE_POLICY_V4_SHA256, "source_sha256": document.source_sha256, "scope": scope,
        "amount": cutoff["value"], "unit": cutoff["unit"], "analyte": cutoff["analyte"], "witness": witness,
    }


def _quantity_signature(cell):
    # Compare ppm and % with the sanctioned power-of-ten conversion. Preserve
    # all scientific bases and each source's printing in the witness records.
    unit = "%" if cell.variable == "grade" else cell.normalized_unit
    shift = exact_unit_exponent(cell.normalized_unit, unit)
    value = Decimal(cell.value).as_tuple()
    return (cell.variable, Decimal((value.sign, value.digits, value.exponent + shift)), unit,
            cell.material_basis, cell.chemical_basis, cell.denominator_basis)


def _same_native_quantities(report, original):
    measured = {cell.variable: cell for cell in report.measurements}
    originals = {cell.variable: cell for cell in original.statement.measurements}
    if (len(measured) != len(report.measurements) or len(originals) != len(original.measurements)
            or not measured.keys() <= originals.keys() or not {"ore_mt", "grade"} <= measured.keys()):
        return False
    if any(cell.validation.outcome != "VALIDATED" for cell in original.measurements):
        return False
    return all(
        not new.conflict and new.evidence_issue in (None, _DATES_UNBOUND)
        and not new.chemical_correction and not getattr(new, "material_correction", None)
        and not old.chemical_correction and not getattr(old, "material_correction", None)
        and all((cell.evidence_context or {}).get("native_table_binding", {}).get("value_anchor")
                for cell in (new, old))
        and _quantity_signature(new) == _quantity_signature(old)
        for variable, new in measured.items() for old in (originals[variable],)
    )


def _estimate_identity(statement):
    return (statement.scope, statement.category, cutoff_identity(statement), statement.reporting_standard,
            statement.resource_class, tuple(sorted(statement.treo_members)))


def _quantity_witnesses(report, original, *, carry_bound):
    accepted = {item.raw.variable: item for item in original.measurements}
    return [{
        "variable": cell.variable, "unit": cell.normalized_unit, "normalized_value": cell.value,
        "reported_value": cell.token, "reported_unit": cell.raw_unit,
        "reported_anchor": cell.evidence_context["native_table_binding"]["value_anchor"],
        "original_selection_anchor": accepted[cell.variable].anchor.to_dict(),
        "original_reported_value": accepted[cell.variable].raw.raw_value,
        "original_reported_unit": accepted[cell.variable].raw.raw_unit,
        **({"original_validation_id": accepted[cell.variable].validation.validation_id} if carry_bound else {}),
    } for cell in report.measurements]


def publication_bound_origin(certificate, proof, source_sha, reported_on):
    """Read a replayable D30 origin only from the exact D24 estimate bridge."""
    if not proof or not certificate:
        return None
    if (not isinstance(certificate, dict) or not isinstance(proof, dict)
            or certificate.get("policy_sha256") != RESOURCE_POLICY_V4_SHA256
            or certificate.get("source_sha256") != source_sha
            or certificate.get("original_source_sha256") != proof.get("source_sha256")
            or certificate.get("effective_date") is not None
            or proof.get("estimate_publication_policy") != EFFECTIVE_DATE_PUBLICATION_RULE
            or certificate.get("original_estimate_date_evidence") != proof
            or certificate.get("proof_sha256") != digest({key: value for key, value in certificate.items()
                                                          if key != "proof_sha256"})):
        raise ValueError("invalid versioned reaffirmation publication bound")
    data = certificate["original_temporal_decision"]
    original = TemporalDecision(**{**data, "evidence_ids": tuple(data["evidence_ids"]),
                                   "matching_evidence_ids": tuple(data["matching_evidence_ids"])})
    if (original.source_sha256 == source_sha or original.source_sha256 != proof["source_sha256"]
            or original.historical_date_upper_bound != proof["date"]
            or not isinstance(reported_on, str) or not proof["date"] < reported_on):
        raise ValueError("original publication bound must predate the distinct reaffirmation")
    return original


def _unreported_original_bound(original, policy):
    proof = original.statement.estimate_date_evidence or {}
    enabled = policy == proof.get("estimate_publication_policy") == EFFECTIVE_DATE_PUBLICATION_RULE
    if enabled and original.decision.historical_bound_publication_rule == policy:
        return proof
    return None


def reaffirmed_estimate(document, review, report, original, publication_date, *, estimate_publication_policy=None):
    """Keep restatement source identity and require the original scoped effective date and quantities."""
    witness = _located(document, review)
    reference = review.get("scope_reference")
    if (witness is None or not _has_scope(reference, report.scope) or not _has_scope(reference, witness["quote"])
            or not _RESTATE.search(flatten_report_text(witness["quote"]))):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_REAFFIRMATION_AND_SCOPE_UNBOUND")
    if (original is None or original.decision.status != "ELIGIBLE" or not original.statement.primary
            or original.statement.reaffirmed_estimate_evidence):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "REQUIRES_ORIGINAL_ESTIMATE_EFFECTIVE_DATE")
    effective = original.statement.effective_date
    original_bound = None if effective else _unreported_original_bound(original, estimate_publication_policy)
    if not (effective or original_bound):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "REQUIRES_ORIGINAL_ESTIMATE_EFFECTIVE_DATE")
    original_pub = original.source.publication_date
    earliest = effective or original_bound["date"]
    if (document.source_sha256 == original.source.sha256 or not original_pub or not publication_date
            or not earliest <= original_pub < publication_date):
        raise DocumentError("SCIENTIFIC_CONFLICT", "REAFFIRMED_PUBLICATION_ORDER_UNBOUND")
    if (report.estimate_date_evidence or report.effective_date not in (None, effective)
            or _estimate_identity(report) != _estimate_identity(original.statement)
            or not _same_native_quantities(report, original)):
        raise DocumentError("SCIENTIFIC_CONFLICT", "REPORTED_REAFFIRMATION_QUANTITIES_OR_SCOPE_DIFFER")
    certificate = {
        "policy_sha256": RESOURCE_POLICY_V4_SHA256, "original_source_sha256": original.source.sha256,
        "original_source_url": original.source.url, "original_statement_id": original.statement_id,
        "source_sha256": document.source_sha256, "effective_date": effective,
        "restatement": witness, "measurements": _quantity_witnesses(report, original, carry_bound=bool(original_bound)),
        "original_temporal_decision": original.decision.to_dict(),
        **({"original_estimate_date_evidence": original_bound} if original_bound else {}),
    }
    measurements = tuple(_with_original_date(cell) for cell in report.measurements)
    return replace(report, effective_date=effective, estimate_date_evidence=original_bound, measurements=measurements,
                   reaffirmed_estimate_evidence={**certificate, "proof_sha256": digest(certificate)},
                   research_flags=tuple(sorted({*report.research_flags, REAFFIRMED_ESTIMATE})))


def _with_original_date(cell):
    evidence = cell.evidence_context
    binding = evidence["native_table_binding"]
    remaining = [hold for hold in binding["contextual_holds"] if hold != _DATES_UNBOUND]
    issue = cell.evidence_issue
    if issue == _DATES_UNBOUND:
        issue = next(iter(remaining), None)
    return replace(cell, evidence_issue=issue,
                   evidence_context={**evidence, "native_table_binding": {**binding, "contextual_holds": remaining}})
