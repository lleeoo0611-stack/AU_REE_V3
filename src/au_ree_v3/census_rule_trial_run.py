"""Replay the Census rule experiment from a pinned candidate and existing CAS originals."""

from collections import Counter, defaultdict
from csv import DictReader, reader
from gzip import compress, decompress
from io import StringIO
import json
from pathlib import Path

from .census_display import standard_coverage
from .census_display_evidence import (
    checked_source_bytes, display_temporal, evidence_timezone, latest_announcement_evidence, nested_deposit_facts,
    open_inputs, published_dates,
)
from .census_display_exports import as_json, digest, write_candidate
from .census_display_recovery import (
    display_editions, display_issuer_title_references, issuer_backmatter_websites, issuer_websites, native_resource_facts,
    planned_production_dates, public_studies, supplemental_forecasts,
)
from .census_display_standard import add_geography, cell, edition_index, entry
from .census_evidence_locations import OriginalLocationIndex
from .census_forecast_display import configured_product_descriptions
from .census_input_diagnosis import CensusSourceSurvey
from .census_published_site_points import published_mine_site_geography, recovered_tenement_geography
from .census_raster_resources import raster_resource_facts
from .census_resource_rebinding import scoped_originals
from .census_restatement_review import compare_restatements
from .census_rule_trial import (
    RULES, SCENARIOS, TARGET_REASONS, baseline_reference, choices_by_scenario, is_resource_field,
    native_proposals, scenario_summary, validate_stacks,
)
from .issuer_status import index_scope_aliases
from .registry import load_profile, load_registry
from .researcher_resource_rules import (
    CUTOFF, DATES, LABEL, RESTATEMENT, SCOPE, cutoff_receipt, restatement_receipt, scope_receipt,
    validate_decisions,
)

ARTIFACT = "census_evidence_rule_trial.json.gz"
BASE = "round_summary_r318.json"
LEDGER = "census_researcher_rebinding_r318.json.gz"
MODEL = Path("/usr/share/tesseract-ocr/5/tessdata/eng.traineddata")


def _read_baseline(root, baseline):
    docs = root / "docs/research"
    summary = json.loads((docs / BASE).read_bytes())
    fingerprints = summary["verification"]["dual_cold_replays"]["artifacts"]
    prior = {file: checked_source_bytes(baseline / file, fingerprints[file])
             for file in ("manifest.json", "census.json", "formal_verification.csv", "migration.csv.gz")}
    manifest, doc = (json.loads(prior[file]) for file in ("manifest.json", "census.json"))
    if doc["candidate_id"] != summary["candidate_id"] or manifest["candidate_id"] != summary["candidate_id"]:
        raise ValueError("The rule trial requires the pinned Census candidate")
    ledger_bytes = checked_source_bytes(docs / LEDGER, fingerprints["researcher_rebinding.json.gz"])
    ledger = json.loads(decompress(ledger_bytes))
    cohort = {project["project_id"]: {row["column_id"]: row for row in project["cells"]
                                    if row["disposition"] == "UNRESOLVED" and row["blocking_reason"] in TARGET_REASONS}
              for project in ledger["projects"]}
    if not all(doc_project["cells"][field]["status"] != "PRESENT"
               for doc_project in doc["projects"] for field in cohort[doc_project["project_id"]]):
        raise ValueError("The rule trial cohort cannot change a populated baseline cell")
    return doc, manifest, cohort, prior, digest(ledger_bytes)


