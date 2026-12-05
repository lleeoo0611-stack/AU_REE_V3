"""Replay original magnet-oxide grades from columns linked to scoped Census TREO rows."""

import re
import unicodedata

from .census_display_evidence import display_temporal, source_anchor
from .census_resource_quantity_lanes import read_panel_cells
from .classified_oxide_mass import HEADER, REVIEWS, read_original
from .comparability import MAGNET_OXIDE_SPECIES, MREO_BASIS
from .contracts.temporal import evaluate_temporal
from .derivation_math import converted_reported_interval
from .documents import DocumentError
from .normalization import reported_interval
from .observations import NUMBER
from .resource_statement_text import explicitly_unapplied_cutoff, original_resource_quote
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
_CLASSIFIED_DEFINITION = re.compile(r"\bMREO means Magnet Rare Earth Oxides and comprises ([^.]+)\.", re.I)
_GROUP_CLASSES = {"INDICATED": "INDICATED_ONLY", "INFERRED": "INFERRED_ONLY"}
_SUMMARY_CLASSES = {"Measured": "MEASURED_ONLY", "Indicated": "INDICATED_ONLY", "Inferred": "INFERRED_ONLY"}
_SUMMARY_DEFINITION = re.compile(r"(\d{1,2}) MREO \(being a subset of TREO\) is the sum of ([^.]+)\.", re.I)
_TREO_HEADER = re.compile(r"TREO\d{0,2}", re.I)
_SUMMARY_RULE = "census-magnet-resource-summaries-v1"


def _unique(items):
    matches = tuple(items)
    return matches[0] if len(matches) == 1 else None


def _spans(lines, page, line):
    return layout_line_spans(lines[line - 1], page, line, disjoint=True)


def _numeric_lane(heading, headers, units, values, expected_unit="ppm"):
    unit = _unique(span for span in units if span.text.casefold().strip("()") == expected_unit.casefold()
                   and header_column_rail(span, headers, unit_tier=True) == heading)
    if unit is None:
        return None
    value = _unique(span for span in values if header_column_rail(span, units, unit_tier=False) == unit)
    if value and re.fullmatch(NUMBER, value.text):
        return unit, value


def _four_printed_operands(headers, units, values):
    components = {}
    for species in _OXIDES:
        header = _unique(span for span in headers if normalize_table_label(span.text).casefold() == species)
        if not header or not (lane := _numeric_lane(header, headers, units, values)):
            return ()
        components[species] = (header, *lane)
    if len({value for _, _, value in components.values()}) != len(_OXIDES):
        return ()
    return tuple((h.to_dict(), u.to_dict(), value.to_dict()) for h, u, value in sorted(components.values(), key=lambda pair: pair[0].text))


def _chemical_definition(definition, note, magnitude, operands):
    literal = unicodedata.normalize("NFKC", definition)
    explicit = _FOOTNOTE.fullmatch(literal) if note else _INLINE.fullmatch(literal)
    if explicit and (not note or explicit["note"] == note):
        members = ["".join(word.split()).casefold() for word in explicit["species"].split("+")]
        if len(members) == len(_OXIDES) and set(members) == _OXIDES:
            return {"mode": "PRINTED_OXIDE_FORMULAS"}
    if not note and (named := _NAMED_ELEMENTS.fullmatch(literal)):
        elements = [word.strip().casefold() for word in named["elements"].split(",")]
        if len(elements) == len(_ELEMENTS) and set(elements) == _ELEMENTS and operands:
            _, low, high = reported_interval(magnitude)
            bounds = [reported_interval(value["text"]) for _, _, value in operands]
            if max(low, sum(bound[1] for bound in bounds)) <= min(high, sum(bound[2] for bound in bounds)):
                return {"mode": "PRINTED_ELEMENT_DEFINITION_WITH_SAME_ROW_OXIDES", "components": operands}
    return None


