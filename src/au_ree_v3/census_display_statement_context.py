"""Project already-bound Census resource statement metadata from exact sources."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext
from itertools import chain
import json
import re
import unicodedata

from . import classified_oxide_mass as classified
from .census_composition_formulas import BY_GROUP, REGISTRY_V2_SHA256, Quantity, evaluate_formula, registered_formula
from .census_display_evidence import reported_resource_row_category, reviewed_resource_layouts, source_anchor
from .census_display_recovery import display_reported_measurement, display_temporal
from .census_estimate_editions import reviewed_estimate_edition_facts, reviewed_partition_mass
from .census_estimate_dates import (
    reviewed_archive_date, reviewed_estimate_label, reviewed_original_estimate_citation, reviewed_original_estimate_year, reviewed_resource_panel_date,
    reviewed_footer_table_month, reviewed_referenced_estimate_date, reviewed_resource_note_date,
)
from .census_native_magnet_groups import native_magnet_group_facts, summarized_magnet_group_facts
from .census_reported_estimate_periods import cutoff_from_reviewed_period, reviewed_estimate_period
from .census_reported_group_lanes import reported_group_lane_facts
from .census_scoped_restatements import reviewed_classified_publication_date, reviewed_scoped_restatement_date
from .comparability import MAGNET_OXIDE_SPECIES, NDPR_SPECIES
from .contracts import canonical_json
from .derivation_math import converted_reported_interval
from .development import publication_calendar_date
from .documents import DocumentError
from .normalization import KNOWN_OXIDE_SPECIES, reported_interval
from .observations import NUMBER, digest
from .resource_attribute_geometry import (
    reviewed_direct_magnet_oxide, reviewed_reaffirmed_oxides, reviewed_reported_oxide_groups, reviewed_total_magnet_oxide,
)
from .resource_display_layout import reviewed_inferred_subtotal_records, reviewed_stacked_inferred_record
from .resource_statement_qualifiers import (
    reported_cutoff_values, resource_area_caption_cutoff,
)
from .resource_statement_text import CUTOFF_ANALYTE, CUTOFF_TERM, cutoff_analyte_continues, original_resource_quote
from .resource_table_binding import is_numbered_table_caption
from .table_geometry import open_table_geometry, word_center_within

_FIELDS = ("mre_scope", "mre_cutoff")
_REVIEWED_FIELDS = ("mre_scope", "mre_status", "mre_cutoff", "mre_date")
_QUANTITY_FIELDS = {"ore_mt": "ore_mt", "grade": "treo_grade", "contained_treo_kt": "treo_kt"}
_QUANTITY_CLASSES = {"INFERRED_ONLY": "inf", "MEASURED_INDICATED_TOTAL": "mi"}
_QUANTITIES = tuple(f"{tag}_{field}" for tag in _QUANTITY_CLASSES.values() for field in _QUANTITY_FIELDS.values())
_INFERRED_SCOPE = re.compile(r"\b(?:Inferred (?:Mineral Resources?|MRE)\b|Mineral Resource Estimates?\s*\(Inferred\))", re.I)
_OTHER_CLASS = re.compile(r"\b(?:Measured|Indicated|Ore Reserves?|Exploration Targets?|not)\b", re.I)
_CUTOFF_REFERENCE_PROFILE = "census-explicit-cutoff-references-v1"
_CUTOFF_TABLE_CONTEXT_PROFILE = "census-reported-cutoff-table-context-v1"
_DATED_ABSENCE_PROFILE = "census-dated-absence-witnesses-v1"
_EXPLORATION_NO_ESTIMATE = re.compile(
    r"No mineral resource has been estimated as (?:the )?current program is at an early exploration stage\.?", re.I,
)
_NUMBERED_CAPTION = re.compile(r"^Table (?P<number>[A-Z]?\d+(?:[.-]\d+)*)\b", re.I)
_TABLE_REFERENCE = re.compile(r"\b(?:as shown in|presented below in) Table (?P<number>[A-Z]?\d+(?:[.-]\d+)*)\b", re.I)
_RESOURCE_NOTE_START = re.compile(r"^(?:[•*]\s*|\d+\.\s+)?The (?:Mineral )?Resources?\b", re.I)
_CAPTION_THRESHOLD = re.compile(
    rf"^Table\s+\S+\s+.*\bMineral Resource Estimate\b[^()]*\("
    rf"(?P<analyte>{CUTOFF_ANALYTE})\s*(?P<operator>[<>]=?|[≥≤])\s*(?P<amount>{NUMBER})\s*(?P<unit>%|ppm)\)$",
    re.I,
)
_TABLE_BELOW = re.compile(r"\bare present in Table (?P<number>[A-Z]?\d+(?:[.-]\d+)*) below\b", re.I)
_CUTOFF_PROSE = (
    re.compile(rf"\bsize fraction reported (?P<operator>above) a (?P<amount>{NUMBER})(?P<unit>%) "
               rf"(?P<analyte>total heavy minerals?) {CUTOFF_TERM}", re.I),
    re.compile(rf"\bestimates are based on a (?P<analyte>Ga2O3) {CUTOFF_TERM} of "
               rf"(?P<amount>{NUMBER})\s*(?P<unit>g/t)\b", re.I),
)

_REVIEWED_HM = re.compile(
    rf"\bMineral Resources?\s+(?:are\s+)?reported\s+(?P<relation>above|at)\s+(?:a\s+)?{CUTOFF_TERM}"
    rf"\s+of\s+(?P<amount>{NUMBER})\s*(?P<unit>%)\s+(?P<analyte>(?:total\s+)?HM)\b", re.I,
)
_REVIEWED_POSTFIX = re.compile(
    rf"\bMineral Resources?\s+(?:were|are)\s+reported\s+by\s+using\s+a\s+(?P<amount>{NUMBER})\s*"
    rf"(?P<unit>ppm\b|%)\s+{CUTOFF_TERM}\s+based\s+on\s+(?P<analyte>{CUTOFF_ANALYTE})(?!\w)", re.I,
)
_DATED_SUMMARY = re.compile(
    rf"^On (?P<day>\d{{1,2}} [A-Za-z]+ \d{{4}}) the Company announced an updated JORC \(\d{{4}}\) "
    rf"Mineral Resource Estimate for (?P<subject>.+?) of {NUMBER} Mt at {NUMBER} ppm "
    rf"Monazite Equivalent \([“\"]MzEq[”\"]\), reported at a (?P<amount>{NUMBER})\s*"
    rf"(?P<unit>ppm) (?P<analyte>MzEq) lower {CUTOFF_TERM}(?=\W|$)", re.I,
)
_DATED_PANEL = re.compile(r"^As at (?P<day>\d{1,2} [A-Za-z]+ \d{4}) (?P<note>\d{1,2})$", re.I)
_DATED_PANEL_FOOTNOTE = re.compile(
    r"^(?P<note>\d{1,2})\. As the Company announced a mineral resource upgrade on "
    r"(?P<day>\d{1,2} [A-Za-z]+ \d{4}), the Mineral Resource Statement has been presented as at this date\.", re.I,
)


def _measurements(entries):
    for column, items in entries.items():
        if not column.startswith(("el_", "inf_", "mi_")):
            continue
        for item in items:
            evidence = item["evidence"]
            if (item["origin"] == "AS_REPORTED_RESOURCE" and item["statement_id"]
                    and evidence.get("sha256") and evidence.get("metadata", {}).get("temporal_decision_id")):
                yield item


def _native_quote(document, page, text, locator=""):
    if not page or not text:
        return None
    try:
        original = original_resource_quote(document, page, text)
    except (DocumentError, ValueError):
        return None
    if not original or locator and locator.split(", columns", 1)[0] != original.locator:
        return None
    return original


def _scope_witness(document, item, evidence, metadata):
    scope = item["scope"]
    if candidate := metadata.get("scope_anchor") or metadata.get("scope_witness"):
        text = candidate.get("text") or candidate.get("quote")
        if not text or " ".join(text.split()) != " ".join(scope.split()):
            return None
        return _native_quote(document, candidate.get("physical_page") or candidate.get("page"),
                             text, candidate.get("locator", ""))
    if metadata.get("table_scope") == scope:
        return _native_quote(document, evidence.get("page"), scope)
    return None


def _cutoff_witness(document, metadata):
    cutoff = metadata.get("cutoff")
    if not cutoff:
        return None
    role = metadata.get("roles", {}).get("CUTOFF", {})
    if role.get("status") == "CONFLICT":
        return None
    witness = metadata.get("cutoff_anchor")
    if not witness:
        if role.get("status") != "BOUND" or role.get("value") != cutoff:
            return None
        witness = next(iter(role.get("witnesses", ())), None)
    if not witness:
        return None
    original = _native_quote(document, witness.get("physical_page"), witness.get("text") or witness.get("quote"),
                             witness.get("locator", ""))
    if original:
        value = " ".join(str(cutoff[key]) for key in ("operator", "amount", "unit", "analyte") if cutoff.get(key))
        return value, original


def _record(value, original, item, evidence, field):
    trace = {**evidence, "page": original.page, "quote": original.text, "locator": original.locator}
    trace["metadata"] = {
        **{key: evidence["metadata"][key] for key in ("intake_sha256", "index_intake_sha256",
              "recovered_source_intake_sha256", "historical_capture_sha256") if key in evidence["metadata"]},
        "projection": "bound-resource-statement-context-v1",
        "measurement_locator": evidence["locator"],
        "measurement_rule": evidence["metadata"].get("rule"),
        "temporal_decision_id": evidence["metadata"]["temporal_decision_id"],
    }
    if field == "mre_cutoff":
        trace["metadata"]["cutoff"] = evidence["metadata"]["cutoff"]
    properties = {k: item[k] for k in ("category", "scope", "statement_date", "statement_id")}
    if field == "mre_scope" and (project_basis := evidence["metadata"].get("whole_project_basis")):
        trace["metadata"]["whole_project_basis"] = project_basis
        properties.update(category="", statement_id=digest([evidence["sha256"], original.page, original.locator,
                                                           "whole_project_resource_scope"]))
    return value, trace, properties


def source_bound_statement_context(entries, survey, *, heavy_mineral=False):
    """Expose verified scope and cutoff fields without changing a selected measurement."""
    missing = {field for field in _FIELDS if not entries.get(field)}
    if not missing:
        return
    candidates = defaultdict(dict)
    for item in _measurements(entries):
        evidence = item["evidence"]
        metadata = evidence["metadata"]
        material = metadata.get("material") or {}
        if not isinstance(material, dict):
            material = {}
        # A screened fraction describes the displayed grades only. Preserve
        # independently bound project-level scope and cutoff fields.
        if material.get("basis") == "SCREENED_SIZE_FRACTION":
            continue
        is_heavy_mineral = material.get("denominator") == "REPORTED_HEAVY_MINERAL_COMPONENT"
        if is_heavy_mineral != heavy_mineral:
            continue
        document = survey.document(evidence["sha256"])
        if document is None:
            continue
        scope = _scope_witness(document, item, evidence, metadata)
        if scope is None:
            continue
        identity = (evidence["sha256"], scope.page, scope.locator)
        if "mre_scope" in missing:
            candidates["mre_scope"].setdefault(identity, _record(scope.text, scope, item, evidence, "mre_scope"))
        if "mre_cutoff" in missing and (cutoff := _cutoff_witness(document, metadata)):
            value, original = cutoff
            candidates["mre_cutoff"].setdefault((identity, value), _record(value, original, item, evidence, "mre_cutoff"))
    for field in _FIELDS:
        records = candidates[field]
        if field == "mre_cutoff" and len({record[0] for record in records.values()}) > 1:
            continue
        for value, proof, properties in records.values():
            yield field, value, proof, properties


def _reviewed_cutoffs(quote):
    parsed = reported_cutoff_values(quote)
    if parsed:
        return parsed
    if area := resource_area_caption_cutoff(quote):
        return (area,)
    return tuple(
        {"kind": "GRADE", "amount": match["amount"], "unit": match["unit"].casefold(),
         "analyte": match["analyte"], "operator": ">" if match.groupdict().get("relation", "").casefold() == "above" else ""}
        for pattern in (_REVIEWED_HM, _REVIEWED_POSTFIX) for match in pattern.finditer(quote)
        if not cutoff_analyte_continues(quote, match.end("analyte"))
    )


def _cutoff_subset_note(quote, base):
    left, marker, right = quote.casefold().partition(" is a subset of ")
    subset, parent = _reviewed_cutoffs(left), _reviewed_cutoffs(right)
    if not marker or len(subset) != 1 or len(parent) != 1:
        return False
    subset_value, parent_value = subset[0], parent[0]
    expected = (base["unit"], base["analyte"].casefold())
    subset_amount, main_amount, parent_amount = (Decimal(v["amount"].replace(",", "")) for v in (subset_value, base, parent_value))
    return (all((v["unit"], v["analyte"].casefold()) == expected for v in (subset_value, parent_value))
            and subset_amount > main_amount == parent_amount)


def _first_cutoff_table_note(document, heading, note, cutoff):
    if heading.page != note.page or not _RESOURCE_NOTE_START.match(note.text):
        return False
    number = re.fullmatch(r"PDF page \d+, line (\d+)", heading.locator)
    if not number:
        return False
    start = int(number[1])
    lines = document.locate(heading.page).text.splitlines()
    section = []
    for index, raw in enumerate(lines[start:start + 12], start + 1):
        if is_numbered_table_caption(raw):
            break
        if text := " ".join(raw.split()):
            section.append((index, text))
    if (len(section) < 2 or section[0][1].casefold().rstrip(":") != "notes"
            or (note.locator, note.text) != (f"PDF page {note.page}, line {section[1][0]}", section[1][1])):
        return False
    return all(not _reviewed_cutoffs(line) or _cutoff_subset_note(line, cutoff) for _, line in section[2:])


def _table_context_grade(match):
    fields = match.groupdict()
    operator = fields.get("operator", "")
    fields["operator"] = ">" if operator.casefold() == "above" else operator
    return {"kind": "GRADE", **fields}


def _preceding_resource_cutoff(document, heading, note):
    if heading.page != note.page or len(re.findall(CUTOFF_TERM, note.text, re.I)) != 1:
        return None
    start = re.fullmatch(r"PDF page \d+, lines? (\d+)(?:-(\d+))?", note.locator)
    finish = re.fullmatch(r"PDF page \d+, line (\d+)", heading.locator)
    if not start or not finish or not 0 < int(finish[1]) - int(start[2] or start[1]) <= 5:
        return None
    intervening = document.locate(heading.page).text.splitlines()[int(start[2] or start[1]):int(finish[1]) - 1]
    if any(line.strip() for line in intervening):
        return None
    if number := _NUMBERED_CAPTION.match(heading.text):
        references = {match["number"].casefold() for match in _TABLE_BELOW.finditer(note.text)}
        matches_resource = references == {number["number"].casefold()}
    else:
        name, marker, trailing = heading.text.rpartition(" Mineral Resources")
        matches_resource = bool(name and marker and not trailing and
                                re.search(rf"\b{re.escape(name)}[’']s Mineral Resources are tabulated below\.$", note.text, re.I))
    if matches_resource:
        matches = [match for grammar in _CUTOFF_PROSE for match in grammar.finditer(note.text)]
        if len(matches) == 1:
            return _table_context_grade(matches[0])
    return None


def _cutoff_reference_grade(document, heading, note, binding):
    if binding == "CAPTION_THRESHOLD":
        match = _CAPTION_THRESHOLD.fullmatch(heading.text) if heading == note else None
        return _table_context_grade(match) if match else None
    if binding == "PRECEDING_RESOURCE_TEXT":
        return _preceding_resource_cutoff(document, heading, note)
    number = _NUMBERED_CAPTION.match(heading.text)
    references = {match["number"].casefold() for match in _TABLE_REFERENCE.finditer(note.text)}
    cutoffs = _reviewed_cutoffs(note.text)
    if not number or len(cutoffs) != 1:
        return None
    cutoff, = cutoffs
    if binding == "FIRST_TABLE_NOTE":
        return cutoff if not references and _first_cutoff_table_note(document, heading, note, cutoff) else None
    if not binding and references == {number["number"].casefold()} and re.search(r"\b(?:Global|current) Mineral Resources?\b", note.text, re.I):
        return cutoff
    return None


def _dated_summary_cutoff(document, heading, summary, scope, pin):
    metadata = scope["evidence"]["metadata"]
    if metadata.get("rule") != "census-dated-resource-panel-v1":
        return None
    title = _native_quote(document, heading.page, metadata.get("scope_witness"), metadata.get("scope_locator", ""))
    footnote = _native_quote(document, heading.page, pin["panel_footnote"])
    declaration = _DATED_SUMMARY.match(summary.text)
    date_heading = _DATED_PANEL.fullmatch(heading.text)
    link = _DATED_PANEL_FOOTNOTE.match(footnote.text) if footnote else None
    if not title or not declaration or not date_heading or not link or not summary.page < heading.page:
        return None
    subject = re.fullmatch(r"MINERAL RESOURCE STATEMENT\s*[-–—]\s*(.+)", title.text, re.I)
    dates = (publication_calendar_date(term["day"]) for term in (declaration, date_heading, link))
    if (not subject or subject[1].casefold() != declaration["subject"].casefold()
            or date_heading["note"] != link["note"] or set(dates) != {scope["statement_date"]}):
        return None
    cutoff = {"kind": "GRADE", "amount": declaration["amount"], "unit": declaration["unit"].casefold(),
              "analyte": declaration["analyte"], "operator": ""}
    return cutoff, {"scope_reference": {"page": title.page, "quote": title.text, "locator": title.locator},
                    "dated_panel_footnote": {"page": footnote.page, "quote": footnote.text, "locator": footnote.locator}}


def reviewed_cutoff_reference(entries, inputs, project, scoped, survey, qualified):
    """Read original cutoff context anchored to the selected resource table."""
    if entries.get("mre_cutoff"):
        return None
    profiles = ((rule, inputs.get(rule.replace("-", "_"), {})) for rule in (_CUTOFF_REFERENCE_PROFILE, _CUTOFF_TABLE_CONTEXT_PROFILE))
    pins = ((rule, pin) for rule, profile in profiles if profile.get("schema") == rule
            for pin in profile["records"] if pin["project_id"] == project.project_id)
    matches = [(scope, rule, pin) for rule, pin in pins
               for scope in entries.get("mre_scope", ())
               if (scope["evidence"].get("sha256"), scope["evidence"].get("quote")) == (pin["sha256"], pin["table_caption"])]
    if len(matches) != 1:
        return None
    (scope, rule, pin), = matches
    provenance = scope["evidence"]
    edition = scoped.get(pin["sha256"])
    temporal = display_temporal(qualified, edition) if edition else None
    if (not temporal or temporal.status != "ELIGIBLE"
            or temporal.decision_id != provenance.get("metadata", {}).get("temporal_decision_id")
            or not (document := survey.document(pin["sha256"]))):
        return None
    heading = _native_quote(document, provenance.get("page"), pin["table_caption"], provenance["locator"])
    note = _native_quote(document, pin["physical_page"], pin["quote"])
    if not heading or not note:
        return None
    detail = {}
    binding = pin.get("binding")
    if binding == "DATED_ESTIMATE_SUMMARY":
        if not (bound := _dated_summary_cutoff(document, heading, note, scope, pin)):
            return None
        cutoff, detail = bound
    elif not (cutoff := _cutoff_reference_grade(document, heading, note, binding)):
        return None
    display = " ".join(str(cutoff[key]) for key in ("operator", "amount", "unit", "analyte") if cutoff.get(key))
    proof = source_anchor(edition, page=note.page, quote=note.text, locator=note.locator,
                          published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                          rule=rule, cutoff=cutoff,
                          table_reference={"quote": heading.text, "locator": heading.locator, "page": heading.page}, **detail)
    return display, proof, {"scope": scope["scope"], "statement_id": scope["statement_id"]}


def _reviewed_values(record, cutoff, missing, document=None):
    scope = record["display_scope"]
    anchors = record["caption_anchors"]
    head = anchors[0]
    if "mre_scope" in missing:
        yield "mre_scope", scope, head, {}
    if "mre_status" in missing:
        yield "mre_status", "有 MRE（展示證據）", head, {}
    context = record["display_context"]
    if "mre_cutoff" in missing and (quote := context.get("reported_cutoff")):
        cutoffs = _reviewed_cutoffs(quote)
        if len(cutoffs) == 1:
            value = cutoffs[0]
            label = " ".join(str(value[key]) for key in ("operator", "amount", "unit", "analyte") if value.get(key))
            yield "mre_cutoff", label, {"physical_page": record["physical_page"], "text": quote,
                                        "locator": context["reported_cutoff_locator"]}, {"cutoff": value}
    if "mre_date" in missing:
        for anchor in anchors:
            if result := reviewed_estimate_label(anchor["text"], cutoff):
                value, metadata = result
                yield "mre_date", value, anchor, metadata
        if document and (note := reviewed_resource_note_date(document, record, cutoff)):
            yield "mre_date", *note


def _reviewed_quantity(record, missing):
    quantity = _QUANTITY_FIELDS.get(record.get("variable"))
    context = record["display_context"]
    if quantity is None or context["material_basis"] != "WHOLE_ORE":
        return
    row = record["row_anchor"]
    group = context.get("classification_group")
    category = reported_resource_row_category(group["classification"]["text"] if group else row["text"])
    scope = record["display_scope"]
    if category in {"", "TOTAL"} and _INFERRED_SCOPE.search(scope) and not _OTHER_CLASS.search(scope):
        category = "INFERRED_ONLY"
    if not (tag := _QUANTITY_CLASSES.get(category)) or (field := f"{tag}_{quantity}") not in missing:
        return
    raw, raw_unit = record["value_anchor"]["text"], record["native_unit"]
    unit = "Mt" if raw_unit.casefold() == "million tonnes" else raw_unit
    value, target, transform = display_reported_measurement(record["variable"], unit, raw)
    _, low, high = reported_interval(raw)
    proof = {"header": record["header_anchor"], "unit_anchor": record["unit_anchor"]}
    if group:
        proof["classification_group"] = group
    if panel := context.get("table_panel"):
        proof["table_panel"] = panel
    if panel or context.get("quantity_only"):
        for role in ("reported_cutoff", "reported_context"):
            if note := context.get(role):
                proof[f"{role}_witness"] = {"quote": note, "locator": context[f"{role}_locator"]}
    if transform:
        proof["unit_conversion"] = transform
    elif unit != raw_unit:
        proof["unit_conversion"] = {"method": "exact-decimal-unit-transforms-v1", "from": raw_unit,
                                    "to": unit, "power_of_ten": 0}
    cutoffs = _reviewed_cutoffs(context.get("reported_cutoff", ""))
    if len(cutoffs) == 1:
        proof["cutoff"] = cutoffs[0]
        proof["cutoff_locator"] = context["reported_cutoff_locator"]
    fields = {"category": category, "basis": record["chemical_basis"] or "", "material": "WHOLE_ORE",
              "raw_value": raw, "raw_unit": raw_unit, "unit": target,
              "native_precision": (format(low, "f"), format(high, "f"))}
    yield field, value, {**row, "locator": record["value_anchor"]["locator"]}, proof, fields


def _reviewed_quantities(record, missing, entries, survey, cutoff):
    yield from _reviewed_quantity(record, missing)
    if conversion := record.get("heavy_mineral_conversion"):
        masses = _reviewed_quantity(record, {"inf_ore_mt", "mi_ore_mt"})
        for field, _, witness, proof, fields in masses:
            grade_field = field.replace("ore_mt", "treo_grade")
            if grade_field not in missing:
                continue
            if date := reviewed_estimate_label(record["display_scope"], cutoff):
                fields.update(statement_date=date[0], date_basis="ESTIMATE_EFFECTIVE_DATE")
            yield grade_field, conversion["normalized_decimal"], {**witness, "locator": conversion["grade_value"]["locator"]}, {
                **proof, "header": conversion["grade_header"],
                "unit_anchor": conversion["grade_denominator_header"] or conversion["grade_header"],
                "heavy_mineral_conversion": conversion,
            }, {**fields, "basis": "TREO", "raw_value": conversion["grade_token"], "raw_unit": conversion["grade_unit"],
                "unit": conversion["grade_unit"], "native_precision": conversion["normalized_interval"], "badges": ["CALCULATED"]}
    if (survey and record.get("variable") == "ore_mt" and record["display_context"].get("reported_cutoff")
            and reported_resource_row_category(record["row_anchor"]["text"]) == "TOTAL"
            and any(field.startswith("inf_") for field in missing)):
        if document := survey.document(record["source_sha256"]):
            rows = survey.native_rows(record["source_sha256"], include_classified=True)
            for subtotal in reviewed_inferred_subtotal_records(document, record, rows):
                for field, value, witness, proof, fields in _reviewed_quantity(subtotal, missing):
                    yield field, value, witness, {**proof, "classified_subtotal": subtotal["subtotal_scope"]}, fields
    quantity = _QUANTITY_FIELDS.get(record.get("variable"))
    if f"inf_{quantity}" not in missing or record["display_context"]["material_basis"] != "WHOLE_ORE":
        return
    if (not (dated := reviewed_resource_panel_date(entries.get("mre_date", ()), record, cutoff))
            or not (document := survey.document(record["source_sha256"]))
            or not (inferred := reviewed_stacked_inferred_record(document, record))):
        return
    for field, value, witness, proof, fields in _reviewed_quantity(inferred, missing):
        day, date_proof = dated
        fields.update(statement_date=day, date_basis="ESTIMATE_EFFECTIVE_DATE")
        yield field, value, witness, {**proof, "classification_band": inferred["inferred_band"],
                                     "estimate_date_anchor": date_proof}, fields


def _reviewed_statement_context(entries, inputs, project, scoped, survey, qualified):
    yield from reviewed_ore_oxide_percent_facts(entries, inputs, project, scoped, survey, qualified)
    wanted = (*_REVIEWED_FIELDS, *_QUANTITIES)
    missing = {field for field in wanted if not entries.get(field)}
    if not missing:
        return
    records = defaultdict(dict)
    archive_dates = {}
    for edition, record in reviewed_resource_layouts(inputs, project, scoped, survey):
        temporal = display_temporal(qualified, edition)
        if not temporal or temporal.status != "ELIGIBLE":
            continue
        anchors = record["caption_anchors"]
        scope = record["display_scope"]
        statement = digest([project.project_id, edition["sha256"], anchors])
        contexts = ()
        if not record["display_context"].get("quantity_only"):
            if "mre_date" in missing and (archive := reviewed_archive_date(inputs, project, edition, record, survey, temporal.cutoff)):
                archive_dates.setdefault((edition["sha256"], archive[0]), archive)
            document = survey.document(edition["sha256"]) if survey and "mre_date" in missing else None
            contexts = ((key, value, witness, meta, {}) for key, value, witness, meta in
                        _reviewed_values(record, temporal.cutoff, missing, document))
        quantities = _reviewed_quantities(record, missing, entries, survey, temporal.cutoff)
        for field, value, witness, metadata, fields in chain(contexts, quantities):
            fields.update(scope=scope, statement_id=statement)
            if field == "mre_date":
                    fields.update(date_basis=metadata.get("role", "ESTIMATE_EFFECTIVE_DATE"),
                                  statement_date=metadata["date"].get("date", ""))
            proof = source_anchor(edition, page=witness["physical_page"], quote=witness["text"],
                                  locator=witness["locator"], published_at=temporal.publication_date or "",
                                  temporal_decision_id=temporal.decision_id, scope_anchors=anchors,
                                  measurement_locator=record["value_anchor"]["locator"],
                                  material=record["display_context"]["material_basis"],
                                  rule="reviewed-resource-statement-context-v1", **metadata)
            records[field].setdefault((statement, value, witness["locator"]), (value, proof, fields))
    for field in wanted:
        candidates = records[field].values()
        if field in {"mre_cutoff", "mre_date"} and len({item[0].casefold() for item in candidates}) != 1:
            continue
        if field in _QUANTITIES:
            identities = {(val, attrs["unit"], attrs["basis"], attrs["scope"], canonical_json(ev["metadata"].get("cutoff")))
                          for val, ev, attrs in candidates}
            if len(identities) == 1:
                yield field, *next(iter(candidates))
            continue
        for value, proof, fields in candidates:
            yield field, value, proof, fields
    if not records["mre_date"] and len(archive_dates) == 1:
        yield "mre_date", *next(iter(archive_dates.values()))
    if "mre_date" in missing and not (records["mre_date"] or archive_dates):
        if year := reviewed_original_estimate_year(inputs, project, scoped, survey, qualified):
            yield "mre_date", *year
    yield from source_bound_statement_context(entries, survey, heavy_mineral=True)
    yield from reviewed_direct_magnet_oxide(entries, project, scoped, survey, qualified)
    yield from reviewed_total_magnet_oxide(entries, project, scoped, survey, qualified)
    yield from reviewed_reported_oxide_groups(entries, project, scoped, survey, qualified)
    yield from reviewed_reaffirmed_oxides(entries, project, scoped, survey, qualified)


def _matching_exploration_notice(item, pin):
    evidence = item["evidence"]
    facts = evidence.get("metadata", {})
    assertion = facts.get("assertion", {})
    return (item["value"] == "A1" and assertion.get("scope_kind") == "PROJECT"
            and facts.get("exploration_date_role") == "ISSUER_RESULTS_PUBLICATION_DATE"
            and (assertion.get("project_id"), assertion.get("scope"), assertion.get("event_date"),
                 assertion.get("source_sha256"), evidence.get("published_at"), evidence.get("sha256"))
            == (pin["project_id"], pin["scope"], pin["reported_on"], pin["sha256"], pin["reported_on"], pin["sha256"]))


def read_dated_absence(survey, pin):
    """Re-read the pinned exploration quote without inferring current MRE status."""
    try:
        with open_table_geometry(survey.cas.read(pin["sha256"]), "pymupdf") as reader:
            words = [word.text for line in reader.word_lines(pin["physical_page"])
                     for word in line if word_center_within(word, pin["bbox"])]
    except (ImportError, OSError, ValueError):
        return None
    quote = " ".join(words)
    return quote if _EXPLORATION_NO_ESTIMATE.fullmatch(quote) else None


def reviewed_dated_resource_absence(entries, inputs, project, scoped, survey, qualified, cutoff):
    """Display an issuer's exact, historical exploration statement with its date."""
    profile = inputs.get(_DATED_ABSENCE_PROFILE.replace("-", "_"), {})
    if not cutoff or profile.get("schema") != _DATED_ABSENCE_PROFILE or entries.get("mre_status") or entries.get("mre_scope"):
        return None
    pins = [pin for pin in profile["records"] if pin["project_id"] == project.project_id and pin["reported_on"] <= cutoff]
    if len(pins) != 1:
        return None
    pin, = pins
    edition = scoped.get(pin["sha256"])
    when = display_temporal(qualified, edition) if edition else None
    if not when or (when.status, when.source_sha256, when.cutoff) != ("ELIGIBLE", pin["sha256"], cutoff) or not any(
            _matching_exploration_notice(item, pin) for item in entries.get("development_stage", ())):
        return None
    if quote := read_dated_absence(survey, pin):
        page = pin["physical_page"]
        locator = f"PDF page {page}, top-left points [{', '.join(map(str, pin['bbox']))}]"
        day = pin["reported_on"]
        proof = source_anchor(edition, page=page, quote=quote, locator=locator, published_at=day, bbox=pin["bbox"],
                              temporal_decision_id=when.decision_id, rule=_DATED_ABSENCE_PROFILE)
        return f"{day} 原報尚未估算", proof, {"scope": pin["scope"], "statement_date": day}
    return None


