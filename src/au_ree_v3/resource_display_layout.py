"""Rebind reviewed resource-table quantities to their original printed columns."""

from collections import defaultdict
from itertools import chain
import re

from .observations import NUMBER, digest
from .resource_statement_text import flatten_report_text, original_resource_quote, registered_resource_scope
from .resource_table_binding import candidate_header_role, candidate_header_unit, column_spans_overlap, layout_line_spans

SCHEMA = "resource-display-layout-v1"
_CORE_MASS = frozenset({"ore_mt", "contained_treo_kt"})
_RESOURCE = re.compile(r"\b(?:mineral resources?|JORC(?:-compliant)? resources?|resource estimates?|MRE)\b", re.I)
_EXCLUDED = re.compile(r"\b(?:ore reserves?|exploration target)\b", re.I)
_RESOURCE_WORDS = re.compile(r"[^a-z0-9]+")
_PAIR = re.compile(rf"(?P<ore>{NUMBER})\s*(?P<ore_unit>Mt|million tonnes)\s*(?:@|at)\s*"
                   rf"(?P<grade>{NUMBER})\s*(?P<unit>ppm|%)\s*(?:TREO\b|Total Rare Earth Oxides?\s*\(TREO\))"
                   r"(?!\s*(?:[+−-]|excluding|including))", re.I)
_ALLOWED_UNITS = frozenset({"t", "kt", "Mt", "%", "ppm", "kg"})
_TABLE_NOTE = re.compile(r"\b(Tonnes|Tonnage|Mt|kt|ppm)(?:[1-9]|\([1-9]\))(?=\s|$)", re.I)
_MATERIAL_HEADER = re.compile(r"^(?:in[ -]?situ\s+)?(?:resource|material)(?:\s+tonnes?)?\s*(?:\(?(?:Mt|kt|t)\)?)$", re.I)
_LAYOUT_LINE = re.compile(r"PDF page \d+, line (\d+)(?:, columns \d+-\d+)?$")


def _fold(text):
    spaced = re.sub(r"(?<=[a-z])(?=[0-9])", " ", text.casefold())
    return f" {_RESOURCE_WORDS.sub(' ', spaced).strip()} "


def _anchor(span):
    return {
        "physical_page": span.physical_page,
        "locator": f"PDF page {span.physical_page}, line {span.line}, columns {span.start_column}-{span.end_column}",
        "text": span.text,
    }


def _quote(pdf, page, text):
    quote = original_resource_quote(pdf, page, text)
    if quote is None:
        raise ValueError("Reviewed display quote must replay uniquely in the frozen PDF")
    return {"physical_page": page, "locator": quote.locator, "text": quote.text}


def reviewed_resource_scope(pdf, case, project):
    """Rebind native resource captions and their named scope to the registered Project."""
    anchors = tuple(_quote(pdf, case["page"], quote) for quote in case["scope_quotes"])
    label = " ".join(anchor["text"] for anchor in anchors)
    if _EXCLUDED.search(label) or not _RESOURCE.search(label):
        raise ValueError("Reviewed display scope must identify a Mineral Resource statement")
    named = registered_resource_scope({"caption_anchors": anchors}, project)
    title, _, suffix = project.name.partition(" — ")
    scope_title = suffix if suffix.endswith("resource scope") else project.name
    alias = _fold(case["scope_name"])
    numbered = re.fullmatch(r"([a-z]+)s (\d+) and (\d+) resource scope", suffix.casefold())
    members = tuple(f" {numbered[1]} {index} " for index in numbered.groups()[1:]) if numbered else ()
    exact_alias = alias in _fold(scope_title) and alias in _fold(label) and len(alias.strip()) >= 3
    numbered_scope = members and alias in _fold(title) and alias in _fold(label) and all(
        any(_fold(anchor["text"]).startswith(member) for anchor in anchors) for member in members
    )
    if named is None and not (exact_alias or numbered_scope):
        raise ValueError("Reviewed display scope must match the registered Project")
    return anchors


