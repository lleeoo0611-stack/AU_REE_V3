"""Run one offline iteration of the Census evidence-binding loop."""

from collections import Counter, defaultdict
from csv import DictReader, reader
from gzip import compress, decompress
from io import StringIO
import json
from pathlib import Path
import re

from .census_binding_absence import NegativeSourceSurvey, settle_proven_absence
from .census_binding_diagnostics import PRIORITY_REASONS, explain_processed, settle_missing_originals
from .census_binding_decisions import assess_rule_drafts
from .census_binding_loop import (
    AUDITED_STATES, MISSING, RULES, UNSETTLED, ablation, audit_result, audit_sample, build_decision_queue, final_binding_report,
    diagnostic_sample, prioritize_bindings, snapshot_hash, stop_check, terminal_summary, validate_terminal,
)
from .census_binding_publication import publication_inventory
from .census_binding_ocr import OCRPreviewReader, attach_ocr_previews, labelled_ocr_options
from .census_binding_recheck import replay_resource_options, screen_current_location
from .census_binding_resources import (
    BlankPageOCR, INF_FIELDS, MI_FIELDS, eligible_oxide_edition, inferred_proof, native_printed_oxide_controls,
    normalized_cerium_panel, oxide_crosscheck, oxide_panels, paired_oxide_grade_sums,
    published_magnet_residual, reported_ndpr_group,
)
from .census_display import standard_coverage
from .census_display_evidence import checked_source_bytes, display_temporal
from .census_display_exports import as_json, digest, write_candidate
from .census_display_standard import cell, entry
from .census_field_binding import FIELD_RULES, newest_binding, resolve_binding
from .census_government_requery import requery_options, review_requery_titles
from .census_resource_review import apply_mre_absence, assess_mre, audit_reviewed_mre, stage_and_class_applicability
from .census_evidence_locations import OriginalLocationIndex, resource_attempts_from_text
from .census_ocr_worklist import candidate_image_pages, prefetch_image_pages
from .census_rule_trial_run import MODEL, display_environment
from .pdf_parse_cache import PDFParseCache
from .researcher_resource_rules import INFERRED_ONLY, LABEL, OCR_LABELLED, SCOPE, publication_bound
from .sources import IntegrityError

ARTIFACT = "census_field_binding_loop.json.gz"
TRIAL = "census_evidence_rule_trial.json.gz"
PRIOR_LEDGER = "census_researcher_rebinding_r318.json.gz"
PRIOR_HASHES = "round_summary_r319.json"
KEYWORDS = "census_binding_keywords_v1.json"
ABSENCE_KEYWORDS = "census_binding_absence_keywords_v1.json"
_CENSUS_FILES = ("manifest.json", "census.json", "formal_verification.csv", "migration.csv.gz", TRIAL)
SEED = 20261210
_OXIDE_FIELDS = frozenset(f"el_{species}" for species in "la2o3 ceo2 pr6o11 nd2o3 sm2o3 eu2o3 gd2o3 tb4o7 "
                           "dy2o3 ho2o3 er2o3 tm2o3 yb2o3 lu2o3 y2o3".split())
_LINE = re.compile(r"\bline (\d+)")


def _open_baseline(root, baseline):
    docs = root / "docs/research"
    previous = json.loads((docs / PRIOR_HASHES).read_bytes())
    hashes = previous["verification"]["dual_cold_replays"]["artifacts"]
    files = {name: checked_source_bytes(baseline / name, hashes[name]) for name in _CENSUS_FILES}
    files["researcher_rebinding.json.gz"] = checked_source_bytes(docs / PRIOR_LEDGER, hashes["researcher_rebinding.json.gz"])
    board, parent = (json.loads(files[name]) for name in ("census.json", "manifest.json"))
    if board["candidate_id"] != previous["candidate_id"] or parent["candidate_id"] != previous["candidate_id"]:
        raise ValueError("The binding loop requires the immutable R319 baseline")
    trial = json.loads(decompress(files[TRIAL]))
    cohort = { (item["project_id"], item["column_id"]): item for item in trial["cells"] if not item["selected"] }
    if len(cohort) != 1836 or len(board["projects"]) != 93 or len(board["columns"]) != 45:
        raise ValueError("Unexpected R320 fixed Census cohort")
    return files, board, parent, trial, cohort


def _original_window(document, page, locator, quote):
    lines = document.pages[page - 1].splitlines()
    if match := _LINE.search(locator or ""):
        number = int(match[1])
        if 1 <= number <= len(lines):
            return " ".join(" ".join(lines[max(0, number - 7):number + 5]).split())
    if quote and page:
        flattened = " ".join(document.pages[page - 1].split())
        offset = flattened.find(" ".join(quote.split()))
        if offset >= 0:
            return flattened[max(0, offset - 230):offset + len(quote) + 230]
    return " ".join((quote or "").split())


def _nearby_layout(document, page, locator):
    if match := _LINE.search(locator or ""):
        number = int(match[1])
        return document.pages[page - 1].splitlines()[max(0, number - 5):number + 5]
    return []


def _preceding_context(document, page, locator):
    if match := _LINE.search(locator or ""):
        number = int(match[1])
        return " ".join(" ".join(document.pages[page - 1].splitlines()[max(0, number - 7):number - 1]).split())
    return ""


def _proof_of_attempt(indexed, survey):
    if not (indexed.get("sha256") and indexed.get("page") and indexed.get("quote")):
        return None
    document = survey.document(indexed["sha256"])
    page = indexed["page"]
    if document is None or not 1 <= page <= len(document.pages):
        return None
    return document if survey.witness(indexed["sha256"], page, indexed["quote"]) else None


def _field_attempt(field, original, project, editions, survey, qualified, cutoff, registry=None):
    rule = FIELD_RULES[field]
    output = {**original, "rule_id": rule, "clause": None, "binding_detail": ""}
    if field == "coordinates":
        output["candidate_value"] = None
    edition = editions.get(original.get("sha256"))
    if edition is None or not (native := _proof_of_attempt(original, survey)):
        return {**output, "blocking_reason": "SOURCE_VERSION_UNBOUND"}
    stamp = display_temporal(qualified, edition)
    clock = publication_bound(stamp, cutoff)
    if not clock:
        return {**output, "blocking_reason": "PUBLICATION_DATE_UNBOUND", "temporal_check": stamp.to_dict() if stamp else None}
    window = _original_window(native, original["page"], original.get("locator"), original["quote"])
    page, locator = original["page"], original.get("locator")
    structured, blocker = resolve_binding(field, original["quote"], window, project, edition, clock["publication_sort_day"],
                                          cover=" ".join(native.pages[0].split())[:1300], lines=_nearby_layout(native, page, locator),
                                          preceding=_preceding_context(native, page, locator), registry=registry,
                                          is_title=page == 1 and bool((line := _LINE.search(locator or "")) and int(line[1]) <= 14))
    if structured is None:
        detail = "VOCABULARY_UNMATCHED" if blocker == "FIELD_BINDING_UNBOUND" and rule == FIELD_RULES["deposit_type"] else ""
        return {**output, **clock, "blocking_reason": blocker, "binding_detail": detail}
    if structured.get("table_row"):
        output["quote"] = structured["table_row"]
        window = structured["table_header"] + "\n" + window
    return {**output, **clock, "clause": structured, "blocking_reason": "", "context_quote": window,
            "candidate_value": structured["value"], "source_url": edition.get("final_url") or edition.get("url")}