def reviewed_statement_context(entries, inputs, project, scoped, survey, qualified, *, cutoff=None):
    """Display reviewed context and replay group grades on already bound source rows."""
    yield from _reviewed_statement_context(entries, inputs, project, scoped, survey, qualified)
    if timezone := getattr(survey, "research_timezone", None):
        if review := (reviewed_referenced_estimate_date(inputs, project, entries, scoped, survey, qualified, timezone)
                      or reviewed_scoped_restatement_date(inputs, project, entries, scoped, survey, qualified)
                      or reviewed_classified_publication_date(inputs, project, entries, scoped, survey, qualified)):
            yield "mre_date", *review
        elif month := reviewed_footer_table_month(entries, project, scoped, survey, qualified):
            yield "mre_date", *month
        elif original := reviewed_original_estimate_citation(inputs, project, entries, scoped, survey, qualified, cutoff):
            yield "mre_date", *original
        elif period := reviewed_estimate_period(entries, inputs, project, scoped, survey, qualified, cutoff):
            yield "mre_date", *period
            if not entries.get("mre_cutoff") and (threshold := cutoff_from_reviewed_period(period)):
                yield "mre_cutoff", *threshold
    if statement_cutoff := reviewed_cutoff_reference(entries, inputs, project, scoped, survey, qualified):
        yield "mre_cutoff", *statement_cutoff
    if getattr(survey, "research_timezone", None):
        yield from reviewed_estimate_edition_facts(inputs, project, entries, scoped, survey, qualified)
    if mass := reviewed_partition_mass(entries, inputs, project, survey, cutoff):
        yield mass
    if absence := reviewed_dated_resource_absence(entries, inputs, project, scoped, survey, qualified, cutoff):
        yield "mre_status", *absence
    yield from native_magnet_group_facts(entries, inputs, project, scoped, survey, qualified, cutoff)
    yield from summarized_magnet_group_facts(entries, inputs, project, scoped, survey, qualified, cutoff)
    yield from reported_group_lane_facts(entries, inputs, project, scoped, survey, qualified, cutoff)
    yield from native_magnet_group_facts(entries, inputs, project, scoped, survey, qualified, cutoff, annual_partition=True)