def _annual_grade_anchor(grade, headers, units, values):
    """Confirm a scalar grade witness against the complete original class row."""
    evidence = grade["evidence"]
    header = _unique(span for span in headers if span.text == "TREO")
    category = _GROUP_CLASSES.get(values[0].text.upper()) if values else None
    if not header or category != grade["category"] or not (lane := _numeric_lane(header, headers, units, values)):
        return False
    unit, token = lane
    original = {"header": header.to_dict(), "unit": unit.to_dict(), "value": token.to_dict(), "literal": token.text}
    return evidence["quote"] == token.text and evidence.get("metadata", {}).get("column") == original


def _annual_oxide_lanes(document, binding, row, caption, role):
    panel = {"anchor": {"page": caption.page, "quote": caption.text, "locator": caption.locator},
             "anchor_end": int(caption.locator.rsplit(" ", 1)[1].split("-")[-1]),
             "tiers": [binding["header_line"], binding["unit_line"]], "alignment": "NEAREST_HEADER"}
    cells = read_panel_cells(document, panel, role, row, [(member, "ppm") for member in MAGNET_OXIDE_SPECIES])
    return tuple((lane["header"], lane["unit"], lane["value"]) for _, lane in sorted(cells.items()))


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
    if last > len(lines):
        return None
    caption = original_resource_quote(document, page, binding["caption"])
    definition = original_resource_quote(document, page, binding["definition"])
    definition_locator = binding.get("definition_locator") or f"PDF page {page}, line {binding['definition_line']}"
    if (not caption or caption.locator != binding["caption_locator"] or not definition
            or definition.locator != definition_locator):
        return None
    headers, units, values = (_spans(lines, page, number) for number in (head, unit, row))
    if binding.get("annual_partition"):
        if not _annual_grade_anchor(grade, headers, units, values):
            return None
    elif normalize_table_label(lines[row - 1]) != normalize_table_label(evidence["quote"]):
        return None
    anchor = _unique(part for part in values if (part.start_column, part.end_column, part.text) == (start, stop, grade["raw_value"]))
    group = _unique(part for part in headers if _GROUP_HEADER.fullmatch(normalize_table_label(part.text)))
    if not (anchor and group and (lane := _numeric_lane(group, headers, units, values))):
        return None
    unit_span, reading = lane
    if reading == anchor or column_spans_overlap(reading, anchor):
        return None
    marker = _GROUP_HEADER.fullmatch(normalize_table_label(group.text))["note"]
    operands = (_annual_oxide_lanes(document, binding, row, caption, values[0].text) if binding.get("annual_partition")
                else _four_printed_operands(headers, units, values))
    chemistry = _chemical_definition(definition.text, marker, reading.text, operands)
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


def native_magnet_group_facts(entries, inputs, project, scoped, survey, qualified, cutoff, *, annual_partition=False):
    spec = inputs.get("census_native_magnet_groups_v1")
    if entries.get("magnet_reo") or spec is None:
        return
    if spec["schema"] != RULE:
        raise ValueError("Unsupported native magnet group schema")
    grades = (*entries.get("inf_treo_grade", ()), *entries.get("mi_treo_grade", ()))
    matched = False
    for binding in spec["bindings"]:
        if (bool(binding.get("annual_partition")) != annual_partition or binding["project_id"] != project.project_id
                or (edition := scoped.get(binding["source_sha256"])) is None):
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
            quote = " ".join(document.locate(reading.physical_page, line=reading.line).text.split())
            proof = source_anchor(edition, page=reading.physical_page, quote=quote if annual_partition else evidence["quote"],
                                  locator=reading.locator,
                                  published_at=temporal.publication_date or "",
                                  temporal_decision_id=temporal.decision_id, rule=RULE, cutoff=cutoff_evidence,
                                  linked_treo_grade_locator=evidence["locator"], **witnesses, **timing)
            fields = {key: grade[key] for key in ("scope", "category", "statement_id", "statement_date", "material")}
            matched = True
            yield "magnet_reo", reading.text, proof, {**fields, "basis": MREO_BASIS, "unit": "ppm", "raw_unit": "ppm",
                "raw_value": reading.text, "native_precision": (format(low, "f"), format(high, "f"))}
    if not matched and not annual_partition:
        yield from classified_magnet_group_facts(entries, project, scoped, survey, qualified, cutoff)


