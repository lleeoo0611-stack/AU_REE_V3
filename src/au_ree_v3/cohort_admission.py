"""Audit the uses of recovered evidence against pinned V3 research outputs."""

from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
import re
from zoneinfo import ZoneInfo

from .census import COLUMNS
from .cohort_evidence import compare_funnels, numeric_evidence, route_evidence
from .contracts.temporal import TEMPORAL_POLICY_VERSION
from .development import bind_native_quote
from .documents import DocumentCache, DocumentError, OCRConfig
from .fresh_census import FORMAL_CENSUS_ORIGINS
from .native_table_work import COHORT_RECOVERY_SCHEMA, recovered_cohort_records
from .registry import SHA256
from .research_delta import ResearchBuild
from .source_inventory import CheckedSourceBody, verify_source_edition
from .sources import ContentStore, IntegrityError

SCHEMA = "historical-cohort-admission-v1"
# Different first breaks on alternative routes remain visible. The cell headline
# uses the route that advanced the furthest in this fixed diagnostic order.
_ORDER = (
    "ORIGINAL", "CUTOFF", "COLUMN_ROLE", "SCOPE", "JORC_CATEGORY", "ESTIMATE_DATE",
    "RESOURCE_CUTOFF", "MATERIAL_BASIS", "CHEMICAL_BASIS", "PRECISION", "CONFLICT",
    "SELECTION", "MCDA", "DISPLAY",
)
_PENDING = {"BLOCKED", "FAIL", "NOT_RUN"}
_DERIVED_S1 = {"磁鐵稀土氧化物蘊藏量_kt", "磁鐵稀土佔TREO_pct", "磁性元素重算值_NdPrTbDy_kt"}
_RESOURCE_COLUMNS = {label: variable for variable, label in COLUMNS.items()}
_GEOGRAPHY_ORIGINS = {"GOVERNMENT_SITE_POINT", "REPRESENTATIVE_POINT_TENEMENT"}


def _load(path):
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    return json.loads(data), sha256(data).hexdigest()


def _check(status, reason, **proof):
    return {"status": status, "reason": reason, **proof}


def _first(checks):
    return next((gate for gate in _ORDER if checks.get(gate, {}).get("status") in _PENDING), None)


def _purpose(checks, result):
    gate = _first(checks)
    return {"status": checks[gate]["status"] if gate else result, "first_open_gate": gate,
            "reason": checks[gate]["reason"] if gate else result, "checks": checks}


def _indexed_cells(receipt):
    rows = receipt["cells"]
    cells = {(row["project_id"], row["column"]): row for row in rows}
    if len(cells) != len(rows) or receipt.get("schema") != COHORT_RECOVERY_SCHEMA:
        raise ValueError("Invalid historical recovery cohort axes")
    if receipt.get("status") != "PASS":
        raise ValueError("Cohort admission audit needs a successful original recovery receipt")
    return cells


def _raw_records(database, expected):
    payload = database.read_bytes()
    if sha256(payload).hexdigest() != expected:
        raise ValueError("Historical candidate SQLite differs from the exact recovery receipt")
    return {row["candidate_id"]: row for row in recovered_cohort_records(payload)}


def _keys(cells):
    return {key for key, row in cells.items() if any(row[field] for field in (
        "original_anchor_ids", "candidate_text_evidence", "candidate_government_point",
    ))}


def _display(directory, build):
    if directory is None:
        return {}, set(), None
    path = directory / "census_display.json"
    payload, digest = _load(path)
    receipt, pin = _load(directory / "display_package_receipt.json")
    if (receipt.get("status") != "PASS" or receipt.get("build_receipt_sha256") != build.receipt_sha
            or receipt["files"].get(path.name) != digest or payload["release_id"] != receipt["release_id"]):
        raise ValueError("Cohort display was not verified for the requested candidate build")
    matches = {}
    visible_keys = set()
    for entry in payload["review_only"]:
        context = entry["context"]
        if context.get("display_value") and context.get("census_column_id") and context.get("candidate_id"):
            matches[(entry["project_id"], context["census_column_id"], context["candidate_id"])] = entry
            visible_keys.add((entry["project_id"], context["census_column_id"]))
    for identity, entry in payload["facts"].items():
        if entry["field_id"] == "forecast_product_and_basis":
            matches[(entry["project_id"], "product_output", identity)] = entry
            visible_keys.add((entry["project_id"], "product_output"))
    return matches, visible_keys, pin


