"""Decision 16 scientific applicability from exact issuer evidence."""

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, datetime
from hashlib import sha256
import json
import re

from .contracts import ContractViolation, EvidenceAnchor, canonical_json
from .contracts.temporal import evaluate_temporal
from .development import bind_native_quote
from .documents import DocumentCache, DocumentError
from .issuer_publication import current_window_start, file_url, parse_index
from .issuer_status import index_scope_aliases
from .project_attributes import validate_attribute_cell
from .registry import SHA256
from .sources import ContentStore, validate_edition_proofs


SCHEMA = "census-resource-applicability-v1"
EVIDENCE_TYPE = "RESOURCE_APPLICABILITY_DECISION_16"
PURPOSES = ("resource", "oxide", "aggregate")
ROLES = ("FORMAL_OBSERVATION", "FORMAL_DERIVED")
ISSUER_NEGATIVE = "ISSUER_STATES_NO_RESOURCE"
A1_INDEX_NEGATIVE = "VERIFIED_A1_AND_COMPLETE_ISSUER_INDEX"
ROUTES = (ISSUER_NEGATIVE, A1_INDEX_NEGATIVE)
_MRE = r"(?:(?:JORC(?:-compliant)?\s+)?mineral resources?(?: estimates?)?|MRE)"
_UNREVIEWABLE_INDEX_ENTRY = re.compile(r"\b(?:removal from official list|delist(?:ing|ed)?|scheme of arrangement)\b", re.I)
_SCOPED_RESOURCE = re.compile(rf"\b{_MRE}\b|\b(?:maiden|initial|updated)\s+resources?\b", re.I)


def applies_to(definition):
    return (definition["display_group"] in PURPOSES and definition["data_role"] in ROLES
            and definition["applicability_rule"] == "REQUIRE_AFFIRMATIVE_PURPOSE_SPECIFIC_INAPPLICABILITY_EVIDENCE")


def _scope_expression(aliases):
    escaped = "|".join(re.escape(alias) for alias in sorted(aliases, key=lambda name: (-len(name), name)))
    return rf"(?P<scope>{escaped})(?: Project)?"


def explicit_absence_quotes(text, aliases):
    """Find scoped, unqualified statements of non-existence rather than report omissions."""
    if not aliases:
        return
    scope = _scope_expression(aliases)
    subject = rf"(?:the )?{scope}\s+(?:does not (?:currently |presently )?(?:have|host)|has no)\s+(?:a |any )?{_MRE}"
    post = r"(?: has| have)?(?: yet)? been (?:completed|estimated|established|declared)(?: to date)?"
    locative = rf"No\s+{_MRE}(?:{post})?\s+(?:for|at|within)\s+(?:the )?{scope}"
    rendered = " ".join(text.split())
    for expression in (subject, locative):
        boundary = r"(?:^|[.!?]\s+)(?:The Company confirms that )?"
        point_in_time = r"(?: as at (?:the date of this announcement|today))?"
        for match in re.finditer(rf"{boundary}(?P<assertion>{expression}{point_in_time})(?=[.;]|$)", rendered, re.I):
            alias = next(name for name in aliases if name.casefold() == match["scope"].casefold())
            yield alias, match["assertion"]


def _resource_aliases(project):
    aliases = index_scope_aliases(project)
    # A negative about the parent project cannot stand in for a distinct registry scope.
    if " — " in project.name and re.match(r"as at\s", project.name.split(" — ", 1)[1], re.I):
        return ()
    return aliases[:1] if " — " in project.name else aliases


def _verified_publisher_editions(manifest, verified, settings, content):
    beginning, cutoff = current_window_start(settings.research_cutoff), settings.research_cutoff
    for edition in manifest.get("editions", ()):
        if (edition["receipt_sha256"] not in verified or edition.get("kind") != "pdf"
                or not any(proof["kind"] == "PUBLISHER_EDITION_RECORD" for proof in edition["temporal_evidence"])):
            continue
        proofs = validate_edition_proofs(content, edition, settings.timezone)
        temporal = evaluate_temporal(source_sha256=edition["sha256"], cutoff=cutoff.isoformat(),
                                     observation_role="DOCUMENT", acquired_at=edition["acquired_at"],
                                     reacquired_at=edition["reacquired_at"], evidence=proofs)
        if temporal.status != "ELIGIBLE":
            continue
        for proof in proofs:
            if proof.kind == "PUBLISHER_EDITION_RECORD" and beginning <= date.fromisoformat(proof.public_on) <= cutoff:
                record = json.loads(content.read(proof.reference_sha256))
                yield edition, proof, temporal, record