def _reviewed_grade_for_row(grades, record):
    if (record.get("variable") != "grade" or record.get("chemical_basis") != "TREO"
            or record.get("native_unit") != "%" or record["display_context"]["material_basis"] != "WHOLE_ORE"):
        return None
    row, value = record["row_anchor"], record["value_anchor"]
    matches = [item for item in grades if item["raw_value"] == value["text"] and item["scope"] == record["display_scope"]
               and (item["evidence"]["sha256"], item["evidence"]["page"], item["evidence"]["locator"],
                    item["evidence"]["quote"]) == (record["source_sha256"], row["physical_page"], value["locator"], row["text"])]
    return matches[0] if len(matches) == 1 else None


def _literal_oxide_percent(cell):
    species = cell.chemical_basis
    if species not in KNOWN_OXIDE_SPECIES or cell.unit != "%" or cell.variable != f"{species.lower()}_ppm" or not cell.header:
        return None
    header = " ".join(unicodedata.normalize("NFKC", cell.header.text).split()).casefold()
    if header in {f"% {species.lower()}", f"{species.lower()} %"}:
        return species
    return None


def _reviewed_percent_readings(entries, edition, record, survey, grade):
    sha, source = edition["sha256"], grade["evidence"]
    document = survey.document(sha)
    if document is None:
        return
    page, table_row = source["page"], record["row_anchor"]
    for row in survey.native_rows(sha, include_classified=True):
        if row.physical_page != page or f"PDF page {page}, line {row.row_line}" != table_row["locator"]:
            continue
        for cell in row.cells:
            if not (species := _literal_oxide_percent(cell)) or entries.get(field := f"el_{species.lower()}"):
                continue
            proof = {**source, "locator": cell.value.locator, "metadata": {
                **source["metadata"], "header": cell.header.to_dict(), "unit_label": "%",
                "material": {"basis": "WHOLE_ORE"},
                "reviewed_material_witness": {"candidate_id": record["candidate_id"], "source_sha256": sha,
                                             "scope_anchors": record["caption_anchors"], "row_anchor": table_row},
                "rule": "census-reviewed-ore-oxide-percent-v1",
            }}
            fields = {key: grade[key] for key in ("scope", "category", "statement_date", "statement_id")}
            yield field, cell.value.text, proof, {**fields, "unit": "%", "raw_value": cell.value.text, "raw_unit": "%",
                                                "basis": species, "material": "WHOLE_ORE",
                                                "native_precision": cell.raw_rounding_interval}