def _study_reviews(path, records, recovery, build_sha):
    if path is None:
        return {}, None
    review, digest = _load(path)
    if (review.get("status") != "PASS" or review.get("database_sha256") != recovery["database_sha256"]
            or review.get("source_manifest_sha256") != recovery["source_manifest_sha256"]
            or review.get("governed_build_receipt_sha256", build_sha) != build_sha):
        raise ValueError("Statement review does not match the recovered SQLite, source manifest and current build")
    expected = {(r["project_id"], r["source_sha256"], r["physical_page"], r["row_anchor"]["locator"])
                for r in records.values()}
    by_row = {}
    for row in review["records"]:
        key = row["project_id"], row["source_sha256"], row["physical_page"], row["row_locator"]
        if key not in expected or key in by_row:
            raise ValueError("Statement evidence is detached from the recovered source row")
        by_row[key] = row
    return by_row, digest


def _criteria(column):
    result = set()
    if column in COLUMNS.values():
        result.add("R1")
    if column.split("_", 1)[0] in {"Pr6O11", "Nd2O3", "Tb4O7", "Dy2O3"}:
        result.add("S1")
    if column in _DERIVED_S1:
        result.add("S1")
    return sorted(result)


def _criterion_receipt(current, cell, shas, formal):
    criteria = {}
    for criterion in _criteria(cell["column"]):
        item = current.decision_inputs["criteria_by_project"][cell["project_id"]][criterion]
        joined = shas & {line["source_sha256"] for line in item["lineage"]}
        matched = item["state"] == "COMPARABLE" and bool(joined) and formal["status"] == "PASS"
        criteria[criterion] = {"status": "PASS" if matched else "BLOCKED",
                               "state": item["state"], "reason": item["reason"], "joined_sha256": sorted(joined)}
    if not criteria:
        return _purpose({}, "NOT_APPLICABLE")
    if all(item["status"] == "PASS" for item in criteria.values()):
        return {**_purpose({}, "PASS"), "criteria": criteria}
    checks = dict(formal["checks"])
    checks["MCDA"] = _check("BLOCKED", "NO_MATCHING_COMPARABLE_CRITERION_LINEAGE",
                           policy_version=current.decision_inputs["policy_version"])
    return {**_purpose(checks, "PASS"), "criteria": criteria}


def _numeric_role(column, row):
    if expected := _RESOURCE_COLUMNS.get(column):
        return expected == row["variable"]
    oxide = column.split("_", 1)[0]
    return "_氧化" in column and (row.get("chemical_basis") or "").casefold() == oxide.casefold()


def _native_checks(cell, row, review):
    direct = _numeric_role(cell["column"], row)
    checks = {
        "ORIGINAL": _check("PASS", "EXACT_ORIGINAL_TOKEN_ANCHOR"),
        "CUTOFF": _check("PASS", "APPROVED_EDITION_DECISION_LINK",
                         decision_id=row["temporal_decision_id"], policy_version=TEMPORAL_POLICY_VERSION)
        if row["source_capture_sha256"] else _check("BLOCKED", "EXACT_SAME_EDITION_PUBLIC_PROOF_UNBOUND"),
        "COLUMN_ROLE": _check("PASS", "ORIGINAL_HEADER_AND_UNIT_FOR_CENSUS_FIELD")
        if direct else _check("BLOCKED", "NO_DIRECT_VALUE_ROLE_FOR_TARGET_FIELD"),
        "PRECISION": _check("PASS", "ORIGINAL_TOKEN_ROUNDING_INTERVAL", bounds=row["raw_rounding_interval"])
        if row.get("raw_rounding_interval") else _check("BLOCKED", "PRINTED_PRECISION_UNBOUND"),
        "SCOPE": _check("BLOCKED", "TABLE_ROW_PROJECT_RESOURCE_SCOPE_UNBOUND"),
    }
    fields = {"SCOPE": "SCOPE", "JORC_CATEGORY": "JORC_CATEGORY", "ESTIMATE_DATE": "ESTIMATE_DATE",
              "CUTOFF": "RESOURCE_CUTOFF", "MATERIAL_BASIS": "MATERIAL_BASIS",
              "CHEMICAL_BASIS": "CHEMICAL_BASIS", "CONFLICT": "CONFLICT"}
    observed = next((item for item in review.get("observations", ())
                     if item["observation_id"] == row["candidate_id"]), {})
    provided = {**review.get("checks", {}), **observed.get("checks", {})}
    for source, target in fields.items():
        result = provided.get(source, {})
        if result.get("status") in _PENDING | {"PASS", "NOT_APPLICABLE"}:
            locators = [proof["locator"] if isinstance(proof, dict) else proof
                        for proof in result.get("proof", ())]
            checks[target] = _check(result["status"], result["reason"], proof_locators=locators)
        elif target not in checks:
            checks[target] = _check("NOT_RUN", "GOVERNED_STATEMENT_CHECK_NOT_EXECUTED")
    matches = observed.get("governed_matches", ())
    if direct:
        checks["ORIGINAL"]["governed_observation_ids"] = sorted(match["observation_id"] for match in matches
            if match["outcome"] == "VALIDATED" and match["selected_for_census"])
    conflicts = [match["reason"] for match in matches if match["outcome"] == "SCIENTIFIC_CONFLICT"]
    if conflicts:
        checks["CONFLICT"] = _check("FAIL", "EXACT_CELL_HAS_GOVERNED_SCIENTIFIC_CONFLICT", reasons=conflicts)
    return checks


