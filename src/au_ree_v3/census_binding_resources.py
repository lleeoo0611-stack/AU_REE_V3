"""Rebind original resource panels through the governed oxide and OCR readers."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from hashlib import sha256
import re
from subprocess import SubprocessError

from .census_display_evidence import display_temporal
from .census_display_oxide_geometry import coordinate_oxide_facts
from .census_evidence_locations import resource_attempts_from_text
from .cerium_reconciliation import verify_cerium_component
from .documents import DocumentError, OCRConfig, ocr_engine_version, run_tesseract
from .normalization import reported_interval
from .pdf_parse_cache import PDFViewKey, parser_source_fingerprint
from .researcher_resource_rules import INFERRED_ONLY, publication_bound
from .table_geometry import open_table_geometry, same_word_lane
from .resource_measurements import ResourceCell
from .resource_table_binding import layout_line_spans

MI_FIELDS = frozenset({"mi_ore_mt", "mi_treo_grade", "mi_treo_kt"})
INF_FIELDS = ("inf_ore_mt", "inf_treo_grade", "inf_treo_kt")
_INFERRED = re.compile(r"\bInferred\b", re.I)
_OTHER_CATEGORY = re.compile(r"\b(?:Measured|Indicated)\b", re.I)
_INFERRED_ESTIMATE = re.compile(r"\bInferred\s+(?:Mineral Resource(?:\s+Estimate)?|MRE)\b", re.I)
_TABLE_CAPTION = re.compile(r"^\s*Table\s+[A-Z]?\d+(?:[.-]\d+)?\b", re.I)
_PAGE_LINE = re.compile(r"\bline (\d+)\b")
_OXIDE_PAGE = re.compile(r"\b(?:TREO|MREO|NdPr|oxide|JORC|Mineral Resource|tenements?|easting|northing|MGA Zone|latitude|longitude)\b", re.I)
_SPECIATION = re.compile(r"\b(?:Ce2O3|CeO2|Dy2O3|Nd2O3|Pr6O11|Y2O3|TREO)\b", re.I)
_GRADE_GROUPS = {"ndpr": ("Nd2O3", "Pr6O11"), "hree_dytb": ("Dy2O3", "Tb4O7")}
OXIDE_GROUPS = {**_GRADE_GROUPS, "magnet_reo": _GRADE_GROUPS["ndpr"] + _GRADE_GROUPS["hree_dytb"]}
_COMPOSITION_FORMULA = "census-paired-oxide-grade-sum-v1"
_SCOPE_ROW = re.compile(r"^\s*(?P<domain>All|Total)\s+(?P<category>Inferred|Indicated|Measured)\s+", re.I)
_DATED_SCOPE = re.compile(r"^(?P<title>.*\bMineral Resources?)\s*(?P<day>\d{1,2}/\d{1,2}/\d{4})?$", re.I)
_MREO_NDPR_SHARE = re.compile(
    r"\bMREO\s*(?:\([^)]{1,100}\))?\s+(?:is|contains|comprises)\s+(?:[~≈]\s*|approximately\s+)?"
    r"(?P<share>\d{1,3}(?:\.\d+)?)\s*%\s*NdPr\b", re.I,
)
_JORC_ESTIMATION_SECTION = re.compile(r"^\s*Section\s+3\s+Estimation and Reporting of Mineral Resources\b", re.I)
_JORC_NEXT_SECTION = re.compile(r"^\s*Section\s+[1-9]\d*\s", re.I)
_BLOCK_ROW = re.compile(r"^\s*Block\s+(\d+)\s{2,}", re.I)
_BLOCK_LIST = re.compile(r"\bBlocks\s+(\d+(?:\s*(?:,|and|&)\s*\d+)+)", re.I)
_DRY_IN_SITU = re.compile(r"\btonnages and grades were estimated on a dry in[ -]situ basis\b", re.I)


def has_inferred_estimate_caption(project):
    return any(_INFERRED_ESTIMATE.search(item["evidence"].get("quote") or "")
               for item in project["cells"]["mre_scope"]["entries"])


def _inferred_estimate_caption(scopes, measurements, survey):
    selected = {item.get("statement_id") for item in measurements}
    if len(selected) != 1 or None in selected or "" in selected:
        return None
    attributed = [item["evidence"] for item in scopes if item.get("statement_id") in selected
                  and _INFERRED_ESTIMATE.search(item["evidence"].get("quote") or "")]
    if not attributed:
        return None
    for item in scopes:
        proof = item["evidence"]
        quote = proof.get("quote") or ""
        if not proof.get("page") or not _TABLE_CAPTION.match(quote) or not _INFERRED_ESTIMATE.search(quote):
            continue
        parent = next((p for p in attributed if p.get("page") and abs(proof["page"] - p["page"]) <= 1
                       and survey.witness(p["sha256"], p["page"], p["quote"])), None)
        if parent is None:
            continue
        location = _PAGE_LINE.search(proof.get("locator") or "")
        if not location or not (document := survey.document(proof["sha256"])):
            continue
        lines = document.pages[proof["page"] - 1].splitlines()
        start = int(location[1]) - 1
        region = []
        for line in lines[start:]:
            if region and _TABLE_CAPTION.match(line):
                break
            region.append(line.strip())
        if region and not _OTHER_CATEGORY.search(" ".join(region)):
            yield {**proof, "linked_selection": {**{k: parent.get(k) for k in ("sha256", "page", "locator", "quote")},
                                                 "statement_id": next(iter(selected))}}


def inferred_proof(project, survey):
    """Require an already adopted, same-edition inferred estimate and positive class wording."""
    cells = project["cells"]
    if any(cells[field]["entries"] for field in MI_FIELDS):
        return None
    scopes = cells["mre_scope"]["entries"]
    measurements = [p for field in INF_FIELDS for p in cells[field]["entries"]]
    if not scopes or not measurements or any(p["category"] != "INFERRED_ONLY" for p in measurements):
        return None
    original = {item["evidence"].get("sha256") for item in scopes + measurements}
    if len(original) != 1:
        return None
    if any(_OTHER_CATEGORY.search(item["evidence"].get("quote") or "") for item in scopes):
        return None
    samples = [p["evidence"] for p in scopes if p["category"] == "INFERRED_ONLY"
               and _INFERRED.search(p["evidence"].get("quote") or "")]
    if not samples:
        samples = list(_inferred_estimate_caption(scopes, measurements, survey))
    if not samples:
        review = project.get("inferred_class_review") or {}
        identities = {p.get("statement_id") for p in scopes + measurements}
        if (review.get("class") != "INFERRED_ONLY" or review.get("sha256") not in original
                or not review.get("statement_id") or identities != {review["statement_id"]}
                or not _INFERRED.search(review.get("quote", "")) or _OTHER_CATEGORY.search(review.get("quote", ""))):
            return None
        samples = [review]
    for proof in samples:
        if proof["page"] and survey.witness(proof["sha256"], proof["page"], proof["quote"]):
            return {k: proof[k] for k in (
                "sha256", "page", "locator", "quote", "published_at", "url", "linked_selection"
            ) if k in proof} | {
                "rule_id": INFERRED_ONLY, "decision_detail": "INFERRED_ONLY_MRE", "classification": "INFERRED_ONLY",
            }
    return None


def oxide_crosscheck(panel, reported_grade):
    """Retain printed species: check a complete 15-oxide panel against rounded TREO."""
    if len(panel) != 15 or any(fields["raw_unit"].lower() != "ppm" for _, _, fields in panel):
        return {"status": "BLOCKED", "basis": "COMPLETE_SAME_SCOPE_OXIDE_PANEL"}
    sums = tuple(sum((reported_interval(fields["raw_value"])[ndx] for _, _, fields in panel), Decimal(0))
                 for ndx in range(3))
    _, low, high = reported_interval(reported_grade)
    result = "PASS" if max(sums[1], low) <= min(sums[2], high) else "FAIL"
    return {"status": result, "method": "PRINTED_PRECISION_SUM_VS_TREO", "sum_ppm": str(sums[0]),
            "oxide_interval_ppm": [str(sums[1]), str(sums[2])], "treo_interval_ppm": [str(low), str(high)]}


def oxide_panels(registry, edition, survey, temporal, oxide_fields):
    """Collect complete physical panels from the production PDF layout reader."""
    result = defaultdict(dict)
    for field, value, proof, fields in coordinate_oxide_facts(registry, edition, survey, temporal, oxide_fields):
        key = (proof["sha256"], proof["page"], fields["scope"], fields["category"], fields["statement_id"])
        result[key][field] = (value, proof, fields)
    return result


def _table_context(document, page):
    return {" ".join(line.split()) for line in document.pages[page - 1].splitlines()[:9] if line.strip()}


def _shared_estimate_title(first, second):
    left = {m["title"]: m["day"] for text in sorted(first) if (m := _DATED_SCOPE.fullmatch(text))}
    right = {m["title"]: m["day"] for text in sorted(second) if (m := _DATED_SCOPE.fullmatch(text))}
    return sorted(title for title in left.keys() & right.keys()
                  if not (left[title] and right[title]) or left[title] == right[title])


def _panel_rows_match(grade, proof, cutoff):
    estimate = grade["evidence"]["quote"]
    panel = proof["quote"]
    left, right = (_SCOPE_ROW.match(text) for text in (estimate, panel))
    if not left or not right or left.groups() != right.groups():
        return False
    fields = panel[right.end():].split()
    if len(fields) < 2:
        return False
    try:
        return (Decimal(fields[0].replace(",", "")) == Decimal(cutoff["amount"].replace(",", ""))
                and Decimal(fields[1].replace(",", "")) == Decimal(grade["raw_value"].replace(",", "")))
    except InvalidOperation:
        return False


def _adjacent_oxide_cutoff(parts, grade, magnet):
    proofs = [proof for _, proof, _ in parts.values()]
    source = grade["evidence"]
    check = magnet["evidence"]
    cut = source.get("metadata", {})
    magnet_definition = check.get("metadata", {}).get("group_definition", {})
    proof = proofs[0]
    cutoff = proof.get("metadata", {}).get("cutoff") or {}
    if (grade["material"] != "WHOLE_ORE" or grade["statement_id"] != magnet["statement_id"]
            or magnet["material"] != grade["material"] or magnet["category"] != grade["category"]
            or set(magnet_definition.get("members", ())) != parts.keys() or not magnet_definition.get("quote")
            or any(x["raw_unit"].lower() != "ppm" for x in (grade, magnet))
            or source["sha256"] != check["sha256"] or source["page"] != check["page"]
            or source["quote"] != check["quote"] or not source["page"]
            or {p["sha256"] for p in proofs} != {source["sha256"]}
            or len({(p["page"], p["quote"]) for p in proofs}) != 1 or abs(proof["page"] - source["page"]) > 1
            or {fields["category"] for _, _, fields in parts.values()} != {grade["category"]}
            or {fields["raw_unit"].lower() for _, _, fields in parts.values()} != {"ppm"}
            or not all(key in cutoff for key in ("amount", "analyte", "unit"))
            or str(cut.get("cutoff_grade")) != cutoff["amount"] or cut.get("cutoff_analyte") != cutoff["analyte"]
            or cut.get("cutoff_unit") != cutoff["unit"] or not _panel_rows_match(grade, proof, cutoff)):
        return
    return cutoff


def paired_oxide_grade_sums(document, panel, grade, magnet, crosscheck):
    """Project two oxide sums when independently printed grade and magnet controls agree."""
    members = {s for group in _GRADE_GROUPS.values() for s in group}
    if crosscheck.get("status") != "PASS" or not all("el_" + s.lower() in panel for s in members):
        return
    parts = {s: panel["el_" + s.lower()] for s in sorted(members)}
    if not (cutoff := _adjacent_oxide_cutoff(parts, grade, magnet)):
        return
    source = grade["evidence"]
    check = magnet["evidence"]
    proof = next(iter(parts.values()))[1]
    first, second = (_table_context(document, location["page"]) for location in (source, proof))
    common = first & second
    material = sorted(line for line in common if re.search(r"\b(?:regolith|whole ore|in situ)\b", line, re.I))
    subject = _shared_estimate_title(first, second)
    if not material or not subject:
        return
    readings = {species: reported_interval(fields["raw_value"]) for species, (_, _, fields) in parts.items()}
    _, low, high = reported_interval(magnet["raw_value"])
    if (sum(v[1] for v in readings.values()) > high or sum(v[2] for v in readings.values()) < low):
        return
    for field, species in _GRADE_GROUPS.items():
        value, lo, hi = _grade_sum(readings, species)
        definition = {"formula_id": _COMPOSITION_FORMULA, "formula": " + ".join(species), "unit": "ppm",
                      "rounding_interval": [lo, hi], "cutoff": cutoff, "common_material_context": material,
                      "common_scope_context": subject, "selected_grade_source": source, "printed_magnet_source": check,
                      "crosscheck": crosscheck, "operands": [
                          {"species": s, "value": parts[s][0], "unit": "ppm", "evidence": parts[s][1]} for s in species
                      ]}
        result = {**parts[species[0]][1], "metadata": definition}
        scope = {key: grade[key] for key in ("scope", "statement_id", "statement_date", "material", "category")}
        yield field, value, result, {**scope, "basis": "+".join(species), "unit": "ppm",
                                     "raw_value": value, "raw_unit": "ppm", "badges": ["CALCULATED"]}


def _same_published_magnet_row(grade, magnet, ndpr, survey):
    values = (grade, magnet, ndpr)
    if any(not grade.get(field) or len({i.get(field) for i in values}) != 1
           for field in ("statement_id", "category", "material", "raw_unit")):
        return None
    if (grade["material"], grade["raw_unit"]) != ("WHOLE_ORE", "ppm"):
        return None
    native = [value["evidence"] for value in values]
    if any(not native[0].get(field) or len({i.get(field) for i in native}) != 1
           for field in ("sha256", "page", "quote")):
        return None
    proof = native[0]
    if any(not i["raw_value"] or not re.search(rf"(?<![.\d,]){re.escape(i['raw_value'])}(?![.\d,])", proof["quote"])
           for i in values):
        return None
    members = {member for group in _GRADE_GROUPS.values() for member in group}
    definition = magnet["evidence"]["metadata"].get("group_definition", {})
    ndpr_definition = ndpr["evidence"]["metadata"].get("group_definition", {})
    if (ndpr["basis"] != "+".join(_GRADE_GROUPS["ndpr"]) or set(definition.get("members", ())) != members
            or not definition.get("quote") or not ndpr_definition.get("quote") or not ndpr_definition.get("page")
            or not survey.witness(proof["sha256"], proof["page"], proof["quote"])
            or not survey.witness(proof["sha256"], proof["page"], definition["quote"])
            or not survey.witness(proof["sha256"], ndpr_definition["page"], ndpr_definition["quote"])):
        return None
    return proof


def published_magnet_residual(grade, magnet, ndpr, survey):
    """Verify a same-row MREO minus NdPr grade against the publisher's separate composition share."""
    proof = _same_published_magnet_row(grade, magnet, ndpr, survey)
    if not proof or not (document := survey.document(proof["sha256"])):
        return None
    page = " ".join(document.pages[proof["page"] - 1].split())
    shares = list(_MREO_NDPR_SHARE.finditer(page))
    if len(shares) != 1:
        return None
    first, low, high = reported_interval(magnet["raw_value"])
    second, nd_low, nd_high = reported_interval(ndpr["raw_value"])
    _, share_low, share_high = reported_interval(shares[0]["share"])
    if low <= nd_high or max(100 * nd_low / high, share_low) > min(100 * nd_high / low, share_high):
        return None
    midpoint, lower, upper = (format(v, "f") for v in (first - second, low - nd_high, high - nd_low))
    evidence = {**magnet["evidence"], "metadata": {
        "formula_id": "census-same-row-magnet-minus-ndpr-v1", "formula": "MREO_ppm - NdPr_ppm",
        "rounding_interval": [lower, upper], "unit": "ppm",
        "share_check": {"quote": shares[0][0], "page": proof["page"], "sha256": proof["sha256"],
                        "reported_percent_interval": [str(share_low), str(share_high)]},
        "operands": [{"species": i["basis"], "value": i["raw_value"], "unit": i["raw_unit"], "evidence": i["evidence"]}
                     for i in (magnet, ndpr)],
        "selected_resource_grade": grade["evidence"],
    }}
    scope = {key: grade[key] for key in ("scope", "statement_id", "statement_date", "material", "category")}
    return midpoint, evidence, {**scope, "basis": "+".join(_GRADE_GROUPS["hree_dytb"]), "unit": "ppm",
                                 "raw_value": midpoint, "raw_unit": "ppm", "badges": ["CALCULATED"]}