def _entry_from_clause(field, proof, reg):
    clause = dict(proof["clause"])
    value = clause.pop("value")
    role = "ENGINEERING_PLAN" if field == "planned_start" else "FORECAST" if field == "forecast_annual_output" else (
        "ORIGINAL_TENEMENT_REFERENCE" if field == "tenements" else
        "PUBLISHED_MILESTONE" if field == "latest_study" else "SOURCE_EVIDENCE"
    )
    metadata = {"researcher_rule_id": proof["rule_id"], "binding_basis": clause["binding_basis"],
                "temporal_decision_id": proof["temporal_decision_id"], "context_quote": proof["context_quote"],
                "published_at_upper_bound": proof.get("published_at_upper_bound")}
    original = {key: proof.get(key) for key in ("sha256", "page", "locator", "quote", "published_at", "read_method")}
    original.update(url=proof["source_url"], metadata=metadata)
    if "title_witnesses" in clause:
        metadata["title_witnesses"] = clause["title_witnesses"]
        metadata["status_basis"] = "reported_identifiers_only"
    if field == "coordinates":
        clause["geometry_role"] = "ISSUER_REPORTED_PROJECT_POSITION"
        metadata.update({name: clause[name] for name in ("datum", "transformation", "native_coordinates")})
    if field == "latest_study":
        clause["context"] = {"stage": clause["code"]}
    return entry(value, role, original, scope=reg.name, statement_date=proof.get("published_at") or "", **clause)


def _resource_attempts(project, reg, editions, survey, qualified, fields):
    found = defaultdict(list)
    magnets = project["cells"]["magnet_reo"]["entries"]
    if "ndpr" in fields and len(magnets) == 1 and (group := reported_ndpr_group(project["cells"], magnets[0], survey)):
        value, proof, extra = group
        check = {"status": "PASS", "magnet_crosscheck_ppm": proof["metadata"]["magnet_crosscheck_ppm"]}
        found["ndpr"].append(_derived_group_attempt(value, proof, extra, check))
    old_grade = project["cells"]["inf_treo_grade"]["entries"] + project["cells"]["mi_treo_grade"]["entries"]
    if not old_grade:
        return [], found
    controls = native_printed_oxide_controls(project, survey)
    if "el_ceo2" in fields:
        for control in controls:
            if result := normalized_cerium_panel(project, control, survey):
                value, proof, extra = result
                found["el_ceo2"].append(_derived_group_attempt(value, proof, extra, control["value_check"]))
    if "hree_dytb" in fields and (residual := _project_magnet_residual(project, survey)):
        value, proof, extra = residual
        found["hree_dytb"].append(_derived_group_attempt(value, proof, extra, proof["metadata"]["share_check"]))
    for edition in editions.values():
        if edition["kind"] != "pdf" or not (temporal := eligible_oxide_edition(edition, qualified)):
            continue
        grades = [v for v in old_grade if v["evidence"].get("sha256") == edition["sha256"] and v["raw_unit"].lower() == "ppm"]
        if len(grades) != 1:
            continue
        panels = oxide_panels(reg, edition, survey, temporal, _OXIDE_FIELDS)
        for group, values in panels.items():
            test = oxide_crosscheck(list(values.values()), grades[0]["raw_value"])
            measured = [part for _, part, _ in values.values()]
            controls.append({"project_id": reg.project_id, "sha256": group[0], "page": group[1], "scope": group[2],
                             "classification": group[3], "statement_id": group[4], "species_count": len(values),
                             "values": {field: value for field, (value, _, _) in values.items()}, "value_check": test,
                             "location": measured[0]["locator"]})
            for field, (value, proof, extra) in values.items():
                if field in fields:
                    # A passing sum is only a control until the panel has the same explicitly selected statement.
                    same = extra["statement_id"] == grades[0]["statement_id"] and extra["category"] == grades[0]["category"]
                    found[field].append({"candidate_value": value, "unit": extra.get("raw_unit"),
                                         **{k: proof.get(k) for k in ("sha256", "page", "locator", "quote", "published_at")},
                                         "read_method": ["text_layer", "table_structure"], "label_text_as_read": {
                                             "column": [extra.get("basis", "")], "row": extra.get("category", ""),
                                         },
                                         "classification": extra["category"], "scope_text": extra["scope"], "source_role": "ORIGINAL",
                                         "rule_id": SCOPE, "attempt_result": "LOCATED", "value_check": test,
                                         "blocking_reason": "" if same and test["status"] == "PASS" else "RESOURCE_STATEMENT_UNBOUND",
                                         "entry": entry(value, "AS_REPORTED_RESOURCE", proof, **extra) if same and test["status"] == "PASS" else None})
            magnet = project["cells"]["magnet_reo"]["entries"]
            if len(magnet) == 1:
                _append_grade_group_attempts(found, fields, grades[0], magnet[0], values, test, survey.document(group[0]))
    return controls, found


def _append_grade_group_attempts(found, fields, grade, magnet, values, test, original):
    for field, value, proof, extra in paired_oxide_grade_sums(original, values, grade, magnet, test):
        if field not in fields:
            continue
        found[field].append(_derived_group_attempt(value, proof, extra, test))


def _project_magnet_residual(project, survey):
    grade, magnet, ndpr = (project["cells"][field]["entries"] for field in ("inf_treo_grade", "magnet_reo", "ndpr"))
    if len(grade) == len(magnet) == len(ndpr) == 1:
        return published_magnet_residual(grade[0], magnet[0], ndpr[0], survey)


def _derived_group_attempt(value, proof, extra, test):
    return {
        **{k: proof.get(k) for k in ("sha256", "page", "locator", "quote", "published_at")},
        "candidate_value": value, "unit": extra["unit"], "classification": extra["category"],
        "scope_text": extra["scope"], "source_role": "ORIGINAL", "read_method": ["text_layer", "table_structure"],
        "label_text_as_read": {"column": [part["species"] for part in proof["metadata"]["operands"]], "row": extra["category"]},
        "value_check": test, "attempt_result": "LOCATED", "rule_id": SCOPE,
        "binding_detail": test["method"] if extra["unit"] == "%" else "MATCHED_SCOPED_GRADE_AND_MAGNET_TOTALS", "blocking_reason": "",
        "entry": entry(value, "DISPLAY_DERIVATION", proof, **extra),
    }