def _text_checks(text):
    decision = text["temporal_decision"]
    status = {"ELIGIBLE": "PASS", "CONFLICT": "FAIL", "INELIGIBLE": "FAIL"}.get(decision["status"], "BLOCKED")
    return {
        "ORIGINAL": _check("PASS", "EXACT_ORIGINAL_QUOTE_ANCHOR"),
        "CUTOFF": _check(status, decision["reason"],
                         decision_id=decision["decision_id"], policy_version=decision["policy_version"]),
        "COLUMN_ROLE": _check("BLOCKED", "ORIGINAL_QUOTE_REQUIRES_TYPED_ATTRIBUTE_ASSERTION"),
        "SCOPE": _check("BLOCKED", "ATTRIBUTE_SUBJECT_UNBOUND"),
        "CONFLICT": _check("NOT_RUN", "TYPED_ATTRIBUTE_CONFLICT_ASSESSMENT_NOT_EXECUTED"),
    }


def _geography_checks(point):
    exact = point["comparison"] == "MATCH_AT_HISTORICAL_PRECISION"
    return {
        "ORIGINAL": _check("PASS" if exact else "FAIL", point["comparison"]),
        "CUTOFF": _check("BLOCKED", "NATIVE_FEATURE_CUTOFF_ELIGIBILITY_NOT_ESTABLISHED"),
        "COLUMN_ROLE": _check("PASS", "NATIVE_POINT_COORDINATE_WITH_RETAINED_ROLE",
                              location_role=point["location_role"], crs=point["capture_crs"]),
        "SCOPE": _check("BLOCKED", "HISTORICAL_ID_REPLAY_REQUIRES_APPROVED_CURRENT_PROJECT_FEATURE_BINDING"),
        "PRECISION": _check("PASS" if exact else "FAIL", point["comparison"]),
    }


def _paths(cell, raw, review, direct, updates):
    project, column = cell["project_id"], cell["column"]
    hinted = set(cell["original_anchor_ids"])
    for candidate in sorted(hinted | direct.get((project, column), set())):
        row = raw[candidate]
        sha, locator = row["source_sha256"], row["row_anchor"]["locator"]
        if row["project_id"] != project or (candidate in hinted and sha not in cell["source_sha256"]):
            raise ValueError("Census route references a candidate from an unrelated Project or source")
        checks = _native_checks(cell, row, review.get((project, sha, row["physical_page"], locator), {}))
        yield "NUMERIC", sha, [row["value_anchor"]["locator"]], candidate, checks
    if text := cell["candidate_text_evidence"]:
        sha = text["source_sha256"]
        yield ("TEXT", sha, [anchor["locator"] for anchor in text["anchors"]], None,
               {**_text_checks(text), **updates.get(("text", (project, column), sha), {})})
    if point := cell["candidate_government_point"]:
        sha = point["source_sha256"]
        yield ("GEOGRAPHY", sha, [point["historical_locator"]], None,
               {**_geography_checks(point), **updates.get(("geography", (project, column), sha), {})})


def _selected_description(kind, sha, locators, checks, cell):
    is_description = kind == "TEXT" or (kind == "GEOGRAPHY" and cell.get("value_origin") in _GEOGRAPHY_ORIGINS)
    if (not is_description or cell.get("evidence_state") != "VALIDATED_DESCRIPTIVE" or cell["source_sha256"] != sha
            or not cell["selection_id"]):
        return False
    proof = checks["COLUMN_ROLE"]
    return cell["locator"] in locators or cell["selection_id"] == proof.get("selection_id")