def _present_oxide_positions(magnet, members, survey):
    native = magnet["evidence"]
    document = survey.document(native["sha256"])
    expected = {*members, "MREO", "TREO"}
    for label, row in native.get("metadata", {}).get("row_reconciliation", {}).items():
        if set(row) != expected or row["MREO"]["value"]["locator"] != native["locator"] or document is None:
            continue
        if (row["MREO"]["unit"]["text"] != "%TREO" or row["MREO"]["literal"] != magnet["raw_value"]
                or any(row[field]["unit"]["text"] != "ppm" for field in members | {"TREO"})):
            continue
        if _witness_group_positions(document, native["page"], label, row):
            return row
    return {}


def _witness_group_positions(document, page, label, row):
    lines = document.pages[page - 1].splitlines()
    for field, member in row.items():
        for role in ("header", "value", "unit"):
            anchor = member[role]
            line = anchor["line"]
            if anchor["physical_page"] != page or not 1 <= line <= len(lines):
                return False
            if not any(span.to_dict() == anchor for span in layout_line_spans(lines[line - 1], page, line, disjoint=True)):
                return False
            if role == "value" and (anchor["text"] != member["literal"]
                                    or not lines[line - 1].lstrip().startswith(label + " ")):
                return False
        if member["header"]["text"].replace(" ", "") != field:
            return False
    return True