def _cohort_priorities(cohort, trial):
    groups = defaultdict(list)
    for key, row in cohort.items():
        groups[key[1], row["after_reason"]].append(row)
    records = []
    for (field, reason), rows in sorted(groups.items()):
        with_cas = sum(any(trial["attempt_index"][h]["attempt_result"] != "SOURCE_NOT_ACQUIRED"
                           and bool(trial["attempt_index"][h].get("sha256")) for h in item["attempts"]) for item in rows)
        records.append({"column_id": field, "blocking_reason": reason, "cells": len(rows),
                        "cells_with_cas_originals": with_cas, "locations": sum(any(
                            trial["attempt_index"][h]["attempt_result"] == "LOCATED" for h in item["attempts"]) for item in rows)})
    return records


def _mre_ledger(board, trial, named_inference):
    projects = {p["project_id"]: p for p in board["projects"]}
    result = []
    for entry1 in trial["mre_groups"]:
        pid = entry1["project_id"]
        project = projects[pid]
        accepted = {value["statement_id"] for field in ("mre_scope", *INF_FIELDS, *MI_FIELDS)
                    for value in project["cells"][field]["entries"] if value["statement_id"]}
        boxes = []
        for group in entry1["groups"]:
            rows = [row for measurements in group["classes"].values() for row in measurements]
            selected = [row["statement_id"] for row in rows if row["statement_id"] in accepted]
            if selected:
                disposition, gate, detail = "PRESERVED_SELECTED", "", "MATCHES_EXISTING_SCOPED_ESTIMATE"
            elif not accepted:
                disposition, gate, detail = "WITHHELD", "PROJECT_SCOPE_UNBOUND", "NO_SELECTED_SCOPE_FOR_GROUP"
            elif not any(all(any(field.endswith(suffix) for field in row["quantities"])
                             for suffix in ("ore_mt", "treo_grade", "treo_kt")) for row in rows):
                disposition, gate, detail = "WITHHELD", "RESOURCE_QUANTITY_PAIR_UNBOUND", "SAME_ROW_TRIPLET_INCOMPLETE"
            else:
                disposition, gate, detail = "WITHHELD", "RESOURCE_STATEMENT_CONFLICT", "DIFFERS_FROM_SELECTED_STATEMENT"
            boxes.append({**group, "disposition": disposition, "gate": gate, "detail": detail,
                          "preserved_statement_ids": selected})
        result.append({"project_id": pid, "name": project["name"], "groups": boxes,
                       "inferred_only_decision": named_inference.get(pid, [])})
    return result


def expected_impact(cohort, trial, board):
    anticipated = dict.fromkeys(FIELD_RULES.values(), 0)
    indexed = trial["attempt_index"]
    for (_, field), row in cohort.items():
        rule = FIELD_RULES.get(field)
        if rule and any(indexed[h]["attempt_result"] == "LOCATED" for h in row["attempts"]):
            anticipated[rule] += 1
    count = 0
    for p in board["projects"]:
        cells = p["cells"]
        scopes = cells["mre_scope"]["entries"]
        inferred = [item for field in INF_FIELDS for item in cells[field]["entries"]]
        if scopes and inferred and {item["category"] for item in scopes} <= {"TOTAL", "INFERRED_ONLY"} and (
                {item["category"] for item in inferred} == {"INFERRED_ONLY"}
                and len({item["evidence"].get("sha256") for item in scopes + inferred}) == 1
                and all(not cells[col]["entries"] for col in MI_FIELDS)):
            count += sum((p["project_id"], col) in cohort for col in MI_FIELDS)
    anticipated[INFERRED_ONLY] = count
    return anticipated


def _preserved_terminal(project, field):
    value = project["cells"][field]
    if value["status"] in {"PRESENT", "NOT_APPLICABLE"}:
        return {"state": value["status"], "evidence": {"type": "IMMUTABLE_R319_CENSUS_CELL",
                                                         "cell_sha256": snapshot_hash(value)}, "changed": False}
    return {"state": UNSETTLED, "evidence": {}, "changed": False}


def _choose(options, enabled):
    ready = [item for item in options if item["rule_id"] in enabled and not item["blocking_reason"]
             and set(item.get("eligible_rule_set", ())) <= enabled]
    if not ready:
        return None
    ready = [item for item in ready if item["rule_id"] != OCR_LABELLED] or ready
    first = ready[0]
    if first["rule_id"] == INFERRED_ONLY:
        return {"state": "NOT_APPLICABLE", "rules": [first["rule_id"]], "evidence": first["proof"]}
    if first.get("clause"):
        choice, blocker = newest_binding([{**item, "value": item["candidate_value"]} for item in ready if item.get("clause")])
        if blocker or choice is None:
            return None
    else:
        if len({item["candidate_value"] for item in ready}) != 1:
            return None
        choice = min(ready, key=lambda row: (row["sha256"], row["page"] or 0, row["locator"]))
    return {"state": "PRESENT", "rules": sorted({choice["rule_id"], *choice.get("eligible_rule_set", ())}),
            "evidence": choice, "entry": choice["entry"]}


def _ocr_for_project(project, cohort, scope, survey, ocr, cutoff, qualified, pages_by_sha):
    fields = {field for field in cohort if not project["cells"][field]["entries"]}
    if not fields:
        return defaultdict(list)
    found = defaultdict(list)
    for sha, edition in sorted(scope.items()):
        if not pages_by_sha.get(sha) or edition["kind"] != "pdf":
            continue
        pages = survey.pages(sha)
        if not pages:
            continue
        stamp = display_temporal(qualified, edition)
        clock = publication_bound(stamp, cutoff)
        for field, raw in ocr.candidates({**edition, "publication_date": clock.get("published_at")}, pages, (), fields,
                                         selected_pages=pages_by_sha[sha]):
            found[field].append({**raw, **clock, "rule_id": OCR_LABELLED, "blocking_reason": "COLUMN_ROLE"})
    return found


def _positioned_candidates(reg, fields, scope, qualified, images, ocr, preview, cutoff):
    found = defaultdict(list)
    pages = defaultdict(set)
    for items in images.values():
        for item in items:
            pages[item["sha256"]].add(item["page"])
    for sha, selected in sorted(pages.items()):
        texts = {page: ocr.records[sha, page]["text"] for page in selected if ocr.records.get((sha, page), {}).get("text")}
        for field, item in preview.candidates(scope[sha], qualified, reg, fields, texts, cutoff):
            found[field].append(item)
    return found