def _classified_definition(document, physical_page, lines):
    found = _unique(_CLASSIFIED_DEFINITION.finditer(" ".join(" ".join(lines).split())))
    if not found:
        return None
    species = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", unicodedata.normalize("NFKC", found[1]))
    if len(species) == len(_OXIDES) and {item.strip().casefold() for item in species} == _OXIDES:
        return original_resource_quote(document, physical_page, found[0])
    return None


def read_classified_magnet_group(document, review):
    """Read the native ppm column for every already reviewed category at the base cutoff."""
    classified = read_original(document, review)
    page = classified["physical_page"]
    lines = document.locate(page).text.splitlines()
    after_rows = max(row["line"] for row in classified["rows"])
    definition = _classified_definition(document, page, lines[after_rows:])
    caption = original_resource_quote(document, page, review["caption"])
    if not definition or not caption:
        return ()
    headers, units = (_spans(lines, page, classified[key]["line"]) for key in ("header", "units"))
    group = _unique(span for span in headers if span.text == "MREO")
    if not group:
        return ()
    readings = []
    for row in classified["rows"]:
        lane = _numeric_lane(group, headers, units, _spans(lines, page, row["line"]))
        if not lane or lane[1].text != row["tokens"][HEADER.index("MREO")] or row["category"] not in _GROUP_CLASSES:
            return ()
        unit, reading = lane
        precision = reported_interval(reading.text, significant_figures=classified["significant_figures"])
        if not 0 <= precision[0] <= 1_000_000:
            return ()
        readings.append((reading, precision[1:], _GROUP_CLASSES[row["category"]], row["quote"], {
            "header": group.to_dict(), "unit_anchor": unit.to_dict(), "table": classified["table"],
            "category_heading": row["category_heading"], "review_sha256": classified["review_sha256"],
            "scope_anchor": {"quote": caption.text, "locator": caption.locator},
            "scope_witness": classified["scope_witness"], "dry_basis_witness": classified["dry_basis_witness"],
            "publisher_significant_figures": classified["significant_figures"],
            "group_definition": {"quote": definition.text, "locator": definition.locator, "members": MAGNET_OXIDE_SPECIES},
        }))
    return readings


def _classified_scope_matches(item, review, sha):
    return (item["evidence"].get("sha256") == sha and item["scope"] == review["scope"]
            and item["category"] == review["category"] and item["statement_date"] == review["effective_date"]
            and bool(item["statement_id"]))


def classified_magnet_group_facts(entries, project, scoped, survey, qualified, cutoff):
    """Show exact class-specific grades without treating their parent Total as a group grade."""
    for sha, review in REVIEWS.items():
        if project.project_id != review["project_id"] or not (edition := scoped.get(sha)):
            continue
        if edition["receipt_sha256"] != review["source_capture_sha256"]:
            continue
        parent = _unique(item for item in entries.get("mre_scope", ()) if _classified_scope_matches(item, review, sha))
        base = _unique(item for item in entries.get("mre_cutoff", ()) if _classified_scope_matches(item, review, sha)
                       and [item["value"], item["unit"], item["basis"]] == review["cutoff"])
        if not parent or not base or parent["statement_id"] != base["statement_id"]:
            continue
        temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
        document = survey.document(sha) if temporal and temporal.status == "ELIGIBLE" else None
        if document is None:
            continue
        try:
            readings = read_classified_magnet_group(document, review)
        except (DocumentError, IndexError, ValueError):
            continue
        for reading, bounds, category, quote, witnesses in readings:
            proof = source_anchor(edition, page=reading.physical_page, quote=quote, locator=reading.locator,
                                  published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                                  rule="census-classified-magnet-group-v1", cutoff=review["cutoff"],
                                  selected_cutoff=base["evidence"], parent_scope=parent["evidence"], **witnesses, **timing)
            yield "magnet_reo", reading.text, proof, {
                "basis": MREO_BASIS, "material": "WHOLE_ORE", "category": category, "unit": "ppm", "raw_unit": "ppm",
                "raw_value": reading.text, "scope": review["caption"], "statement_id": parent["statement_id"],
                "statement_date": parent["statement_date"], "native_precision": tuple(format(x, "f") for x in bounds),
            }


