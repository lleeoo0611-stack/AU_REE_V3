"""Versioned legacy deposit vocabulary and source-bound geological classifications."""

from hashlib import sha256
import json
import re

from .attribute_batches import BatchClaim, NativeClaimDeclined, NativeRegion
from .contracts import ContractViolation, canonical_json
from .development import bind_native_quote, reported_calendar_date
from .documents import DocumentError


POLICY_VERSION = "census-deposit-classification-v1"
ADAPTER = "APPROVED_DEPOSIT_CLASSIFICATION"
CLAY_ROLE = "CLAY_HOST_IONIC_NOT_CONFIRMED"
SPECULATIVE_ROLE = "SPECULATIVE_DEPOSIT_STYLE"
DESCRIPTION_ROLE = "SOURCE_REPORTED_DEPOSIT_CONTEXT"
APPROVED_LABELS = {
    "iac": "黏土賦存型（離子吸附未確認）", "hard": "硬岩型礦床", "placer": "砂礦型礦床",
    "CARBONATITE_HOSTED_REO": "碳酸岩寄主型稀土礦床",
    "IONIC_ADSORPTION_CLAY_HOSTED_REE": "離子吸附黏土型稀土礦床",
    "HEAVY_MINERAL_SANDS": "重礦物砂礦床",
}
RULE_SHA256 = {
    "deposit_exact": "db755aec7769f2cae05b8a8818843e9512961a73c21cc30b3bfedb411502729f",
    "deposit_clays": "7f400260af908e923faaa45fc951dbb0f2db6d6b1380df21267087bb2b3c96f8",
    "deposit_speculative": "82d688279e537e37b391ec7cc3792cfd93fb7bfbdf12750694294c4fc991ff13",
    "deposit_rules": "a0aa2e02d818419d93778114580093c1efe859ace41cfe208287b19b99150a93",
}
V2_REF = "2af6f611e51eb4ac9dda73419d1afeba70d1307e"
BASELINE_FUNNEL_SHA = "e42f2466941846a6d5512143199cc543fe59f0b8dc30d339e90b55b310fb4c4d"
V2_BLOBS = {
    "src/au_ree_v2/census.py": "b6c21b9ff644d57724c90646cc677d22e0bcacd97c709db8a6c8b562d94cf97b",
    "src/au_ree_v2/census_policy.py": "e4a5f817411ca1753a4b596c5a38c5507a3d6d1835542d8b5270434b7ead4941",
    "config/summary_rules.json": "1d8d7a4a83657eaf81550886423f997313fcf5fb2139608d7607d4b02d9cf753",
    "config/researcher_rule_decisions.json": "fd0811034a5bfaeb5ea0a4a4a442a0e0dd14b166e343b2134f7227030ace6802",
}
_TENTATIVE = re.compile(r"\b(?:may|might|could|potential|prospective|possible|exploration model|under investigation)\b", re.I)
_CONFIRMED_CLAY = re.compile(r"\b(?:identified|confirmed|discovered)\b.{0,100}\bclay[- ]hosted\s+rare earth", re.I)
_DIRECT_TYPES = {
    "CARBONATITE_HOSTED_REO": re.compile(r"\bconfirmed the discovery of a new niobium-\s*REE mineralised carbonatite system\b", re.I),
    "IONIC_ADSORPTION_CLAY_HOSTED_REE": re.compile(r"\bis an ionic adsorption clay-hosted rare earth deposit\b", re.I),
    "HEAVY_MINERAL_SANDS": re.compile(
        r"\bheavy mineral sands at the [^.]{1,60} deposit are hosted within\b"
        r"|\bheavy mineral sand and rare earth element project\b",
        re.I,
    ),
}
POLICY_SHA = sha256(canonical_json({
    "version": POLICY_VERSION, "v2_ref": V2_REF, "rule_sha256": RULE_SHA256, "v2_blob_sha256": V2_BLOBS,
    "baseline_funnel_sha256": BASELINE_FUNNEL_SHA,
    "native_roles": ["CONFIRMED_DEPOSIT_TYPE", CLAY_ROLE, SPECULATIVE_ROLE], "labels": APPROVED_LABELS,
    "scope_binding": "SAME_PHYSICAL_PAGE_AND_NATIVE_VIEW_WITHIN_CLASSIFICATION_QUOTE",
    "tentative": _TENTATIVE.pattern, "confirmed_clay": _CONFIRMED_CLAY.pattern,
    "declared_types": {term: pattern.pattern for term, pattern in _DIRECT_TYPES.items()},
}).encode()).hexdigest()