def _process_project(raw, fields, reg, trial, scope, survey, qualified, cutoff, ocr, inputs, preview, registry, queue):
    indexed = trial["attempt_index"]
    states = {field: _preserved_terminal(raw, field) for field in raw["cells"]}
    inference = inferred_proof(raw, survey) if MI_FIELDS & fields.keys() else None
    controls, resources = _resource_attempts(raw, reg, scope, survey, qualified, fields)
    replayed = replay_resource_options(raw, reg, fields, scope, survey, qualified, cutoff, inputs)
    images = _ocr_for_project(raw, fields, scope, survey, ocr, cutoff, qualified, queue)
    previews = _positioned_candidates(reg, fields, scope, qualified, images, ocr, preview, cutoff)
    candidates, marks = {}, {}
    for field, inherited in sorted(fields.items()):
        trials = [indexed[key] for key in inherited["attempts"] if indexed[key]["attempt_result"] == "LOCATED"]
        observations = [_field_attempt(field, item, reg, scope, survey, qualified, cutoff, registry)
                        for item in trials] if field in FIELD_RULES else []
        observations.extend(resources.get(field, ()))
        observations.extend(replayed.get(field, ()))
        observations.extend(images.get(field, ()))
        if field not in FIELD_RULES:
            for prior in trials:
                observations.extend(screen_current_location(field, prior, reg, scope, survey, qualified, cutoff))
        if inference and field in MI_FIELDS:
            observations.append({**inference, "proof": inference, "blocking_reason": "", "attempt_result": "LOCATED"})
        for candidate in observations:
            if candidate.get("clause"):
                candidate["entry"] = _entry_from_clause(field, candidate, reg)
        observations.extend(labelled_ocr_options(field, previews.get(field, ()), raw["cells"], observations))
        acceptable = [item for item in observations if item.get("entry") or item.get("proof")]
        if states[field]["state"] == UNSETTLED and acceptable:
            candidates[field] = acceptable
        disagreement = newest_binding([{**item, "value": item["candidate_value"]} for item in acceptable
                                       if item.get("clause")])[1]
        marks[field] = {"before": inherited["after_reason"], "attempts": inherited["attempts"],
                        "binding_attempts": observations, "had_located_candidate": bool(trials or observations),
                        "selection_blocker": disagreement, "ocr_candidates": previews.get(field, [])}
    return states, candidates, marks, controls


def _audit_null(seed):
    return audit_result((), (), seed)


def _counts(rows, marks):
    per_column = defaultdict(Counter)
    for row in rows:
        key = row["project_id"], row["column_id"]
        if key not in marks:
            continue
        marks1 = marks[key]
        numeric = row.get("numeric", False)
        per_column[key[1]].update({"input": 1, "has_candidate": marks1["had_located_candidate"],
                                  "passed": row["changed"], "written": row["changed"] and row["state"] == "PRESENT",
                                  "numeric_written": numeric})
    return dict(per_column)


def _rule_funnel(marks, chosen):
    statistics = {}
    for rule in RULES:
        blocked, representatives, writes = Counter(), [], []
        touched = passed = with_values = written = 0
        for (pid, field), record in marks.items():
            found = [item for item in record["binding_attempts"] if item["rule_id"] == rule]
            if not found:
                continue
            touched += 1
            with_values += any(item.get("candidate_value") not in {None, ""} for item in found)
            valid = [item for item in found if not item["blocking_reason"]]
            passed += bool(valid)
            blocked.update(item.get("binding_detail") or item["blocking_reason"] for item in found if item["blocking_reason"])
            if not valid:
                candidate = found[0]
                if len(representatives) < 2:
                    representatives.append({"project_id": pid, "column_id": field, **candidate})
            if rule in chosen.get((pid, field), {}).get("rules", ()):
                written += 1
                if len(writes) < 3:
                    writes.append({"project_id": pid, "column_id": field, **chosen[pid, field]})
        statistics[rule] = {"touched": touched, "candidate_values": with_values, "passed": passed, "written": written, "blocked": touched - passed,
                            "top_blockers": dict(blocked.most_common(5)), "write_examples": writes,
                            "blocked_examples": representatives}
    return statistics


def _apply(board, states, chosen):
    by_id = {p["project_id"]: p for p in board["projects"]}
    for (pid, field), result in chosen.items():
        state = states[pid, field]
        proof = result["evidence"]
        label = result["state"]
        if not validate_terminal(label, proof):
            raise ValueError(f"Cannot write an unverified terminal cell: {pid} {field}")
        if label == "NOT_APPLICABLE":
            by_id[pid]["cells"][field] = cell(status=label, reason="CENSUS_VALUE_NOT_APPLICABLE") | {"applicability_evidence": proof}
        else:
            grade = proof.get("evidence_grade", "VERIFIED")
            by_id[pid]["cells"][field] = cell([{**result["entry"], "evidence_grade": grade}])
            state["evidence_grade"] = grade
        numeric = (label == "PRESENT" and (field == "coordinates" or (
            field != "planned_start" and bool(result["entry"]["unit"]) and
            str(result["entry"]["raw_value"]).replace(",", "").replace(".", "", 1).isdigit())))
        state.update(state=label, evidence=proof, changed=True, numeric=numeric, rules=result["rules"])
    board["coverage"] = standard_coverage(board["projects"], board["columns"])


def _continuation(board, parent, checkpoint):
    if checkpoint is None:
        return board, parent, {}
    next_parent = json.loads((checkpoint / "manifest.json").read_bytes())
    artifacts = next_parent["artifacts"]
    next_board = json.loads(checked_source_bytes(checkpoint / "census.json", artifacts["census.json"]))
    candidate = next_board.pop("candidate_id")
    if (digest(as_json({"inputs": next_parent["inputs"], "display": next_board})) != candidate
            or candidate != next_parent["candidate_id"]):
        raise ValueError("Checkpoint candidate does not match its immutable provenance")
    next_board["candidate_id"] = candidate
    if next_board["field_binding_loop"] != {"path": ARTIFACT, "sha256": artifacts[ARTIFACT]}:
        raise ValueError("Location ledger is not pinned by the display candidate")
    ledger = json.loads(decompress(checked_source_bytes(checkpoint / ARTIFACT, artifacts[ARTIFACT])))
    if (len(ledger["terminal_ledger"]) != 4185 or
            next_parent["inputs"]["field_binding_loop"]["trial_ledger_sha256"] != parent["artifacts"][TRIAL]):
        raise ValueError("The checkpoint belongs to a different binding cohort")
    return next_board, next_parent, ledger


def _cas_snapshot(survey, trial):
    expected = {sha for review in trial["source_reviews"].values() for sha in review}
    return snapshot_hash([(sha, survey.cas.path(sha).is_file()) for sha in sorted(expected)])


