"""Replay original magnet-oxide grades from columns linked to scoped Census TREO rows."""

import re
import unicodedata

from .census_display_evidence import display_temporal, source_anchor
from .comparability import MAGNET_OXIDE_SPECIES, MREO_BASIS
from .contracts.temporal import evaluate_temporal
from .documents import DocumentError
from .normalization import reported_interval
from .observations import NUMBER
from .resource_statement_text import original_resource_quote
from .resource_table_binding import column_spans_overlap, header_column_rail, layout_line_spans, normalize_table_label
from .sources import validate_edition_proofs

RULE = "census-native-magnet-groups-v1"
_GROUP_HEADER = re.compile(r"MREO(?P<note>\d{1,2})?", re.I)
_LOCATION = re.compile(r"PDF page (\d+), line (\d+), columns (\d+)-(\d+)(?:;.*)?")
_ELEMENTS = frozenset(re.match(r"[A-Z][a-z]?", species)[0].casefold() for species in MAGNET_OXIDE_SPECIES)
_OXIDES = frozenset(species.casefold() for species in MAGNET_OXIDE_SPECIES)
_INLINE = re.compile(r"MREO\s*\((?P<species>[^()]+)\)", re.I)
_FOOTNOTE = re.compile(
    r"(?P<note>\d{1,2})\s+Total (?:permanent )?magnet REO \(MREO\)\s*=\s*"
    r"(?:Total (?:permanent )?magnet REOs?\s*)?"
    r"\((?P<species>[^()]+)\)", re.I,
)
_NAMED_ELEMENTS = re.compile(r"[•*]?\s*Magnet Rare Earth Oxides \(MREO\) defined as (?P<elements>[A-Za-z, ]+)", re.I)
_VALID_CLASSES = {"INFERRED_ONLY", "INDICATED_ONLY", "MEASURED_INDICATED_TOTAL"}


def _unique(items):
    matches = tuple(items)
    return matches[0] if len(matches) == 1 else None


def _spans(lines, page, line):
    return layout_line_spans(lines[line - 1], page, line, disjoint=True)


def _ppm_lane(heading, headers, units, values):
    unit = _unique(span for span in units if span.text.casefold().strip("()") == "ppm"
                   and header_column_rail(span, headers, unit_tier=True) == heading)
    if unit is None:
        return None
    value = _unique(span for span in values if header_column_rail(span, units, unit_tier=False) == unit)
    if value and re.fullmatch(NUMBER, value.text):
        return unit, value


def _four_printed_operands(headers, units, values, magnitude):
    components = {}
    for species in _OXIDES:
        header = _unique(span for span in headers if normalize_table_label(span.text).casefold() == species)
        if not header or not (lane := _ppm_lane(header, headers, units, values)):
            return ()
        components[species] = (header, *lane)
    if len({value for _, _, value in components.values()}) != len(_OXIDES):
        return ()
    bounds = [reported_interval(value.text) for _, _, value in components.values()]
    _, low, high = reported_interval(magnitude)
    if max(low, sum(bound[1] for bound in bounds)) > min(high, sum(bound[2] for bound in bounds)):
        return ()
    return tuple((h.to_dict(), u.to_dict(), value.to_dict()) for h, u, value in sorted(components.values(), key=lambda pair: pair[0].text))


def _chemical_definition(definition, note, headers, units, values, magnitude):
    literal = unicodedata.normalize("NFKC", definition)
    explicit = _FOOTNOTE.fullmatch(literal) if note else _INLINE.fullmatch(literal)
    if explicit and (not note or explicit["note"] == note):
        members = ["".join(word.split()).casefold() for word in explicit["species"].split("+")]
        if len(members) == len(_OXIDES) and set(members) == _OXIDES:
            return {"mode": "PRINTED_OXIDE_FORMULAS"}
    if not note and (named := _NAMED_ELEMENTS.fullmatch(literal)):
        elements = [word.strip().casefold() for word in named["elements"].split(",")]
        if len(elements) == len(_ELEMENTS) and set(elements) == _ELEMENTS:
            if operands := _four_printed_operands(headers, units, values, magnitude):
                return {"mode": "PRINTED_ELEMENT_DEFINITION_WITH_SAME_ROW_OXIDES", "components": operands}
    return None


