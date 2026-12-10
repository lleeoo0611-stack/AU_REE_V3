"""Project frozen research and evidence-bound facts into the Census display standard."""

import csv
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
import tarfile

from .census_class_disclosure import resource_disclosure_reviews, unpopulated_display_status
from .census_display import display_csv, standard_coverage as coverage, verify_display_document
from .census_display_development import link_legacy_exploration, positioned_exploration_entry
from .census_display_evidence import (
    QUALIFIED_STOCK_CODE, checked_source_bytes, configured_websites, latest_announcement_evidence,
    evidence_timezone, open_inputs, published_dates, resource_facts,
    native_formal_quote, nested_deposit_facts, scoped_clay_facts, study_facts, tenement_facts,
)
from .census_forecast_display import configured_product_descriptions, configured_study_projections
from .census_resource_window import audit_mre_window
from . import census_resource_rebinding as rebinding
from .census_rebinding_review import scan_project_originals
from .census_restatement_review import compare_restatements
from .census_archived_oxides import archived_oxide_export_label, archived_resource_oxide_cells
from .census_display_oxide_geometry import coordinate_oxide_facts, oxide_geometry_runtime, reported_ndpr_total
from .census_display_paired_oxides import paired_cerium_mass, paired_oxide_resource_facts
from .census_estimate_dates import display_estimate_dates
from .census_display_statement_context import oxide_display_summaries, reviewed_statement_context, source_bound_statement_context
from .census_oxide_disclosure import scoped_zero_oxide_count
from .census_display_recovery import (
    display_editions, display_temporal, government_title_readback, issuer_backmatter_websites, issuer_websites,
    native_resource_facts, planned_production_dates, public_studies, select_readback_items, selected_study,
    shared_issuer_websites, supplemental_forecasts, display_issuer_title_references,
)
from .census_metadata import public_source_url
from .census_public_disclosures import official_announcement_index_facts
from .census_published_site_points import published_mine_site_geography, recovered_tenement_geography
from .census_raster_resources import raster_resource_facts
from .documents import DocumentError
from .census_input_diagnosis import CensusSourceSurvey
from .census_interpreted_deposits import interpreted_deposit_facts
from .census_legacy_exceptions import POLICY_FILE, apply_legacy_exceptions
from .contracts import canonical_json
from .official_geography import validate_government_point_cell
from .registry import PROJECT_ID, SHA256, load_profile, load_registry
from .resource_attribute_geometry import reported_mineral_assemblage
from .sources import ContentStore

SCHEMA = "census-display-standard-v1"
STATUS = {
    "PRESENT", "NOT_REPORTED", "NOT_APPLICABLE", "NEEDS_VERIFICATION", "NO_SOURCE",
    "NO_MRE_IN_REVIEWED_SOURCES",
}
BADGES = {"VERIFIED", "CALCULATED", "MULTI_STATEMENT", "TOTAL_ONLY", "LOCATION_METHOD", "JORC_UNCLASSIFIED"}
RESOURCE = {"ore_mt": "ore_mt", "treo_grade_pct": "treo_grade", "contained_treo_kt": "treo_kt"}
CLASSES = {"MEASURED_INDICATED_TOTAL": "mi", "INFERRED_ONLY": "inf"}
IDENTITY = {
    "project_name", "project_id", "developer", "state", "location_zh", "location_en", "overview_note",
}
ATTRIBUTE = {
    "deposit_type", "deposit_type_code", "development_stage", "development_stage_code",
    "development_stage_category", "asx_code", "unlisted_company",
}
FORMAL_PATHS = ("census/cell_status.csv", "decision/mcda_inputs.json", "decision/mcda_results.json",
                "decision/decision_receipt.json", "observations/observations.jsonl")
FORECAST_FIELDS = {
    "forecast_product_and_basis": "product",
    "forecast_annual_rate_as_reported": "forecast_annual_output",
    "engineering_target_start_date": "planned_start",
}


def digest(data):
    return sha256(data).hexdigest()


def csv_bytes(rows):
    sink = StringIO(newline="")
    csv.writer(sink, lineterminator="\r\n").writerows(rows)
    return sink.getvalue().encode("utf-8")


def as_json(data):
    return (canonical_json(data) + "\n").encode("utf-8")


def read_contract(config):
    spec = json.loads((config / "census_display_standard_v1.json").read_bytes())
    cross = json.loads((config / "census_51_to_display_v1.json").read_bytes())
    columns, routes = spec["columns"], cross["columns"]
    ids = {c["id"] for c in columns}
    if (spec["schema_version"] != SCHEMA or spec["purpose"] != "CENSUS_DISPLAY_ONLY"
            or set(spec["states"]) != STATUS or set(spec["badges"]) != BADGES
            or len(ids) != 45 or len(columns) != 45 or sum(c["expanded"] for c in columns) != 15):
        raise ValueError("Invalid display standard")
    if (cross["schema_version"] != "census-51-to-display-v1"
            or [c["position"] for c in routes] != list(range(1, 52))
            or len({c["legacy_id"] for c in routes}) != 51 or len({c["legacy_label"] for c in routes}) != 51):
        raise ValueError("Incomplete legacy crosswalk")
    types = {"TEXT", "COORDINATES", "LIST", "URL", "DATE", "QUANTITY", "COUNT"}
    applicability = {"ALL", "RESOURCE_ESTIMATE", "COMPLETED_SCOPING_OR_ABOVE"}
    if any(c["type"] not in types or c["applicability"] not in applicability or c["group"] not in "ABCDEFG"
           for c in columns):
        raise ValueError("Invalid column type or purpose")
    for route in routes:
        mode, target = route["disposition"], route["target"]
        if mode not in {"MAPPED", "RETIRED", "REVIEW", "SOURCE"} or (
            target not in ids if mode == "MAPPED" else target is not None
        ):
            raise ValueError("Invalid crosswalk destination")
    return spec, routes


def legacy_grid(body, routes):
    rows = list(csv.reader(StringIO(body.decode("utf-8-sig"))))
    if len(rows) != 94 or rows[0] != [r["legacy_label"] for r in routes]:
        raise ValueError("Expected the fixed 93 by 51 Census")
    grid = {}
    for row in rows[1:]:
        if len(row) != 51 or not PROJECT_ID.fullmatch(row[0]) or row[0] in grid:
            raise ValueError("Invalid project row in legacy Census")
        grid[row[0]] = dict(zip((r["legacy_id"] for r in routes), row, strict=True))
    return grid


def frozen_inputs(archive_path, expected_release, latest_pins):
    """Read each science artifact from its immutable archive and verify the recorded digest."""
    with tarfile.open(archive_path) as archive:
        manifest = archive.extractfile("candidate_release_manifest.json").read()
        if digest(manifest) != expected_release:
            raise ValueError("Wrong frozen research manifest")
        pins = json.loads(manifest)["output_hashes"]
        with tarfile.open(fileobj=BytesIO(archive.extractfile("candidate_supplement.tar.gz").read())) as supplement:
            files = {path: supplement.extractfile(pins[path]).read() for path in (*FORMAL_PATHS, "census/census.csv")}
    if any(digest(body) != pins[k] for k, body in files.items()):
        raise ValueError("Frozen research bytes failed SHA-256")
    if pins[FORMAL_PATHS[-1]] != latest_pins[FORMAL_PATHS[-1]]:
        raise ValueError("Archived observations differ from the latest frozen observations")
    return files, pins