def _expand_pending(board, trial, cohort, survey, qualified, scope_by_project):
    """Refresh every open cell through the source-location index, preserving unavailable references."""
    index = OriginalLocationIndex(survey, qualified, board["cutoff"], MODEL)
    additions = {}
    for project in board["projects"]:
        pid = project["project_id"]
        pending = {field for field, value in project["cells"].items() if value["status"] not in {"PRESENT", "NOT_APPLICABLE"}}
        if not pending:
            continue
        pending_refs = defaultdict(list)
        unique = {e["sha256"]: e for e in scope_by_project[pid]}
        for sha, edition in sorted(unique.items()):
            locations, status = index.original(sha, edition["receipt_sha256"])
            for field in sorted(pending):
                mentions = locations.get(field, ())
                if not mentions:
                    mentions = ({"sha256": sha, "page": None, "locator": None, "quote": None, "read_method": [],
                                 "label_text_as_read": {"column": [], "row": ""}, "candidate_value": None,
                                 "unit": None, "classification": None, "scope_text": None, "source_role": None,
                                 "published_at": status.get("published_at"), "attempt_result": (
                                     "SOURCE_NOT_ACQUIRED" if status["status"] == "SOURCE_NOT_ACQUIRED" else
                                     "TABLE_PARSE_FAILED" if status["status"] == "TABLE_PARSE_FAILED" else
                                     "LABEL_AMBIGUOUS" if status["status"] == "NON_PDF" else "NOT_IN_SOURCE")},)
                for record in mentions:
                    key = snapshot_hash(record)
                    trial["attempt_index"][key] = record
                    pending_refs[field].append(key)
        for field in sorted(pending):
            value = project["cells"][field]
            previous = cohort.get((pid, field), {}).get("attempts", ())
            known = {trial["attempt_index"][ref].get("sha256") for ref in pending_refs[field]}
            pending_refs[field].extend(ref for ref in previous if trial["attempt_index"][ref].get("sha256") not in known)
            if not pending_refs[field]:
                record = {"sha256": None, "page": None, "locator": None, "quote": None, "read_method": [],
                          "label_text_as_read": {"column": [], "row": ""}, "candidate_value": None, "unit": None,
                          "classification": None, "scope_text": None, "source_role": None, "published_at": None,
                          "attempt_result": "SOURCE_NOT_ACQUIRED"}
                key = snapshot_hash(record)
                trial["attempt_index"][key] = record
                pending_refs[field].append(key)
            additions[pid, field] = {"attempts": sorted(set(pending_refs[field])), "after_reason": value["status_reason"]}
    return additions


def _unstarted_groups(board, states, cohort, trial):
    groups = Counter()
    holdings = Counter()
    for project in board["projects"]:
        pid = project["project_id"]
        for field, value in project["cells"].items():
            key = (pid, field)
            if key in cohort or states[key]["state"] != UNSETTLED:
                continue
            family = field, value["status_reason"]
            groups[family] += 1
            holdings[family] += any(record["status"] == "READ" for record in trial["source_reviews"][pid].values())
    return [{"column_id": field, "blocking_reason": reason, "cells": count,
             "cells_with_cas_originals": holdings[field, reason], "locations": 0, "first_pass_pending": True}
            for (field, reason), count in sorted(groups.items())]


def _group_outcomes(marks, states, stamp):
    outcomes = defaultdict(lambda: {"locations": 0, "writes": 0, "cas_sha256": stamp["cas_snapshot_sha256"],
                                    "policy_sha256": stamp["policy_sha256"]})
    for (pid, field), mark in marks.items():
        group = outcomes[field, mark["before"]]
        group["locations"] += mark["had_located_candidate"]
        group["writes"] += states[pid, field]["changed"] and states[pid, field]["state"] == "PRESENT"
    return outcomes


def _project_source_versions(pid, editions, reviews, survey, qualified):
    def priority(edition):
        stamp = display_temporal(qualified, edition)
        return bool(stamp and stamp.status == "ELIGIBLE"), bool(getattr(stamp, "publication_date", None))

    scope = {edition["sha256"]: edition for edition in sorted(editions, key=priority)}
    for sha in sorted(reviews.keys() - scope.keys()):
        registered = [e for e in survey.editions.get(sha, ()) if pid in e["project_ids"]]
        if registered:
            scope[sha] = max(registered, key=priority)
    return scope


def _prioritize_open_cells(board, cohort, previous_states):
    grouped = defaultdict(dict)
    for project in board["projects"]:
        pid = project["project_id"]
        for field, cell1 in project["cells"].items():
            key = pid, field
            if key in cohort and previous_states.get(key, UNSETTLED) in {UNSETTLED, MISSING}:
                cohort[key]["after_reason"] = cell1["status_reason"] or cohort[key]["after_reason"]
                grouped[pid][field] = cohort[key]
    return grouped


def _project_order(project, grouped):
    pid = project["project_id"]
    return -sum(row["after_reason"] in PRIORITY_REASONS for row in grouped[pid].values()), pid


def _government_review(root, receipt_sha, prior, survey, board, registry, cutoff):
    scopes = {}
    if receipt_sha:
        policy = root / "config/research_profiles/government_title_editions_v1.json"
        scopes = review_requery_titles(json.loads(policy.read_bytes())["bindings"], registry, survey)
    missing = prior.get("government_requery", {}).get("baseline_routes") or prior.get("missing_originals", [])
    options, layers, restored = requery_options(receipt_sha, survey.cas, missing, board, registry, cutoff, title_scopes=scopes)
    new_layers = {row["old_sha256"]: row for row in layers if row["status"] == "PASS"}
    old_cases = {(pid, field): row["sha256"] for row in missing
                 if row["sha256"] in restored for pid, field in row["cells"]}
    receipt = {"sha256": receipt_sha, "layers": layers, "rechecked_cells": [], "recovered_layer_references": sorted(restored),
               "exact_originals_restored": sorted(row["old_sha256"] for row in layers if row.get("replaced_exact_bytes")),
               "baseline_routes": [row for row in missing if row["sha256"] in new_layers]}
    return options, new_layers, old_cases, receipt


def _append_current_options(pid, candidate, trace, government, mre=None):
    options, layers, old_cases, receipt = government
    for field, mark in trace.items():
        source = old_cases.get((pid, field))
        if source:
            row = layers[source]
            receipt["rechecked_cells"].append([pid, field])
            mark["government_layer_requery"] = {key: row[key] for key in ("old_sha256", "new_sha256", "availability_basis", "acquired_at")}
        actual = options.get((pid, field), []) if field in {"coordinates", "tenements"} else []
        if field == "mre_status" and mre:
            actual = mre["candidates"]
        if actual:
            candidate.setdefault(field, []).extend(actual)
            mark["had_located_candidate"] = True
            mark["binding_attempts"].extend(actual)


def _expected_missing_pdfs(pid, prior, survey):
    return {row["sha256"] for row in prior.get("missing_originals", ()) if
            any(p == pid for p, _ in row["cells"]) and
            any(e["kind"] == "pdf" for e in survey.editions.get(row["sha256"], ())) and
            not survey.cas.path(row["sha256"]).is_file()}