def _matched_forecast(display, project, column_id, path):
    kind, sha, _, _, checks = path
    if kind != "TEXT" or column_id != "product_output":
        return ()
    ids = checks["COLUMN_ROLE"].get("forecast_fact_ids", ())
    return tuple(ids) if all(
        display.get((project, column_id, identifier), {}).get("source_sha256") == sha
        for identifier in ids
    ) else ()


def _route_state(path, archived, visible, forecast=()):
    kind, sha, locators, candidate, checks = path
    selection = archived["selection_id"]
    derived = json.loads(archived["metadata_evidence"])["derived_value_id"] if kind == "FORMAL_DERIVATION" else None
    anchors = archived["locator"].split("; ")
    observed = archived.get("observation_id") in checks.get("ORIGINAL", {}).get("governed_observation_ids", ())
    authorized = (archived["value_origin"] in FORMAL_CENSUS_ORIGINS and bool(selection or derived)
                  and archived["source_sha256"] == sha
                  and (observed or any(locator == archived["locator"] or locator in anchors for locator in locators)))
    descriptive = _selected_description(kind, sha, locators, checks, archived)
    selection_check = _check("NOT_RUN", "NO_EXACT_RELEASE_SELECTION_FOR_THIS_ROUTE")
    if descriptive or forecast:
        reason = "DESCRIPTIVE_SELECTION_CENSUS_DISPLAY_ONLY" if descriptive else "VERIFIED_FORECAST_CENSUS_DISPLAY_ONLY"
        selection_check = _check("BLOCKED", reason)
    formal = _purpose({}, "PASS") if authorized else _purpose({
        **checks, "SELECTION": selection_check,
    }, "PASS")
    # A display record binds the exact same evidence and column. Occupied Census
    # cells mask this overlay and their incumbent evidence remains untouched.
    published = visible and visible["source_sha256"] == sha and visible["locator"] in locators
    if published:
        display = _purpose({}, "PRESENT" if archived["value_state"] == "UNKNOWN" else "EVIDENCE_ONLY")
    elif authorized or descriptive or forecast:
        display = _purpose({}, "PRESENT")
    else:
        relevant = ("ORIGINAL", "CUTOFF", "COLUMN_ROLE", "SCOPE", "CONFLICT")
        display = _purpose({**{key: checks[key] for key in relevant if key in checks},
                            "DISPLAY": _check("NOT_RUN", "NO_MATCHING_SOURCE_VERIFIED_DISPLAY_FACT")}, "PASS")
    result = {"kind": kind, "source_sha256": sha, "locators": locators, "candidate_id": candidate,
              "display": display, "formal": formal, "selection_id": selection if authorized else None}
    if descriptive:
        result["display_selection_id"] = selection
    if authorized and derived:
        result["derived_value_id"] = derived
    if forecast:
        result["display_fact_ids"] = list(forecast)
    return result


def _best(routes, name):
    if not routes:
        return _purpose({"ORIGINAL": _check("NOT_RUN", "NO_BINARY_EVIDENCE_ROUTE_REPRODUCED")}, "PASS")

    def rank(route):
        state = route[name]
        gate = state["first_open_gate"]
        return (len(_ORDER) if gate is None else _ORDER.index(gate), state["status"] in {"PASS", "PRESENT"})

    return max(routes, key=rank)[name]


def _governed_path(cell):
    """Expose a checked build's independently selected route alongside legacy leads."""
    if (cell["value_state"] != "PRESENT" or cell.get("temporal_status") != "ELIGIBLE"
            or not all(cell[key] for key in ("source_sha256", "locator", "scope_id", "temporal_decision_id"))):
        return None
    origin = cell["value_origin"]
    if origin in FORMAL_CENSUS_ORIGINS:
        kind = "FORMAL_DERIVATION" if origin == "FORMAL_DERIVED" else "FORMAL_SELECTION"
    elif cell["evidence_state"] == "VALIDATED_DESCRIPTIVE":
        kind = "GEOGRAPHY" if origin in _GEOGRAPHY_ORIGINS else "TEXT"
    else:
        return None
    if not (cell["selection_id"] or kind == "FORMAL_DERIVATION" and cell["formula_sha256"]):
        return None
    checks = {
        "ORIGINAL": _check("PASS", "GOVERNED_BUILD_EXACT_SOURCE_LINEAGE"),
        "CUTOFF": _check("PASS", "GOVERNED_BUILD_TEMPORAL_DECISION", decision_id=cell["temporal_decision_id"]),
        "COLUMN_ROLE": _check("PASS", "GOVERNED_BUILD_PURPOSE_SPECIFIC_ADMISSION", selection_id=cell["selection_id"]),
        "SCOPE": _check("PASS", "GOVERNED_BUILD_SCOPE_LINEAGE", scope_id=cell["scope_id"]),
    }
    return kind, cell["source_sha256"], [cell["locator"]], None, checks