def reviewed_ore_oxide_percent_facts(entries, inputs, project, scoped, survey, qualified):
    """Read an exact oxide lane with the existing, independently bound whole-ore statement."""
    grades = [item for item in _measurements(entries) if item["basis"] == "TREO" and item["raw_unit"] == "%"]
    if not grades:
        return
    candidates = defaultdict(dict)
    for edition, record in reviewed_resource_layouts(inputs, project, scoped, survey):
        temporal = display_temporal(qualified, edition)
        if not temporal or temporal.status != "ELIGIBLE" or not (grade := _reviewed_grade_for_row(grades, record)):
            continue
        for field, value, proof, fields in _reviewed_percent_readings(entries, edition, record, survey, grade):
            key = (proof["sha256"], proof["page"], proof["locator"], fields["statement_id"])
            candidates[field][key] = value, proof, fields
    for field, readings in candidates.items():
        if len(readings) == 1:
            yield field, *next(iter(readings.values()))


def oxide_disclosure_counts(entries):
    """Retain the count and source lineage of displayed oxide columns per statement."""
    groups = defaultdict(dict)
    for column, items in entries.items():
        if column.startswith("el_"):
            for item in items:
                if item["statement_id"] and item["evidence"].get("metadata", {}).get("disclosure_count_eligible", True):
                    groups[item["statement_id"]][column] = item
    for statement, items in groups.items():
        sample = next(iter(items.values()))
        proof = {**sample["evidence"], "metadata": {
            "element_fields": sorted(items), "source_lineage_ids": sorted(
                item["lineage_id"] for item in items.values() if item.get("lineage_id")
            ),
        }}
        yield f"{len(items)}/15", proof, {
            "statement_id": statement, "scope": sample["scope"],
            "statement_date": sample["statement_date"], "badges": ["CALCULATED"],
        }