def display_environment(root, source_path, cas, manifest):
    prior_inputs = manifest["inputs"]
    source_digest = prior_inputs["source_manifest_sha256"]
    source_manifest = json.loads(checked_source_bytes(source_path, source_digest))
    config, docs = root / "config/research_profiles", root / "docs/research"
    profile = load_profile(config / "au_ree_census_evidence_fill_v16.json")
    registry = load_registry(profile.registry_path)
    if registry.sha256 != prior_inputs["registry_sha256"]:
        raise ValueError("The Census project registry does not match the prior candidate")
    inputs, _ = open_inputs(config, docs, source_manifest_sha=source_digest)
    survey = CensusSourceSurvey(source_manifest["editions"], cas, research_timezone=evidence_timezone(source_manifest))
    cutoff = source_manifest["cutoff"]
    policy = (config.parent / "researcher_rule_decisions.json").read_bytes()
    validate_decisions(json.loads(policy), cutoff, source_manifest["timezone"])
    if digest(MODEL.read_bytes()) != inputs["region_ocr_v1"]["model_sha256"]:
        raise ValueError("The Census rule trial requires the pinned OCR model")
    plan = prior_inputs["evidence_input_sha256"]["census_public_disclosure_intakes"]
    inputs["public_disclosure_bundle"] = json.loads(survey.cas.read(plan))
    inputs["comparisons"] = json.loads((config / "census_restatement_comparisons_v1.json").read_bytes())
    intakes = (prior_inputs["recovery_intake_sha256"], *prior_inputs["additional_recovery_intake_sha256s"])
    sources, publications = edition_index(source_manifest)
    publications.update(published_dates(sources, survey, survey.research_timezone, cutoff))
    registered = {project.project_id: project for project in registry.projects}
    view, qualified = display_editions(sources, publications, survey, registered, survey.research_timezone,
                                       cutoff, intakes, inputs["public_disclosure_bundle"])
    return inputs, survey, source_manifest, registered, registry, publications, view, qualified, digest(policy)


def _bare_proposal(item, blocking_reason=""):
    return {"entry": item, "required": [], "passed": {}, "blocking_reason": blocking_reason,
            "value_check": None, "source_role": "ORIGINAL", "labels": [], "row_label": ""}


def _study_entries(registered, edition, survey, temporal, inputs):
    for stage, day, scope, proof in public_studies(registered, edition, survey, temporal,
                                                  inputs.get("census_linked_study_sections_v1")):
        yield "latest_study", entry(f"{stage} · {day}", "PUBLISHED_MILESTONE", proof, statement_date=day, scope=scope,
                                    date_basis=proof["metadata"].get("study_date_basis", "PUBLICATION_UPPER_BOUND"),
                                    context={"stage": stage})


def _document_entries(registered, edition, survey, temporal, inputs):
    for url, proof in issuer_websites(registered, edition, survey, temporal):
        yield "issuer_website", entry(url, "ORIGINAL_ISSUER_REFERENCE", proof)
    yield from _study_entries(registered, edition, survey, temporal, inputs)


def _existing_context(project, needed, registered, editions, survey, qualified, inputs, cutoff, publications):
    current = {name: item["entries"] for name, item in project["cells"].items()}
    states = {item["value"] for item in current["location"] if item["origin"] == "REGISTRY_MAPPING"}
    for url, proof in issuer_backmatter_websites(registered, editions, survey, qualified):
        yield "issuer_website", entry(url, "ORIGINAL_ISSUER_REFERENCE", proof)
    for field, value, origin, proof, detail in nested_deposit_facts(
            registered, editions, survey, qualified, inputs.get("census_resource_scope_sections_v1", {})):
        yield field, entry(value, origin, proof, **detail)
    if "tenements" in needed:
        reviewed = inputs["project_tenement_anchors_v1"].get("qualified_references", ())
        for title, proof in display_issuer_title_references(registered, editions, survey, qualified, states, reviewed):
            yield "tenements", entry(title, "ORIGINAL_TENEMENT_REFERENCE", proof)
    if "latest_announcement" in needed:
        if result := latest_announcement_evidence(registered.project_id, editions.values(), publications, None):
            day, origin, proof = result
            yield "latest_announcement", entry(day, origin, proof, statement_date=day)
    for token, scope, day, proof in planned_production_dates(current["forecast_annual_output"], editions, survey, qualified):
        yield "planned_start", entry(token, "ENGINEERING_PLAN", proof, scope=scope, statement_date=day)
    for field, value, origin, proof, attributes in configured_product_descriptions(
            inputs["census_historical_study_releases_v1"].get("reported_product_descriptions", ()),
            editions.values(), registered, survey, survey.research_timezone, cutoff, current["latest_study"], pending=needed):
        yield field, entry(value, origin, proof, **attributes)