_FROZEN_QUOTE = re.compile(r"PDF page ([1-9][0-9]*), native whitespace-folded characters ([0-9]+)-([0-9]+)")


def _archived_locator_check(source, locators, assets, cache):
    if assets is None or not SHA256.fullmatch(source) or not locators:
        return _check("BLOCKED", "FIXED_ORIGINAL_ROUTE_NOT_REPRODUCED_ON_PINNED_INPUTS")
    pdf = assets / (source + ".pdf")
    positions = [_FROZEN_QUOTE.fullmatch(locator) for locator in locators]
    if not pdf.is_file() or not all(positions):
        return _check("BLOCKED", "FIXED_ORIGINAL_ROUTE_NOT_REPRODUCED_ON_PINNED_INPUTS")
    try:
        coordinates = [tuple(map(int, match.groups())) for match in positions]
        document = cache.pdf(pdf.read_bytes(), source, max(page for page, _, _ in coordinates))
        for page, start, end in coordinates:
            normalized = " ".join(document.locate(page).text.split())
            if not 0 <= start < end <= len(normalized):
                raise ValueError("Archived quote coordinates are outside the verified original")
    except (OSError, DocumentError, ValueError):
        return _check("BLOCKED", "FIXED_ORIGINAL_SHA_OR_QUOTE_LOCATOR_NOT_REPRODUCED")
    return _check("PASS", "FIXED_ORIGINAL_SHA_AND_NATIVE_QUOTE_LOCATORS_REPRODUCED", proof_locators=locators)


def _unrecovered_fixed_paths(row, assets, cache):
    for route in row.get("routes", ()):
        source, locators = route["source_sha256"], route["locators"]
        original = _archived_locator_check(source, locators, assets, cache)
        yield route["kind"], source, locators, route.get("candidate_id"), {
            "ORIGINAL": original,
            "CUTOFF": _check("BLOCKED", "PUBLIC_DATE_UNPROVEN"),
            "COLUMN_ROLE": _check("NOT_RUN", "NO_VALIDATED_ACTIVE_ROUTE_FOR_FROZEN_ORIGINAL"),
        }


def _marker_targets(row):
    sources = row.get("v2_source_sha256", ())
    page, markers = row.get("v2_page", ""), row.get("v2_markers", ())
    if len(sources) == 1 and page.isdecimal() and int(page) > 0 and markers:
        yield sources[0], int(page), markers
    locator = row.get("v2_locator", "")
    if not locator.startswith("{"):
        return
    try:
        documents = json.loads(locator).get("documents", {})
    except json.JSONDecodeError:
        return
    for document in documents.values():
        if document.get("sha256") in sources:
            for item in document.get("pages", ()):
                native_page, quotes = item["page"], item["markers"]
                if type(native_page) is int and native_page > 0 and quotes:
                    yield document["sha256"], native_page, quotes


def _marker_groups(fixed_keys):
    groups = defaultdict(list)
    for key, row in fixed_keys.items():
        for digest, page, markers in _marker_targets(row):
            groups[digest].append((key, page, markers))
    return groups


def _marker_body(store, digest, historical_assets):
    if store.path(digest).is_file():
        return store.read(digest)
    if historical_assets is not None:
        for archive in (historical_assets / "assets" / digest, historical_assets / digest,
                        historical_assets / f"{digest}.pdf"):
            if archive.is_file():
                return archive.read_bytes()
    raise DocumentError("MISSING", "EXACT_PDF_BYTES_UNAVAILABLE")


def _marker_temporal(store, manifest, digest, body, editions):
    verified = CheckedSourceBody(store, digest, body)
    projects = {}
    for edition in editions:
        if not store.path(digest).is_file() or edition["integrity"] != "EXACT_SHA":
            continue
        verdict = verify_source_edition(edition, verified, manifest["cutoff"], ZoneInfo(manifest["timezone"]))
        for project in edition["project_ids"]:
            if project not in projects or verdict["status"] == "ELIGIBLE":
                projects[project] = verdict
    return projects


