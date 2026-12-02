"""Reconcile witnessed detailed resource rows with a directly reported total."""

from dataclasses import replace
from decimal import Decimal
from datetime import date
import re
from statistics import median

from .comparability import TOTAL_REO_15
from .documents import DocumentError, PDFDocument
from .normalization import reported_interval
from .observations import NUMBER, digest, exact_value
from .resource_measurements import ResourceCell, ResourceStatement, VARIABLES, check_resource_estimate
from .resource_policy import (
    CERIUM_EXCLUDED_ANALYTE, CITED_CUTOFF_TABLE_RULE, FIRST_PUBLICATION_UPPER_BOUND, FIRST_PUBLIC_RESOURCE_RULE,
    EFFECTIVE_DATE_PUBLICATION_RULE, INFERRED_ONLY, LINKED_RESOURCE_RULE,
)
from .resource_table_binding import Span, column_spans_overlap, is_numbered_table_caption, original_line_span, printed_unit
from .resource_statement_text import flatten_report_text, has_jorc_2012_statement, reported_cutoff_matches, reported_date_matches

_FIRST_DISCLOSURE = re.compile(
    r"\bthis is the first\b.{0,70}\bmineral resource(?: estimate)? reported\b"
    r"|\b(?:is pleased to announce|announces)\b.{0,85}\bmaiden\b.{0,60}\bmineral resource\b", re.I,
)
_PUBLISHES_UPDATE = re.compile(r"\bis pleased to (?:report|announce) an updated\b.{0,30}\bmineral resource\b", re.I)
_FIRST_UPDATE = re.compile(r"\bthis first update of (?:our|the)\b.{0,50}\bmineral resource from\b", re.I)
_ANNOUNCES_UPDATE = re.compile(
    r"\b(?:announce|announces) (?:a|an) mineral resource estimate (?:\(mre\) )?update\b"
    r"|^mineral resource estimate doubles at\b", re.I,
)
_DISTINCT_EARLIER_ESTIMATE = re.compile(
    r"\b(?:mre|mineral resource estimate) has (?:doubled|increased from|decreased from)\b.{0,40}"
    r"\bpreviously announced mineral resource estimate\b", re.I,
)
_ASX_EARLIER_DATE = re.compile(r"\brefer ASX announcement ([0-9]{1,2})/([0-9]{1,2})/([0-9]{2}|[0-9]{4})\b", re.I)
_REPUBLICATION = re.compile(r"\b(?:previously|originally|prior|reissued|reproduced|superseded)\b", re.I)
_CITED_AMOUNTS = re.compile(
    rf"\bstands at\s+({NUMBER})\s*Mt\s+at\s+({NUMBER})\s*ppm\s+TREO"
    rf"\s+for\s+({NUMBER})\s*t\s+of contained REO\b", re.I,
)
_CITED_UNITS = {
    "grade": re.compile(r"\bGrade\s*\(ppm\)", re.I),
    "contained_treo_kt": re.compile(r"\bContained tonnes\b", re.I),
}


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


def _original_estimate_update(document, spec, declaration, publication):
    """Prove the fresh estimate and its expressly distinct earlier ASX edition."""
    if not _ANNOUNCES_UPDATE.search(declaration["quote"]):
        return None
    page = declaration["physical_page"]
    earlier = located_statement_quote(document, page, spec["earlier_estimate"])
    reference = located_statement_quote(document, page, spec["earlier_announcement"])
    if not earlier or not reference or not _DISTINCT_EARLIER_ESTIMATE.search(earlier["quote"]):
        return None
    match = _ASX_EARLIER_DATE.search(reference["quote"])
    if not match:
        return None
    day, month, year = map(int, match.groups())
    try:
        earlier_day = date(2000 + year if year < 100 else year, month, day)
    except ValueError:
        return None
    if earlier_day >= date.fromisoformat(publication):
        return None
    return {"earlier_estimate": earlier, "earlier_announcement": reference,
            "earlier_publication_date": earlier_day.isoformat()}