def frozen_science(files, pins, latest_pins):
    decision = json.loads(files["decision/decision_receipt.json"])
    input_path, result_path = FORMAL_PATHS[1:3]
    if any(decision[k] != pins[p] for k, p in (
        ("mcda_inputs_sha256", input_path), ("mcda_results_sha256", result_path)
    )):
        raise ValueError("Decision receipt does not bind its MCDA files")
    resource_composition = decision["panels"]["issuer_resource_composition"]
    count = resource_composition["eligible_count"]
    if (decision["comparable_project_criteria"], count) != (9, 2):
        raise ValueError("Frozen study does not have the required MCDA baseline")
    names = ("census/census.csv", *FORMAL_PATHS)
    return {
        "reference_sha256": {key: pins[key] for key in names},
        "latest_expected_sha256": {key: latest_pins[key] for key in names},
        "latest_exact_files": [key for key in names if latest_pins[key] == pins[key]],
        "comparable_project_criteria": 9,
        "complete_r1_s1": 2,
    }


def evidence_for(row, publications):
    metadata = json.loads(row.get("metadata_evidence") or "{}")
    physical_page = row.get("physical_page")
    positions = metadata.get("printed_precision_reconciliation", {}).get("positions", [])
    quote = next((p["quote"] for p in positions if str(p["physical_page"]) == physical_page), "")
    anchors = metadata.get("anchors", [])
    if isinstance(anchors, list):
        quote = quote or next((a["quote"] for a in anchors if a.get("quote")), "")
    quote = quote or metadata.get("formula_operand_quote") or metadata.get("quote", "")
    if not isinstance(quote, str):
        quote = ""
    return {
        "sha256": row["source_sha256"], "page": int(physical_page) if physical_page else None,
        "url": row["source_url"], "locator": row["locator"], "quote": quote,
        "published_at": publications.get((row["project_id"], row["source_sha256"]), ""),
        "metadata": metadata,
    }


def entry(value, origin, evidence=None, **fields):
    return {
        "value": value, "origin": origin, "evidence": evidence or {}, "badges": [], "raw_value": value,
        "unit": "", "raw_unit": "", "basis": "", "category": "", "statement_id": "", "scope": "",
        "statement_date": "", **fields,
    }


def formal_entry(row, publications, survey):
    derived = row["value_origin"] == "FORMAL_DERIVED"
    proof = evidence_for(row, publications)
    if not proof["quote"]:
        proof["quote"] = native_formal_quote(row, survey)
    if not proof["quote"]:
        proof["quote_status"] = "LOCATOR_ONLY" if not derived else "FORMULA_OPERANDS"
    return entry(row["value"], row["value_origin"], proof,
                 badges=["VERIFIED", *(["CALCULATED"] if derived else [])],
                 raw_value=row["raw_value"], raw_unit=row["raw_unit"], unit=row["unit"],
                 basis=row["chemical_basis"], material=row["material_basis"], category=row["category"],
                 statement_id=row["statement_id"], scope=row["scope"], statement_date=row["effective_date"],
                 lineage_id=row["lineage_id"], formal_key=[row["project_id"], row["column_id"]],
                 formula_id=row["formula_id"], formula_sha256=row["formula_sha256"],
                 input_observation_ids=json.loads(row["input_observation_ids"] or "[]"),
                 temporal_decision_id=row["temporal_decision_id"])


def cell(items=(), *, reason="EVIDENCE_UNBOUND", status="NEEDS_VERIFICATION", reviewed=()):
    entries = sorted(items, key=lambda x: (x["statement_date"], x.get("legacy_id") not in ATTRIBUTE - {"deposit_type", "development_stage"}, canonical_json(x)), reverse=True)
    if len({e["statement_id"] for e in entries if e["statement_id"]}) > 1:
        entries = [{**e, "badges": sorted(set(e["badges"]) | {"MULTI_STATEMENT"})} for e in entries]
    return {"status": "PRESENT" if entries else status, "entries": entries,
            "status_reason": None if entries else reason, "reviewed_sha256": list(reviewed)}


def edition_index(manifest):
    by_project = defaultdict(list)
    publications = {}
    for edition in manifest["editions"]:
        temporal = edition["temporal_decision"]
        if temporal["status"] != "ELIGIBLE" or edition["integrity"] != "EXACT_SHA":
            continue
        for project in edition["project_ids"]:
            by_project[project].append(edition)
            if issued := temporal.get("reported_publication_date") or edition["publication_date"]:
                if issued <= manifest["cutoff"]:
                    publications[project, edition["sha256"]] = issued
    return by_project, publications


def add_formal(project, target, value, route):
    """Route each formal cell once, preserving values whose category has no grid column."""
    legacy = route["legacy_id"]
    if route["disposition"] != "MAPPED":
        project["review"].append(value)
        return None
    if legacy in RESOURCE:
        if tier := CLASSES.get(value["category"]):
            target = f"{tier}_{RESOURCE[legacy]}"
        else:
            if value["category"].endswith("TOTAL") or value["category"] == "TOTAL":
                value["badges"].append("TOTAL_ONLY")
            project["mre_details"].append(value)
            return "mre_status"
    project["entries"][target].append(value)
    return target


def add_estimate_context(project, formal, source_rows):
    if not formal:
        return
    groups = defaultdict(list)
    for item in formal:
        groups[item["statement_id"]].append(item)
    for group in groups.values():
        source = next((item for item in group if item["formal_key"][1] in RESOURCE), group[0])
        category = "僅 Inferred" if {item["category"] for item in group} == {"INFERRED_ONLY"} else "有 MRE"
        ref = {key: source[key] for key in ("statement_id", "scope", "statement_date", "category")}
        evidence = source["evidence"]
        slots = project["entries"]
        slots["mre_status"].append(entry(category, "ESTIMATE_CONTEXT", evidence, **ref))
        slots["mre_scope"].append(entry(source["scope"], "ESTIMATE_CONTEXT", evidence, **ref))
        observation = source_rows.get((source["formal_key"][0], source["statement_id"]), {})
        if date_text := source["statement_date"] or observation.get("effective_date_upper_bound"):
            mode = "EFFECTIVE_DATE" if source["statement_date"] else "PUBLICATION_UPPER_BOUND"
            slots["mre_date"].append(entry(date_text, "ESTIMATE_CONTEXT", evidence, date_basis=mode, **ref))
        metadata = evidence["metadata"]
        if all(metadata.get(k) for k in ("cutoff_grade", "cutoff_unit", "cutoff_analyte")):
            slots["mre_cutoff"].append(entry(
                metadata["cutoff_grade"], "ESTIMATE_CONTEXT", evidence, unit=metadata["cutoff_unit"],
                raw_unit=metadata["cutoff_unit"], basis=metadata["cutoff_analyte"], **ref))


def add_facts(projects, display, sources, survey, cutoff):
    scenarios = {(f["project_id"], f["subject_id"]): f["value"] for f in display["facts"].values()
                 if f["field_id"] == "forecast_scenario_or_period"}
    for fact in display["facts"].values():
        target = FORECAST_FIELDS.get(fact["field_id"])
        if target is None:
            continue
        locator = re.match(r"PDF page (\d+)", fact["locator"])
        if (not locator or fact["publication_date"] > cutoff
                or not any(source["sha256"] == fact["source_sha256"] for source in sources[fact["project_id"]])):
            continue
        page = int(locator[1])
        if not survey.witness(fact["source_sha256"], page, fact["quote"]):
            continue
        evidence = {"sha256": fact["source_sha256"], "page": page, "quote": fact["quote"],
                    "locator": fact["locator"], "url": fact["source_url"], "published_at": fact["publication_date"]}
        context = dict(fact["context"])
        if scenario := scenarios.get((fact["project_id"], fact["subject_id"])):
            context["scenario_label"] = scenario
        item = entry(fact["value"], fact["data_role"], evidence, raw_value=fact["raw_token"], raw_unit=fact["raw_unit"],
                     unit=fact["raw_unit"], statement_date=fact["publication_date"], scope=fact["scope"],
                     basis=context.get("chemical_basis", ""), statement_id=fact["subject_id"], context=context)
        projects[fact["project_id"]]["entries"][target].append(item)