def _issuer_identity(project, record, pdf, source_key):
    if record["kind"] == "ASX_OFFICIAL_INDEX":
        return {"code": record["code"]} if record["code"] == project.listing_code else None
    if record["kind"] != "ASX_DATED_EDITION_PATH" or not project.listing_code or not project.developer:
        return None
    cover = " ".join(pdf.pages[0].split())
    ticker = re.search(rf"\bASX\s*[:–-]\s*{re.escape(project.listing_code)}\b", cover, re.I)
    issuer = re.search(rf"\b{re.escape(project.developer)}\b", cover, re.I)
    if ticker and issuer:
        return {"code": project.listing_code, "issuer": [
            bind_native_quote(pdf, source_key, 1, value.group(), "ISSUER_IDENTITY").to_dict()
            for value in (ticker, issuer)
        ]}
    return None


def _absolute_issuer_absence(project, rows, content, cache):
    aliases = _resource_aliases(project)
    if not aliases:
        return None, {"reason": "EXACT_RESOURCE_SCOPE_ALIAS_UNAVAILABLE"}
    matches, examined, failures = [], set(), set()
    for edition, proof, temporal, record in rows:
        examined.add(edition["sha256"])
        try:
            pdf = cache.pdf(content.read(edition["sha256"]), edition["sha256"])
            issuer = _issuer_identity(project, record, pdf, edition["source_key"])
            if issuer is None:
                failures.add("ISSUER_IDENTITY_UNBOUND")
                continue
            for page, text in enumerate(pdf.pages, 1):
                for scope, quote in explicit_absence_quotes(text, aliases):
                    anchor = bind_native_quote(pdf, edition["source_key"], page, quote, ISSUER_NEGATIVE)
                    matches.append((proof.public_on, edition, temporal, anchor, scope, proof.reference_sha256, issuer))
        except DocumentError as error:
            failures.add(str(error))
    if not matches:
        reason = ("NO_AFFIRMATIVE_PROJECT_STATEMENT_IN_READ_ISSUER_ORIGINALS" if examined
                  else "NO_EXACT_RECENT_PROJECT_ISSUER_ANNOUNCEMENT")
        return None, {"reason": reason, "read_source_sha256": sorted(examined), "read_failures": sorted(failures)}
    public_on, edition, temporal, anchor, scope, reference, issuer = max(
        matches, key=lambda item: (item[0], item[3].anchor_id))
    return _basis(edition, anchor, temporal.to_dict(), scope, ISSUER_NEGATIVE, public_on,
                  publisher_record_sha256=reference, issuer_identity=issuer), {
                      "reason": ISSUER_NEGATIVE, "read_source_sha256": sorted(examined)}


def _index_window(index, settings):
    beginning, cutoff = current_window_start(settings.research_cutoff), settings.research_cutoff
    issuer = parse_index(index["body"], index["code"])
    times = [(datetime.fromisoformat(row["date"]).astimezone(settings.timezone).date(), row) for row in issuer["items"]]
    window = [row for day, row in times if beginning <= day <= cutoff]
    # Rows on both sides prove that neither inclusive boundary day is clipped.
    if not times or max(day for day, _ in times) <= cutoff or min(day for day, _ in times) >= beginning:
        return window, "ISSUER_INDEX_WINDOW_INCOMPLETE"
    if not window or any(not row["documentKey"] or not row.get("headline") or
                         _UNREVIEWABLE_INDEX_ENTRY.search(row["headline"]) for row in window):
        return window, "ISSUER_INDEX_WINDOW_SCOPE_UNRESOLVED"
    return window, None


def _index_review(index, settings, records_by_key, content, cache, aliases):
    window, reason = _index_window(index, settings)
    details = {"url": index["url"], "sha256": index["sha256"], "count_in_window": len(window)}
    if reason:
        return {**details, "reason": reason}
    if not aliases:
        return {**details, "reason": "EXACT_RESOURCE_SCOPE_ALIAS_UNAVAILABLE"}
    missing, unresolved, reviewed = [], [], []
    for row in window:
        key = row["documentKey"]
        edition = records_by_key.get(key)
        if not edition or edition["final_url"] != file_url(key):
            missing.append(key)
            continue
        try:
            pdf = cache.pdf(content.read(edition["sha256"]), edition["sha256"])
        except DocumentError:
            unresolved.append(key)
            continue
        text = " ".join(" ".join(pdf.pages).split())
        if (any(len(page.strip()) < 20 for page in pdf.pages)
                or (_SCOPED_RESOURCE.search(text) and
                    re.search(rf"(?<!\w){_scope_expression(aliases)}(?!\w)", text, re.I))):
            unresolved.append(key)
            continue
        reviewed.append({"document_key": key, "source_sha256": edition["sha256"],
                         "capture_sha256": edition["receipt_sha256"], "locator": "All native PDF pages",
                         "page_count": len(pdf.pages)})
    reason = ("ISSUER_INDEX_ANNOUNCEMENTS_UNAVAILABLE" if missing else "ISSUER_INDEX_SCOPE_OR_MRE_UNRESOLVED"
              if unresolved else A1_INDEX_NEGATIVE)
    return {**details, "reason": reason, "missing_document_keys": missing, "unresolved_document_keys": unresolved,
            "reviewed_announcements": reviewed}