def _bound_proposals(project, needed, registered, editions, survey, qualified, inputs, cutoff, publications):
    rows, proposals, pictures = [], defaultdict(list), {}
    for edition in editions.values():
        temporal = display_temporal(qualified, edition)
        if temporal and temporal.status == "ELIGIBLE":
            for field, item in _document_entries(registered, edition, survey, temporal, inputs):
                if field in needed:
                    proposals[field].append(_bare_proposal(item))
            # The production reader records its qualified native rows along with original units and header geometry.
            for _ in native_resource_facts(registered, edition, survey, temporal, rebinding_rows=rows):
                pass
    for field, item in _existing_context(project, needed, registered, editions, survey, qualified, inputs,
                                         cutoff, publications):
        if field in needed and not is_resource_field(field):
            proposals[field].append(_bare_proposal(item))
    conflicts = dict(compare_restatements(inputs["comparisons"], survey, registered.project_id))
    for field, item in native_proposals(project, needed, rows, cutoff,
                                        {f for f, record in conflicts.items() if record["comparison"] == "CONFLICT"}, entry):
        proposals[field].append(item)
    current = {name: item["entries"] for name, item in project["cells"].items()}
    for _ in raster_resource_facts(current, registered, editions, survey, qualified, inputs,
                                   cutoff=cutoff, label_reviews=pictures):
        pass
    return proposals, rows, conflicts, pictures


def _extra_verified(projects, registered, registry, manifest, view, qualified, survey, inputs, publications):
    """Re-run existing geography and study adapters on the pinned source receipts."""
    temporary = {pid: {"entries": defaultdict(list)} for pid in projects}
    bundle = inputs["public_disclosure_bundle"]
    occupied = {pid: {"entries": {"coordinates": project["cells"]["coordinates"]["entries"]}}
                for pid, project in projects.items()}
    points = published_mine_site_geography(inputs["census_published_mine_site_points_v1"], registered, survey,
                                           manifest["cutoff"], occupied)
    government = recovered_tenement_geography(bundle, manifest, survey.cas, registry, occupied,
                                             additional=inputs["census_published_mine_site_points_v1"].get(
                                                 "archived_tenement_bindings", ()))
    for location in (points, government):
        add_geography(temporary, location, None, survey.cas, publications)
    for pid, (field, value, origin, proof, fields) in supplemental_forecasts(
            inputs["production_forecast_bindings_v12"]["cases"], view, registered, survey, manifest["cutoff"],
            qualified=qualified, study_profile=inputs["census_linked_study_sections_v1"]):
        temporary[pid]["entries"][field].append(entry(value, origin, proof, **fields))
    return temporary


def candidate_attempt(proposal):
    item = proposal["entry"]
    proof = item["evidence"]
    label = proposal.get("row_label")
    decision = proposal["passed"].get(LABEL, {})
    method = decision.get("read_method") or ["text_layer" if proof.get("page") else "source_adapter"]
    return {
        "sha256": proof.get("sha256"), "page": proof.get("page"), "locator": proof.get("locator"),
        "quote": proof.get("quote"), "read_method": method,
        "label_text_as_read": decision.get("label_text_as_read") or {
            "column": [tier["text"] for tier in proposal["labels"]] if proposal["labels"] else [],
            "row": label or "",
        },
        "candidate_value": item["raw_value"], "display_value": item["value"], "unit": item.get("raw_unit") or item.get("unit"),
        "classification": item.get("category"), "scope_text": item.get("scope"),
        "source_role": proposal["source_role"], "published_at": proof.get("published_at"),
        **{key: proof[key] for key in ("published_at_upper_bound", "temporal_check") if key in proof},
        "attempt_result": "LOCATED", "required": proposal["required"], "applicable": proposal.get("applicable", proposal["required"]),
        "passed": proposal["passed"],
        "blocking_reason": proposal["blocking_reason"], "value_check": proposal["value_check"],
        **({"restatement_conflict": proposal["restatement_conflict"]} if proposal.get("restatement_conflict") else {}),
    }