def discover_first_publication_witness(document, scope_reference, publication):
    """Locate an unambiguous, same-scope first disclosure on the original cover."""
    if not scope_reference or len(scope_reference) < 5 or not publication or len(publication) != 10:
        return None
    scope = re.compile(rf"\b{re.escape(scope_reference)}\b", re.I)
    blocks = [flatten_report_text(block.text) for block in document.blocks(1)]
    declarations = [text for text in blocks if scope.search(text) and _FIRST_DISCLOSURE.search(text)
                    and not _REPUBLICATION.search(text)]
    published = date.fromisoformat(publication)
    token = re.compile(rf"\b0?{published.day}\s+{published:%B}\s*,?\s+{published.year}\b", re.I)
    dates = [match.group() for text in blocks for match in token.finditer(text)]
    if len(declarations) != 1 or len(dates) != 1:
        return None
    return {"scope_reference": scope_reference, "declaration": {"page": 1, "quote": declarations[0]},
            "date": {"page": 1, "quote": dates[0]}}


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
    date_policy = binding.get("estimate_publication_policy")
    update_witness = None
    if not _FIRST_DISCLOSURE.search(quote):
        if date_policy == EFFECTIVE_DATE_PUBLICATION_RULE and "earlier_estimate" in spec:
            update_witness = _original_estimate_update(document, spec, witness, publication)
        elif _PUBLISHES_UPDATE.search(quote) and "first_update" in spec:
            update = spec["first_update"]
            update_witness = located_statement_quote(document, update["page"], update["quote"])
            if (update_witness and (not _FIRST_UPDATE.search(update_witness["quote"])
                                    or not claim["page"] <= update["page"] <= caption[0].physical_page)):
                update_witness = None
        if not update_witness:
            return None
    return {
        **({"estimate_publication_policy": date_policy} if date_policy else {}),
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


_PRECISION_NOTE = re.compile(
    r"\bvalues in this table are not rounded\b[^.;]*;\s*the reported mineral resource is shown,"
    r"\s*rounded,\s*in Table\s+([1-9]\d*)\b", re.I,
)
_REPORTED_ROW = re.compile(rf"^\s*({NUMBER})\s*\(\s*(?:reported|base[ -]case)\s*\)", re.I)
_PRECISION_WINDOW = re.compile(r"\brevenue factor\s+(\d+(?:\.\d+)?)\b", re.I)
_PRECISION_HEADERS = {
    "ore_mt": re.compile(r"Tonnage|Tonnes|Total tonnes", re.I),
    "grade": re.compile(r"TREO(?:\s*\((?:ppm|%)\))?", re.I),
    "contained_treo_kt": re.compile(r"Contained(?:\s+TREO)?", re.I),
}
_PRECISION_UNITS = {"ore_mt": {"t", "kt", "Mt"}, "grade": {"ppm", "%"}, "contained_treo_kt": {"t", "kt", "Mt"}}


def _precision_originals(document, spec, statement, binding):
    anchors = {key: located_statement_quote(document, **spec[key])
               for key in ("precision_note", "primary_scope", "detail_scope")}
    if any(anchor is None for anchor in anchors.values()):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EVIDENCE_UNBOUND")
    cited = _PRECISION_NOTE.search(anchors["precision_note"]["quote"])
    primary = re.match(r"Table\s+([1-9]\d*)\b", binding["table"]["caption"], re.I)
    window = [_PRECISION_WINDOW.search(anchors[key]["quote"]) for key in ("primary_scope", "detail_scope")]
    page = spec["caption"]["page"]
    positions = [anchors[key]["physical_page"] for key in ("precision_note", "primary_scope", "detail_scope")]
    primary_scope, detail_scope = (anchors[key]["quote"] for key in ("primary_scope", "detail_scope"))
    if (cited is None or primary is None or cited[1] != primary[1] or positions != [page, binding["page"], page]
            or page <= binding["page"] or not re.search(rf"\bTable\s+{primary[1]}\b", primary_scope, re.I)
            or not all(re.search(r"\boptimised pit shells?\b", quote, re.I) for quote in (primary_scope, detail_scope))
            or not re.search(r"\bInferred blocks\b.*?\bwhole blocks\b", detail_scope, re.I)
            or not all(window) or Decimal(window[0][1]) != Decimal(window[1][1])
            or statement.cutoff is None or statement.category != INFERRED_ONLY):
        raise DocumentError("SCIENTIFIC_CONFLICT", "RESOURCE_STATEMENT_CONFLICT")
    return anchors


def _precision_row(document, spec, statement):
    caption = _span(document, spec["caption"])
    cutoff = _span(document, spec["cutoff"])
    basis = tuple(_span(document, anchor) for anchor in spec["cutoff_header"])
    units = " ".join(anchor.text for anchor in basis)
    printed = rf"cut[- ]off\s+\(\s*{re.escape(statement.cutoff_unit)}\s+{re.escape(statement.cutoff_analyte)}\s*\)"
    if (not re.fullmatch(printed, units, re.I) or not basis
            or any(anchor.physical_page != cutoff.physical_page or not caption.line < anchor.line < cutoff.line
                   or not column_spans_overlap(anchor, cutoff) for anchor in basis)):
        raise DocumentError("SCIENTIFIC_CONFLICT", "RESOURCE_STATEMENT_CONFLICT")
    lines = document.locate(caption.physical_page).text.splitlines()
    start = caption.line
    end = next((index for index in range(start, len(lines)) if is_numbered_table_caption(lines[index])), len(lines))
    choices = [(index + 1, match) for index in range(start, end) if (match := _REPORTED_ROW.match(lines[index]))]
    if (not is_numbered_table_caption(caption.text) or str(statement.cutoff_analyte).casefold() not in caption.text.casefold()
            or not re.search(r"\bInferred Mineral Resource\b", caption.text, re.I)
            or cutoff.physical_page != caption.physical_page or len(choices) != 1
            or choices[0][0] != cutoff.line or choices[0][1][0].strip() != cutoff.text
            or exact_value(choices[0][1][1]) != exact_value(statement.cutoff)):
        raise DocumentError("SCIENTIFIC_CONFLICT", "RESOURCE_STATEMENT_CONFLICT")
    return caption, cutoff, document.locate(cutoff.physical_page, line=cutoff.line)


def _precision_cell(old, spans, caption, cutoff, row, proof):
    header, unit, value = (spans[key] for key in ("header", "unit", "value"))
    raw_unit = printed_unit(unit.text.split()[-1])
    if (not _PRECISION_HEADERS[old.variable].fullmatch(header.text) or raw_unit not in _PRECISION_UNITS[old.variable]
            or (old.variable == "contained_treo_kt" and "TREO" not in unit.text)
            or any(item.physical_page != caption.physical_page for item in (header, unit, value))
            or not (caption.line < header.line <= unit.line < cutoff.line == value.line)
            or value.start_column <= cutoff.end_column
            or not column_spans_overlap(header, value) or not column_spans_overlap(unit, value)
            or not re.fullmatch(NUMBER, value.text)):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EVIDENCE_UNBOUND")
    original = old.evidence_context["native_table_binding"]
    superseded = {"parent_header_anchor", "header_tier_anchors", "source_alignment_offsets", "detection_rule", "footnote_marker_anchor"}
    evidence = {**{key: item for key, item in original.items() if key not in superseded},
                "native_unit": raw_unit, "caption_anchors": [caption.to_dict()], "header_anchor": header.to_dict(),
                "layout_method": "ISSUER_REPORTED_PRECISION_ROW",
                "unit_anchor": unit.to_dict(), "value_anchor": value.to_dict(), "row_anchor": row.locator,
                "raw_rounding_interval": list(map(str, reported_interval(value.text)[1:])),
                "reported_significant_figures": None, "unbound_native_numeric_tokens": [],
                "supplementary_printed_precision": {**proof, "original_rounded_reading": {
                    "value": old.token, "unit": old.raw_unit, "anchor": original["value_anchor"], "quote": old.quote,
                }}}
    return replace(old, token=value.text, raw_unit=raw_unit, page=value.physical_page, table=caption.text,
                   row=cutoff.text, column=header.text, quote=row.text, conflict=None,
                   evidence_context={"native_table_binding": evidence})


def reconcile_reported_precision_row(statement, document, binding):
    """Use a publisher-linked higher-precision row for the same stated resource."""
    spec = binding.get("supplementary_printed_precision")
    if spec is None or not statement.primary:
        return statement
    observed = {cell.variable: cell for cell in statement.measurements}
    if (set(observed) != set(VARIABLES) or set(spec["observations"]) != set(VARIABLES)
            or any(cell.evidence_issue or cell.conflict not in (None, "TONNAGE_GRADE_CONTAINED_MISMATCH")
                   or cell.chemical_correction or cell.material_correction or cell.material_basis != "WHOLE_ORE"
                   for cell in observed.values())):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EVIDENCE_UNBOUND")
    anchors = _precision_originals(document, spec, statement, binding)
    caption, cutoff, row = _precision_row(document, spec, statement)
    native = {name: _tier(document, value) for name, value in spec["observations"].items()}
    positions = [native[name]["value"].start_column for name in VARIABLES]
    if positions != sorted(set(positions)):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EVIDENCE_UNBOUND")
    proof = {"rule": "issuer-linked-supplementary-precision-row-v1", "source_sha256": document.source_sha256,
             "scope": statement.scope, "selected_cutoff": cutoff.to_dict(), **anchors}
    measurements = tuple(_precision_cell(observed[name], native[name], caption, cutoff, row, proof)
                         for name in VARIABLES)
    check_resource_estimate(measurements, native_precision=True)
    return replace(statement, measurements=measurements)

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
    if review["rule"] != LINKED_RESOURCE_RULE or publication_date != binding["publication_date"]:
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
    proof = {"rule": LINKED_RESOURCE_RULE, "source_sha256": binding["source_sha256"], "scope": binding["scope_name"],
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


def _positional_fields(line, fields, page, line_number):
    terms = [r"\s+".join(map(re.escape, term.split())) for term in fields]
    pattern = r"\s*" + r"\s+".join(f"({term})" for term in terms) + r"\s*"
    match = re.fullmatch(pattern, line)
    if match is None:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_TABLE_HEADER_CHANGED")
    return tuple(Span(page, line_number, match.start(i) + 1, match.end(i), match[i])
                 for i in range(1, len(fields) + 1))


def _threshold_row(lines, page, header_line, headers, threshold):
    matches = []
    for index in range(header_line, len(lines)):
        if not lines[index].strip() or is_numbered_table_caption(lines[index]):
            break
        tokens = tuple(re.finditer(r"\S+", lines[index]))
        if (len(tokens) != len(headers) or any(not re.fullmatch(NUMBER, token[0]) for token in tokens)
                or exact_value(tokens[0][0]) != threshold):
            continue
        values = tuple(Span(page, index + 1, token.start() + 1, token.end(), token[0]) for token in tokens)
        offsets = [value.start_column + value.end_column - header.start_column - header.end_column
                   for value, header in zip(values, headers, strict=True)]
        if max(abs(offset - median(offsets)) for offset in offsets) > 8:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_TABLE_COLUMN_ALIGNMENT_UNBOUND")
        matches.append(values)
    if len(matches) != 1:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_TABLE_THRESHOLD_ROW_NOT_UNIQUE")
    return matches[0]


def _cited_table(document, spec, threshold):
    page = spec["page"]
    lines = tuple(document.locate(page).text.splitlines())
    caption = original_line_span(lines, spec["caption_line"], page)
    tier = original_line_span(lines, spec["tier_line"], page)
    header_line = spec["header_line"]
    match = re.match(r"Table\s+([1-9]\d*)\b", caption.text, re.I)
    if (match is None or not re.search(r"\bTREO\b", caption.text, re.I)
            or not re.search(r"\bcut[ -]?off\b", caption.text, re.I)
            or not caption.line < tier.line < header_line <= len(lines)
            or any(is_numbered_table_caption(line) for line in lines[caption.line:header_line])):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_TABLE_OR_HEADER_UNBOUND")
    labels = tuple(spec["headers"])
    if labels[:2] != ("TREO ppm", "Million") or len(set(labels)) != len(labels):
        # The second table can have a standalone ppm MREO column, distinct from its cutoff header.
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_TABLE_COLUMN_ROLES_UNBOUND")
    headers = _positional_fields(lines[header_line - 1], labels, page, header_line)
    values = _threshold_row(lines, page, header_line, headers, threshold)
    return match[1], caption, tier, {span.text: (span, value) for span, value in zip(headers, values, strict=True)}


def _cited_cutoff_witnesses(document, review, binding):
    fields = ("citation", "project_title", "jorc", "annex_scope", "dry_basis", "chemistry")
    witnesses = {name: located_statement_quote(document, **review[name]) for name in fields}
    if any(anchor is None for anchor in witnesses.values()):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_STATEMENT_WITNESS_UNBOUND")
    scope = review["scope_reference"]
    citation = witnesses["citation"]["quote"]
    cutoff = binding["cutoff"]
    if (not all(re.search(rf"\b{re.escape(scope)}\b", value, re.I) for value in (
            citation, witnesses["project_title"]["quote"], witnesses["annex_scope"]["quote"], binding["scope_name"]))
            or not re.search(r"\bInferred Mineral Resource\b", citation, re.I)
            or not reported_cutoff_matches(cutoff, (citation,))
            or (cutoff["analyte"], cutoff["unit"]) != ("TREO", "ppm")
            or not has_jorc_2012_statement(witnesses["jorc"]["quote"])
            or not re.search(r"\btonnages?\b.*\bdry\s+(?:basis|weight|density)\b", witnesses["dry_basis"]["quote"], re.I)
            or not re.search(r"\bsum of the rare-earth oxides\s*\+\s*yttrium oxide\b.*\bscandium oxide not included\b",
                             witnesses["chemistry"]["quote"], re.I)):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_SCOPE_CATEGORY_OR_BASIS_UNBOUND")
    return witnesses


def _check_cited_cutoff_annex(document, witnesses, inventory_page):
    annex = witnesses["jorc"]["physical_page"]
    last = max(witnesses[name]["physical_page"] for name in ("annex_scope", "dry_basis", "chemistry"))
    if (inventory_page >= annex or any(witnesses[name]["physical_page"] < annex
                                       for name in ("annex_scope", "dry_basis", "chemistry"))
            or any(not re.search(r"\bCriteria\s+JORC Code explanation\s+Commentary\b",
                                 document.locate(page).text, re.I)
                   for page in range(annex, last + 1))):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_JORC_ANNEX_UNBOUND")


def _check_cited_cutoff_inventory(citation, grade_fields, inventory_fields):
    amounts = _CITED_AMOUNTS.search(citation)
    if amounts is None:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_DECLARED_AMOUNTS_UNBOUND")
    readings = ((grade_fields["Million"][1], inventory_fields["Million"][1]), (grade_fields["TREO"][1],),
                (inventory_fields["TREO"][1],))
    for reported, table_values in zip(amounts.groups(), readings, strict=True):
        intervals = [reported_interval(token)[1:] for token in (reported, *(span.text for span in table_values))]
        if max(interval[0] for interval in intervals) > min(interval[1] for interval in intervals):
            raise DocumentError("SCIENTIFIC_CONFLICT", "CITED_CUTOFF_DECLARED_AMOUNTS_DISAGREE")


def _cited_cutoff_components(fields):
    members = {label: pair for label, pair in fields.items() if label in TOTAL_REO_15}
    candidates = set(fields) - {"TREO ppm", "Million", "TREO", "TREO-CeO2"}
    if candidates != set(TOTAL_REO_15) or "TREO" not in fields:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_OXIDE_COMPONENTS_UNBOUND")
    intervals = tuple(reported_interval(value.text) for _, value in members.values())
    lows = sum(interval[1] for interval in intervals)
    highs = sum(interval[2] for interval in intervals)
    _, grade_low, grade_high = reported_interval(fields["TREO"][1].text)
    if lows > grade_high or grade_low > highs:
        raise DocumentError("SCIENTIFIC_CONFLICT", "CITED_CUTOFF_TREO_COMPONENT_INTERVAL_CONFLICT")
    return {label: {"header": header.to_dict(), "value": value.to_dict()}
            for label, (header, value) in sorted(members.items())}


def _cited_cutoff_cell(variable, field, unit, table, document, link, *, species=None):
    _, caption, tier, fields = table
    header, value = fields[field]
    row = document.locate(value.physical_page, line=value.line)
    unit_anchor = header
    column = header.text
    unit_pattern = _CITED_UNITS["grade"] if species else _CITED_UNITS.get(variable)
    if unit_pattern:
        match = unit_pattern.search(tier.text)
        if match is None:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_TABLE_UNIT_UNBOUND")
        unit_anchor = Span(tier.physical_page, tier.line, tier.start_column + match.start(),
                           tier.start_column + match.end() - 1, match[0])
        column = header.text if species else f"{match[0]}: {header.text}"
    raw_interval = [format(bound, "f") for bound in reported_interval(value.text)[1:]]
    metadata = {"value_anchor": value.to_dict(), "header_anchor": header.to_dict(),
                "unit_anchor": unit_anchor.to_dict(), "caption_anchors": [caption.to_dict()],
                "row_anchor": row.locator, "raw_rounding_interval": raw_interval,
                "linked_statement": link, "context_links_not_established": [], "reported_significant_figures": None}
    if species:
        metadata["reviewed_composition_component"] = True
    return ResourceCell(variable, value.text, unit, value.physical_page, caption.text, fields["TREO ppm"][1].text,
                        column, row.text, chemical_basis=species or "TREO", material_basis="WHOLE_ORE",
                        denominator_basis="WHOLE_ORE" if species or variable == "grade" else None,
                        evidence_context={"native_table_binding": metadata})


def reviewed_cited_cutoff_resource(pages, binding, publication_date):
    """Extract a selected threshold and its direct inventory from cited companion tables."""
    review = binding["cited_cutoff_tables"]
    if review["rule"] != CITED_CUTOFF_TABLE_RULE or binding["publication_date"] != publication_date:
        raise DocumentError("SCIENTIFIC_CONFLICT", "CITED_CUTOFF_POLICY_OR_PUBLICATION_UNBOUND")
    document = PDFDocument(binding["source_sha256"], pages, "native-pdf-layout")
    witnesses = _cited_cutoff_witnesses(document, review, binding)
    threshold = exact_value(binding["cutoff"]["value"])
    grade, inventory = (_cited_table(document, review[key], threshold) for key in ("grades", "inventory"))
    caption_ids = [grade[0], inventory[0]]
    citation = witnesses["citation"]["quote"]
    cited = re.findall(r"\bTable\s+([1-9]\d*)\b", citation, re.I)
    if (cited != caption_ids or len(set(cited)) != 2 or grade[1].physical_page >= inventory[1].physical_page
            or witnesses["citation"]["physical_page"] >= grade[1].physical_page
            or not re.search(r"\bTonnes\b.*\bGrade\s*\(ppm\)", grade[2].text, re.I)
            or not re.search(r"\bTonnes\b.*\bContained tonnes\b", inventory[2].text, re.I)
            or set(inventory[3]) != {"TREO ppm", "Million", "ppm", "MREO", "TREO"}
            or exact_value(grade[3]["Million"][1].text) != exact_value(inventory[3]["Million"][1].text)):
        raise DocumentError("SCIENTIFIC_CONFLICT", "CITED_CUTOFF_COMPANION_TABLES_DISAGREE")
    title = _span(document, review["title_position"])
    if title.text != witnesses["project_title"]["quote"]:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_PROJECT_TITLE_UNBOUND")
    _check_cited_cutoff_annex(document, witnesses, inventory[1].physical_page)
    _check_cited_cutoff_inventory(citation, grade[3], inventory[3])
    for name, table in (("grade_cutoff", grade), ("inventory_cutoff", inventory)):
        _, cutoff_value = table[3]["TREO ppm"]
        witnesses[name] = {**cutoff_value.to_dict(), "source_sha256": document.source_sha256,
                           "quote": document.locate(cutoff_value.physical_page, line=cutoff_value.line).text}
    first = first_publication_upper_bound(document, binding, (title, grade[1], inventory[1]), effective_date=None)
    if first is None:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CITED_CUTOFF_ESTIMATE_DATE_UNBOUND")
    cutoff = binding["cutoff"]
    proof = {"rule": CITED_CUTOFF_TABLE_RULE, "source_sha256": document.source_sha256,
             "scope": binding["scope_name"], "cutoff": {"amount": cutoff["value"], "unit": cutoff["unit"],
                 "analyte": cutoff["analyte"], "reported": cutoff["reported"], "material_denominator": "WHOLE_ORE"},
             "witnesses": witnesses,
             "treo_components": _cited_cutoff_components(grade[3])}
    proof["link_sha256"] = digest(proof)
    cells = tuple(_cited_cutoff_cell(variable, field, unit, table, document, proof) for variable, field, unit, table in (
        ("ore_mt", "Million", "Mt", grade), ("grade", "TREO", "ppm", grade),
        ("contained_treo_kt", "TREO", "t", inventory),
    ))
    check_resource_estimate(cells, native_precision=True)
    components = ()
    if review.get("emit_verified_components") is True:
        components = tuple(_cited_cutoff_cell(f"{species.lower()}_ppm", species, "ppm", grade, document, proof,
                                              species=species) for species in proof["treo_components"])
    return (ResourceStatement(binding["scope_name"], binding["cutoff"]["value"], None, True, cells + components,
                              tuple((anchor["physical_page"], anchor["quote"]) for anchor in witnesses.values()),
                              INFERRED_ONLY, "ppm", "TREO", "TREO", tuple(sorted(TOTAL_REO_15)),
                              "JORC 2012", "MINERAL_RESOURCE", first),)
