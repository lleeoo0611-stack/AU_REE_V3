"""Read-only inventory of the pinned V2 Census and comparison with one V3 build."""

import argparse
import ast
from collections import Counter, defaultdict
import csv
from decimal import Decimal, InvalidOperation
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import subprocess

V2_REF = "2af6f611e51eb4ac9dda73419d1afeba70d1307e"
V2_SCIENCE = "0dff6beb5aca52e565c37289e3ab295737e76942"
V3_BASE = "40309ea006d2eaace3fe4bbf33beccca492261de"
V2_DIR = "results/ree-project-census/coverage-locked-20261125"
V2_FILES = (
    "REE project census.csv", "field_status.csv", "field_provenance.csv", "census_release.json", "coverage.json",
)
V2_METHODS = {
    "src/au_ree_v2/census.py": {
        "summary_resource_fields", "summary_resource_bundle", "summary_scoped_oxide_fields",
        "summary_complete_sum", "summary_reported_oxide_group", "summary_template_fills",
        "summary_stage_fields", "summary_deposit_fields", "summary_missing", "summary_coverage",
    },
    "src/au_ree_v2/spatial.py": {"summary_locations"},
    "src/au_ree_v2/technical.py": {"summary_forecasts"},
}
V2_RULES = "config/summary_rules.json"
KEY = "專案ID"
SHA = re.compile(r"(?<![a-f0-9])[a-f0-9]{64}(?![a-f0-9])")
CLASSIFICATIONS = (
    "MATCHED", "UPDATED_WITH_EVIDENCE", "NO_NEW_V3_SOURCE", "DIFFERENT_SCIENTIFIC_SCOPE",
    "UNVERIFIED_LEGACY_VALUE", "FORMAL_UNAVAILABLE",
)
STRUCTURAL = {
    "EXISTING_CANONICAL_PROJECT_RELATION", "EXISTING_PROJECT_REGISTRY",
    "EXISTING_PROJECT_WITH_EXPLICIT_RESOURCE_SUBSCOPE_LABEL", "AUSTRALIAN_CENSUS_SCOPE", "SOURCE_STATE_CODE_LABEL",
}
DIRECT_RESOURCE = ("礦石蘊藏量_Mt", "TREO品位_pct", "總TREO蘊藏量_kt")
STAGE = ("開發階段", "開發階段代碼", "開發階段類別")
DEPOSIT = ("礦床型態", "礦床型態代碼")
POINT = ("緯度", "經度")
SOURCE = ("有來源文件", "資料來源名稱", "資料來源URL")
GEO_TEXT = ("所在地_中文", "所在地_英文", "國家", "州省地區")
FORECAST = ("預估年產TREO_t_per_year", "預估年產NdPr_t_per_year", "產品/產出")
COMPOSITION_GROUPS = ("磁鐵稀土氧化物蘊藏量_kt", "磁鐵稀土佔TREO_pct", "NdPr蘊藏量_kt_需兩者皆公布",
                      "完整重稀土組合蘊藏量_kt_需8元素皆公布", "四項磁性元素皆公布", "磁性元素重算值_NdPrTbDy_kt",
                      "已公布元素數_共15項", "已公布元素總和_kt", "元素總和/TREO")


def hash_bytes(value):
    return sha256(value).hexdigest()


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8") + b"\n"


def frozen(root, path, commit=V2_REF):
    return subprocess.run(["git", "-C", str(root), "cat-file", "blob", f"{commit}:{path}"],
                          check=True, capture_output=True).stdout


def csv_input(content):
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    fields, records = tuple(reader.fieldnames or ()), list(reader)
    if not fields or len(set(fields)) != len(fields) or any(None in row or None in row.values() for row in records):
        raise ValueError("Malformed frozen Census CSV")
    return fields, records


def grid(census, key):
    columns, rows = csv_input(census)
    projects = tuple(row[key] for row in rows)
    if len(columns) != 51 or len(projects) != 93 or len(set(projects)) != 93:
        raise ValueError("Expected unique 93 by 51 Census")
    return columns, projects, {(row[key], col): row[col] for row in rows for col in columns}


def ledger(content, keys):
    _, rows = csv_input(content)
    indexed = {(row["project_id"], row["column"]): row for row in rows}
    if indexed.keys() != keys or len(indexed) != len(rows):
        raise ValueError("Census ledgers do not cover all exact 4,743 cell keys")
    return indexed


def is_numeric(value):
    try:
        return Decimal(value).is_finite()
    except InvalidOperation:
        return False


def describe_rule(key, columns, params):
    oxides = tuple(col for col in columns if re.match(r"[A-Z][a-z]?[0-9]*O[0-9]+_氧化", col))
    composition = (*oxides, *COMPOSITION_GROUPS)
    scope = {
        "identity": ((KEY, "專案名稱"), "Registry snapshot and exact Project IDs", "registry.py; Census projection"),
        "metadata": (GEO_TEXT, "Registry status with pinned state-label map and Australian cohort", "registry.py; Census projection"),
        "resource": ((*DIRECT_RESOURCE, "有TREO資源估計", *composition),
                     "Same source edition, statement, scope, date, classification and cutoff", "fresh_census.py; comparability.py"),
        "composition": (composition, "Source rows, original unit, exact material denominator and oxide membership",
                        "composition_extraction.py; normalization.py; comparability.py"),
        "state": (tuple(columns), "A rule-specific positive fact before NOT_APPLICABLE", "fresh_census.py; Census policy"),
        "stage": (STAGE, "Dated issuer proof of actual milestone, matched independently within scope",
                  "development.py shadow only; no formal stage fill"),
        "deposit": (DEPOSIT, "Explicit source geology and attributable Project/Deposit scope", "Census projection unavailable"),
        "template": ((*DEPOSIT, *STAGE), "Scoped mapping attached to the original dated native observation",
                     "Registry mapping for metadata; development.py for shadow milestone classification"),
        "notes": (("總說明",), "Declared support fields, provenance and deterministic terms of use",
                  "Census evidence-bounded metadata summary"),
        "location": (POINT, "Verified mine or deposit geometry, CRS, native ID, role and date",
                     "geography.py shadows candidate or incomplete point evidence"),
        "forecast": (FORECAST, "Documented scenario, measured-versus-forecast role, calibrated process endpoint and time",
                     "semantics.py; no formal Census forecast adapter"),
        "source": (SOURCE, "Exact source SHA, public retrieval evidence and explicitly project-level relationship",
                   "sources.py; Census projection"),
        "report": (tuple(columns), "Immutable ledger, reason codes and deterministic output contract",
                   "fresh_census.py; research_delta.py"),
    }
    selected = None
    if key in {"cohort", "states", "oxides", "magnet", "heavy", "resource_columns", "identity_columns"}:
        selected = (
            "KEEP", "identity" if key=="cohort" else "metadata" if key=="states" else
            "source" if key=="identity_columns" else "resource" if key=="resource_columns" else "composition",
            "Preserve the declared vocabulary or fixed axis. Admission and scientific roles still require V3 evidence.",
        )
    elif key == "output_files":
        selected = ("MERGE", "report", "One V3 CSV/status/release contract replaces presentation filenames.")
    elif key in {"stage_cases", "stage_case_reasons"}:
        selected = ("REMOVE", "stage", "Do not promote named or in-progress studies to completed milestones.")
    elif key in {"blanks.rules", "blanks.excluded_from_adjusted_denominator", "blanks.default_class", "blanks.version"}:
        selected = ("REFACTOR", "state", "Keep historical denominator context separate. No selected MRE remains UNKNOWN absent positive evidence.")
    elif key in {"stage_exit", "cummins_staged_rule", "cummins_checks", "cummins_stages", "cummins_production_pattern",
                  "splinter_header_y", "splinter_unit_y", "circle_header_y", "circle_unit_y", "template_source_sha256",
                  "oxide_exception_identities", "stage_hits.source_classifications"}:
        group = ("forecast" if key.startswith("cummins") else "composition"
                 if key.startswith(("splinter","circle","oxide")) else "stage" if key.startswith("stage") else "deposit")
        selected = ("ARCHIVE", group, "Keep reviewed historical case and source-bound layout only at its frozen edition.")
    elif key.startswith(("ocr.", "stage_scan.", "stage_hits.", "stage_pattern_")) or key in {
        "ocr_settings", "stage_visual_renderer", "stage_visual_keywords", "stage_keyword_rule",
        "stage_image_fraction", "stage_native_min_letters", "stage_hit_settings", "stage_future",
    }:
        selected = ("MERGE", "stage", "Use shared native/OCR candidate views and anchored wording; lexical/OCR hit cannot attest completion.")
    elif key.startswith("template.") or key == "template_fields":
        selected = ("REFACTOR", "template", "Retain reviewed vocabulary and original source term; mapping alone does not establish geology or operating phase.")
    elif key.startswith("deposit"):
        selected = ("REFACTOR", "deposit", "Separate source term, speculative host and formal ontology mapping; do not infer deposit type by resemblance.")
    elif key in {"stage_rules", "stage_categories", "stage_approval_scope", "source_stage_labels", "completed_drilling_stage_reviews"}:
        selected = ("REFACTOR", "stage", "Preserve dated event and source scope; do not imply current operations or make a new ordinal policy.")
    elif key in {"aliases.projects", "alias_forbidden"}:
        selected = ("MERGE", "identity", "Preserve evidenced aliases only; forbid name-based Project or Deposit merges.")
    elif key in {"point_rules.rules", "point_rules.shared_row_names", "tenement_precision_m", "government_datasets",
                 "ga_display_digits", "point_display_digits", "frozen_tenement_scopes", "reviewed_sarig_points"}:
        selected = ("REFACTOR", "location", "Keep datum, precision and representative role; no tenement centroid gives a mine/deposit location.")
    elif key in {"product_labels", "annual_columns", "annual_parameters", "forecast_scales", "model_annual_method", "model_annual_profile"}:
        selected = ("REFACTOR", "forecast", "Keep scenario and output basis separate from operating observations; no study assumption as actual.")
    elif key in {"atomic_weights", "oxide_exception_rules", "linked_ndpr_oxide_grades", "missing_resource_variables"}:
        selected = (
            "MERGE" if key in {"atomic_weights","missing_resource_variables"} else "REFACTOR",
            "resource" if key=="missing_resource_variables" else "composition",
            "Reuse exact Decimal composition methods only after explicit formula, scoped source and species/denominator review.",
        )
    elif key == "notes":
        selected = ("REFACTOR", "notes", "Compose display notes from explicit attributable fields and limitations.")
    if selected is None:
        raise ValueError(f"Unreviewed disposition for {key}")
    disposition, group, why = selected
    cols, evidence, adapter = scope[group]
    if key == "identity_columns":
        cols = tuple(col for col in params[key]["value"] if col in columns)
    if key == "resource_columns":
        cols = tuple(col for col in params[key]["value"] if col in columns)
    risk = "HIGH" if group in {"composition","resource","state","stage","deposit","location","forecast","identity"} else "MEDIUM"
    return disposition, group, cols, evidence, adapter, why, risk