def _same_native_magnet_components(cells, magnet, species, survey):
    pieces = {name: cells["el_" + name.lower()]["entries"] for name in sorted(species)}
    if any(len(entries) != 1 for entries in pieces.values()):
        return {}
    values = {member: rows[0] for member, rows in pieces.items()}
    source = magnet["evidence"]
    shared = ("statement_id", "scope", "category", "raw_unit")
    if (not magnet["statement_id"] or any(row.get(k) != magnet.get(k) for row in values.values() for k in shared)
            or len({v["material"] for v in values.values()}) != 1 or magnet["raw_unit"] != "ppm"
            or any(row["basis"] != member or row["origin"] != "AS_REPORTED_RESOURCE" for member, row in values.items())):
        return {}
    key = (source["sha256"], source["page"], " ".join(source["quote"].split()))
    for item in values.values():
        e = item["evidence"]
        if (e["sha256"], e["page"], " ".join(e["quote"].split())) != key:
            return {}
    return values if survey.witness(*key) else {}


def _magnet_operand(species, position, native):
    proof = {name: native[name] for name in ("sha256", "page", "url", "published_at") if name in native}
    proof.update(locator=position["value"]["locator"], quote=position["literal"],
                 metadata={k: position[k] for k in ("header", "unit", "value")})
    return {"species": species, "value": position["literal"], "unit": "ppm", "evidence": proof}