def read_native_magnet_group(document, binding, grade):
    """Consume an existing scoped grade and verify the adjacent original MREO grade."""
    evidence = grade["evidence"]
    page = binding["physical_page"]
    sha = binding["source_sha256"]
    if (document.source_sha256 != sha or (evidence.get("sha256"), evidence.get("page")) != (sha, page)
            or grade["scope"] != binding["scope"] or grade["category"] not in _VALID_CLASSES
            or grade["basis"] != "TREO" or grade["raw_unit"] != "ppm" or not grade["statement_id"] or not grade["material"]):
        return None
    if not (location := _LOCATION.fullmatch(evidence["locator"])) or int(location[1]) != page:
        return None
    row, start, stop = (int(location[n]) for n in (2, 3, 4))
    head, unit = binding["header_line"], binding["unit_line"]
    first, last = binding["data_rows"]
    if not 1 <= head < unit < first <= row <= last or unit - head > 4:
        return None
    lines = document.locate(page).text.splitlines()
    if last > len(lines) or normalize_table_label(lines[row - 1]) != normalize_table_label(evidence["quote"]):
        return None
    caption = original_resource_quote(document, page, binding["caption"])
    definition = original_resource_quote(document, page, binding["definition"])
    definition_locator = binding.get("definition_locator") or f"PDF page {page}, line {binding['definition_line']}"
    if (not caption or caption.locator != binding["caption_locator"] or not definition
            or definition.locator != definition_locator):
        return None
    headers, units, values = (_spans(lines, page, number) for number in (head, unit, row))
    anchor = _unique(part for part in values if (part.start_column, part.end_column, part.text) == (start, stop, grade["raw_value"]))
    group = _unique(part for part in headers if _GROUP_HEADER.fullmatch(normalize_table_label(part.text)))
    if not (anchor and group and (lane := _ppm_lane(group, headers, units, values))):
        return None
    unit_span, reading = lane
    if reading == anchor or column_spans_overlap(reading, anchor):
        return None
    marker = _GROUP_HEADER.fullmatch(normalize_table_label(group.text))["note"]
    chemistry = _chemical_definition(definition.text, marker, headers, units, values, reading.text)
    if chemistry is None:
        return None
    return reading, {"header": group.to_dict(), "unit_anchor": unit_span.to_dict(),
                     "scope_anchor": {"quote": caption.text, "locator": caption.locator},
                     "group_definition": {"quote": definition.text, "locator": definition.locator,
                                          "members": MAGNET_OXIDE_SPECIES, **chemistry}}


def resource_group_temporal(edition, survey, qualified, cutoff):
    """Replay publication eligibility for an original resource-grade display."""
    if temporal := display_temporal(qualified, edition):
        return temporal, {}
    if cutoff is None or survey.research_timezone is None or edition.get("archived_publication_reference_sha256"):
        return None, {}
    claims = edition["temporal_evidence"]
    missing = [claim["reference_sha256"] for claim in claims if claim["kind"] == "PUBLISHER_EDITION_RECORD"
               and not survey.cas.path(claim["reference_sha256"]).is_file()]
    if not missing:
        return None, {}
    # Replay surviving exact-byte public capture receipts. Unavailable publisher
    # records cannot establish a publication day or override a verified receipt.
    capture = {**edition, "temporal_evidence": [claim for claim in claims if claim["reference_sha256"] not in missing]}
    try:
        proofs = validate_edition_proofs(survey.cas, capture, survey.research_timezone)
        decision = evaluate_temporal(source_sha256=edition["sha256"], cutoff=cutoff, observation_role="DOCUMENT",
                                     acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs)
    except (OSError, TypeError, ValueError):
        return None, {}
    return decision, {"replayed_temporal_decision": decision.to_dict(), "unavailable_publisher_evidence": missing}


def native_magnet_group_facts(entries, inputs, project, scoped, survey, qualified, cutoff):
    spec = inputs.get("census_native_magnet_groups_v1")
    if entries.get("magnet_reo") or spec is None:
        return
    if spec["schema"] != RULE:
        raise ValueError("Unsupported native magnet group schema")
    grades = (*entries.get("inf_treo_grade", ()), *entries.get("mi_treo_grade", ()))
    for binding in spec["bindings"]:
        if binding["project_id"] != project.project_id or (edition := scoped.get(binding["source_sha256"])) is None:
            continue
        temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
        document = survey.document(edition["sha256"]) if temporal and temporal.status == "ELIGIBLE" else None
        if document is None:
            continue
        for grade in grades:
            try:
                result = read_native_magnet_group(document, binding, grade)
            except (DocumentError, ValueError):
                continue
            if result is None:
                continue
            reading, witnesses = result
            point, low, high = reported_interval(reading.text)
            if not 0 <= point <= 1_000_000:
                continue
            evidence = grade["evidence"]
            cutoff_evidence = evidence["metadata"].get("cutoff") or evidence["metadata"].get("reported_cutoff_evidence")
            proof = source_anchor(edition, page=reading.physical_page, quote=evidence["quote"], locator=reading.locator,
                                  published_at=temporal.publication_date or "",
                                  temporal_decision_id=temporal.decision_id, rule=RULE, cutoff=cutoff_evidence,
                                  linked_treo_grade_locator=evidence["locator"], **witnesses, **timing)
            fields = {key: grade[key] for key in ("scope", "category", "statement_id", "statement_date", "material")}
            yield "magnet_reo", reading.text, proof, {**fields, "basis": MREO_BASIS, "unit": "ppm", "raw_unit": "ppm",
                "raw_value": reading.text, "native_precision": (format(low, "f"), format(high, "f"))}