_DYTB_DISPLAY_SPEC = {
    "id": "census-display-dytb-oxide-mass-v1",
    "inputs": ["Dy2O3", "Tb4O7"], "unit": "kt",
    "formula": "Dy2O3_kt + Tb4O7_kt",
    "precision": "sum_replayed_printed_operand_bounds",
}
_MASS_SCOPE = ("project_id", "scope_id", "statement_id", "source_sha256", "effective_date", "category",
               "material_basis", "denominator_basis", "release_id", "temporal_decision_id")
_MAGNET_MASS = BY_GROUP["COMPLETE_MAGNET4_MASS"]
_CLASSIFIED_NDPR_DISPLAY = {
    "id": "census-display-classified-ndpr-mass-v1", "inputs": NDPR_SPECIES, "unit": "kt",
    "formula": "Nd2O3_kt + Pr6O11_kt", "component_formula": BY_GROUP[classified.GROUP].spec,
    "precision": "sum_replayed_printed_operand_bounds",
}


def _formal_oxide_mass(item, statuses):
    if item["origin"] != "FORMAL_DERIVED" or "VERIFIED" not in item["badges"]:
        return
    row = statuses.get(tuple(item["formal_key"]), {})
    if not row.get("precision") or not item.get("input_observation_ids") or not item.get("lineage_id"):
        return
    if (item["unit"], item.get("material"), row.get("denominator_basis")) != ("kt", "WHOLE_ORE", "ABSOLUTE_RESOURCE_MASS"):
        return
    try:
        precision = json.loads(row["precision"])
        low, high = map(Decimal, precision["rounding_interval"])
        point = Decimal(item["value"])
    except (InvalidOperation, KeyError, ValueError, TypeError):
        return
    if precision.get("unit") == "kt" and all(q.is_finite() for q in (point, low, high)) and 0 <= low <= point <= high:
        return item, row, (point, low, high)