def screen_literal_location(location, field, cover, cutoff, scope_names):
    """Evaluate rule applicability on unfitted locations; never turn a search hit into a proposal."""
    record = dict(location)
    reason = "FIELD_BINDING_UNBOUND"
    if is_resource_field(field):
        reason = "RESOURCE_STATEMENT_UNBOUND"
    quote, page = location["quote"], location["page"]
    witness = {"quote": quote, "physical_page": page, "source_sha256": location["sha256"], "locator": location["locator"]}
    required, passed = set(), {}
    if is_resource_field(field) and not any(name.casefold() in (location.get("scope_text") or "").casefold()
                                            for name in scope_names):
        required.add(SCOPE)
        if scope := scope_receipt([witness]):
            passed[SCOPE] = scope
    if "table_structure" in location["read_method"]:
        if not location["classification"]:
            reason = "JORC_CLASSIFICATION_UNBOUND"
        elif not (location["unit"] and location["candidate_value"]):
            reason = "COLUMN_ROLE"
        elif not location["published_at"] or location["published_at"] > cutoff:
            required.add(DATES)
            reason = "PUBLICATION_DATE_UNBOUND"
    if {"ocr", "header_inheritance"} & set(location["read_method"]):
        required.add(LABEL)
        reason = "COLUMN_ROLE"
    if field == "mre_date":
        required.add(DATES)
        if not location["published_at"] or location["published_at"] > cutoff:
            reason = "PUBLICATION_DATE_UNBOUND"
    if field == "mre_cutoff":
        required.add(CUTOFF)
        if threshold := cutoff_receipt([witness]):
            passed[CUTOFF] = threshold
            record["candidate_value"] = threshold["value"]
            record["unit"] = threshold["raw_unit"]
    if is_resource_field(field) and restatement_receipt(cover, [witness], location, None):
        required.add(RESTATEMENT)
        record["source_role"] = "RESTATEMENT"
    return {**record, "required": sorted(required), "passed": passed, "blocking_reason": reason}


def _negative_location(field, status):
    if status["status"] == "NON_PDF":
        return "LABEL_AMBIGUOUS", None
    if status["status"] != "READ":
        return status["status"], None
    if status["other_commodity"]:
        return "OTHER_COMMODITY", None
    if status["unreadable_pages"]:
        return "OCR_UNREADABLE", status["unreadable_pages"][0]
    if is_resource_field(field):
        if status["unbound_resource_table_pages"]:
            return "TABLE_PARSE_FAILED", status["unbound_resource_table_pages"][0]
        if status["resource_table_pages"]:
            return "LABEL_AMBIGUOUS", status["resource_table_pages"][0]
    return "NOT_IN_SOURCE", None


def _empty_attempt(sha, status, field=""):
    state, page = _negative_location(field, status)
    return {
        "sha256": sha, "page": page, "locator": f"PDF page {page}" if page else None, "quote": None,
        "read_method": ["text_layer", "table_structure"] if page else [],
        "label_text_as_read": {"column": [], "row": ""}, "candidate_value": None, "unit": None, "classification": None,
        "scope_text": None, "source_role": None, "published_at": status.get("published_at"), "attempt_result": state,
        "required": [], "passed": {}, "blocking_reason": "",
    }

def _picture_evidence(located):
    proof, details = located["evidence"], located["passed"][LABEL]
    label = details["label_text_as_read"]
    return {**proof, "attempt_result": "LOCATED", "label_text_as_read": label, "required": [LABEL],
            "passed": {LABEL: details}, "candidate_value": located["value"], "unit": None,
            "classification": label["row"], "scope_text": None, "source_role": "ORIGINAL",
            "blocking_reason": "", "value_check": details["value_check"], "control": True}


def _register_expected(index, registered, known, expected):
    for sha in expected:
        if sha in known or not index.survey.cas.path(sha).is_file():
            continue
        original = index.survey.cas.read(sha)
        kind = "pdf" if original.startswith(b"%PDF") else "held_asset"
        edition = {"sha256": sha, "receipt_sha256": sha, "kind": kind, "publication_date": None,
                   "temporal_decision": {}, "project_ids": [registered.project_id]}
        if not index.survey.editions.get(sha):
            index.survey.editions[sha].append(edition)
        known[sha] = index.survey.editions[sha][0]