def reported_ndpr_group(cells, magnet, survey):
    """Sum explicitly bound Nd and Pr oxide grades with a separate same-scope magnet control."""
    if (magnet.get("basis") != "PrNdDyTb_REO" or magnet.get("origin") != "AS_REPORTED_RESOURCE"
            or not magnet.get("scope") or not magnet.get("statement_id")):
        return None
    members = set().union(*_GRADE_GROUPS.values())
    native = magnet["evidence"]
    positions = _present_oxide_positions(magnet, members, survey)
    if positions:
        readings = {s: reported_interval(positions[s]["literal"]) for s in sorted(members)}
        position, base = (reported_interval(positions[key]["literal"]) for key in ("MREO", "TREO"))
        estimate = tuple(a * b / 100 for a, b in zip(position, base, strict=True))
        operands = [_magnet_operand(s, positions[s], native) for s in _GRADE_GROUPS["ndpr"]]
    elif values := _same_native_magnet_components(cells, magnet, members, survey):
        readings = {s: reported_interval(v["raw_value"]) for s, v in values.items()}
        estimate = reported_interval(magnet["raw_value"])
        operands = [{"species": s, "value": values[s]["raw_value"], "unit": "ppm", "evidence": values[s]["evidence"]}
                    for s in _GRADE_GROUPS["ndpr"]]
    else:
        return None
    if sum(v[1] for v in readings.values()) > estimate[2] or sum(v[2] for v in readings.values()) < estimate[1]:
        return None
    value, low, high = _grade_sum(readings, _GRADE_GROUPS["ndpr"])
    proof = {**native, "metadata": {**native["metadata"], "formula_id": _COMPOSITION_FORMULA,
             "formula": "Nd2O3 + Pr6O11", "unit": "ppm", "operands": operands, "rounding_interval": [low, high],
             "magnet_crosscheck_ppm": [format(x, "f") for x in estimate]}}
    scope = {k: magnet[k] for k in ("statement_id", "scope", "statement_date", "category")}
    material = magnet["material"] if not positions else "資源表原報 · 材料未另註"
    return value, proof, {**scope, "material": material, "basis": "Nd2O3+Pr6O11", "unit": "ppm",
                         "raw_value": value, "raw_unit": "ppm", "badges": ["CALCULATED"]}