def _same_mass_scope(left, right):
    return all(left.get(key) == right.get(key) for key in _MASS_SCOPE)


def _matching_oxide_masses(entries, statuses, species):
    operands = [entries.get("el_" + member.lower(), ()) for member in species]
    if any(len(side) != 1 for side in operands):
        return
    matches = [_formal_oxide_mass(side[0], statuses) for side in operands]
    if not all(matches) or [item["basis"] for item, _, _ in matches] != list(species):
        return
    _, base, _ = matches[0]
    if (not all(base.get(key) for key in ("scope_id", "statement_id", "source_sha256"))
            or any(not _same_mass_scope(base, row) or row["formula_id"] != base["formula_id"]
                   for _, row, _ in matches[1:])):
        return
    return matches


def _sum_mass_intervals(matches):
    intervals = [interval for _, _, interval in matches]
    quantities = tuple(chain.from_iterable(intervals))
    with localcontext() as context:
        context.prec = max(q.adjusted() for q in quantities) - min(q.as_tuple().exponent for q in quantities) + 3
        return tuple(sum(bounds) for bounds in zip(*intervals, strict=True))


def _mass_display(matches, formula):
    first, _, _ = matches[0]
    value, low, high = map(lambda q: format(q, "f"), _sum_mass_intervals(matches))
    operands = [dict(chemical_basis=i["basis"], value=i["value"], unit=i["unit"], evidence=i["evidence"],
                     input_observation_ids=i["input_observation_ids"], derived_lineage_id=i["lineage_id"])
                for i, _, _ in matches]
    proof = {**first["evidence"], "metadata": {
        **formula, "rounding_interval": [low, high], "operands": operands,
        "resource_statement_id": first["statement_id"],
    }}
    fields = {
        **{name: first[name] for name in ("unit", "statement_id", "scope", "statement_date", "category", "material")},
        "basis": "+".join(operand["chemical_basis"] for operand in operands), "badges": ["CALCULATED"],
        "input_observation_ids": sorted({obs for operand in operands for obs in operand["input_observation_ids"]}),
    }
    return value, proof, fields