def _project_attempts(registered, cohort, index, editions, expected, proposals, pictures):
    known = dict(editions)
    _register_expected(index, registered, known, expected)
    missing = expected - known.keys()
    names = index_scope_aliases(registered)
    collections = defaultdict(list)
    source_reviews = {}
    for sha, edition in sorted(known.items()):
        locations, status = index.original(sha, edition["receipt_sha256"])
        source_reviews[sha] = status
        cover = index.survey.pages(sha)
        for field in cohort:
            hits = locations.get(field, [])
            if hits:
                collections[field].extend(screen_literal_location(item, field, cover[0] if cover else "", index.cutoff, names)
                                          for item in hits)
            elif not any(p["entry"]["evidence"].get("sha256") == sha for p in proposals.get(field, ())):
                collections[field].append(_empty_attempt(sha, status, field))
    for field in cohort:
        collections[field].extend(candidate_attempt(proposal) for proposal in proposals.get(field, ()))
        collections[field].extend(_picture_evidence(item) for item in pictures.get(field, ()))
        collections[field].extend(_empty_attempt(sha, {"status": "SOURCE_NOT_ACQUIRED"}) for sha in sorted(missing))
        if not collections[field]:
            collections[field].append(_empty_attempt(None, {"status": "SOURCE_NOT_ACQUIRED"}))
    return collections, source_reviews


def _set_baseline_result(reason, attempts, chosen):
    if chosen:
        return ""
    located = [x for x in attempts if x["attempt_result"] == "LOCATED" and not x.get("control")]
    # Prefer resolved hard blockers on a bound value over unbound full-text hits.
    for attempt in sorted(located, key=lambda row: ("display_value" not in row, not row.get("candidate_value"))):
        if attempt["blocking_reason"] in {"ROUNDING_CONFLICT", "VALUE_CONFLICT", "RESOURCE_STATEMENT_CONFLICT"}:
            return attempt["blocking_reason"]
    return reason


def _mr_groups(rows):
    editions = {}
    for row in rows:
        key = (row["evidence"]["sha256"], row["page"], row["scope"])
        current = editions.setdefault(key, {"sha256": key[0], "page": key[1], "scope": key[2], "classes": {}})
        current["classes"].setdefault(row["category"], []).append({
            "statement_id": row["statement_id"], "locator": row["row_locator"], "cutoff": row["cutoff"],
            "quantities": {field: value["fields"]["raw_value"] for field, value in row["measurements"].items()},
        })
    return list(editions.values())


def _runtime_projects(doc, cohort, environment):
    inputs, survey, manifest, registered, registry, publications, view, qualified, _ = environment
    projects = {p["project_id"]: p for p in doc["projects"]}
    expected = scoped_originals(manifest)
    index = OriginalLocationIndex(survey, qualified, manifest["cutoff"], MODEL)
    extras = _extra_verified(projects, registered, registry, manifest, view, qualified, survey, inputs, publications)
    for pid, raw in sorted(projects.items()):
        fields = cohort[pid]
        reg = registered[pid]
        scoped = {e["sha256"]: e for e in view[pid]}
        proposals, rows, comparisons, pictures = _bound_proposals(
            raw, set(fields), reg, scoped, survey, qualified, inputs, manifest["cutoff"], publications,
        )
        for field, items in extras[pid]["entries"].items():
            if field in fields and raw["cells"][field]["status"] != "NOT_APPLICABLE":
                proposals[field].extend(map(_bare_proposal, items))
        shas = expected[pid] | {h for item in fields.values() for h in item["originals_in_cas"]}
        attempts, originals = _project_attempts(reg, fields, index, scoped, shas, proposals, pictures)
        yield pid, fields, proposals, attempts, originals, comparisons, _mr_groups(rows), pictures


def _evidence_key(record):
    return digest(as_json(record))