def _summary_controls(headers, units, row, grade_unit):
    mass = _unique(h for h in headers if h.text == "Tonnes")
    grade = _unique(h for h in headers if _TREO_HEADER.fullmatch(h.text))
    if mass and grade:
        mt = _numeric_lane(mass, headers, units, row, "Mt")
        treo = _numeric_lane(grade, headers, units, row, grade_unit)
        if mt and treo:
            return mt[1], treo[1]
    return None


def _summary_components(control, tail, group, unit):
    headers = tuple(cell for cell in control if cell.text.casefold() in _OXIDES)
    if len(headers) != len(_OXIDES) or {cell.text.casefold() for cell in headers} != _OXIDES:
        return None
    if not (headers[0].start_column <= group.start_column <= unit.end_column <= headers[-1].end_column):
        return None
    joined = [(head, _unique(value for value in tail if column_spans_overlap(head, value))) for head in headers]
    if all(value and re.fullmatch(NUMBER, value.text) for _, value in joined):
        if len({value for _, value in joined}) == len(_OXIDES):
            return joined
    return None


def _read_summary_class(block, bound, summary_tiers, reference_tiers, group, unit, grade_unit):
    category, ctrl, print_row, tail = block
    original, classification = bound
    label = _unique(span for span in category if span.text == classification)
    if not label or not original or original[0].text != classification:
        return None
    components = _summary_components(ctrl, tail, group, unit)
    if not components or len(print_row) != 1 or not re.fullmatch(NUMBER, print_row[0].text):
        return None
    reading, = print_row
    if not components[0][0].start_column <= reading.start_column <= reading.end_column <= components[-1][0].end_column:
        return None
    published = _summary_controls(*summary_tiers, ctrl, "ppm")
    reference = _summary_controls(*reference_tiers, original, grade_unit)
    if not published or not reference:
        return None
    printed_values = [reported_interval(value.text)[0] for value in published]
    referenced_values = [converted_reported_interval(value.text, unit, target, None)[0]
                         for value, unit, target in zip(reference, ("Mt", grade_unit), ("Mt", "ppm"), strict=True)]
    bounds = [reported_interval(value.text) for _, value in components]
    point, low, high = reported_interval(reading.text)
    if (printed_values != referenced_values or not 0 <= point <= 1_000_000
            or max(low, sum(v[1] for v in bounds)) > min(high, sum(v[2] for v in bounds))):
        return None
    return reading, {
        "category_anchor": label.to_dict(),
        "observed_component_columns": [{"header": head.to_dict(), "value": value.to_dict()} for head, value in components],
        "resource_summary_controls": [span.to_dict() for span in published],
        "dated_reference_controls": [span.to_dict() for span in reference],
    }


def _summary_source_anchors(document, review):
    pairs = {role: original_resource_quote(document, pin["page"], pin["quote"]) for role, pin in review["anchors"].items()}
    if any(not proof or proof.locator != review["anchors"][role]["locator"] for role, proof in pairs.items()):
        return None
    if not explicitly_unapplied_cutoff(pairs["cutoff"].text):
        return None
    return pairs