def load_deposit_routes(data, manifest_sha):
    spec = json.loads(data)
    if (spec["schema"] != POLICY_VERSION or spec["source_manifest_sha256"] != manifest_sha
            or spec["v2_ref"] != V2_REF or spec["v2_blob_sha256"] != V2_BLOBS
            or spec["baseline_funnel_sha256"] != BASELINE_FUNNEL_SHA):
        raise ContractViolation("Deposit rules require their pinned V2 authority and V3 source cohort")
    rules = spec["v2_parameters"]
    actual = {key: sha256((json.dumps(row, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()).hexdigest()
              for key, row in rules.items()}
    if actual != RULE_SHA256:
        raise ContractViolation("Deposit rules differ from the locked four V2 parameters")
    values = {key: row["value"] for key, row in rules.items()}
    projects = [row["project_id"] for row in spec["cases"]]
    if len(projects) != 27 or len(projects) != len(set(projects)):
        raise ContractViolation("Deposit scope requires unique fixed Project cases")
    cases = [*spec["cases"], *spec.get("supplemental_cases", ())]
    if len({row["case_id"] for row in cases}) != len(cases):
        raise ContractViolation("Supplemental deposit cases repeat a bound case identity")
    return [("DEPOSIT_TYPE", {**row, "adapter": ADAPTER, "legacy_rules": values}) for row in cases]


def legacy_deposit_match(text, project_id, rules, *, host_review=None, selected_ore_sha=None):
    """Replay the original clay/exact/case-specific order for compatibility review."""
    level = None
    if text.casefold() in rules["deposit_clays"]:
        code, method = "iac", "clay"
    elif text in rules["deposit_exact"]:
        code, method = rules["deposit_exact"][text]
    elif host_review and (not host_review["selected_mre_required"]
                          or selected_ore_sha and selected_ore_sha == host_review["source_sha256"]):
        code, method = host_review["code"], "g4"
        if "evidence_level" in host_review:
            level = host_review["evidence_level"]
            if (level not in {"EXPLORATION_MODEL_ONLY", "DRILL_CONFIRMED_HOST"} or not host_review.get("scope")
                    or host_review.get("host_style") != "CLAY_HOSTED_REE" or code != "iac"):
                return None
            method = "clay"
    else:
        return None
    return {"code": code, "rule": rules["deposit_rules"][method],
            "qualifier": "IONIC_NOT_CONFIRMED" if code == "iac" else None,
            "potential_decision_required": project_id in rules["deposit_speculative"] or level == "EXPLORATION_MODEL_ONLY"}


def _anchor(document, key, spec, role):
    if "region" in spec:
        region = NativeRegion(page=spec["page"], **spec["region"])
        return region.anchor(document, key, spec["quote"], role)
    return bind_native_quote(document, key, spec["page"], spec["quote"], role, context=spec.get("context_quote"))


def _within(statement, item):
    if not (item and item.page == statement.page and item.quote in statement.quote):
        return False
    parent, child = (anchor.text_span or {} for anchor in (statement, item))
    view_keys = {"view", "scope", "start_line", "start_column"}
    return (all(parent.get(key) == child.get(key) for key in view_keys)
            and child.get("end_line", 0) <= parent.get("end_line", 0)
            and all(isinstance(span.get(key), int) for span in (parent, child) for key in ("start", "end"))
            and parent["start"] <= child["start"] < child["end"] <= parent["end"])


def _v3_role(binding, claim, match):
    if binding.get("review_reason") or _TENTATIVE.search(claim):
        return None
    explicit = binding.get("explicit_type")
    if explicit in _DIRECT_TYPES and _DIRECT_TYPES[explicit].search(claim):
        return explicit, "CONFIRMED_DEPOSIT_TYPE"
    if match and not match["potential_decision_required"]:
        if match["code"] == "iac" and _CONFIRMED_CLAY.search(claim):
            return "iac", CLAY_ROLE
        if match["code"] in {"hard", "placer"} and explicit == match["code"]:
            return match["code"], "CONFIRMED_DEPOSIT_TYPE"
    return None


def read_deposit_claim(binding, edition, document):
    key = edition["source_key"]
    statement = _anchor(document, key, binding["statement"], "DEPOSIT_METHOD_CLASSIFICATION_QUOTE")
    anchors = [statement]
    if binding.get("scope"):
        scope = _anchor(document, key, binding["scope"], "DEPOSIT_METHOD_PROJECT_SCOPE")
        anchors.append(scope)
    if binding.get("legacy_term"):
        term = _anchor(document, key, binding["legacy_term"], "DEPOSIT_METHOD_LEGACY_WORDING")
        anchors.append(term)
        match = legacy_deposit_match(term.quote, binding["project_id"], binding["legacy_rules"]) if (
            _within(statement, term)
        ) else None
    else:
        match = None
    for context in binding.get("context", ()):
        anchors.append(_anchor(document, key, context, "DEPOSIT_METHOD_ORIGINAL_CONTEXT"))
    role = _v3_role(binding, statement.quote, match)
    if role is None or not binding.get("scope"):
        reason = binding.get("review_reason", "ORIGINAL_WORDING_DOES_NOT_ASSERT_APPROVED_DEPOSIT_TYPE")
        raise NativeClaimDeclined("CANDIDATE", reason, anchors)
    if not _within(statement, scope):
        raise NativeClaimDeclined("EVIDENCE_INSUFFICIENT", "DEPOSIT_SCOPE_NOT_IN_TYPE_QUOTE", anchors)
    published = _anchor(document, key, binding["publication"], "DEPOSIT_METHOD_PUBLICATION_DATE")
    token = binding["publication"]["date_token"]
    if token not in published.quote:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PUBLICATION_DATE_NOT_BOUND_TO_QUOTE")
    term, native_role = role
    return BatchClaim(term, native_role, scope.quote, "NAMED_PROJECT_DEPOSIT", reported_calendar_date(token),
                      None, None, (*anchors, published))


def deposit_claim_matches(assertion, anchors):
    """Validate the purpose-specific anchor chain of a projected D6 attribute."""
    roles = {anchor.role: anchor for anchor in anchors}
    statement = roles.get("DEPOSIT_METHOD_CLASSIFICATION_QUOTE")
    scope = roles.get("DEPOSIT_METHOD_PROJECT_SCOPE")
    publication = roles.get("DEPOSIT_METHOD_PUBLICATION_DATE")
    if (assertion.attribute_kind != "DEPOSIT_TYPE" or not (statement and scope and publication)
            or scope.quote != assertion.scope or not _within(statement, scope)
            or statement.quote != assertion.source_term or _TENTATIVE.search(statement.quote)):
        return False
    if assertion.controlled_term in _DIRECT_TYPES:
        return assertion.role == "CONFIRMED_DEPOSIT_TYPE" and bool(
            _DIRECT_TYPES[assertion.controlled_term].search(statement.quote)
        )
    term = roles.get("DEPOSIT_METHOD_LEGACY_WORDING")
    linked = _within(statement, term)
    if assertion.controlled_term == "iac":
        return linked and assertion.role == CLAY_ROLE and bool(_CONFIRMED_CLAY.search(statement.quote))
    return linked and assertion.role == "CONFIRMED_DEPOSIT_TYPE"


def deposit_description_reviews(census_receipt, editions):
    """Project assessed geological context only into the review pane."""
    receipt = census_receipt.get("attribute_assessments") or {}
    if receipt.get("deposit_classification_policy_sha256") != POLICY_SHA:
        return ()
    records = []
    for row in receipt["cases"]:
        role = row.get("description_role")
        if role not in {SPECULATIVE_ROLE, DESCRIPTION_ROLE}:
            continue
        edition = editions.get(row["capture_sha256"])
        anchor = row["review_evidence"][0]
        if (not edition or row["selection"] is not None or row["formal_deposit_type"] is not False
                or row["project_id"] not in edition["project_ids"]
                or edition["sha256"] != row["source_sha256"] or anchor["source_sha"] != edition["sha256"]
                or anchor["source_key"] != edition["source_key"] or anchor["role"] != "DEPOSIT_METHOD_CLASSIFICATION_QUOTE"
                or edition["temporal_decision"]["status"] != "ELIGIBLE"
                or row["review_temporal_decision_id"] != edition["temporal_decision"]["decision_id"]):
            raise ContractViolation("Deposit description does not match its eligible source evidence")
        temporal = edition["temporal_decision"]
        records.append({
            "project_id": row["project_id"], "data_role": role, "state": "CANDIDATE",
            "label": "原報礦床探勘模型" if role == SPECULATIVE_ROLE else "原報礦床地質敘述",
            "reason": row["reason"], "source_sha256": edition["sha256"],
            "source_capture_sha256": edition["receipt_sha256"], "source_url": edition["url"],
            "publication_date": edition.get("publication_date") or "",
            "locator": anchor["locator"], "quote": anchor["quote"],
            "scope": row.get("review_scope") or "原件報告中的地質敘述",
            "context": {"display_rule": POLICY_VERSION, "policy_sha256": POLICY_SHA,
                        "first_proven_public_date": temporal["earliest_proven_public_date"],
                        "temporal_decision_id": temporal["decision_id"]},
        })
    return tuple(records)