def _number_cell(field, items):
    if not items:
        return False
    if field == "coordinates":
        return any(item.get("coordinates") for item in items)
    if field == "mre_cutoff":
        return any(any(character.isdigit() for character in item["raw_value"]) for item in items)
    return any(item["unit"] and item["raw_value"] and
               item["raw_value"].replace(",", "").replace(".", "", 1).isdigit() for item in items)


def _counter_rows(cells, index):
    funnels, outcomes, reasons, remaining = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter), Counter()
    rule_stats = {rule: {"touched": 0, "passed": 0, "blocked": 0, "top_blockers": Counter(),
                         "write_examples": [], "blocked_examples": []} for rule in RULES}
    for row in cells:
        field = row["column_id"]
        candidates = [index[h] for h in row["attempts"]]
        labels = {a["attempt_result"] for a in candidates}
        scenarios = row["selected"]
        funnels[field].update({"input": 1, "has_candidate": "LOCATED" in labels, "passed": row["locally_qualified"],
                               "written": bool(scenarios), "numeric_written": row["numeric_written"],
                               "status_written": row["status_written"]})
        outcomes[field].update(labels)
        reasons[field].update({"before:" + row["before_reason"]: 1,
                               "after:" + (row["after_reason"] or "PRESENT"): 1})
        if not scenarios:
            outcome = "LABEL_AMBIGUOUS" if "LOCATED" in labels else next(iter(sorted(labels)))
            remaining[field, outcome] += 1
        for rule, counts in rule_stats.items():
            relevant = [a for a in candidates if rule in a.get("applicable", a["required"])]
            if not relevant:
                continue
            counts["touched"] += 1
            passed = [a for a in relevant if rule in a["passed"]]
            counts["passed"] += bool(passed)
            counts["blocked"] += not passed
            if not passed:
                blocker = next((a["blocking_reason"] for a in relevant if a["blocking_reason"]), row["before_reason"])
                counts["top_blockers"][blocker] += 1
                if len(counts["blocked_examples"]) < 2:
                    counts["blocked_examples"].append({**relevant[0], "project_id": row["project_id"],
                                                       "column_id": field, "blocking_reason": blocker})
            if scenarios and row["rule_examples"].get(rule) and len(counts["write_examples"]) < 3:
                counts["write_examples"].append(row["rule_examples"][rule])
    for value in rule_stats.values():
        value["top_blockers"] = dict(value["top_blockers"].most_common(5))
    worklist = [{"column_id": field, "attempt_result": outcome, "cells": count}
                for (field, outcome), count in sorted(remaining.items(), key=lambda item: (-item[1], *item[0]))]
    return dict(funnels), dict(outcomes), dict(reasons), worklist, rule_stats


