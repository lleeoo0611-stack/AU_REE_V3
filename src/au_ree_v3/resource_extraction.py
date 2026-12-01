"""Native PDF strategies for whole-ore TREO Mineral Resource declarations."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
import re
import unicodedata

from .documents import DocumentError, PDFDocument
from .normalization import reported_interval
from .observations import CATEGORY, NUMBER, exact_value, read_resource
from .resource_basis import (
    HEAVY_MINERAL_MASS_FRACTION, explicit_heavy_mineral_grade, heavy_mineral_conversion, original_basis_witness,
    yttrium_exclusion_proof,
)
from .comparability import TOTAL_REO_15
from .resource_measurements import (
    CANONICAL_UNITS, VARIABLES, ResourceCell, ResourceStatement, check_resource_estimate, reconcile_printed_resource_cells,
)
from .resource_statement_binding import (
    first_publication_upper_bound, located_printed_reading, located_statement_quote, printed_resource_identity,
    reconcile_reported_precision_row, reviewed_cited_cutoff_resource, reviewed_linked_resource,
)
from .resource_policy import CONVERTED_FROM_HM_BASIS, NON_TREO_CUTOFF_ANALYTES, TREO_EXCLUDES_Y2O3
from .resource_statement_text import (
    cutoff_note_groups, explicit_cutoff_literals, flatten_report_text, has_jorc_2012_statement,
    reported_cutoff_matches, reported_date_matches, reported_treo_species, row_note_marker,
)
from .resource_table_binding import is_numbered_table_caption, reviewed_table_rows


def _unique(pattern: str, text: str, reason: str) -> re.Match:
    matches = list(re.finditer(pattern, text, flags=re.I))
    if len(matches) != 1:
        raise DocumentError("EVIDENCE_INSUFFICIENT", reason)
    return matches[0]


def _cells(tokens, page, table, row, quote, *, mass_unit="t"):
    return tuple(
        ResourceCell(variable, token, unit, page, table, row, column, quote)
        for variable, token, unit, column in zip(
            VARIABLES, tokens, ("Mt", "%", mass_unit), ("Tonnage", "TREO grade", "Contained TREO"), strict=True,
        )
    )


def _check_jorc_and_disclosure(pages: tuple[str, ...], publication_date: str) -> None:
    publication = date.fromisoformat(publication_date)
    first = flatten_report_text(pages[0])
    printed_day = re.escape(f"{publication.day} {publication:%B %Y}")
    if not re.search(rf"\bASX Announcement\s+{printed_day}\b", first, flags=re.I):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_DISCLOSURE_DATE_UNBOUND")
    if not re.search(r"\bJORC(?: Code)?\)?[,]?\s+2012\b", first, flags=re.I):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "JORC_2012_UNBOUND")


def _reconcile_quantities(statement, document, first, second, kind):
    cells = []
    for base, alternative in zip(first, second, strict=True):
        pair = (base, alternative)
        witnesses = [located_printed_reading(document, cell, role) for cell, role in zip(pair, kind, strict=True)]
        identity = printed_resource_identity(statement, document, base.variable, "TREO",
                                             "WHOLE_ORE" if base.variable == "grade" else None)
        cells.extend(reconcile_printed_resource_cells(pair, witnesses, identity))
    return tuple(cells)


def _mt_weld_precision(statement, pages, binding, evidence):
    document = PDFDocument(binding["precision_source_edition_sha256"], pages, "native-pdf-layout")
    table_cells = tuple(replace(cell, token=token, table=evidence.table, row="Total", quote=evidence.quotes[2])
                        for cell, token in zip(statement.measurements, evidence.table_tokens, strict=True))
    narrative_mass = replace(statement.measurements[2], token=evidence.narrative_mass_token, raw_unit="million tonnes",
                             table="Narrative", row="Resource estimate", quote=evidence.quotes[0])
    amounts = _reconcile_quantities(statement, document, statement.measurements[:2], table_cells[:2], ("NARRATIVE", "TABLE"))
    contained = _reconcile_quantities(statement, document, table_cells[2:], (narrative_mass,), ("TABLE", "NARRATIVE"))
    cells = _checked_selected_precision_bundle((*amounts, *contained))
    return replace(statement, measurements=cells)


def _checked_selected_precision_bundle(cells):
    if len(cells) == len(VARIABLES):
        try:
            check_resource_estimate(cells)
        except DocumentError as error:
            return tuple(replace(cell, conflict=cell.conflict or str(error)) for cell in cells)
    return cells


def narrative_table(pages: tuple[str, ...], binding: dict, publication_date: str) -> tuple[ResourceStatement, ...]:
    """Join an explicit narrative measurement to its cited same-page resource total."""
    settings = dict(
        binding, source={"publication_date": publication_date},
        material_basis="WHOLE_ORE", chemical_basis="TREO", category=CATEGORY,
    )
    precision = binding.get("precision_source_edition_sha256")
    evidence = read_resource(pages, settings, defer_printed_precision=bool(precision))
    page = binding["page"]
    measurements = tuple(
        ResourceCell(variable, token, unit, page, table, row, column, quote)
        for variable, token, unit, table, row, column, quote in zip(
            VARIABLES, evidence.tokens, ("million tonnes", "%", "‘000 tonnes"),
            ("Narrative", "Narrative", evidence.table), ("Resource estimate", "Resource estimate", "Total"),
            ("Tonnage", "TREO grade", "Contained TREO"), evidence.quotes, strict=True,
        )
    )
    statement = ResourceStatement(binding["scope_name"], evidence.cutoff_grade, binding["effective_date"], True,
                                  measurements, ((page, evidence.title), (page, evidence.definition)))
    return (_mt_weld_precision(statement, pages, binding, evidence) if precision else statement,)


def classified_sections(pages: tuple[str, ...], binding: dict, publication_date: str) -> tuple[ResourceStatement, ...]:
    """Keep classification totals separate from component deposit subtotals."""
    _check_jorc_and_disclosure(pages, publication_date)
    page_number = binding["page"]
    page = pages[page_number - 1]
    deposit = re.escape(binding["deposit_name"])
    period = date.fromisoformat(binding["effective_date"])
    effective = re.escape(f"{period.day} {period:%B %Y}")
    title = _unique(
        rf"(Table [0-9]+): Mineral Resource estimate for the {deposit} deposit as at {effective} "
        rf"reported above a ({NUMBER})\s*% TREO cut-off grade\.",
        flatten_report_text(page), "ESTIMATE_TITLE_OR_EFFECTIVE_DATE_UNBOUND",
    )
    headers = _unique(
        r"Tonnage\s+TREO\s+Dy2O3\s+Y2O3\s+Tb4O7\s+TREO\s+Classification\s+TREO\s+Mt\s+%\s+kg/t\s+kg/t\s+kg/t\s+%\s+t",
        flatten_report_text(page), "CLASSIFICATION_TABLE_UNITS_UNBOUND",
    )
    definition = _unique(r"TREO = Total Rare Earth Oxides [–-] [^.]+\bY2O3\.", flatten_report_text(page), "TREO_DEFINITION_UNBOUND")
    section_pattern = re.compile(rf"(?mi)^\s*{deposit} (.*?) Mineral Resource estimate[ \t]*$")
    sections = list(section_pattern.finditer(page))
    chosen = binding["section"]
    if sum(section[1] == chosen for section in sections) != 1:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "APPROVED_RESOURCE_SCOPE_UNBOUND")
    observations = []
    totals_pattern = re.compile(rf"(?mi)^[ \t]*(Total|Subtotal)[ \t]+({NUMBER})(?:[ \t]+({NUMBER})){{6}}[ \t]*$")
    tail = re.split(r"(?mi)^\s*Notes:", page, maxsplit=1)[0]
    for index, section in enumerate(sections):
        start = section.end()
        end = sections[index + 1].start() if index + 1 < len(sections) else len(tail)
        window = page[start:end]
        classification = all(re.search(rf"(?mi)^\s*{category}\s+{NUMBER}", window)
                             for category in ("Measured", "Indicated", "Inferred"))
        matches = list(totals_pattern.finditer(window))
        if not classification or len(matches) != 1:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "CLASSIFICATION_SECTION_TOTAL_UNBOUND")
        total = matches[0]
        cells = re.findall(NUMBER, total[0])
        primary = section[1] == chosen
        label = binding["scope_name"] if primary else f"{binding['deposit_name']} {section[1]} Mineral Resource"
        values = _cells((cells[0], cells[1], cells[6]), page_number, title[1], section[1] + " " + total[1], total[0].strip())
        check_resource_estimate(values)
        observations.append(ResourceStatement(
            label, title[2], binding["effective_date"], primary, values,
            ((page_number, title[0]), (page_number, headers[0]), (page_number, definition[0])),
        ))
    return tuple(observations)


def cutoff_series(pages: tuple[str, ...], binding: dict, publication_date: str) -> tuple[ResourceStatement, ...]:
    """Validate cutoff rows against their matching detailed JORC tables."""
    _check_jorc_and_disclosure(pages, publication_date)
    summary_page = binding["page"]
    details_page = binding["details_page"]
    page = pages[summary_page - 1]
    detailed = pages[details_page - 1]
    deposit = re.escape(binding["deposit_name"])
    title = _unique(
        rf"(Table [0-9]+): {deposit} Resource as adjusted for different cut-off grades\.",
        flatten_report_text(page), "CUTOFF_SERIES_SCOPE_UNBOUND",
    )
    table = page[page.index(title[0]):].splitlines()
    if len(table) < 4 or not re.search(
        r"Cut-Off\s+Resource\s+TREO\s+NdPr:TREO\s+Contained TREO\s+Contained NdPr "
        r"\(%TREO\)\s+\(Mt\)\s+\(%\)\s+\(%\)\s+\(t\)\s+\(t\)",
        flatten_report_text(" ".join(table[:3])), flags=re.I,
    ):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CUTOFF_SERIES_UNITS_UNBOUND")
    summary_row = re.compile(rf"\s*({NUMBER})\s+({NUMBER})\s+({NUMBER})\s+{NUMBER}%\s+({NUMBER})\s+{NUMBER}")
    source_sha = binding.get("precision_source_edition_sha256")
    document = PDFDocument(source_sha, pages, "native-pdf-layout") if source_sha else None
    result = []
    for row in table[3:]:
        match = summary_row.fullmatch(row)
        if not match:
            break
        threshold = match[1]
        prefix = rf"(Table [0-9]+): Summary of {deposit} Resources at {re.escape(threshold)}% TREO%? Cut-off\."
        detail_heading = _unique(prefix, detailed, "CUTOFF_DETAIL_SCOPE_UNBOUND")
        segment = re.split(r"(?mi)^\s*Table [0-9]+:", detailed[detail_heading.end():], maxsplit=1)[0]
        if not all(re.search(rf"(?mi)^\s*{category}\s+Subtotal\s+", segment)
                   for category in ("Measured", "Indicated", "Inferred")):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "CUTOFF_DETAIL_CLASSIFICATIONS_UNBOUND")
        if not re.search(r"\(Mt\)\s+\(%\)\s+Ratio \(%\)\s+TREO \(t\)", flatten_report_text(segment), flags=re.I):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "CUTOFF_DETAIL_UNITS_UNBOUND")
        detail_total = _unique(
            rf"(?m)^[ \t]*TOTAL[ \t]+({NUMBER})[ \t]+({NUMBER})[ \t]+{NUMBER}[ \t]+({NUMBER})[ \t]+{NUMBER}[ \t]*$",
            segment, "CUTOFF_DETAIL_TOTAL_UNBOUND",
        )
        summary_values = _cells(match.groups()[1:], summary_page, title[1], f"{threshold}% cutoff", row.strip())
        detail_values = _cells(detail_total.groups(), details_page, detail_heading[1], "Total", detail_total[0].strip())
        check_resource_estimate(summary_values)
        check_resource_estimate(detail_values)
        primary = exact_value(threshold) == exact_value(binding["primary_cutoff"])
        statement = ResourceStatement(
            binding["scope_name"], threshold, None, primary, (),
            ((summary_page, title[0]), (details_page, detail_heading[0]), (details_page, detail_total[0].strip())),
        )
        if document is not None:
            values = _checked_selected_precision_bundle(
                _reconcile_quantities(statement, document, summary_values, detail_values, ("TABLE", "TABLE")),
            )
        else:
            values = _legacy_cutoff_totals(summary_values, detail_values)
        result.append(replace(statement, measurements=values))
    if sum(item.primary for item in result) != 1:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "APPROVED_CUTOFF_UNBOUND")
    return tuple(result)


def _legacy_cutoff_totals(summary_values, detail_values):
    values = []
    for summary, detail in zip(summary_values, detail_values, strict=True):
        if Decimal(summary.value) == Decimal(detail.value):
            values.append(summary)
        else:
            conflict = ("CONFLICTING_CONTAINED_TREO_IN_SAME_STATEMENT" if summary.variable == "contained_treo_kt"
                        else "CONFLICTING_SUMMARY_DETAIL_VALUE")
            values.extend(replace(item, conflict=conflict) for item in (summary, detail))
    return tuple(values)


def _declared_context(pages: tuple[str, ...], binding: dict) -> tuple[tuple[int, str], ...]:
    context = []
    for item in binding["context"]:
        actual = flatten_report_text(pages[item["page"] - 1])
        quote = flatten_report_text(item["quote"])
        if quote.casefold() not in actual.casefold():
            raise DocumentError("EVIDENCE_INSUFFICIENT", "REVIEWED_STATEMENT_CONTEXT_UNBOUND")
        context.append((item["page"], quote))
    declared = " ".join(quote for _, quote in context)
    for key, reason in (("effective_date", "ESTIMATE_DATE_EVIDENCE_UNBOUND"),
                        ("publication_date", "ISSUER_DISCLOSURE_DATE_UNBOUND")):
        token = binding.get(key)
        if token:
            day_precision = len(token) == 10
            estimate = date.fromisoformat(token if day_precision else token + "-01")
            date_pattern = f"{estimate.day} {estimate:%B},? {estimate.year}" if day_precision else f"{estimate:%B %Y}"
            if not re.search(rf"\b{date_pattern}\b", declared, re.I):
                raise DocumentError("EVIDENCE_INSUFFICIENT", reason)
    cutoff = binding["cutoff"]
    reported_cutoff = re.search(NUMBER, cutoff["reported"])
    if (cutoff["reported"].casefold() not in declared.casefold() or reported_cutoff is None
            or exact_value(reported_cutoff[0]) != exact_value(cutoff["value"])
            or cutoff["unit"].casefold() not in cutoff["reported"].casefold()):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "CUTOFF_EVIDENCE_UNBOUND")
    return tuple(context)


def _chemical_holds(cells, binding):
    if binding.get("requires_chemical_review"):
        return tuple(replace(cell, evidence_issue="TREO_CHEMICAL_DEFINITION_UNBOUND") for cell in cells)
    return cells


def _positioned_oxide_columns(table, binding) -> None:
    """Validate the mapped value columns before interpreting a table as TREO."""
    labelled = {
        "treo": ("treo", "treo"),
        "% treo": ("% treo", "treo t"),
        "in-situ treo + y2o3": ("in-situ treo + y2o3 grade", "in-situ treo + y2o3"),
    }
    label = flatten_report_text(binding.get("reported_chemical_label") or "").casefold()
    grade, amount = table["columns"][1:]
    text = tuple(flatten_report_text(column["column"]).casefold() for column in (grade, amount))
    header = flatten_report_text(table["header"]).casefold()
    if (labelled.get(label) != text or any(column not in header for column in text)
            or re.search(r"\btreo\s*(?:\+|and)\s*(?:sc2o3|scandium|sc)\b", header)):
        raise DocumentError("SCIENTIFIC_CONFLICT", "NON_CANONICAL_TREO_VALUE_COLUMNS")


def positioned_total(pages: tuple[str, ...], binding: dict, publication_date: str | None) -> tuple[ResourceStatement, ...]:
    """Bind a fixed-column native total row to its scoped caption and original units."""
    context = _declared_context(pages, binding)
    page = binding["page"]
    table = binding["table"]
    raw_page = pages[page - 1]
    caption = _unique(re.escape(table["caption"]), raw_page, "POSITIONED_TABLE_SCOPE_UNBOUND")
    if "resource" not in caption[0].casefold() or re.search(r"ore reserve|exploration target", caption[0], re.I):
        raise DocumentError("SCIENTIFIC_CONFLICT", "MINERAL_RESOURCE_SCOPE_REQUIRED")
    relative = raw_page[caption.end():]
    # Restrict the numeric join to the caption's table, excluding following
    # reserve, prospect, and nested section tables on the physical page.
    window = re.split(r"(?mi)^[ \t]*(?:Table|Figure) [0-9]+[:. ]", relative, maxsplit=1)[0]
    row_label = table["row"]
    column_count = table["column_count"]
    numeric = r"(?P<tokens>" + NUMBER + (rf"[ \t]+{NUMBER}" * (column_count - 1)) + r")"
    row = _unique(rf"(?m)^[ \t]*{re.escape(row_label)}[ \t]+{numeric}[ \t]*$", window, "POSITIONED_TOTAL_ROW_UNBOUND")
    if flatten_report_text(table["header"]).casefold() not in flatten_report_text(window[:row.start()]).casefold():
        raise DocumentError("EVIDENCE_INSUFFICIENT", "POSITIONED_TABLE_UNITS_UNBOUND")
    _positioned_oxide_columns(table, binding)
    tokens = re.findall(NUMBER, row["tokens"])
    cells = tuple(
        ResourceCell(variable, tokens[column["index"]], column["unit"], page, table["caption"], row_label,
                     column["column"], row[0].strip())
        for variable, column in zip(VARIABLES, table["columns"], strict=True)
    )
    check_resource_estimate(cells)
    cutoff = binding["cutoff"]
    return (ResourceStatement(
        binding["scope_name"], cutoff["value"], binding.get("effective_date"), True,
        _chemical_holds(cells, binding), context,
        binding["category"], cutoff["unit"], cutoff["analyte"], binding.get("reported_chemical_label"),
    ),)


def narrative_ppm_total(pages: tuple[str, ...], binding: dict, publication_date: str | None) -> tuple[ResourceStatement, ...]:
    """Require exact ore tonnage and grade agreement between an issuer narrative and table."""
    context = _declared_context(pages, binding)
    page = binding["page"]
    summary_page = binding["summary_page"]
    text = flatten_report_text(pages[summary_page - 1])
    summary = _unique(
        rf"{re.escape(binding['narrative_lead'])} ({NUMBER}) Mt grading ({NUMBER}) ppm "
        rf"Total Rare Earth Oxides \(\"TREO\"\) for ({NUMBER}) tonnes of contained TREO\.",
        text, "PPM_NARRATIVE_QUANTITIES_UNBOUND",
    )
    raw_page = pages[page - 1]
    table = binding["table"]
    heading = _unique(re.escape(table["caption"]), raw_page, "PPM_TABLE_CAPTION_UNBOUND")
    window = raw_page[heading.end():]
    if flatten_report_text(table["header"]).casefold() not in flatten_report_text(window).casefold():
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PPM_TABLE_HEADER_UNBOUND")
    row = _unique(
        rf"(?m)^[ \t]*Total[ \t]+({NUMBER})[ \t]+({NUMBER})(?:[ \t]+{NUMBER}){{3}}[ \t]*$",
        window.split("Notes on Mineral Resource Estimation", 1)[0], "PPM_RESOURCE_TOTAL_ROW_UNBOUND",
    )
    source_sha = binding.get("precision_source_edition_sha256")
    if not source_sha and tuple(map(exact_value, row.groups())) != tuple(exact_value(summary[i]) for i in (1, 2)):
        raise DocumentError("SCIENTIFIC_CONFLICT", "NARRATIVE_AND_PPM_TOTAL_MISMATCH")
    cells = (
        ResourceCell("ore_mt", row[1], "Mt", page, heading[0], "Total", "Mt", row[0].strip()),
        ResourceCell("grade", row[2], "ppm", page, heading[0], "Total", "TREO", row[0].strip()),
        ResourceCell("contained_treo_kt", summary[3], "t", summary_page, "Issuer summary", "Maiden estimate",
                     "Contained TREO", summary[0]),
    )
    cutoff = binding["cutoff"]
    statement = ResourceStatement(
        binding["scope_name"], cutoff["value"], binding.get("effective_date"), True,
        (), context + ((summary_page, summary[0]),),
        binding["category"], cutoff["unit"], cutoff["analyte"], binding.get("reported_chemical_label"),
    )
    if source_sha:
        document = PDFDocument(source_sha, pages, "native-pdf-layout")
        narrative = tuple(replace(cell, page=summary_page, token=summary[index], table="Issuer summary",
                                  row="Maiden estimate", quote=summary[0]) for index, cell in enumerate(cells[:2], 1))
        quantities = _reconcile_quantities(statement, document, cells[:2], narrative, ("TABLE", "SUMMARY"))
        cells = _checked_selected_precision_bundle((*quantities, cells[2]))
    else:
        check_resource_estimate(cells)
    return (replace(statement, measurements=_chemical_holds(cells, binding)),)


_NATIVE_CONTEXT_ROLES = {
    "EFFECTIVE_DATE", "PUBLICATION_DATE", "CUTOFF", "JORC", "MATERIAL_BASIS", "CHEMICAL_DEFINITION",
    "SCOPE", "PRECISION",
}
_BULK_MATERIAL = re.compile(
    r"\b(?:whole[- ]ore|(?:dry|undiluted|in[- ]situ)\s+(?:ore|tonnage|tonnes|resource)|"
    r"tonnages?[^.]{0,48}dry\s+(?:weight\s+)?basis|dry\s+tonnage\s+basis|contained\s*\(in[- ]situ\)\s+resources)\b", re.I,
)
_NON_BULK = re.compile(r"\b(?:heavy\s+mineral|concentrat(?:e|es|ion)|wet\s+tonnage)\b", re.I)
_REPORTED_HM_MASS_FRACTION = re.compile(
    r"\b(?:total\s+HM|THM|total heavy minerals?)\b[^.]{0,110}\bpercent(?:age)?\s+of\s+(?:the\s+)?"
    r"(?:total\s+material|bulk\s+ore|whole[- ]ore)\b", re.I,
)
_WET_MASS_BASIS = re.compile(r"\bwet\s+(?:tonnage|weight|basis|ore|material)\b", re.I)
_CLASSIFICATIONS = ("MEASURED", "INDICATED", "INFERRED")
_ORIGINAL_CLASS_ROW = re.compile(r"^\s*(Measured|Indicated|Inferred)\s{2,}(?=[0-9-]|[–—])", re.I)


def _native_quote(pages, page, quote):
    if type(page) is not int or not 1 <= page <= len(pages) or not isinstance(quote, str):
        return None
    original = flatten_report_text(pages[page - 1])
    quote = flatten_report_text(quote)
    return quote if quote and original.casefold().count(quote.casefold()) == 1 else None


def _dated_jorc_annex(pages, caption, binding, link, first, last):
    """Require a citation from the statement and one continuous dated JORC annex."""
    heading = " ".join(span.text for span in caption)
    same_page = caption[0].physical_page
    start, end = link["start"]["page"], link["end"]["page"]
    reference = link.get("reference", {})
    citation = _native_quote(pages, reference.get("page"), reference.get("quote"))
    scope = link["scope_reference"].casefold()
    marker = re.match(r"(?:table|figure)\s+\d+\b", heading, re.I)
    dated_title = "JORC TABLE 1 ASSESSMENT CRITERIA FOR "
    if (not marker or not citation or reference["page"] != same_page or start <= same_page
            or not re.search(rf"\b{re.escape(marker[0])}\s+and\s+(?:the\s+)?attached JORC Table 1\b", citation, re.I)
            or not first.upper().startswith(dated_title) or scope not in first.casefold() or scope not in last.casefold()):
        return False
    effective = binding.get("effective_date")
    if not (reported_date_matches(heading, effective, effective=True) and reported_date_matches(first, effective, effective=True)):
        return False
    if sum(page.upper().count(dated_title) for page in pages) != 1:
        return False
    return all("JORC TABLE 1 ASSESSMENT CRITERIA" in flatten_report_text(page).upper() for page in pages[start - 1:end])


def _native_sections(pages, binding, caption, first_publication):
    heading = " ".join(span.text for span in caption)
    routes = []
    for link in binding.get("context_links", ()):
        phrase = link.get("scope_reference", "")
        start, end = link.get("start", {}), link.get("end", {})
        first = _native_quote(pages, start.get("page"), start.get("quote"))
        last = _native_quote(pages, end.get("page"), end.get("quote"))
        dated = link.get("kind") == "dated-jorc-annex-v1"
        first_annex = link.get("kind") == "first-publication-jorc-annex-v1"
        if not first or not last or phrase.casefold() not in heading.casefold():
            continue
        if first_annex:
            if not first_publication or phrase != first_publication["scope_reference"]:
                continue
        elif len(phrase.split()) < (2 if dated else 3):
            continue
        if not 1 <= start["page"] <= end["page"] <= len(pages):
            continue
        if dated:
            if _dated_jorc_annex(pages, caption, binding, link, first, last):
                routes.append((start["page"], end["page"]))
            continue
        bounded_statement = all(phrase.casefold() in item.casefold() for item in (first, last))
        reference = link.get("reference", {})
        cited = _native_quote(pages, reference.get("page"), reference.get("quote")) if reference else None
        appendix = bool(cited and phrase.casefold() in cited.casefold() and has_jorc_2012_statement(first)
                        and re.search(r"^Appendix\s+(?:A|One|1)\b", first, re.I)
                        and re.search(r"\bJORC Code Table 1,? included as Appendix\s+(?:A|One|1)\b", cited, re.I)
                        and sum(bool(re.search(r"(?im)^\s*Appendix\s+(?:A|One|1)\b[^\n]*JORC", body))
                                for body in pages) == 1)
        if bounded_statement or appendix:
            routes.append((start["page"], end["page"]))
    return tuple(routes)


def _native_link(binding, page, caption, quote, sections):
    if page in {span.physical_page for span in caption} or any(first <= page <= last for first, last in sections):
        return True
    reference = binding.get("statement_reference")
    heading = " ".join(span.text for span in caption)
    return bool(isinstance(reference, str) and len(reference.split()) >= 3
                and reference.casefold() in heading.casefold() and reference.casefold() in quote.casefold())


def _cutoff_region(pages, caption):
    first = caption[0]
    lines = pages[first.physical_page - 1].splitlines()
    end = next((index for index in range(caption[-1].line, len(lines)) if is_numbered_table_caption(lines[index])), len(lines))
    return tuple(lines[first.line - 1:end])


def reported_table_cutoff(pages, caption, row_label=""):
    """Read a unique cutoff from a caption or a numbered table-local note."""
    first = caption[0].line
    lines = _cutoff_region(pages, caption)
    marker = row_note_marker(row_label)
    groups = [(0, len(caption)), *cutoff_note_groups(lines, len(caption), marker)]
    found = {}
    for start, end in groups:
        quote = unicodedata.normalize("NFKC", flatten_report_text(" ".join(lines[start:end])))
        for _, match in explicit_cutoff_literals(quote):
            analyte = re.sub(r"\s+", "", match["analyte"].upper()).translate(str.maketrans("−–", "--"))
            key = exact_value(match["amount"]), match["unit"].lower(), analyte
            first_line, last_line = first + start, first + end - 1
            locator = f"PDF page {caption[0].physical_page}, "
            locator += f"line {first_line}" if first_line == last_line else f"lines {first_line}-{last_line}"
            found.setdefault(key, (f"{match['amount']} {match['unit']} {match['analyte']}", locator))
    return next(iter(found.values())) if len(found) == 1 else None


def _native_context(document, binding, caption):
    pages = document.pages
    context = []
    roles = {}
    disconnected = []
    effective = binding.get("effective_date")
    first_publication = first_publication_upper_bound(document, binding, caption, effective_date=effective)
    sections = _native_sections(pages, binding, caption, first_publication)
    cutoff_witnesses = []
    for item in binding.get("context", ()):
        role, page = item.get("role"), item.get("page")
        quote = _native_quote(pages, page, item.get("quote"))
        if role not in _NATIVE_CONTEXT_ROLES or quote is None:
            continue
        context.append((page, quote))
        linked = _native_link(binding, page, caption, quote, sections)
        if role == "CUTOFF" and page == caption[0].physical_page:
            linked = quote.casefold() in flatten_report_text(" ".join(_cutoff_region(pages, caption))).casefold()
        if role in {"PUBLICATION_DATE", "JORC"} or linked:
            roles.setdefault(role, []).append(quote)
            if role == "CUTOFF":
                cutoff_witnesses.append((page, quote))
        else:
            disconnected.append({"role": role, "physical_page": page, "quote": quote})
    publication = binding.get("publication_date")
    date_ok = any(reported_date_matches(quote, effective, effective=True) for quote in roles.get("EFFECTIVE_DATE", ()))
    publication_ok = any(reported_date_matches(quote, publication, effective=False) for quote in roles.get("PUBLICATION_DATE", ()))
    jorc = any(has_jorc_2012_statement(quote) for quote in roles.get("JORC", ()))
    material = "WHOLE_ORE" if (
        any(_BULK_MATERIAL.search(quote) for quote in roles.get("MATERIAL_BASIS", ()))
        and not any(_NON_BULK.search(quote) for quote in roles.get("MATERIAL_BASIS", ()))
    ) else None
    if any(_NON_BULK.search(quote) for quote in roles.get("MATERIAL_BASIS", ())):
        material = "HEAVY_MINERAL_OR_CONCENTRATE"
    treo_members = reported_treo_species(roles.get("CHEMICAL_DEFINITION", ()))
    cutoff = binding.get("cutoff") or {}
    cutoff_bound = reported_cutoff_matches(cutoff, roles.get("CUTOFF", ()))
    cutoff_evidence = _alternative_cutoff_evidence(document, cutoff, cutoff_witnesses) if cutoff_bound else None
    issues = [
        reason for ready, reason in (
            (jorc, "JORC_2012_UNBOUND"), (date_ok or first_publication, "ESTIMATE_DATE_EVIDENCE_UNBOUND"),
            (publication_ok, "ISSUER_DISCLOSURE_DATE_UNBOUND"), (cutoff_bound, "CUTOFF_EVIDENCE_UNBOUND"),
            (material == "WHOLE_ORE", "WHOLE_ORE_MATERIAL_BASIS_UNBOUND"),
            (treo_members, "TREO_CHEMICAL_DEFINITION_UNBOUND"),
        ) if not ready
    ]
    return (tuple(context), roles, disconnected, bool(jorc), effective if date_ok else None,
            cutoff if cutoff_bound else {}, material, treo_members, issues, first_publication, cutoff_evidence)


def _alternative_cutoff_evidence(document, cutoff, candidates):
    if cutoff.get("analyte") not in NON_TREO_CUTOFF_ANALYTES:
        return None
    witnesses = [
        located_statement_quote(document, page, quote) for page, quote in candidates if reported_cutoff_matches(cutoff, (quote,))
    ]
    witnesses = [witness for witness in witnesses if witness is not None]
    if not witnesses:
        return None
    return {"amount": cutoff["value"], "unit": cutoff["unit"], "analyte": cutoff["analyte"], "reported": cutoff["reported"],
            "source_sha256": document.source_sha256, "witnesses": witnesses}


def reported_resource_category(label, earlier, caption):
    """Read JORC classes from the row and its local caption and preceding classes."""
    direct = {word for word in _CLASSIFICATIONS if re.search(rf"\b{word}\b", label, re.I)}
    if direct == {"INFERRED"}:
        return "INFERRED_ONLY"
    if direct == {"MEASURED"}:
        return "MEASURED_ONLY"
    if direct == {"INDICATED"}:
        return "INDICATED_ONLY"
    observed = {row[1].upper() for line in earlier if (row := _ORIGINAL_CLASS_ROW.match(line))}
    if not observed:
        heading = " ".join(span.text for span in caption)
        observed = {word for word in _CLASSIFICATIONS if re.search(rf"\b{word}\b", heading, re.I)}
    aggregates = {
        frozenset(_CLASSIFICATIONS): CATEGORY,
        frozenset({"MEASURED", "INDICATED"}): "MEASURED_INDICATED_TOTAL",
        frozenset({"INDICATED", "INFERRED"}): "INDICATED_INFERRED_TOTAL",
        frozenset({"INFERRED"}): "INFERRED_ONLY",
    }
    if direct:
        return aggregates.get(frozenset(direct)) if not observed or direct == observed else None
    return aggregates.get(frozenset(observed))


def _wrapped_category(document, binding, request, row_line, caption, mapped):
    """Replay a multiline category in the lane of a single numeric total."""
    spec = request.get("printed_category")
    if spec is None or not mapped or "total" not in request["label"].casefold():
        return None, ()
    page = binding["page"]
    header_line = mapped[0][1].line - binding["table"]["columns"][0]["header_line"] + spec["header_line"]
    header = document.locate(page, line=header_line)
    lane = re.search(r"\b(?:Category|Classification)\b", header.text, re.I)
    if lane is None:
        return None, ()
    lines = (document.locate(page, line=row_line - 1), document.locate(page, line=row_line + 1))
    labels = (spec["above"], spec["below"])
    if any(witness.text.strip() != label or abs(len(witness.text) - len(witness.text.lstrip()) - lane.start()) > 4
           or not re.fullmatch(r"(?:&\s+|and\s+)?(?:Measured|Indicated|Inferred)", label, re.I)
           for witness, label in zip(lines, labels, strict=True)):
        return None, ()
    if not all(lane.end() < cell.value.start_column - 1 for cell, _, _ in mapped):
        return None, ()
    return reported_resource_category(" ".join(labels), (), caption), tuple({
        "physical_page": page, "locator": witness.locator, "quote": witness.text.strip(),
    } for witness in (header, *lines))


def _publisher_precision(token, interval, quotes):
    figures = {int(match[1]) for quote in quotes
               for match in re.finditer(r"\brounded to (\d+) significant figures\b", quote, re.I)}
    if len(figures) != 1:
        return interval, None
    digits, = figures
    if not 1 <= digits <= 12:
        return interval, None
    _, low, high = reported_interval(token, significant_figures=digits)
    return (format(low, "f"), format(high, "f")), digits


def _vintage_gap(mapped, expected_columns, effective):
    relevant = [entry for entry in expected_columns if entry["variable"] in VARIABLES]
    groups = {(entry.get("group_header"), entry.get("group_line")) for entry in relevant}
    if any(label for label, _ in groups) and len(groups) != 1:
        return "INCOMPATIBLE_NATIVE_MEASUREMENT_PARENT_HEADERS"
    years = {year for entry in relevant for year in re.findall(r"\b(?:19|20)\d{2}\b", entry.get("group_header", ""))}
    if years and (effective is None or years != {effective[:4]}):
        return "NATIVE_PARENT_HEADER_ESTIMATE_VINTAGE_CONFLICT"
    source_groups = {cell.parent_header for cell, _, _ in mapped if cell.variable in VARIABLES}
    if len(source_groups) > 1:
        return "INCOMPATIBLE_NATIVE_MEASUREMENT_PARENT_HEADERS"
    return None


def _native_printed_ore(statement, document, binding):
    spec = binding.get("precision_original_quotes")
    if spec is None or not statement.primary:
        return statement
    reference = spec["title_scope"]
    cutoff, unit, analyte = spec["cutoff"]
    printed_cutoff = re.search(rf"(?<![.\d]){re.escape(cutoff)}\s+{re.escape(unit)}\s+{re.escape(analyte)}\s+cut[- ]off\b",
                               binding["table"]["caption"], re.I)
    if (statement.category != spec["category"] or statement.resource_class != "MINERAL_RESOURCE"
            or not printed_cutoff or (statement.cutoff is not None and
                           (statement.cutoff, statement.cutoff_unit, statement.cutoff_analyte) != (cutoff, unit, analyte))
            or not located_statement_quote(document, reference["page"], reference["quote"])):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PRINTED_PRECISION_NATIVE_STATEMENT_CONTEXT_UNBOUND")
    statement = replace(statement, cutoff=cutoff, cutoff_unit=unit, cutoff_analyte=analyte)
    cells = []
    for cell in statement.measurements:
        if cell.variable != "ore_mt":
            cells.append(cell)
            continue
        readings = [cell]
        kinds = ["TABLE"]
        for original in spec["readings"]:
            if not re.search(rf"(?<![.\d]){re.escape(original['token'])}\s*{re.escape(original['unit'])}\b", original["quote"]):
                raise DocumentError("EVIDENCE_INSUFFICIENT", "PRINTED_PRECISION_NATIVE_QUANTITY_UNBOUND")
            readings.append(replace(cell, token=original["token"], raw_unit=original["unit"], page=original["page"],
                                    table=original["kind"], row=original["kind"], quote=original["quote"], evidence_context=None))
            kinds.append(original["kind"])
        witnesses = [located_printed_reading(document, item, kind) for item, kind in zip(readings, kinds, strict=True)]
        identity = printed_resource_identity(statement, document, cell.variable, "TREO", None)
        cells.extend(reconcile_printed_resource_cells(readings, witnesses, identity))
    return replace(statement, measurements=tuple(cells))


def _heavy_mineral_row(document, scope, mapped, context, roles):
    by_role = {item[0].variable: item for item in mapped}
    grade = by_role.get("grade")
    if not grade:
        return None, None
    cell, header, _ = grade
    parent = cell.parent_header.text if cell.parent_header else ""
    if not explicit_heavy_mineral_grade(f"{header.text} {parent}"):
        return None, None
    material_notes = roles.get("MATERIAL_BASIS", ())
    if any(_WET_MASS_BASIS.search(quote) for quote in material_notes):
        return None, "HEAVY_MINERAL_WHOLE_ORE_BASIS_CONFLICT"
    witnesses = [anchor for page, quote in context if quote in material_notes
                 and _REPORTED_HM_MASS_FRACTION.search(quote)
                 and (anchor := original_basis_witness(document, page, quote))]
    if HEAVY_MINERAL_MASS_FRACTION not in by_role or len(witnesses) != 1:
        return None, "SAME_ROW_HEAVY_MINERAL_GRADE_AND_BULK_FRACTION_UNBOUND"
    try:
        return heavy_mineral_conversion(document, scope, grade, by_role[HEAVY_MINERAL_MASS_FRACTION], witnesses[0]), None
    except DocumentError as error:
        return None, str(error)


def _reviewed_quantity_bases(document, binding, mapped, context, roles, members, material, issues):
    if binding.get("extended_methods") is not True:
        return material, None, None, ()
    grades = [header for cell, header, _ in mapped if cell.variable in {"grade", "contained_treo_kt"}]
    definitions = [(page, quote) for page, quote in context if quote in roles.get("CHEMICAL_DEFINITION", ())]
    scope = binding.get("scope_name")
    proof = yttrium_exclusion_proof(document, scope, grades, definitions, members, TOTAL_REO_15)
    conversion, failure = _heavy_mineral_row(document, scope, mapped, context, roles)
    flags = []
    if proof:
        flags.append(TREO_EXCLUDES_Y2O3)
        if "TREO_CHEMICAL_DEFINITION_UNBOUND" in issues:
            issues.remove("TREO_CHEMICAL_DEFINITION_UNBOUND")
    if conversion:
        material = "WHOLE_ORE"
        flags.append(CONVERTED_FROM_HM_BASIS)
        if "WHOLE_ORE_MATERIAL_BASIS_UNBOUND" in issues:
            issues.remove("WHOLE_ORE_MATERIAL_BASIS_UNBOUND")
    if failure:
        issues.append(failure)
    return material, proof, conversion, tuple(flags)


def _measurement_material(variable, whole_material, conversion):
    basis = "HEAVY_MINERAL" if conversion and variable == "grade" else whole_material
    return basis, basis if variable == "grade" or variable.endswith("_ppm") else None


def _check_native_bundle(cells, conversion):
    """Leave normalized whole-ore reconciliation to the method's precision-aware gate."""
    if conversion:
        return cells
    bundle = {item.variable: item for item in cells}
    if all(variable in bundle for variable in VARIABLES):
        try:
            check_resource_estimate(tuple(bundle[variable] for variable in VARIABLES), native_precision=True)
        except DocumentError as error:
            return [replace(cell, conflict=str(error)) for cell in cells]
    return cells