def _inside(span, rail):
    start, end = rail
    return start <= span.start_column and span.end_column <= end


def _one(spans, message):
    if len(spans) != 1:
        raise ValueError(message)
    return spans[0]


def _witness(lines, page, line, text, rail):
    if type(line) is not int or not 1 <= line <= len(lines):
        raise ValueError("Reviewed display header lies outside the frozen PDF page")
    return _one([part for part in layout_line_spans(lines[line - 1], page, line, disjoint=True)
                 if _inside(part, rail) and part.text == text],
                "Reviewed display header or unit does not match its original column")


def _declared_role(header, unit, column):
    role = candidate_header_role(header, unit)
    if role is None and unit in {"Mt", "kt", "t"} and _MATERIAL_HEADER.fullmatch(header):
        role = "ore_mt", None
    if column["use"] == "ANNEX":
        return "other_reported_quantity", None
    if column["use"] != "CORE" or role is None or role[0] not in _CORE_MASS | {"grade"}:
        raise ValueError("Reviewed value does not have the same quantity and basis as the Census column")
    return role


def _column_record(case, column, source, lines, row_spans, scope):
    page = case["page"]
    rail = column["rail"]
    if len(rail) != 2 or not all(type(value) is int for value in rail) or not 0 < rail[0] < rail[1]:
        raise ValueError("Reviewed display requires a valid physical column range")
    headers = tuple(_witness(lines, page, line, text, rail) for line, text in column["headers"])
    if not headers or any(abs(item.line - case["row_line"]) > 55 or item.line == case["row_line"] for item in headers):
        raise ValueError("Reviewed display header is outside its local table")
    value = _one([part for part in row_spans if _inside(part, rail) and re.fullmatch(NUMBER, part.text)],
                 "Reviewed resource row has no unique original numeric token in the specified column")
    header = " ".join(item.text for item in headers)
    normal_header = _TABLE_NOTE.sub(r"\1", header)
    unit_proof = _quote_from_line(page, headers[-1].line, headers[-1].text)
    declared = candidate_header_unit(normal_header) or candidate_header_unit(_TABLE_NOTE.sub(r"\1", headers[-1].text))
    if declared == "t" and re.search(r"\bmillion\b", normal_header, re.I):
        declared = "Mt"
    if "unit_quote" in column:
        unit_proof = _quote_from_lines(lines, page, column["unit_quote"]) if type(column["unit_quote"]) is int else _quote_from_line(page, *_checked_unit_line(lines, column["unit_quote"]))
        declared = candidate_header_unit(unit_proof["text"])
    unit = column.get("unit", declared)
    if unit not in _ALLOWED_UNITS or unit != declared:
        raise ValueError("Reviewed display requires an explicit supported original unit")
    if column["use"] == "CORE" and "unit_quote" in column:
        raise ValueError("Core display units must be printed in their original column")
    role, chemistry = _declared_role(normal_header, unit, column)
    if column["use"] == "CORE" and (case["material"] != "WHOLE_ORE" or "material" in column):
        raise ValueError("A core resource quantity requires the matching whole-ore material basis")
    basis = column.get("material", case["material"])
    row_text = flatten_report_text(lines[case["row_line"] - 1])
    context = {
        "reported_row": row_text, "reported_material_basis": basis, "material_basis": basis,
        "reported_header_locator": " | ".join(_anchor(item)["locator"] for item in headers),
        "reported_scope_locator": " | ".join(item["locator"] for item in scope),
    }
    return _record(case, source, role, chemistry, unit, _anchor(value),
                   _quote_from_line(page, case["row_line"], row_text),
                   {**_anchor(headers[0]), "text": header}, unit_proof, scope, context)