def add_latest_announcement(project, editions, publications, archive=None):
    if result := latest_announcement_evidence(project["project_id"], editions, publications, archive):
        day, origin, proof = result
        project["entries"]["latest_announcement"].append(entry(day, origin, proof, statement_date=day))


def add_registered_identifiers(project, frozen, registry_project, registry_sha, links):
    pid = project["project_id"]
    code = frozen.get("asx_code", "")
    if code and QUALIFIED_STOCK_CODE.fullmatch(code) and (pid, "asx_code", code) not in links:
        matched = code == registry_project.listing_code
        role = "REGISTRY_SNAPSHOT" if matched else "LEGACY_EXCHANGE_IDENTIFIER"
        context = {"exchange": "ASX", "listing_status": "NOT_ASSERTED", "registered_match": matched}
        proof = {"registry_sha256": registry_sha, "locator": "Pinned registry / legacy Census"}
        project["entries"]["listing"].append(entry(code, role, proof, context=context))
        links[pid, "asx_code", code] = "listing"
    developer = frozen.get("developer", "")
    if developer and developer == registry_project.developer and (pid, "developer", developer) not in links:
        proof = {"registry_sha256": registry_sha, "locator": "Pinned registry"}
        project["entries"]["developer"].append(entry(developer, "REGISTRY_SNAPSHOT", proof))
        links[pid, "developer", developer] = "developer"


def link_legacy_forecasts(project, frozen, links):
    pid = project["project_id"]
    for legacy, target in (("product_output", "product"), ("forecast_ndpr_t_per_year", "forecast_annual_output"),
                           ("forecast_treo_t_per_year", "forecast_annual_output")):
        old = frozen.get(legacy)
        if not old or (pid, legacy, old) in links:
            continue
        matches = {}
        for item in project["entries"][target]:
            if legacy != "product_output":
                expected = {"NDPR_OXIDE"} if legacy.startswith("forecast_ndpr") else {"TREO"}
                if item["basis"] not in expected:
                    continue
            matches[item["value"]] = item
            if scenario := item.get("context", {}).get("scenario_label"):
                matches[f'{item["value"]} ({scenario})'] = item
        parts = old.split(" | ")
        if all(part in matches for part in parts):
            for part in parts:
                matches[part].setdefault("legacy_snapshot_values", []).append(old)
            links[pid, legacy, old] = target


def add_public_evidence(projects, inputs, registry, editions, survey, manifest):
    timezone = evidence_timezone(manifest)
    scoped = {(pid, e["sha256"]): e for pid, records in editions.items() for e in records}
    for pid, title, proof in government_title_readback(inputs, registry, editions, survey, manifest["cutoff"]):
        projects[pid]["entries"]["tenements"].append(entry(title, "ARCHIVED_GOVERNMENT_TENEMENT", proof))
    for pid, title, proof in tenement_facts(inputs, registry, scoped, survey):
        projects[pid]["entries"]["tenements"].append(entry(title, "ORIGINAL_TENEMENT_REFERENCE", proof))
    for pid, url, proof in configured_websites(inputs, registry):
        projects[pid]["entries"]["issuer_website"].append(entry(url, "CONFIGURED_ISSUER_REFERENCE", proof))
    for pid, stage, day, role, scope, proof in study_facts(inputs, scoped, registry, survey, timezone, manifest["cutoff"]):
        item = entry(f"{stage} · {day}", "PUBLISHED_MILESTONE", proof, statement_date=day, scope=scope,
                     date_basis=role, context={"stage": stage})
        if stage != "MRE":
            projects[pid]["entries"]["latest_study"].append(item)
        else:
            projects[pid]["entries"]["mre_status"].append({**item, "value": "有 MRE（已發布結果）"})


def add_resource_evidence(project, frozen, registry_project, scoped, survey, publications, inputs, links):
    pid = project["project_id"]
    pending = {key: frozen[key] for key in RESOURCE
               if frozen.get(key) and (pid, key, frozen[key]) not in links}
    for key, value, token, unit, category, proof, scope in resource_facts(
        inputs, pid, pending, scoped, survey, registry_project, publications,
    ):
        options = {"raw_value": token, "raw_unit": unit, "category": category, "scope": scope,
                   "statement_date": proof["published_at"], "legacy_id": key}
        item = entry(value, "AS_REPORTED_RESOURCE", proof, **options)
        if tier := CLASSES.get(category):
            target = f"{tier}_{RESOURCE[key]}"
            project["entries"][target].append(item)
        else:
            target = "mre_status"
            item["badges"].append("TOTAL_ONLY" if category == "TOTAL" else "JORC_UNCLASSIFIED")
            project["mre_details"].append(item)
        links[pid, key, value] = target
        project["entries"]["mre_status"].append(entry("有 MRE（展示證據）", "AS_REPORTED_RESOURCE", proof,
                                                     category=category, scope=scope,
                                                     statement_date=proof["published_at"]))


def add_scoped_clay(projects, facts):
    for pid, value, proof, fields in facts:
        if not projects[pid]["entries"]["deposit_type"]:
            projects[pid]["entries"]["deposit_type"].append(entry(value, "INTERPRETED_DEPOSIT_STYLE", proof, **fields))


def add_study_projections(projects, facts):
    for pid, (field, value, origin, proof, fields) in facts:
        projects[pid]["entries"][field].append(entry(value, origin, proof, **fields))


def add_study_product_readback(project, registered, editions, survey, timezone, cutoff, bindings, frozen, links):
    entries = project["entries"]
    pending = {field for field in ("product", "forecast_annual_output") if not entries[field]}
    if not pending:
        return
    for field, value, origin, proof, fields in configured_product_descriptions(
        bindings, editions, registered, survey, timezone, cutoff, entries["latest_study"], pending=pending,
    ):
        if field in pending:
            entries[field].append(entry(value, origin, proof, **fields))
    if "product" in pending and entries["product"]:
        link_legacy_forecasts(project, frozen, links)