def _marker_anchors(document, digest, page, markers):
    normalized = " ".join(document.locate(page).text.split())
    if not normalized:
        return [], _check("BLOCKED", "NATIVE_TEXT_UNAVAILABLE_ON_ARCHIVED_PAGE")
    quotes = tuple(dict.fromkeys(" ".join(mark.split()) for mark in markers if mark.strip()))
    if not quotes:
        return [], _check("BLOCKED", "NO_USABLE_ARCHIVED_MARKER")
    if any(quote not in normalized for quote in quotes):
        return [], _check("BLOCKED", "ARCHIVED_MARKER_MISMATCH_ON_EXACT_NATIVE_PAGE",
                          matched_markers=sum(quote in normalized for quote in quotes), expected_markers=len(quotes))
    try:
        anchors = [bind_native_quote(document, f"archived-marker-{digest}", page, quote, "ARCHIVED_CENSUS_MARKER").locator
                   for quote in quotes]
    except DocumentError:
        blocks = [block for block in document.blocks(page)
                  if all(quote in " ".join(block.text.split()) for quote in quotes)]
        if len(blocks) != 1:
            return [], _check("BLOCKED", "ARCHIVED_MARKERS_PRESENT_BUT_LOCATOR_AMBIGUOUS",
                              matched_markers=len(quotes))
        anchor = bind_native_quote(document, f"archived-marker-{digest}", page, blocks[0].text, "ARCHIVED_CENSUS_MARKER")
        anchors = [anchor.locator]
    return anchors, _check("PASS", "ARCHIVED_MARKERS_REBOUND_TO_EXACT_NATIVE_PAGE", proof_locators=anchors)


def _historical_marker_paths(fixed_keys, manifest, store, historical_assets, cache=None):
    editions = defaultdict(list)
    for entry in manifest["editions"]:
        if entry["kind"] == "pdf":
            editions[entry["sha256"]].append(entry)
    paths, readback = defaultdict(list), Counter()
    groups = _marker_groups(fixed_keys)
    readback["unique_target_pdfs"] = len(groups)
    for digest, targets in sorted(groups.items()):
        try:
            body = _marker_body(store, digest, historical_assets)
            document = (cache if cache is not None else DocumentCache()).pdf(body, digest)
            decisions = _marker_temporal(store, manifest, digest, body, editions[digest])
        except (OSError, DocumentError, IntegrityError) as error:
            for key, page, _ in targets:
                paths[key].append(("EXACT_ARCHIVED_MARKER", digest, [], None, {
                    "ORIGINAL": _check("BLOCKED", str(error), physical_page=page),
                }))
            continue
        readback["decoded_pdfs"] += 1
        readback["decoded_physical_pages"] += len(document.pages)
        readback["targeted_physical_pages"] += len({page for _, page, _ in targets})
        for key, page, markers in targets:
            try:
                anchors, original = _marker_anchors(document, digest, page, markers)
            except DocumentError as error:
                anchors, original = [], _check("BLOCKED", str(error))
            decision = decisions.get(key[0])
            if decision:
                state = {"ELIGIBLE": "PASS", "INELIGIBLE": "FAIL", "CONFLICT": "FAIL"}.get(decision["status"], "BLOCKED")
                cutoff = _check(state, decision["reason"], decision_id=decision.get("decision_id"))
            else:
                cutoff = _check("BLOCKED", "SAME_EDITION_TEMPORAL_PROOF_OR_PROJECT_BINDING_UNPROVEN")
            paths[key].append(("EXACT_ARCHIVED_MARKER", digest, anchors, None, {
                "ORIGINAL": {**original, "physical_page": page},
                "CUTOFF": cutoff,
                "COLUMN_ROLE": _check("BLOCKED", "EXACT_MARKER_REQUIRES_PURPOSE_SPECIFIC_ROLE_AND_SCOPE"),
            }))
    readback["distinct_cells"] = len(paths)
    return paths, dict(readback)


