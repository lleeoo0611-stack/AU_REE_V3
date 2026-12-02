"""Recheck boxed historical claim positions against current SQLite and statement evidence."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

from au_ree_v3.census_resource_display import _scope_phrase
from au_ree_v3.documents import DocumentCache, DocumentError
from au_ree_v3.migration.baseline import BASELINES, PinnedRepository
from au_ree_v3.native_table_work import _write_cohort_store, recovered_cohort_records
from au_ree_v3.observations import digest
from au_ree_v3.registry import load_registry
from au_ree_v3.resource_table_binding import _candidate_header_unit, _candidate_role
from au_ree_v3.sources import ContentStore, IntegrityError, validate_edition_proofs

if __package__:
    from .compare_resource_table_structure import _original_body, _pinned
    from .diagnose_resource_claim_locations import SCHEMA as DIAGNOSIS, _compare_printed, recheck_native_cell
    from .historical_claim_rows import _NUMBER, _claim_hints
else:
    from compare_resource_table_structure import _original_body, _pinned
    from diagnose_resource_claim_locations import SCHEMA as DIAGNOSIS, _compare_printed, recheck_native_cell
    from historical_claim_rows import _NUMBER, _claim_hints


SCHEMA = "reviewed-native-resource-claim-positions-v1"
_CROSS_TABLE = "BOXED_CELL_FOUND_MARKERS_SPAN_LABELLED_TABLES"
_BOXED = {_CROSS_TABLE, "BOXED_CELL_FOUND_MARKERS_SPAN_TABLE_ZONES",
          "BOXED_CELL_FOUND_ROW_MARKER_RULE_UNMET", "EQUAL_VALUE_DIFFERENT_FORMAT"}
_TABLE_PREFIX = re.compile(r"^(?:table|appendix)\s+\d+(?:[-.]\d+)*\b", re.I)
_RESOURCE = re.compile(r"\b(?:mineral resources?|resource estimates?|resource statements?)\b", re.I)
_NON_RESOURCE = re.compile(r"\b(?:ore reserves?|exploration targets?|pilot plant|intercepts?)\b", re.I)
_RATIO = re.compile(r"\b(?:THM|HM|heavy minerals?|proportion of TREO)\b", re.I)


def _plain(text):
    return " ".join(text.split()).casefold()


def _row_numbers(text):
    return tuple(token.replace(",", "") for token in _NUMBER.findall(text))


def _same_caption(first, second):
    left, right = _plain(first), _plain(second)
    if left == right:
        return True
    reference, compared = _TABLE_PREFIX.match(left), _TABLE_PREFIX.match(right)
    return bool(reference and compared and reference[0] == compared[0]
                and re.match(re.escape(left) + r"(?:\s|[:.–—-])", right))


def _same_row(existing, original):
    """An equal number alone cannot establish a duplicate original position."""
    first, second = _row_numbers(existing["row_text"]), _row_numbers(original["row_text"])
    return (_same_caption(original["observed_caption"], existing["caption"])
            and len(first) >= 2 and first == second
            and (existing["token"] == original["printed_token"] or _compare_printed(
                existing["token"], original["printed_token"]) == "EQUAL_VALUE_DIFFERENT_FORMAT"))


def _pinned_bytes(path, expected):
    payload = Path(path).read_bytes()
    if sha256(payload).hexdigest() != expected:
        raise ValueError(f"Frozen input SHA differs for {Path(path).name}")
    return payload


def _index_candidates(candidate_sqlite, formal_sqlite):
    raw = recovered_cohort_records(_pinned_bytes(*candidate_sqlite))
    found = defaultdict(list)
    for row in raw:
        key = row["project_id"], row["source_sha256"], row["physical_page"], row["variable"]
        found[key].append({"observation_id": row["candidate_id"], "layer": "CANDIDATE", "token": row["value_anchor"]["text"],
                           "caption": " ".join(anchor["text"] for anchor in row["caption_anchors"]),
                           "row_text": row["row_anchor"]["text"]})
    payload = _pinned_bytes(*formal_sqlite)
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(payload)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        for raw, evidence in db.execute("SELECT r.payload,a.payload FROM raw_observations r JOIN anchors a USING(anchor_id)"):
            row, anchor = json.loads(raw), json.loads(evidence)
            if anchor.get("page") and anchor.get("table") and anchor.get("quote") and row.get("raw_value"):
                key = row["project_id"], row["source_sha"], anchor["page"], row["variable"]
                found[key].append({"observation_id": row["observation_id"], "layer": "GOVERNED_RAW",
                                   "token": row["raw_value"], "caption": str(anchor["table"]), "row_text": anchor["quote"]})
    return found


def _targets(prior, claims, projects):
    if prior["schema"] != DIAGNOSIS:
        raise ValueError("Expected the frozen PR 69 diagnosis schema")
    prior_rows = {(row["project_id"], row["claim_index"]): row for row in prior["claims"] if row["status"] in _BOXED}
    if len(prior_rows) != 137 or sum(row["status"] == _CROSS_TABLE for row in prior_rows.values()) != 18:
        raise ValueError("Prior receipt does not cover the 137 boxed positions and 18 cross-table cases")
    sources = defaultdict(list)
    for identity, claim, issue in _claim_hints(claims, projects):
        previous = prior_rows.pop((identity["project_id"], identity["claim_index"]), None)
        if previous is not None:
            if issue or any(previous[key] != value for key, value in identity.items()):
                raise ValueError("Frozen boxed position differs from the V2 claim identity")
            sources[identity["source_sha256"]].append((identity, claim, previous))
    if prior_rows:
        raise ValueError("Some boxed positions do not resolve in the frozen claims")
    return sources


def _clip(page, box, read):
    return {"physical_page": page, "bbox": box,
            "locator": f"PDF page {page}, top-left points [{', '.join(map(str, box))}]", "text": " ".join(read(box).split())}


def _complete_caption(caption, original_lines):
    """Extend a clipped numeric table title only through its unique printed heading."""
    reference = _TABLE_PREFIX.match(caption["text"])
    if reference is None or _RESOURCE.search(caption["text"]):
        return caption
    name = _plain(reference[0])
    matches = [(i, row) for i, row in enumerate(original_lines, 1) if (
        (start := _TABLE_PREFIX.match(row.strip())) is not None and _plain(start[0]) == name)]
    if len(matches) != 1:
        return caption
    line, reference_text = matches[0]
    following = original_lines[line:line + 1]
    text = " ".join((reference_text, *following)) if following and _RESOURCE.search(following[0]) else reference_text
    if not _RESOURCE.search(text) or _NON_RESOURCE.search(text):
        return caption
    extent = f"line {line}" if text == reference_text else f"lines {line}-{line + 1}"
    return {"physical_page": caption["physical_page"], "text": " ".join(text.split()),
            "locator": f"PDF page {caption['physical_page']}, {extent}"}


def _complete_row(row, original_lines):
    prefix = _plain(row["text"])
    if len(_row_numbers(prefix)) < 2:
        return row
    matches = [(index, line) for index, line in enumerate(original_lines, 1) if _plain(line).startswith(prefix)]
    if len(matches) != 1:
        return row
    index, line = matches[0]
    return {"physical_page": row["physical_page"], "locator": f"PDF page {row['physical_page']}, line {index}",
            "text": line, "original_geometry_locator": row["locator"]}


def _native_position(page, claim, previous, read, original_lines=()):
    current = recheck_native_cell(page, claim, read)
    earlier = previous["native_box_readback"]
    comparison = current.get("cell", {}).get("comparison") if current else None
    if (not current or current["status"] != "REPRODUCED_ROW_AND_COLUMN_ANCHORS"
            or current != earlier or comparison not in {"EXACT_PRINTED_TOKEN", "EQUAL_VALUE_DIFFERENT_FORMAT"}):
        return None
    anchors = current["anchors"]
    if not anchors.get("unit_label", {}).get("matches_hint"):
        return None
    left, _, right, _ = current["table_box_pt"]
    _, top, _, bottom = anchors["table_label"]["box_pt"]
    caption = _complete_caption(_clip(page, [left, top, right, bottom], read), original_lines)
    raw_token = current["cell"]["printed_numeric_token"]
    clipped_row = _clip(page, current["row_box_pt"], read)
    row = _complete_row(clipped_row, original_lines)
    if raw_token not in _NUMBER.findall(row["text"]):
        row = clipped_row
    unit = _candidate_header_unit(anchors["unit_label"]["text"])
    role = _candidate_role(anchors["column_label"]["text"], unit) if unit else None
    return {"observed_caption": caption["text"], "row_text": row["text"], "printed_token": raw_token,
            "native_unit": unit, "role": role, "caption": caption, "row": row, "readback": current,
            "denominator": anchors["unit_label"]["text"] if _RATIO.search(anchors["unit_label"]["text"]) else None}


def _raw_candidate(identity, readback, edition):
    verified = readback["readback"]
    role, chemical = readback["role"]
    source, project, page = (identity[key] for key in ("source_sha256", "project_id", "physical_page"))
    value = {"locator": verified["cell"]["locator"], "text": readback["printed_token"],
             "bbox": verified["cell"]["box_pt"], "physical_page": page}
    return {"candidate_id": digest([project, source, value["locator"]]),
            "project_id": project, "source_sha256": source, "source_url": edition["url"], "physical_page": page,
            "source_edition_id": edition["edition_id"], "source_capture_sha256": edition["receipt_sha256"],
            "temporal_decision_id": edition["temporal_decision"]["decision_id"], "variable": role, "chemical_basis": chemical,
            "native_unit": readback["native_unit"], "value_anchor": value, "row_anchor": readback["row"],
            "header_anchor": verified["anchors"]["column_label"], "unit_anchor": verified["anchors"]["unit_label"],
            "caption_anchors": [readback["caption"]], "context_anchors": [], "scope_status": "UNBOUND",
            "candidate_only": True, "formal_admission": False, "state": "CANDIDATE", "legacy_hint_ids": [], "rule": SCHEMA}


def _statement_row(identity, original, statement_rows):
    """Match a row independently of page marker bundles that cite other tables."""
    if "original_geometry_locator" not in original["row"]:
        return None
    values = _row_numbers(original["row_text"])
    matches = [key for key, row in statement_rows.items() if row["scope"]
               and all(row[field] == identity[field] for field in ("project_id", "source_sha256", "physical_page"))
               and row["row_locator"] == original["row"]["locator"]
               and _same_caption(original["observed_caption"], row["caption"])
               and len(values) >= 3 and _row_numbers(row["row_text"]) == values]
    return matches[0] if len(matches) == 1 else None


def _disposition(identity, prior, original, existing, edition, statements, project=None, shared_source=False,
                 statement_rows=None):
    cross_table = prior["status"] == _CROSS_TABLE
    result = {**identity, "original_location_status": prior["status"],
              "page_markers_usage": "NAVIGATION_ONLY" if cross_table else "LOCATION_HINTS"}
    if original is None:
        return {**result, "disposition": "CURRENT_EXACT_ANCHORS_UNCONFIRMED"}, None
    result.update(original_value=original["printed_token"], original_position=original["readback"]["cell"]["locator"],
                  printed_table=original["caption"]["locator"], printed_unit=original["readback"]["anchors"]["unit_label"]["text"])
    role = original["role"]
    if original["denominator"]:
        return {**result, "disposition": "DIFFERENT_OR_UNBOUND_MATERIAL_DENOMINATOR"}, None
    if not role:
        return {**result, "disposition": "COLUMN_ROLE_OR_UNIT_UNRESOLVED"}, None
    position = (*[identity[key] for key in ("project_id", "source_sha256", "physical_page")], role[0])
    matches = [row for row in existing[position] if _same_row(row, original)]
    if matches:
        if len({_row_numbers(row["row_text"]) for row in matches}) > 1:
            return {**result, "disposition": "AMBIGUOUS_BASELINE_POSITION"}, None
        relationships = sorted({statements[row["observation_id"]] for row in matches if row["observation_id"] in statements})
        return {**result, "disposition": "EXISTING_ORIGINAL_POSITION", "verified_role": role[0],
                "existing_observations": sorted(row["observation_id"] for row in matches),
                "same_row_relationship_ids": relationships}, None
    same_row = _statement_row(identity, original, statement_rows or {}) if cross_table else None
    if cross_table and same_row is None:
        return {**result, "disposition": "CROSS_TABLE_RELATIONSHIP_UNPROVEN"}, None
    if edition is None:
        return {**result, "disposition": "APPROVED_EDITION_OR_TEMPORAL_PROOF_MISSING"}, None
    caption = original["observed_caption"]
    if not _RESOURCE.search(caption) or _NON_RESOURCE.search(caption):
        return {**result, "disposition": "ORIGINAL_RESOURCE_CAPTION_UNBOUND"}, None
    if shared_source and _scope_phrase({"caption_anchors": [original["caption"]]}, project) is None:
        return {**result, "disposition": "SHARED_SOURCE_PROJECT_SCOPE_UNBOUND"}, None
    candidate = _raw_candidate(identity, original, edition)
    if same_row:
        result["independent_statement_row_id"] = candidate["statement_relationship_id"] = same_row
    return {**result, "disposition": "NEW_RAW_CANDIDATE", "verified_role": role[0],
            "candidate_id": candidate["candidate_id"], "source_capture_sha256": edition["receipt_sha256"],
            "temporal_decision_id": edition["temporal_decision"]["decision_id"]}, candidate


def _verified_editions(entries, cas, timezone):
    editions = {}
    for edition in sorted(entries, key=lambda row: row["receipt_sha256"]):
        if edition["kind"] == "pdf" and edition["temporal_decision"]["status"] == "ELIGIBLE" and validate_edition_proofs(cas, edition, timezone):
            for project in edition["project_ids"]:
                editions.setdefault(project, edition)
    return editions


def _review_document(body, source, records, existing, editions, statements, projects, statement_rows):
    import pymupdf

    view = DocumentCache().pdf(body, source, last_page=max(row["physical_page"] for row, _, _ in records))
    rows, candidates = [], {}
    native_pages = {}
    with pymupdf.open(stream=body, filetype="pdf") as pdf:
        for identity, claim, prior in records:
            page = identity["physical_page"]
            lines = view.locate(page).text.splitlines()
            if page not in native_pages:
                native = pdf[page - 1]
                native_pages[page] = native, native.get_textpage()
            native, text = native_pages[page]

            def read(box):
                return native.get_textbox(pymupdf.Rect(box), textpage=text)

            original = _native_position(page, claim, prior, read, lines)
            project = identity["project_id"]
            outcome, candidate = _disposition(identity, prior, original, existing, editions.get(project), statements,
                                               projects[project], shared_source=len(editions) > 1,
                                               statement_rows=statement_rows)
            if candidate:
                candidates.setdefault(candidate["candidate_id"], candidate)
            rows.append(outcome)
    return rows, candidates, len(view.pages), len(native_pages)


def review(args):
    claims = PinnedRepository(args.v2_root).read("science", "data/claims.json")
    if claims is None or sha256(claims).hexdigest() != args.claims_sha256:
        raise ValueError("Frozen V2 claims SHA differs")
    registry = load_registry(args.registry[0])
    _pinned_bytes(*args.registry)
    projects = {entry.project_id: entry for entry in registry.projects}
    groups = _targets(_pinned(*args.diagnosis), json.loads(claims), projects)
    profile = _pinned(*args.manifest)
    relationships = _pinned(*args.relationships)["statement_relationships"]
    if relationships["database_sha256"] != args.candidate_sqlite[1]:
        raise ValueError("Statement relationships were verified against a different candidate snapshot")
    statements = {key: row["statement_id"] for key, row in relationships["positions"].items()}
    existing = _index_candidates(args.candidate_sqlite, args.formal_sqlite)
    editions = defaultdict(list)
    for entry in profile["editions"]:
        editions[entry["sha256"]].append(entry)
    content = ContentStore(args.store)
    rows, candidates, read_pdfs, read_pages, target_pages = [], {}, 0, 0, 0
    for source, records in sorted(groups.items()):
        try:
            body = _original_body(source, content, args.historical_assets)
            eligible = _verified_editions(editions[source], content, ZoneInfo(profile["timezone"]))
            positions, extra, pages, targets = _review_document(body, source, records, existing, eligible, statements,
                                                                projects, relationships["rows"])
        except (OSError, DocumentError, IntegrityError) as error:
            rows.extend({**identity, "disposition": "ORIGINAL_SOURCE_NOT_REPLAYED", "detail": str(error),
                         "page_markers_usage": "NAVIGATION_ONLY" if previous["status"] == _CROSS_TABLE else "LOCATION_HINTS"}
                        for identity, _, previous in records)
            continue
        rows.extend(positions)
        candidates.update(extra)
        read_pages += pages
        target_pages += targets
        read_pdfs += 1
    if args.out_sqlite.exists():
        raise ValueError("Candidate output requires a new SQLite path")
    integrity = _write_cohort_store(args.out_sqlite, registry, candidates, content, args.historical_assets)
    return {"schema": SCHEMA, "code_commit": args.code_commit, "frozen_v2_ref": BASELINES["refs"]["science"],
            "input_sha256": {name: getattr(args, name)[1] for name in (
                "diagnosis", "registry", "manifest", "candidate_sqlite", "formal_sqlite", "relationships")},
            "v2_claims_sha256": args.claims_sha256, "native_originals": read_pdfs, "native_pages_decoded": read_pages,
            "target_pages_rechecked": target_pages, "positions": len(rows), "cross_table_navigation": sum(
                row.get("page_markers_usage") == "NAVIGATION_ONLY" for row in rows),
            "dispositions": dict(Counter(row["disposition"] for row in rows)), "new_raw_candidates": len(candidates),
            "formal_admissions": 0, "candidate_sqlite_integrity": integrity,
            "candidate_sqlite_sha256": sha256(args.out_sqlite.read_bytes()).hexdigest(),
            "records": sorted(rows, key=lambda row: (row["project_id"], row["claim_index"]))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("diagnosis", "registry", "manifest", "candidate-sqlite", "formal-sqlite", "relationships"):
        parser.add_argument(f"--{name}", required=True, nargs=2, metavar=("PATH", "SHA256"))
    for name in ("v2-root", "store", "historical-assets", "out", "out-sqlite"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument("--claims-sha256", required=True)
    parser.add_argument("--code-commit", required=True)
    args = parser.parse_args()
    if args.out.exists() or args.out.resolve() == args.out_sqlite.resolve():
        raise ValueError("Review requires a new receipt distinct from the candidate SQLite")
    receipt = review(args)
    with args.out.open("x", encoding="utf-8") as output:
        json.dump(receipt, output, ensure_ascii=False, sort_keys=True, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
