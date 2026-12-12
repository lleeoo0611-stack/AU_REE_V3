"""Rebind exact source positions for the extraction-only table role experiment."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import gzip
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import tarfile

from .documents import DocumentCache, DocumentError, pdf_parser_version
from .normalization import KNOWN_OXIDE_SPECIES
from .resource_table_binding import (
    candidate_header_role, candidate_header_unit, candidate_numeric_spans,
    is_numbered_table_caption, layout_line_spans, resource_heading_type,
)
from .sources import ContentStore

SCHEMA = "table-role-corpus-v1"
STAGES = {
    "S3": "7060bee87ee9e7a13a5094cd90c4152b4a20db798e85f2cf242f470f5dc94235",
    "S5": "208f59c6570f35e0e63e1378900d9bd872e492d8880eea844cbb6d5b7e820de0",
    "S6": "9f92ea8f427bc24e3fefc200c82289748e7c79a0ace8320ac3a3e8e4027b33cf",
}
FOCUS = {"ENGINEERING_TABLE_BINDING": 47, "ENGINEERING_OCR": 46}
_SPECIES = {value.casefold(): value for value in KNOWN_OXIDE_SPECIES}
_TOTAL = re.compile(r"^\s*(?:all\b|sub[ -]?total\b|totals?\d*\b|global\b|(?:[a-z ]+ )?combined\b)", re.I)
_CLASS = re.compile(r"^\s*(?:measured|indicated|inferred)(?:\s+resources?)?\b", re.I)
_ASSAY = re.compile(r"\b(?:significant\s+(?:drilling\s+)?(?:results|intercepts|intersections)|sample (?:results|assays)|assay results?|drill(?:ing)? intercepts?|analy[sz]ed samples|abundances[^.]{0,70}\bsamples|(?:intercept|intersection)s?\s+(?:with|reported|above))\b", re.I)
_CUTOFF = re.compile(r"\bcut[\s-]*off\b", re.I)
_CLASS_HEADER = re.compile(r"\b(?:jorc\s+)?(?:classification|category)\b", re.I)
_PROSE_LIST = re.compile(r"^\s*(?:[•·●▪◦]|(?:note|source|footnote)(?:\s+\d+)?\s*[:.])", re.I)
_OTHER_HEADER = re.compile(r"\b(?:density|azimuth|dip|depth|thickness|interval|easting|northing|hole\s*(?:id|number)|sample\s*(?:id|number))\b", re.I)
_LOCATOR = re.compile(r"^PDF page (\d+), line (\d+), columns (\d+)-(\d+)")
_WORD = re.compile(r"[a-z0-9]+", re.I)
_NUMBER = re.compile(r"(?<![A-Za-z])\d+(?:[.,]\d+)*(?![A-Za-z])")
_RESERVED_ISSUERS = {"", "asx", "london stock exchange", "australian securities exchange", "globenewswire", "investorhub"}


def _hash(data):
    return sha256(data).hexdigest()


def _json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _checked(path, pin):
    data = path.read_bytes()
    if _hash(data) != pin:
        raise ValueError(f"Fingerprint mismatch: {path.name}")
    return data


def _csv_rows(data):
    return list(csv.DictReader(StringIO(data.decode("utf-8-sig"))))


def _fold(text):
    return " ".join(str(text).split())


def _issuer(text):
    tokens = _WORD.findall((text or "").casefold())
    suffix = {"ltd", "limited", "plc", "pty", "nl", "inc", "corp", "corporation"}
    while tokens and tokens[-1] in suffix:
        tokens.pop()
    name = " ".join(tokens)
    return "" if name in _RESERVED_ISSUERS else name


def _masked(text):
    return _NUMBER.sub("#", _fold(text)).casefold()


def _column_label(variable):
    return {"ore_mt": "TONNAGE", "grade": "GRADE", "contained_treo_kt": "CONTENT"}.get(
        variable, "GRADE" if variable.endswith("_ppm") else None,
    )


def _species(variable):
    return "TREO" if variable == "grade" else _SPECIES.get(variable.removesuffix("_ppm").casefold())


def _header_row(literal):
    terms = re.findall(r"\b(?:class(?:ification)?|category|tonnes?|grade|contained|treo|ppm)\b", literal, re.I)
    return (len(terms) >= 2 and not _PROSE_LIST.match(literal)
            and not re.search(r"\d+[.,]\d+|^\s*\d+", literal))


def _resource_aggregate(text):
    return bool(_TOTAL.match(text) and not _CLASS.match(text))


def _physical_row_role(literal, caption, *, frozen_resource=False, strata=()):
    if _PROSE_LIST.match(literal):
        return "OTHER"
    if _header_row(literal):
        return "HEADER"
    kind = resource_heading_type(caption)
    if kind == "ORE_RESERVE" or "ore_reserve" in strata:
        return "RESERVE"
    if _ASSAY.search(caption) or set(strata) & {"assay_not_resource", "exploration_intersection"}:
        return "ASSAY"
    if kind == "EXPLORATION_TARGET":
        return "OTHER"
    if frozen_resource or kind == "MINERAL_RESOURCE":
        return "TOTAL" if _resource_aggregate(literal) else "RESOURCE"
    return "OTHER"


def _row_rule(context):
    if len(candidate_numeric_spans(context.literal, context.page, context.line)) < 2:
        return "HEADER" if _header_row(context.literal) else "OTHER"
    return _physical_row_role(context.literal, context.caption)


def _column_rule(header):
    if _CUTOFF.search(header):
        return "CUTOFF", None, None
    if _CLASS_HEADER.search(header):
        return "CLASSIFICATION", None, None
    unit = candidate_header_unit(header)
    recognized = candidate_header_role(header, unit) if unit else None
    if recognized:
        role, species = recognized
        return _column_label(role) or "OTHER", unit, species
    return "OTHER", None, None


def _local(lines, line):
    neighbors = [item for item in (*lines[max(0, line - 3):line - 1], *lines[line:line + 2]) if item.strip()]
    return [_fold(item) for item in neighbors[:4]]


def _geometry(lines, page, line, start, end):
    row = lines[line - 1]
    width = max(1, max(map(len, lines), default=1))
    positions = candidate_numeric_spans(row, page, line)
    near = [candidate_numeric_spans(lines[index - 1], page, index)
            for index in range(max(1, line - 2), min(len(lines), line + 2) + 1) if index != line]
    aligned = sum(any(item.start_column <= end + 2 and item.end_column >= start - 2 for item in spans) for spans in near)
    return {"line_fraction": line / len(lines), "x_start": start / width, "x_end": end / width,
            "width_fraction": (end - start + 1) / width, "numeric_count": len(positions),
            "adjacent_numeric_count": sum(map(len, near)), "aligned_count": aligned}


@dataclass(frozen=True, slots=True)
class RowContext:
    page: int
    line: int
    lines: tuple[str, ...]
    caption: str
    headers: tuple[tuple[int, str], ...]

    @property
    def literal(self):
        return self.lines[self.line - 1]

    def nearby_header(self, start, end):
        relevant = []
        for n, raw in self.headers:
            for span in layout_line_spans(raw, self.page, n):
                if span.start_column <= end + 2 and span.end_column >= start - 2:
                    relevant.append((n, span.text))
        return _fold(" ".join(value for _, value in relevant)), relevant


def _record(task, label, origin, group, context, start=None, end=None, header=None, detail=None):
    digest, project, issuer, family = group
    row = context.literal
    point = start if start is not None else len(row) - len(row.lstrip()) + 1
    last = end if end is not None else len(row.rstrip())
    printed, header_anchors = context.nearby_header(point, last)
    header = printed if header is None else header
    lex, unit, species = (_column_rule(header) if task == "COLUMN" else
                          (_row_rule(context), None, None))
    literal = _fold(row[point - 1:last] if task == "COLUMN" else row)
    location = f"PDF page {context.page}, line {context.line}, columns {point}-{last}"
    identity = _hash(_json_bytes((task, digest, context.page, context.line, point, last)))
    return {"instance_id": identity, "task": task, "role": label, "source_sha256": digest,
            "project_id": project, "physical_page": context.page, "issuer": issuer, "family": family,
            "geometry": _geometry(context.lines, context.page, context.line, point, last),
            "header": header, "caption": _fold(context.caption), "literal": literal,
            "adjacent_rows": _local(context.lines, context.line), "lexical_baseline": lex,
            "provenance": {"origin": origin, "source_locator": location, "header_anchors": header_anchors,
                           "lexical_grade_unit": unit, "lexical_grade_species": species, **(detail or {})}}


def _registered_editions(manifest):
    result = defaultdict(list)
    for item in manifest["editions"]:
        if item["kind"] == "pdf" and item["integrity"] == "EXACT_SHA" and item["temporal_decision"]["status"] == "ELIGIBLE":
            result[item["sha256"]].append(item)
    return result


class Originals:
    def __init__(self, store, manifest, developer):
        self.store = store
        self.editions = _registered_editions(manifest)
        self.developer = developer
        self.cache = DocumentCache()
        self.documents = {}
        self.excluded = Counter()

    def reader(self, source, project):
        if not any(project in entry["project_ids"] for entry in self.editions.get(source, ())):
            self.excluded["NO_ELIGIBLE_SCOPED_EDITION"] += 1
            return None
        if source not in self.documents:
            try:
                self.documents[source] = self.cache.pdf(self.store.read(source), source)
            except (DocumentError, FileNotFoundError):
                self.documents[source] = None
                self.excluded["ORIGINAL_UNREADABLE"] += 1
        return self.documents[source]

    def group(self, source, project, document, *, pinned_issuer=None, pinned_family=None):
        exact = {_issuer(e.get("publisher")) for e in self.editions[source]} - {""}
        reported = _issuer(self.developer.get(project))
        first_pages = " ".join(_WORD.findall(" ".join(document.pages[:2]).casefold()))
        if reported and f" {reported} " in f" {first_pages} ":
            exact.add(reported)
        issuer = _issuer(pinned_issuer) or (min(exact, key=lambda name: (len(name), name)) if exact else "")
        if issuer:
            family = pinned_family or f"{issuer}/{project}"
        else:
            family = ""
        return source, project, issuer, family


def _find_caption(lines, line, reported):
    wanted = _fold(reported).casefold().replace(" | ", ": ")
    matches = [index for index, raw in enumerate(lines, 1) if wanted and
               (_fold(raw).casefold() == wanted or wanted.startswith("table ") and
                re.match(rf"^{re.escape(wanted)}(?:\b|:)", _fold(raw).casefold()))]
    local = [index for index in matches if abs(index - line) <= 65]
    if local:
        return min(local, key=lambda index: (abs(index - line), index > line, index))
    if table_number := re.match(r"^(?:table|figure)\s+[a-z]?\d+(?:[.-]\d+)*\b", wanted):
        matches = [i for i, row in enumerate(lines, 1) if abs(i - line) <= 38 and
                   re.match(rf"^{re.escape(table_number[0])}\b", _fold(row), re.I)]
        if len(matches) == 1:
            return matches[0]
    return None


def _nearby_headers(lines, page, line, caption):
    start = caption + 1 if caption and caption < line else max(1, line - 12)
    return tuple((n, lines[n - 1]) for n in range(max(start, line - 15), line)
                 if lines[n - 1].strip() and 0 <= len(candidate_numeric_spans(lines[n - 1], page, n)) <= 1)


def _raw_arrays(row, variable, origin, *, default=None):
    extra = default or {}
    digest = row.get("source_sha256") or extra.get("source_sha256")
    page = row.get("physical_page")
    raw = row.get("raw_token") or row.get("raw_value")
    if not digest or not page or not raw or not variable:
        return None
    native = row.get("native_value_anchor") or {}
    return {"source_sha256": digest, "project_id": row.get("project_id") or extra["project_id"],
            "page": int(page), "variable": variable, "raw": raw, "unit": row.get("raw_unit"),
            "species": row.get("chemical_basis") or _species(variable),
            "row": row.get("source_row") or row.get("row") or "", "col": row.get("source_column") or row.get("column") or "",
            "table": row.get("source_table") or row.get("table") or "", "cutoff": extra.get("cutoff"),
            "locator": native.get("locator") or row.get("locator") or "", "origin": origin,
            "anchor_id": row.get("anchor_id"), "observation_id": row.get("observation_id"),
            "validation_id": row.get("validation_id"), "temporal_decision_id": row.get("temporal_decision_id")}


def _anchors(census, views):
    anchors = {}
    for row in census:
        if row["value_state"] == "PRESENT" and row["evidence_state"] == "FORMAL_DIRECT":
            variable = {"treo_grade_pct": "grade"}.get(row["column_id"], row["column_id"])
            candidate = _raw_arrays(row, variable, "GOVERNED_CENSUS_DIRECT")
            if candidate:
                anchors[candidate["observation_id"]] = candidate
    for record in views["formal_derivations"]:
        assessment = record["assessment"]
        for item in assessment["inputs"]:
            candidate = _raw_arrays(item, item.get("variable"), "FORMULA_ORIGINAL_OPERAND", default=assessment)
            if candidate and candidate["anchor_id"]:
                anchors.setdefault(candidate["observation_id"], candidate)
    return tuple(anchors.values())


def _target_position(document, anchor):
    page = anchor["page"]
    lines = tuple(document.pages[page - 1].splitlines())
    if match := _LOCATOR.match(anchor["locator"]):
        located_page, line, start, end = map(int, match.groups())
        if located_page == page and document.locate(page, line=line, column=start, end_column=end).text == anchor["raw"]:
            return lines, line, start, end
        return None
    matches = []
    for line, text in enumerate(lines, 1):
        if anchor["row"] and re.match(rf"^\s*{re.escape(anchor['row'])}(?:\b|(?=\s))", text, re.I):
            caption = _find_caption(lines, line, anchor["table"])
            for span in candidate_numeric_spans(text, page, line):
                if caption and span.text == anchor["raw"]:
                    matches.append((line, span.start_column, span.end_column))
    if len(matches) == 1:
        return lines, *matches[0]
    return None


def _positive(document, anchor, group):
    page = anchor["page"]
    if page > len(document.pages) or not (position := _target_position(document, anchor)):
        return []
    lines, line, start, end = position
    role = _column_label(anchor["variable"])
    if not role or not anchor["table"] or not anchor["row"]:
        return []
    caption = _find_caption(lines, line, anchor["table"])
    if caption is None:
        return []
    context = RowContext(page, line, lines, lines[caption - 1], _nearby_headers(lines, page, line, caption))
    origin = anchor["origin"]
    proof = {key: anchor[key] for key in ("anchor_id", "observation_id", "validation_id", "temporal_decision_id")}
    proof.update(printed_row=anchor["row"], source_role=anchor["variable"],
                 grade_unit=anchor["unit"] if role == "GRADE" else None,
                 grade_species=anchor["species"] if role == "GRADE" else None)
    results = [_record("ROW", "TOTAL" if _resource_aggregate(anchor["row"]) else "RESOURCE", origin, group, context, detail=proof),
               _record("COLUMN", role, origin, group, context, start, end, detail=proof)]
    results.extend(_context_headers(group, context, "GOVERNED_TABLE_HEADER"))
    results.extend(_local_labels(group, context, "GOVERNED_TABLE_ADJACENT_COLUMN"))
    results.extend(_nearby_classified_rows(group, context))
    return results


def _probe_context(document, probe):
    page = probe["physical_page"]
    row, caption = probe["row"], probe["caption"]
    lines = tuple(document.pages[page - 1].splitlines())
    for item in [row, caption, *probe["headers"]]:
        if document.locate(page, line=item["line"]).text != item["positioned_text"]:
            raise ValueError("Frozen native holdout anchor no longer matches its original")
    return RowContext(page, row["line"], lines, caption["positioned_text"],
                      tuple((h["line"], h["positioned_text"]) for h in probe["headers"]))


def _holdout_records(originals, panels):
    results, reserved, stats = [], [], Counter()
    for stage, data in panels.items():
        for case in data["cases"]:
            digest, project = case["source_sha256"], case["project_id"]
            issuer, family = case["issuer"], case["report_family"]
            reserved.append((digest, project, _issuer(issuer), family))
            capture = case["capture_receipt_sha256"]
            linked = any(e["receipt_sha256"] == capture and e["edition_id"] == case["edition_id"] and project in e["project_ids"]
                         for e in originals.editions.get(digest, ()))
            if not linked:
                stats[f"{stage}_UNAVAILABLE_PROBES"] += len(case["probes"])
                continue
            receipt = json.loads(originals.store.read(capture))
            if receipt["sha256"] != digest or project not in receipt["project_ids"]:
                raise ValueError("Frozen holdout capture does not cover the original and Project")
            document = originals.reader(digest, project)
            if not document:
                stats[f"{stage}_UNAVAILABLE_PROBES"] += len(case["probes"])
                continue
            for probe in case["probes"]:
                context = _probe_context(document, probe)
                strata = probe.get("strata", ())
                role = _physical_row_role(context.literal, context.caption,
                                          frozen_resource=probe["target_resource_row"], strata=strata)
                detail = {"panel_sha256": STAGES[stage], "frozen_target_resource": probe["target_resource_row"],
                          "frozen_strata": strata, "frozen_family": family, "source_capture_sha256": capture}
                group = originals.group(digest, project, document, pinned_issuer=issuer, pinned_family=family)
                results.append(_record("ROW", role, stage, group, context, detail=detail))
                for field in probe["expected_fields"]:
                    start, end = field["start_column"], field["end_column"]
                    token = document.locate(context.page, line=context.line, column=start, end_column=end).text
                    if token != field["literal"]:
                        raise ValueError("Frozen typed operand differs from original")
                    variable = field["variable"]
                    species = _species(variable)
                    results.append(_record("COLUMN", _column_label(variable), stage, group, context, start, end,
                                           detail={**detail, "grade_unit": field["unit"] if species else None, "grade_species": species}))
                results.extend(_context_headers(group, context, stage, frozen=True, detail=detail))
                stats[f"{stage}_CHECKED_PROBES"] += 1
    return results, reserved, stats


def _explicit_caption(raw):
    if is_numbered_table_caption(raw):
        return True
    return len(_fold(raw)) <= 115 and bool(re.match(r"^\s*(?:ore reserves?|mineral resources?|exploration targets?)\b", raw, re.I))


def _native_contexts(document, page, *, min_numbers=2):
    lines = tuple(document.pages[page - 1].splitlines())
    active = None
    for line, raw in enumerate(lines, 1):
        if _explicit_caption(raw):
            active = line
            continue
        if len(candidate_numeric_spans(raw, page, line)) < min_numbers:
            continue
        caption = active if active and line - active <= 44 else None
        yield RowContext(page, line, lines, lines[caption - 1] if caption else "", _nearby_headers(lines, page, line, caption))


def _negative_contexts(document):
    selected = defaultdict(list)
    for page in range(1, len(document.pages) + 1):
        if not re.search(r"\b(?:reserves?|intersections?|intercepts?|assay|samples?|target)\b", document.pages[page - 1], re.I):
            continue
        for context in _native_contexts(document, page):
            if not context.caption:
                continue
            role = _physical_row_role(context.literal, context.caption)
            if role == "OTHER" and resource_heading_type(context.caption) != "EXPLORATION_TARGET":
                continue
            if role in {"OTHER", "ASSAY", "RESERVE"}:
                selected[role].append(context)
    for role, contexts in sorted(selected.items()):
        exact = sorted(contexts, key=lambda value: _hash(_json_bytes((document.source_sha256, value.page, value.line))))
        yield from ((role, entry) for entry in exact[:12])


def _context_headers(group, context, origin, *, frozen=False, detail=None):
    for line, literal in context.headers:
        if frozen or _header_row(literal):
            local = RowContext(context.page, line, context.lines, context.caption, ())
            yield _record("ROW", "HEADER", origin, group, local, detail=detail)


def _nearby_classified_rows(group, context):
    for line in range(max(1, context.line - 4), min(len(context.lines), context.line + 4) + 1):
        literal = context.lines[line - 1]
        if line == context.line or not _CLASS.match(literal) or len(candidate_numeric_spans(literal, context.page, line)) < 2:
            continue
        segment = context.lines[min(line, context.line) - 1:max(line, context.line)]
        if any(_explicit_caption(raw) for raw in segment):
            continue
        local = RowContext(context.page, line, context.lines, context.caption, context.headers)
        yield _record("ROW", "RESOURCE", "GOVERNED_TABLE_CLASSIFIED_NEIGHBOR", group, local)
        yield from _local_labels(group, local, "GOVERNED_TABLE_ADJACENT_COLUMN")


def _local_labels(group, context, provenance):
    for item in layout_line_spans(context.literal, context.page, context.line):
        header, evidence = context.nearby_header(item.start_column, item.end_column)
        if not evidence:
            continue
        if _CUTOFF.search(header) and candidate_header_unit(header):
            role = "CUTOFF" if candidate_numeric_spans(item.text, context.page, context.line) else None
        elif _CLASS_HEADER.search(header) and _CLASS.match(item.text):
            role = "CLASSIFICATION"
        elif _OTHER_HEADER.search(header) and not candidate_header_role(header, candidate_header_unit(header) or ""):
            role = "OTHER"
        else:
            role = None
        if role:
            yield _record("COLUMN", role, provenance, group, context, item.start_column, item.end_column)


def _classified_formula_labels(originals, views):
    reviews = {}
    for row in views["formal_derivations"]:
        context = row["assessment"].get("formula_context", {})
        if proof := context.get("classified_oxide_category_readings"):
            entry = reviews.setdefault((row["project_id"], proof["review_sha256"]), (proof, set()))
            entry[1].update(context.get("included_members", ()))
    for (project, digest), (proof, members) in sorted(reviews.items()):
        source, page = proof["source_sha256"], proof["physical_page"]
        document = originals.reader(source, project)
        if not document:
            continue
        lines = tuple(document.pages[page - 1].splitlines())
        headers = tuple((proof[key]["line"], lines[proof[key]["line"] - 1]) for key in ("header", "units"))
        for key, (_, literal) in zip(("header", "units"), headers, strict=True):
            if _fold(literal) != proof[key]["quote"]:
                raise ValueError("Approved multi-row formula original header changed")
        group = originals.group(source, project, document)
        names = proof["header"]["quote"].split()
        for physical in proof["rows"]:
            line = physical["line"]
            if _fold(lines[line - 1]) != physical["quote"]:
                raise ValueError("Approved multi-row formula original operands changed")
            context = RowContext(page, line, lines, proof["table"], headers)
            detail = {"review_sha256": digest, "printed_row": physical["category_heading"],
                      "source_capture_sha256": proof["source_capture_sha256"]}
            yield _record("ROW", "RESOURCE", "FORMULA_CLASSIFIED_ORIGINAL", group, context, detail=detail)
            yield from _context_headers(group, context, "FORMULA_ORIGINAL_HEADER", detail=detail)
            spans = tuple(re.finditer(r"\S+", context.literal))
            if [span[0] for span in spans] != physical["tokens"] or len(spans) != len(names):
                continue
            for index, (span, name) in enumerate(zip(spans, names, strict=True)):
                role = {0: "CUTOFF", 1: "TONNAGE", 2: "GRADE"}.get(index, "GRADE" if name in members else None)
                species = name if role == "GRADE" else None
                if role:
                    yield _record("COLUMN", role, "FORMULA_CLASSIFIED_ORIGINAL", group, context,
                                  span.start() + 1, span.end(), detail={**detail, "grade_species": species,
                                  "grade_unit": proof["grade_unit"] if species else None})


def _group_key(row):
    return row["source_sha256"], row["project_id"], row["issuer"], row["family"]


def _duplicate(row):
    return row["task"], _masked(row["caption"]), _masked(row["header"]), _masked(row["literal"])


def restricted_training(rows, held, reserved):
    """Remove entire scoped editions, publishers and duplicate input text from training."""
    group_values = list(zip(*reserved, strict=True))
    held_axes = [set(values) - {""} for values in group_values]
    held_text = {_duplicate(row) for row in held}
    training, excluded = [], Counter()
    for row in rows:
        axes = _group_key(row)
        if not axes[2] or not axes[3]:
            excluded["UNBOUND_ISSUER_OR_FAMILY"] += 1
        elif any(value in domain for value, domain in zip(axes, held_axes, strict=True)):
            excluded["FROZEN_HOLDOUT_GROUP_OVERLAP"] += 1
        elif _duplicate(row) in held_text:
            excluded["FROZEN_HOLDOUT_TEXT_OVERLAP"] += 1
        else:
            training.append(row)
    return training, excluded


def _diagnostic_negatives(originals, diagnostics, reserved):
    """Use an old rejection only to locate candidate originals; independently prove the row role."""
    addresses = defaultdict(set)
    unavailable = {(source, project) for source, project, _, _ in reserved}
    for row in diagnostics:
        if row["result"] != "REJECTED_BY_RULE":
            continue
        for item in json.loads(row["readback"]):
            source, page = item["source_sha256"], item.get("physical_page")
            pair = source, row["project_id"]
            if item["status"] == "PASS" and page and pair not in unavailable:
                addresses[pair].add(page)
    for source, project in sorted(addresses):
        document = originals.reader(source, project)
        if not document:
            continue
        group = originals.group(source, project, document)
        for role, context in _negative_contexts(document):
            yield _record("ROW", role, "DIAGNOSTIC_ORIGINAL_REBIND", group, context)
            yield from _local_labels(group, context, "DIAGNOSTIC_ORIGINAL_HEADER")


def _labeled(originals, census, views, panels, diagnostics):
    held, reserved, stats = _holdout_records(originals, panels)
    train, sources = [], {}
    for anchor in _anchors(census, views):
        digest, project = anchor["source_sha256"], anchor["project_id"]
        document = originals.reader(digest, project)
        if not document:
            stats["GOVERNED_ANCHOR_UNAVAILABLE"] += 1
            continue
        group = originals.group(digest, project, document)
        positive = _positive(document, anchor, group)
        if positive:
            train.extend(positive)
            sources[(digest, project)] = group
            stats["GOVERNED_ANCHOR_REBOUND"] += 1
        else:
            stats["GOVERNED_ANCHOR_UNBOUND"] += 1
    train.extend(_classified_formula_labels(originals, views))
    for (digest, project), group in sorted(sources.items()):
        for role, context in _negative_contexts(originals.reader(digest, project)):
            train.append(_record("ROW", role, "EXPLICIT_ORIGINAL_EXCLUSION", group, context))
            train.extend(_local_labels(group, context, "EXPLICIT_ORIGINAL_HEADER"))
    negative_rebinds = list(_diagnostic_negatives(originals, diagnostics, reserved))
    train.extend(negative_rebinds)
    stats["DIAGNOSTIC_EXPLICIT_POSITION_LABELS"] = len(negative_rebinds)
    train, excluded = restricted_training(train, held, reserved)
    stats.update(excluded)
    return _partition(train, "TRAIN"), _partition(held, "HOLDOUT"), stats, reserved


def _partition(records, name):
    result = {}
    for item in records:
        key = item["instance_id"]
        if key in result and result[key]["role"] != item["role"]:
            raise ValueError("Original location has contradictory automatic labels")
        if key not in result:
            result[key] = {**item, "partition": name}
    return sorted(result.values(), key=lambda row: row["instance_id"])


def _probe_pages(row):
    native = json.loads(row["readback"])
    nearby = json.loads(row["replay_cause_evidence"])["placements"]
    return sorted({(item["source_sha256"], item["physical_page"]) for item in (*native, *nearby)
                   if item.get("physical_page")})


def _focus_output(row, candidates, unavailable, current):
    project, column = row["project_id"], row["column_id"]
    location = json.loads(row["replay_cause_evidence"])["placements"]
    crops = {(item["source_sha256"], item["physical_page"], tuple(item["clip"])) for item in location
             if item["position_status"] in {"RASTER_BOUND_POSITION", "RASTER_TABLE_POSITION"} and item.get("clip")}
    return {"cell_id": f"{project}:{column}", "project_id": project, "column_id": column,
            "focus": row["replay_cause"], "replay_cause_support": row["replay_cause_support"],
            "original_positions": _probe_pages(row), "ineligible_or_unavailable_positions": unavailable,
            "raster_regions": sorted(crops), "candidates": candidates,
            "baseline": {"first_open_gate": row["first_open_gate"], "blocking_reason": row["blocking_reason"],
                         "v3_state": current.get("value_state", row["v3_state_r83"]),
                         "v3_reason": current.get("reason", row["v3_reason_r83"]),
                         "r85_scope_id": current.get("scope_id"), "r85_source_sha256": current.get("source_sha256")}}


def _native_focus(records, project, digest, page, originals):
    key = digest, project, page
    if key in records:
        return records[key]
    document = originals.reader(digest, project)
    if not document or page > len(document.pages):
        records[key] = None
        return None
    group = originals.group(digest, project, document)
    contexts = sorted(_native_contexts(document, page), key=lambda row: (
        _physical_row_role(row.literal, row.caption) not in {"RESOURCE", "TOTAL"},
        not bool(row.caption), not _resource_aggregate(row.literal), row.line,
    ))
    candidates = []
    for context in contexts:
        candidates.append(_record("ROW", None, "FOCUS_NATIVE_SOURCE", group, context))
        spans = candidate_numeric_spans(context.literal, page, context.line)
        for span in spans:
            candidates.append(_record("COLUMN", None, "FOCUS_NATIVE_SOURCE", group, context,
                                      span.start_column, span.end_column))
    records[key] = candidates
    return candidates


def focus_candidates(rows, originals, current):
    records, output = {}, []
    selected = [row for row in rows if row["replay_cause"] in FOCUS]
    if Counter(row["replay_cause"] for row in selected) != FOCUS:
        raise ValueError("Affected engineering scope differs from the frozen R85 cells")
    for row in selected:
        candidates, unavailable = [], []
        for digest, page in _probe_pages(row):
            found = _native_focus(records, row["project_id"], digest, page, originals)
            if found is None:
                unavailable.append((digest, page))
            else:
                candidates.extend(found)
        output.append(_focus_output(row, candidates, unavailable, current[row["project_id"], row["column_id"]]))
    return output


def _downstream_groups(rows, originals):
    pairs = sorted({(source, row["project_id"]) for row in rows for source, _ in row["original_positions"]})
    return [originals.group(sha, project, document) if (document := originals.reader(sha, project))
            else (sha, project, "", "") for sha, project in pairs]


def _supplement_member(path, digest):
    with tarfile.open(path) as archive:
        info = archive.getmember(digest)
        if not info.isfile() or info.name != digest:
            raise ValueError("Candidate supplementary archive object is not a regular exact member")
        original = archive.extractfile(info).read()
    if _hash(original) != digest:
        raise ValueError("Candidate supplementary archive object fingerprint differs")
    return json.loads(original)


def _archive_output(path, data, store):
    payload = b"".join(_json_bytes(item) for item in data)
    path.write_bytes(payload)
    return {"sha256": store.put(payload), "records": len(data)}


def build_corpus(args):
    release = json.loads(_checked(args.release, args.release_sha256))
    digests = release["output_hashes"]
    census = _csv_rows(_checked(args.census, digests["census/cell_status.csv"]))
    views = _supplement_member(args.supplement, digests["census/census_receipt.json"])["science_views"]
    store = ContentStore(args.source_cas)
    output_store = ContentStore(args.corpus_cas)
    source_manifest = json.loads(store.read(release["source_manifest_hash"]))
    registry = json.loads(_checked(args.registry, release["project_registry_hash"]))
    originals = Originals(store, source_manifest, {r["project_id"]: r["developer"] for r in registry["projects"]})
    panels = {stage: json.loads(_checked(path, STAGES[stage])) for stage, path in zip(STAGES, args.panels, strict=True)}
    focus = _csv_rows(gzip.decompress(_checked(args.focus, args.focus_sha256)))
    train, held, counts, reserved = _labeled(originals, census, views, panels, focus)
    census_by_key = {(r["project_id"], r["column_id"]): r for r in census}
    downstream = focus_candidates(focus, originals, census_by_key)
    downstream_groups = _downstream_groups(downstream, originals)
    train, downstream_excluded = restricted_training(train, (), downstream_groups)
    counts["DOWNSTREAM_GROUP_OVERLAP"] = downstream_excluded["FROZEN_HOLDOUT_GROUP_OVERLAP"]
    args.out.mkdir(parents=True, exist_ok=True)
    counts["GOVERNED_GRID_PRESENT"] = sum(r["value_state"] == "PRESENT" for r in census)
    counts["GOVERNED_SCIENTIFIC_GRID_PRESENT"] = sum(r["evidence_state"] in {"FORMAL_DIRECT", "FORMAL_DERIVED"} for r in census)
    products = {
        "labeled_instances.jsonl": _archive_output(args.out / "labeled_instances.jsonl", train + held, output_store),
        "downstream_instances.jsonl": _archive_output(args.out / "downstream_instances.jsonl", downstream, output_store),
    }
    report = {"schema": SCHEMA, "source_manifest_sha256": release["source_manifest_hash"],
              "reference_release_sha256": args.release_sha256, "reference_census_sha256": digests["census/cell_status.csv"],
              "focus_sha256": args.focus_sha256, "frozen_holdout_sha256": STAGES, "parser_version": pdf_parser_version(),
              "products": products, "label_status_counts": counts, "original_access_counts": originals.excluded,
              "source_editions_decoded": len(originals.documents), "reserved_group_count": len(reserved),
              "class_counts": {part: {task: Counter(row["role"] for row in rows if row["task"] == task)
                                      for task in ("ROW", "COLUMN")} for part, rows in (("TRAIN", train), ("HOLDOUT", held))},
              "group_counts": {part: [len({key[i] for key in map(_group_key, rows)}) for i in range(4)]
                               for part, rows in (("TRAIN", train), ("HOLDOUT", held))},
              "focus_cells": dict(Counter(item["focus"] for item in downstream)),
              "focus_native_candidates": sum(bool(row["candidates"]) for row in downstream),
              "focus_native_proposals": sum(len(row["candidates"]) for row in downstream),
              "focus_group_overlap": [len({g[index] for g in map(_group_key, train)} & {g[index] for g in downstream_groups})
                                      for index in range(4)],
              "holdout_group_overlap": [len({g[index] for g in map(_group_key, train)} & {g[index] for g in reserved})
                                        for index in range(4)],
              "focus_raster_regions": len({tuple((digest, page, tuple(bbox))) for row in downstream
                                          for digest, page, bbox in row["raster_regions"]}),
              "label_bias": "Verified original positions favor layouts already interpreted by V3; exact held labels have sparse class coverage."}
    payload = _json_bytes(report)
    (args.out / "manifest.json").write_bytes(payload)
    return {"manifest_sha256": output_store.put(payload), **report}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("release", "census", "source-cas", "corpus-cas", "supplement", "focus", "registry", "out"):
        cli.add_argument(f"--{flag}", required=True, type=Path)
    cli.add_argument("--panels", required=True, nargs=3, type=Path, metavar=("STAGE3", "STAGE5", "STAGE6"))
    cli.add_argument("--release-sha256", required=True)
    cli.add_argument("--focus-sha256", required=True)
    print(json.dumps(build_corpus(cli.parse_args()), ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()


def shadow_column(group, page, text, variable, target, markers):
    """Create a training-only positional label. Never pass the historical value into the feature map."""
    from decimal import Decimal, InvalidOperation

    label = _column_label(variable)
    if not label or not markers:
        return None
    lines = tuple(text.splitlines())
    if not all(_fold(marker) in _fold(text) for marker in markers):
        return None
    numbers = {m for m in map(str, markers) if re.fullmatch(r"[0-9,.]+", m)}
    hits = []
    for n, line in enumerate(lines, 1):
        spans = candidate_numeric_spans(line, page, n)
        supported = numbers.intersection(span.text for span in spans)
        if len(spans) < 2 or (len(supported)<2 and not all(_fold(marker) in _fold(line) for marker in markers)):
            continue
        for span in spans:
            token = line[span.start_column - 1:span.end_column]
            try:
                if Decimal(token.replace(",", "")) == Decimal(str(target)):
                    hits.append((n, span))
            except InvalidOperation:
                continue
    if len(hits) != 1:
        return None
    n, span = hits[0]
    context = RowContext(page, n, lines, "", _nearby_headers(lines, page, n, None))
    return _record("COLUMN", label, "ALIGNED_TRAINING_HINT", group, context, span.start_column,
                   span.end_column) | {"partition": "TRAIN"}