def _audit_rows(cells, raw, review, baseline, current, old_display, display, updates, numeric, fixed_keys=None,
                archived_assets=None, marker_paths=None):
    direct = defaultdict(set)
    for candidate, row in raw.items():
        if column := COLUMNS.get(row["variable"]):
            direct[row["project_id"], column].add(candidate)
    recovered_keys = _keys(cells)
    keys = recovered_keys | direct.keys()
    if fixed_keys is not None:
        keys = fixed_keys.keys()
        new_display = {(project, column) for project, column, _ in display}
    cache = DocumentCache()
    for key in sorted(keys):
        cell, before, after = cells[key], baseline.census[key], current.census[key]
        paths = list(_paths(cell, raw, review, direct, updates))
        if not paths and fixed_keys is not None:
            paths.extend(_unrecovered_fixed_paths(fixed_keys[key], archived_assets, cache))
        if marker_paths is not None:
            paths.extend(marker_paths.get(key, ()))
        if fixed_keys is not None and (selected := _governed_path(after)) is not None:
            paths.append(selected)
        routes = [
            _route_state(path, after, display.get((key[0], after["column_id"], path[3])),
                         _matched_forecast(display, key[0], after["column_id"], path))
            for path in paths
        ]
        previous = (key[0], before["column_id"]) in old_display
        display_result, formal = _best(routes, "display"), _best(routes, "formal")
        incumbent = before["value_state"] != "UNKNOWN" or previous
        result = {
            "project_id": key[0], "column": key[1], "column_id": after["column_id"],
            "historical_candidate_cell": (key in recovered_keys if fixed_keys is None
                                          else fixed_keys[key].get("historical_candidate_cell", key in recovered_keys)),
            "historical_method": cell["historical_method"], "baseline_display_blank": not incumbent,
            "incumbent": {
                "before": before["data_role"], "after": after["data_role"],
                "current_value_state": after["value_state"], "current_reason": after["reason"],
            },
            "display": {k: v for k, v in display_result.items() if k != "checks"},
            "formal": {k: v for k, v in formal.items() if k != "checks"},
            "mcda": _criterion_receipt(current, after, {route["source_sha256"] for route in routes}, formal),
            "newly_displayed": not incumbent and display_result["status"] == "PRESENT",
            "routes": routes,
        }
        if assessment := numeric.get(key):
            result["numeric_assessment"] = assessment
        if fixed_keys is not None:
            result["checked_projection"] = {
                **{axis: {name: record[name] for name in (
                    "value", "value_state", "value_origin", "evidence_state", "source_sha256", "selection_id",
                    "locator", "temporal_decision_id", "scope_id", "rules_sha256", "formula_id", "formula_sha256",
                )} for axis, record in (("before", before), ("after", after))},
                "reported_display_before": previous,
                "reported_display_after": (key[0], after["column_id"]) in new_display,
            }
        yield result


def _attach_native_reread(result, fixed_keys, current, audit_originals, profile, historical_assets, cache, ocr_model):
    from .cohort_reread import reread_cohort
    from .registry import load_profile

    if fixed_keys is None or audit_originals is None or any("family" not in row for row in fixed_keys.values()):
        raise ValueError("A native reread needs the classified work cohort and exact source inputs")
    settings = load_profile(profile)
    manifest, pin = _load(audit_originals[0])
    artifacts = current.receipt["input_artifacts"]
    if artifacts["profile"] != settings.sha256 or artifacts["sources"] != pin:
        raise ValueError("Native reread profile or source differs from the checked build")
    store = ContentStore(audit_originals[1])
    attempts, summary = reread_cohort(fixed_keys, manifest, settings,
                                      lambda digest: _marker_body(store, digest, historical_assets), cache,
                                      OCRConfig(ocr_model) if ocr_model is not None else None)
    result["native_reread"] = {"profile_sha256": settings.sha256, "manifest_sha256": pin, **summary}
    for row in result["cells"]:
        row["native_reread"] = attempts[row["project_id"], row["column"]]


