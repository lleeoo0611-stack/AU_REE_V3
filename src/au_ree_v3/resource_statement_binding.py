"""Reconcile witnessed detailed resource rows with a directly reported total."""

from decimal import Decimal
import re

from .comparability import TOTAL_REO_15
from .documents import DocumentError, PDFDocument
from .normalization import reported_interval
from .observations import NUMBER, digest
from .resource_measurements import ResourceCell, ResourceStatement, VARIABLES, check_resource_estimate
from .resource_policy import (
    CERIUM_EXCLUDED_ANALYTE, FIRST_PUBLICATION_UPPER_BOUND, FIRST_PUBLIC_RESOURCE_RULE, INFERRED_ONLY,
)
from .resource_table_binding import Span
from .resource_statement_text import flatten_report_text, reported_date_matches

RULE = "reviewed-native-linked-resource-v1"
_FIRST_DISCLOSURE = re.compile(
    r"\bthis is the first\b.{0,70}\bmineral resource(?: estimate)? reported\b"
    r"|\b(?:is pleased to announce|announces)\b.{0,85}\bmaiden\b.{0,60}\bmineral resource\b", re.I,
)
_PUBLISHES_UPDATE = re.compile(r"\bis pleased to (?:report|announce) an updated\b.{0,30}\bmineral resource\b", re.I)
_FIRST_UPDATE = re.compile(r"\bthis first update of (?:our|the)\b.{0,50}\bmineral resource from\b", re.I)
_REPUBLICATION = re.compile(r"\b(?:previously|originally|prior|reissued|reproduced|superseded)\b", re.I)


def located_statement_quote(document, page, quote):
    """Return one physical text block that reproduces the supplied quotation."""
    if not isinstance(quote, str) or not quote.strip() or not 1 <= page <= len(document.pages):
        return None
    needle = flatten_report_text(quote)
    witnesses = [block for block in document.blocks(page) if needle in flatten_report_text(block.text)]
    if len(witnesses) != 1 or flatten_report_text(witnesses[0].text).count(needle) != 1:
        return None
    return {"source_sha256": document.source_sha256, "physical_page": page,
            "locator": witnesses[0].locator, "quote": needle}


def located_printed_reading(document, cell, kind):
    """Require a unique original text location for a parser-bound quantity."""
    anchor = located_statement_quote(document, cell.page, cell.quote)
    if anchor is None or cell.token not in re.findall(NUMBER, anchor["quote"]):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PRINTED_PRECISION_ORIGINAL_LOCATION_UNBOUND")
    line_numbers = re.search(r"lines (\d+)-(\d+)$", anchor["locator"])
    start, stop = map(int, line_numbers.groups())
    lines = document.pages[cell.page - 1].splitlines()
    for first in range(stop - 1, start - 2, -1):
        if anchor["quote"] in flatten_report_text(" ".join(lines[first:stop])):
            break
    last = next(index for index in range(first + 1, stop + 1)
                if anchor["quote"] in flatten_report_text(" ".join(lines[first:index])))
    anchor["locator"] = document.locate(cell.page, line=last).locator if first + 1 == last else (
        f"PDF page {cell.page}, lines {first + 1}-{last}"
    )
    return {**anchor, "position_kind": kind, "token": cell.token, "raw_unit": cell.raw_unit,
            "table": cell.table, "row": cell.row, "column": cell.column}


def printed_resource_identity(statement, document, variable, chemistry, denominator):
    """Scope original positions to exactly one reported Mineral Resource measure."""
    return {"source_sha256": document.source_sha256, "scope": statement.scope, "category": statement.category,
            "cutoff": statement.cutoff, "cutoff_unit": statement.cutoff_unit, "cutoff_analyte": statement.cutoff_analyte,
            "effective_date": statement.effective_date, "variable": variable, "material_basis": "WHOLE_ORE",
            "chemical_basis": chemistry, "denominator_basis": denominator}