def _process_all_projects(board, grouped, trial, environment, prior, government, ocr, preview, pages_by_sha):
    inputs, survey, source_manifest, registry, _, _, editions, qualified, _ = environment
    cutoff = source_manifest["cutoff"]
    proposals, marks, states, controls, reviews = {}, {}, {}, [], {}
    for project in sorted(board["projects"], key=lambda p: _project_order(p, grouped)):
        pid = project["project_id"]
        scope = _project_source_versions(pid, editions[pid], trial["source_reviews"][pid], survey, qualified)
        result, candidate, trace, checks = _process_project(
            project, grouped[pid], registry[pid], trial, scope, survey, qualified, cutoff, ocr, inputs, preview, registry,
            pages_by_sha,
        )
        if "mre_status" in grouped[pid]:
            reviews[pid] = assess_mre(registry[pid], scope, survey, ocr, registry, qualified, cutoff,
                                      _expected_missing_pdfs(pid, prior, survey))
        _append_current_options(pid, candidate, trace, government, reviews.get(pid))
        states.update({(pid, field): row for field, row in result.items()})
        proposals.update({(pid, field): row for field, row in candidate.items()})
        marks.update({(pid, field): row for field, row in trace.items()})
        controls.extend(checks)
    return proposals, marks, states, controls, reviews


def _resume_cohort(cohort, trial, board, prior, survey, qualified, editions, settle_open,
                   government_requery_sha256, positioned_ocr_sha256):
    """Retain original references, without carrying forward old binding verdicts."""
    new_index = {}
    if settle_open:
        if not prior or not government_requery_sha256 or not positioned_ocr_sha256:
            raise ValueError("Settlement requires a checkpoint, layer transcript and positioned OCR")
        new_index = prior["additional_attempt_index"]
        trial["attempt_index"].update(new_index)
        cohort = {(m["project_id"], m["column_id"]): {"attempts":m["attempts"],"after_reason":m["before"]}
                  for m in prior["attempts"]}
    elif prior:
        previous_refs = set(trial["attempt_index"])
        additions = _expand_pending(board, trial, cohort, survey, qualified, editions)
        new_refs = {h for value in additions.values() for h in value["attempts"]}
        new_index = {h: trial["attempt_index"][h] for h in sorted(new_refs - previous_refs)}
        cohort.update(additions)
    return cohort, new_index


def _checkpoint(board, parent, checkpoint, reopen_from, settle_open, positioned_ocr_sha256, completion=None):
    board, parent, prior = _continuation(board, parent, checkpoint)
    if reopen_from:
        from .census_recovery import reopen_locations
        if not settle_open or not prior:
            raise ValueError("Reopening requires checkpoint settlement")
        archive, _, locations = _continuation(board, parent, reopen_from)
        if completion and archive["candidate_id"] != board["candidate_id"]:
            from .census_recovery import reopen_writes
            reopen_writes(board, archive, prior, completion)
        reopen_locations(board, parent, prior, archive, locations, positioned_ocr_sha256)
    return board, parent, prior


def _publication_view(environment, prior, parent, refresh_sha256, publication_intakes, completion=None):
    _, survey, source_manifest, _, _, _, editions, qualified, _ = environment
    cutoff = source_manifest["cutoff"]
    refresh_sha256 = refresh_sha256 or prior.get("snapshot", {}).get("refresh_sha256")
    if refresh_sha256:
        from .source_refresh import refresh_inventory
        publications = refresh_inventory(refresh_sha256, source_manifest, parent["inputs"]["source_manifest_sha256"],
                                         survey, editions, qualified, publication_intakes, completion, environment[3],
                                         environment[0].get("public_disclosure_bundle") if completion else None)
    else:
        publications = publication_inventory(source_manifest, editions, qualified, survey, cutoff, publication_intakes)
    if source_manifest.get("rolling_receipts"):
        if not prior or cutoff > source_manifest["cutoff"]:
            raise ValueError("Rolling capture requires a frozen display parent")
    return refresh_sha256, publications