def native_resource_table(pages: tuple[str, ...], binding: dict, publication_date: str | None) -> tuple[ResourceStatement, ...]:
    """Extract original numeric cells from proven native layout, without selecting research values."""
    source_sha = binding.get("source_sha256")
    if not isinstance(source_sha, str) or not re.fullmatch(r"[a-f0-9]{64}", source_sha):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "REVIEWED_SOURCE_SHA_UNBOUND")
    if publication_date != binding.get("publication_date"):
        raise DocumentError("SCIENTIFIC_CONFLICT", "ISSUER_DISCLOSURE_DATE_MISMATCH")
    if "cited_cutoff_tables" in binding:
        return reviewed_cited_cutoff_resource(pages, binding, publication_date)
    if "linked_report" in binding:
        return reviewed_linked_resource(pages, binding, publication_date)
    document = PDFDocument(source_sha, pages, "native-pdf-layout")
    results = []
    for request, index, caption, mapped, unbound, earlier, kind in reviewed_table_rows(document, binding):
        context, roles, disconnected, jorc, effective, cutoff, material, members, context_issues, date_evidence, cutoff_evidence = _native_context(
            document, binding, caption,
        )
        category = reported_resource_category(request["label"], earlier, caption)
        category_anchors = ()
        if "printed_category" in request:
            category, category_anchors = _wrapped_category(document, binding, request, index, caption, mapped)
        issues = list(context_issues)
        vintage_gap = _vintage_gap(mapped, binding["table"]["columns"], effective)
        if vintage_gap:
            issues.append(vintage_gap)
        aliases = {cell.variable for cell, _, _ in mapped}
        if aliases != {entry["variable"] for entry in binding["table"]["columns"]}:
            issues.append("REVIEWED_NUMERIC_COLUMN_ALIGNMENT_UNBOUND")
        if category != request["category"]:
            issues.append("JORC_CLASSIFICATION_EVIDENCE_UNBOUND")
        if kind != "MINERAL_RESOURCE":
            issues.append("MINERAL_RESOURCE_SCOPE_REQUIRED")
        if not binding.get("scope_name"):
            issues.append("SITE_RESOURCE_SCOPE_UNBOUND")
        material, chemistry_proof, conversion, flags = _reviewed_quantity_bases(
            document, binding, mapped, context, roles, members, material, issues,
        )
        row_anchor = document.locate(binding["page"], line=index)
        cells = []
        for cell, header, unit in mapped:
            if cell.variable == HEAVY_MINERAL_MASS_FRACTION:
                continue
            evidence = cell.to_dict()
            if category_anchors:
                evidence["category_anchors"] = list(category_anchors)
            interval, significant_figures = _publisher_precision(
                cell.value.text, cell.raw_rounding_interval, roles.get("PRECISION", ()),
            )
            evidence.update(header_anchor=header.to_dict(), unit_anchor=unit.to_dict(), row_anchor=row_anchor.locator,
                            raw_rounding_interval=interval, reported_significant_figures=significant_figures,
                            unbound_native_numeric_tokens=[item.value.to_dict() for item in unbound],
                            contextual_holds=issues, context_links_not_established=disconnected)
            if (cell.chemical_basis in members and cell.unit == "ppm"
                    and cell.variable in binding.get("census_composition_columns", ())):
                evidence["reviewed_composition_component"] = True
            issue = issues[0] if issues else None
            chemistry = cell.chemical_basis or ("TREO" if (members or chemistry_proof) and material == "WHOLE_ORE" else None)
            raw_material, denominator = _measurement_material(cell.variable, material, conversion)
            cells.append(ResourceCell(
                cell.variable, cell.value.text, cell.unit, cell.value.physical_page, binding["table"]["caption"],
                request["label"], header.text, row_anchor.text,
                conflict=vintage_gap or ("MATERIAL_BASIS_NOT_WHOLE_ORE"
                                          if material == "HEAVY_MINERAL_OR_CONCENTRATE" else None),
                chemical_basis=chemistry, evidence_issue=issue, evidence_context={"native_table_binding": evidence},
                material_basis=raw_material, denominator_basis=denominator,
                material_correction=conversion if cell.variable == "grade" else None,
            ))
        cells = _check_native_bundle(cells, conversion)
        statement = ResourceStatement(
            binding.get("scope_name") or "Unbound resource scope", cutoff.get("value"), effective,
            request.get("primary") is True and kind == "MINERAL_RESOURCE" and category == request["category"],
            tuple(cells), context,
            category or "UNKNOWN_CLASSIFICATION", cutoff.get("unit"), cutoff.get("analyte"),
            binding.get("reported_chemical_label"), members, "JORC 2012" if jorc else None, kind, date_evidence,
            cutoff_evidence, research_flags=flags, chemistry_evidence=chemistry_proof,
        )
        statement = reconcile_reported_precision_row(statement, document, binding)
        results.append(_native_printed_ore(statement, document, binding))
    return tuple(results)


STRATEGIES = {
    "native-resource-table-v1": native_resource_table,
    "narrative-and-cited-table-v1": narrative_table,
    "classified-section-totals-v1": classified_sections,
    "cutoff-series-and-detail-tables-v1": cutoff_series,
    "positioned-mineral-resource-total-v1": positioned_total,
    "corroborated-ppm-narrative-total-v1": narrative_ppm_total,
}


_chemical_species = reported_treo_species