def _basis(edition, anchor, temporal, scope, route, public_on, **evidence):
    return {"applicability": "AFFIRMATIVELY_INAPPLICABLE", "evidence_type": EVIDENCE_TYPE,
            "route": route, "scope": scope, "public_on": public_on, "anchor": anchor.to_dict(),
            "temporal_decision": temporal, "source_url": edition["url"],
            "source_capture_sha256": edition["receipt_sha256"], "display_only": True, **evidence}


def _a1_index_absence(project, stage, indexes, settings, records_by_key, content, cache):
    if not stage or stage["value"] != "A1":
        return None, {"reason": "NO_VALIDATED_A1_ATTRIBUTE"}
    stage = {**stage, "project_id": project.project_id, "column_id": "development_stage_code"}
    validate_attribute_cell(stage)
    saved = json.loads(stage["metadata_evidence"])
    if saved["exploration_mre_selection_id"] is not None:
        return None, {"reason": "A1_ATTRIBUTE_RECORDS_KNOWN_RESOURCE"}
    if not indexes:
        return None, {"reason": "NO_EXACT_OFFICIAL_ISSUER_INDEX"}
    reviews = []
    for index in indexes:
        review = _index_review(index, settings, records_by_key, content, cache, _resource_aliases(project))
        reviews.append(review)
        if review["reason"] == A1_INDEX_NEGATIVE:
            anchor = EvidenceAnchor.from_dict(saved["anchors"][0])
            edition = {"url": stage["source_url"], "receipt_sha256": saved["source_capture_sha256"]}
            return _basis(edition, anchor, saved["temporal_decision"], stage["scope"], A1_INDEX_NEGATIVE,
                          saved["publication_date"], index=review, index_record_sha256=index["record_sha256"],
                          a1_selection_id=stage["selection_id"]), {"reason": review["reason"], "indexes": reviews}
    return None, {"reason": reviews[0]["reason"], "indexes": reviews}


def _issuer_authorities(holder_rows):
    return {row["project_id"]: row["issuer"] for row in holder_rows or ()
            if row["issuer"]["listing_status"] == "LISTED" and row["issuer"].get("exchange") == "ASX"}