def rule_inventory(v2, cols, counts, statuses, provenance, used_methods):
    payload = frozen(v2, V2_RULES)
    config = json.loads(payload)
    params = config["parameters"]
    if len(params) != 100:
        raise ValueError("Pinned V2 rules require exactly 100 parameters")
    pointers = defaultdict(set)
    methods = {}
    files = (*V2_METHODS, "src/au_ree_v2/census_policy.py", "src/au_ree_v2/census_replay.py",
             "src/au_ree_v2/cli.py", "tools/compare_census_release.py")
    for file in files:
        for node in ast.walk(ast.parse(frozen(v2, file))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in params:
                pointers[node.value].add(f"{file}:{node.lineno}")
            if isinstance(node, ast.FunctionDef) and node.name in V2_METHODS.get(file, ()):
                methods[node.name] = f"{file}:{node.lineno}"
    if any(name not in methods for names in V2_METHODS.values() for name in names):
        raise ValueError("Expected frozen V2 method is absent")
    stage_case_counts = Counter()
    stage_cases = params["stage_cases"]["value"]
    for (project, _), row in provenance.items():
        if row["method"] != "APPROVED_RESEARCHER_STAGE_RULE" or project not in stage_cases:
            continue
        proposal = json.loads(row["scope"])["proposal"]
        if [proposal["code"], proposal["rule"]] == stage_cases[project]:
            stage_case_counts[proposal["rule"]] += 1
    exact_lineage_methods = {
        "cohort": ("EXISTING_CANONICAL_PROJECT_RELATION",),
        "states": ("SOURCE_STATE_CODE_LABEL",),
        "template_fields": ("USER_PROVIDED_TEMPLATE_MAPPING_FROM_礦床型態", "USER_PROVIDED_TEMPLATE_MAPPING_FROM_開發階段"),
        "notes": ("DETERMINISTIC_SOURCE_GROUNDED_PRESENTATION_NOTES_V1",),
        "stage_exit": ("STAGE_EXIT_RESEARCHER_DECISION_RELINQUISHMENT",),
        "source_stage_labels": ("DATED_STUDY_DISCLOSURE_NOT_CURRENT_OPERATING_STATUS",),
        "atomic_weights": ("DERIVED_STOICHIOMETRIC_CE2O3_TO_CEO2",),
        "linked_ndpr_oxide_grades": ("ORE_MT_X_LINKED_RESOURCE_NDPR_OXIDE_PERCENT_X_10",),
        "cummins_staged_rule": ("STAGED_ANNUAL_USE_FIRST_FULL_PRODUCTION_STAGE",),
    }
    results = []
    for name, rule in params.items():
        disposition, group, related, required, adapter, why, risk = describe_rule(name, cols, params)
        method_attribution = {method: used_methods[method] for method in exact_lineage_methods.get(name, ())}
        if name in {"stage_cases", "stage_case_reasons"}:
            method_attribution.update(stage_case_counts)
        attributed_count = sum(method_attribution.values()) if method_attribution else None
        associated_status_count = sum(
            statuses[reason] for reason in ("NOT_APPLICABLE_NO_MRE","NOT_APPLICABLE_STAGE",
                                            "NOT_APPLICABLE_UNLISTED_DEVELOPER")
        ) if name == "blanks.rules" else None
        results.append({
            "rule_key": name, "rule_version": config["version"], "rule_sha256": hash_bytes(json_bytes(rule)),
            "origin_file": rule["source_file"], "origin_key": rule["source_key"], "disposition": disposition,
            "scientific_group": group, "risk": risk, "why": why, "required_evidence": required,
            "v3_equivalent_or_gap": adapter, "related_columns": list(related),
            "legacy_present_cells_in_related_columns": sum(counts[col] for col in related),
            "archived_exact_linkage_count": attributed_count,
            "archived_exact_linkage_by_method_or_case": method_attribution,
            "associated_archived_status_count": associated_status_count,
            "rule_specific_scientific_effect_status": "UNMEASURED",
            "pinned_v2_literal_references": sorted(pointers[name]),
        })
    return hash_bytes(payload), config["version"], results, methods


def v3_data(directory):
    table = (directory/"census/census.csv").read_bytes()
    columns, projects, values = grid(table, KEY)
    status = (directory/"census/cell_status.csv").read_bytes()
    rows = ledger(status, values.keys())
    receipt = json.loads((directory/"build_receipt.json").read_bytes())
    report = json.loads((directory/"census/census_receipt.json").read_bytes())
    for key, value in values.items():
        state = rows[key]["value_state"]
        if (state=="PRESENT") != bool(value) or rows[key]["value"] != value or not rows[key]["reason"]:
            raise ValueError(f"Invalid V3 Census cell {key}")
    for key, expected in receipt["scientific_artifacts"].items():
        if hash_bytes((directory/key).read_bytes()) != expected:
            raise ValueError(f"Corrupt V3 build artifact {key}")
    if receipt["scientific_artifacts"]["census/census.csv"] != hash_bytes(table):
        raise ValueError("V3 build Census differs from its receipt")
    return columns, projects, values, rows, receipt, report


def diagnostic(legacy, new, key):
    cell, proof = legacy
    row, value = new
    display_equal = cell == value
    if not display_equal and key[1] not in (KEY,"ASX代碼") and is_numeric(cell) and is_numeric(value):
        display_equal = Decimal(cell) == Decimal(value)
    sources = set(SHA.findall(proof.get("source_sha256", "")))
    if row["value_state"] == "PRESENT":
        if key[1] == KEY:
            return "MATCHED", "EXACT_PROJECT_KEY"
        formal = (
            row.get("data_role") in {"FORMAL_OBSERVATION", "FORMAL_DERIVED"}
            or row.get("value_origin") in {"FORMAL_SELECTION", "FORMAL_DIRECT", "FORMAL_DERIVED"}
        )
        if formal and proof["effective_date"] and row.get("effective_date") and proof["effective_date"] != row["effective_date"]:
            return "DIFFERENT_SCIENTIFIC_SCOPE", "REPORTED_EFFECTIVE_DATE_DIFFERS"
        if display_equal:
            return "MATCHED", "DISPLAY_EQUAL_ONLY_SCIENCE_SCOPE_NOT_PROVEN" if formal else "DISPLAY_VALUE_EQUAL"
        if any(row.get(name) for name in ("source_sha256", "registry_sha256", "lineage_id", "evidence_id",
                                         "selection_id", "metadata_evidence", "registry_snapshot_sha256")):
            return "UPDATED_WITH_EVIDENCE", "NEW_V3_VALUE_HAS_INDEPENDENT_PROJECT_OR_CELL_EVIDENCE"
        return "FORMAL_UNAVAILABLE", "V3_PRESENT_PROVENANCE_NOT_EXPOSED_TO_DIAGNOSTIC"
    reason, source_search = row["reason"], row.get("source_search_status")
    if (source_search in {"SOURCE_OBJECT_UNAVAILABLE","NO_SOURCE_FOUND","NOT_SEARCHED","SOURCE_LOOKUP_BLOCKED"}
            or reason in {"SOURCE_UNAVAILABLE","NO_SOURCE_FOUND","NO_VERIFIED_DOCUMENT"}):
        return "NO_NEW_V3_SOURCE", "V3_SOURCE_AVAILABILITY_OR_SEARCH_GAP"
    if "SCOPE_MISMATCH" in reason or "CONFLICTING_SELECTED_CONTEXT" in reason:
        return "DIFFERENT_SCIENTIFIC_SCOPE", "V3_EXPLICIT_SCOPE_FAILURE"
    if not ((sources and proof.get("locator")) or proof["method"] in STRUCTURAL):
        return "UNVERIFIED_LEGACY_VALUE", "NO_COMPLETE_HISTORICAL_SOURCE_LOCATOR_CHAIN"
    return "FORMAL_UNAVAILABLE", "NO_GOVERNED_V3_VALUE_FOR_CELL"


def write_csv(path, rows, fields=None):
    with path.open("w", encoding="utf-8", newline="") as file:
        output = csv.DictWriter(file, fieldnames=fields or list(rows[0]), lineterminator="\n")
        output.writeheader()
        output.writerows(rows)


def independent_research_value(value, release_id):
    if isinstance(value, list):
        return [independent_research_value(item, release_id) for item in value]
    if not isinstance(value, dict):
        return value
    if value.get("release_id") and value["release_id"] != release_id:
        raise ValueError("Scientific output references a different Release")
    result = {
        key: independent_research_value(item, release_id) for key, item in value.items()
        if key != "release_id"
    }
    if value.get("selection_id"):
        envelope = ["fresh-resource-selection-v1", release_id, value["validation_id"]]
        expected = hash_bytes(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if value["selection_id"] != expected:
            raise ValueError("Selected evidence has an invalid release-derived identifier")
        result["selection_id"] = value["validation_id"]
    return result


def formal_preservation(baseline, current, latest_status, latest_receipt):
    _, _, _, previous_status, prior_receipt, _ = v3_data(baseline)
    previous_formal = {
        key: row for key, row in previous_status.items()
        if row["value_origin"] == "FORMAL_SELECTION"
    }
    previous_release = prior_receipt["observation_release_id"]
    latest_release = latest_receipt["observation_release_id"]
    differences = []
    rekeyed = 0
    for key, previous_cell in previous_formal.items():
        prior_value = independent_research_value(previous_cell, previous_release)
        latest_value = independent_research_value(latest_status[key], latest_release)
        changed = [name for name, value in prior_value.items() if latest_value.get(name) != value]
        if previous_cell["selection_id"] != latest_status[key]["selection_id"]:
            rekeyed += 1
        if changed:
            differences.append({"project_id": key[0], "column": key[1], "fields": changed})

    def decision(directory):
        return json.loads((directory / "decision/mcda_inputs.json").read_bytes())

    def comparable(inputs, release_id):
        return {
            (project_id, criterion): independent_research_value(entry, release_id)
            for project_id, entries in inputs["criteria_by_project"].items()
            for criterion, entry in entries.items()
            if entry["state"] == "COMPARABLE"
        }

    def observations(directory, release_id):
        rows = (directory / "observations/observations.jsonl").read_text(encoding="utf-8").splitlines()
        return {
            (entry["project_id"], entry["source_sha256"], entry["observation_id"]): independent_research_value(entry, release_id)
            for row in rows
            if (entry := json.loads(row))["observation_id"]
        }

    prior_inputs, latest_inputs = decision(baseline), decision(current)
    before = comparable(prior_inputs, previous_release)
    after = comparable(latest_inputs, latest_release)
    lost = [{"project_id": key[0], "criterion": key[1]} for key, value in before.items() if after.get(key) != value]
    prior_rank = json.loads((baseline / "decision/mcda_results.json").read_bytes())["panels"]
    latest_rank = json.loads((current / "decision/mcda_results.json").read_bytes())["panels"]
    panel_changes = sorted(name for name, result in prior_rank.items() if latest_rank.get(name) != result)
    panel_input_changes = sorted(
        name for name, result in prior_inputs["panels"].items()
        if independent_research_value(latest_inputs["panels"].get(name), latest_release)
        != independent_research_value(result, previous_release)
    )
    policy_changed = prior_inputs["policy_sha256"] != latest_inputs["policy_sha256"]
    prior_observations = observations(baseline, previous_release)
    next_observations = observations(current, latest_release)
    observation_changes = [list(key) for key, value in prior_observations.items() if next_observations.get(key) != value]
    checks = (differences, lost, panel_changes, panel_input_changes, observation_changes, policy_changed)
    return {
        "status": "FAIL" if any(checks) else "PASS",
        "comparison_identity_treatment": {
            "release_id": "Checked against each build's observation Release then omitted from cross-version comparisons",
            "selection_id": "Independently recomputed from its own Release and validation ID, then compared by stable validation ID",
        },
        "formal_cells_with_release_rekeyed_selections": rekeyed,
        "baseline_code_commit": prior_receipt["code_commit"],
        "formal_cells_checked": len(previous_formal),
        "formal_cell_differences": differences,
        "criterion_keys_checked": len(before),
        "criterion_keys_changed_or_lost": lost,
        "additional_comparable_criterion_keys": len(after.keys() - before.keys()),
        "mcda_policy_changed": policy_changed,
        "panel_inputs_changed": panel_input_changes,
        "panel_outputs_changed": panel_changes,
        "observation_rows_checked": len(prior_observations),
        "observation_rows_changed_or_lost": observation_changes,
        "additional_observation_rows": len(next_observations.keys() - prior_observations.keys()),
    }


def resource_statement_references(rows, receipt):
    references = []
    for (project, column), cell in rows.items():
        if cell.get("column_id") != "has_treo_resource" or cell["value_state"] != "PRESENT":
            continue
        if (cell["value"], cell["evidence_state"], cell["comparable"]) != ("是", "DESCRIPTIVE_ONLY", "NO"):
            raise ValueError(f"Resource statement reference has an invalid role for {project}")
        evidence = json.loads(cell["metadata_evidence"])
        release_id = receipt["observation_release_id"]
        independent_research_value(evidence, release_id)
        lineage = evidence["inputs"]
        raw_ids = json.loads(cell["input_observation_ids"])
        for key in ("scope_id", "statement_id", "source_sha256", "effective_date"):
            if not cell[key] or any(row[key] != cell[key] for row in lineage) or evidence["statement"][key] != cell[key]:
                raise ValueError(f"Resource statement reference is broken in {key} for {project}")
        if len(lineage) != 3 or len(set(raw_ids)) != 3 or [row["observation_id"] for row in lineage] != raw_ids:
            raise ValueError(f"Resource statement reference lacks exact source inputs for {project}")
        for row in lineage:
            if (row["project_id"] != project or not row["anchor_id"]
                    or not row["temporal_decision"]["evidence_ids"] or row["temporal_decision"]["status"] != "ELIGIBLE"):
                raise ValueError(f"Resource statement reference has invalid source/anchor/cutoff for {project}")
        references.append({"project_id": project, "column": column, "source_sha256": cell["source_sha256"],
                           "scope_id": cell["scope_id"], "statement_id": cell["statement_id"],
                           "input_observation_ids": raw_ids})
    return references


def projection_delta(previous, latest):
    if previous is None:
        return {"status": "NOT_RUN"}
    _, _, _, past, receipt, _ = v3_data(previous)
    changed = []
    for (project, column), old in past.items():
        new = latest[project, column]
        if (old["value_state"], old["value"]) != (new["value_state"], new["value"]):
            changed.append({"project_id": project, "column": column, "before_state": old["value_state"],
                            "after_state": new["value_state"], "after_origin": new["value_origin"]})
    return {"previous_code_commit": receipt["code_commit"], "cell_keys_checked": len(past), "display_changes": changed,
            "reason_only_or_explanation_changes": sum(
                old["reason"] != latest[key]["reason"] and (old["value_state"], old["value"])
                == (latest[key]["value_state"], latest[key]["value"]) for key, old in past.items()
            )}


def matching_source_objects(manifest_path, expected_sha):
    if manifest_path is None:
        return None
    content = manifest_path.read_bytes()
    if hash_bytes(content) != expected_sha:
        raise ValueError("Source availability overlay must use this build's exact source manifest")
    manifest = json.loads(content)
    return {
        (project_id, entry["sha256"])
        for entry in manifest["editions"]
        if entry["integrity"] == "EXACT_SHA"
        for project_id in entry["project_ids"]
    }


def run(v2, v3, out, baseline=None, sources=None, previous=None):
    archived = {name: frozen(v2, V2_DIR+"/"+name) for name in V2_FILES}
    cols, ids, prior = grid(archived[V2_FILES[0]], KEY)
    states = ledger(archived["field_status.csv"], prior.keys())
    provenance = ledger(archived["field_provenance.csv"], prior.keys())
    old_release = json.loads(archived["census_release.json"])
    old_coverage = json.loads(archived["coverage.json"])
    if old_release["census_csv_sha256"] != hash_bytes(archived[V2_FILES[0]]):
        raise ValueError("Pinned V2 Census release does not confirm exact CSV")
    columns, project_ids, current, observed, receipt, report = v3_data(v3)
    if cols != columns or set(ids) != set(project_ids):
        raise ValueError("V2 and V3 diagnostic cohorts or headings differ")
    exact_editions = matching_source_objects(sources, receipt["input_artifacts"]["sources"])
    raw, precise, methods, old_filled_cols, by_category = Counter(), Counter(), Counter(), Counter(), Counter()
    availability_counts = Counter()
    provenance_ids = {"observation_ids": set(), "attribute_ids": set()}
    populated_cells_with_ids = Counter()
    category_counts_by_column = defaultdict(Counter)
    diff, una = [], []
    for cell, old in prior.items():
        project_id, column = cell
        state, proof = states[cell], provenance[cell]
        raw[state["value_state"]] += 1
        precise[state["status"]] += 1
        if proof["value"] != old or (state["value_state"] == "PRESENT") != bool(old):
            raise ValueError(f"Frozen V2 ledger mismatch for {cell}")
        new = observed[cell]
        if state["status"].startswith("NOT_APPLICABLE"):
            una.append({"project_id":project_id,"column":column,"v2_status":state["status"],
                        "v3_state":new["value_state"],"v3_reason":new["reason"]})
        if old:
            methods[proof["method"]] += 1
            for field, identifiers in provenance_ids.items():
                references = json.loads(proof[field])
                if not isinstance(references, list) or not all(isinstance(value, str) for value in references):
                    raise ValueError(f"Malformed historical provenance references in {cell}")
                if references:
                    populated_cells_with_ids[field] += 1
                    identifiers.update(references)
            old_filled_cols[column] += 1
            category, reason = diagnostic((old, proof),(new, current[cell]),cell)
            by_category[category] += 1
            category_counts_by_column[column][category]+=1
            old_shas = set(SHA.findall(proof["source_sha256"]))
            new_shas = set(SHA.findall(new.get("source_sha256", "")))
            metadata_evidence = json.loads(new["metadata_evidence"]) if new.get("metadata_evidence") else {}
            if isinstance(metadata_evidence, dict) and SHA.fullmatch(metadata_evidence.get("source_sha256") or ""):
                new_shas.add(metadata_evidence["source_sha256"])
            if not old_shas:
                exact_state = "NO_ARCHIVED_EDITION_SHA"
            elif exact_editions is None:
                exact_state = "NOT_RUN"
            elif any((project_id, digest) in exact_editions for digest in old_shas):
                exact_state = "EXACT_PROJECT_EDITION_IN_CURRENT_MANIFEST"
            else:
                exact_state = "EXACT_PROJECT_EDITION_NOT_IN_CURRENT_MANIFEST"
            availability_counts[exact_state] += 1
            diff.append({
                "project_id":project_id, "column":column, "diagnostic":category, "reason":reason,
                "legacy_value_sha256":hash_bytes(old.encode()),"v3_value_sha256":hash_bytes(current[cell].encode()) if current[cell] else "",
                "legacy_method":proof["method"],"legacy_source_locator_bound":bool(proof["source_sha256"] and proof["locator"]),
                "v3_state":new["value_state"],"v3_origin":new.get("value_origin",""),
                "v3_data_role":new.get("data_role",""),"v3_reason":new["reason"],
                "source_sha_overlap": bool(old_shas & new_shas),
                "legacy_edition_in_current_manifest": exact_state,
                "scope_label_match":(proof["scope"]==new.get("scope")) if proof["scope"] and new.get("scope") else "",
            })
    if (raw["PRESENT"],len(una),raw["BLANK"]-len(una),precise["NOT_APPLICABLE_NO_MRE"]) != (2500,1715,528,1650):
        raise ValueError("Archived V2 denominator and state counts differ from fixed premise")
    fixed_denominator = old_coverage["gap_review"]["baseline_applicable"]
    adjusted_denominator = len(prior) - len(una)
    if old_coverage["field_status_counts"] != precise or (fixed_denominator, adjusted_denominator) != (3034, 3028):
        raise ValueError("Archived coverage statement differs from the measured ledger")
    rules_sha, rules_version, rules, static_methods = rule_inventory(v2, cols, old_filled_cols, precise, provenance, methods)
    out.mkdir(parents=True,exist_ok=False)
    write_csv(out/"v2_census_present_diagnostic.csv",diff)
    write_csv(out/"v2_not_applicable_diagnostic.csv",una)
    (out/"v2_census_rule_inventory.json").write_bytes(json_bytes(rules))
    report_sha = hash_bytes((v3/"census/census_receipt.json").read_bytes())
    v3_roles = Counter(row.get("value_origin","UNKNOWN") for row in observed.values() if row["value_state"]=="PRESENT")
    roles = {
        "registry_identity_affiliation_and_admin": (KEY,"專案名稱","開發商","未上市公司","ASX代碼",*GEO_TEXT),
        "source_reference_and_notes": (*SOURCE,"總說明"),
        "geology_and_development": (*STAGE,*DEPOSIT),
        "location": POINT,
        "forecast_and_product": FORECAST,
        "resource_and_composition": (*DIRECT_RESOURCE,"有TREO資源估計",*COMPOSITION_GROUPS),
    }
    classified = {column: name for name, fields in roles.items() for column in fields}
    historical_groups=Counter()
    for column,count in old_filled_cols.items():
        historical_groups[classified.get(column,"resource_and_composition")]+=count
    preserved = formal_preservation(baseline, v3, observed, receipt) if baseline else {"status":"NOT_RUN"}
    references = resource_statement_references(observed, receipt)
    delta = projection_delta(previous, observed)
    result = {
        "schema":"census-web-historical-diagnostic-v1","status":"FAIL" if preserved["status"]=="FAIL" else "PASS",
        "formal_baseline_preservation":preserved,
        "incremental_projection_delta": delta,
        "resource_statement_references_verified": references,
        "v2_legacy_populated_field_groups":dict(historical_groups),
        "legacy_edition_availability_in_current_manifest": dict(availability_counts),
        "source_overlay_manifest_sha256": hash_bytes(sources.read_bytes()) if sources else None,
        "scope":"V2 archival accounting against V3 Census state for stable cell keys. No V2 value promotion or raw value copy.",
        "v2_fixed_commit":V2_REF,"v2_release_science_commit":old_release["code"]["commit"],
        "v2_rule_version":rules_version,"v2_rule_sha256":rules_sha,
        "v2_archived_rules_sha256":old_release["configuration_files"]["summary_rules.json"],
        "v2_rules_match_frozen_archive":rules_sha==old_release["configuration_files"]["summary_rules.json"],
        "v2_archive_sha256":{name:hash_bytes(data) for name,data in archived.items()},
        "projects":len(ids),"columns":len(cols),"cells":len(prior),"v2_filled_cells":len(diff),
        "v2_legacy_NA":len(una),"v2_legacy_applicable_missing":raw["BLANK"]-len(una),
        "v2_exact_status_totals":dict(precise),"v2_methods_at_populated_cells":dict(methods),
        "v2_pinned_method_implementations": static_methods,
        "v2_populated_cells_with_linked_ids": dict(populated_cells_with_ids),
        "v2_distinct_referenced_ids": {key: len(ids) for key, ids in provenance_ids.items()},
        "v2_archived_historical_coverage": f"{len(diff)} / {fixed_denominator} = {len(diff) / fixed_denominator:.2%}",
        "v2_archived_reclassified_coverage": f"{len(diff)} / {adjusted_denominator} = {len(diff) / adjusted_denominator:.2%}",
        "v2_n_a_no_mre_to_v3_states":dict(Counter(r["v3_state"] for r in una if r["v2_status"]=="NOT_APPLICABLE_NO_MRE")),
        "v2_legacy_diagnostics":{label:by_category[label] for label in CLASSIFICATIONS},
        "v2_populated_cells_by_column":dict(old_filled_cols),
        "by_column":dict(category_counts_by_column),
        "v2_rule_dispositions":dict(Counter(row["disposition"] for row in rules)),
        "v3_build_receipt_sha256":hash_bytes((v3/"build_receipt.json").read_bytes()),
        "v3_census_receipt_sha256":report_sha,"v3_code_commit":receipt["code_commit"],
        "v3_census_roles":dict(v3_roles),"v3_census_states":report["cell_states"],
        "v3_science_scope":{"formal_scientific_cells":receipt["scientific_output_count"],
                            "comparable_project_criteria":receipt["comparable_project_criteria"],"panels":receipt["mcda_panels"]},
        "outputs_sha256":{path.name:hash_bytes(path.read_bytes()) for path in sorted(out.iterdir())},
    }
    (out/"census_historical_diagnostic.json").write_bytes(json_bytes(result))
    return result


_GAP_EVIDENCE = {
    "resource": ("NATIVE_RESOURCE_STATEMENT_UNBOUND", "PROJECT_DEPOSIT_DATE_CUTOFF_CATEGORY_AND_EXACT_ORE_OR_TREO_ROW"),
    "resource_formula": ("HISTORICAL_RESOURCE_FORMULA_UNREPRODUCED", "SAME_STATEMENT_VERIFIED_VALUES_AND_APPROVED_FORMULA"),
    "composition": ("OXIDE_MEMBERS_AND_DENOMINATOR_UNVERIFIED", "SAME_STATEMENT_OXIDE_ROWS_UNITS_SPECIES_AND_MASS_BASIS"),
    "location": ("OFFICIAL_FEATURE_ROLE_OR_TIME_UNVERIFIED", "OFFICIAL_NATIVE_FEATURE_ROLE_CRS_ACCURACY_AND_EFFECTIVE_DATE"),
    "stage": ("DATED_COMPLETED_MILESTONE_SCOPE_UNBOUND", "ACTUAL_COMPLETED_MILESTONE_WITH_ISSUER_SCOPE_AND_DATE"),
    "geology": ("GEOLOGIC_CLASS_AND_SCOPE_UNVERIFIED", "SCOPED_PRIMARY_DEPOSIT_GEOLOGY_DESCRIPTION"),
    "corporate": ("LEGAL_LISTING_STATUS_AS_OF_UNVERIFIED", "DATED_OFFICIAL_LISTING_OR_ENTITY_REGISTRATION"),
    "forecast": ("PRODUCT_SCENARIO_OR_PERIOD_UNVERIFIED", "SCOPED_STUDY_ENDPOINT_SCENARIO_AND_NAMED_TIME_BASIS"),
    "source": ("VERIFIED_SOURCE_ATTRIBUTION_UNBOUND", "EXACT_EDITION_WITH_PROJECT_SCOPE_AND_PUBLIC_CAPTURE"),
}


def _historical_gap_type(column, method):
    if column in DIRECT_RESOURCE:
        is_calculated_mass = column == DIRECT_RESOURCE[2] and method not in {"SOURCE_REPORTED", "REPORTED"}
        return "resource_formula" if is_calculated_mass else "resource"
    if column == "有TREO資源估計":
        return "resource"
    if column in COMPOSITION_GROUPS or re.match(r"[A-Z][a-z]?[0-9]*O[0-9]+_氧化", column):
        return "composition"
    for fields, kind in ((POINT, "location"), (STAGE, "stage"), (DEPOSIT, "geology"), (FORECAST, "forecast"),
                         (SOURCE, "source"), (("未上市公司",), "corporate")):
        if column in fields:
            return kind
    raise ValueError(f"Unreviewed historical gap field {column}")


def historical_source_gaps(v2, historical_csv, sources, out):
    """Classify the pinned historical gap denominator with exact lookup evidence only."""
    pinned = Path(__file__).resolve().parents[1] / "docs/research/census_science_historical_diagnostic.json"
    reference = json.loads(pinned.read_bytes())
    payload = historical_csv.read_bytes()
    if hash_bytes(payload) != reference["outputs_sha256"]["v2_census_present_diagnostic.csv"]:
        raise ValueError("Historical gaps require the exact 1,396-slot diagnostic ledger")
    fixed = matching_source_objects(sources, reference["source_overlay_manifest_sha256"])
    archived = {name: frozen(v2, f"{V2_DIR}/{name}") for name in (V2_FILES[0], "field_provenance.csv")}
    if any(hash_bytes(data) != reference["v2_archive_sha256"][name] for name, data in archived.items()):
        raise ValueError("Historical gap provenance differs from the pinned V2 tree")
    columns, projects, grid_values = grid(archived[V2_FILES[0]], KEY)
    proofs = ledger(archived["field_provenance.csv"], grid_values.keys())
    _, prior = csv_input(payload)
    output, field_counts, seen = [], defaultdict(Counter), set()
    for row in prior:
        if row["diagnostic"] != "FORMAL_UNAVAILABLE":
            continue
        project, column = key = row["project_id"], row["column"]
        proof = proofs[key]
        if (key in seen or proof["method"] != row["legacy_method"]
                or hash_bytes(proof["value"].encode()) != row["legacy_value_sha256"]):
            raise ValueError("Historical gap locator and canonical slot differ")
        seen.add(key)
        source_shas = set(SHA.findall(proof["source_sha256"]))
        present = {digest for digest in source_shas if (project, digest) in fixed}
        edition_status = ("EXACT_PROJECT_EDITION_IN_CURRENT_MANIFEST" if present
                          else "EXACT_PROJECT_EDITION_NOT_IN_CURRENT_MANIFEST")
        if not source_shas or not proof["locator"] or edition_status != row["legacy_edition_in_current_manifest"]:
            raise ValueError("Historical root cause requires the pinned original Project and source edition")
        evidence_type = _historical_gap_type(column, proof["method"])
        blocker, next_evidence = _GAP_EVIDENCE[evidence_type]
        state = "EVIDENCE_INSUFFICIENT" if present else "SOURCE_UNAVAILABLE"
        field_counts[column][state] += 1
        field_counts[column][blocker] += 1
        output.append({
            "project_id": project, "field_id": column, "historical_baseline_value_state": row["v3_state"],
            "historical_baseline_reason": row["v3_reason"], "source_root_state": state,
            "evidence_blocker": blocker, "next_evidence": next_evidence, "legacy_method": proof["method"],
            "legacy_value_sha256": row["legacy_value_sha256"],
            "exact_project_sha256_in_fixed": "|".join(sorted(present)),
            "exact_project_sha256_outside_fixed": "|".join(sorted(source_shas - present)),
            "source_url_hint": proof["source_url"], "original_locator_hint": proof["locator"],
            "scope_hint": proof["scope"], "effective_date_hint": proof["effective_date"],
            "mcda_relevance_hint": {"resource": "R1", "resource_formula": "R1", "composition": "S1",
                                    "location": "I1–I4", "stage": "D1"}.get(evidence_type, "NONE"),
            "historical_value_copied": False,
        })
    total = reference["v2_legacy_diagnostics"]["FORMAL_UNAVAILABLE"]
    if len(output) != total or len(projects) != 93 or len(columns) != 51:
        raise ValueError("Historical gap denominator disagrees with the pinned release")
    if out.resolve().is_relative_to(v2.resolve()):
        raise ValueError("Never write inside the V2 reference directory")
    out.mkdir(parents=True, exist_ok=False)
    listing = out / "historical_source_gap_cells.csv"
    write_csv(listing, output)
    result = {
        "schema": "historical-display-source-gap-census-v1", "status": "PASS", "historical_gap_slots": total,
        "fixed_source_manifest_sha256": reference["source_overlay_manifest_sha256"], "v2_reference": V2_REF,
        "historical_v3_baseline_commit": reference["v3_code_commit"],
        "historical_input_sha256": hash_bytes(payload), "gap_cells_sha256": hash_bytes(listing.read_bytes()),
        "by_source_state": dict(Counter(row["source_root_state"] for row in output)),
        "by_evidence_blocker": dict(Counter(row["evidence_blocker"] for row in output)),
        "by_column": {column: dict(field_counts[column]) for column in columns},
        "retained_scientific_values_from_v2": 0, "new_independent_verified_observations": 0,
    }
    (out / "historical_source_gap_receipt.json").write_bytes(json_bytes(result))
    return result


RECOVERY_BASELINE = "census-v2-recovery-baseline-v1"
EDITION_STATES = ("IN_CURRENT_MANIFEST", "NOT_IN_CURRENT_MANIFEST", "NO_ARCHIVED_EDITION_SHA")
RECOVERY_FIELDS = (
    "project_id", "column_id", "column", "v2_value", "v2_method", "v2_source_sha256", "v2_source_url",
    "v2_page", "v2_markers", "v2_locator", "v2_effective_date", "v2_observation_ids", "v2_attribute_ids",
    "v3_state", "v3_first_gate", "v3_reason", "edition_status", "exact_project_edition_sha256",
    "missing_manifest_sha256",
)
RECOVERY_RESIDUAL_FIELDS = (
    "project_id", "column_id", "v2_value", "category", "reason", "tried_routes", "source_sha256",
)
RECOVERY_OUTCOME_FIELDS = (
    "project_id", "column_id", "column", "v2_value", "v3_value", "v3_role", "outcome", "category",
    "first_open_gate", "execution_status", "reason", "source_sha256", "locator", "selection_id",
    "temporal_decision_id", "formula_sha256", "tried_routes",
)
VALUE_COMPARISONS = ("VALUE_MATCH", "EVIDENCE_UPDATED", "REFERENCE_OR_FORMAT_DIFFERENCE", "EMPTY", "NA")
_DISPLAY_SCALES = {
    "ore_mt": {"Mt": Decimal(1), "kt": Decimal("0.001"), "t": Decimal("0.000001")},
    "treo_grade_pct": {"%": Decimal(1), "ppm": Decimal("0.0001")},
    "contained_treo_kt": {"kt": Decimal(1), "t": Decimal("0.001")},
    "forecast_treo_t_per_year": {"tonnes per annum": Decimal(1), "tpa": Decimal(1)},
    "forecast_ndpr_t_per_year": {"tonnes per annum": Decimal(1), "tpa": Decimal(1)},
}
AVAILABLE_ORIGINAL = {"EXACT_BYTES_AVAILABLE", "NATIVE_PDF_REREAD"}
FORMAL_ORIGIN = {"FORMAL_SELECTION", "FORMAL_DIRECT", "FORMAL_DERIVED"}


def read_json(path):
    raw = path.read_bytes()
    data = gzip.decompress(raw) if path.suffix == ".gz" else raw
    return json.loads(data), hash_bytes(data)


def verified_release(build, attachment):
    data = attachment.read_bytes()
    release = json.loads(data)
    if (release.get("schema") != "v3-native-research-release-v1"
            or release["build_receipt_sha256"] != hash_bytes((build / "build_receipt.json").read_bytes())):
        raise ValueError("Census recovery needs the exact archived baseline build")
    return hash_bytes(data), release


def keyed_markers(claims, hints):
    by_attribute, by_observation, by_locator = {}, {}, defaultdict(set)
    for project in claims["projects"]:
        namespace = project.get("entity_namespace", "project_registry_v1")
        encoded = json.dumps([namespace, str(project["id"])], ensure_ascii=False, separators=(",", ":")).encode()
        project_id = "AU-" + hash_bytes(encoded)[:20]
        for record in project.get("attributes", []):
            markers = tuple(record.get("page_markers", ()))
            if identifier := record.get("attribute_id"):
                by_attribute[identifier] = markers
            by_locator[project_id, record["source_sha256"], record["locator"]].update(markers)
        for record in project.get("observations", []):
            by_locator[project_id, record["source_sha256"], record["locator"]].update(record.get("page_markers", ()))
    for hint in hints:
        key = hint["project_id"], hint["source_sha256"], hint["locator"]
        by_observation[hint["observation_id"]] = by_locator[key]
    return by_attribute, by_observation, by_locator


def recovery_baseline(v2, v3, release_path, sources):
    archived = {name: frozen(v2, f"{V2_DIR}/{name}") for name in (
        V2_FILES[0], "field_status.csv", "field_provenance.csv", "census_release.json", "asset_manifest.json",
        "resource_statement_observations.csv",
    )}
    archived["data/claims.json"] = frozen(v2, "data/claims.json", V2_SCIENCE)
    release = json.loads(archived["census_release.json"])
    if (release["code"]["commit"] != V2_SCIENCE or release["census_csv_sha256"] != hash_bytes(archived[V2_FILES[0]])
            or release["claims_sha256"] != hash_bytes(archived["data/claims.json"])):
        raise ValueError("V2 historical Census or claims differs from the pinned scientific release")
    columns, projects, old_values = grid(archived[V2_FILES[0]], KEY)
    states = ledger(archived["field_status.csv"], old_values.keys())
    provenance = ledger(archived["field_provenance.csv"], old_values.keys())
    current_columns, current_projects, _, current, receipt, _ = v3_data(v3)
    baseline_release, archived_v3 = verified_release(v3, release_path)
    if (columns != current_columns or set(projects) != set(current_projects)
            or receipt["input_artifacts"]["sources"] != archived_v3["source_manifest_hash"]):
        raise ValueError("Census recovery baseline differs in scope or source manifest")
    manifest = json.loads(sources.read_bytes())
    exact_project = matching_source_objects(sources, archived_v3["source_manifest_hash"])
    exact = {entry["sha256"] for entry in manifest["editions"] if entry["integrity"] == "EXACT_SHA"}
    by_attribute, by_observation, by_locator = keyed_markers(
        json.loads(archived["data/claims.json"]), csv_input(archived["resource_statement_observations.csv"])[1],
    )
    asset_index = defaultdict(list)
    for entry in json.loads(archived["asset_manifest.json"]):
        asset_index[entry["sha256"]].append({k: entry[k] for k in ("key", "kind", "role", "url")})
    cells, missing = [], defaultdict(list)
    editions, edition_shas, baseline_classes = Counter(), defaultdict(set), Counter()
    for key, value in sorted(old_values.items()):
        old, new = provenance[key], current[key]
        if (states[key]["value_state"] == "PRESENT") != bool(value) or old["value"] != value:
            raise ValueError(f"V2 archived value/state/provenance disagreement: {key}")
        if not value:
            continue
        if new["value_state"] == "PRESENT":
            classification, _ = diagnostic((value, old), (new, new["value"]), key)
            baseline_classes[classification] += 1
            continue
        project, column = key
        shas = sorted(set(SHA.findall(old["source_sha256"])))
        present = set(shas) & exact
        edition = ("IN_CURRENT_MANIFEST" if present else "NOT_IN_CURRENT_MANIFEST" if shas
                   else "NO_ARCHIVED_EDITION_SHA")
        absent = sorted(set(shas) - exact)
        scoped = [digest for digest in shas if (project, digest) in exact_project]
        markers = set().union(*(by_locator[project, digest, old["locator"]] for digest in shas))
        observation_ids = json.loads(old["observation_ids"])
        attribute_ids = json.loads(old["attribute_ids"])
        for identifier in observation_ids:
            markers.update(by_observation.get(identifier, ()))
        for identifier in attribute_ids:
            markers.update(by_attribute.get(identifier, ()))
        first_gate = "ORIGINAL" if not scoped else "NOT_RUN"
        cells.append(dict(zip(RECOVERY_FIELDS, (
            project, new["column_id"], column, value, old["method"], shas, old["source_url"], old["pdf_page"],
            sorted(markers), old["locator"], old["effective_date"], observation_ids, attribute_ids,
            new["value_state"], first_gate, new["reason"], edition, scoped, absent,
        ), strict=True)))
        editions[edition] += 1
        edition_shas[edition].update(shas)
        for digest in absent:
            missing[digest].append([project, new["column_id"]])
    return {
        "schema": RECOVERY_BASELINE, "status": "PASS", "v2_scientific_commit": V2_SCIENCE,
        "v2_archive_commit": V2_REF, "baseline_release_id": baseline_release,
        "source_manifest_sha256": archived_v3["source_manifest_hash"],
        "baseline_build_receipt_sha256": archived_v3["build_receipt_sha256"],
        "archive_input_sha256": {name: hash_bytes(data) for name, data in archived.items()},
        "baseline_counts": {
            "projects": len(projects), "columns": len(columns), "gaps": len(cells),
            "v2_present": sum(bool(v) for v in old_values.values()),
            "v3_present": sum(r["value_state"] == "PRESENT" for r in current.values()),
            "missing_source_dependency_shas": len(missing),
            "mixed_available_and_missing_cells": sum(
                r["edition_status"] == "IN_CURRENT_MANIFEST" and bool(r["missing_manifest_sha256"]) for r in cells
            ),
        },
        "baseline_v2_present_canonical_comparison": {**baseline_classes, "REMAINS_BLANK": len(cells)},
        "edition_status_counts": {state: editions[state] for state in EDITION_STATES},
        "edition_status_unique_archived_sha_counts": {state: len(edition_shas[state]) for state in EDITION_STATES},
        "exact_available_unique_sha": len(exact & edition_shas["IN_CURRENT_MANIFEST"]),
        "missing_source_dependencies": {digest: {"cells": keys, "catalog": asset_index[digest]}
                                        for digest, keys in sorted(missing.items())},
        "cells": cells,
    }


def write_recovery_baseline(result, out):
    out.mkdir(parents=True, exist_ok=False)
    matrix = out / "census_v2_recovery_baseline_v1.csv"
    rows = [{key: json.dumps(value, ensure_ascii=False, separators=(",", ":")) if isinstance(value, list) else value
             for key, value in row.items()} for row in result["cells"]]
    write_csv(matrix, rows, RECOVERY_FIELDS)
    result["matrix_sha256"] = hash_bytes(matrix.read_bytes())
    (out / "census_v2_recovery_baseline_v1.json").write_bytes(json_bytes(result))


def site_core_cells(directory, build_receipt_sha256, release_id):
    receipt, receipt_digest = read_json(directory / "display_package_receipt.json")
    display = directory / "census_display.json"
    if (receipt["status"] != "PASS" or receipt["build_receipt_sha256"] != build_receipt_sha256
            or receipt["release_id"] != release_id or receipt["files"][display.name] != hash_bytes(display.read_bytes())):
        raise ValueError("Census website display was not verified for this archived build")
    script = """
        import {readFileSync} from "node:fs";
        const {reportedCoreCells} = await import(process.argv[1]);
        const display = JSON.parse(readFileSync(process.argv[2]));
        const cells = reportedCoreCells({...display, review: display.review_only});
        process.stdout.write(JSON.stringify(Object.fromEntries(cells)));
    """
    module = Path(__file__).resolve().parents[1] / "web/assets/display.mjs"
    result = subprocess.run(["node", "--input-type=module", "-e", script, module.as_uri(), str(display)],
                            check=True, capture_output=True)
    return json.loads(result.stdout), receipt_digest


def keyed_recovery_rows(items, fields):
    rows = {tuple(row[field] for field in fields): row for row in items}
    if len(rows) != len(items):
        raise ValueError("Repeated Census key in a recovery receipt")
    return rows


def recovery_source_trace(row, raw, reviews):
    routes = []
    for digest in row["v2_source_sha256"]:
        review = reviews.get(digest, {})
        if review and review["status"] not in {
            "EXACT_TEMPORAL_ELIGIBLE", "EXACT_TEMPORAL_UNPROVEN", "DIFFERENT_EDITION", "UNAVAILABLE",
        }:
            raise ValueError("Invalid historical source recovery disposition")
        routes.append({
            "sha256": digest, "readback": raw["source_sha256"].get(digest, "NOT_RUN"),
            "acquisition_status": review.get("status", "BASELINE_MANIFEST"),
            "attempts": review.get("attempts", ()),
            "alternate_editions": [e.get("sha256", e.get("byte_sha256", "")) for e in review.get("alternate_editions", ())],
        })
    return routes


def residual_category(routes):
    if not routes:
        return 2
    if any(x["readback"] in AVAILABLE_ORIGINAL or x["acquisition_status"].startswith("EXACT_TEMPORAL_")
           for x in routes):
        return 3
    if any(item["readback"] == "NOT_RUN" and item["acquisition_status"] == "BASELINE_MANIFEST" for item in routes):
        raise ValueError("An original-source disposition was not executed")
    return 1


def residual_reason(category, sources, audit, projection):
    if category == 2:
        return "ORIGINAL", "NO_ARCHIVED_EDITION_SHA", "BLOCKED"
    if category == 1:
        status = "DIFFERENT_EDITION_NO_EXACT_HISTORICAL_BYTES" if any(
            row["acquisition_status"] == "DIFFERENT_EDITION" for row in sources
        ) else "EXACT_EDITION_BYTES_UNAVAILABLE"
        return "ORIGINAL", status, "BLOCKED"
    if not audit["routes"]:
        if all(row["acquisition_status"] == "EXACT_TEMPORAL_UNPROVEN" for row in sources):
            return "CUTOFF", "EXACT_EDITION_BYTES_AVAILABLE_PUBLIC_DATE_UNPROVEN", "BLOCKED"
        return "ORIGINAL", f'NO_REPRODUCED_TYPED_ANCHOR:{projection["reason"]}', "NOT_RUN"
    display, formal = audit["display"], audit["formal"]
    result = formal if display["status"] in {"PASS", "PRESENT", "EVIDENCE_ONLY"} else display
    return result["first_open_gate"] or "DISPLAY", result["reason"], result["status"]


def recovered_cell(row, projection, site_cell, raw, audit, source_review):
    sources = recovery_source_trace(row, raw, source_review)
    category, gate, execution, reason = "", "", "PASS", projection["reason"]
    role = projection["data_role"]
    value, locator, source = projection["value"], projection["locator"], projection["source_sha256"]
    temporal, formula = projection["temporal_decision_id"], projection["formula_sha256"]
    display_records = []
    if projection["value_state"] == "PRESENT":
        outcome = "MATCHED_VALUE" if (value == row["v2_value"] or (
            is_numeric(value) and is_numeric(row["v2_value"]) and Decimal(value) == Decimal(row["v2_value"])
        )) else "UPDATED_WITH_EVIDENCE"
    elif projection["value_state"] == "NOT_APPLICABLE":
        outcome = "EVIDENCE_BACKED_NOT_APPLICABLE"
    elif site_cell:
        outcome, value = "SOURCE_EVIDENCE_DISPLAY", site_cell["value"]
        display_records = site_cell["reported"]
        role = "|".join(sorted({record["data_role"] for record in display_records}))
        locator = "|".join(sorted({record["locator"] for record in display_records}))
        source = "|".join(sorted({record["source_sha256"] for record in display_records}))
        temporal = "|".join(sorted({record["context"]["temporal_decision_id"] for record in display_records
                                    if record["context"].get("temporal_decision_id")}))
        formula = "|".join(sorted({record["context"]["formula_sha256"] for record in display_records
                                   if record["context"].get("formula_sha256")}))
        reason = "SOURCE_EVIDENCE_IN_VERIFIED_CANDIDATE_WEBSITE"
    else:
        outcome, category = "REMAINS_BLANK", residual_category(sources)
        gate, reason, execution = residual_reason(category, sources, audit, projection)
    route_summary = {
        "source_checks": sources,
        "replay_routes": [{key: path[key] for key in ("kind", "source_sha256", "locators", "formal", "display")}
                          for path in audit["routes"]],
        "display_records": [{field: record[field] for field in (
            "source_sha256", "source_capture_sha256", "locator", "scope", "data_role", "context",
        ) if field in record} for record in display_records],
    }
    return {
        "project_id": row["project_id"], "column_id": row["column_id"], "column": row["column"],
        "v2_value": row["v2_value"], "v3_value": value, "v3_role": role, "outcome": outcome,
        "category": category, "first_open_gate": gate, "execution_status": execution, "reason": reason,
        "source_sha256": source or "|".join(row["v2_source_sha256"]), "locator": locator,
        "selection_id": projection["selection_id"], "temporal_decision_id": temporal, "formula_sha256": formula,
        "tried_routes": json.dumps(route_summary, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
    }


def projection_counts(build, cells, site):
    roles = Counter(row["data_role"] for row in cells.values() if row["value_state"] == "PRESENT")
    outcomes = Counter(row["value_state"] for row in cells.values())
    site_overlay = sum(
        row["value_state"] == "UNKNOWN" and f"{row['project_id']}:{row['column_id']}" in site for row in cells.values()
    )
    decisions = json.loads((build / "build_receipt.json").read_bytes())
    return {
        "canonical_present": outcomes["PRESENT"], "website_present": outcomes["PRESENT"] + site_overlay,
        "website_overlay_cells": site_overlay,
        "verified_descriptive": sum(row["value_state"] == "PRESENT" and row["evidence_state"] == "VALIDATED_DESCRIPTIVE"
                                    for row in cells.values()),
        "formal_science": sum(row["value_state"] == "PRESENT" and row["value_origin"] in FORMAL_ORIGIN
                              for row in cells.values()),
        "not_applicable": outcomes["NOT_APPLICABLE"], "applicable_denominator": len(cells) - outcomes["NOT_APPLICABLE"],
        "present_by_role": dict(roles), "mcda_comparable_keys": decisions["comparable_project_criteria"],
        "mcda_complete_r1_s1": decisions["mcda_panels"]["issuer_resource_composition"]["eligible_count"],
        "mcda_complete_six_domain": decisions["mcda_panels"]["six_domain"]["eligible_count"],
    }


def comparable_display_token(record, column_id, historical):
    scale = _DISPLAY_SCALES.get(column_id, {}).get(record.get("raw_unit"))
    raw = (record.get("raw_token") or "").replace(",", "")
    if scale is None or not is_numeric(raw):
        return None
    context = record["context"]
    known_chemistry = {
        "treo_grade_pct": "TREO", "contained_treo_kt": "TREO", "forecast_treo_t_per_year": "TREO",
        "forecast_ndpr_t_per_year": "NDPR_OXIDE",
    }
    if column_id in known_chemistry and context.get("chemical_basis") != known_chemistry[column_id]:
        return None
    if record["data_role"] == "FORECAST":
        if record["publication_date"] != historical["effective_date"]:
            return None
    elif record["data_role"] != "REPORTED_RESOURCE" or record["source_sha256"] not in historical["source_sha256"]:
        return None
    return Decimal(raw) * scale


def historical_value_comparison(key, old, current, site):
    state = current["value_state"]
    if state == "PRESENT":
        class_name, _ = diagnostic((old["value"], old), (current, current["value"]), key)
        return {"MATCHED": "VALUE_MATCH", "UPDATED_WITH_EVIDENCE": "EVIDENCE_UPDATED"}.get(
            class_name, "REFERENCE_OR_FORMAT_DIFFERENCE",
        )
    if state == "NOT_APPLICABLE":
        return "NA"
    if site is None:
        return "EMPTY"
    if is_numeric(old["value"]):
        expected = Decimal(old["value"])
        if any(comparable_display_token(record, current["column_id"], old) == expected for record in site["reported"]):
            return "VALUE_MATCH"
    elif site["value"] == old["value"]:
        return "VALUE_MATCH"
    return "REFERENCE_OR_FORMAT_DIFFERENCE"


def historical_comparison_grid(v2, baseline, before, after, old_site, new_site):
    payload = frozen(v2, f"{V2_DIR}/field_provenance.csv")
    if hash_bytes(payload) != baseline["archive_input_sha256"]["field_provenance.csv"]:
        raise ValueError("V2 historical value comparison needs the baseline's original archived provenance")
    historical = ledger(payload, before.keys())
    old_counts, new_counts, comparisons = Counter(), Counter(), {}
    for key in before:
        prior = historical[key]
        if not prior["value"]:
            continue
        column_id = before[key]["column_id"]
        cell_key = f"{key[0]}:{column_id}"
        left = historical_value_comparison(key, prior, before[key], old_site.get(cell_key))
        right = historical_value_comparison(key, prior, after[key], new_site.get(cell_key))
        old_counts[left] += 1
        new_counts[right] += 1
        comparisons[key] = left, right
    names = {"before": old_counts, "after": new_counts}
    counts = {view: {status: summary[status] for status in VALUE_COMPARISONS} for view, summary in names.items()}
    return comparisons, counts


def reconcile_recovery(baseline, baseline_build, current_build, current_release, audit_path, recovery_path,
                       source_path, displays, v2):
    _, _, _, before, _, _ = v3_data(baseline_build)
    _, _, _, after, _, _ = v3_data(current_build)
    candidate_id, candidate = verified_release(current_build, current_release)
    audit, audit_sha = read_json(audit_path)
    recovery, recovery_sha = read_json(recovery_path)
    source_review, source_sha = read_json(source_path)
    fixed = keyed_recovery_rows(baseline["cells"], ("project_id", "column"))
    reviewed = keyed_recovery_rows(audit["cells"], ("project_id", "column"))
    reread = keyed_recovery_rows(recovery["cells"], ("project_id", "column"))
    pins = audit["input_sha256"]
    if (audit["status"] != "PASS" or recovery["status"] != "PASS"
            or fixed.keys() != reviewed.keys() or reread.keys() != after.keys() or before.keys() != after.keys()
            or pins["baseline_build"] != baseline["baseline_build_receipt_sha256"]
            or pins["current_build"] != candidate["build_receipt_sha256"] or pins["recovery"] != recovery_sha
            or pins["fixed_cohort"] != hash_bytes(json_bytes(baseline))
            or recovery["source_manifest_sha256"] != candidate["source_manifest_hash"]
            or set(source_review["sources"]) != set(baseline["missing_source_dependencies"])):
        raise ValueError("Recovery needs audited dispositions for every fixed cell and source dependency")
    old_site, old_site_sha = site_core_cells(displays[0], pins["baseline_build"], baseline["baseline_release_id"])
    new_site, new_site_sha = site_core_cells(displays[1], pins["current_build"], candidate_id)
    if pins["baseline_display"] != old_site_sha or pins["current_display"] != new_site_sha:
        raise ValueError("Recovery audit and reconciled website must describe the same exact display packages")
    comparisons, comparison_counts = historical_comparison_grid(v2, baseline, before, after, old_site, new_site)
    results = []
    for key, row in fixed.items():
        project_column = f"{row['project_id']}:{row['column_id']}"
        result = recovered_cell(row, after[key], new_site.get(project_column), reread[key], reviewed[key],
                                source_review["sources"])
        result["baseline_website_present"] = project_column in old_site
        result["baseline_v2_comparison"], result["candidate_v2_comparison"] = comparisons[key]
        results.append(result)
    residual = [r for r in results if r["outcome"] == "REMAINS_BLANK"]
    previous, current = projection_counts(baseline_build, before, old_site), projection_counts(current_build, after, new_site)
    return results, residual, {
        "schema": "census-v2-recovery-reconciliation-v1", "status": "PASS",
        "complete_historical_reconstruction": "BLOCKED" if residual else "PASS",
        "baseline_release_id": baseline["baseline_release_id"], "candidate_release_id": candidate_id,
        "baseline_matrix_sha256": baseline["matrix_sha256"], "candidate_code_commit": candidate["code_commit"],
        "pins": {"full_cohort_gate_audit_sha256": audit_sha, "full_cohort_original_recovery_sha256": recovery_sha,
                 "source_recovery_sha256": source_sha, "baseline_display_receipt_sha256": old_site_sha,
                 "candidate_display_receipt_sha256": new_site_sha},
        "cells_accounted_for": len(results), "classification_counts": dict(Counter(r["outcome"] for r in results)),
        "v2_present_website_comparison": comparison_counts,
        "canonical_gap_website_comparison": {
            stage: {status: sum(r[f"{stage}_v2_comparison"] == status for r in results) for status in VALUE_COMPARISONS}
            for stage in ("baseline", "candidate")
        },
        "baseline_website_present_in_canonical_gaps": sum(r["baseline_website_present"] for r in results),
        "net_new_website_cells_in_canonical_gaps": sum(not r["baseline_website_present"] and r["v3_value"] != ""
                                                      for r in results),
        "residual_category_counts": dict(Counter(r["category"] for r in residual)),
        "residual_category_3_reasons": dict(Counter(r["reason"] for r in residual if r["category"] == 3)),
        "residual_first_open_gates": dict(Counter(r["first_open_gate"] for r in residual)),
        "remaining_unexecuted_typed_routes": sum(r["execution_status"] == "NOT_RUN" for r in residual),
        "archived_marker_readback": audit.get("archived_marker_readback", {}),
        "archived_marker_workload": audit.get("archived_marker_workload", {}),
        "before": previous, "after": current,
    }


def write_recovery_reconciliation(out, result, residual, receipt):
    matrix = out / "census_v2_recovery_dispositions_v1.csv"
    write_csv(matrix, result, (*RECOVERY_OUTCOME_FIELDS, "baseline_website_present",
                               "baseline_v2_comparison", "candidate_v2_comparison"))
    gaps = out / "census_v2_recovery_residual_v1.csv"
    write_csv(gaps, [{key: row[key] for key in RECOVERY_RESIDUAL_FIELDS} for row in residual], RECOVERY_RESIDUAL_FIELDS)
    receipt["outputs_sha256"] = {path.name: hash_bytes(path.read_bytes()) for path in (matrix, gaps)}
    (out / "census_v2_recovery_receipt_v1.json").write_bytes(json_bytes(receipt))


_FROZEN_DISPOSITIONS = "census_v2_recovery_dispositions_v1.csv"
_FROZEN_RESIDUAL = "census_v2_recovery_residual_v1.csv"
_REREAD_REASONS = {
    "ARCHIVED_MARKERS_PRESENT_BUT_LOCATOR_AMBIGUOUS", "ARCHIVED_MARKER_MISMATCH_ON_EXACT_NATIVE_PAGE",
    "EXACT_MARKER_REQUIRES_PURPOSE_SPECIFIC_ROLE_AND_SCOPE", "ORIGINAL_QUOTE_REQUIRES_TYPED_ATTRIBUTE_ASSERTION",
}
_PROJECTION_FAMILIES = {
    "governed_resource_selection": "resource", "governed_resource_presence": "resource",
    "approved_oxide_group_mass": "formula", "approved_same_statement_ratio": "formula",
    "approved_member_count": "formula", "approved_oxide_mass": "formula", "approved_member_presence": "formula",
    "verified_site_point": "geography", "reviewed_geological_classification": "deposit",
    "approved_completed_stage": "stage", "listing_status_review": "issuer",
    "approved_production_forecast": "forecast", "reviewed_product_description": "forecast",
    "verified_source_manifest": "source",
}
_WORK_FIELDS = (
    "project_id", "column_id", "column", "family", "projection_method", "rule_sha256",
    "prior_category", "prior_execution_status", "prior_first_open_gate", "prior_reason",
    "initial_class", "work_class", "execution_status", "first_open_gate", "reason", "detail",
    "census_before", "census_after", "website_before", "website_after", "source_sha256", "locator",
    "temporal_decision_id", "selection_id", "formula_sha256",
)


def _frozen_csv(path):
    payload = path.read_bytes()
    return gzip.decompress(payload) if path.suffix == ".gz" else payload


def _typed_rule_failure(routes):
    """Distinguish an executed rejection of an identified value from missing evidence."""
    for route in routes:
        checks = route["formal"]["checks"]
        if all(checks.get(gate, {}).get("status") == "PASS" for gate in ("ORIGINAL", "COLUMN_ROLE", "SCOPE")):
            if gate := next((gate for gate, check in checks.items()
                             if gate != "MCDA" and check["status"] == "FAIL"), None):
                yield gate, checks[gate]["reason"]


def _initial_work_class(row):
    if row["category"] in {"1", "2"}:
        return row["category"]
    if row["category"] != "3":
        raise ValueError("Unknown archived missing-evidence category")
    if (row["execution_status"] == "NOT_RUN" or row["reason"] in _REREAD_REASONS
            or row["reason"].startswith("NO_REPRODUCED_TYPED_ANCHOR:")):
        return "3b"
    return "3a" if any(_typed_rule_failure(json.loads(row["tried_routes"])["replay_routes"])) else "3c"


def _work_field(row, definitions):
    definition = definitions[row["column"]]
    if row["column_id"] != definition["column_id"]:
        raise ValueError("Archived column identity differs from the governed heading")
    method = definition["projection_method"]
    family = ("issuer" if row["column_id"] in {"asx_code", "developer"}
              else _PROJECTION_FAMILIES.get(method, "other"))
    return {"family": family, "projection_method": method}


def _historical_policy():
    from au_ree_v3.census_metadata import load_projection_policy
    from au_ree_v3.registry import load_census_columns

    columns = Path(__file__).resolve().parents[1] / "config/research_profiles/census_columns_v1.json"
    return load_projection_policy(load_census_columns(columns))


def work_ledger_input(directory):
    """Verify the immutable original set and keep the next campaign's axes independent of its gains."""
    archive_stem = "census_v2_recovery_baseline_v1"
    frozen_cohort, frozen_sha = read_json(directory / f"{archive_stem}.json.gz")
    archive_matrix = _frozen_csv(directory / f"{archive_stem}.csv.gz")
    production, production_sha = read_json(directory / "census_v2_recovery_release_receipt_v1.json")
    reconciliation, reconciliation_sha = read_json(directory / "census_v2_recovery_receipt_v1.json")
    dispositions = _frozen_csv(directory / (_FROZEN_DISPOSITIONS + ".gz"))
    residual = _frozen_csv(directory / _FROZEN_RESIDUAL)
    pins = {_FROZEN_DISPOSITIONS: hash_bytes(dispositions), _FROZEN_RESIDUAL: hash_bytes(residual)}
    if (reconciliation != production["science"]["historical_reconciliation"]
            or reconciliation["candidate_release_id"] != production["release_id"]
            or reconciliation["status"] != "PASS" or reconciliation["outputs_sha256"] != pins
            or frozen_cohort["baseline_release_id"] != reconciliation["baseline_release_id"]
            or frozen_cohort["matrix_sha256"] != reconciliation["baseline_matrix_sha256"]
            or hash_bytes(archive_matrix) != frozen_cohort["matrix_sha256"]):
        raise ValueError("Historical work ledger must come from matching archived cohort and release receipts")
    keys = "project_id", "column_id"
    source_rows = keyed_recovery_rows(frozen_cohort["cells"], keys)
    frozen_rows = keyed_recovery_rows(csv_input(archive_matrix)[1], keys)
    work_rows = keyed_recovery_rows(csv_input(dispositions)[1], keys)
    residual_rows = keyed_recovery_rows(csv_input(residual)[1], keys)
    remaining = {key for key, row in work_rows.items() if row["outcome"] == "REMAINS_BLANK"}
    if (len(work_rows) != reconciliation["cells_accounted_for"] or work_rows.keys() != source_rows.keys()
            or frozen_rows.keys() != source_rows.keys() or residual_rows.keys() != remaining
            or any(any(work_rows[key][field] != value for field, value in row.items())
                   for key, row in residual_rows.items())):
        raise ValueError("Frozen residual does not equal the set of formerly empty historical cells")
    policy = _historical_policy()
    policy_by_name = policy.by_name
    selected, initial = [], []
    for key in sorted(remaining):
        row, archived = work_rows[key], source_rows[key]
        expected = {k: json.dumps(v, ensure_ascii=False, separators=(",", ":")) if isinstance(v, list) else v
                    for k, v in archived.items()}
        if frozen_rows[key] != expected or row["v2_value"] != archived["v2_value"]:
            raise ValueError("Archived historical locator or reference value differs from the frozen matrix")
        field = _work_field(row, policy_by_name)
        category = _initial_work_class(row)
        selected.append({**archived, **field, "historical_candidate_cell": True})
        initial.append({
            **{name: row[name] for name in ("project_id", "column_id", "column", "source_sha256")}, **field,
            "rule_sha256": policy.sha256, "initial_class": category, "work_class": category,
            "prior_category": row["category"], "prior_execution_status": row["execution_status"],
            "prior_first_open_gate": row["first_open_gate"], "prior_reason": row["reason"],
            "execution_status": "NOT_RUN" if category == "3b" else row["execution_status"],
            "first_open_gate": row["first_open_gate"], "reason": row["reason"],
            "detail": "Frozen baseline before the current exact-source read.",
            "census_before": "UNKNOWN", "website_before": "UNKNOWN",
        })
    return {
        **{name: frozen_cohort[name] for name in ("archive_input_sha256", "v2_archive_commit", "v2_scientific_commit")},
        "schema": "census-v2-reread-cohort-v1", "baseline_release_id": production["release_id"],
        "baseline_source_manifest_sha256": production["study"]["source_manifest_hash"],
        "baseline_display_receipt_sha256": reconciliation["pins"]["candidate_display_receipt_sha256"],
        "census_projection_policy_sha256": policy.sha256,
        "input_sha256": {**pins, "frozen_matrix": frozen_sha, "production": production_sha,
                         "historical_reconciliation": reconciliation_sha},
        "cells": selected,
    }, initial


def _work_cross_table(rows, field):
    return {family: dict(sorted(Counter(row[field] for row in rows if row["family"] == family).items()))
            for family in sorted({row["family"] for row in rows})}


def write_work_ledger(directory, cohort, initial, rows=None, details=None, supplemental=(), evidence=None):
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "census_v2_reread_cohort.json").write_bytes(json_bytes(cohort))
    write_csv(directory / "census_v2_reread_initial.csv", initial, _WORK_FIELDS)
    receipt = {
        "schema": "census-v2-reread-work-ledger-v1", "cohort_sha256": hash_bytes(json_bytes(cohort)),
        "fixed_keys": len(initial), "initial_family_by_class": _work_cross_table(initial, "initial_class"),
        "initial_by_class": dict(Counter(row["initial_class"] for row in initial)),
        "initial_prior_execution_status": dict(Counter(row["prior_execution_status"] for row in initial)),
    }
    if rows is not None:
        write_csv(directory / "census_v2_reread_dispositions.csv", rows, _WORK_FIELDS)
        write_csv(directory / "census_v2_reread_residual.csv", (row for row in rows if row["work_class"] != "RESOLVED"), _WORK_FIELDS)
        write_csv(directory / "census_v2_reread_supplemental.csv", supplemental, _WORK_FIELDS)
        (directory / "census_v2_reread_evidence.json.gz").write_bytes(gzip.compress(json_bytes(evidence), mtime=0))
        receipt.update({
            **details, "final_family_by_class": _work_cross_table(rows, "work_class"),
            "final_family_by_open_gate": _work_cross_table(rows, "first_open_gate"),
            "final_by_class": dict(Counter(row["work_class"] for row in rows)),
            "class_transitions": {prior: dict(Counter(row["work_class"] for row in rows if row["initial_class"] == prior))
                                  for prior in sorted({row["initial_class"] for row in rows})},
            "final_by_execution_status": dict(Counter(row["execution_status"] for row in rows)),
            "supplemental_changed_keys": len(supplemental),
        })
    receipt["outputs_sha256"] = {path.name: hash_bytes(path.read_bytes()) for path in sorted(directory.iterdir())}
    (directory / "census_v2_reread_ledger_receipt.json").write_bytes(json_bytes(receipt))
    return receipt


def _receipt_lane_checks(census, *, include_selection=False):
    checks = defaultdict(list)
    attributes = census.get("attribute_assessments", {})
    for row in attributes.get("cases", ()):
        family = {"DEPOSIT_TYPE": "deposit", "DEVELOPMENT_STAGE": "stage"}.get(row["attribute_kind"])
        if family:
            keys = ("case_id", "verdict", "reason", "source_sha256", "page", "assertion", "assessment", "evidence")
            if include_selection:
                keys += ("selection", "selection_blocker")
            checks[row["project_id"], family].append({key: row[key] for key in keys if key in row})
    for row in attributes.get("issuer_current_attributes", ()):
        checks[row["project_id"], row["column_id"]].append(row)
    geography = census.get("government_geography", {})
    for row in geography.get("cells", ()):
        checks[row["project_id"], row["column_id"]].append(row)
    for row in geography.get("representative_tenements", {}).get("cases", ()):
        checks[row["project_id"], "geography"].append(row)
    for row in census.get("science_views", {}).get("rejected_derivations", ()):
        checks[row["project_id"], row["key"]].append(row)
    return checks


def _independent_reread(rows, target):
    checked = {entry["source_sha256"] for entry in target if entry["read_status"] == "PASS"}
    for row in rows:
        exact_overlap = sorted(checked.intersection(row["checked_original_sha256"]))
        yield {**row, "replay_exact_overlap": exact_overlap}


def _work_evidence(row, route, checks, projection, independent=()):
    joined = [*checks.get((row["project_id"], row["column_id"]), ()),
              *checks.get((row["project_id"], row["family"]), ())]
    return {
        "project_id": row["project_id"], "column_id": row["column_id"],
        "native_reread": route["native_reread"], "checked_routes": route["routes"],
        "purpose_results": {purpose: route[purpose] for purpose in ("display", "formal", "mcda")},
        "purpose_review_cases": joined,
        "independent_original_checks": list(_independent_reread(independent, route["native_reread"])),
        "projection_result": {field: projection[field] for field in (
            "value_state", "evidence_state", "reason", "source_sha256", "locator", "rules_sha256",
        )},
    }


def _scoped_attribute_failure(cases, reads):
    exact = {record["source_sha256"] for record in reads}
    for case in cases:
        assertion, assessment = case.get("assertion"), case.get("assessment")
        if not assertion or not assessment or not case.get("evidence"):
            continue
        if (assertion.get("source_sha256") not in exact or assertion.get("scope_kind") != "PROJECT"
                or not assessment.get("assertion_id") or assertion.get("assertion_id") != assessment["assertion_id"]):
            continue
        verdict = assessment["verdict"]
        if verdict in {"TEMPORAL_INELIGIBLE", "SCIENTIFIC_CONFLICT"}:
            yield ("TEMPORAL" if verdict == "TEMPORAL_INELIGIBLE" else "SCIENTIFIC_CONFLICT"), assessment["reason"]


def _independent_purpose_blocker(evidence, reads):
    leads = {row["source_sha256"] for row in reads if row["scoped_lexical_signals"] or row["native_role_cells"]}
    for result in evidence.get("independent_original_checks", ()):
        overlap = set(result["replay_exact_overlap"])
        if overlap and leads.issubset(overlap):
            for check in result["attempted_checks"]:
                if check["check"] == "TYPED_ATTRIBUTE_PURPOSE" and check["status"] == "BLOCKED":
                    yield check["reason"]


def _pending_work(row, archived, audit, evidence):
    first = audit["display"]["first_open_gate"] or "DISPLAY"
    attempts = evidence["native_reread"]
    reads = [record for record in attempts if record["read_status"] == "PASS"]
    exact = set(archived["v2_source_sha256"])
    examined = len(reads)
    checked_bytes = {record["source_sha256"] for record in attempts
                     if record.get("byte_status", record["read_status"]) == "PASS"}
    signals = sum(record["scoped_lexical_signals"] + record["native_role_cells"] for record in reads)
    detail = (f"SHA-verified {len(checked_bytes)} of {len(attempts)} targeted editions. "
              f"Read {examined} originals with {signals} native role or scope signals.")
    if not exact:
        return "2", "BLOCKED", "ORIGINAL", "NO_ARCHIVED_EDITION_SHA", detail
    if row["prior_category"] == "1" and not checked_bytes.intersection(exact):
        return "1", "BLOCKED", "ORIGINAL", "HISTORICAL_EXACT_EDITION_UNAVAILABLE", detail
    active = evidence["purpose_review_cases"]
    failure = next(_typed_rule_failure(audit["routes"]), None) or next(_scoped_attribute_failure(active, reads), None)
    if failure:
        return "3a", "FAIL", *failure, detail + " A bound column, source and subject reached a rejecting rule."
    if examined == 0:
        return "3c", "BLOCKED", "ORIGINAL", "NO_VERIFIED_READABLE_SOURCE_EDITION", detail
    # Formula and source projections run for every cell of those families in a checked build.
    # A separately attached domain result is needed for an executed typed review elsewhere.
    if active or row["family"] in {"formula", "source"}:
        explanation = ", ".join(sorted({entry["reason"] for entry in active if entry.get("reason")}))
        if not explanation:
            explanation = evidence["projection_result"]["reason"]
        return "3c", "BLOCKED", first, "PURPOSE_REVIEW_INSUFFICIENT", f"{detail} Existing review: {explanation}."
    if blocker := next(_independent_purpose_blocker(evidence, reads), None):
        return "3c", "BLOCKED", first, blocker, f"{detail} Independent review recorded the evidence blocker."
    if signals:
        return ("3b", "NOT_RUN", first, "SIGNALS_REQUIRE_PURPOSE_VALIDATION",
                detail + " Original evidence was located. A purpose-specific typed assessment is still outstanding.")
    return ("3c", "BLOCKED", first, "NO_BOUND_TARGET_FOUND_IN_ORIGINAL_REREAD",
            detail + " No located text or native quantity was tied to this Project and column purpose.")


def _row_overlay(cell, site):
    if cell["value_state"] != "UNKNOWN":
        return cell["value_state"], cell["value"]
    return ("PRESENT", site["value"]) if site else ("UNKNOWN", "")


def _projection_fields(current, site):
    fields = {name: current[name] for name in ("source_sha256", "locator", "temporal_decision_id", "selection_id", "formula_sha256")}
    if current["value_state"] == "UNKNOWN" and site:
        for name in ("source_sha256", "locator"):
            fields[name] = "|".join(sorted({record[name] for record in site["reported"] if record.get(name)}))
        for name in ("temporal_decision_id", "formula_sha256"):
            fields[name] = "|".join(sorted({record["context"][name] for record in site["reported"]
                                           if record["context"].get(name)}))
    return fields


def _finished_row(start, archived, route, current, site, evidence):
    state, _ = _row_overlay(current, site)
    if state != "UNKNOWN":
        work = ("RESOLVED", "PASS", "", current["reason"] if current["value_state"] != "UNKNOWN"
                else "SOURCE_EVIDENCE_IN_VERIFIED_CANDIDATE_WEBSITE", "Checked against the verified candidate outputs.")
    else:
        work = _pending_work(start, archived, route, evidence)
    return {
        **start, **dict(zip(("work_class", "execution_status", "first_open_gate", "reason", "detail"), work, strict=True)),
        **{key: value or start.get(key, "") for key, value in _projection_fields(current, site).items()},
        "census_after": current["value_state"], "website_after": state,
        "rule_sha256": current["rules_sha256"] or start["rule_sha256"],
    }


def _supplemental_work(before, after, old_site, new_site, fixed, definitions):
    for key, right in sorted(after.items()):
        project, column = key
        cell = project + ":" + right["column_id"]
        old_overlay, new_overlay = old_site.get(cell), new_site.get(cell)
        left = before[key]
        fields = ("value_state", "value", "value_origin", "evidence_state", "source_sha256", "locator")
        changed = any(right[name] != left[name] for name in fields) or _row_overlay(left, old_overlay) != _row_overlay(right, new_overlay)
        if key in fixed or not changed or _row_overlay(right, new_overlay)[0] == "UNKNOWN":
            continue
        yield {
            "project_id": project, "column": column, "column_id": right["column_id"], "work_class": "SUPPLEMENTAL",
            **_work_field({"column": column, "column_id": right["column_id"]}, definitions),
            "execution_status": "PASS", "reason": right["reason"], "rule_sha256": right["rules_sha256"],
            "census_before": left["value_state"], "census_after": right["value_state"],
            "website_before": _row_overlay(left, old_overlay)[0], "website_after": _row_overlay(right, new_overlay)[0],
            **_projection_fields(right, new_overlay),
        }


def work_lane_inputs(paths):
    checks, pins = defaultdict(list), {}
    for path in paths:
        receipt, digest = read_json(path)
        schema, source_manifest = receipt["schema"], receipt["source_manifest_sha256"]
        if not SHA.fullmatch(source_manifest) or schema in pins:
            raise ValueError("Independent reread lane sources must be pinned and its schema unique")
        pins[schema] = {"receipt_sha256": digest, "source_manifest_sha256": source_manifest}
        rows = keyed_recovery_rows(receipt["per_key"], ("project_id", "column_id"))
        for key, row in rows.items():
            if (row["status"] not in {"PASS", "FAIL", "BLOCKED", "NOT_RUN"}
                    or not row["reason"] or not all(SHA.fullmatch(sha) for sha in row["checked_original_sha256"])
                    or any(item["status"] not in {"PASS", "FAIL", "BLOCKED", "NOT_RUN"} or not item["reason"]
                           for item in row["attempted_checks"])):
                raise ValueError("Invalid independent original reread key or gate")
            checks[key].append({"receipt_schema": schema, **row})
            if purpose := receipt.get("purpose"):
                checks[key][-1]["receipt_purpose"] = purpose
    return checks, pins


def finish_work_ledger(cohort, initial, audit_path, prior, candidate, manifest_path, prior_display, current_display, v2, lanes=()):
    _, _, _, before, old_build, _ = v3_data(prior)
    _, _, _, after, new_build, census = v3_data(candidate)
    audit, audit_sha = read_json(audit_path)
    candidate_release_id, candidate_release = verified_release(candidate, manifest_path)
    audited = keyed_recovery_rows(audit["cells"], ("project_id", "column"))
    rows = keyed_recovery_rows(cohort["cells"], ("project_id", "column"))
    pins = audit["input_sha256"]
    native = audit.get("native_reread")
    if (before.keys() != after.keys() or rows.keys() != audited.keys() or audit["status"] != "PASS" or native is None
            or pins["fixed_cohort"] != hash_bytes(json_bytes(cohort))
            or pins["baseline_build"] != hash_bytes((prior / "build_receipt.json").read_bytes())
            or pins["current_build"] != candidate_release["build_receipt_sha256"]
            or old_build["input_artifacts"]["sources"] != cohort["baseline_source_manifest_sha256"]
            or native["manifest_sha256"] != candidate_release["source_manifest_hash"]
            or native["profile_sha256"] != new_build["input_artifacts"]["profile"]):
        raise ValueError("Work ledger needs exact checked builds, sources, profile and all frozen keys")
    old_site, old_receipt = site_core_cells(prior_display, pins["baseline_build"], cohort["baseline_release_id"])
    new_site, new_receipt = site_core_cells(current_display, pins["current_build"], candidate_release_id)
    if (old_receipt != pins["baseline_display"] or new_receipt != pins["current_display"]
            or old_receipt != cohort["baseline_display_receipt_sha256"]):
        raise ValueError("Work ledger display uses the wrong or non-frozen package")
    cases = _receipt_lane_checks(census)
    lane_checks, lane_pins = work_lane_inputs(lanes)
    if lane_checks.keys() - {(row["project_id"], row["column_id"]) for row in after.values()}:
        raise ValueError("Independent reread references unknown Project or Census column")
    dispositions, evidence = [], []
    for start in initial:
        key = start["project_id"], start["column"]
        site_key = start["project_id"] + ":" + start["column_id"]
        if _row_overlay(before[key], old_site.get(site_key))[0] != "UNKNOWN":
            raise ValueError("The archived missing cell already has a value in the proposed baseline")
        current, route, site = after[key], audited[key], new_site.get(site_key)
        route_evidence = _work_evidence(start, route, cases, current, lane_checks.get((key[0], start["column_id"]), ()))
        dispositions.append(_finished_row(start, rows[key], route, current, site, route_evidence))
        evidence.append(route_evidence)
    _, compare = historical_comparison_grid(v2, cohort, before, after, old_site, new_site)
    pending = sum(row["execution_status"] == "NOT_RUN" for row in dispositions)
    details = {
        "status": "PASS", "candidate_release_id": candidate_release_id,
        "native_reread_coverage": native["coverage"], "audit_sha256": audit_sha,
        "independent_lane_receipts": lane_pins,
        "independent_lane_keys_matching_exact_sources": sum(any(case["replay_exact_overlap"]
                                                              for case in row["independent_original_checks"])
                                                            for row in evidence),
        "historical_production_target_status": "BLOCKED" if pending else "PASS",
        "historical_results_pending": pending,
        "verified_builds": {"baseline": projection_counts(prior, before, old_site),
                            "candidate": projection_counts(candidate, after, new_site)},
        "historical_value_comparison": compare,
    }
    supplemental = list(_supplemental_work(before, after, old_site, new_site, rows, _historical_policy().by_name))
    return (dispositions, details, supplemental,
            {"cells": evidence, "read_sources": native["sources"], "audit_sha256": audit_sha})


_PURPOSE_BASELINE = "4deb8bd7ce2e6ffa46eabeffc07b07b83d758d90325d3f252b447625f70354ad"
_PURPOSE_PINS = {
    "census_v2_reread_ledger_receipt.json": "9a6720604319d1a0e55b52b5af3ac189f669846dcb8bcbd468cb8f7b35567a4f",
    "census_v2_reread_residual.csv": "dcc4437732e1f7818bc57ae486ae4893a14d61226226f2a3696dbc4872bbe1c3",
    "census_v2_temporal_archive_audit_v1.json": "2567ea8f55b52ff9d0d5cc5590f874c2bfe964509865748faad62a1fcd0c5675",
}
_PURPOSE_KEY = "project_id", "column_id"


def purpose_followup_input(directory):
    """Read the frozen dispositions, source traces and overlapping archive-proof scope."""
    inputs = {name: (directory / name).read_bytes() for name in _PURPOSE_PINS}
    if {name: hash_bytes(value) for name, value in inputs.items()} != _PURPOSE_PINS:
        raise ValueError("Purpose follow-up requires the exact R78 ledger and archive audit")
    ledger_receipt = json.loads(inputs["census_v2_reread_ledger_receipt.json"])
    manifest = (directory / "census_original_reread_release_manifest_v1.json").read_bytes()
    if ledger_receipt["candidate_release_id"] != hash_bytes(manifest) or hash_bytes(manifest) != _PURPOSE_BASELINE:
        raise ValueError("Purpose follow-up requires the frozen R78 candidate")
    artifacts = ledger_receipt["outputs_sha256"]
    contents = {
        "census_v2_reread_dispositions.csv": _frozen_csv(directory / "census_v2_reread_dispositions.csv.gz"),
        "census_v2_reread_evidence.json.gz": (directory / "census_v2_reread_evidence.json.gz").read_bytes(),
        "census_v2_reread_cohort.json": _frozen_csv(directory / "census_v2_reread_cohort.json.gz"),
    }
    if any(hash_bytes(payload) != artifacts[name] for name, payload in contents.items()):
        raise ValueError("Purpose follow-up original rows or exact-read receipts changed")
    rows = keyed_recovery_rows(csv_input(contents["census_v2_reread_dispositions.csv"])[1], _PURPOSE_KEY)
    residual = keyed_recovery_rows(csv_input(inputs["census_v2_reread_residual.csv"])[1], _PURPOSE_KEY)
    evidence = keyed_recovery_rows(json.loads(gzip.decompress(contents["census_v2_reread_evidence.json.gz"]))["cells"], _PURPOSE_KEY)
    cohort = json.loads(contents["census_v2_reread_cohort.json"])
    if (len(rows) != 1180 or rows.keys() != evidence.keys()
            or rows.keys() != keyed_recovery_rows(cohort["cells"], _PURPOSE_KEY).keys()
            or residual != {key: row for key, row in rows.items() if row["work_class"] != "RESOLVED"}):
        raise ValueError("Purpose follow-up residuals differ from the frozen 1,180 Census keys")
    decision = defaultdict(set)
    for source in json.loads(inputs["census_v2_temporal_archive_audit_v1.json"])["records"]:
        if source["decision18_audit_reason"] == "V2_ARCHIVE_PROOF_REVIEWED_AUTHORIZATION_PENDING":
            for cell in source["affected_cells"]:
                decision[cell["project_id"], cell["column_id"]].add(source["historical_sha256"])
    pending = {key for key, row in residual.items() if row["execution_status"] == "NOT_RUN"}
    if (len(decision) != 30 or decision.keys() - residual.keys() or len(pending) != 175
            or len({key[0] for key in pending}) != 42 or len(pending.intersection(decision)) != 7):
        raise ValueError("Purpose follow-up population or Decision 18 intersection changed")
    return rows, evidence, cohort, pending, decision, json.loads(manifest)["source_manifest_hash"]


def _purpose_followup_projection(directory, paths, v2, cohort):
    if not paths:
        return {}, {}, {}
    prior, prior_display, candidate, attachment, candidate_display = paths
    old_id, old_release = verified_release(prior, directory / "census_original_reread_release_manifest_v1.json")
    new_id, new_release = verified_release(candidate, attachment)
    _, _, _, before, old_build, _ = v3_data(prior)
    _, _, _, after, new_build, _ = v3_data(candidate)
    if (before.keys() != after.keys()
            or old_release["output_hashes"] != old_build["scientific_artifacts"]
            or new_release["output_hashes"] != new_build["scientific_artifacts"]
            or (old_release["cutoff"], old_release["timezone"]) != (new_release["cutoff"], new_release["timezone"])):
        raise ValueError("Purpose follow-up requires the matched 4,743-cell projection")
    old_site, old_display_sha = site_core_cells(prior_display, old_release["build_receipt_sha256"], old_id)
    new_site, new_display_sha = site_core_cells(candidate_display, new_release["build_receipt_sha256"], new_id)
    details = {
        "candidate_release_id": new_id, "candidate_source_manifest_sha256": new_release["source_manifest_hash"],
        "verified_builds": {"baseline": projection_counts(prior, before, old_site),
                            "candidate": projection_counts(candidate, after, new_site)},
        "display_receipt_sha256": {"baseline": old_display_sha, "candidate": new_display_sha},
    }
    if v2:
        _, details["historical_value_comparison"] = historical_comparison_grid(v2, cohort, before, after, old_site, new_site)
    return after, new_site, details


def _purpose_source_checks(store_paths, lane_checks):
    """Verify cited bytes once across all lanes, without running scientific admission."""
    from au_ree_v3.sources import ContentStore, IntegrityError

    digests = {digest for rows in lane_checks.values() for row in rows for digest in row["checked_original_sha256"]}
    for digest in sorted(digests):
        status = "ABSENT_FROM_SUPPLIED_CAS"
        for store_path in store_paths:
            try:
                ContentStore(store_path).read(digest)
            except FileNotFoundError:
                continue
            except IntegrityError:
                status = "SHA_MISMATCH_IN_SUPPLIED_CAS"
                continue
            status = "PASS"
            break
        yield digest, status


def _purpose_check_sources(check, checked):
    evidence = check.get("evidence") or check.get("detail") or check.get("quote") or check.get("observation")
    if (not check.get("method") or not evidence or check["status"] == "NOT_RUN"
            or check.get("check") in {"ORIGINAL", "CAS_BYTES", "SOURCE_READ"}):
        return set()
    digest = check.get("source_sha256") or (evidence.get("source_sha256") if isinstance(evidence, dict) else None)
    declared = set(check.get("source_sha256s", ()))
    if digest:
        declared.add(digest)
    if declared:
        return declared & checked
    return checked if len(checked) == 1 else set()


def _executed_purpose_checks(domain_reviews, exact_sources):
    """Bind scientific check executions to the exact bytes they actually used."""
    for review in domain_reviews:
        checked = set(review["checked_original_sha256"]) & exact_sources
        for check in review["attempted_checks"]:
            if proven := _purpose_check_sources(check, checked):
                yield review, check, proven


def _purpose_terminal(review, check):
    if check["status"] != review["status"] or review["status"] not in {"FAIL", "BLOCKED"}:
        return False
    return review["status"] == "BLOCKED" or bool(check.get("typed_observation") or review.get("typed_observation"))


def _purpose_status(row, traces, reviews, source_checks, target, projection, site):
    if projection and _row_overlay(projection, site)[0] != "UNKNOWN":
        reason = projection["reason"] if projection["value_state"] != "UNKNOWN" else "SOURCE_EVIDENCE_IN_VERIFIED_CANDIDATE_WEBSITE"
        return "RESOLVED", "PASS", "", reason
    domain_reviews = [review for review in reviews if review.get("receipt_purpose") != "TEMPORAL"]
    if not target or not domain_reviews:
        if projection and row["execution_status"] == "PASS":
            return "3b", "NOT_RUN", "PROJECTION", "PRIOR_VERIFIED_PROJECTION_ABSENT_IN_CANDIDATE"
        return tuple(row[field] for field in ("work_class", "execution_status", "first_open_gate", "reason"))
    known_leads = {item["source_sha256"] for item in traces if item["read_status"] == "PASS"
                   and (item["scoped_lexical_signals"] or item["native_role_cells"])}
    exact_sources = {digest for digest, status in source_checks.items() if status == "PASS"}
    executed = list(_executed_purpose_checks(domain_reviews, exact_sources))
    reviewed_sources = {digest for _, _, digests in executed for digest in digests}
    if any(review["status"] == "NOT_RUN" for review in domain_reviews) or known_leads - reviewed_sources:
        return "3b", "NOT_RUN", row["first_open_gate"], "VERIFIED_PURPOSE_ROUTES_STILL_PENDING"
    terminals = [(review, check) for review, check, _ in executed if _purpose_terminal(review, check)]
    if not terminals or any(review["status"] == "PASS" for review in domain_reviews):
        return "3b", "NOT_RUN", row["first_open_gate"], "PURPOSE_OR_VERIFIED_PROJECTION_UNFINISHED"
    blocker = next(((review, check) for review, check in terminals if review["status"] == "BLOCKED"), None)
    review, check = blocker or terminals[0]
    return ("3c" if blocker else "3a"), review["status"], check["check"], check["reason"]


def _purpose_followup_cell(key, row, origin, reviews, checks, pending, archive_sources, projection, site):
    reviewed = sorted(reviews, key=lambda entry: entry["receipt_schema"])
    kind, status, gate, reason = _purpose_status(
        row, origin["native_reread"], reviewed, checks, pending or bool(archive_sources), projection, site,
    )
    website_state, website_value = _row_overlay(projection, site) if projection else ("NOT_RUN", "")
    return {
        "project_id": key[0], "column_id": key[1], "family": row["family"],
        "baseline_pending_scope": pending, "archive_proof_scope": bool(archive_sources),
        "baseline_execution_status": row["execution_status"], "baseline_work_class": row["work_class"],
        "baseline_first_open_gate": row["first_open_gate"], "baseline_reason": row["reason"],
        "baseline_census_state": row["census_after"],
        "baseline_website_state": row["website_after"], "work_class": kind, "execution_status": status,
        "first_open_gate": gate, "reason": reason,
        "census_state": projection["value_state"] if projection else "NOT_RUN",
        "census_value": projection["value"] if projection else "",
        "website_state": website_state, "website_value": website_value,
        "data_role": projection["data_role"] if projection else "",
        "formal_science": bool(projection and projection["value_state"] == "PRESENT"
                               and projection["value_origin"] in FORMAL_ORIGIN),
        "projection": _projection_fields(projection, site) if projection else None,
        "decision18_associated_sha256": sorted(archive_sources),
        "original_readback": origin["native_reread"], "purpose_lanes": reviewed,
    }


def _purpose_counts(combined, members):
    result = {}
    for name, keys in members.items():
        rows = [combined[key] for key in keys]
        result[name] = {
            "keys": len(rows), "execution_status": dict(Counter(row["execution_status"] for row in rows)),
            "work_class": dict(Counter(row["work_class"] for row in rows)),
            "class_transitions": {kind: dict(Counter(row["work_class"] for row in rows if row["baseline_work_class"] == kind))
                                  for kind in sorted({row["baseline_work_class"] for row in rows})},
            "first_open_gates": dict(Counter(row["first_open_gate"] for row in rows if row["first_open_gate"])),
            "not_run_by_family": dict(Counter(row["family"] for row in rows if row["execution_status"] == "NOT_RUN")),
            "census_added": sum(row["baseline_census_state"] == "UNKNOWN" and row["census_state"] == "PRESENT" for row in rows),
            "website_added": sum(row["baseline_website_state"] == "UNKNOWN" and row["website_state"] == "PRESENT" for row in rows),
            "formal_science_added": sum(row["baseline_census_state"] == "UNKNOWN" and row["formal_science"] for row in rows),
            "recorded_current_work": sum(bool(row["purpose_lanes"]) for row in rows),
        }
    return result


def write_purpose_followup(directory, output, store_paths, lane_paths=(), projections=None, v2=None, source_manifest=None):
    rows, evidence, cohort, pending, decision, base_manifest = purpose_followup_input(directory)
    after, site, verified = _purpose_followup_projection(directory, projections, v2, cohort)
    reviews, pins = work_lane_inputs(lane_paths)
    target = pending | decision.keys()
    manifest_hashes = {base_manifest, verified.get("candidate_source_manifest_sha256")}
    if source_manifest:
        _, staged_sha = read_json(source_manifest)
        if projections and staged_sha not in manifest_hashes:
            raise ValueError("Supplied source manifest differs from the verified candidate")
        manifest_hashes.add(staged_sha)
        verified["staged_source_manifest_sha256"] = staged_sha
    if reviews.keys() - target or any(pin["source_manifest_sha256"] not in manifest_hashes for pin in pins.values()):
        raise ValueError("Purpose follow-up lane refers outside the matched keys or candidate source manifest")
    source_checks = dict(_purpose_source_checks(store_paths, reviews))
    combined = {}
    for key, row in sorted(rows.items()):
        current = after.get((key[0], row["column"]))
        site_cell = site.get(":".join(key))
        combined[key] = _purpose_followup_cell(key, row, evidence[key], reviews.get(key, ()), source_checks,
                                               key in pending, decision.get(key, ()), current, site_cell)
    counts = _purpose_counts(combined, {"pending_175": pending, "archive_proof_30": decision,
                                       "union_198": target, "other_fixed_982": rows.keys() - target,
                                       "frozen_1180": rows})
    remaining = counts["pending_175"]["execution_status"].get("NOT_RUN", 0)
    output.mkdir(parents=True, exist_ok=False)
    detail_path = output / "census_purpose_followup_review.json"
    detail_path.write_bytes(json_bytes({"original_byte_checks": source_checks, "cells": [combined[key] for key in sorted(target)]}))
    csv_path = output / "census_purpose_followup_dispositions.csv"
    excluded = {"original_readback", "purpose_lanes", "projection", "decision18_associated_sha256"}
    write_csv(csv_path, [{k: v for k, v in row.items() if k not in excluded} for row in combined.values()])
    receipt = {
        "schema": "census-purpose-followup-receipt-v1", "status": "PASS", "baseline_release_id": _PURPOSE_BASELINE,
        "baseline_pins": _PURPOSE_PINS, "cohorts": counts, "overlap": len(pending.intersection(decision)),
        "purpose_target_status": "BLOCKED" if remaining else "PASS", "pending_175_remaining": remaining,
        "lane_input_pins": pins, "source_bytes": dict(Counter(source_checks.values())), **verified,
        "outputs_sha256": {path.name: hash_bytes(path.read_bytes()) for path in (detail_path, csv_path)},
    }
    (output / "census_purpose_followup_receipt.json").write_bytes(json_bytes(receipt))
    return receipt


_PURPOSE_GAP_CODE = "PURPOSE_REVIEW_INSUFFICIENT"
_PURPOSE_GAP_BASELINE = "6ae789d2afb781bfb8f4f5f1558f242e2fe02ddbfe70ba49b79cf9f9b8905b07"
_PURPOSE_GAP_LEDGER = "ab75bab40eb80f93c1e2d30119b0fcd8dba51bcfda0eb86b2341e4ab1411c641"
_PURPOSE_GAP_FAMILIES = {"deposit": 35, "geography": 68, "issuer": 69, "stage": 9}
_PURPOSE_GAP_GATES = {
    "deposit": "TYPED_DEPOSIT_PURPOSE", "geography": "LOCATION_PURPOSE",
    "issuer": "ISSUER_LISTING_PURPOSE", "stage": "TYPED_STAGE_PURPOSE",
}


def purpose_gap_input(directory):
    """Read the verified R79 disposition and legacy routes without reinterpreting historical values."""
    stem = "census_archived_publication_release"
    release, release_id = read_json(directory / f"{stem}_manifest_v1.json")
    receipt, receipt_sha = read_json(directory / f"{stem}_receipt_v1.json")
    disposition = _frozen_csv(directory / "census_r79_purpose_dispositions_v1.csv.gz")
    proof = receipt["methods"]["purpose_work"]
    if (release_id != _PURPOSE_GAP_BASELINE or receipt["release_id"] != release_id
            or receipt["status"] != "PASS" or proof["status"] != "PASS"
            or hash_bytes(disposition) != _PURPOSE_GAP_LEDGER
            or proof["outputs_sha256"]["census_purpose_followup_dispositions.csv"] != _PURPOSE_GAP_LEDGER):
        raise ValueError("Purpose gap review requires the frozen R79 release and disposition")
    rows = keyed_recovery_rows(csv_input(disposition)[1], _PURPOSE_KEY)
    historical, evidence, cohort, _, _, _ = purpose_followup_input(directory)
    if rows.keys() != historical.keys():
        raise ValueError("R79 disposition is not the frozen 1,180-key work cohort")
    gaps = {key for key, row in rows.items() if row["reason"] == _PURPOSE_GAP_CODE}
    population = Counter(rows[key]["family"] for key in gaps)
    if population != {**_PURPOSE_GAP_FAMILIES, "formula": 479}:
        raise ValueError("R79 generic reason cohort differs from the frozen denominators")
    pins = {"disposition_sha256": _PURPOSE_GAP_LEDGER, "receipt_sha256": receipt_sha,
            "source_manifest_sha256": release["source_manifest_hash"]}
    return rows, evidence, cohort, gaps, pins


def _read_gap_source(stores, digest):
    for store in stores:
        try:
            return store.read(digest)
        except FileNotFoundError:
            continue
    raise FileNotFoundError(digest)


def _gap_reread(fixed, sources, profile, paths, ocr_model):
    from au_ree_v3.cohort_reread import reread_cohort
    from au_ree_v3.documents import DocumentCache, OCRConfig
    from au_ree_v3.sources import ContentStore

    stores = [ContentStore(path) for path in paths]
    ocr = OCRConfig(ocr_model) if ocr_model else None
    return reread_cohort(fixed, sources, profile, lambda digest: _read_gap_source(stores, digest), DocumentCache(), ocr)


def _gap_build(directory, paths, cohort, v2):
    previous, previous_display, candidate, manifest, candidate_display = paths
    old_id, old_release = verified_release(previous, directory / "census_archived_publication_release_manifest_v1.json")
    new_id, new_release = verified_release(candidate, manifest)
    _, _, _, before, old_build, _ = v3_data(previous)
    _, _, _, after, new_build, census = v3_data(candidate)
    if (old_id != _PURPOSE_GAP_BASELINE or before.keys() != after.keys()
            or old_release["output_hashes"] != old_build["scientific_artifacts"]
            or new_release["output_hashes"] != new_build["scientific_artifacts"]
            or (old_release["cutoff"], old_release["timezone"]) != (new_release["cutoff"], new_release["timezone"])):
        raise ValueError("Purpose gap review needs matched verified Census releases")
    old_site, old_display_sha = site_core_cells(previous_display, old_release["build_receipt_sha256"], old_id)
    site, display_sha = site_core_cells(candidate_display, new_release["build_receipt_sha256"], new_id)
    details = {"candidate_release_id": new_id, "build_receipt_sha256": new_release["build_receipt_sha256"],
               "display_receipt_sha256": {"baseline": old_display_sha, "candidate": display_sha},
               "verified_builds": {"baseline": projection_counts(previous, before, old_site),
                                   "candidate": projection_counts(candidate, after, site)}}
    if v2:
        _, details["historical_value_comparison"] = historical_comparison_grid(v2, cohort, before, after, old_site, site)
    observations = defaultdict(list)
    for line in (candidate / "observations/observations.jsonl").read_bytes().splitlines():
        row = json.loads(line)
        if row.get("selected_for_census"):
            observations[row["project_id"]].append(row)
    return keyed_recovery_rows(after.values(), _PURPOSE_KEY), site, new_build, census, observations, details


def _gap_cases(evidence, key, family, by_purpose, holders):
    joined = [*by_purpose[key], *by_purpose[key[0], family]]
    if family == "issuer" and key[0] in holders:
        holder = holders[key[0]]
        issuer = holder.get("issuer") or {}
        if issuer.get("reason"):
            joined.insert(0, {"project_id": key[0], "reason": issuer["reason"],
                              "origin": "PROJECT_HOLDER_AND_LISTING_REVIEW", "holder_review": holder})
    if family == "formula":
        aliases = {"reported_oxide_sum_kt": "complete_oxide_sum_kt",
                   "recalculated_magnet_oxide_kt": "magnet_recalculated_kt", "magnet_oxide_kt": "mreo_kt"}
        if key[1] in aliases:
            joined.extend(by_purpose[key[0], aliases[key[1]]])
    return joined, evidence[key]["purpose_review_cases"]


def _gap_typed_result(family, cases, reads):
    usable = [row for row in reads if row["read_status"] == "PASS"]
    ready = [row for row in cases if not row.get("selection_blocker") and (
        row.get("verdict") == "VALIDATED" or row.get("status") == "PASS" or row.get("state") == "PASS"
    )]
    if ready:
        return "3b", "NOT_RUN", "PROJECTION", "VALIDATED_TYPED_RESULT_NOT_PROJECTED"
    reasons = list(dict.fromkeys(reason for row in cases if (
        reason := row.get("selection_blocker") or row.get("reason")
    ) and reason != _PURPOSE_GAP_CODE))
    if not usable and not reasons:
        return "3c", "BLOCKED", "ORIGINAL", "NO_SHA_VERIFIED_READABLE_NATIVE_OR_OFFICIAL_EDITION"
    if not reasons:
        return "3b", "NOT_RUN", _PURPOSE_GAP_GATES[family], "CURRENT_TYPED_PURPOSE_REVIEW_NOT_RUN"
    reason = reasons[0]
    if family == "geography":
        reason = next((code for code in reasons if code != "NO_VERIFIED_PROJECT_TENEMENT_LIST"), reason)
    return "3c", "BLOCKED", _PURPOSE_GAP_GATES[family], reason


def _gap_formula_result(key, historical, current, cases, observations):
    from au_ree_v3.census_composition_formulas import (
        FORMULAS, OXIDES, REGISTRY_SHA256, historical_recipe, required_candidate_operands,
    )
    from au_ree_v3.oxide_derivations import FORMULA as MREO_FORMULA, OXIDE_FORMULA_REGISTRY_SHA256

    domain = [row for row in cases if row.get("reason") and row.get("status") in {"INSUFFICIENT_CONTEXT", "SCIENTIFIC_CONFLICT"}]
    method = historical_recipe({**historical, "historical_method": historical["v2_method"]})
    recipes = [method] if method else [rule for rule in FORMULAS if key[1] in rule.outputs]
    roles = {row["variable"] for row in observations}
    support = [{"formula_id": rule.id, "formula_registry_sha256": REGISTRY_SHA256,
                "required_roles": required_candidate_operands(rule, key[1])}
               for rule in recipes]
    if not recipes and key[1] == "magnet_oxide_kt":
        support.append({"formula_id": MREO_FORMULA["id"], "formula_registry_sha256": OXIDE_FORMULA_REGISTRY_SHA256,
                        "required_roles": ("ore_mt", "grade", "mreo_ppm")})
    roles_present = roles | ({"any_disclosed_oxide"} if roles.intersection(OXIDES) else set())
    for route in support:
        route["required_roles_not_in_selected_observations"] = sorted(set(route["required_roles"]) - roles_present)
    detail = {"registered_formula_routes": support, "selected_quantity_roles": sorted(roles),
              "selected_input_observations": [row["observation_id"] for row in observations],
              "canonical_projection_reason": current["reason"]}
    if current["reason"] == "NO_SELECTED_MRE":
        reason = "NO_SELECTED_MATCHED_MINERAL_RESOURCE_STATEMENT"
    elif domain:
        reason = domain[0]["reason"]
    elif not recipes and key[1] == "magnet_oxide_kt":
        reason = "MISSING_GOVERNED_SAME_STATEMENT_REPORTED_MAGNET_OXIDE_INPUT"
    else:
        reason = "NO_APPROVED_SAME_STATEMENT_FORMULA_INPUT_SET"
    return ("3c", "BLOCKED", "FORMULA_INPUTS", reason), detail


def _gap_row(row, current, site, assessment):
    projected, value = _row_overlay(current, site)
    if projected != "UNKNOWN":
        reason = current["reason"] if current["value_state"] != "UNKNOWN" else "SOURCE_EVIDENCE_IN_VERIFIED_CANDIDATE_WEBSITE"
        outcome = "RESOLVED", "PASS", "", reason
    elif assessment:
        outcome = assessment
    elif row["execution_status"] == "PASS":
        outcome = "3b", "NOT_RUN", "PROJECTION", "PRIOR_VERIFIED_PROJECTION_ABSENT_IN_CANDIDATE"
    else:
        outcome = tuple(row[field] for field in ("work_class", "execution_status", "first_open_gate", "reason"))
    return {
        **{field: row[field] for field in (*_PURPOSE_KEY, "family")},
        "baseline_execution_status": row["execution_status"], "baseline_work_class": row["work_class"],
        "baseline_first_open_gate": row["first_open_gate"], "baseline_reason": row["reason"],
        "baseline_census_state": row["census_state"], "baseline_website_state": row["website_state"],
        **dict(zip(("work_class", "execution_status", "first_open_gate", "reason"), outcome, strict=True)),
        "census_state": current["value_state"], "census_value": current["value"], "website_state": projected,
        "website_value": value, "data_role": current["data_role"],
        "formal_science": current["value_state"] == "PRESENT" and current["value_origin"] in FORMAL_ORIGIN,
    }


def _gap_details(rows, gaps, historical, prior, current, site, assessments, observations, reread):
    by_purpose = _receipt_lane_checks(assessments, include_selection=True)
    holder_rows = assessments["attribute_assessments"].get("project_holder_review", {}).get("rows", ())
    holders = {row["project_id"]: row for row in holder_rows}
    details, combined = {}, {}
    for key, row in sorted(rows.items()):
        projection, overlay = current[key], site.get(":".join(key))
        family = row["family"]
        result, formula = None, None
        if key in gaps:
            current_checks, previous = _gap_cases(prior, key, family, by_purpose, holders)
            reads = reread.get(key, ())
            if family == "formula":
                result, formula = _gap_formula_result(key, historical[key], projection, current_checks, observations[key[0]])
            else:
                result = _gap_typed_result(family, current_checks, reads)
            details[key] = {"original_readback": reads, "previous_purpose_checks": previous,
                            "current_purpose_checks": current_checks, "formula_inputs": formula,
                            "canonical_projection": _projection_fields(projection, overlay)}
        combined[key] = _gap_row(row, projection, overlay, result)
    return combined, details


def write_purpose_gap_details(directory, output, projections, source_path, profile_path, stores, *, ocr_model=None, v2=None):
    """Resolve vague reasons against native source reread and the archived typed-purpose build."""
    from au_ree_v3.registry import load_profile

    rows, evidence, cohort, gaps, pins = purpose_gap_input(directory)
    historical = keyed_recovery_rows(cohort["cells"], _PURPOSE_KEY)
    after, site, build, census, observations, verified = _gap_build(directory, projections, cohort, v2)
    profile = load_profile(profile_path)
    sources, source_sha = read_json(source_path)
    if build["input_artifacts"]["profile"] != profile.sha256 or build["input_artifacts"]["sources"] != source_sha:
        raise ValueError("Purpose gap reread sources or profile differ from the checked candidate")
    nonformula = {key for key in gaps if rows[key]["family"] != "formula"}
    native, report = _gap_reread({key: historical[key] for key in nonformula}, sources, profile, stores, ocr_model)
    combined, details = _gap_details(rows, gaps, historical, evidence, after, site, census, observations, native)
    remaining = Counter(row["reason"] for row in combined.values() if row["reason"] == _PURPOSE_GAP_CODE)
    pending = sum(row["execution_status"] == "NOT_RUN" for row in combined.values())
    output.mkdir(parents=True, exist_ok=False)
    disposition = output / "census_purpose_gap_dispositions.csv"
    traces = output / "census_purpose_gap_evidence.json.gz"
    write_csv(disposition, list(combined.values()))
    traces.write_bytes(gzip.compress(json_bytes({"native_sources": report["sources"],
                                                "cells": [{**combined[key], **details[key]} for key in sorted(details)]}), mtime=0))
    receipt = {
        "schema": "census-purpose-gap-details-v1", "status": "BLOCKED" if pending or remaining else "PASS",
        "baseline_release_id": _PURPOSE_GAP_BASELINE, "baseline_pins": pins,
        **verified, "source_manifest_sha256": source_sha, "profile_sha256": profile.sha256,
        "target_nonformula_by_family": _PURPOSE_GAP_FAMILIES,
        "formula_upstream_followups": len(gaps - nonformula), "total_frozen_keys": len(rows),
        "native_coverage": report["coverage"], "generic_reason_remaining": sum(remaining.values()),
        "not_run_remaining": pending, "execution_status": dict(Counter(row["execution_status"] for row in combined.values())),
        "nonformula_status": dict(Counter(combined[key]["execution_status"] for key in nonformula)),
        "first_blockers_by_family": _work_cross_table([combined[key] for key in gaps], "reason"),
        "outputs_sha256": {path.name: hash_bytes(path.read_bytes()) for path in (disposition, traces)},
    }
    (output / "census_purpose_gap_receipt.json").write_bytes(json_bytes(receipt))
    return receipt


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v2-root",type=Path)
    parser.add_argument("--v3-build",type=Path)
    parser.add_argument("--historical-gaps", type=Path, help="Classify the pinned historical display gap CSV")
    parser.add_argument("--recovery-cohort", type=Path, metavar="BASELINE_RELEASE_MANIFEST",
                        help="Enumerate all historically populated cells still empty in this archived V3 build")
    parser.add_argument("--recovery-reconcile", type=Path, nargs=4,
                        metavar=("CANDIDATE_BUILD", "CANDIDATE_MANIFEST", "COHORT_AUDIT", "ORIGINAL_RECOVERY"),
                        help="Join the fixed recovery cohort to the verified candidate outputs and executed gates")
    parser.add_argument("--recovery-sources", type=Path, metavar="SOURCE_ACQUISITION_RECEIPT")
    parser.add_argument("--recovery-displays", type=Path, nargs=2, metavar=("BASELINE_DISPLAY", "CANDIDATE_DISPLAY"))
    parser.add_argument("--work-ledger", type=Path, metavar="ARCHIVED_RESEARCH_DIRECTORY",
                        help="Freeze the remaining historical keys from the published reconciliation")
    parser.add_argument("--work-ledger-results", type=Path, nargs=6,
                        metavar=("AUDIT", "PRIOR_BUILD", "CANDIDATE_BUILD", "CANDIDATE_MANIFEST", "PRIOR_DISPLAY", "CANDIDATE_DISPLAY"))
    parser.add_argument("--work-ledger-lane", action="append", type=Path, default=[], metavar="INDEPENDENT_REREAD_RECEIPT",
                        help="Attach a Project and column keyed independent reread without changing formal admission")
    parser.add_argument("--purpose-followup", type=Path, metavar="ARCHIVED_RESEARCH_DIRECTORY",
                        help="Verify the fixed purpose and archive-proof cohorts against exact reread receipts")
    parser.add_argument("--purpose-gap-details", type=Path, metavar="ARCHIVED_RESEARCH_DIRECTORY",
                        help="Re-examine the R79 generic purpose reasons against an archived candidate")
    parser.add_argument("--reread-profile", type=Path)
    parser.add_argument("--reread-ocr-model", type=Path)
    parser.add_argument("--purpose-cas", type=Path, action="append", default=[], metavar="CONTENT_STORE")
    parser.add_argument("--purpose-source-manifest", type=Path, metavar="STAGED_SOURCE_MANIFEST",
                        help="Match staged purpose receipts before a candidate projection exists")
    parser.add_argument("--followup-projections", type=Path, nargs=5,
                        metavar=("PRIOR_BUILD", "PRIOR_DISPLAY", "CANDIDATE_BUILD", "CANDIDATE_MANIFEST", "CANDIDATE_DISPLAY"))
    parser.add_argument("--v3-baseline",type=Path)
    parser.add_argument("--sources", type=Path)
    parser.add_argument("--v3-previous", type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if args.v2_root and args.out.resolve().is_relative_to(args.v2_root.resolve()):
        raise ValueError("Never write inside the V2 reference directory")
    if args.purpose_gap_details:
        if not all((args.followup_projections, args.sources, args.reread_profile, args.purpose_cas)):
            parser.error("--purpose-gap-details needs projections, sources, reread profile, and purpose CAS")
        result = write_purpose_gap_details(args.purpose_gap_details, args.out, args.followup_projections,
                                           args.sources, args.reread_profile, args.purpose_cas,
                                           ocr_model=args.reread_ocr_model, v2=args.v2_root)
        print({key: result[key] for key in ("status", "generic_reason_remaining", "not_run_remaining", "nonformula_status")})
        raise SystemExit(result["status"] != "PASS")
    if args.purpose_followup:
        if args.work_ledger or args.work_ledger_results or not args.purpose_cas:
            parser.error("--purpose-followup requires --purpose-cas and a separate archived work-ledger command")
        print(write_purpose_followup(args.purpose_followup, args.out, args.purpose_cas, args.work_ledger_lane,
                                     args.followup_projections, args.v2_root, args.purpose_source_manifest))
        raise SystemExit(0)
    if args.purpose_cas or args.followup_projections or args.purpose_source_manifest:
        parser.error("Purpose CAS and projections need --purpose-followup")
    if args.work_ledger:
        cohort, initial = work_ledger_input(args.work_ledger)
        if args.work_ledger_results and not args.v2_root:
            parser.error("--work-ledger-results requires the pinned --v2-root for coverage comparison")
        if args.work_ledger_lane and not args.work_ledger_results:
            parser.error("--work-ledger-lane needs --work-ledger-results")
        result = (finish_work_ledger(cohort, initial, *args.work_ledger_results, args.v2_root, lanes=args.work_ledger_lane)
                  if args.work_ledger_results else ())
        print(write_work_ledger(args.out, cohort, initial, *result))
        raise SystemExit(0)
    if not args.v2_root or args.work_ledger_results or args.work_ledger_lane:
        parser.error("other diagnostics require --v2-root; --work-ledger-results requires --work-ledger")
    if args.recovery_cohort:
        if not args.v3_build or not args.sources or args.historical_gaps:
            parser.error("--recovery-cohort requires --v3-build and --sources")
        result = recovery_baseline(args.v2_root, args.v3_build, args.recovery_cohort, args.sources)
        write_recovery_baseline(result, args.out)
        if args.recovery_reconcile:
            if not args.recovery_sources or not args.recovery_displays:
                parser.error("--recovery-reconcile requires --recovery-sources and --recovery-displays")
            rows, residual, receipt = reconcile_recovery(result, args.v3_build, *args.recovery_reconcile,
                                                         args.recovery_sources, args.recovery_displays, args.v2_root)
            write_recovery_reconciliation(args.out, rows, residual, receipt)
            print({k: receipt[k] for k in ("status", "cells_accounted_for", "classification_counts", "residual_category_counts")})
            raise SystemExit(receipt["status"] != "PASS")
        print({k: result[k] for k in ("status", "baseline_counts", "edition_status_counts", "matrix_sha256")})
        raise SystemExit(result["status"] != "PASS")
    if args.historical_gaps:
        if not args.sources or args.v3_build:
            parser.error("--historical-gaps requires --sources and is independent of --v3-build")
        result = historical_source_gaps(args.v2_root, args.historical_gaps, args.sources, args.out)
        print({key: result[key] for key in ("status", "historical_gap_slots", "by_source_state", "gap_cells_sha256")})
        raise SystemExit(result["status"] != "PASS")
    if not args.v3_build:
        parser.error("--v3-build is required for the standard coverage diagnostic")
    result=run(args.v2_root,args.v3_build,args.out,args.v3_baseline,args.sources,args.v3_previous)
    print({key:result[key] for key in ("status","v2_rule_dispositions","v2_legacy_diagnostics","v3_census_roles")})
    raise SystemExit(result["status"] != "PASS")