def _in_situ_basis_for_blocks(pdf, blocks):
    """Bind the material statement from the same report's JORC estimate section."""
    scope = section = None
    results = []
    for page, text in enumerate(pdf.pages, 1):
        for line, raw in enumerate(text.splitlines(), 1):
            witness = {"page": page, "locator": f"PDF page {page}, line {line}", "quote": raw.strip()}
            if _JORC_NEXT_SECTION.match(raw):
                section = witness if _JORC_ESTIMATION_SECTION.match(raw) else None
                scope = None
            if section is None:
                continue
            if match := _BLOCK_LIST.search(raw):
                scope = witness if set(re.findall(r"\d+", match[1])) == blocks else None
            if scope and page - scope["page"] <= 2 and _DRY_IN_SITU.search(raw):
                results.append({"section": section, "block_scope": scope, "material": witness})
    return results[0] if len(results) == 1 else None


def normalized_cerium_panel(project, panel, survey):
    """Apply the governed Ce₂O₃ conversion to a physically scoped oxide panel."""
    if panel["value_check"].get("status") != "PASS" or not (pdf := survey.document(panel["sha256"])):
        return None
    if not (anchor := next((piece for piece in panel.get("original_anchors", ()) if piece["species"] == "Ce2O3"), None)):
        return None
    grade, = project["cells"]["inf_treo_grade"]["entries"]
    if grade["evidence"]["sha256"] != panel["sha256"] or grade["category"] != panel["classification"]:
        return None
    page, header, row = panel["page"], anchor["header"]["line"], anchor["value"]["line"]
    lines = pdf.pages[page - 1].splitlines()
    blocks = {m[1] for raw in lines[header:row - 1] if (m := _BLOCK_ROW.match(raw))}
    if len(blocks) < 2 or not (material := _in_situ_basis_for_blocks(pdf, blocks)):
        return None
    raw = anchor["value"]["text"]
    quote = " ".join(lines[row - 1].split())
    bond = {"native_table_binding": {key + "_anchor": anchor[key] for key in ("value", "header", "unit")}}
    cell = ResourceCell("ce2o3_ppm", raw, "ppm", page, panel["scope"], "Total", "Ce2O3", quote,
                        chemical_basis="Ce2O3", evidence_context=bond, material_basis="WHOLE_ORE", denominator_basis="WHOLE_ORE")
    try:
        conversion = verify_cerium_component(pdf, cell, "ppm")
    except DocumentError:
        return None
    value = format(Decimal(conversion["normalized_decimal"]).quantize(Decimal(raw)), "f")
    source = grade["evidence"]
    original = {"sha256": panel["sha256"], "page": page, "locator": anchor["value"]["locator"], "quote": quote,
                "url": source.get("url"), "published_at": source.get("published_at")}
    fields = {"basis": "CeO2", "material": "WHOLE_ORE", "category": grade["category"], "scope": panel["scope"],
              "unit": "ppm", "raw_value": raw, "raw_unit": "ppm", "statement_id": grade["statement_id"],
              "statement_date": grade["statement_date"], "badges": ["CALCULATED"]}
    metadata = {**conversion, "formula_id": conversion["rule"], "material_scope": material,
                "operands": [{"species": "Ce2O3", "value": raw, "unit": "ppm", "evidence": original}],
                "original_treo_control": panel["value_check"]}
    return value, {**original, "metadata": metadata}, fields