def add_readback_fields(project, registered, editions, status, eligible, survey, cutoff, columns, inputs,
                       *, rebinding_rows=None):
    entries = project["entries"]
    for field, value, origin, proof, fields in nested_deposit_facts(registered, editions, survey, eligible, inputs.get("census_resource_scope_sections_v1", {})):
        if not entries[field]:
            entries[field].append(entry(value, origin, proof, **fields))
    if study := selected_study(status, survey, cutoff):
        stage, day, role, scope, publication = study
        if not any(item["statement_date"] >= day for item in entries["latest_study"]):
            proof = evidence_for(status, {(project["project_id"], status["source_sha256"]): publication})
            entries["latest_study"].append(entry(
                f"{stage} · {day}", "PUBLISHED_MILESTONE", proof, statement_date=day, scope=scope,
                date_basis=role, context={"stage": stage},
            ))
    grouped = defaultdict(list)
    for edition in editions.values():
        temporal = display_temporal(eligible, edition)
        if not temporal:
            continue
        for text, proof in issuer_websites(registered, edition, survey, temporal):
            grouped["issuer_website"].append(entry(text, "ORIGINAL_ISSUER_REFERENCE", proof))
        for field, text, proof, extra in native_resource_facts(registered, edition, survey, temporal,
                                                               rebinding_rows=rebinding_rows):
            grouped[field].append(entry(text, "AS_REPORTED_RESOURCE", proof, **extra))
        for stage, day, scope, proof in public_studies(registered, edition, survey, temporal, inputs.get("census_linked_study_sections_v1")):
            if not any(item["statement_date"] >= day for item in entries["latest_study"]):
                entries["latest_study"].append(entry(f"{stage} · {day}", "PUBLISHED_MILESTONE", proof,
                    statement_date=day, scope=scope,
                    date_basis=proof["metadata"].get("study_date_basis", "PUBLICATION_UPPER_BOUND"), context={"stage": stage}))
    if not entries["tenements"]:
        state_names = {value["value"] for value in entries["location"] if value["origin"] == "REGISTRY_MAPPING"}
        reviewed = inputs["project_tenement_anchors_v1"].get("qualified_references", ())
        for title, proof in display_issuer_title_references(registered, editions, survey, eligible, state_names, reviewed):
            grouped["tenements"].append(entry(title, "ORIGINAL_TENEMENT_REFERENCE", proof,
                                             statement_date=proof["metadata"].get("schedule_date", "")))
    for field, candidates in grouped.items():
        if not entries[field]:
            entries[field].extend(select_readback_items(field, candidates))
    if not (entries["issuer_website"] or grouped["issuer_website"]):
        sites = (entry(site, "ORIGINAL_ISSUER_REFERENCE", proof) for site, proof in issuer_backmatter_websites(registered, editions, survey, eligible))
        entries["issuer_website"].extend(select_readback_items("issuer_website", sites))
    needed = {col["id"] for col in columns if col["expanded"] and not entries.get(col["id"])}
    missing_oxides = defaultdict(list)
    for edition in editions.values() if needed else ():
        if temporal := display_temporal(eligible, edition):
            for field, text, proof, extra in coordinate_oxide_facts(registered, edition, survey, temporal, needed):
                missing_oxides[field].append(entry(text, "AS_REPORTED_RESOURCE", proof, **extra))
    for field, candidates in missing_oxides.items():
        entries[field].extend(select_readback_items(field, candidates))
    for field, value, proof, fields in source_bound_statement_context(entries, survey):
        entries[field].append(entry(value, "ESTIMATE_CONTEXT", proof, **fields))
    for token, scope, day, proof in planned_production_dates(entries["forecast_annual_output"], editions, survey, eligible):
        entries["planned_start"].append(entry(token, "ENGINEERING_PLAN", proof, statement_date=day, scope=scope,
                                             context={"role": "ENGINEERING_PLAN", "study": scope}))


def add_reviewed_estimate_context(project, registered, scoped, survey, qualified, inputs, *, cutoff=None,
                                  label_reviews=None):
    entries = project["entries"]
    for day, proof, fields in display_estimate_dates(project, registered, scoped, survey, qualified):
        entries["mre_date"].append(entry(day, "ESTIMATE_CONTEXT", proof, **fields))
        if not entries["mre_scope"]:
            entries["mre_scope"].append(entry(fields["scope"], "ESTIMATE_CONTEXT", proof, **fields))
    for field, value, proof, fields in reviewed_statement_context(entries, inputs, registered, scoped, survey, qualified, cutoff=cutoff):
        origin = "DISPLAY_DERIVATION" if {"display_formula", "heavy_mineral_conversion"} & proof.get("metadata", {}).keys() else (
            "AS_REPORTED_RESOURCE" if "raw_value" in fields else "ESTIMATE_CONTEXT")
        entries[field].append(entry(value, origin, proof, **fields))
    for field, value, proof, fields in reported_mineral_assemblage(entries, scoped, survey, qualified):
        entries[field].append(entry(value, "AS_REPORTED_MINERAL_COMPOSITION", proof, **fields))
    for field, value, proof, fields in reported_ndpr_total(entries, registered, scoped, survey, qualified):
        entries[field].append(entry(value, "AS_REPORTED_RESOURCE", proof, **fields))
    for field, value, proof, fields in paired_oxide_resource_facts(entries, registered, scoped, survey, qualified, inputs, cutoff):
        entries[field].append(entry(value, "AS_REPORTED_RESOURCE", proof, **fields))
    for field, value, proof, fields in raster_resource_facts(
            entries, registered, scoped, survey, qualified, inputs, cutoff=cutoff, label_reviews=label_reviews):
        entries[field].append(entry(value, "AS_REPORTED_RESOURCE", proof, **fields))


def add_legacy(projects, old, web, routes, statuses, publications, science_keys):
    links = {}
    for project_id, project in projects.items():
        coordinates = []
        for route in routes:
            legacy, target = route["legacy_id"], route["target"]
            if not target or (project_id, legacy) in science_keys:
                continue
            value = web[project_id][legacy]
            row = statuses[project_id, legacy]
            if not value or not (value == old[project_id][legacy] == row["value"]):
                continue
            origin = row["value_origin"]
            if legacy in IDENTITY and origin in {"IDENTITY", "REGISTRY_MAPPING", "REGISTRY_SNAPSHOT", "METADATA_SUMMARY"}:
                witness = {"registry_sha256": row["registry_sha256"], "locator": row["locator"]}
            elif legacy in ATTRIBUTE and row["evidence_state"] == "VALIDATED_DESCRIPTIVE" and row["source_sha256"]:
                witness = evidence_for(row, publications)
            elif legacy in {"latitude", "longitude"} and row["geometry_role"] and row["source_sha256"]:
                coordinates.append((legacy, value, row))
                continue
            else:
                continue
            if legacy != "project_id":
                project["entries"][target].append(entry(value, origin, witness, legacy_id=legacy))
            links[project_id, legacy] = target
        if len(coordinates) == 2:
            first, second = coordinates
            if all(first[2][key] == second[2][key] for key in ("source_sha256", "geometry_role", "locator")):
                row = first[2]
                item = entry(", ".join(p[1] for p in coordinates), row["value_origin"], evidence_for(row, publications),
                             badges=["LOCATION_METHOD"], geometry_role=row["geometry_role"],
                             coordinates=[p[1] for p in coordinates])
                project["entries"]["coordinates"].append(item)
                if row["geometry_role"] == "REPRESENTATIVE_POINT_TENEMENT":
                    add_archived_point_tenements(project, row, publications)
                links.update({(project_id, part[0]): "coordinates" for part in coordinates})
    return links


def add_archived_point_tenements(project, row, publications):
    validate_government_point_cell(row)
    parent = evidence_for(row, publications)
    for record in parent["metadata"]["tenements"]:
        proof = {**parent, "metadata": {
            "edition_date": parent["metadata"]["dataset_version_date"],
            "geometry_role": row["geometry_role"], "tenement": record,
        }}
        project["entries"]["tenements"].append(entry(record["licence"], "ARCHIVED_GOVERNMENT_TENEMENT", proof,
                                                       statement_date=parent["metadata"]["dataset_version_date"]))


def add_geography(projects, geography, web, store, publications):
    if geography is None:
        return {}
    grouped = defaultdict(dict)
    for record in geography["cells"]:
        validate_government_point_cell(record)
        pid, legacy = record["project_id"], record["column_id"]
        if web is not None and web[pid][legacy] != record["value"]:
            raise ValueError("Verified location differs from the pinned website")
        grouped[pid][legacy] = record

    mapped = {}
    for pid, pair in grouped.items():
        if set(pair) != {"latitude", "longitude"}:
            raise ValueError("Expected paired geometry")
        lat, lon = pair["latitude"], pair["longitude"]
        if any(lat[key] != lon[key] for key in ("source_sha256", "geometry_role", "anchor_id")):
            raise ValueError("Coordinate pair references distinct sources")
        try:
            store.read(lat["source_sha256"])
        except FileNotFoundError:
            continue
        proof = evidence_for(lat, publications)
        coordinates = [lat["value"], lon["value"]]
        projects[pid]["entries"]["coordinates"].append(entry(
            ", ".join(coordinates), "VERIFIED_GEOGRAPHY", proof, badges=["LOCATION_METHOD"],
            geometry_role=lat["geometry_role"], coordinates=coordinates))
        mapped.update({(pid, legacy, record["value"]): "coordinates" for legacy, record in pair.items()})
    return mapped