def read_magnet_resource_summary(document, review):
    """Read printed class grades from a summary that reconciles to a dated resource table."""
    if document.source_sha256 != review["source_sha256"] or not (anchors := _summary_source_anchors(document, review)):
        return ()
    page = review["physical_page"]
    if page != anchors["scope_link"].page + 1 or anchors["definition"].locator != f"PDF page {page}, line {review['definition_line']}":
        return ()
    original_page = anchors["dated_scope"].page
    lines, reference_lines = (document.locate(i).text.splitlines() for i in (page, original_page))
    header, unit_line = review["tiers"]
    summary_tiers = tuple(_spans(lines, page, n) for n in (header, unit_line))
    reference_tiers = tuple(_spans(reference_lines, original_page, n) for n in review["reference_tiers"])
    group = _unique(h for h in summary_tiers[0] if _GROUP_HEADER.fullmatch(h.text))
    if not group or not (note := _SUMMARY_DEFINITION.fullmatch(anchors["definition"].text)):
        return ()
    members = {name.strip().casefold() for name in note[2].split(",")}
    unit = _unique(u for u in summary_tiers[1] if u.text.strip("()").casefold() == "ppm" and column_spans_overlap(u, group))
    if members != _OXIDES or len(note[2].split(",")) != len(_OXIDES) or not unit or note[1] != _GROUP_HEADER.fullmatch(group.text)["note"]:
        return ()
    cutoff = anchors["cutoff"]
    proof = {
        "header": group.to_dict(), "unit_anchor": unit.to_dict(),
        "cutoff": {"quote": cutoff.text, "page": cutoff.page, "locator": cutoff.locator},
        "scope_link": {"quote": anchors["scope_link"].text, "locator": anchors["scope_link"].locator},
        "group_definition": {"quote": anchors["definition"].text, "locator": anchors["definition"].locator,
                             "members": MAGNET_OXIDE_SPECIES},
    }
    results = []
    boundary = unit_line
    for row in review["rows"]:
        category, control, group_line, component = row["category_line"], row["control_line"], row["group_line"], row["component_line"]
        if not boundary < group_line <= category <= control < component < review["definition_line"]:
            return ()
        boundary = component
        classification = row["category"]
        if classification not in _SUMMARY_CLASSES:
            return ()
        block = tuple(_spans(lines, page, n) for n in (category, control, group_line, component))
        original = _spans(reference_lines, original_page, row["reference_line"])
        if not (reading := _read_summary_class(block, (original, classification), summary_tiers, reference_tiers,
                                                group, unit, review["reference_grade_unit"])):
            return ()
        value, details = reading
        results.append((value, classification, {**proof, **details}))
    return results


def summarized_magnet_group_facts(entries, inputs, project, scoped, survey, qualified, cutoff):
    """Attach a cross-checked resource summary to its existing Census statement."""
    profile = inputs.get(_SUMMARY_RULE.replace("-", "_"))
    if not profile or entries.get("magnet_reo"):
        return
    if profile["schema"] != _SUMMARY_RULE:
        raise ValueError("Unsupported magnet resource summary schema")
    for review in profile["bindings"]:
        sha = review["source_sha256"]
        if project.project_id != review["project_id"] or not (edition := scoped.get(sha)):
            continue
        if edition["receipt_sha256"] != review["capture_sha256"]:
            continue
        expected = review["anchors"]["dated_scope"]
        parents = (*entries.get("inf_treo_grade", ()), *entries.get("mi_treo_grade", ()))
        parent = _unique(item for item in parents if (item["evidence"].get("sha256"), item["evidence"].get("page")) ==
                         (sha, expected["page"]) and normalize_table_label(item["scope"]) == expected["quote"]
                         and item["statement_date"] == review["statement_date"] and item["statement_id"] and item["material"])
        if not parent:
            continue
        temporal, timing = resource_group_temporal(edition, survey, qualified, cutoff)
        document = survey.document(sha) if temporal and temporal.status == "ELIGIBLE" else None
        if document is None:
            continue
        try:
            results = read_magnet_resource_summary(document, review)
        except (DocumentError, IndexError, ValueError):
            continue
        for value, classification, witnesses in results:
            _, low, high = reported_interval(value.text)
            proof = source_anchor(edition, page=value.physical_page, quote=value.text, locator=value.locator,
                                  published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                                  rule=_SUMMARY_RULE, dated_parent=parent["evidence"], **witnesses, **timing)
            meta = {key: parent[key] for key in ("scope", "statement_date", "statement_id", "material")}
            yield "magnet_reo", value.text, proof, {**meta, "basis": MREO_BASIS, "category": _SUMMARY_CLASSES[classification],
                "raw_value": value.text, "unit": "ppm", "raw_unit": "ppm", "native_precision": (format(low, "f"), format(high, "f"))}
