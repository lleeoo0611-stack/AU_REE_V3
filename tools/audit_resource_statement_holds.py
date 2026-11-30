"""Recheck manually annotated resource statement holds on exact published bytes."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from au_ree_v3.census_resource_display import _original_phrase, _scope_phrase
from au_ree_v3.cohort_resource_review import RULE_VERSION, assessed_resource_checks, governed_conflict_check
from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.documents import DocumentCache
from au_ree_v3.fresh_research import _verified_edition
from au_ree_v3.normalization import reported_interval
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.resource_extraction import _chemical_species
from au_ree_v3.resource_policy import RECEIPT_PIN as R1_POLICY_PIN, RESOURCE_POLICY_SHA256, supports_inferred_resource
from au_ree_v3.resource_relationships import ResourceStatementReview
from au_ree_v3.resource_selection import primary_treo_cutoff_issue, resource_category_issue
from au_ree_v3.resource_statement_qualifiers import reported_cutoff_values, reported_estimate_caption_date
from au_ree_v3.resource_statement_text import flatten_report_text
from au_ree_v3.sources import ContentStore

ROOT = Path(__file__).resolve().parents[1]
EXPECTATIONS = ROOT / "tests/fixtures/held_resource_statements_v1.json"
COHORT_REVIEW_SCHEMA = "historical-resource-cohort-statement-review-v1"
REBOUND_REVIEW_SCHEMA = "fixed-jorc-resource-evidence-replay-v1"
_POSITION = re.compile(r"PDF page (\d+), line (\d+), columns (\d+)-(\d+)")
_LINES = re.compile(r"PDF page (\d+), lines? (\d+)(?:-(\d+))?")


def audit(profile, manifest, assets, build):
    raw_manifest = manifest.read_bytes()
    sources = json.loads(raw_manifest)
    expected = json.loads(EXPECTATIONS.read_bytes())
    observed = (json.loads(line) for line in (build / "observations/observations.jsonl").read_bytes().splitlines())
    selected = {(row["project_id"], row["source_sha256"]) for row in observed if row["selected_for_census"]}
    events = {row["receipt_sha256"]: row for row in sources["events"] if row["status"] == "PUBLIC_CAPTURED"}
    settings = load_profile(profile)
    content = ContentStore(assets)
    cache = DocumentCache()
    checked = []
    for case in expected["cases"]:
        source, project = case["source_sha256"], case["project_id"]
        edition, = [row for row in sources["editions"] if row["sha256"] == source and project in row["project_ids"]]
        capture = edition["receipt_sha256"]
        temporal = _verified_edition(settings, edition, events[capture], content)
        if temporal.status != "ELIGIBLE" or (project, source) in selected:
            raise ValueError(f"Exact held statement was selected or lost its capture proof: {case['case']}")
        pdf = cache.pdf(content.read(source), source, max(page for page, _ in case["witnesses"]))
        evidence = []
        for page, quote in case["witnesses"]:
            anchor = _original_phrase(pdf, page, quote)
            if anchor is None:
                raise ValueError(f"Independent native evidence cannot be located: {case['case']}, page {page}")
            evidence.append({"physical_page": anchor.page, "locator": anchor.locator, "quote": anchor.text})
        checked.append({**{key: value for key, value in case.items() if key != "witnesses"},
                        "capture_sha256": capture, "temporal_decision_id": temporal.decision_id, "evidence": evidence})
    return {"schema": expected["schema"], "status": "PASS", "source_manifest_sha256": sha256(raw_manifest).hexdigest(),
            "known_scope_negative_count": len(checked), "formal_admission_false_positives": 0,
            "scope": "NAMED_ORIGINAL_NEGATIVES_ONLY", "generalized_admission_precision_recall": "UNMEASURED",
            "cases": checked}


def _checked_pdf(case, files, project, profile, cache):
    manifest, events, content = files[case["input"]]
    digest, capture = case["source_sha256"], case["capture_sha256"]
    edition, = (item for item in manifest["editions"]
                if item["sha256"] == digest and item["receipt_sha256"] == capture
                and project in item["project_ids"] and item["kind"] == "pdf")
    temporal = _verified_edition(profile, edition, events[capture], content)
    if temporal.status != "ELIGIBLE":
        raise ValueError("Scoped resource witness lacks exact public evidence by cutoff")
    pdf = cache.pdf(content.read(digest), digest, max(row["page"] for row in case["witnesses"]))
    anchors = []
    for row in case["witnesses"]:
        anchor = _original_phrase(pdf, row["page"], row["quote"])
        if anchor is None:
            raise ValueError(f"Scoped resource witness absent: {row['id']}, physical page {row['page']}")
        anchors.append({"id": row["id"], "physical_page": anchor.page, "locator": anchor.locator, "quote": anchor.text})
    return {"source_sha256": digest, "capture_sha256": capture, "source_url": edition["url"],
            "source_kind": edition["kind"], "publication_date": case["publication_date"],
            "statement_role": case["statement_role"], "temporal_decision": temporal.to_dict(),
            "witnesses": anchors, "pages_decoded": len(pdf.pages)}


def _decimal_bounds(annotation, quotes):
    token = annotation["token"]
    unit_token = annotation["native_unit_token"]
    if not re.search(rf"(?<![0-9.,]){re.escape(token)}(?![0-9.,])", quotes[annotation["witness"]]):
        raise ValueError("Decimal comparison token is absent from its exact native witness")
    if not re.search(rf"(?<![A-Za-z]){re.escape(unit_token)}(?![A-Za-z])", quotes[annotation["unit_witness"]]):
        raise ValueError("Decimal comparison unit is absent from its exact native header")
    scale = {"t": Decimal("0.001"), "kt": Decimal(1), "Mt": Decimal(1),
             "%": Decimal(1), "ppm": Decimal("0.0001")}[annotation["unit"]]
    center = Decimal(token.replace(",", ""))
    step = Decimal(annotation["printed_step"])
    if not (center.is_finite() and center > 0 and step.is_finite() and step > 0):
        raise ValueError("Decimal comparison requires positive finite source precision")
    return (center - step / 2) * scale, (center + step / 2) * scale


def _arithmetic(case, quotes):
    results = []
    for check in case["decimal_checks"]:
        units = tuple(item["unit"] for item in check["inputs"])
        values = [_decimal_bounds(item, quotes) for item in check["inputs"]]
        if check["kind"] == "REPORTED_MASS_INTERSECTION" and len(units) == 2 and set(units) <= {"t", "kt"}:
            left, right = values
        elif (check["kind"] == "ORE_GRADE_MASS_INTERSECTION" and len(units) == 3
              and units[0] == "Mt" and units[1] in {"%", "ppm"} and units[2] in {"t", "kt"}):
            ore, grade, right = values
            left = ore[0] * grade[0] * 10, ore[1] * grade[1] * 10
        else:
            raise ValueError("Unknown independent resource arithmetic check")
        intersects = max(left[0], right[0]) <= min(left[1], right[1])
        if intersects != check["expected_intersection"]:
            raise ValueError("Independent resource rounding result differs from the reviewed oracle")
        results.append({**check, "left_bounds_kt": [format(value, "f") for value in left],
                        "right_bounds_kt": [format(value, "f") for value in right], "intersects": intersects})
    return results


def audit_comparability(profile_path, manifest, assets, build, challenge, annexes):
    """Replay fixed and independently captured scoped negatives against the locked R1 policy."""
    profile = load_profile(profile_path)
    spec = json.loads(challenge.read_bytes())
    if spec["schema"] != "resource-comparability-challenge-v1":
        raise ValueError("Unknown resource comparability challenge schema")
    files = {}
    for label, path, store in [("fixed", manifest, assets), *annexes]:
        raw = Path(path).read_bytes()
        payload = json.loads(raw)
        if (label in files or sha256(raw).hexdigest() != spec["manifest_sha256"][label]
                or label != "fixed" and payload.get("base_manifest_sha256") != spec["manifest_sha256"]["fixed"]):
            raise ValueError("Resource challenge requires its exact source manifest scope")
        events = {row["receipt_sha256"]: row for row in payload["events"] if row["status"] == "PUBLIC_CAPTURED"}
        files[label] = payload, events, ContentStore(Path(store))
    if files.keys() != spec["manifest_sha256"].keys():
        raise ValueError("Missing required resource challenge source manifests")
    inputs = (build / "decision/mcda_inputs.json").read_bytes()
    table = json.loads(inputs)
    report = json.loads((build / "build_receipt.json").read_bytes())
    inputs_sha = sha256(inputs).hexdigest()
    if (report["mcda_inputs_hash"] != inputs_sha or report["input_artifacts"]["sources"] != spec["manifest_sha256"]["fixed"]
            or table["policy_sha256"] != spec["policy_sha256"] or table["research_cutoff"] != profile.research_cutoff.isoformat()
            or table["research_timezone"] != profile.timezone.key):
        raise ValueError("Resource challenge requires the locked R1 method and date")
    cache, results = DocumentCache(), []
    for case in spec["cases"]:
        project = case["project_id"]
        criterion = table["criteria_by_project"][project]["R1"]
        documents = [_checked_pdf(edition, files, project, profile, cache) for edition in case["editions"]]
        held_shas = {document["source_sha256"] for document in documents}
        if any(row["source_sha256"] in held_shas for row in criterion["lineage"]):
            raise ValueError("A held original edition has entered formal R1 lineage")
        anchors = [row for document in documents for row in document["witnesses"]]
        quotes = {row["id"]: row["quote"] for row in anchors}
        if len(quotes) != len(anchors):
            raise ValueError("Scoped resource witness identities must be unique within a case")
        results.append({**{key: value for key, value in case.items() if key not in {"editions", "decimal_checks"}},
                        "editions": documents, "decimal_checks": _arithmetic(case, quotes),
                        "current_r1_state": criterion["state"], "current_r1_reason": criterion["reason"],
                        "formal_admission": False})
    return {"schema": spec["schema"], "status": "PASS", "scope": "NAMED_ORIGINAL_NEGATIVES_ONLY",
            "challenges_sha256": sha256(challenge.read_bytes()).hexdigest(), "manifest_sha256": spec["manifest_sha256"],
            "policy_sha256": table["policy_sha256"], "mcda_inputs_sha256": inputs_sha,
            "known_scope_negative_count": len(results), "formal_admission_false_positives": 0,
            "pdf_decodes": sum(len(row["editions"]) for row in results),
            "pdf_pages_decoded": sum(e["pages_decoded"] for row in results for e in row["editions"]),
            "generalized_admission_precision_recall": "UNMEASURED", "cases": results}


def _exact_recovered_rows(database, recovery):
    database_sha = sha256(database.read_bytes()).hexdigest()
    if recovery.get("database_sha256") != database_sha or recovery.get("status") != "PASS":
        raise ValueError("Statement review requires its exact successful recovery database")
    rows = defaultdict(list)
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro&immutable=1", uri=True)) as store:
        for (payload,) in store.execute("SELECT payload FROM raw_observations ORDER BY observation_id"):
            raw = json.loads(payload)
            native = json.loads(raw["original_payload"])
            key = raw["project_id"], raw["source_sha"], native["physical_page"], native["row_anchor"]["locator"]
            rows[key].append((raw, native))
    if sum(map(len, rows.values())) != recovery["counts"]["candidate_positions"]:
        raise ValueError("Reviewed native records differ from the recovery receipt")
    return rows


def _exact_recovered_cell(pdf, raw, native):
    for role in ("value_anchor", "header_anchor", "unit_anchor"):
        span = native[role]
        actual = pdf.locate(span["physical_page"], line=span["line"], column=span["start_column"],
                            end_column=span["end_column"])
        if actual.locator != span["locator"] or actual.text.strip() != span["text"].strip():
            raise ValueError(f"Token/header/unit cannot be reproduced at {span['locator']}")
    value = native["value_anchor"]
    if raw["raw_value"] != value["text"] or raw["raw_unit"] != native["native_unit"]:
        raise ValueError("Original raw value or unit differs from the exact native binding")
    _, low, high = reported_interval(value["text"])
    if [Decimal(v) for v in native["raw_rounding_interval"]] != [low, high]:
        raise ValueError(f"Printed token precision differs at {value['locator']}")
    return {
        "observation_id": raw["observation_id"], "variable": raw["variable"],
        "raw_value": raw["raw_value"], "raw_unit": raw["raw_unit"],
        "checks": {
            "COLUMN_ROLE": _check("PASS", "EXACT_NATIVE_VALUE_HEADER_AND_UNIT", [
                native["value_anchor"]["locator"], native["header_anchor"]["locator"],
                native["unit_anchor"]["locator"],
            ]),
            "PRECISION": _check("PASS", "LEXICAL_ROUNDING_INTERVAL_REPRODUCED",
                                [value["locator"]]),
        },
    }


def _check(status, reason, proof):
    if status not in {"PASS", "FAIL", "BLOCKED", "NOT_RUN"} or (status in {"PASS", "FAIL"} and not proof):
        raise ValueError("A tested statement decision requires exact original evidence")
    return {"status": status, "reason": reason, "proof": proof}


def _same_printed_row(case, native):
    row_label = " ".join(case["row"].split()).casefold()
    row_text = " ".join(native["row_anchor"]["text"].split()).casefold()
    table_label = " ".join(case["table"].split()).casefold()
    caption = " ".join(" ".join(span["text"].split()) for span in native["caption_anchors"]).casefold()
    return bool(row_label and row_text.startswith(row_label + " ") and table_label
                and re.search(rf"(?<!\w){re.escape(table_label)}(?!\w)", caption))


def _governed_joins(observation, native, cases):
    result = []
    for case in cases:
        if (case["variable"], case["raw_unit"]) != (observation["variable"], observation["raw_unit"]):
            continue
        if (not _same_printed_row(case, native)
                or Decimal(case["raw_value"].replace(",", "")) != Decimal(observation["raw_value"].replace(",", ""))):
            continue
        result.append({name: case[name] for name in (
            "observation_id", "outcome", "reason", "selected_for_census", "scope_id", "statement_id"
        )})
    return result


def _cohort_assertions(case, pdf):
    anchors = {}
    for role, (page, quote) in case["witnesses"].items():
        original = _original_phrase(pdf, page, quote)
        if not original:
            raise ValueError(f"{case['case_id']} {role}: witness must exist uniquely on PDF page {page}")
        anchors[role] = {"physical_page": original.page, "locator": original.locator, "quote": original.text}
    results = {gate: _check(status, reason, [anchors[name] for name in proof]) for gate, (
        status, reason, proof
    ) in case["findings"].items()}
    chemistry = results.get("CHEMICAL_BASIS")
    if chemistry and chemistry["reason"] == "EXACT_FIFTEEN_TREO_MEMBER_DEFINITION":
        members = _chemical_species((anchors["definition"]["quote"],))
        if set(members) != set(TOTAL_REO_15):
            raise ValueError(f"{case['case_id']}: original TREO definition differs from the strict member set")
        chemistry["members"] = list(members)
    return results


def audit_recovered_statements(profile, manifest, assets, build, recovery, database, review, relationship_spec=None):
    """Replay statement-level proof for every originally recovered numeric row."""
    review_bytes = review.read_bytes()
    spec = json.loads(review_bytes)
    manifest_bytes = manifest.read_bytes()
    manifest_sha = sha256(manifest_bytes).hexdigest()
    recovery_bytes = recovery.read_bytes()
    recovered = json.loads(recovery_bytes)
    recovery_sha = sha256(recovery_bytes).hexdigest()
    if (spec["schema"] != COHORT_REVIEW_SCHEMA or recovered["source_manifest_sha256"] != manifest_sha
            or recovered["database_sha256"] != spec["database_sha256"]
            or (recovered["cutoff"], recovered["timezone"]) != (spec["cutoff"], spec["timezone"])):
        raise ValueError("Statement review input identity differs from the frozen cohort")
    rows = _exact_recovered_rows(database, recovered)
    settings = load_profile(profile)
    projects = {}
    relationship_review = None
    relationship_sha = None
    if relationship_spec is not None:
        projects = {project.project_id: project for project in load_registry(settings.registry_path).projects}
        relationship_bytes = relationship_spec.read_bytes()
        relationship_sha = sha256(relationship_bytes).hexdigest()
        relationship_review = ResourceStatementReview(json.loads(relationship_bytes), manifest_sha)
        relationship_review.verify_cohort(recovered["database_sha256"])
    sources = json.loads(manifest_bytes)
    events = {row["receipt_sha256"]: row for row in sources["events"] if row["status"] == "PUBLIC_CAPTURED"}
    content, cache = ContentStore(assets), DocumentCache()
    ledger, incumbents = defaultdict(list), defaultdict(list)
    build_bytes = (build / "build_receipt.json").read_bytes()
    build_receipt = json.loads(build_bytes)
    observation_path = "observations/observations.jsonl"
    governed_bytes = (build / observation_path).read_bytes()
    if (build_receipt["input_artifacts"]["sources"] != manifest_sha
            or build_receipt["input_artifacts"]["profile"] != settings.sha256
            or build_receipt["scientific_artifacts"][observation_path] != sha256(governed_bytes).hexdigest()):
        raise ValueError("Governed observations belong to a different source manifest or research profile")
    resource_pin = build_receipt.get(R1_POLICY_PIN)
    inferred_admitted = resource_pin == settings.resource_selection_policy_sha256 and supports_inferred_resource(resource_pin)
    for record in map(json.loads, governed_bytes.splitlines()):
        project = record["project_id"]
        ledger[project, record["source_sha256"], record["page"]].append(record)
        if record["selected_for_census"] and record["variable"] in {"ore_mt", "grade", "contained_treo_kt"}:
            incumbents[project].append({key: record[key] for key in (
                "observation_id", "variable", "raw_value", "raw_unit", "source_sha256", "scope_id", "statement_id",
            )})
    out = []
    for case in spec["records"]:
        project, source, page, row = (case[key] for key in (
            "project_id", "source_sha256", "physical_page", "row_locator"
        ))
        entries = rows.pop((project, source, page, row))
        captures = {native["source_capture_sha256"] for _, native in entries}
        edition, = [row for row in sources["editions"] if row["sha256"] == source and project in row["project_ids"]
                    and row["receipt_sha256"] in captures]
        capture = edition["receipt_sha256"]
        temporal = _verified_edition(settings, edition, events[capture], content)
        if temporal.status != "ELIGIBLE":
            raise ValueError(f"Source is no longer cutoff-eligible: {case['case_id']}")
        last_page = max(page, *(p for p, _ in case["witnesses"].values()))
        pdf = cache.pdf(content.read(source), source, None if relationship_review else last_page)
        exact_row = pdf.locate(page, line=int(row.rsplit(" ", 1)[-1]))
        if any(row != exact_row.locator or native["row_anchor"]["text"] != exact_row.text for _, native in entries):
            raise ValueError(f"Exact native resource row differs: {case['case_id']}")
        checks = _cohort_assertions(case, pdf)
        observations = []
        for raw, native in entries:
            observation = _exact_recovered_cell(pdf, raw, native)
            observation["governed_matches"] = _governed_joins(observation, native, ledger[project, source, page])
            if relationship_review is not None and "CONFLICT" not in checks:
                observation["checks"]["CONFLICT"] = governed_conflict_check(observation, native["value_anchor"])
            observations.append(observation)
        details = {}
        if relationship_review is not None:
            raw, native = entries[0]
            anchor = {**native, "project_id": project, "candidate_id": raw["observation_id"]}
            scope = _scope_phrase(anchor, projects[project])
            checks, relation_id = assessed_resource_checks(
                pdf, anchor, edition, scope, checks, relationship_review,
                r1_v2=inferred_admitted,
            )
            details.update(qualifier_relationship_id=relation_id, pages_decoded=len(pdf.pages),
                           incumbent_resource_observations=incumbents[project])
        out.append({**{key: value for key, value in case.items() if key not in {"findings", "witnesses"}},
                    "capture_sha256": capture, "temporal_decision_id": temporal.decision_id,
                    "checks": checks, "observations": observations, **details})
    if rows:
        raise ValueError("Statement decisions omit originally recovered numeric rows")
    extra = {}
    if relationship_review is not None:
        relationship_data = relationship_review.receipt()
        extra.update(qualifier_rule=RULE_VERSION, qualifier_spec_sha256=relationship_sha,
                     governed_build_receipt_sha256=sha256(build_bytes).hexdigest(),
                     qualifier_relationship_rows=len(relationship_data["rows"]))
    return {"schema": COHORT_REVIEW_SCHEMA, "status": "PASS", "source_manifest_sha256": manifest_sha,
            "recovery_sha256": recovery_sha, "database_sha256": recovered["database_sha256"],
            "review_sha256": sha256(review_bytes).hexdigest(), "governed_build_code_commit": build_receipt["code_commit"],
            "governed_observations_sha256": sha256(governed_bytes).hexdigest(), "reviewed_statement_rows": len(out),
            "observation_count": sum(len(record["observations"]) for record in out), "records": out, **extra}


def _replay_report_quote(document, proof):
    match = _LINES.fullmatch(proof["locator"])
    if not match or int(match[1]) != proof["physical_page"]:
        raise ValueError(f"Invalid physical locator: {proof['locator']}")
    first, last = int(match[2]), int(match[3] or match[2])
    native = "\n".join(document.locate(proof["physical_page"], line=line).text for line in range(first, last + 1))
    if flatten_report_text(proof["quote"]) not in flatten_report_text(native):
        raise ValueError(f"Reported qualification cannot be located at {proof['locator']}")


def _rebound_capture(edition, projects, profile, events, store, cache):
    digest, capture = edition["sha256"], edition["receipt_sha256"]
    if not projects.issubset(edition["project_ids"]):
        raise ValueError("Native observation capture is outside its reviewed Project scope")
    temporal = _verified_edition(profile, edition, events[capture], store)
    if temporal.status != "ELIGIBLE":
        raise ValueError("Rebound observation lost the pinned same-edition temporal eligibility")
    return cache.pdf(store.read(digest), digest), temporal.decision_id


def _replay_rebound_position(position, document):
    match = _POSITION.fullmatch(position["original_value_locator"])
    if not match:
        raise ValueError("Rebound position requires exact page, line and columns")
    page, line, column, last = map(int, match.groups())
    located = document.locate(page, line=line, column=column, end_column=last)
    if located.text.strip() != position["original_value"]:
        raise ValueError(f"Original resource cell differs at {located.locator}")
    _, low, high = reported_interval(located.text.strip())
    native_cutoff = position["checks"]["CUTOFF"]
    cutoff = native_cutoff["cutoff"]
    cutoff_proofs = native_cutoff["proof"]
    if not any(cutoff in reported_cutoff_values(proof["quote"]) for proof in cutoff_proofs):
        raise ValueError(f"Original cutoff grammar differs at {located.locator}")
    policy_issue = primary_treo_cutoff_issue(cutoff["analyte"], cutoff["unit"], cutoff["amount"], r1_v2=True)
    if bool(policy_issue) != (native_cutoff["status"] == "FAIL"):
        raise ValueError(f"Approved cutoff policy differs at {located.locator}")
    category = position["checks"]["JORC_CATEGORY"]["category"]
    if resource_category_issue(category, r1_v2=True):
        raise ValueError("Original Inferred-only class is outside the approved method scope")
    dated = position["checks"]["ESTIMATE_DATE"]
    captions = [proof for proof in dated["proof"] if reported_estimate_caption_date(proof["quote"])]
    if captions and any(reported_estimate_caption_date(proof["quote"])["date"] != dated["estimate_date"]
                        for proof in captions):
        raise ValueError("Reviewed estimate date differs from the native dated table caption")
    for gate in position["checks"].values():
        for proof in gate["proof"]:
            _replay_report_quote(document, proof)
    return {**position, "physical_page": page, "source_pages": len(document.pages),
            "exact_value_readback": True, "rounding_interval": [format(low, "f"), format(high, "f")],
            "cutoff_policy_issue": policy_issue, "estimate_date_caption_replayed": bool(captions)}


def replay_rebound_resource_evidence(profile_path, manifest_path, assets, review):
    """Reread exact native tokens and scope qualifiers for the frozen Inferred-only Census keys."""
    profile = load_profile(profile_path)
    manifest_bytes, review_bytes = manifest_path.read_bytes(), review.read_bytes()
    manifest, prior = json.loads(manifest_bytes), json.loads(review_bytes)
    if (prior["schema"] != "census-r1-method-original-audit-v1"
            or not prior["selection_policy_sha256"] == profile.resource_selection_policy_sha256 == RESOURCE_POLICY_SHA256
            or (manifest["cutoff"], manifest["timezone"]) != (profile.research_cutoff.isoformat(), profile.timezone.key)):
        raise ValueError("Resource evidence replay requires the approved policy and cutoff")
    by_capture = {edition["receipt_sha256"]: edition for edition in manifest["editions"]}
    events = {row["receipt_sha256"]: row for row in manifest["events"] if row["status"] == "PUBLIC_CAPTURED"}
    projects = defaultdict(set)
    keys = set()
    targets = prior["inferred_census_cells"]
    for row in targets:
        key = row["project_id"], row["column_id"]
        if key in keys or not row["verified_candidate_ids"]:
            raise ValueError("Incomplete or duplicate frozen Census target")
        keys.add(key)
        for position in row["verified_candidate_ids"]:
            projects[position].add(row["project_id"])
    if (len(keys) != prior["summary"]["fixed_inferred_cells"]
            or len(projects) != prior["summary"]["distinct_rebound_inferred_observations"]
            or projects.keys() != prior["rebound_inferred_observations"].keys()):
        raise ValueError("Rebound observations do not exactly cover the frozen Census targets")
    cache, store, by_id, documents = DocumentCache(), ContentStore(assets), {}, {}
    for identity, position in prior["rebound_inferred_observations"].items():
        capture = position["capture_sha256"]
        edition = by_capture[capture]
        if (edition["sha256"], edition["url"], edition["kind"]) != (position["source_sha256"], position["source_url"], "pdf"):
            raise ValueError("Rebound position differs from its exact original source edition")
        document_key = capture, frozenset(projects[identity])
        if document_key not in documents:
            documents[document_key] = _rebound_capture(edition, projects[identity], profile, events, store, cache)
        document, temporal_decision_id = documents[document_key]
        if temporal_decision_id != position["temporal_decision_id"]:
            raise ValueError("Rebound position differs from its original temporal decision")
        by_id[identity] = _replay_rebound_position(position, document)
    rows = []
    for row in targets:
        checks = dict(row["operative_blockers"])
        sources = sorted({by_id[key]["source_sha256"] for key in row["verified_candidate_ids"]})
        rows.append({**row, "checks": checks, "source_sha256": sources,
                     "reason": sorted(set(checks.values()))})
    return {"schema": REBOUND_REVIEW_SCHEMA, "status": "PASS", "coverage": len(rows),
            "source_manifest_sha256": sha256(manifest_bytes).hexdigest(), "prior_audit_sha256": sha256(review_bytes).hexdigest(),
            "selection_policy_sha256": profile.resource_selection_policy_sha256,
            "cutoff": manifest["cutoff"], "timezone": manifest["timezone"],
            "project_count": len({row["project_id"] for row in rows}),
            "native_positions": len(by_id), "exact_originals": len(documents),
            "operative_gate_counts": dict(Counter(gate for row in rows for gate in row["checks"])),
            "rows": rows, "replayed_positions": by_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("profile", "manifest", "assets", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--build", type=Path, help="Governed research build for statement hold and challenge reviews")
    parser.add_argument("--challenge", type=Path, help="Replay a scoped resource comparability challenge")
    parser.add_argument("--annex", nargs=3, action="append", default=[], metavar=("LABEL", "MANIFEST", "CAS"))
    parser.add_argument("--recovered-statements", nargs=3, type=Path, metavar=("RECOVERY", "SQLITE", "REVIEW"),
                        help="Replay the original numeric cohort statement evidence")
    parser.add_argument("--resource-statement-spec", type=Path,
                        help="Replay resource qualifiers from the pinned same-edition relationship specification")
    parser.add_argument("--rebound-review", type=Path, help="Reread the exact original 32-key Inferred-only audit")
    args = parser.parse_args()
    if args.rebound_review:
        result = replay_rebound_resource_evidence(args.profile, args.manifest, args.assets, args.rebound_review)
    elif not args.build:
        parser.error("--build is required for governed statement and comparability reviews")
    elif args.recovered_statements:
        result = audit_recovered_statements(args.profile, args.manifest, args.assets, args.build,
                                            *args.recovered_statements, relationship_spec=args.resource_statement_spec)
    elif args.challenge:
        result = audit_comparability(args.profile, args.manifest, args.assets, args.build, args.challenge, args.annex)
    else:
        result = audit(args.profile, args.manifest, args.assets, args.build)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    count = result.get("coverage", result.get("reviewed_statement_rows", result.get("known_scope_negative_count")))
    print(json.dumps({"status": result["status"], "cases": count}))


if __name__ == "__main__":
    main()