FORMAL_VALUE_COUNT = 91
FORMAL_CATEGORIES = ("CORE", "EXPANDED_E", "REVIEW", "MERGED_IN_CELL", "NOT_FOUND")
FORMAL_AUDIT_CSV = "formal_verification.csv"
FORMAL_AUDIT_FIELDS = (
    "project_id", "project_name", "legacy_column_id", "formal_value", "display_value",
    "formal_lineage_id", "display_lineage_id", "category", "surface", "display_column_id",
    "entry_ordinal", "verified_entries_in_cell", "result",
)


def validate_cell(value, registered_reasons):
    state, reason, stack, reviewed = (value[k] for k in ("status", "status_reason", "entries", "reviewed_sha256"))
    if state not in STATUS or bool(stack) != (state == "PRESENT"):
        raise ValueError("Display state and entries are inconsistent")
    if (not stack and reason not in registered_reasons) or (stack and reason is not None):
        raise ValueError("Unknown or unexpected display reason")
    if (state == "NO_MRE_IN_REVIEWED_SOURCES") != bool(reviewed) or any(not SHA256.fullmatch(s) for s in reviewed):
        raise ValueError("Missing or invalid reviewed original SHA")


def verified_locations(project, columns):
    cells = project["cells"]
    for column, surface in columns.items():
        yield from verified_in_stack(cells[column]["entries"], surface, column)
    yield from verified_in_stack(project["mre_details"], "MRE_DETAILS", "mre_status")
    yield from verified_in_stack(project["review"], "LEGACY_REVIEW", "notes")


def verified_in_stack(entries, surface, column):
    count = sum("VERIFIED" in entry["badges"] for entry in entries)
    category = ("MERGED_IN_CELL" if count > 1 else surface) if surface in {"CORE", "EXPANDED_E"} else "REVIEW"
    for ordinal, item in enumerate(entries, 1):
        if set(item["badges"]) - BADGES:
            raise ValueError("Unknown Census display badge")
        if "VERIFIED" in item["badges"]:
            yield item, category, surface, column, ordinal, count


def audit_formal_values(projects, columns, authoritative):
    """Classify each formal key once, while keeping the exact display address."""
    found = {}
    names = {project["project_id"]: project.get("name", "") for project in projects}
    for project in projects:
        pid = project["project_id"]
        for item, category, surface, column, ordinal, count in verified_locations(project, columns):
            key = tuple(item["formal_key"])
            if key[0] != pid or key in found or key not in authoritative:
                raise ValueError("Duplicate, unexpected, or mismatched formal Census key")
            found[key] = (item["value"], item["lineage_id"], category, surface, column, ordinal, count)
    rows = []
    for (pid, key), (value, lineage) in sorted(authoritative.items()):
        displayed, display_lineage, category, surface, column, ordinal, count = found.get(
            (pid, key), ("", "", "NOT_FOUND", "", "", "", 0)
        )
        if category == "NOT_FOUND":
            result = "NOT_FOUND"
        else:
            result = "MATCH" if (value, lineage) == (displayed, display_lineage) else "MISMATCH"
        rows.append(dict(zip(FORMAL_AUDIT_FIELDS, (
            pid, names.get(pid, ""), key, value, displayed, lineage, display_lineage, category,
            surface, column, ordinal, count, result,
        ), strict=True)))
    return rows


def validate(document, spec, authoritative, registered_reasons):
    columns = {c["id"]: "EXPANDED_E" if c["expanded"] else "CORE" for c in spec["columns"]}
    if document["schema_version"] != SCHEMA or document["columns"] != spec["columns"]:
        raise ValueError("Unknown display schema or column")
    for project in document["projects"]:
        if project["cells"].keys() != columns.keys():
            raise ValueError("Display grid columns do not match the standard")
        for value in project["cells"].values():
            validate_cell(value, registered_reasons)
    audit = audit_formal_values(document["projects"], columns, authoritative)
    discrepancies = [(r["project_id"], r["legacy_column_id"], r["result"]) for r in audit if r["result"] != "MATCH"]
    if len(audit) != FORMAL_VALUE_COUNT or discrepancies:
        raise ValueError(f"Expected 91 exact formal values and lineage IDs; got {len(audit)} reference keys, "
                         f"{len(discrepancies)} mismatches or missing entries: {discrepancies[:5]}")
    return audit


def finish_project(project, spec, reviewed, has_sources, routes, legacy_links, disclosures):
    pid = project["project_id"]
    entries = project.pop("entries")
    cells = project["cells"] = {}
    project.update(disclosures)
    reverse = defaultdict(list)
    for route in routes:
        if route["target"]:
            reverse[route["target"]].append(route["legacy_id"])
    total_only = any("TOTAL_ONLY" in entry["badges"] for entry in project["mre_details"])
    for col in spec["columns"]:
        key = col["id"]
        if entries[key]:
            cells[key] = cell(entries[key])
            continue
        legacy = any((pid, field) in legacy_links for field in reverse[key])
        status, reason, shas = unpopulated_display_status(
            col, entries, reviewed, has_sources, total_only, legacy, disclosures.get("inferred_class_review"),
            disclosures.get("oxide_table_review"),
        )
        cells[key] = cell(status=status, reason=reason, reviewed=shas)
    if count := scoped_zero_oxide_count(cells, disclosures.get("oxide_table_review")):
        value, proof, fields = count
        cells["elements_reported"] = cell([entry(value, "REVIEWED_ORIGINALS", proof, **fields)])


def add_supplemental_oxide_cells(project, statuses, scoped, survey, qualified, inputs, cutoff):
    if derived := paired_cerium_mass(project, statuses, scoped, survey, qualified, inputs["census_paired_cerium_mass_v1"]):
        value, proof, fields = derived
        project["cells"]["el_ceo2"] = cell((entry(value, "DISPLAY_DERIVATION", proof, **fields),))
    for field, value, proof, fields in archived_resource_oxide_cells(project, scoped, survey, qualified, inputs, cutoff=cutoff):
        project["cells"][field] = cell((entry(value, "AS_REPORTED_RESOURCE", proof, **fields),))


def pending_legacy_reason(legacy, current):
    if legacy in RESOURCE:
        return "RESOURCE_STATEMENT_UNBOUND"
    if legacy.startswith("development_stage"):
        return "EVENT_DATE_UNBOUND"
    if legacy.startswith("forecast_") or legacy == "product_output":
        return "FIELD_BINDING_UNBOUND"
    if legacy == "developer":
        return "ISSUER_IDENTITY_UNBOUND"
    return current or "EVIDENCE_UNBOUND"


def migrate_legacy(projects, grids, routes, links):
    records = []
    for edition, grid in grids.items():
        for pid, row in grid.items():
            project = projects[pid]
            for route in routes:
                legacy, dest, mode = (route[k] for k in ("legacy_id", "target", "disposition"))
                if not (value := row[legacy]):
                    continue
                if mode != "MAPPED":
                    state, reason = mode, ""
                    project["legacy_review"].append({"view": edition, "legacy_id": legacy, "value": value,
                                                     "outcome": mode, "reason": ""})
                elif (pid, legacy, value) in links:
                    dest, state, reason = links[pid, legacy, value], "PRESENT", ""
                else:
                    state = "NEEDS_VERIFICATION"
                    reason = pending_legacy_reason(legacy, project["cells"][dest]["status_reason"])
                    project["legacy_review"].append({"view": edition, "legacy_id": legacy, "value": value,
                                                     "outcome": state, "reason": reason, "target": dest})
                records.append([edition, pid, legacy, value, dest or "", state, reason])
    return records