def _magnet_mass_formula(matches, statuses):
    """Project the existing D-7 derivation only when all four operands reconcile."""
    _, base, _ = matches[0]
    output, = _MAGNET_MASS.outputs
    row = statuses.get((base["project_id"], output), {})
    rule = registered_formula(row.get("column"), _MAGNET_MASS.id, registry=REGISTRY_V2_SHA256)
    if (not rule or row.get("formula_id") != rule["id"] or row.get("formula_sha256") != rule["sha256"]
            or row.get("value_origin") != "FORMAL_DERIVED" or not row.get("lineage_id") or row.get("unit") != "kt"
            or row.get("chemical_basis") != "+".join(MAGNET_OXIDE_SPECIES) or not _same_mass_scope(base, row)):
        return
    try:
        precision = json.loads(row["precision"])
        frozen_bounds = (Decimal(row["value"]), *map(Decimal, precision["rounding_interval"]))
        frozen_inputs = set(json.loads(row["input_observation_ids"]))
    except (InvalidOperation, KeyError, ValueError, TypeError):
        return
    if (precision.get("unit") == "kt" and all(bound.is_finite() for bound in frozen_bounds)
            and frozen_bounds == _sum_mass_intervals(matches)
            and frozen_inputs == {obs for item, _, _ in matches for obs in item["input_observation_ids"]}):
        return {"formula": rule["expression"], "formula_id": rule["id"], "formula_sha256": rule["sha256"],
                "derived_lineage_id": row["lineage_id"]}


