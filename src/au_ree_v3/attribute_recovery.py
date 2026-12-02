"""Replay historical text anchors and diagnose their Census display use."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
import re

from .census_display import verify_display_document
from .development import bind_native_quote, review_development_language
from .contracts import Source
from .documents import DocumentCache, read_asset
from .native_table_work import COHORT_RECOVERY_SCHEMA
from .research_delta import ResearchBuild
from .sources import ContentStore

SCHEMA = "historical-text-attribute-evidence-v1"
_ATTRIBUTES = {"礦床型態": "DEPOSIT_TYPE", "開發階段": "DEVELOPMENT_STAGE"}
_ROLE_INDICATORS = {
    "ASX代碼": (
        ("HISTORICAL_LISTING_REFERENCE", r"\bASX\s*(?:(?:stock\s+)?(?:code|ticker)\s*)?[:–-]\s*[A-Z][A-Z0-9]{1,5}\b"),
    ),
    "未上市公司": (
        ("HISTORICAL_PRIVATE_ENTITY_REFERENCE", r"\b(?:unlisted|privately held|private company)\b"),
        ("CORPORATE_FORM_REFERENCE", r"\b(?:proprietary limited|pty\.? ltd\.?)\b"),
    ),
    "開發商": (
        ("OPERATOR_REFERENCE", r"\b(?:operators?|operated by|owner and operator)\b"),
        ("OWNERSHIP_REFERENCE", r"\b(?:owned|owners?|ownership|holds \d+%|joint venture)\b"),
        ("FORMER_INTEREST_REFERENCE", r"\b(?:relinquish\w*|divest\w*|withdr\w*|sold|disposed)\b"),
    ),
    "礦床型態": (
        ("EXPLORATION_MODEL", r"\b(?:possible|potential|prospectiv\w*|target\w*|interpreted|conceptual)\b"),
        ("HOST_DESCRIPTION", r"\b(?:hosted|pegmatites?|granitoids?|carbonatite|strandline|palaeochannel)\b"),
    ),
    "產品/產出": (
        ("FORECAST_INDICATOR", r"\b(?:target\w*|forecast\w*|expect\w*|proposed|planned|would|modelled|scoping)\b"),
        ("TEST_PRODUCT_INDICATOR", r"\b(?:pilot|laboratory|testwork|trial\w*)\b"),
        ("PRODUCT_REFERENCE", r"\b(?:concentrate?s?|oxides?|carbonate?s?|production|zircon|ilmenite|rutile)\b"),
    ),
    "開發階段": (
        ("FORMER_INTEREST_REFERENCE", r"\b(?:relinquish\w*|divest\w*|withdr\w*|sold)\b"),
        ("EXPLORATION_ACTIVITY", r"\b(?:exploration|drilling|reconnaissance|sampling|assays?)\b"),
        ("TEST_ACTIVITY", r"\b(?:pilot|laboratory|testwork|trial\w*)\b"),
    ),
}
_UNBOUND_ROLE = {
    "ASX代碼": "QUOTE_DOES_NOT_BIND_EXCHANGE_TICKER_TO_PROJECT_ISSUER",
    "未上市公司": "PRIVATE_LISTING_STATUS_NOT_ATTESTED_AT_CUTOFF",
    "產品/產出": "PRODUCT_MATERIAL_AND_OUTPUT_ROLE_NOT_SOURCE_BOUND",
    "礦床型態": "ORIGINAL_WORDING_DOES_NOT_ASSERT_APPROVED_DEPOSIT_TYPE",
    "開發商": "CURRENT_OPERATOR_OR_DEVELOPER_ROLE_NOT_ATTESTED",
    "開發階段": "REPORTED_ACTIVITY_REQUIRES_SCOPED_DATED_MILESTONE",
}
_UNBOUND_INDICATORS = {
    "ASX代碼": (("HISTORICAL_LISTING_REFERENCE", "HISTORICAL_TICKER_NEEDS_CUTOFF_LISTING_EVIDENCE"),),
    "未上市公司": (
        ("HISTORICAL_PRIVATE_ENTITY_REFERENCE", "HISTORICAL_PRIVATE_STATUS_NEEDS_CUTOFF_EVIDENCE"),
        ("CORPORATE_FORM_REFERENCE", "CORPORATE_FORM_DOES_NOT_ESTABLISH_CURRENT_PRIVATE_LISTING_STATUS"),
    ),
    "開發商": (
        ("FORMER_INTEREST_REFERENCE", "FORMER_INTEREST_DOES_NOT_ESTABLISH_CURRENT_PARTICIPANT"),
        ("OPERATOR_REFERENCE", "HISTORICAL_OPERATOR_NEEDS_CURRENT_SCOPE_AND_DATE"),
        ("OWNERSHIP_REFERENCE", "OWNERSHIP_REFERENCE_DOES_NOT_ESTABLISH_CURRENT_DEVELOPER"),
    ),
    "礦床型態": (
        ("EXPLORATION_MODEL", "EXPLORATION_MODEL_OR_TARGET_NOT_CONFIRMED_DEPOSIT_TYPE"),
        ("HOST_DESCRIPTION", "HOST_DESCRIPTION_REQUIRES_APPROVED_NAMED_DEPOSIT_CLASSIFICATION"),
    ),
    "產品/產出": (
        ("FORECAST_INDICATOR", "PREDICTED_PRODUCT_REQUIRES_EXPLICIT_STUDY_SCENARIO"),
        ("TEST_PRODUCT_INDICATOR", "TEST_PRODUCT_DOES_NOT_ESTABLISH_COMMERCIAL_OUTPUT"),
        ("PRODUCT_REFERENCE", "PRODUCT_REFERENCE_REQUIRES_TYPED_STUDY_SCENARIO_OR_ACTUAL_OUTPUT"),
    ),
    "開發階段": (
        ("INSUFFICIENT_CONTEXT", "MIXED_OR_UNSCOPED_MILESTONE_LANGUAGE"),
        ("COMPLETED", "COMPLETION_LANGUAGE_REQUIRES_SCOPED_DATED_STUDY_WITNESSES"),
        ("ATTAINED", "COMMENCEMENT_LANGUAGE_REQUIRES_APPROVED_SCOPED_DATED_STAGE"),
        ("PLANNED", "FUTURE_MILESTONE_NOT_ATTAINED"),
        ("ONGOING", "ONGOING_STUDY_NOT_COMPLETED"),
        ("FORMER_INTEREST_REFERENCE", "WITHDRAWAL_OR_EXIT_REQUIRES_DATED_PROJECT_EVENT"),
        ("EXPLORATION_ACTIVITY", "EXPLORATION_ACTIVITY_NOT_APPROVED_PROJECT_MILESTONE"),
        ("TEST_ACTIVITY", "PILOT_OR_LAB_ACTIVITY_NOT_PROJECT_START"),
    ),
}


def _check(status, reason, **lineage):
    return {"status": status, "reason": reason, **lineage}


def _indicated_roles(column, anchors):
    roles = {
        role for role, pattern in _ROLE_INDICATORS[column]
        if any(re.search(pattern, anchor["quote"], re.IGNORECASE) for anchor in anchors)
    }
    if column == "開發階段":
        roles.update(role for anchor in anchors for _, role, _ in review_development_language(anchor["quote"]))
    return sorted(roles)


def _overlaps(recovered, approved):
    if recovered["page"] != approved["page"]:
        return False
    old, new = recovered["quote"], approved["quote"]
    return len(old.split()) >= 2 and re.search(rf"(?<!\w){re.escape(old)}(?!\w)", new) is not None or (
        len(new.split()) >= 2 and re.search(rf"(?<!\w){re.escape(new)}(?!\w)", old) is not None
    )


def _typed_attributes(build_path, build):
    raw = (build_path / "census/census_receipt.json").read_bytes()
    if sha256(raw).hexdigest() != build.receipt["scientific_artifacts"]["census/census_receipt.json"]:
        raise ValueError("Attribute evidence does not belong to the current research build")
    receipt = json.loads(raw).get("attribute_assessments") or {}
    result = defaultdict(list)
    for case in receipt.get("cases", ()):
        result[case["project_id"], case["source_sha256"], case["attribute_kind"]].append(case)
    return result


def _forecast_facts(display_path, build):
    facts = defaultdict(list)
    if display_path is None:
        return facts, None
    receipt_bytes = (display_path / "display_package_receipt.json").read_bytes()
    receipt = json.loads(receipt_bytes)
    document_path = display_path / "census_display.json"
    csv_path = display_path / "census_display_extended.csv"
    document_bytes, csv_bytes = document_path.read_bytes(), csv_path.read_bytes()
    if (receipt.get("status") != "PASS" or receipt["build_receipt_sha256"] != build.receipt_sha
            or receipt["source_manifest_sha256"] != build.receipt["input_artifacts"]["sources"]
            or any(sha256(data).hexdigest() != receipt["files"].get(path.name)
                   for path, data in ((document_path, document_bytes), (csv_path, csv_bytes)))):
        raise ValueError("Forecast display evidence is not bound to the candidate build")
    verified = verify_display_document(json.loads(document_bytes), csv_bytes,
                                       release_id=receipt["release_id"], project_ids=build.census_projects)
    for identity, fact in verified["facts"].items():
        if fact["field_id"] != "forecast_product_and_basis" or fact["data_role"] not in {"FORECAST", "ENGINEERING_PLAN"}:
            continue
        locator = re.match(r"PDF page (\d+),", fact["locator"])
        if locator:
            facts[fact["project_id"], fact["source_sha256"]].append({
                **fact, "fact_id": identity, "page": int(locator[1]),
            })
    return facts, sha256(receipt_bytes).hexdigest()


def _typed_link(column, project, digest, anchors, assessed, census):
    candidates = assessed.get((project, digest, _ATTRIBUTES.get(column)), ())
    matched = []
    for case in candidates:
        evidence = case.get("evidence") or case.get("review_evidence") or ()
        if evidence and any(_overlaps(anchor, evidence[0]) for anchor in anchors):
            matched.append(case)
    cell = census[project, column]
    if not matched:
        return None, "QUALIFIED_ASSERTION_IS_AT_A_DIFFERENT_ORIGINAL_LOCATION" if candidates else None
    selected = [item for item in matched
                if item.get("selection") and item["selection"]["selection_id"] == cell["selection_id"]]
    if len(selected) == 1:
        return selected[0], None
    if len(matched) == 1:
        return matched[0], matched[0].get("selection_blocker") or matched[0]["reason"]
    return None, "MULTIPLE_TYPED_ASSERTIONS_AT_ORIGINAL_EVIDENCE"


def _typed_checks(column, indicators, linked, reason):
    if linked and "assertion" in linked:
        role = linked["assertion"]["role"]
        selection_id = linked["selection"]["selection_id"] if linked.get("selection") else None
        states = {
            "COLUMN_ROLE": _check("PASS", "NATIVE_TYPED_ATTRIBUTE_ROLE_REPLAYED", role=role,
                                  selection_id=selection_id),
            "SCOPE": _check("PASS", "EXPLICIT_NATIVE_ATTRIBUTE_SCOPE_BOUND", scope=linked["assertion"]["scope"]),
            "CONFLICT": _check("PASS" if linked.get("selection") else "BLOCKED",
                               reason or "UNAMBIGUOUS_RELEASE_BOUND_TEXT_SELECTION"),
        }
        if linked["verdict"] == "SCIENTIFIC_CONFLICT":
            states["CONFLICT"] = _check("FAIL", linked["reason"])
        return states
    blocker = next((status for role, status in _UNBOUND_INDICATORS[column] if role in indicators),
                   _UNBOUND_ROLE[column])
    return {
        "COLUMN_ROLE": _check("BLOCKED", reason or blocker),
        "SCOPE": _check("BLOCKED", "HISTORICAL_QUOTE_DOES_NOT_BIND_CURRENT_CENSUS_SUBJECT"),
        "CONFLICT": _check("NOT_RUN", "NO_QUALIFIED_TEXT_ASSERTION_TO_COMPARE"),
    }


def _anchors_by_source(cells, assets, historical_assets):
    grouped = defaultdict(list)
    catalogue = {}
    for _, _, candidate in cells:
        digest = candidate["source_sha256"]
        grouped[digest].extend(candidate["anchors"])
        catalogue[digest] = candidate
    cache, content = DocumentCache(), ContentStore(assets)
    replayed, pages = {}, 0
    for digest, anchors in sorted(grouped.items()):
        candidate = catalogue[digest]
        if content.path(digest).is_file() or historical_assets is None:
            original = content.read(digest)
        else:
            original = read_asset(Source(source_key=anchors[0]["source_key"], url=candidate["source_url"],
                                         kind="pdf", sha256=digest, source_version=digest), historical_assets)
        pdf = cache.pdf(original, digest, max(anchor["page"] for anchor in anchors))
        pages += len(pdf.pages)
        for anchor in anchors:
            if digest != anchor["source_sha"]:
                raise ValueError("Historical text witness belongs to a different source")
            actual = bind_native_quote(pdf, anchor["source_key"], anchor["page"], anchor["quote"], anchor["role"])
            if actual.to_dict() != anchor:
                raise ValueError("Historical text witness no longer matches the exact PDF")
            replayed[actual.anchor_id] = actual.to_dict()
    return replayed, len(grouped), pages


def _audit_route(project, column, candidate, assessed, census, replayed, forecasts):
    digest, decision = candidate["source_sha256"], candidate["temporal_decision"]
    anchors = [replayed[anchor["anchor_id"]] for anchor in candidate["anchors"]]
    locators = [anchor["locator"] for anchor in anchors]
    indicators = _indicated_roles(column, anchors)
    linked, blocker = _typed_link(column, project, digest, anchors, assessed, census)
    typed = _typed_checks(column, indicators, linked, blocker)
    state = {"ELIGIBLE": "PASS", "CONFLICT": "FAIL", "INELIGIBLE": "FAIL"}.get(decision["status"], "BLOCKED")
    checks = {
        "ORIGINAL": _check("PASS", "EXACT_ORIGINAL_QUOTE_ANCHOR_REPLAYED", proof_locators=locators),
        **typed,
    }
    record = {"project_id": project, "column": column, "column_id": census[project, column]["column_id"],
              "source_sha256": digest,
              "locators": locators, "source_capture_sha256": candidate.get("source_capture_sha256"),
              "prior_temporal_check": _check(state, decision["reason"], decision_id=decision["decision_id"],
                                             policy_version=decision["policy_version"]),
              "historical_role_indicators": indicators, "checks": checks,
              "time_role": "DATED_NATIVE_HISTORY" if linked and linked.get("assertion", {}).get("event_date")
              else "HISTORICAL_SOURCE_CONTEXT_ONLY",
              "reason": next((entry["reason"] for entry in checks.values() if entry["status"] != "PASS"),
                             "RELEASE_BOUND_TEXT_ATTRIBUTE")}
    if linked and "assertion" in linked:
        record["assertion_id"] = linked["assertion"]["assertion_id"]
        record["selection_id"] = linked["selection"]["selection_id"] if linked.get("selection") else None
        record["typed_evidence_locators"] = [item["locator"] for item in linked["evidence"]]
    if column == "產品/產出":
        matched = [fact for fact in forecasts.get((project, digest), ())
                   if any(_overlaps(anchor, fact) for anchor in anchors)]
        if matched:
            record["time_role"] = "PREDICTED_OUTPUT_OR_ENGINEERING_PLAN"
            record["forecast_fact_ids"] = sorted(fact["fact_id"] for fact in matched)
            record["checks"] = {
                **checks,
                "COLUMN_ROLE": _check("PASS", "NATIVE_FORECAST_PRODUCT_CONTEXT_REPLAYED",
                                      roles=sorted({fact["data_role"] for fact in matched})),
                "SCOPE": _check("PASS", "EXPLICIT_STUDY_SCENARIOS_BOUND",
                                scopes=sorted({fact["scope"] for fact in matched})),
                "CONFLICT": _check("PASS", "VERIFIED_FORECAST_SCENARIOS_RETAINED_INDEPENDENTLY"),
            }
            record["reason"] = "ORIGINAL_FORECAST_DISPLAY_ONLY"
    return record


def audit_recovered_text(recovery_path, build_path, assets, historical_assets=None, display_path=None):
    """Recheck every archived text candidate and link only exact original typed roles."""
    raw = recovery_path.read_bytes()
    recovery = json.loads(raw)
    if recovery.get("schema") != COHORT_RECOVERY_SCHEMA or recovery.get("status") != "PASS":
        raise ValueError("Text evidence audit requires its successful native recovery receipt")
    build = ResearchBuild.load(build_path)
    assessed = _typed_attributes(build_path, build)
    forecasts, display_sha = _forecast_facts(display_path, build)
    if build.receipt["input_artifacts"]["sources"] != recovery["source_manifest_sha256"]:
        raise ValueError("Current build uses a different source manifest from the text cohort")
    cells = [(cell["project_id"], cell["column"], cell["candidate_text_evidence"])
             for cell in recovery["cells"] if cell["candidate_text_evidence"]]
    keys = {(project, column) for project, column, _ in cells}
    if len(keys) != len(cells) or len(keys) != recovery["counts"]["candidate_text_cells"] or any(
        column not in _ROLE_INDICATORS or (project, column) not in build.census for project, column in keys
    ):
        raise ValueError("Text route extent differs from the recovered Census")
    replayed, pdfs, pages = _anchors_by_source(cells, assets, historical_assets)
    output = [_audit_route(project, column, candidate, assessed, build.census, replayed, forecasts)
              for project, column, candidate in sorted(cells, key=lambda row: row[:2])]
    return {"schema": SCHEMA, "status": "PASS", "recovery_sha256": sha256(raw).hexdigest(),
            "build_receipt_sha256": build.receipt_sha, "display_package_receipt_sha256": display_sha,
            "pdfs_replayed": pdfs, "pages_decoded": pages,
            "distinct_anchors_replayed": len(replayed), "route_counts": dict(Counter(row["column"] for row in output)),
            "reason_counts": dict(Counter(row["reason"] for row in output)), "text": output}