def review_applicability(settings, registry, manifest, manifest_sha, source_receipt, assets, attributes, resource_selections,
                         *, holder_rows=None):
    """Replay both authorized evidence routes against all project IDs in the released cohort."""
    if manifest is None or not source_receipt or not assets or not manifest_sha:
        raise ContractViolation("Resource applicability requires a verified release manifest and CAS")
    data = settings.census_applicability_path.read_bytes()
    expected = {"schema": SCHEMA, "decision": 16, "window": "TRAILING_12_CALENDAR_MONTHS_IN_PROFILE_TIMEZONE",
                "purposes": list(PURPOSES), "roles": list(ROLES), "routes": list(ROUTES)}
    if json.loads(data) != expected:
        raise ContractViolation("Unknown Census resource applicability policy")
    policy_sha = sha256(data).hexdigest()
    content, cache = ContentStore(assets), DocumentCache()
    by_project, by_issuer, by_key = defaultdict(list), defaultdict(dict), {}
    verified = set(source_receipt["verified_capture_sha256"])
    for edition, proof, temporal, record in _verified_publisher_editions(manifest, verified, settings, content):
        for project_id in edition["project_ids"]:
            by_project[project_id].append((edition, proof, temporal, record))
        if record["kind"] == "ASX_OFFICIAL_INDEX":
            index, code = record["index"], record["code"]
            by_issuer[code][index["sha256"]] = {**index, "code": code, "record_sha256": proof.reference_sha256}
            by_key[record["document_key"]] = edition
    cells, rows = {}, []
    beginning = current_window_start(settings.research_cutoff).isoformat()
    cutoff = settings.research_cutoff.isoformat()
    authorities = _issuer_authorities(holder_rows)
    for project in registry.projects:
        project_id = project.project_id
        if project_id in (resource_selections or {}):
            reason = "GOVERNED_RESOURCE_EXISTS" if resource_selections[project_id] else "GOVERNED_RESOURCE_CONTEXT_UNRESOLVED"
            rows.append({"project_id": project_id, "status": "RETAINED_RESOURCE", "reason": reason})
            continue
        if authority := authorities.get(project_id):
            project = replace(project, listing_code=authority["ticker"], developer=authority["legal_name"] or project.developer)
        evidence, route_a = _absolute_issuer_absence(project, by_project[project_id], content, cache)
        route_b = {"reason": "ISSUER_AFFIRMATION_ALREADY_VERIFIED"}
        if evidence is None:
            indexes = [row for _, row in sorted(by_issuer[project.listing_code].items())]
            evidence, route_b = _a1_index_absence(project, attributes.get((project_id, "development_stage_code")),
                                                  indexes, settings, by_key, content, cache)
        row = {"project_id": project_id, "status": "NOT_APPLICABLE" if evidence else "UNKNOWN",
               "issuer_assertion": route_a, "a1_issuer_index": route_b}
        if evidence:
            cells[project_id] = {**evidence, "policy_sha256": policy_sha, "source_manifest_sha256": manifest_sha,
                                 "cutoff": cutoff, "window_start": beginning}
            row["evidence"] = cells[project_id]
        rows.append(row)
    return cells, {"schema": SCHEMA, "policy_sha256": policy_sha, "source_manifest_sha256": manifest_sha,
                   "cutoff": cutoff, "timezone": str(settings.timezone), "window_start": beginning, "projects": len(rows),
                   "status_counts": dict(Counter(row["status"] for row in rows)), "rows": rows}


def applicability_cell(evidence):
    anchor, temporal = evidence["anchor"], evidence["temporal_decision"]
    return {
        "value_state": "NOT_APPLICABLE", "evidence_state": "AFFIRMATIVELY_INAPPLICABLE", "reason": evidence["route"],
        "source_key": anchor["source_key"], "source_sha256": anchor["source_sha"], "source_url": evidence["source_url"],
        "anchor_id": anchor["anchor_id"], "locator": anchor["locator"], "physical_page": anchor["page"],
        "scope": evidence["scope"], "rules_sha256": evidence["policy_sha256"],
        "temporal_policy_version": temporal["policy_version"], "temporal_status": temporal["status"],
        "temporal_decision_id": temporal["decision_id"],
        "temporal_evidence_ids": canonical_json(temporal["matching_evidence_ids"]),
        "metadata_evidence": canonical_json(evidence),
    }


def validate_applicability_cell(cell, definition, evidence):
    expected = applicability_cell(evidence)
    if (not applies_to(definition) or evidence["route"] not in ROUTES or cell["value"] or cell["observation_id"]
            or cell["selection_id"] or cell["value_origin"] or evidence["display_only"] is not True
            or not all(cell[key] == value for key, value in expected.items() if key not in {"physical_page", "metadata_evidence"})
            or str(cell["physical_page"]) != str(expected["physical_page"])
            or not all(SHA256.fullmatch(evidence[key]) for key in ("policy_sha256", "source_capture_sha256", "source_manifest_sha256"))
            or evidence["temporal_decision"]["status"] != "ELIGIBLE"
            or evidence["temporal_decision"]["source_sha256"] != evidence["anchor"]["source_sha"]
            or evidence["temporal_decision"]["cutoff"] != evidence["cutoff"]):
        raise ContractViolation("Census applicability evidence does not bind its purpose, anchors or temporal decision")
    if evidence["route"] == ISSUER_NEGATIVE and (
        not SHA256.fullmatch(evidence["publisher_record_sha256"])
        or not evidence["window_start"] <= evidence["public_on"] <= evidence["cutoff"]
        or not tuple(explicit_absence_quotes(evidence["anchor"]["quote"], (evidence["scope"],)))
    ):
        raise ContractViolation("Census applicability lacks a recent affirmative scoped issuer statement")
    if evidence["route"] == A1_INDEX_NEGATIVE and (
        not all(SHA256.fullmatch(evidence[key]) for key in ("a1_selection_id", "index_record_sha256"))
        or evidence["index"]["reason"] != A1_INDEX_NEGATIVE
        or evidence["index"]["count_in_window"] != len(evidence["index"]["reviewed_announcements"])
    ):
        raise ContractViolation("Census applicability lacks validated A1 and complete reviewed issuer index evidence")
