"""Bind and replay explicitly reported TREO and heavy-mineral bases."""

from decimal import Decimal, localcontext
import json
import re
import unicodedata

from .documents import DocumentError
from .normalization import reported_interval
from .resource_statement_text import flatten_report_text, reported_treo_species


YTTRIUM_EXCLUSION_RULE = "treo-excludes-yttria-v1"
HEAVY_MINERAL_RULE = "heavy-mineral-grade-to-whole-ore-v1"
HEAVY_MINERAL_FORMULA = "reported_grade * HM_percent / 100"
HEAVY_MINERAL_MASS_FRACTION = "heavy_mineral_pct"
_HM = r"(?:(?:total\s+)?(?:THM|HM|heavy[ -]minerals?))"
_YTTRIA = r"(?:Y2O3|yttrium(?: oxide)?)"
_TREO = r"(?:TREO|total rare[ -]earth oxides?(?:\s*\(TREO\))?)"
_EXCLUSION = re.compile(
    rf"\b{_TREO}\s*(?:(?:is\s+the\s+sum\s+off?\s+(?:all\s+)?(?:{_TREO}|rare[ -]earth oxides?)|grades?)\s*)?(?:\(\s*)?"
    rf"(?:[-−–]|excl\.?|exclud(?:ing|es?)|minus|without|not including)\s*"
    rf"(?:(?:ZrO2|HfO2|Ta2O5|Nb2O5)\s*(?:,\s*|and\s+))*{_YTTRIA}\b", re.I,
)
_INCLUSION = re.compile(rf"\b{_TREO}\s*(?:\(\s*)?(?:\+\s*|including\s+|includes?\s+|plus\s+){_YTTRIA}\b", re.I)
_HM_GRADE = re.compile(rf"\b{_TREO}\b.{{0,24}}\b(?:of|in|within|based on)\s+(?:the\s+)?{_HM}(?:\s+fraction)?\b", re.I)
_HM_MASS = re.compile(rf"^(?:%\s*{_HM}|{_HM}\s*(?:\(\s*%\s*\)|%))$", re.I)
_CONFLICTING_BASIS = re.compile(r"\b(?:monazite\s+equivalent|MzEq|concentrate|recovery|VHM|zircon|scandium)\b", re.I)


def explicit_yttrium_exclusion(text):
    """Recognize an explicit named exclusion; silence about yttrium is insufficient."""
    text = unicodedata.normalize("NFKC", text)
    return bool(_EXCLUSION.search(text) and not _INCLUSION.search(text) and not _CONFLICTING_BASIS.search(text))


def explicit_heavy_mineral_grade(text):
    """Identify TREO measured against the heavy-mineral fraction, excluding products."""
    text = unicodedata.normalize("NFKC", text)
    return bool(_HM_GRADE.search(text) and not _CONFLICTING_BASIS.search(text))


def explicit_heavy_mineral_percent(text):
    """Recognize the reported concentration of total heavy minerals in bulk ore."""
    text = flatten_report_text(unicodedata.normalize("NFKC", text))
    return bool(_HM_MASS.fullmatch(text))


def original_basis_witness(document, page, quote):
    """Locate one original native paragraph containing the reviewed basis quotation."""
    hits = [block for block in document.blocks(page) if quote in flatten_report_text(block.text)]
    if len(hits) != 1 or flatten_report_text(hits[0].text).count(quote) != 1:
        return None
    return {"source_sha256": document.source_sha256, "physical_page": page, "locator": hits[0].locator, "quote": quote}


def _header_witness(document, span):
    return {"source_sha256": document.source_sha256, "physical_page": span.physical_page,
            "locator": span.locator, "quote": flatten_report_text(span.text)}


def yttrium_exclusion_proof(document, scope, headers, definitions, members, canonical):
    """Bind exact linked definition or grade headers establishing a TREO excluding Y2O3 quantity."""
    definition_text = [quote for _, quote in definitions]
    if any(_INCLUSION.search(unicodedata.normalize("NFKC", text)) for text in (*definition_text, *(s.text for s in headers))):
        return None
    if any("Y2O3" in reported_treo_species((quote,)) for quote in definition_text):
        return None
    exact_subset = set(members) == set(canonical) - {"Y2O3"}
    if members and not exact_subset:
        return None
    witnesses = [_header_witness(document, span) for span in headers if explicit_yttrium_exclusion(span.text)]
    witnesses.extend(witness for page, quote in definitions
                     if (explicit_yttrium_exclusion(quote) or (exact_subset and quote.casefold().startswith("treo")))
                     and (witness := original_basis_witness(document, page, quote)))
    if not witnesses:
        return None
    return {"rule": YTTRIUM_EXCLUSION_RULE, "source_sha256": document.source_sha256, "scope": scope,
            "reported_treo_members": list(members), "witnesses": witnesses}


def verified_yttrium_exclusion(proof, context, canonical):
    """Check the declared exclusion before Census or R1 can use this basis."""
    if not isinstance(proof, dict) or proof.get("rule") != YTTRIUM_EXCLUSION_RULE:
        return False
    source, scope, members = context
    witnesses = proof.get("witnesses") or ()
    return (
        proof.get("source_sha256") == source and proof.get("scope") == scope
        and proof.get("reported_treo_members") == list(members)
        and bool(witnesses)
        and all(w.get("source_sha256") == source and w.get("physical_page") and w.get("locator") and w.get("quote")
                for w in witnesses)
        and (set(members) == set(canonical) - {"Y2O3"}
             or (not members and any(explicit_yttrium_exclusion(w["quote"]) for w in witnesses)))
    )