def first_publication_upper_bound(document, binding, caption, *, effective_date):
    """Bind an exact issuer first-disclosure witness to the selected resource caption."""
    spec = binding.get("first_publication")
    if spec is None or effective_date is not None or binding.get("effective_date") is not None:
        return None
    publication = binding["publication_date"]
    if not isinstance(publication, str) or len(publication) != 10:
        return None
    claim = spec["declaration"]
    date_quote = spec["date"]
    witness = located_statement_quote(document, claim["page"], claim["quote"])
    date_witness = located_statement_quote(document, date_quote["page"], date_quote["quote"])
    if witness is None or date_witness is None or not reported_date_matches(date_witness["quote"], publication, effective=False):
        return None
    quote = witness["quote"]
    scope = spec["scope_reference"].casefold()
    heading = " ".join(span.text for span in caption)
    if (len(scope) < 5 or not all(re.search(rf"\b{re.escape(scope)}\b", text.casefold()) for text in (heading, quote))
            or _REPUBLICATION.search(quote)
            or claim["page"] > caption[0].physical_page or date_quote["page"] != 1):
        return None
    update_witness = None
    if not _FIRST_DISCLOSURE.search(quote):
        if not _PUBLISHES_UPDATE.search(quote) or "first_update" not in spec:
            return None
        update = spec["first_update"]
        update_witness = located_statement_quote(document, update["page"], update["quote"])
        if (not update_witness or not _FIRST_UPDATE.search(update_witness["quote"])
                or not claim["page"] <= update["page"] <= caption[0].physical_page):
            return None
    return {
        **witness, "rule": FIRST_PUBLIC_RESOURCE_RULE, "mode": FIRST_PUBLICATION_UPPER_BOUND, "date": publication,
        "scope_reference": spec["scope_reference"], "caption_evidence": [span.to_dict() for span in caption],
        "date_witness": date_witness,
        **({"first_update_witness": update_witness} if update_witness else {}),
    }


def _span(document: PDFDocument, spec: dict) -> Span:
    page, line, start, end, expected = (spec[key] for key in ("page", "line", "start", "end", "text"))
    witness = document.locate(page, line=line, column=start, end_column=end)
    if witness.text != expected:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "LINKED_RESOURCE_ORIGINAL_WITNESS_CHANGED")
    return Span(page, line, start, end, witness.text)


def _tier(document, specs):
    return {role: _span(document, spec) for role, spec in specs.items()}


def _chemical_join(definition, duplicate, original_grades, grade):
    match = re.fullmatch(r"TREO\s*=\s*(.*)", definition.text)
    if match is None or set(match[1].split("+")) != set(TOTAL_REO_15) or len(match[1].split("+")) != len(TOTAL_REO_15):
        raise DocumentError("SCIENTIFIC_CONFLICT", "LINKED_RESOURCE_TREO_SPECIES_DEFINITION_CONFLICT")
    if duplicate.text.count("Er2O3") != 2:
        raise DocumentError("SCIENTIFIC_CONFLICT", "LINKED_RESOURCE_REVIEWED_DEFINITION_NOTE_CHANGED")
    if (set(original_grades) != set(TOTAL_REO_15)
            or any(species != anchors["header"].text for species, anchors in original_grades.items())):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "LINKED_RESOURCE_CHEMICAL_RECONCILIATION_INCOMPLETE")
    printed = {species: reported_interval(anchors["value"].text) for species, anchors in original_grades.items()}
    grade_low, grade_high = reported_interval(grade.text)[1:]
    sum_low = sum(values[1] for values in printed.values())
    sum_high = sum(values[2] for values in printed.values())
    if sum_low > grade_high or grade_low > sum_high or sum_low + printed["Er2O3"][1] <= grade_high:
        raise DocumentError("SCIENTIFIC_CONFLICT", "LINKED_RESOURCE_TREO_COMPONENT_INTERVAL_CONFLICT")
    return {"rule": "ONE_PRINTED_COLUMN_PER_TREO_SPECIES", "duplicated_formula_label": "Er2O3",
            "sum_rounding_interval_ppm": [str(sum_low), str(sum_high)],
            "reported_treo_rounding_interval_ppm": [str(grade_low), str(grade_high)],
            "printed_components": {
                species: {role: anchor.to_dict() for role, anchor in anchors.items()}
                for species, anchors in original_grades.items()
            }}


def _check_scope(binding, witnesses, grade, measured_cutoff):
    if (binding["category"] != INFERRED_ONLY or binding["cutoff"]["analyte"] != CERIUM_EXCLUDED_ANALYTE
            or binding["cutoff"]["unit"] != "ppm"
            or Decimal(binding["cutoff"]["value"]) != Decimal(measured_cutoff.text)
            or not re.fullmatch(r".+ Mineral Resources\s+30/9/2023", witnesses["effective_date"].text)
            or binding["effective_date"] != "2023-09-30" or witnesses["publication_date"].text != "3 October 2023"
            or binding["publication_date"] != "2023-10-03" or "Cowalinya" not in witnesses["caption"].text
            or not witnesses["row"].text.startswith("All     Inferred")
            or not witnesses["component_row"].text.startswith("All     Inferred")
            or grade.start_column <= witnesses["ce_excluded_grade"].end_column
            or witnesses["ce_excluded_grade_header"].text != "TREOMCE0"
            or grade.text != witnesses["companion_grade"].text):
        raise DocumentError("SCIENTIFIC_CONFLICT", "LINKED_RESOURCE_SCOPE_DATE_GRADE_OR_CUTOFF_MISMATCH")
    if ("A lower cut-off of 400 ppm total Rare Earth Oxides minus Cerium oxide (TREO-CeO2) was used" not in witnesses["cutoff"].text
            or "Reported above a cut-off grade of 400 ppm TREO-CeO2" != witnesses["summary_cutoff"].text
            or "Density: Tonnage was calculated using dry density." not in witnesses["dry_basis"].text
            or "JORC (2012 Edition) Inferred Mineral Resources for the Cowalinya rare earth project" not in witnesses["jorc"].text):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "LINKED_RESOURCE_DRY_JORC_SCOPE_NOT_BOUND")