class BlankPageOCR:
    """Read image pages with the pinned Tesseract engine and retain per-page provenance."""

    def __init__(self, survey, model, budget, prior=(), cache=None):
        self.survey = survey
        self.config = OCRConfig(model, dpi=170)
        self.remaining = budget
        self.cache = cache
        self.model_fingerprint = sha256(model.read_bytes()).hexdigest() if cache else None
        self.records = {(row["sha256"], row["page"]): {k: v for k, v in row.items() if k not in {"sha256", "page"}}
                        for row in prior if row["status"] == "OCR_UNREADABLE"
                        or (row["status"] == "READ" and row.get("text"))}

    @lru_cache(maxsize=256)
    def image_pages(self, sha, text_pages, keywords=()):
        import pymupdf

        result = []
        with pymupdf.open(stream=self.survey.cas.read(sha), filetype="pdf") as original:
            for index, text in enumerate(text_pages):
                if text.strip() and not _OXIDE_PAGE.search(text) and not any(k in text.casefold() for k in keywords):
                    continue
                page = original[index]
                if any((item["bbox"][2] - item["bbox"][0]) * (item["bbox"][3] - item["bbox"][1])
                       >= 0.10 * page.rect.get_area() for item in page.get_image_info()):
                    result.append(index + 1)
        return tuple(result)

    @lru_cache(maxsize=None)
    def read(self, sha, page):
        prior = self.records.get((sha, page), {})
        if prior.get("text"):
            return prior["text"]
        if prior.get("status") == "OCR_UNREADABLE":
            return ""
        if self.remaining is not None and self.remaining <= 0:
            self.records[sha, page] = {"status": "NOT_RUN", "detail": "RUNTIME_PAGE_BUDGET"}
            return ""
        if self.remaining is not None:
            self.remaining -= 1
        self.records[sha, page] = self.recognize(sha, page)
        return self.records[sha, page].get("text", "")

    def recognize(self, sha, page):
        """Return immutable page evidence without modifying scheduling state."""
        if self.cache is None:
            return self._recognize_uncached(sha, page)
        import pymupdf

        key = PDFViewKey(sha, "census-blank-page-ocr", ocr_engine_version(), parser_source_fingerprint("documents.py"),
                         {"view": "full-page-layout-v1", "physical_page": page, "model_sha256": self.model_fingerprint,
                          "renderer": pymupdf.VersionFitz, "dpi": self.config.dpi, "psm": self.config.page_segmentation_mode})
        return self.cache.get_or_build(key, lambda: self._recognize_uncached(sha, page), dict, dict)

    def _recognize_uncached(self, sha, page):
        import pymupdf

        try:
            with pymupdf.open(stream=self.survey.cas.read(sha), filetype="pdf") as original:
                image = original[page - 1].get_pixmap(dpi=self.config.dpi, alpha=False).tobytes("png")
            text = run_tesseract(image, self.config)
        except (DocumentError, SubprocessError, OSError, ValueError, IndexError) as error:
            return {"status": "OCR_UNREADABLE", "detail": type(error).__name__}
        proof = {"page_image_sha256": sha256(image).hexdigest(), "dpi": self.config.dpi,
                 "page_segmentation_mode": self.config.page_segmentation_mode}
        return proof | ({"status": "READ", "text": text} if text.strip()
                        else {"status": "OCR_UNREADABLE", "detail": "EMPTY_OCR_TEXT"})

    def candidates(self, edition, pages, located_pages, fields, *, explicit_pages=(), selected_pages=None):
        sha = edition["sha256"]
        if selected_pages is None:
            selected_pages = sorted((set(explicit_pages) | set(self.image_pages(sha, tuple(pages)))) - set(located_pages))
        for page in selected_pages:
            raw = self.read(sha, page)
            if not raw:
                continue
            for field, attempt in resource_attempts_from_text(edition, page, raw, "ocr"):
                if field in fields:
                    yield field, attempt


def eligible_oxide_edition(edition, eligibility):
    temporal = display_temporal(eligibility, edition)
    return temporal if temporal and temporal.status == "ELIGIBLE" else None