def _concentration_interval(grade_token, grade_unit, fraction_token):
    grade, low, high = reported_interval(grade_token)
    fraction, fraction_low, fraction_high = reported_interval(fraction_token)
    cap = Decimal(100 if grade_unit == "%" else 1_000_000)
    if grade_unit not in {"%", "ppm"} or not (0 < fraction <= 100 and 0 < grade <= cap):
        raise ValueError("Reported grade or heavy-mineral concentration is outside its physical range")
    with localcontext() as context:
        context.prec = sum(len(value.as_tuple().digits) for value in (high, fraction_high)) + 12
        result = grade * fraction / 100
        minimum = max(low, Decimal(0)) * max(fraction_low, Decimal(0)) / 100
        maximum = min(high, cap) * min(fraction_high, Decimal(100)) / 100
    return result, minimum, maximum


def _row_identity(witness):
    return witness["physical_page"], witness["line"]


def _validate_heavy_mineral_roles(proof):
    grade, hm = proof["grade_value"], proof["hm_value"]
    grade_header, hm_header = proof["grade_header"], proof["hm_header"]
    material = proof["material_witness"]
    if (_row_identity(grade) != _row_identity(hm) or grade == hm
            or (grade["start_column"] <= hm["end_column"] and hm["start_column"] <= grade["end_column"])
            or grade["text"] != proof["grade_token"] or hm["text"] != proof["heavy_mineral_percent"]
            or not explicit_heavy_mineral_grade(f"{grade_header['text']} {(proof['grade_denominator_header'] or {}).get('text', '')}")
            or not explicit_heavy_mineral_percent(f"{hm_header['text']} {(proof['hm_unit_header'] or {}).get('text', '')}")
            or material["source_sha256"] != proof["source_sha256"] or not material["quote"]
            or not material["locator"] or not material["physical_page"]):
        raise ValueError("Conversion requires distinct grade and heavy-mineral inputs from the same native row")


def heavy_mineral_conversion(document, scope, grade, hm, material_witness):
    """Normalize a reviewed native grade and companion mass percentage from one row."""
    grade_cell, grade_title, _ = grade
    hm_cell, _, hm_unit = hm
    proof = {
        "rule": HEAVY_MINERAL_RULE, "source_sha256": document.source_sha256, "scope": scope,
        "grade_token": grade_cell.value.text, "grade_unit": grade_cell.unit,
        "heavy_mineral_percent": hm_cell.value.text, "formula": HEAVY_MINERAL_FORMULA,
        "grade_value": grade_cell.value.to_dict(), "grade_header": grade_title.to_dict(),
        "hm_value": hm_cell.value.to_dict(), "hm_header": hm_cell.header.to_dict(),
        "grade_denominator_header": grade_cell.parent_header.to_dict() if grade_cell.parent_header else None,
        "hm_unit_header": hm_unit.to_dict() if hm_unit and hm_unit != hm_cell.header else None,
        "material_witness": material_witness,
    }
    try:
        _validate_heavy_mineral_roles(proof)
        value, low, high = _concentration_interval(proof["grade_token"], proof["grade_unit"], proof["heavy_mineral_percent"])
    except ValueError as error:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "SAME_ROW_HEAVY_MINERAL_GRADE_AND_BULK_FRACTION_UNBOUND") from error
    return {**proof, "normalized_decimal": str(value), "normalized_interval": [str(low), str(high)]}


def replay_heavy_mineral_grade(raw, candidate, scope=None):
    """Recompute the conversion and bound interval from governed observation evidence."""
    payload = json.loads(raw.original_payload)
    proof = payload["heavy_mineral_conversion"]
    native = payload["native_table_binding"]
    if (proof["rule"] != HEAVY_MINERAL_RULE or proof["formula"] != HEAVY_MINERAL_FORMULA
            or (scope is not None and scope != proof["scope"]) or not proof["scope"]
            or raw.source_sha != proof["source_sha256"] or raw.variable != "grade"
            or raw.raw_value != proof["grade_token"] or raw.raw_unit != proof["grade_unit"]
            or raw.material_basis != "HEAVY_MINERAL" or raw.denominator_basis != "HEAVY_MINERAL"
            or candidate.material_basis != "WHOLE_ORE" or candidate.denominator_basis != "WHOLE_ORE"
            or candidate.chemical_basis != "TREO" or raw.chemical_basis != "TREO" or candidate.unit != raw.raw_unit
            or candidate.transform_version != HEAVY_MINERAL_RULE
            or native["value_anchor"] != proof["grade_value"] or native["header_anchor"] != proof["grade_header"]):
        raise ValueError("Heavy-mineral conversion disagrees with governed observation identity or basis")
    value, low, high = replay_heavy_mineral_evidence(proof)
    if Decimal(candidate.value) != value:
        raise ValueError("Heavy-mineral normalized observation value differs from its proof")
    return value, low, high


def replay_heavy_mineral_evidence(proof):
    """Verify scoped same-row conversion arithmetic and precision in an archived proof."""
    if proof["rule"] != HEAVY_MINERAL_RULE or proof["formula"] != HEAVY_MINERAL_FORMULA:
        raise ValueError("Heavy-mineral conversion requires the registered rule and formula")
    _validate_heavy_mineral_roles(proof)
    quantities = _concentration_interval(proof["grade_token"], proof["grade_unit"], proof["heavy_mineral_percent"])
    if (Decimal(proof["normalized_decimal"]), *map(Decimal, proof["normalized_interval"])) != quantities:
        raise ValueError("Heavy-mineral conversion result differs from the reported quantities")
    return quantities


# Public entry points for evidence-bound Census readback.
concentration_interval = _concentration_interval