def _classified_resource_input(row, base, stored_unit, target_unit):
    if ((row.get("value_origin"), row.get("temporal_status"), row.get("unit")) != ("FORMAL_SELECTION", "ELIGIBLE", stored_unit)
            or row.get("chemical_basis") != "TREO" or not row.get("observation_id")
            or any(row.get(key) != base.get(key) for key in _MASS_SCOPE if key != "denominator_basis")):
        raise ValueError("Classified aggregate requires the selected whole-ore resource inputs")
    precision = json.loads(row["precision"])
    intervals = converted_reported_interval(row["raw_value"], row["raw_unit"], target_unit, precision["significant_figures"])
    selected = converted_reported_interval(row["value"], stored_unit, target_unit, None)[0]
    if intervals[0] != selected:
        raise ValueError("Classified aggregate resource input differs from the printed quantity")
    return Quantity(*intervals)


def _classified_ndpr_formula(group, statuses, survey):
    _, base, _ = group[0]
    review = classified.REVIEWS.get(base["source_sha256"])
    if (not review or (base["project_id"], base["scope"], base["effective_date"], base["category"]) !=
            (review["project_id"], review["scope"], review["effective_date"], review["category"])):
        return
    component = BY_GROUP[classified.GROUP]
    selected = [statuses.get((base["project_id"], key), {}) for key in ("ore_mt", "treo_grade_pct")]
    try:
        inputs = [_classified_resource_input(row, base, unit, target)
                  for row, (unit, target) in zip(selected, (("Mt", "Mt"), ("%", "ppm")), strict=True)]
        if not (document := survey.document(base["source_sha256"])):
            return
        witness = classified.read_original(document, review)
        for item, row, expected in group:
            rule = registered_formula(row["column"], component.id, registry=REGISTRY_V2_SHA256)
            if (not rule or row["formula_id"] != rule["id"] or row["formula_sha256"] != rule["sha256"]
                    or row["temporal_status"] != "ELIGIBLE"
                    or list(item["input_observation_ids"]) != [r["observation_id"] for r in selected]):
                return
            original = evaluate_formula(classified.GROUP, inputs, context={
                classified.CLASSIFIED_OXIDE_EVIDENCE: witness, "included_members": [item["basis"]],
            })
            if (original.point, original.lower, original.upper) != expected:
                return
    except (DocumentError, InvalidOperation, IndexError, KeyError, TypeError, ValueError):
        return
    return {"formula": _CLASSIFIED_NDPR_DISPLAY["formula"], "formula_id": _CLASSIFIED_NDPR_DISPLAY["id"],
            "formula_sha256": digest(_CLASSIFIED_NDPR_DISPLAY), "source_component_formula": component.spec,
            "classified_source_rows": witness}


def oxide_display_summaries(entries, statuses, survey):
    for value, proof, fields in oxide_disclosure_counts(entries):
        yield "elements_reported", value, proof, fields
    if not entries.get("hree_dytb") and (pair := _matching_oxide_masses(entries, statuses, _DYTB_DISPLAY_SPEC["inputs"])):
        if survey.document(pair[0][1]["source_sha256"]):
            yield "hree_dytb", *_mass_display(pair, {
                "formula": _DYTB_DISPLAY_SPEC["formula"], "formula_id": _DYTB_DISPLAY_SPEC["id"],
                "formula_sha256": digest(_DYTB_DISPLAY_SPEC),
            })
    if not entries.get("magnet_reo") and (group := _matching_oxide_masses(entries, statuses, MAGNET_OXIDE_SPECIES)):
        if (formula := _magnet_mass_formula(group, statuses)) and survey.document(group[0][1]["source_sha256"]):
            yield "magnet_reo", *_mass_display(group, formula)
    if not entries.get("ndpr") and (pair := _matching_oxide_masses(entries, statuses, NDPR_SPECIES)):
        if formula := _classified_ndpr_formula(pair, statuses, survey):
            yield "ndpr", *_mass_display(pair, formula)


def single_resource_panel(title, row):
    """Exclude horizontally interleaved tables until their two column groups are independently located."""
    heading = r"\bTable\s+\d+"
    return (len(re.findall(heading, title, re.I)) <= 1
            and not re.search(heading, row, re.I)
            and len(re.findall(r"\bTotals?\b", row, re.I)) <= 1)