def _record(case, source, role, chemistry, unit, value, row, header, unit_proof, scope, context):
    return {
        "project_id": case["project_id"], "source_sha256": source["sha256"], "source_url": source["url"],
        "source_capture_sha256": source["receipt_sha256"], "source_edition_id": source["edition_id"],
        "temporal_decision_id": source["temporal_decision"]["decision_id"],
        "physical_page": value["physical_page"], "variable": role, "chemical_basis": chemistry, "native_unit": unit,
        "candidate_id": digest([SCHEMA, case["project_id"], source["sha256"], value, role, unit]),
        "value_anchor": value, "row_anchor": row,
        "header_anchor": header, "unit_anchor": unit_proof,
        "caption_anchors": scope, "scope_status": "NAMED_REPORTED_TABLE",
        "display_scope": " ".join(item["text"] for item in scope), "display_context": context,
    }


def _checked_unit_line(lines, witness):
    line, quote = witness
    if type(line) is not int or not 1 <= line <= len(lines) or quote not in flatten_report_text(lines[line - 1]):
        raise ValueError("Reviewed grouped unit differs from the frozen PDF")
    return line, quote


def _quote_from_lines(lines, page, line):
    if type(line) is not int or not 1 <= line <= len(lines) or not lines[line - 1].strip():
        raise ValueError("Reviewed display unit witness lies outside the frozen PDF page")
    return _quote_from_line(page, line, flatten_report_text(lines[line - 1]))


def _quote_from_line(page, line, text):
    return {"physical_page": page, "locator": f"PDF page {page}, line {line}", "text": text}


def _stacked_partitions(lines, page, unit_line, total_line, category_column, width):
    band = [layout_line_spans(raw, page, number, disjoint=True)
            for number, raw in enumerate(lines[unit_line:total_line - 1], unit_line + 1)
            if raw.strip() and raw.strip().casefold() != "for personal use only"]
    if len(band) != 9:
        return None
    for offset, category in enumerate(("measured", "indicated", "inferred")):
        label, values, kind = band[3 * offset:3 * offset + 3]
        if (len(label) != 1 or label[0].text.casefold() != category
                or len(kind) != 1 or kind[0].text.casefold() != "resource"
                or label[0].start_column != category_column or kind[0].start_column != category_column
                or len(values) != width or not all(re.fullmatch(NUMBER, part.text) for part in values)):
            return None
    return band[-3][0], band[-2], band[-1][0]


def reviewed_stacked_inferred_record(document, record):
    """Rebind an original split Inferred Resource row within the reviewed Total table."""
    if (record["variable"] not in {"ore_mt", "grade"} or record["display_context"]["material_basis"] != "WHOLE_ORE"
            or document.source_sha256 != record["source_sha256"]):
        return None
    anchors = [record[name] for name in ("header_anchor", "unit_anchor", "row_anchor")]
    page = record["physical_page"]
    matches = [_LAYOUT_LINE.fullmatch(anchor["locator"]) for anchor in anchors]
    if not all(matches) or any(anchor["physical_page"] != page for anchor in anchors):
        return None
    head, units, end = (int(match[1]) for match in matches)
    lines = document.locate(page).text.splitlines()
    if not 1 <= head <= units < end <= len(lines):
        return None
    spans = layout_line_spans(lines[end - 1], page, end, disjoint=True)
    if len(spans) < 2 or spans[0].text.casefold() != "total":
        return None
    label, *total = spans
    if not all(re.fullmatch(NUMBER, part.text) for part in total):
        return None
    positions = [index for index, part in enumerate(total) if _anchor(part) == record["value_anchor"]]
    if len(positions) != 1 or not (band := _stacked_partitions(lines, page, units, end, label.start_column, len(total))):
        return None
    upper, values, lower = band
    if not all(column_spans_overlap(a, b) for a, b in zip(values, total, strict=True)):
        return None
    quote = original_resource_quote(document, page, " ".join(lines[upper.line - 1:lower.line]))
    if quote is None:
        return None
    value = _anchor(values[positions[0]])
    scope = {"upper": _anchor(upper), "lower": _anchor(lower), "reviewed_total_row": record["row_anchor"]}
    return {**record, "value_anchor": value, "row_anchor": {"physical_page": page, "locator": quote.locator, "text": quote.text},
            "inferred_band": scope}