def validate_website_routes(projects, routes, expected_count):
    if len(routes) != expected_count or len({(row[1], row[2]) for row in routes}) != expected_count:
        raise ValueError("Legacy website cell accounting differs from the pinned grid")
    for _, pid, key, value, column, state, _ in routes:
        project = projects[pid]
        if state == "PRESENT":
            contents = project["cells"][column]["entries"]
            if column == "mre_status":
                contents = [*contents, *project["mre_details"]]
            represented = any(item["value"] == value or value in item.get("coordinates", [])
                              or value in item.get("legacy_snapshot_values", []) for item in contents)
            if not represented and not (key == "project_id" and value == pid):
                raise ValueError(f"Legacy website value missing at {pid} {key} {column}")
        elif not any(x["view"] == "WEBSITE" and x["legacy_id"] == key and x["value"] == value
                     for x in project["legacy_review"]):
            raise ValueError(f"Legacy website review value missing at {pid} {key}")


def build_standard(spec, routes, old, web, files, manifest, display, assets, science, reasons, geography, inputs, registry):
    old, web = legacy_grid(old, routes), legacy_grid(web, routes)
    if set(old) != set(web):
        raise ValueError("Legacy Census and website populations differ")
    projects = {pid: {"project_id": pid, "name": web[pid]["project_name"], "entries": defaultdict(list),
                      "mre_details": [], "review": [], "legacy_review": []} for pid in old}
    sources, publications = edition_index(manifest)
    timezone = evidence_timezone(manifest)
    survey = CensusSourceSurvey(manifest["editions"], assets, research_timezone=timezone)
    publications.update(published_dates(sources, survey, timezone, manifest["cutoff"]))
    registered = {project.project_id: project for project in registry.projects}
    display_sources, qualified = display_editions(
        sources, publications, survey, registered, timezone, manifest["cutoff"], inputs.get("recovery_intake_sha256s", ()),
        inputs.get("public_disclosure_bundle"),
    )
    add_public_evidence(projects, inputs, registered, sources, survey, manifest)
    status_rows = csv.DictReader(StringIO(files["census/cell_status.csv"].decode("utf-8-sig")))
    statuses = {(r["project_id"], r["column_id"]): r for r in status_rows}
    if set(statuses) != {(pid, key) for pid, row in old.items() for key in row}:
        raise ValueError("Formal Census status grid does not match the legacy contract")
    formal = {key: (r["value"], r["lineage_id"]) for key, r in statuses.items() if r["value_origin"].startswith("FORMAL_")}
    routes_by_key = {route["legacy_id"]: route for route in routes}
    refs = {(r["project_id"], r["statement_id"]): r for r in map(json.loads, files[FORMAL_PATHS[-1]].splitlines())}
    by_project = defaultdict(list)
    links = {}
    for (pid, legacy), (value, _) in formal.items():
        if old[pid][legacy] != value:
            raise ValueError("Frozen formal status and numeric Census disagree")
        item = formal_entry(statuses[pid, legacy], publications, survey)
        by_project[pid].append(item)
        if target := add_formal(projects[pid], routes_by_key[legacy]["target"], item, routes_by_key[legacy]):
            links[pid, legacy, value] = target
    carried = add_legacy(projects, old, web, routes, statuses, publications, formal)
    links.update({(pid, key, web[pid][key]): value for (pid, key), value in carried.items()})
    links.update(add_geography(projects, geography, web, survey.cas, publications))
    mine_points = published_mine_site_geography(inputs["census_published_mine_site_points_v1"], registered, survey,
                                              manifest["cutoff"], projects)
    links.update(add_geography(projects, mine_points, None, survey.cas, publications))
    recovered = recovered_tenement_geography(inputs.get("public_disclosure_bundle"), manifest, survey.cas, registry, projects,
                                           additional=inputs["census_published_mine_site_points_v1"].get("archived_tenement_bindings", ()))
    links.update(add_geography(projects, recovered, None, survey.cas, publications))
    add_facts(projects, display, sources, survey, manifest["cutoff"])
    add_study_projections(projects, configured_study_projections(
        inputs, sources, registered, survey, timezone, manifest["cutoff"]))
    add_scoped_clay(projects, scoped_clay_facts(inputs.get("public_disclosure_bundle"), display_sources,
                                              registered, survey, qualified, manifest["cutoff"]))
    add_scoped_clay(projects, interpreted_deposit_facts(
        inputs["census_interpreted_deposits_v2"], sources, registered, survey, timezone, manifest["cutoff"],
        sedimentary=inputs["census_named_sedimentary_hosts_v1"]))
    for pid, (field, value, origin, proof, fields) in supplemental_forecasts(
            inputs["production_forecast_bindings_v12"]["cases"], display_sources, registered, survey, manifest["cutoff"],
            qualified=qualified, study_profile=inputs["census_linked_study_sections_v1"]):
        items = projects[pid]["entries"][field]
        if not any(i["scope"] == fields["scope"] and i["origin"] == origin and
                   (i["value"] == value or (i["raw_value"], i["raw_unit"]) ==
                    (fields.get("raw_value"), fields.get("raw_unit"))) for i in items):
            items.append(entry(value, origin, proof, **fields))
    link_legacy_exploration(projects, web, by_project, inputs, sources, survey, manifest, links, entry)
    archived_notices = official_announcement_index_facts(inputs.get("public_disclosure_bundle"), registered, survey.cas, manifest["cutoff"])
    product_descriptions = inputs["census_historical_study_releases_v1"].get("reported_product_descriptions", ())
    rule_audit = []
    cohort = inputs.get("researcher_rebinding")
    by_project_originals = defaultdict(set)
    if cohort is not None:
        for edition in manifest["editions"]:
            for pid in edition["project_ids"]:
                by_project_originals[pid].add(edition["sha256"])
    for pid, project in projects.items():
        rule_rows = [] if cohort is not None and pid in cohort else None
        add_estimate_context(project, by_project[pid], refs)
        eligible = display_sources[pid]
        add_registered_identifiers(project, web[pid], registered[pid], registry.sha256, links)
        link_legacy_forecasts(project, web[pid], links)
        add_latest_announcement(project, eligible, publications, archived_notices.get(pid))
        scoped = {edition["sha256"]: edition for edition in eligible}
        add_resource_evidence(project, web[pid], registered[pid], scoped, survey, publications, inputs, links)
        add_readback_fields(project, registered[pid], scoped, statuses[pid, "development_stage"], qualified, survey,
                            manifest["cutoff"], spec["columns"], inputs, rebinding_rows=rule_rows)
        add_study_product_readback(project, registered[pid], eligible, survey, timezone, manifest["cutoff"],
                                   product_descriptions, web[pid], links)
        positioned_exploration_entry(project, registered[pid], scoped, by_project[pid], inputs, survey, manifest, entry)
        label_reviews = {} if rule_rows is not None else None
        add_reviewed_estimate_context(project, registered[pid], scoped, survey, qualified, inputs,
                                     cutoff=manifest["cutoff"], label_reviews=label_reviews)
        for target, value, proof, fields in oxide_display_summaries(project["entries"], statuses, survey):
            project["entries"][target].append(entry(value, "DISPLAY_DERIVATION", proof, **fields))
        window = audit_mre_window(eligible, publications, survey, pid, manifest["cutoff"],
                                  registry=registered, scope_profile=inputs["census_resource_scope_sections_v1"], qualified=qualified)
        project["mre_window_review"] = window
        if web[pid]["has_treo_resource"] == "是" and not project["entries"]["mre_status"]:
            note = entry("舊 Census 記錄有 TREO 資源估算", "LEGACY_RESOURCE_INDICATOR",
                         {"locator": "Pinned legacy Census"}, legacy_id="has_treo_resource")
            project["entries"]["mre_status"].append(note)
        reviewed = []
        if window["no_mre_in_reviewed_sources"] and not project["entries"]["mre_status"] and not project["mre_details"]:
            reviewed = [row["source_sha256"] for row in window["reviewed"]]
            project["entries"]["mre_status"].append(entry(
                "已查原件未見 MRE", "REVIEWED_ORIGINALS", {"reviewed_sha256": reviewed},
            ))
        pending_legacy = {(pid, route["legacy_id"]) for route in routes if route["target"]
                          and web[pid][route["legacy_id"]]
                          and (pid, route["legacy_id"], web[pid][route["legacy_id"]]) not in links}
        finish_project(project, spec, reviewed, bool(eligible), routes, pending_legacy,
                       resource_disclosure_reviews(project, registered[pid], survey, inputs))
        add_supplemental_oxide_cells(project, statuses, scoped, survey, qualified, inputs, manifest["cutoff"])
        if rule_rows is not None:
            located, deposits, originals = scan_project_originals(
                registered[pid], cohort[pid], by_project_originals[pid], scoped, qualified, survey, manifest["cutoff"],
            )
            for field, attempts in label_reviews.items():
                located.setdefault(field, []).extend(attempts)
            comparisons = dict(compare_restatements(inputs["census_restatement_comparisons"], survey, pid))
            cells = list(rebinding.rebind_project(
                project, cohort[pid], rule_rows, scoped, survey.cas, manifest["cutoff"], entry=entry, cell=cell,
                original_shas=by_project_originals[pid], located=located, known_deposits=deposits, comparisons=comparisons,
                witness_for=survey.witness,
            ))
            rule_audit.append({"project_id": pid, "name": project["name"], "cells": cells, "originals_reviewed": originals})
    for pid, item in shared_issuer_websites(projects, registered, registry.sha256):
        projects[pid]["cells"]["issuer_website"] = cell((item,))
    ordered = list(projects.values())
    audit = migrate_legacy(projects, {"CENSUS": old, "WEBSITE": web}, routes, links)
    document = {
        "schema_version": SCHEMA, "purpose": spec["purpose"], "columns": spec["columns"], "projects": ordered,
        "cutoff": manifest["cutoff"], "science": science, "coverage": coverage(ordered, spec["columns"]),
        "total_only_projects": sum(any("TOTAL_ONLY" in e["badges"] for e in p["mre_details"]) for p in ordered),
    }
    if cohort is not None:
        document["researcher_rebinding"] = {
            "schema": "census-researcher-rebinding-v1", "projects": rule_audit,
            **rebinding.summarize_rebinding(rule_audit),
        }
    formal_audit = validate(document, spec, formal, reasons)
    counts = Counter(row["category"] for row in formal_audit)
    previous_values = sum(bool(value) for row in web.values() for value in row.values())
    website_routes = [r for r in audit if r[0] == "WEBSITE"]
    validate_website_routes(projects, website_routes, previous_values)
    document["legacy_website_replacement"] = {
        "values": previous_values,
        "readable_routes": len(website_routes),
        "unresolved": sum(row[5] == "NEEDS_VERIFICATION" for row in website_routes),
    }
    cells = {(r["surface"], r["project_id"], r["display_column_id"]) for r in formal_audit
             if r["surface"] in {"CORE", "EXPANDED_E"}}
    document["verified_formal_entries"] = len(formal_audit)
    document["verified_grid_cells"] = len(cells)
    document["verified_core_cells"] = sum(surface == "CORE" for surface, _, _ in cells)
    document["verified_expanded_cells"] = sum(surface == "EXPANDED_E" for surface, _, _ in cells)
    document["formal_verification_counts"] = {category: counts[category] for category in FORMAL_CATEGORIES}
    return document, audit, formal_audit