def _receipt(doc, cohort, environment):
    choices = {name: {} for name in SCENARIOS}
    all_rows, all_sources, records, controls, conflicts, multiple, oracle = {}, {}, {}, [], [], [], {}
    proposed = {}
    for pid, fields, proposals, attempts, sources, pairs, groups, pictures in _runtime_projects(doc, cohort, environment):
        ordinary = {(pid, field): options for field, options in proposals.items()}
        for mode, selected in choices_by_scenario(ordinary).items():
            choices[mode].update(selected)
        oracle.update(baseline_reference(ordinary))
        proposed.update(ordinary)
        all_sources[pid] = sources
        for field, data in fields.items():
            all_rows[pid, field] = data["blocking_reason"], attempts[field]
        for field, values in pictures.items():
            controls.extend({"project_id": pid, "column_id": field, **_picture_evidence(note)} for note in values)
        conflicts.extend({"project_id": pid, "column_id": field, **record} for field, record in pairs.items())
        if len(groups) > 1:
            multiple.append({"project_id": pid, "groups": groups})
    validate_stacks(choices)
    lock = {"B0": oracle}
    validate_stacks(lock)
    if choices["B0"] != lock["B0"]:
        raise ValueError("B0 differs from the independent pre-rule Census selector")
    active = choices["A"]
    cells = []
    for (pid, field), (reason, attempts) in sorted(all_rows.items()):
        selected = active.get((pid, field), ())
        numerical = _number_cell(field, selected)
        examples = {rule: {"project_id": pid, "column_id": field, **candidate_attempt(option)}
                    for option in proposed.get((pid, field), ()) if option["entry"] in selected for rule in option["passed"]}
        keys = [_evidence_key(record) for record in attempts]
        records.update(zip(keys, attempts, strict=True))
        cells.append({"project_id": pid, "column_id": field, "attempts": list(dict.fromkeys(keys)), "before_reason": reason,
                      "after_reason": _set_baseline_result(reason, attempts, selected), "selected": selected,
                      "scenarios_written": [name for name, values in choices.items() if (pid, field) in values],
                      "locally_qualified": any(not option["blocking_reason"] and set(option["required"]) <= option["passed"].keys()
                                               for option in proposed.get((pid, field), ())),
                      "numeric_written": numerical, "status_written": bool(selected) and not numerical
                      and all(item["value"] in {"NOT_DISCLOSED", "NOT_STATED"} for item in selected), "rule_examples": examples})
    for group in multiple:
        group["adopted"] = [{"column_id": field, "statement_ids": [item["statement_id"] for item in entries]}
                            for (pid, field), entries in sorted(active.items()) if pid == group["project_id"]]
        selected_pids = {(g["column_id"], statement) for g in group["adopted"] for statement in g["statement_ids"]}
        group["selection_reason"] = (
            "One governed scope and row survived the rule and compatibility checks."
            if selected_pids else "No new row survived the joint scope, class, cutoff, and quantity gates."
        )
    funnel, outcomes, reason_delta, work, stats = _counter_rows(cells, records)
    proposal_sha = digest(as_json([[pid, field, options] for (pid, field), options in sorted(proposed.items())]))
    result = {"schema": "census-evidence-rule-trial-v1", "proposal_set_sha256": proposal_sha, "cells": cells, "attempt_index": records,
              "source_reviews": all_sources, "ocr_controls": controls, "restatement_comparisons": conflicts,
              "mre_groups": multiple, "funnel_by_column": funnel, "locating_by_column": outcomes,
              "reason_counts_by_column": reason_delta, "worklist": work, "rules": stats,
              "scenario_comparison": scenario_summary(choices), "baseline_reference": "PASS"}
    if len(cells) != sum(map(len, cohort.values())) or not all(row["attempts"] for row in cells):
        raise ValueError("Census rule trial left an input cell without an attempt")
    return active, result


def run_census_rule_trial(root, baseline, sources, assets, out):
    doc, manifest, cohort, prior, ledger_sha = _read_baseline(root, baseline)
    environment = display_environment(root, sources, assets, manifest)
    chosen, report = _receipt(doc, cohort, environment)
    doc.pop("candidate_id")
    for project in doc["projects"]:
        pid = project["project_id"]
        for field in project["cells"]:
            if values := chosen.get((pid, field)):
                project["cells"][field] = cell(values)
    doc["coverage"] = standard_coverage(doc["projects"], doc["columns"])
    body = compress(as_json(report), compresslevel=6, mtime=0)
    doc["full_rule_trial"] = {"path": ARTIFACT, "sha256": digest(body)}
    provenance = {**manifest["inputs"], "full_rule_trial": {
        "baseline_manifest_sha256": digest(prior["manifest.json"]), "baseline_candidate_id": manifest["candidate_id"],
        "cohort_sha256": ledger_sha, "rules_sha256": environment[-1],
        "implementation": {name: digest(Path(__file__).with_name(name).read_bytes()) for name in (
            "census_evidence_locations.py", "census_rule_trial.py", "census_rule_trial_run.py",
            "census_display_recovery.py", "census_resource_rebinding.py", "researcher_resource_rules.py",
        )},
    }}
    audit = list(reader(StringIO(decompress(prior["migration.csv.gz"]).decode())))[1:]
    formal = list(DictReader(StringIO(prior["formal_verification.csv"].decode())))
    prior_audit = (root / "docs/research" / LEDGER).read_bytes()
    return write_candidate(out, doc, audit, formal, provenance, cell=cell, additional_artifacts={
        ARTIFACT: body, doc["researcher_rebinding"]["path"]: prior_audit,
    })