def reviewed_linked_resource(pages, binding, publication_date):
    """Read all positions from the same exact edition and reconcile companion evidence."""
    review = binding["linked_report"]
    if review["rule"] != RULE or publication_date != binding["publication_date"]:
        raise DocumentError("SCIENTIFIC_CONFLICT", "LINKED_RESOURCE_POLICY_OR_PUBLICATION_UNBOUND")
    document = PDFDocument(binding["source_sha256"], pages, "native-pdf-layout")
    evidence = _tier(document, review["witnesses"])
    native = {key: _tier(document, spec) for key, spec in review["observations"].items()}
    if set(native) != set(VARIABLES):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "LINKED_RESOURCE_REQUIRES_THREE_DIRECT_ROLE_WITNESSES")
    ore, grade = (native[key]["value"] for key in ("ore_mt", "grade"))
    _check_scope(binding, evidence, grade, evidence["cutoff_value"])
    for point, summary in ((ore, evidence["summary_ore"]), (grade, evidence["summary_grade"])):
        if not reported_interval(summary.text)[1] <= Decimal(point.text) <= reported_interval(summary.text)[2]:
            raise DocumentError("SCIENTIFIC_CONFLICT", "LINKED_RESOURCE_SUMMARY_AND_DETAILED_VALUES_DISAGREE")
    components = {species: _tier(document, spec) for species, spec in review["component_cells"].items()}
    chemical = _chemical_join(evidence["definition"], evidence["duplicate_definition"], components, grade)
    context = {key: anchor.to_dict() for key, anchor in evidence.items()}
    proof = {"rule": RULE, "source_sha256": binding["source_sha256"], "scope": binding["scope_name"],
             "cutoff": {"amount": evidence["cutoff_value"].text, "unit": "ppm", "operator": ">",
                        "analyte": CERIUM_EXCLUDED_ANALYTE, "material_denominator": "WHOLE_ORE"},
             "witnesses": context, "treo_definition_reconciliation": chemical}
    proof["link_sha256"] = digest(proof)
    cells = []
    for variable, unit in zip(VARIABLES, ("Mt", "ppm", "t"), strict=True):
        spans = native[variable]
        value = spans["value"]
        narrative = variable == "contained_treo_kt"
        row = evidence["inventory_statement"] if narrative else evidence["row"]
        metadata = {"value_anchor": value.to_dict(), "header_anchor": spans["header"].to_dict(),
                    "unit_anchor": spans["unit"].to_dict(), "caption_anchors": [evidence["caption"].to_dict()],
                    "row_anchor": row.locator, "raw_rounding_interval": list(map(str, reported_interval(value.text)[1:])),
                    "context_links_not_established": [], "reported_significant_figures": None,
                    "linked_statement": proof}
        cells.append(ResourceCell(
            variable, value.text, unit, value.physical_page,
            "ASX report Resource Summary" if narrative else evidence["caption"].text,
            "Reported Total" if narrative else "All Inferred", spans["header"].text, row.text,
            chemical_basis="TREO", evidence_context={"native_table_binding": metadata},
            material_basis="WHOLE_ORE", denominator_basis="WHOLE_ORE" if variable == "grade" else None,
        ))
    check_resource_estimate(tuple(cells), native_precision=True)
    return (ResourceStatement(
        binding["scope_name"], binding["cutoff"]["value"], binding["effective_date"], True, tuple(cells),
        tuple((anchor.physical_page, anchor.text) for anchor in evidence.values()), INFERRED_ONLY,
        "ppm", CERIUM_EXCLUDED_ANALYTE, "TREO", tuple(sorted(TOTAL_REO_15)), "JORC 2012", "MINERAL_RESOURCE",
    ),)