def write_candidate(out, doc, audit, formal_audit, provenance):
    rule_audit = doc.pop("researcher_rebinding", None)
    extra_artifacts = {}
    if rule_audit is not None:
        packed = gzip.compress(as_json(rule_audit), mtime=0)
        doc["researcher_rebinding"] = {"path": rebinding.RECEIPT, "sha256": digest(packed)}
        extra_artifacts[rebinding.RECEIPT] = packed
    doc["candidate_id"] = digest(as_json({"inputs": provenance, "display": doc}))
    columns = [col["id"] for col in doc["columns"]]
    wide = [["project_id", *columns]]
    long = [["project_id", "column", "status", "ordinal", "status_reason", "entry_json"]]
    for row in doc["projects"]:
        cells = row["cells"]
        defaults = [cells[c]["entries"][0] if cells[c]["entries"] else None for c in columns]
        wide.append([row["project_id"], *[
            archived_oxide_export_label(e) if e else "" for e in defaults
        ]])
        all_entries = [(x, cells[x]) for x in columns] + [
            (key, cell(row[key]) | {"entries": row[key]}) for key in ("mre_details", "review")
        ]
        for column, c in all_entries:
            for index, e in enumerate(c["entries"]):
                long.append([row["project_id"], column, c["status"], index + 1, "", canonical_json(e)])
            if not c["entries"]:
                long.append([row["project_id"], column, c["status"], "", c["status_reason"],
                             canonical_json(c["reviewed_sha256"])])
    outputs = {
        **extra_artifacts,
        "census.json": as_json(doc), "census.csv": csv_bytes(wide), "census_long.csv": csv_bytes(long),
        FORMAL_AUDIT_CSV: csv_bytes([FORMAL_AUDIT_FIELDS, *[
            [r[field] for field in FORMAL_AUDIT_FIELDS] for r in formal_audit
        ]]),
        "migration.csv.gz": gzip.compress(csv_bytes([
            ["legacy_view", "project_id", "legacy_column", "legacy_value", "display_column", "outcome", "reason"], *audit,
        ]), mtime=0),
    }
    receipt = {
        "schema_version": "census-display-standard-receipt-v1", "candidate_id": doc["candidate_id"],
        "status": "RESEARCH_CANDIDATE", "inputs": provenance, "artifacts": {k: digest(v) for k, v in outputs.items()},
        "migration": dict(Counter((row[0] + ":" + row[5]) for row in audit)), "coverage": doc["coverage"],
        **{key: doc[key] for key in ("verified_formal_entries", "verified_grid_cells", "verified_core_cells",
                                     "verified_expanded_cells", "formal_verification_counts")},
        "acceptance": {
            "verified_reference_values": "PASS",
            "unmapped_formal_values": "PASS",
            "exact_latest_science": "PASS" if len(doc["science"]["latest_exact_files"]) == 6 else "BLOCKED",
        },
        "legacy_website_replacement": doc["legacy_website_replacement"],
        "replacement_status": doc["legacy_website_replacement"]["status"],
        "total_only_projects": doc["total_only_projects"], "science": doc["science"],
    }
    out.mkdir(parents=True, exist_ok=False)
    for path, value in outputs.items():
        (out / path).write_bytes(value)
    (out / "manifest.json").write_bytes(as_json(receipt))
    return receipt