def _narrative_records(pdf, case, source, scope, qualifiers):
    statement = _quote(pdf, case["page"], case["pair_quote"])
    pair = _one(list(_PAIR.finditer(statement["text"])),
                "Reviewed narrative must contain exactly one original mineral resource quantity pair")
    material = case["material"]
    if case["pair_use"] not in {"CORE", "ANNEX"} or (case["pair_use"] == "CORE" and material != "WHOLE_ORE"):
        raise ValueError("Only matching whole-ore narrative pairs can fill the core columns")
    context = {
        "reported_row": statement["text"], "material_basis": material, "reported_material_basis": material,
        "reported_scope_locator": " | ".join(item["locator"] for item in scope), **qualifiers,
    }
    for role, token, unit, chemistry, label in (
        ("ore_mt", pair["ore"], pair["ore_unit"], None, "Ore tonnage"),
        ("grade", pair["grade"], pair["unit"], "TREO", "TREO grade"),
    ):
        if case["pair_use"] == "ANNEX":
            role = "other_reported_quantity"
        yield _record(case, source, role, chemistry, unit, {**statement, "text": token}, statement,
                      {**statement, "text": label}, statement, scope, context)


def _case_records(pdf, case, source, project):
    page = case["page"]
    scope = reviewed_resource_scope(pdf, case, project)
    qualifiers = {}
    for key, text in case.get("qualifiers", {}).items():
        if key not in {"reported_cutoff", "reported_resource_category", "reported_denominator", "reported_context"}:
            raise ValueError("Unknown original resource qualifier role")
        witness = _quote(pdf, page, text)
        qualifiers.update({key: witness["text"], f"{key}_locator": witness["locator"]})
    if case.get("pair_quote"):
        yield from _narrative_records(pdf, case, source, scope, qualifiers)
        return
    lines = pdf.locate(page).text.splitlines()
    line = case["row_line"]
    if type(line) is not int or not 1 <= line <= len(lines):
        raise ValueError("Reviewed resource row lies outside the frozen PDF page")
    if flatten_report_text(lines[line - 1]) != case["row_quote"]:
        raise ValueError("Reviewed resource row differs from the frozen PDF")
    row_spans = layout_line_spans(lines[line - 1], page, line, disjoint=True)
    for column in case["columns"]:
        record = _column_record(case, column, source, lines, row_spans, scope)
        record["display_context"].update(qualifiers)
        yield record


def reviewed_layout_records(cases, *, editions, projects, content, cache):
    """Project original quantities independently of the SQLite scientific selections."""
    groups = defaultdict(list)
    for case in cases:
        source = editions.get(case["capture_sha256"])
        project = projects.get(case["project_id"])
        if (not source or not project or source["kind"] != "pdf" or project.project_id not in source["project_ids"]
                or source["temporal_decision"]["status"] != "ELIGIBLE"
                or type(case["page"]) is not int or case["page"] < 1
                or bool(case.get("columns")) == bool(case.get("pair_quote"))):
            raise ValueError("Reviewed display requires an exact, eligible Project PDF edition")
        groups[source["sha256"]].append((case, source, project))

    records = []
    for source, entries in sorted(groups.items()):
        pdf = cache.pdf(content.read(source), source, max(case["page"] for case, _, _ in entries))
        records.extend(chain.from_iterable(_case_records(pdf, case, edition, project)
                                           for case, edition, project in entries))
    if len({record["candidate_id"] for record in records}) != len(records):
        raise ValueError("Reviewed display repeats an original value position")
    core = [(record["project_id"], record["variable"]) for record in records if record["variable"] != "other_reported_quantity"]
    if len(set(core)) != len(core):
        raise ValueError("Ambiguous resource alternatives must stay in the Census evidence panel")
    return tuple(records)