def native_printed_oxide_controls(project, survey):
    """Check a non-canonical reported species in an already selected original oxide panel.

    A literal Ce2O3 contributes only to the issuer's reported TREO sum. It is
    never assigned to the CeO2 display column by this check.
    """
    from .resource_table_binding import candidate_numeric_spans, column_spans_overlap, layout_line_spans

    grades = project["cells"]["inf_treo_grade"]["entries"]
    if len(grades) != 1 or grades[0]["raw_unit"].lower() != "ppm":
        return []
    grade = grades[0]
    grade_source = grade["evidence"]
    sha, page = grade_source.get("sha256"), grade_source.get("page")
    if not sha or not page or not (document := survey.document(sha)):
        return []
    lines = document.pages[page - 1].splitlines()
    if not any(candidate["evidence"].get("sha256") == sha
               and candidate["evidence"].get("page") == page and "Ce2O3" in candidate["scope"]
               for column, cells in project["cells"].items() if column.startswith("el_") for candidate in cells["entries"]):
        return []
    cutoff = grade_source.get("metadata", {}).get("cutoff") or {}
    threshold, unit = cutoff.get("amount"), cutoff.get("unit")
    if not threshold or not unit:
        return []
    checks = []
    for line_number, header in enumerate(lines, 1):
        if "Ce2O3" not in header or not line_number < len(lines):
            continue
        context = " ".join(lines[max(0, line_number - 6):line_number])
        if not (_INFERRED.search(context) and re.search(rf"(?<!\d){re.escape(str(threshold))}\s*{re.escape(unit)}\b", context, re.I)):
            continue
        headers = [span for span in layout_line_spans(header, page, line_number)
                   if re.fullmatch(r"(?:[A-Z][a-z]?\d*){1,2}O\d+", span.text)]
        units = layout_line_spans(lines[line_number], page, line_number + 1)
        if len(headers) != 15 or len(units) != 15 or any(span.text != "ppm" for span in units):
            continue
        for number in range(line_number + 2, min(len(lines), line_number + 9) + 1):
            if not re.match(r"\s*Total\s{2,}", lines[number - 1]):
                continue
            values = candidate_numeric_spans(lines[number - 1], page, number)
            if len(values) != 15 or not all(column_spans_overlap(head, val) and column_spans_overlap(head, measure)
                                            for head, val, measure in zip(headers, values, units, strict=True)):
                continue
            raw = {head.text: val.text for head, val in zip(headers, values, strict=True)}
            proof = [{"species": head.text, "header": head.to_dict(), "value": val.to_dict(), "unit": measure.to_dict()}
                     for head, val, measure in zip(headers, values, units, strict=True)]
            result = oxide_crosscheck([(v, {}, {"raw_unit": "ppm", "raw_value": v}) for v in raw.values()], grade["raw_value"])
            checks.append({"project_id": project["project_id"], "sha256": sha, "page": page, "scope": context.strip(),
                           "classification": grade["category"], "species_count": len(raw), "values": raw,
                           "original_anchors": proof, "value_check": result, "location": values[0].locator})
    return checks


def _same_panel(cells):
    members = [s for pair in _GRADE_GROUPS.values() for s in pair]
    series = {s: cells["el_" + s.lower()]["entries"] for s in members}
    if any(len(v) != 1 for v in series.values()):
        return {}
    parts = {s: v[0] for s, v in series.items()}
    first = parts[members[0]]
    shared = ("statement_id", "scope", "statement_date", "category", "material", "raw_unit", "unit")
    if not all(first.get(k) for k in ("statement_id", "category", "scope", "material")):
        return {}
    for s, item in parts.items():
        if (item["origin"] != "AS_REPORTED_RESOURCE" or item["basis"] != s
                or "OCR_UNCHECKED" in item.get("badges", []) or item.get("evidence_grade") == "OCR_UNCHECKED" or item["raw_unit"] != "%"
                or item["unit"] != "%" or item["value"] != item["raw_value"]
                or not re.fullmatch(r"\d+(?:\.\d+)?", item["raw_value"])
                or not 0 < Decimal(item["raw_value"]) < 100):
            return {}
        if any(item.get(k) != first.get(k) for k in shared):
            return {}
        a, b = item["evidence"], first["evidence"]
        if any(a.get(k) != b.get(k) for k in ("sha256", "page", "quote", "url")):
            return {}
        if any(a["metadata"].get(k) != b["metadata"].get(k) for k in
               ("cutoff", "material", "scope_anchor", "cutoff_anchor", "temporal_decision_id")):
            return {}
    return parts


def _hm_context(proof, text):
    meta = proof["metadata"]
    if (meta.get("material") or {}).get("basis") != "HEAVY_MINERAL" or not meta.get("cutoff"):
        return None
    witnesses = [meta.get("denominator_anchor") or meta.get("material_anchor")]
    if not witnesses[0]:
        witnesses = meta.get("panel") or []
    if not witnesses or not re.search(r"\bT?HM\b", witnesses[-1].get("text", ""), re.I):
        return None
    threshold = meta.get("cutoff_anchor")
    if not threshold:
        role = meta.get("roles", {}).get("CUTOFF", {})
        notes = role.get("witnesses", [])
        if role.get("status") != "BOUND" or role.get("value") != meta["cutoff"] or len(notes) != 1:
            return None
        if notes[0].get("source_sha256") != proof["sha256"]:
            return None
        threshold = {**notes[0], "text": notes[0].get("quote")}
    for mark in [meta.get("scope_anchor"), threshold, *witnesses]:
        if not mark or mark.get("physical_page") != proof["page"] or not mark.get("text"):
            return None
        if " ".join(mark["text"].split()) not in text:
            return None
    return witnesses