def compile_standard(root, website, sources, previous_display, assets, out, geography_path=None, recovery_intake=None,
                     disclosure_bundle_sha256=None):
    config, docs = root / "config/research_profiles", root / "docs/research"
    spec, routes = read_contract(config)
    latest = json.loads((docs / "round_summary_r101.json").read_bytes())
    next_display = json.loads((docs / "round_summary_r102.json").read_bytes())
    current = json.loads((docs / "round_summary_r104.json").read_bytes())
    archived = json.loads((docs / "round_summary_r99.json").read_bytes())
    pins = latest["verification"]["two_science_replays"][0]["actual"]
    files, reference = frozen_inputs(docs / "census_original_attribute_coverage_v1.tar.gz", archived["candidate_id"], pins)
    source_sha = latest["verification"]["source_manifest_sha256"]
    web_sha = current["verification"]["offline_replay_files"]["census_93x51_preview.csv"]
    web = checked_source_bytes(website, web_sha)
    manifest = json.loads(checked_source_bytes(sources, source_sha))
    previous_sha = next_display["verification"]["output_sha256"]["census_display.json"]
    display_doc = json.loads(checked_source_bytes(previous_display, previous_sha))
    display = verify_display_document(display_doc, display_csv(display_doc), release_id=latest["candidate_id"],
                                      project_ids=tuple(legacy_grid(web, routes)))
    latest_files = {}
    store = ContentStore(assets)
    for path in files:
        if store.path(pins[path]).exists():
            latest_files[path] = store.read(pins[path])
    if len(latest_files) == len(files):
        files, reference = latest_files, pins
        reference_id = latest["candidate_id"]
    else:
        reference_id = archived["candidate_id"]
    science = frozen_science(files, reference, pins)
    catalog = root / "web/assets/reason_codes_v2.json"
    reasons = json.loads(catalog.read_bytes())["codes"]
    geography = geography_sha = None
    if geography_path:
        geo_summary = json.loads((docs / "round_summary_r103.json").read_bytes())
        geography_sha = geo_summary["verification"]["output_sha256"]["geo_projection.json"]
        geography = json.loads(checked_source_bytes(geography_path, geography_sha))
    source_profile = load_profile(config / "au_ree_census_evidence_fill_v16.json")
    registry = load_registry(source_profile.registry_path)
    inputs, evidence_pins = open_inputs(config, docs, source_manifest_sha=source_sha)
    evidence_pins.update({name: digest(Path(__file__).with_name(name).read_bytes()) for name in ("census_display.py", Path(__file__).name)})
    rule_path = config.parent / rebinding.POLICY
    if rule_path.is_file() and manifest["cutoff"] == "2026-12-01":
        inputs["researcher_rebinding"], rule_pins = rebinding.load_rebinding(
            rule_path, docs / rebinding.LEDGER, manifest["cutoff"], manifest["timezone"],
        )
        evidence_pins.update(rule_pins)
        comparison_path = config / "census_restatement_comparisons_v1.json"
        comparison_bytes = comparison_path.read_bytes()
        inputs["census_restatement_comparisons"] = json.loads(comparison_bytes)
        evidence_pins[comparison_path.name] = digest(comparison_bytes)
        for name in ("census_resource_rebinding.py", "researcher_resource_rules.py", "resource_statement_qualifiers.py",
                     "census_rebinding_review.py", "census_restatement_review.py"):
            evidence_pins[name] = digest(Path(__file__).with_name(name).read_bytes())
    intakes = tuple(dict.fromkeys([recovery_intake] if isinstance(recovery_intake, str) else recovery_intake or ()))
    for intake in intakes:
        store.read(intake)
    inputs["recovery_intake_sha256s"] = intakes
    if disclosure_bundle_sha256:
        inputs["public_disclosure_bundle"] = json.loads(store.read(disclosure_bundle_sha256))
        evidence_pins["census_public_disclosure_intakes"] = disclosure_bundle_sha256
        evidence_pins["census_public_disclosure_implementation"] = digest(Path(__file__).with_name("census_public_disclosures.py").read_bytes())
        if inputs["public_disclosure_bundle"].get("archived_tenement_plan_sha256"):
            evidence_pins.update({name: digest(Path(__file__).with_name(name).read_bytes()) for name in ("geography.py", "official_geography.py")})
    doc, audit, formal_audit = build_standard(spec, routes, files["census/census.csv"], web, files, manifest, display,
                                             assets, science, reasons, geography, inputs, registry)
    exception_policy = (config / POLICY_FILE).read_bytes()
    apply_legacy_exceptions(doc, audit, json.loads(exception_policy), web_sha, store)
    return write_candidate(out, doc, audit, formal_audit, {
        "legacy_display_exceptions_sha256": digest(exception_policy),
        "legacy_display_exceptions_implementation_sha256": digest(Path(__file__).with_name("census_legacy_exceptions.py").read_bytes()),
        "recovery_intake_sha256": intakes[0] if intakes else None,
        **({"additional_recovery_intake_sha256s": intakes[1:]} if len(intakes) > 1 else {}),
        "contract_sha256": digest(as_json(spec)), "crosswalk_sha256": digest(as_json(routes)),
        "source_manifest_sha256": source_sha, "parent_research_id": latest["candidate_id"],
        "frozen_reference_id": reference_id, "legacy_website_sha256": web_sha,
        "prior_display_sha256": previous_sha, "geography_sha256": geography_sha,
        "reason_catalog_sha256": digest(catalog.read_bytes()),
        "implementation_sha256": digest(Path(__file__).read_bytes()),
        "display_evidence_sha256": digest(Path(__file__).with_name("census_display_evidence.py").read_bytes()),
        "display_recovery_sha256": digest(Path(__file__).with_name("census_display_recovery.py").read_bytes()),
        "heavy_mineral_context_sha256": digest(Path(__file__).with_name("census_heavy_mineral_context.py").read_bytes()),
        "estimate_date_readback_sha256": digest(Path(__file__).with_name("census_estimate_dates.py").read_bytes()),
        "source_bound_statement_context_sha256": digest(Path(__file__).with_name("census_display_statement_context.py").read_bytes()),
        "resource_quantity_lanes_sha256": digest(Path(__file__).with_name("census_resource_quantity_lanes.py").read_bytes()),
        "geometry_oxides": {"engine": oxide_geometry_runtime(),
                            "attribute_rows_sha256": digest(Path(__file__).with_name("resource_attribute_geometry.py").read_bytes()),
                            "paired_oxide_grades_sha256": digest(Path(__file__).with_name("census_display_paired_oxides.py").read_bytes()),
                            "linked_treo_proportions_sha256": digest(Path(__file__).with_name("resource_treo_proportions.py").read_bytes()),
                            "sha256": digest(Path(__file__).with_name("census_display_oxide_geometry.py").read_bytes())},
        "evidence_input_sha256": evidence_pins, "registry_sha256": registry.sha256,
    })


def legacy_export(migration, config, output):
    """Recover the two frozen legacy views from the new candidate's lossless crosswalk."""
    _, routes = read_contract(config)
    rows = defaultdict(dict)
    for r in csv.DictReader(StringIO(gzip.decompress(migration.read_bytes()).decode("utf-8"))):
        if r["legacy_view"] == "WEBSITE":
            rows[r["project_id"]][r["legacy_column"]] = r["legacy_value"]
    restored = [[r["legacy_label"] for r in routes], *[
        [row.get(r["legacy_id"], "") for r in routes] for row in rows.values()
    ]]
    sink = StringIO(newline="")
    csv.writer(sink, quoting=csv.QUOTE_ALL, lineterminator="\r\n").writerows(restored)
    output.write_bytes(sink.getvalue().encode("utf-8-sig"))