def run_census_binding_loop(root, baseline, sources, assets, out, ocr_budget, checkpoint=None, publication_intakes=(),
                            ocr_cache=None, government_requery_sha256=None, settle_open=False, positioned_ocr_sha256=None,
                            reopen_from=None, refresh_sha256=None, completion=None):
    if ocr_budget is not None and ocr_budget < 0:
        raise ValueError("OCR page budget must be nonnegative")
    files, board, parent, trial, cohort = _open_baseline(root, baseline)
    board, parent, prior = _checkpoint(board, parent, checkpoint, reopen_from, settle_open, positioned_ocr_sha256, completion)
    before_present = sum(c["status"] == "PRESENT" for p in board["projects"] for c in p["cells"].values())
    environment = display_environment(root, sources, assets, parent)
    inputs, survey, source_manifest, registry, _, _, editions, qualified, policy = environment
    refresh_sha256, publications = _publication_view(environment, prior, parent, refresh_sha256, publication_intakes, completion)
    cutoff = board["cutoff"] = source_manifest["cutoff"]
    cohort, new_index = _resume_cohort(cohort, trial, board, prior, survey, qualified, editions, settle_open,
                                        government_requery_sha256, positioned_ocr_sha256)
    model_sha = digest(MODEL.read_bytes())
    old_model = prior.get("snapshot", {}).get("ocr_model_sha256", model_sha)
    ocr = BlankPageOCR(survey, MODEL, ocr_budget, prior.get("ocr_pages", ()) if old_model == model_sha else (),
                       PDFParseCache(ocr_cache) if ocr_cache else None)
    preview = OCRPreviewReader(survey, MODEL, root / "config/research_profiles/region_ocr_v1.json")
    previous_rows = {(row["project_id"], row["column_id"]): row for row in prior.get("terminal_ledger", ())}
    if prior and not settle_open and prior["snapshot"]["policy_sha256"] != policy:
        previous_rows = {key: row for key, row in previous_rows.items() if row["state"] != "NEEDS_RESEARCHER_DECISION"}
    previous_states = {key: row["state"] for key, row in previous_rows.items()}
    if settle_open:
        cohort = {k:cohort[k] for k, v in previous_states.items() if v == UNSETTLED}
    grouped = _prioritize_open_cells(board, cohort, previous_states)
    government_requery_sha256 = government_requery_sha256 or prior.get("government_requery", {}).get("sha256")
    government = _government_review(root, government_requery_sha256, prior, survey, board, registry, cutoff)
    stamp = {"refresh_sha256": refresh_sha256, "source_manifest_sha256": parent["inputs"]["source_manifest_sha256"], "policy_sha256": policy,
             "keywords_sha256": digest((root / "config/research_profiles" / KEYWORDS).read_bytes()),
             "cas_snapshot_sha256": _cas_snapshot(survey, trial), "ocr_model_sha256": model_sha}
    if completion:
        stamp["completion"] = completion
    keywords = json.loads((root / "config/research_profiles" / KEYWORDS).read_bytes())
    pages_by_sha = candidate_image_pages(grouped, editions, trial["source_reviews"], survey, ocr, keywords["families"])
    ocr_coverage = prefetch_image_pages(pages_by_sha, ocr)
    extra = (root / "config/research_profiles" / ABSENCE_KEYWORDS).read_bytes()
    stamp["absence_keywords_sha256"] = digest(extra)
    negative = NegativeSourceSurvey(survey, ocr, keywords, json.loads(extra)["additional_keywords"],
                                    snapshot_hash([stamp["keywords_sha256"], stamp["absence_keywords_sha256"]]))
    history = prior.get("numeric_history", [0])
    forecast = expected_impact(cohort, trial, board)
    proposals, marks, states, controls, mre_reviews = _process_all_projects(
        board, grouped, trial, environment, prior, government, ocr, preview, pages_by_sha)
    if settle_open:
        from .census_settlement import settle_checkpoint
        stamp.update(positioned_ocr_sha256=positioned_ocr_sha256, government_requery_sha256=government_requery_sha256,
                     publication_intake_sha256s=sorted(publication_intakes))
        report, closeout = settle_checkpoint(
            board, prior, environment, marks, proposals, trial, ocr, preview, government, stamp, publications,
            _apply, _choose, _entry_from_clause, _rule_funnel, _project_source_versions, _derived_group_attempt)
        return _write_iteration(out, board, files, parent, report, stamp, closeout)
    complete = negative.complete(grouped, trial, editions, native_coverage=True) if prior else {}
    ocr.remaining = 0
    for key, old in previous_rows.items():
        if old["state"] not in {UNSETTLED, MISSING}:
            states[key] = {name: value for name, value in old.items() if name not in {"project_id", "column_id", "numeric"}} | {
                "changed": False,
            }
    scenarios, comparisons = ablation(proposals, _choose)
    if comparisons["scenarios"]["B0"]["written"] != trial["scenario_comparison"]["scenarios"]["A"]["written"]:
        raise ValueError("The binding loop B0 differs from R319's A control")
    chosen = scenarios["A"]
    _apply(board, states, chosen)
    apply_mre_absence(board, states, marks, mre_reviews, stamp["keywords_sha256"])
    stage_and_class_applicability(board, states, marks, survey)
    board["coverage"] = standard_coverage(board["projects"], board["columns"])
    settle_proven_absence(states, marks, complete)
    assess_rule_drafts(states, marks)
    settle_missing_originals(states, marks, trial["attempt_index"], set(government[1]))
    attach_ocr_previews(board, marks, chosen)
    rows = [{"project_id": pid, "column_id": col, **result} for (pid, col), result in sorted(states.items())]
    diagnostics = explain_processed(rows, marks, trial["attempt_index"])
    progress = sum(row.get("numeric", False) for row in rows)
    history = [*history, progress]
    audit = _alternate_audit(rows, marks, editions, registry, survey, ocr, qualified, cutoff, SEED, negative)
    audit_ocr = BlankPageOCR(survey, MODEL, 2 * len({field for _, field in marks}), [
        {"sha256": sha, "page": page, **record} for (sha, page), record in sorted(ocr.records.items())
    ])
    diagnostic = _diagnostic_audit(rows, marks, editions, registry, survey, audit_ocr, qualified, cutoff)
    final = (_alternate_audit(rows, marks, editions, registry, survey, ocr, qualified, cutoff, SEED + 1, negative, full=True)
             if not any(row["state"] == UNSETTLED for row in rows) else _audit_null(SEED + 1))
    terminal = terminal_summary(rows)
    queue = build_decision_queue(rows)
    worklist = _cohort_priorities({key: value for key, value in cohort.items() if states[key]["state"] == UNSETTLED}, trial)
    worklist.extend(_unstarted_groups(board, states, cohort, trial))
    outcomes = _group_outcomes(marks, states, stamp)
    scheduler = prioritize_bindings(worklist, outcomes, cas_sha=stamp["cas_snapshot_sha256"], policy_sha=policy)
    inferred_cases = defaultdict(list)
    for row in rows:
        if row["changed"] and row["state"] == "NOT_APPLICABLE":
            inferred_cases[row["project_id"]].append(row["column_id"])
    report = {
        "schema": "census-field-binding-loop-v1", "terminal_states": terminal, "decision_queue": queue,
        "audit": audit, "diagnostic_audit": diagnostic, "final_audit": final, "progress_numeric_present": progress,
        "progress_numeric_by_grade": dict(Counter(row["evidence_grade"] for row in rows if row.get("numeric"))),
        "stop_check": stop_check(rows, history, audit, final, require_audit=not government_requery_sha256), "numeric_history": history,
        "work_groups": [{"column_id": field, "blocking_reason": reason, **value}
                        for (field, reason), value in sorted(outcomes.items())],
        "rules": _rule_funnel(marks, chosen), "mre_diagnosis": _mre_ledger(board, trial, inferred_cases),
        "scenarios": comparisons, "terminal_ledger": rows,
        "additional_attempt_index": new_index,
        "attempts": [{"project_id": pid, "column_id": col, **mark} for (pid, col), mark in sorted(marks.items())],
        "oxide_controls": controls, "ocr_pages": [{"sha256": sha, "page": page, **v} for (sha, page), v in sorted(ocr.records.items())],
        "ocr_page_budget": ocr_budget, "ocr_coverage": ocr_coverage, "forecast": forecast,
        "worklist": scheduler, "by_column": _counts(rows, marks),
        "previous_present": before_present, "fixed_input_keys": len(cohort), "processed_keys": len(marks), "snapshot": stamp,
        "missing_originals": [row for row in missing_originals(cohort, trial["attempt_index"], survey, states)
                              if row["sha256"] not in government[1]],
        "publication_audit": publications,
        "processed_dispositions": diagnostics, "government_requery": government[-1],
        "mre_status_reviews": mre_reviews,
        "positioned_ocr_pages": [{"sha256": sha, "page": page, "status": status}
                                 for (sha, page), status in sorted(preview.attempts.items())],
        "diagnostic_new_ocr": [{"sha256": sha, "page": page, **record}
                               for (sha, page), record in sorted(audit_ocr.records.items())
                               if (sha, page) not in ocr.records or record != ocr.records[sha, page]],
    }
    closeout = None
    if all(report["stop_check"].values()):
        closeout = final_binding_report(report, missing_originals(cohort, trial["attempt_index"], survey))
    return _write_iteration(out, board, files, parent, report, stamp | {
        "publication_intake_sha256s": sorted(publication_intakes), "government_requery_sha256": government_requery_sha256,
    }, closeout)


def _alternate_audit(rows, marks, editions, registry, survey, ocr, qualified, cutoff, seed, negative, *, full=False):
    sample = audit_sample(rows, seed, full=full)
    outcomes = []
    by_cell = {(item["project_id"], item["column_id"]): item for item in rows}
    for pid, field in sample:
        row = by_cell[pid, field]
        if row["state"] == "NOT_IN_SOURCES":
            evidence = row["evidence"]
            checked = (audit_reviewed_mre(evidence, registry[pid], field, registry, survey)
                       if evidence.get("reviewed_display_status") else negative.audit(evidence, pid, field))
            outcomes.append(checked)
            continue
        traces = marks.get((pid, field), {}).get("binding_attempts", ())
        result = _audit_cell(pid, field, traces, registry, editions[pid], survey, ocr, qualified, cutoff)
        outcomes.append(result)
    return audit_result(sample, outcomes, seed) | {"empty_population": not sample}