def _native_percent_column(species, item, lines):
    source = item["evidence"]
    meta = source["metadata"]
    match = re.fullmatch(r"PDF page (\d+), line (\d+), columns (\d+)-(\d+)", source["locator"])
    heading, unit = meta.get("header"), meta.get("unit_anchor")
    if not match or not isinstance(heading, dict) or not isinstance(unit, dict):
        return None
    page, row, left, right = map(int, match.groups())
    if page != source["page"] or not (1 <= heading["line"] < row <= len(lines)):
        return None
    for token in (heading, unit):
        if token["physical_page"] != page or not 1 <= token["line"] < row:
            return None
        if lines[token["line"] - 1][token["start_column"] - 1:token["end_column"]] != token["text"]:
            return None
    if heading["text"] != species or "%" not in unit["text"]:
        return None
    line = lines[row - 1]
    if " ".join(line.split()) != " ".join(source["quote"].split()):
        return None
    raw = line[left - 1:right]
    if raw not in (item["raw_value"], item["raw_value"] + "%") or not (1 <= left <= right <= len(line)):
        return None
    if (left > 1 and not line[left-2].isspace()) or (right < len(line) and not line[right].isspace()):
        return None
    return row, heading["line"]


def _geometry_witness(rows, parts, category):
    """Require exactly one class row and the same four physical column readings."""
    labels = {"INFERRED_ONLY": r"inferred", "TOTAL": r"total(?:\(\d+\)|\d+)?"}
    if category not in labels:
        return {}
    headers = [line for line in rows if set(parts) <= {w.text for w in line}]
    if len(headers) != 1:
        return {}
    matches = []
    for line in rows:
        if not any(re.fullmatch(labels[category], w.text, re.I) for w in line):
            continue
        found = {}
        for species, item in parts.items():
            heading = [w for w in headers[0] if w.text == species]
            if len(heading) != 1:
                break
            h = heading[0]
            values = [w for w in line if same_word_lane(h, w) and w.bbox[1] > h.bbox[3]]
            if len(values) != 1 or values[0].text not in (item["raw_value"], item["raw_value"] + "%"):
                break
            found[species] = {"header": h.bbox, "value": values[0].bbox}
        if found.keys() == parts.keys():
            matches.append(found)
    return matches[0] if len(matches) == 1 else {}


def checked_hm_pairs(project, fields, scope, survey, qualified, cutoff, review):
    """Display native HM percentages only. No whole-ore conversion or formal selection."""
    cells = project["cells"]
    targets = [field for field in OXIDE_GROUPS if field in fields]
    if not targets:
        return
    audit = review["composition_readback"] = {"requested": targets, "gate": "inputs"}
    parts = _same_panel(cells)
    if not parts:
        return
    first = parts["Nd2O3"]
    proof = first["evidence"]
    h, page = proof["sha256"], proof["page"]
    audit.update(gate="edition", sha256=h, page=page)
    edition = scope.get(h)
    if not edition or project["project_id"] not in edition["project_ids"]:
        return
    clock = publication_bound(display_temporal(qualified, edition), cutoff)
    if not clock or not page or not 1 <= page <= len(survey.pages(h)):
        return
    text = survey.pages(h)[page - 1]
    audit.update(gate="material")
    context = _hm_context(proof, " ".join(text.split()))
    if not context or not first["material"].startswith("HEAVY_MINERAL"):
        return
    audit.update(gate="row")
    positions = {_native_percent_column(s, v, text.splitlines()) for s, v in parts.items()}
    if None in positions or len(positions) != 1:
        return
    audit.update(gate="geometry")
    with open_table_geometry(survey.cas.read(h), "pymupdf") as reader:
        boxes = _geometry_witness(reader.word_lines(page), parts, first["category"])
    if not boxes:
        return
    readings = {s: reported_interval(v["raw_value"]) for s, v in parts.items()}
    if sum(v[2] for v in readings.values()) > 100:
        return
    audit.update(gate="matched", geometry=boxes)
    for field in targets:
        names = OXIDE_GROUPS[field]
        value, lo, hi = _grade_sum(readings, names)
        operands = [{"species": s, "value": parts[s]["raw_value"], "unit": "%",
                     "evidence": parts[s]["evidence"]} for s in names]
        meta = {"formula_id": _COMPOSITION_FORMULA, "formula": " + ".join(names), "unit": "%",
                "operands": operands, "cutoff": proof["metadata"]["cutoff"], "rounding_interval": [lo, hi],
                "material": proof["metadata"]["material"], "denominator_witnesses": context,
                "physical_columns": boxes, "temporal_decision_id": clock["temporal_decision_id"]}
        evidence = {**parts[names[0]]["evidence"], **clock, "metadata": meta}
        extra = {k: first[k] for k in ("scope", "statement_id", "statement_date", "material", "category")}
        yield field, value, evidence, {**extra, "unit": "%", "raw_unit": "%", "raw_value": value,
                                       "basis": "+".join(names), "badges": ["CALCULATED"]}


def _grade_sum(readings, species):
    return tuple(format(sum(readings[s][i] for s in species), "f") for i in range(3))


# Public entry points for evidence-bound Census readback.
reported_grade_sum = _grade_sum