def audit_cohort_admission(*, recovery, database, baseline_recovery, baseline_build, current_build,
                           baseline_display=None, current_display=None, statement_review=None,
                           route_reviews=(), numeric_review=None, baseline_audit=None, fixed_cohort=None,
                           fixed_historical_assets=None, audit_originals=None, reread_profile=None, reread_ocr_model=None):
    """Account for every recoverable cell using immutable inputs, without writing selections."""
    old, old_hash = _load(baseline_recovery)
    receipt, receipt_hash = _load(recovery)
    old_cells, cells = _indexed_cells(old), _indexed_cells(receipt)
    baseline, current = ResearchBuild.load(baseline_build), ResearchBuild.load(current_build)
    if (set(old_cells) != set(cells) or set(cells) != set(baseline.census) or set(cells) != set(current.census)
            or old["cutoff"] != receipt["cutoff"] or old["timezone"] != receipt["timezone"]
            or any(b.decision_inputs["research_cutoff"] != receipt["cutoff"] for b in (baseline, current))):
        raise ValueError("Recovery and research comparison must share exact axes and research cutoff")
    raw = _raw_records(database, receipt["database_sha256"])
    review, review_hash = _study_reviews(statement_review, raw, receipt, current.receipt_sha)
    _, before, before_hash = _display(baseline_display, baseline)
    after, _, after_hash = _display(current_display, current)
    updates, route_pins = route_evidence(route_reviews, cells=cells, recovery_sha=receipt_hash,
                                         build_sha=current.receipt_sha)
    numeric, numeric_pin = numeric_evidence(numeric_review, cells=cells, recovery_sha=receipt_hash,
                                            database_sha=receipt["database_sha256"], build_sha=current.receipt_sha)
    fixed_keys = None
    marker_paths = None
    marker_manifest_sha = None
    reread_cache = DocumentCache() if reread_profile is not None else None
    if (fixed_historical_assets is not None or audit_originals is not None) and fixed_cohort is None:
        raise ValueError("Fixed original assets require a fixed Census cohort")
    if fixed_cohort is not None:
        frozen, fixed_sha = _load(fixed_cohort)
        fixed_keys = {(row["project_id"], row["column"]): row for row in frozen["cells"]}
        if len(fixed_keys) != len(frozen["cells"]) or not fixed_keys.keys() <= cells.keys():
            raise ValueError("Frozen cohort must contain unique known Census axes")
    if audit_originals is not None:
        manifest, marker_manifest_sha = _load(audit_originals[0])
        if marker_manifest_sha != receipt["source_manifest_sha256"]:
            raise ValueError("Marker replay requires the exact current recovery source manifest")
        marker_paths, marker_cost = _historical_marker_paths(fixed_keys, manifest, ContentStore(audit_originals[1]),
                                                            fixed_historical_assets, reread_cache)
    rows = list(_audit_rows(cells, raw, review, baseline, current, before, after, updates, numeric, fixed_keys,
                            fixed_historical_assets, marker_paths))
    lost = sorted(_keys(old_cells) - _keys(cells))
    gained = sorted(_keys(cells) - _keys(old_cells))
    changed_routes = sorted(key for key in _keys(old_cells) & _keys(cells) if old_cells[key] != cells[key])
    counts = {purpose: dict(Counter(row[purpose]["first_open_gate"] or row[purpose]["status"] for row in rows))
              for purpose in ("display", "formal", "mcda")}
    historical_rows = [row for row in rows if row["historical_candidate_cell"]]
    historical_counts = {
        purpose: dict(Counter(row[purpose]["first_open_gate"] or row[purpose]["status"] for row in historical_rows))
        for purpose in counts
    }
    result = {
        "schema": SCHEMA, "status": "PASS", "cutoff": receipt["cutoff"], "timezone": receipt["timezone"],
        "input_sha256": {"baseline_recovery": old_hash, "recovery": receipt_hash, "candidate_sqlite": receipt["database_sha256"],
                         "baseline_build": baseline.receipt_sha, "current_build": current.receipt_sha,
                         "baseline_display": before_hash, "current_display": after_hash, "statement_review": review_hash},
        "policy_versions": {"temporal": TEMPORAL_POLICY_VERSION, "decision": current.decision_inputs["policy_version"],
                            "census_projection_sha256": current.receipt["census_projection_policy_sha256"]},
        "coverage": {"axes": len(cells), "baseline_candidates": len(_keys(old_cells)), "candidates": len(historical_rows),
                     "candidate_projects": len({r["project_id"] for r in historical_rows}),
                     "native_additional_cells": len(rows) - len(historical_rows),
                     "baseline_display_blank": sum(r["baseline_display_blank"] for r in historical_rows),
                     "newly_displayed": sum(r["newly_displayed"] for r in rows),
                     "new_display_projects": len({r["project_id"] for r in rows if r["newly_displayed"]})},
        "baseline_candidate_difference": {"lost": lost, "gained": gained, "changed_routes": changed_routes},
        "first_open_gate_counts": historical_counts, "all_routes_first_open_gate_counts": counts, "cells": rows,
    }
    if route_pins or numeric_pin:
        result["evidence_reviews"] = {"route": route_pins, "numeric": numeric_pin}
    if fixed_keys is not None:
        result["input_sha256"]["fixed_cohort"] = fixed_sha
        result["coverage"]["fixed_cohort_cells"] = len(fixed_keys)
    if marker_paths is not None:
        result["input_sha256"]["archived_marker_manifest"] = marker_manifest_sha
        result["archived_marker_readback"] = dict(Counter(
            route[4]["ORIGINAL"]["reason"] for routes in marker_paths.values() for route in routes
        ))
        result["archived_marker_workload"] = marker_cost
    if baseline_audit is not None:
        result["gate_comparison"] = compare_funnels(baseline_audit, result)
    if reread_profile is not None:
        _attach_native_reread(result, fixed_keys, current, audit_originals, reread_profile,
                              fixed_historical_assets, reread_cache, reread_ocr_model)
    elif reread_ocr_model is not None:
        raise ValueError("OCR candidates require an exact original reread profile")
    return result