def _diagnostic_audit(rows, marks, editions, registry, survey, ocr, qualified, cutoff):
    seed = SEED + 2
    groups = diagnostic_sample(rows, marks, seed)
    sample = sorted({pair for group in groups.values() for pair in group})
    outcomes = [_audit_cell(pid, field, marks[pid, field]["binding_attempts"], registry,
                            editions[pid], survey, ocr, qualified, cutoff) for pid, field in sample]
    return audit_result(sample, outcomes, seed) | {"samples_by_family": groups}


def _audit_cell(pid, field, traces, registry, editions, survey, ocr, qualified, cutoff):
    project = registry[pid]
    scoped = {edition["sha256"]: edition for edition in editions}
    result = {"project_id": pid, "column_id": field, "status": "BLOCKED",
              "detail": "NO_INDEPENDENT_QUALIFIED_LOCATION_READ"}
    views = {}
    for attempt in sorted(traces, key=lambda item: ("ocr" not in item.get("read_method", ()), not item.get("candidate_value"))):
        digest1, page = attempt.get("sha256"), attempt.get("page")
        if not (digest1 in scoped and page and (original := survey.document(digest1)) and page <= len(original.pages)):
            continue
        opposite = "text_layer" if "ocr" in attempt.get("read_method", ()) else "ocr"
        key = digest1, page, opposite
        if key in views:
            continue
        text = original.pages[page - 1] if opposite == "text_layer" else ocr.read(digest1, page)
        view = {"sha256": digest1, "page": page, "first_method": attempt.get("read_method", ()),
                "second_method": opposite, "status": "READ" if text.strip() else "UNREADABLE",
                "read_sha256": digest(text.encode()) if text.strip() else None}
        views[key] = view
        if not text.strip():
            continue
        matches = []
        for col, region in resource_attempts_from_text(scoped[digest1], page, text, opposite):
            if col != field:
                continue
            evidence = region if field in FIELD_RULES else {
                **region, "current_rule_checks": screen_current_location(field, region, project, scoped, survey, qualified, cutoff),
            }
            matches.append(evidence)
            if field in FIELD_RULES and survey.witness(digest1, page, region["quote"]):
                proof = _field_attempt(field, region, project, scoped, survey, qualified, cutoff, registry)
                if proof.get("clause") and not any(
                        item.get("entry") and item.get("candidate_value") == proof["candidate_value"] for item in traces):
                    return {**result, "status": "MISSED_COMPATIBLE_VALUE", "detail": "",
                            "read_method": opposite, "evidence": proof, "views": list(views.values())}
        view["new_locations"] = len(matches)
        view["examples"] = matches[:3]
        break
    if any(view["status"] == "READ" for view in views.values()):
        result.update(status="CHECKED", detail="ALTERNATE_VIEW_REVIEWED")
    return result | {"views": list(views.values())}


def missing_originals(cohort, attempts, survey, states=None):
    """Count referenced missing bytes across the current cohort, including skipped work groups."""
    affected = defaultdict(set)
    missing = {}
    for key, record in cohort.items():
        if states is not None and states[key]["state"] not in {UNSETTLED, MISSING}:
            continue
        for ref in record["attempts"]:
            attempt = attempts[ref]
            if attempt["attempt_result"] != "SOURCE_NOT_ACQUIRED" or not (sha := attempt.get("sha256")):
                continue
            if sha not in missing:
                missing[sha] = _original_unavailable(survey, sha)
            if missing[sha]:
                affected[sha].add(key)
    receipts = []
    for sha, keys in sorted(affected.items()):
        urls = {e.get("final_url") or e.get("url") for e in survey.editions.get(sha, ())}
        receipts.append({"sha256": sha, "affected_cells": len(keys), "urls": sorted(urls - {None, ""}), "cells": sorted(keys),
                         "affected_projects": len({pid for pid, _ in keys})})
    return receipts

def _original_unavailable(survey, sha):
    try:
        survey.cas.read(sha)
    except (OSError, IntegrityError):
        return True
    return False


def _write_iteration(out, board, files, parent, report, stamp, closeout):
    board.pop("candidate_id")
    payload = compress(as_json(report), compresslevel=6, mtime=0)
    queue = as_json({"schema": "census-binding-decision-queue-v1", "proposals": report["decision_queue"]})
    board["field_binding_loop"] = {"path": ARTIFACT, "sha256": digest(payload)}
    provenance = {**parent["inputs"], "field_binding_loop": {
        **stamp, "baseline_candidate_id": parent["candidate_id"], "trial_ledger_sha256": digest(files[TRIAL]),
        "implementation": {name: digest(Path(__file__).with_name(name).read_bytes()) for name in (
            *(("census_completion.py","census_discovery.py","census_balance.py","census_statement_link.py","census_species_match.py","evidence_learning.py",
               "table_geometry.py","pdf_parse_cache.py","source_link_discovery.py","table_role_model.py") if "completion" in stamp else ()),
            "census_issuer_contacts.py", "census_display_evidence.py", "resource_display_layout.py",
            "census_linked_inputs.py", "census_class_lanes.py", "census_estimate_scope.py", "resource_mass_column.py",
            "resource_table_binding.py", "census_resource_quantity_lanes.py", "resource_statement_qualifiers.py",
            "source_refresh.py", "source_inventory.py", "sources.py", "census_recalculation.py",
            "normalization.py", "derivations.py", "census_display_statement_context.py",
            "census_binding_run.py", "census_binding_loop.py", "census_field_binding.py",
             "census_binding_resources.py", "census_binding_absence.py", "researcher_resource_rules.py",
             "census_evidence_locations.py", "deposit_classification.py", "census_binding_publication.py",
             "census_binding_recheck.py", "census_public_disclosures.py", "census_rule_trial_run.py",
             "census_binding_ocr.py",
             "census_ocr_worklist.py",
             "census_binding_diagnostics.py", "census_government_requery.py", "census_resource_review.py",
             "census_binding_decisions.py", "census_recovery.py", "resource_section.py", "census_rule_trial.py",
             "positioned_table_text.py", "resource_attribute_geometry.py",
             "resource_column_map.py", "census_settlement.py", "census_table_selection.py", "census_terminal_review.py",
        )},
    }}
    migration = list(reader(StringIO(decompress(files["migration.csv.gz"]).decode())))[1:]
    formal = list(DictReader(StringIO(files["formal_verification.csv"].decode())))
    attachments = {ARTIFACT: payload, "decision_queue.json": queue, TRIAL: files[TRIAL],
                   "researcher_rebinding.json.gz": files["researcher_rebinding.json.gz"]}
    if closeout is not None:
        attachments["final_report.md"] = closeout
    return write_candidate(out, board, migration, formal, provenance, cell=cell, additional_artifacts=attachments)
