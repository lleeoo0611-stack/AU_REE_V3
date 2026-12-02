"""Classify frozen Census replay failures without adopting historical values."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from decimal import Decimal
import gzip
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import subprocess
from time import perf_counter

from .resource_statement_text import flatten_report_text
from .sources import ContentStore

V2_CODE = "0dff6beb5aca52e565c37289e3ab295737e76942"
V2_ARCHIVE = "2af6f611e51eb4ac9dda73419d1afeba70d1307e"
V2_RELEASE = "results/ree-project-census/coverage-locked-20261125"
CATEGORIES = (
    "ENGINEERING_OCR", "ENGINEERING_FORMULA", "ENGINEERING_TABLE_BINDING", "TEXT_JUDGMENT",
    "V2_VALUE_WRONG", "RULE", "SOURCE_MISSING", "DERIVED",
)
_TEXT = {"deposit_type", "deposit_type_code", "development_stage", "development_stage_code",
         "development_stage_category", "unlisted_company", "product_output", "source_name",
         "forecast_treo_t_per_year", "forecast_ndpr_t_per_year"}
_DIRECT_ROLES = {"ore_mt": "ore_mt", "treo_grade_pct": "grade", "contained_treo_kt": "contained_treo_kt"}
_FORMULA_GAPS = {"SUM_SAME_CUTOFF_CATEGORY_OXIDE_MASSES"}
_RULE_METHODS = {"SOURCE_TREO_PLUS_Y_MINUS_CE2O3_PLUS_CEO2", "DERIVED_STOICHIOMETRIC_CE2O3_TO_CEO2",
                 "ORE_MT_X_STOICHIOMETRIC_OXIDE_FROM_REVIEWED_ELEMENTAL_PPM",
                 "SUM_MATCHED_HM_HOSTED_MAGNET_OXIDES", "MATCHED_HM_HOSTED_OXIDES_DIVIDED_BY_VERIFIED_IN_SITU_TREO",
                 "ORE_MT_X_LINKED_RESOURCE_NDPR_OXIDE_PERCENT_X_10",
                 "REPORTED_MAGNET_GROUP_PPM_DIV_MATCHED_TREO_PPM_X_100",
                 "ORE_MT_X_REPORTED_MAGNET_OXIDE_GROUP_PPM_X_0_001"}
_DERIVED_METHOD = re.compile(
    r"(?:^(?:SUM_|COUNT_|ORE_MT_X_|TREO_KT_X_|DERIVED_|RECONCILED_)|"
    r"_DIFFERENCE_KT$|_DIVIDED_|_PPM_X_ORE_MT$|^COMPLETE_SOURCE_BOUND_RESOURCE_PAIR$)"
)
_CLIP = re.compile(r"ocr_clip=(\[[^\]]+\])", re.I)
_NUMBER = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")


@dataclass(frozen=True, slots=True)
class Placement:
    source_sha256: str
    page: int
    role: str
    token: str
    clip: tuple
    cell: tuple
    reviewed_image: bool


@dataclass(frozen=True, slots=True)
class BasisCheck:
    source_sha256: str
    page: int
    added_y_ppm: Decimal
    primary_treo_ppm: Decimal


def _git(repository, revision, path):
    return subprocess.run(["git", "-C", str(repository), "show", f"{revision}:{path}"],
                          capture_output=True, check=True).stdout


def _rows(payload):
    return list(csv.DictReader(StringIO(payload.decode("utf-8-sig"))))


def _identity(project):
    namespace = project.get("entity_namespace", "project_registry_v1")
    payload = json.dumps([namespace, str(project["id"])], ensure_ascii=False, separators=(",", ":")).encode()
    return "AU-" + sha256(payload).hexdigest()[:20]


def _physical_placement(row, claim):
    binding = claim.get("cell_binding", {})
    match = _CLIP.search(row["locator"])
    crop = binding.get("table_bbox") or (json.loads(match[1]) if match else ())
    bound = (binding.get("row_bbox"), binding.get("column_bbox"))
    cell = tuple(tuple(box) for box in bound if box)
    table_only = claim.get("transform", {}).get("rule") == "REVIEWED_IMAGE_ROW_OXIDE_PCT_TO_PPM"
    if (not crop and not table_only) or not row["physical_page"].isdigit():
        return None
    return Placement(row["source_sha256"], int(row["physical_page"]), row["variable"],
                     claim.get("original_token", row["original_token"]), tuple(crop), cell,
                     table_only or binding.get("mode") == "reviewed_image_cell")


def archived_placements(repository):
    """Use historical observation IDs to locate crops, never to assign observations."""
    claims = _git(repository, V2_CODE, "data/claims.json")
    release = json.loads(_git(repository, V2_ARCHIVE, f"{V2_RELEASE}/census_release.json"))
    if release["code"]["commit"] != V2_CODE or release["claims_sha256"] != sha256(claims).hexdigest():
        raise ValueError("V2 claims differ from the frozen reference")
    records, ambiguous, basis_checks = {}, set(), {}
    for project in json.loads(claims)["projects"]:
        identity = _identity(project)
        project_claims = project.get("observations", ())
        for claim in project_claims:
            if candidate := _historical_y_addition(claim, project_claims):
                basis_checks[(identity, candidate.source_sha256)] = candidate
            key = (identity, claim["source_sha256"], claim["variable"], claim["locator"])
            if key in records and records[key] != claim:
                ambiguous.add(key)
            else:
                records[key] = claim
    original = _git(repository, V2_ARCHIVE, f"{V2_RELEASE}/resource_statement_observations.csv")
    result = {}
    for row in _rows(original):
        key = tuple(row[column] for column in ("project_id", "source_sha256", "variable", "locator"))
        claim = {} if key in ambiguous else records.get(key, {})
        if placement := _physical_placement(row, claim):
            result[row["observation_id"]] = placement
    return result, basis_checks


def _number(token):
    text = token.strip().strip("%(),;").replace("−", "-")
    return Decimal(text.replace(",", "")) if _NUMBER.fullmatch(text) else None


def _historical_y_addition(claim, project_claims):
    transform = claim.get("transform", {})
    required_roles = {"reported_lanthanide_oxide_ppm", "reported_y2o3_ppm"}
    if (claim["variable"] != "grade" or claim.get("basis") != "TREO" or claim.get("unit") != "ppm"
            or transform.get("rule") != "SUM_OXIDE_PPM" or set(transform.get("inputs", ())) != required_roles):
        return None
    scope = tuple(claim.get(key) for key in ("source_sha256", "pdf_page", "statement_id"))
    operands = defaultdict(set)
    for item in project_claims:
        if (item["variable"] in required_roles and item.get("unit") == "ppm"
                and tuple(item.get(key) for key in ("source_sha256", "pdf_page", "statement_id")) == scope):
            operands[item["variable"]].add(Decimal(str(item["value"])))
    if set(operands) != required_roles or any(len(values) != 1 for values in operands.values()):
        return None
    primary = next(iter(operands["reported_lanthanide_oxide_ppm"]))
    yttrium = next(iter(operands["reported_y2o3_ppm"]))
    if yttrium > 0 and Decimal(str(claim["value"])) == primary + yttrium:
        return BasisCheck(scope[0], scope[1], yttrium, primary)
    return None


def verify_basis_checks(candidates, store, manifest):
    """Require a current exact original with a direct and contradictory native definition."""
    import pymupdf

    approved = {(project, edition["sha256"]) for edition in manifest["editions"]
                if edition["integrity"] == "EXACT_SHA" and edition["kind"] == "pdf" for project in edition["project_ids"]}
    conflicts = {}
    for identity, candidate in sorted(candidates.items()):
        if identity not in approved:
            continue
        with pymupdf.open(stream=store.read(candidate.source_sha256), filetype="pdf") as document:
            text = flatten_report_text(document[candidate.page - 1].get_text())
        definition = re.search(r"\bTREO is the sum of all rare earth oxides excluding [^.]{1,96}?\bY2O3\b", text, re.I)
        native_rows = re.findall(r"\bTotal\s+(?:[-.,\d]+\s+){5}([.,\d]+)\s+([.,\d]+)", text)
        if definition and any((_number(y), _number(treo)) == (candidate.added_y_ppm, candidate.primary_treo_ppm)
                              for y, treo in native_rows):
            conflicts[f"{identity[0]}:treo_grade_pct"] = {
                "source_sha256": candidate.source_sha256, "physical_page": candidate.page,
                "native_definition": definition[0], "publisher_treo_ppm": str(candidate.primary_treo_ppm),
                "historical_added_species": "Y2O3", "historical_added_y_ppm": str(candidate.added_y_ppm),
            }
    return conflicts


def _image_table(page, pymupdf):
    large = [pymupdf.Rect(item["bbox"]) for item in page.get_image_info()
             if pymupdf.Rect(item["bbox"]).get_area() >= page.rect.get_area() / 4]
    if len(large) != 1 or page.get_text("words", clip=large[0]):
        return {"position_status": "UNVERIFIED_POSITION"}
    return {"position_status": "RASTER_TABLE_POSITION", "native_word_count": 0,
            "embedded_image_fraction": 1.0, "v2_reviewed_image": True, "clip": tuple(large[0])}


def _placement_on_page(page, placement, pymupdf):
    if not placement.clip:
        return _image_table(page, pymupdf)
    crop = pymupdf.Rect(placement.clip)
    if crop.is_empty or not page.rect.contains(crop):
        return {"position_status": "CLIP_OUTSIDE_PAGE"}
    cell = crop
    for bound in placement.cell:
        cell &= pymupdf.Rect(bound)
    if cell.is_empty:
        return {"position_status": "EMPTY_ROW_COLUMN_INTERSECTION"}
    native = page.get_text("words", clip=cell)
    token = _number(placement.token)
    token_present = token is not None and any(_number(word[4]) == token for word in native)
    image_fraction = max(((cell & pymupdf.Rect(item["bbox"])).get_area() / cell.get_area()
                          for item in page.get_image_info()), default=0)
    visual = (token is not None and placement.reviewed_image and len(placement.cell) == 2
              and not token_present and image_fraction >= 0.8)
    status = "RASTER_BOUND_POSITION" if visual else "NATIVE_TOKEN_AT_BOUND_POSITION" if token_present else "UNVERIFIED_POSITION"
    return {"position_status": status, "native_word_count": len(native),
            "embedded_image_fraction": round(image_fraction, 4), "v2_reviewed_image": placement.reviewed_image}


def inspect_placements(placements, store, manifest):
    """Check source bytes and native/raster geometry at historical positions."""
    import pymupdf

    accepted = {e["sha256"] for e in manifest["editions"] if e["kind"] == "pdf" and e["integrity"] == "EXACT_SHA"}
    by_digest = defaultdict(set)
    for position in placements:
        if position.source_sha256 in accepted:
            by_digest[position.source_sha256].add(position)
    result = {}
    for digest, positions in sorted(by_digest.items()):
        with pymupdf.open(stream=store.read(digest), filetype="pdf") as document:
            for position in sorted(positions, key=lambda item: (item.page, item.clip, item.role, item.token)):
                if not 1 <= position.page <= document.page_count:
                    result[position] = {"position_status": "RECORDED_PAGE_ABSENT"}
                    continue
                result[position] = _placement_on_page(document[position.page - 1], position, pymupdf)
    return result


def _evidence(position, assessment):
    return {"source_sha256": position.source_sha256, "physical_page": position.page,
            "raw_role": position.role, "clip": position.clip, **assessment}


def _target_positions(row, positions):
    role = _DIRECT_ROLES.get(row["column_id"])
    if role and not _DERIVED_METHOD.search(row["v2_method"]):
        return [entry for entry in positions if entry["raw_role"] == role]
    return positions


def _native_readback(row):
    return any(item.get("native_positions") or item.get("reported_token_on_page")
               for item in json.loads(row["readback"]))


def replay_cause(row, evidence, contradiction=None):
    """Return a diagnostic cause and its affirmative or unresolved support."""
    result, method = row["result"], row["v2_method"]
    if result == "SOURCE_MISSING":
        return "SOURCE_MISSING", "UNAVAILABLE_ACTIVE_EDITION"
    if contradiction:
        return "V2_VALUE_WRONG", "VERIFIED_ORIGINAL_ROLE_CONTRADICTION"
    if result == "REJECTED_BY_RULE" or method in _RULE_METHODS or method == "TREO_KT_X_MAGNET_SHARE_PERCENT":
        return "RULE", "GOVERNED_RULE_OR_HISTORICAL_BASIS_UNBOUND"
    if row["column_id"] in _TEXT:
        return "TEXT_JUDGMENT", "TYPED_CONTEXT_REQUIRES_VALIDATION"
    if method in _FORMULA_GAPS:
        return "ENGINEERING_FORMULA", "MISSING_BASELINE_FORMULA_REGISTRATION"
    target = _target_positions(row, evidence)
    if any(entry["position_status"] == "RASTER_BOUND_POSITION" for entry in target):
        return "ENGINEERING_OCR", "EXACT_RASTER_OPERAND_POSITION"
    if any(entry["position_status"] == "RASTER_TABLE_POSITION" for entry in target):
        return "ENGINEERING_OCR", "EXACT_RASTER_TABLE_WITH_HISTORICAL_ROLE_LEAD"
    if result == "V2_DERIVED_FROM_REJECTED_INPUT" or _DERIVED_METHOD.search(method):
        return "DERIVED", "FORMULA_OUTPUT_REQUIRES_VERIFIED_OPERANDS"
    if _native_readback(row) or any(entry["position_status"] == "NATIVE_TOKEN_AT_BOUND_POSITION" for entry in target):
        return "ENGINEERING_TABLE_BINDING", "NATIVE_TOKEN_REPRODUCED_WITHOUT_TYPED_BINDING"
    return "ENGINEERING_TABLE_BINDING", "EXACT_ROLE_UNRESOLVED_IN_AVAILABLE_VIEW"


def _compare(rows, placements, assessed, contradictions):
    for row in rows:
        positions = {placements[identifier] for identifier in json.loads(row["v2_observation_ids"])
                     if identifier in placements and placements[identifier] in assessed}
        evidence = [_evidence(item, assessed[item]) for item in sorted(
            positions, key=lambda item: (item.source_sha256, item.page, item.clip, item.role, item.token))]
        cell = f"{row['project_id']}:{row['column_id']}"
        contradiction = contradictions.get(cell)
        cause, support = replay_cause(row, evidence, contradiction)
        yield {**row, "replay_cause": cause, "replay_cause_support": support, "replay_cause_evidence": json.dumps(
            {"placements": evidence, "affirmative_contradiction": contradiction}, ensure_ascii=False,
            sort_keys=True, separators=(",", ":"))}


def write_reclassification(rows, output):
    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=tuple(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    output.write_bytes(gzip.compress(buffer.getvalue().encode(), mtime=0))


def reclassify(input_path, decision_path, v2, store, output):
    start = perf_counter()
    if output.resolve() in {input_path.resolve(), decision_path.resolve()}:
        raise ValueError("The reclassification output must be separate from the frozen inputs")
    decisions = json.loads(decision_path.read_bytes())
    fingerprints = decisions["input_fingerprints"]
    raw = input_path.read_bytes()
    if sha256(raw).hexdigest() != fingerprints["diagnostic_csv_gz"]:
        raise ValueError("Replay population is not the frozen diagnostic input")
    rows = _rows(gzip.decompress(raw))
    if len(rows) != 1058 or len({(r["project_id"], r["column_id"]) for r in rows}) != len(rows):
        raise ValueError("Replay requires 1,058 distinct frozen cells")
    placements, basis_checks = archived_placements(v2)
    referenced = {identifier for row in rows for identifier in json.loads(row["v2_observation_ids"])}
    manifest = json.loads(store.read(fingerprints["r83_source_manifest"]))
    inspected = inspect_placements((p for i, p in placements.items() if i in referenced), store, manifest)
    conflicts = verify_basis_checks(basis_checks, store, manifest)
    parsed = perf_counter()
    output_rows = list(_compare(rows, placements, inspected, conflicts))
    compared = perf_counter()
    write_reclassification(output_rows, output)
    counts = Counter(r["replay_cause"] for r in output_rows)
    return {"cells": len(rows), "cause_counts": {key: counts[key] for key in CATEGORIES},
            "support_counts": Counter(r["replay_cause_support"] for r in output_rows),
            "geometry_counts": Counter(x["position_status"] for x in inspected.values()),
            "finite_engineering_ceiling": counts["ENGINEERING_OCR"] + counts["ENGINEERING_FORMULA"],
            "verified_admissions_before_engineering": 0,
            "phase_timing": {"parse": parsed-start, "comparison": compared-parsed, "reporting": perf_counter()-compared},
            "output_sha256": sha256(output.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("input", "decisions", "v2", "cas", "out"):
        parser.add_argument(f"--{flag}", type=Path, required=True)
    args = parser.parse_args()
    result = reclassify(args.input, args.decisions, args.v2, ContentStore(args.cas), args.out)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
