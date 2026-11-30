"""Classify issuer disclosure gaps from pinned offline evidence and receipts."""

from collections import Counter, defaultdict
import csv
from dataclasses import dataclass, field
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

from .contracts import canonical_json
from .issuer_originals import SCHEMA as ISSUER_PACK_SCHEMA
from .sources import ContentStore, IntegrityError


SCHEMA = "issuer-gap-classification-v1"
_MISSING = "NO_ELIGIBLE_NAMED_ORIGINAL"
_NAME_ONLY = "NAME_OR_TENEMENT_MENTION_ONLY"
_EXACT_SCOPE = "EXACT_ISSUER_INDEX_PROJECT_SCOPE"
_ACCESS_DENIAL = {"HTTP_403", "HTTP_429", "AUTH_REQUIRED", "CAPTCHA_REQUIRED", "CONSENT_REQUIRED"}
_LIFECYCLE_UNKNOWN = "NO_GOVERNED_LIFECYCLE_EVIDENCE"
_INDEX_FIELDS = ("url", "sha256", "status", "http_status", "coverage", "observed_first", "observed_last",
                 "requested_calendar_year", "row_count")
_SOURCE_FIELDS = ("url", "sha256", "status", "http_status", "final_url", "public_on", "request_status")


@dataclass
class _Archive:
    stores: tuple[ContentStore, ...]
    checked: dict = field(default_factory=dict)

    def read(self, digest):
        result = "UNAVAILABLE"
        for store in self.stores:
            try:
                payload = store.read(digest)
            except FileNotFoundError:
                continue
            except (IntegrityError, OSError):
                result = "READ_FAILED"
                continue
            self.checked[digest] = "SHA256_VERIFIED"
            return payload
        self.checked[digest] = result
        return None

    def verify(self, digest):
        if not digest:
            return "NO_ARCHIVED_BODY"
        if digest not in self.checked:
            self.read(digest)
        return self.checked[digest]


def _read_pinned(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise IntegrityError(f"Frozen issuer gap input SHA-256 mismatch: {path.name}")
    return json.loads(raw)


def _project_rows(rows):
    keyed = {row["project_id"]: row for row in rows}
    if len(keyed) != len(rows):
        raise IntegrityError("Issuer gap inputs repeat a Project ID")
    return keyed


def _check_baseline(pack, applicability, manifest, release_id):
    if (pack.get("schema") != ISSUER_PACK_SCHEMA or pack.get("status") != "PASS"
            or applicability.get("candidate_research_release_id") != release_id
            or applicability.get("source_manifest_sha256") != manifest.get("source_manifest_hash")
            or applicability.get("candidate_census_receipt_sha256") != manifest["output_hashes"]["census/census_receipt.json"]
            or (pack["research_cutoff"], pack["timezone"], pack["window_start"])
            != (manifest["cutoff"], manifest["timezone"], applicability["window_start"])
            or (applicability["cutoff"], applicability["timezone"]) != (manifest["cutoff"], manifest["timezone"])):
        raise IntegrityError("Issuer, applicability and Census receipts use different frozen inputs")
    projects, decisions = _project_rows(pack["projects"]), _project_rows(applicability["rows"])
    missing = [key for key, value in sorted(projects.items()) if value["status"] == _MISSING]
    status_counts = Counter(row["status"] for row in projects.values())
    if (projects.keys() != decisions.keys() or len(projects) != pack["counts"]["projects"]
            or status_counts != pack["counts"]["project_states"]):
        raise IntegrityError("Issuer gap inputs do not preserve the fixed project cohort")
    return projects, decisions, missing


def _citation(entry, fields, archive):
    return {**{key: entry[key] for key in fields if key in entry},
            "archive_status": archive.verify(entry.get("sha256"))}


def _source_citation(row, requests, archive):
    request = requests.get(row["url"], {})
    return _citation({**request, **row, "request_status": request.get("status", "NO_REQUEST_RECEIPT")},
                     _SOURCE_FIELDS, archive)


def _case_citations(project, documents, requests, archive):
    indexes = [_citation(row, _INDEX_FIELDS, archive) for row in project["indexes"]]
    attempts = [_source_citation(row, requests, archive) for row in documents]
    originals = [
        {**_source_citation(row, requests, archive),
         "issuer_lead": row.get("issuer"), "witness": row["witness"]}
        for row in project["baseline_originals"] + project["additional_originals"]
    ]
    return indexes, attempts, originals


def _governed_cell_evidence(archive, manifest):
    digest = manifest["output_hashes"]["census/cell_status.csv"]
    payload = archive.read(digest)
    if payload is None:
        return {}
    by_project = defaultdict(dict)
    for row in csv.DictReader(StringIO(payload.decode("utf-8"), newline="")):
        if (row["column_id"] in {"asx_code", "developer"} and row["value_state"] == "PRESENT"
                and row["evidence_state"] == "VALIDATED_DESCRIPTIVE" and row["temporal_status"] == "ELIGIBLE"):
            proof = json.loads(row["metadata_evidence"])
            by_project[row["project_id"]][row["column_id"]] = (row, proof)
    return by_project


def _entity_citations(governed, archive):
    ticker, issuer_name, holder = "", "", ""
    evidence = []
    for column, (row, proof) in sorted(governed.items()):
        digest = row["source_sha256"]
        if archive.verify(digest) != "SHA256_VERIFIED":
            continue
        index = proof.get("issuer_index_evidence", {})
        names = [a["quote"] for a in proof["anchors"] if a["role"] == "CURRENT_ISSUER_NAME"]
        if column == "asx_code":
            ticker = row["value"]
            issuer_name = index.get("issuer", names[0] if names else "")
        elif any(a["role"] == "ISSUER_PROJECT_TENEMENT_INTEREST" for a in proof["anchors"]):
            holder = row["value"]
        evidence.append({
            "column_id": column, "sha256": digest, "url": row["source_url"], "page": int(row["physical_page"]),
            "locator": row["locator"], "quote": proof["assertion"]["source_term"],
            "scope": row["scope"], "issuer_index_evidence": index,
        })
    return issuer_name, ticker, holder, evidence


def _coverage(indexes):
    return "COVERAGE_NOT_ATTESTED_FOR_ABSENCE" if indexes else "NO_INDEX_RECORD"


def _primary_gap(project, attempts, originals):
    bindings = {row["witness"]["binding"] for row in originals if row["archive_status"] == "SHA256_VERIFIED"}
    if _EXACT_SCOPE in bindings:
        return "NAMED_ORIGINAL_ISSUER_OR_PUBLICATION_UNPROVEN"
    if _NAME_ONLY in bindings:
        return "SOURCE_SCOPE_NOT_ATTESTED"
    if project["reason"] == "NO_RETRIEVABLE_ORIGINAL_LOCATOR_IN_REVIEWED_INDEXES":
        return "NO_RETRIEVABLE_ORIGINAL_LOCATOR"
    statuses = {row["status"] for row in attempts}
    if statuses and statuses <= _ACCESS_DENIAL:
        return "SOURCE_ACCESS_RESTRICTED"
    if statuses == {"HTTP_503"}:
        return "SOURCE_SERVICE_UNAVAILABLE"
    if statuses == {"HTTP_400"}:
        return "SOURCE_REQUEST_ERROR"
    if statuses and statuses <= {"DISCLOSED_ISSUER_UNBOUND", "PROJECT_ROLE_OR_SCOPE_REVIEW_NEEDED"}:
        return "ISSUER_LINK_OR_SOURCE_SCOPE_UNPROVEN"
    if any(row["archive_status"] == "SHA256_VERIFIED" for row in attempts):
        return "NO_SCOPED_WITNESS_IN_REVIEWED_ORIGINALS"
    return "INSUFFICIENT_OFFLINE_EVIDENCE"


_NEXT = {
    "NAMED_ORIGINAL_ISSUER_OR_PUBLICATION_UNPROVEN": "VERIFY_SAME_EDITION_ISSUER_LINK_AND_PUBLICATION",
    "SOURCE_SCOPE_NOT_ATTESTED": "LOCATE_SCOPED_PROJECT_OR_TENEMENT_WITNESS",
    "NO_RETRIEVABLE_ORIGINAL_LOCATOR": "FIND_REPLAYABLE_OFFICIAL_INDEX_OR_ORIGINAL_LOCATOR",
    "SOURCE_ACCESS_RESTRICTED": "CHECK_ALTERNATE_PUBLIC_OR_ARCHIVED_ROUTE",
    "SOURCE_SERVICE_UNAVAILABLE": "CHECK_SERVICE_OR_ARCHIVED_ALTERNATE",
    "SOURCE_REQUEST_ERROR": "REVIEW_ARCHIVED_REQUEST_AND_LOCATOR",
    "ISSUER_LINK_OR_SOURCE_SCOPE_UNPROVEN": "VERIFY_ISSUER_PROJECT_RELATIONSHIP",
    "NO_SCOPED_WITNESS_IN_REVIEWED_ORIGINALS": "VERIFY_INDEX_COVERAGE_AND_SCOPED_ORIGINALS",
    "INSUFFICIENT_OFFLINE_EVIDENCE": "ESTABLISH_MISSING_INPUTS",
}


def _decision16(row, archive):
    issuer = row.get("issuer_assertion", {})
    index = row.get("a1_issuer_index", {})
    status = row["status"]
    needed = {
        "NO_VALIDATED_A1_ATTRIBUTE": "VERIFY_DATED_SCOPED_A1_AND_PURPOSE_COMPLETE_INDEX",
        "NO_EXACT_OFFICIAL_ISSUER_INDEX": "VERIFY_EXACT_OFFICIAL_INDEX_AND_COMPLETE_WINDOW",
        "ISSUER_INDEX_WINDOW_INCOMPLETE": "VERIFY_COMPLETE_OFFICIAL_INDEX_WINDOW",
    }.get(index.get("reason"), "VERIFY_EXISTING_APPLICABILITY_ROUTE")
    return {
        "decision16_status_from_baseline": status,
        "decision16_affirmative_issuer_reason": issuer.get("reason", row.get("reason", "")),
        "decision16_a1_index_reason": index.get("reason", row.get("reason", "")),
        "decision16_evidence_checked": {
            "assertion_read_originals": {digest: archive.verify(digest) for digest in issuer.get("read_source_sha256", [])},
            "assertion_read_failures": issuer.get("read_failures", []),
            "official_indexes": [_citation(record, _INDEX_FIELDS + ("reason", "count_in_window"), archive)
                                 for record in index.get("indexes", [])],
        },
        "decision16_next_evidence": f"DATED_SCOPED_ISSUER_NO_MRE_STATEMENT_OR_{needed}" if status == "UNKNOWN" else "",
    }


def _scope_and_time_gaps(originals):
    bindings = {row["witness"]["binding"] for row in originals}
    scope = ("EXACT_SCOPE_WITNESS_RECORDED" if _EXACT_SCOPE in bindings else
             "MENTION_WITHOUT_EXACT_SCOPE" if _NAME_ONLY in bindings else "NO_SCOPED_WITNESS_RECORDED")
    timing = ("PUBLICATION_DATE_RECORDED_FOR_SCOPE_UNATTESTED_EDITION" if any(
        row.get("public_on") for row in originals
    ) else "NO_SCOPED_RECENT_PUBLICATION_ATTESTED")
    return scope, timing


def _classify_project(project, documents, requests, decision16, governed, archive):
    indexes, attempts, originals = _case_citations(project, documents, requests, archive)
    issuer, ticker, holder, entity = _entity_citations(governed, archive)
    scope_gap, time_gap = _scope_and_time_gaps(originals)
    coverage = _coverage(indexes)
    acquisition = dict(Counter(row["request_status"] for row in attempts))
    http_errors = sorted({row["http_status"] for row in indexes + attempts if (row.get("http_status") or 0) >= 400})
    primary = _primary_gap(project, attempts, originals)
    reasons = {coverage, scope_gap, time_gap, *(f"HTTP_{status}" for status in http_errors)}
    return {
        "project_id": project["project_id"], "project_name": project["project_name"],
        "verified_issuer": issuer, "verified_holder": holder, "verified_asx_code": ticker,
        "listing_status": "ASX_LISTED_VERIFIED" if ticker else "NO_GOVERNED_LISTING_STATUS",
        "issuer_code_lead": project["issuer_code"] or "",
        "issuer_name_leads": sorted({row["issuer"] for row in project["indexes"] if row.get("issuer")}),
        "index_coverage": coverage, "index_records": len(indexes),
        "acquisition_results": acquisition, "document_locations_reviewed": len(attempts),
        "document_review_results": dict(Counter(row["status"] for row in attempts)),
        "named_original_status": project["status"], "scope_gap": scope_gap, "time_gap": time_gap,
        "lifecycle_status": _LIFECYCLE_UNKNOWN, "lifecycle_evidence": [],
        "baseline_reason": project["reason"], "primary_gap": primary, "secondary_gaps": sorted(reasons - {primary}),
        "next_evidence_action": _NEXT[primary], "evidence_summary": {
            "index_records": len(indexes), "document_locations_reviewed": len(attempts),
            "scoped_original_candidates": len(originals), "http_errors": http_errors,
        },
        "index_evidence": indexes, "document_attempt_evidence": attempts, "original_evidence": originals,
        "issuer_holder_evidence": entity, **_decision16(decision16, archive),
    }


def _csv_bytes(rows):
    if not rows:
        return b""
    with StringIO(newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: canonical_json(value) if isinstance(value, (list, dict)) else value
                          for key, value in row.items()} for row in rows)
        return stream.getvalue().encode("utf-8")


def classify_issuer_gaps(issuer_pack: Path, applicability_receipt: Path, release_manifest: Path, out: Path, *,
                         pack_sha256: str, applicability_sha256: str, release_id: str,
                         stores: tuple[Path, ...]) -> dict:
    """Produce one documentary gap row per missing project using archived files only."""
    pack = _read_pinned(issuer_pack, pack_sha256)
    decisions = _read_pinned(applicability_receipt, applicability_sha256)
    manifest = _read_pinned(release_manifest, release_id)
    projects, decision_rows, missing = _check_baseline(pack, decisions, manifest, release_id)
    archive = _Archive(tuple(ContentStore(path) for path in stores))
    governed = _governed_cell_evidence(archive, manifest)
    documents = defaultdict(list)
    for row in pack["documents"]:
        for project_id in row["searched_projects"]:
            documents[project_id].append(row)
    window = {"window_start": pack["window_start"], "window_end": pack["research_cutoff"], "timezone": pack["timezone"]}
    rows = [
        {**window, **_classify_project(projects[key], documents[key], pack["requests"], decision_rows[key],
                                      governed.get(key, {}), archive)}
        for key in missing
    ]
    data = _csv_bytes(rows)
    coverage = Counter(row["index_coverage"] for row in rows)
    receipt = {
        "schema": SCHEMA, "status": "PASS", "baseline_release_id": release_id,
        "issuer_pack_sha256": pack_sha256, "applicability_receipt_sha256": applicability_sha256,
        "census_cell_evidence_sha256": manifest["output_hashes"]["census/cell_status.csv"],
        "census_cell_evidence_readback": archive.verify(manifest["output_hashes"]["census/cell_status.csv"]),
        "source_manifest_sha256": manifest["source_manifest_hash"], **window,
        "classification_sha256": sha256(data).hexdigest(), "scope_projects": len(projects),
        "classified_projects": len(rows), "verified_issuer_projects": sum(bool(row["verified_issuer"]) for row in rows),
        "verified_holder_projects": sum(bool(row["verified_holder"]) for row in rows),
        "new_research_acquisitions": 0, "baseline_reason_counts": dict(Counter(row["baseline_reason"] for row in rows)),
        "primary_gap_counts": dict(Counter(row["primary_gap"] for row in rows)),
        "index_coverage_counts": dict(coverage), "index_records": sum(row["index_records"] for row in rows),
        "decision16_baseline_status_counts": dict(Counter(row["decision16_status_from_baseline"] for row in rows)),
        "decision16_a1_index_reason_counts": dict(Counter(row["decision16_a1_index_reason"] for row in rows)),
        "archive_readback_counts": dict(Counter(archive.checked.values())),
        "archive_unverified_sha256": {digest: status for digest, status in archive.checked.items()
                                      if status != "SHA256_VERIFIED"},
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "issuer_gap_classification_v1.csv").write_bytes(data)
    (out / "issuer_gap_classification_receipt_v1.json").write_text(canonical_json(receipt) + "\n", encoding="utf-8")
    return receipt


def _purpose_gap_class(baseline, holder):
    """Use a closed category only where the retained sources establish its predicate."""
    listing = holder["issuer"]["listing_status"]
    lifecycle = baseline["lifecycle_status"]
    primary = baseline["primary_gap"]
    if lifecycle in {"SOLD", "MERGED", "CEASED"} and json.loads(baseline["lifecycle_evidence"]):
        return "F", "VERIFIED_PROJECT_LIFECYCLE", "VERIFY_SUCCESSOR_OR_TERMINAL_PROJECT_STATUS"
    if listing in {"UNLISTED_PRIVATE", "UNLISTED_GOVERNMENT"}:
        return "A", "VERIFIED_NON_LISTED_PROJECT_ENTITY", "REVIEW_RELEVANT_PUBLIC_NON_EXCHANGE_DISCLOSURES"
    if primary == "SOURCE_ACCESS_RESTRICTED":
        return "D", primary, "CHECK_ALTERNATE_PUBLIC_OR_ARCHIVED_ROUTE"
    if baseline["scope_gap"] == "DIFFERENT_PROJECT_SCOPE_ATTESTED":
        return "E", "DIFFERENT_PROJECT_SCOPE_ATTESTED", "REVIEW_EXACT_PROJECT_OR_TENEMENT_SOURCES"
    if baseline["index_coverage"] == "COMPLETE_WINDOW_ALL_RELEVANT_ORIGINALS_VERIFIED":
        return "B", "COMPLETE_INDEX_NO_SCOPED_MENTION", "REVIEW_EVIDENCE_BASIS_FOR_ANY_ABSENCE_CLAIM"
    if baseline["index_coverage"] in {"NO_INDEX_RECORD", "COVERAGE_NOT_ATTESTED_FOR_ABSENCE"}:
        return "C", baseline["index_coverage"], "CLOSE_NATIVE_ISSUER_INDEX_COVERAGE"
    return "UNCLASSIFIED", "INSUFFICIENT_EVIDENCE_FOR_A_TO_F", baseline["next_evidence_action"]


def reclassify_issuer_gaps(archived_csv, holders_receipt, out, *, expected_sha256, expected_count):
    """Reclassify the fixed missing-source cohort by verified holder/issuer coverage and scope."""
    payload = archived_csv.read_bytes()
    if sha256(payload).hexdigest() != expected_sha256:
        raise IntegrityError("Issuer gap reclassification requires the fixed previous CSV SHA-256")
    baselines = list(csv.DictReader(StringIO(payload.decode("utf-8"), newline="")))
    holders = _project_rows(holders_receipt["rows"])
    source_keys = {row["project_id"] for row in baselines}
    if len(source_keys) != len(baselines) or len(baselines) != expected_count or not source_keys <= holders.keys():
        raise IntegrityError("Issuer gap reclassification differs from the fixed missing-source Project cohort")
    rows = []
    for baseline in baselines:
        holder = holders[baseline["project_id"]]
        category, reason, action = _purpose_gap_class(baseline, holder)
        rows.append({
            "project_id": baseline["project_id"], "project_name": baseline["project_name"],
            "primary_class": category, "reason": reason, "next_action": action,
            "governed_listing_status": holder["issuer"]["listing_status"], "issuer": holder["issuer"],
            "r79_primary_gap": baseline["primary_gap"], "r79_index_coverage": baseline["index_coverage"],
            "r79_index_evidence": json.loads(baseline["index_evidence"]),
            "r79_scope_gap": baseline["scope_gap"], "r79_lifecycle_status": baseline["lifecycle_status"],
            "r79_evidence_summary": json.loads(baseline["evidence_summary"]),
        })
    data = _csv_bytes(rows)
    out.write_bytes(data)
    observed = Counter(row["primary_class"] for row in rows)
    return {"schema": "issuer-gap-classification-v2", "projects": len(rows), "prior_csv_sha256": expected_sha256,
            "holder_bindings_sha256": holders_receipt["bindings_sha256"], "output_sha256": sha256(data).hexdigest(),
            "class_counts": {key: observed.get(key, 0) for key in (*"ABCDEF", "UNCLASSIFIED")},
            "retained_prior_primary_gap_counts": dict(Counter(row["r79_primary_gap"] for row in rows))}


_ROLLING_SCHEMA = "issuer-gap-classification-v3"
_UNCOVERED_NATIVE_INDEX = "OFFICIAL_INDEX_REQUEST_LIMIT_EXCLUDES_REQUIRED_PERIOD"


def _rolling_issuer_indexes(journal, project_ids, cutoff, timezone, archive):
    """Reopen exact successfully captured indexes and retain documented access restrictions."""
    from .issuer_publication import archive_index_url, index_url, parse_archive_index, parse_index
    from .sources import validate_capture_proof

    by_project = defaultdict(list)
    for item in journal:
        code = item.get("issuer_code")
        targets = project_ids.intersection(item.get("project_ids", ()))
        if not code or not targets or "INDEX" not in item["label"] and "ARCHIVE" not in item["label"]:
            continue
        year = item.get("year")
        expected_url = archive_index_url(code, year) if year else index_url(code)
        if item["url"] != expected_url:
            continue
        reviewed = _rolling_index_evidence(item, year, code, cutoff, timezone, archive,
                                          validate_capture_proof, parse_archive_index, parse_index)
        for key in targets:
            by_project[key].append(reviewed)
    return by_project


def _rolling_index_evidence(item, year, code, cutoff, timezone, archive, authenticate, parse_archive, parse_live):
    from datetime import datetime

    evidence = {key: item[key] for key in ("status", "http_status", "url", "completed_at", "label", "issuer_code")
                if key in item}
    evidence.update(year=year, source_sha256=item.get("sha256"), capture_sha256=item.get("receipt_sha256"))
    if item["status"] in _ACCESS_DENIAL and item.get("http_status") in {200, 401, 403, 429}:
        return {**evidence, "access_restricted": True}
    if item["status"] != "PUBLIC_CAPTURED":
        return evidence
    body = archive.read(item["sha256"])
    if body is None:
        return {**evidence, "verification": "NATIVE_INDEX_ORIGINAL_UNAVAILABLE"}
    for store in archive.stores:
        try:
            proof = authenticate(store, item["receipt_sha256"], item["sha256"], timezone)
            capture = json.loads(store.read(item["receipt_sha256"]))
            if (proof.public_on > cutoff or capture["requested_url"] != item["url"]
                    or capture["final_url"] != item["url"]):
                raise IntegrityError("Archive index capture is for another study or endpoint")
            if year:
                items = parse_archive(body, code, year)
                return {**evidence, "verification": "EXACT_OFFICIAL_ARCHIVE_YEAR",
                        "rows": len(items), "observed_days": sorted({record["archive_day"] for record in items})}
            index = parse_live(body, code)
            days = sorted({datetime.fromisoformat(row["date"]).astimezone(timezone).date().isoformat()
                           for row in index["items"]})
            return {**evidence, "verification": "EXACT_OFFICIAL_INDEX", "rows": len(index["items"]),
                    "observed_days": days, "requested_record_limit": 200, "issuer_name": index["displayName"]}
        except (OSError, ValueError, KeyError):
            continue
    return {**evidence, "verification": "INDEX_EDITION_COVERAGE_NOT_ATTESTED"}


def _verified_rolling_gap(project, holder, history, current_indexes, window_start, cutoff):
    """Assign a primary class at the first defensible review predicate."""
    issuer = holder["issuer"]
    publication = issuer.get("verified_announcement")
    if publication and window_start <= publication["public_on"] <= cutoff:
        return "RESOLVED", "HIGH", "VERIFIED_SCOPED_ISSUER_ANNOUNCEMENT", "REUSE_EXACT_EDITION", publication
    lifecycle = holder.get("verified_lifecycle")
    if lifecycle and lifecycle["status"] in {"SOLD", "MERGED", "CEASED"}:
        return "F", "HIGH", "VERIFIED_PROJECT_LIFECYCLE", "VERIFY_SUCCESSOR_OR_TERMINAL_STATUS", lifecycle
    if issuer["listing_status"] in {"UNLISTED_PRIVATE", "UNLISTED_GOVERNMENT"} and issuer["evidence"]:
        return "A", "HIGH", "VERIFIED_NON_LISTED_PROJECT_ENTITY", "REVIEW_RELEVANT_NON_EXCHANGE_DISCLOSURES", issuer
    for witness in current_indexes:
        if witness.get("access_restricted"):
            return "D", "HIGH", "EXACT_ISSUER_INDEX_ACCESS_RESTRICTED", "CHECK_ALTERNATE_PUBLIC_ROUTE", witness
    if gap := _native_index_coverage_gap(current_indexes, window_start, cutoff):
        return "C", "HIGH", _UNCOVERED_NATIVE_INDEX, "BACKFILL_UNCOVERED_NATIVE_INDEX_YEARS", gap
    if mismatch := _recorded_scope_mismatch(history, window_start, cutoff):
        return "E", "LOW", "NATIVE_MENTION_REQUIRES_EXACT_PROJECT_SCOPE", "BIND_LOCATION_FROM_EXACT_ISSUER_ORIGINAL", mismatch
    if witness := _reviewed_no_mention_subset(history, window_start, cutoff):
        return "B", "LOW", "SOME_VERIFIED_ORIGINALS_HAVE_NO_SCOPED_WITNESS", "COMPLETE_INDEX_AND_DOCUMENT_READBACK", witness
    return ("UNRESOLVED", "LOW", "NO_DEFENSIBLE_A_TO_F_PREDICATE",
            "VERIFY_CUTOFF_ISSUER_BINDING_AND_INDEX_COVERAGE",
            {"previous_reason": project["r79_primary_gap"], "listing_reason": issuer["reason"]})


def _native_index_coverage_gap(indexes, window_start, cutoff):
    verified_years = {item["year"] for item in indexes if item.get("verification") == "EXACT_OFFICIAL_ARCHIVE_YEAR"}
    for record in sorted(indexes, key=lambda entry: entry["url"]):
        daily = record.get("observed_days", ())
        if (record.get("verification") != "EXACT_OFFICIAL_INDEX" or not daily
                or record.get("rows") != record.get("requested_record_limit")
                or not window_start < daily[0] <= cutoff):
            continue
        first_year, observed_year = int(window_start[:4]), int(daily[0][:4])
        missing = [year for year in range(first_year, observed_year + 1) if year not in verified_years]
        if missing:
            return {**record, "uncovered_years": missing, "observed_first_day": daily[0],
                    "required_window_start": window_start}
    return None


def _reviewed_no_mention_subset(history, start, cutoff):
    if history.get("primary_gap") != "NO_SCOPED_WITNESS_IN_REVIEWED_ORIGINALS":
        return None
    for source in json.loads(history.get("document_attempt_evidence", "[]")):
        public_on = source.get("public_on")
        if public_on and start <= public_on <= cutoff and source.get("archive_status") == "SHA256_VERIFIED":
            return {"checked_original": source, "coverage_limit": "EXAMINED_SOURCE_SUBSET_ONLY"}
    return None


def _recorded_scope_mismatch(history, start, cutoff):
    for source in json.loads(history.get("original_evidence", "[]")):
        public_on = source.get("public_on")
        if (public_on and start <= public_on <= cutoff and source.get("archive_status") == "SHA256_VERIFIED"
                and source.get("witness", {}).get("binding") == _NAME_ONLY):
            return {"checked_original": source, "coverage_limit": "MENTION_SCOPE_NOT_ESTABLISHED"}
    return None


def _fixed_gap_rows(path, digest):
    binary = path.read_bytes()
    if sha256(binary).hexdigest() != digest:
        raise IntegrityError("Issuer gap classification requires a fixed historical CSV")
    return _project_rows(list(csv.DictReader(StringIO(binary.decode("utf-8"), newline=""))))


def reclassify_rolling_issuer_gaps(previous, historical, holders, journal, out, *, previous_sha256,
                                   historical_sha256, journal_sha256, cutoff, window_start, near_window_start,
                                   timezone, stores, expected_count):
    """Reclassify the fixed 67-case deficit using pinned evidence from the acquisition window."""
    prior = _fixed_gap_rows(previous, previous_sha256)
    history = _fixed_gap_rows(historical, historical_sha256)
    held = _project_rows(holders["rows"])
    if (len(prior) != expected_count or not prior.keys() <= held.keys() or prior.keys() != history.keys()
            or holders["cutoff"] != cutoff or not window_start <= near_window_start <= cutoff):
        raise IntegrityError("Rolling gap classification changed the fixed study cohort or window")
    raw_journal = journal.read_bytes()
    if sha256(raw_journal).hexdigest() != journal_sha256:
        raise IntegrityError("Rolling issuer-source acquisition journal differs from the freeze receipt")
    requests = [json.loads(line) for line in raw_journal.splitlines() if line.strip()]
    indexes = _rolling_issuer_indexes(requests, set(prior), cutoff, timezone,
                                      _Archive(tuple(ContentStore(path) for path in stores)))
    rows, window_recoveries = [], []
    for key, project in sorted(prior.items()):
        category, confidence, reason, action, basis = _verified_rolling_gap(
            project, held[key], history[key], indexes[key], window_start, cutoff,
        )
        expanded_window = category == "RESOLVED" and basis["public_on"] < near_window_start
        if expanded_window:
            window_recoveries.append(key)
        rows.append({"project_id": key, "project_name": project["project_name"], "cutoff": cutoff,
                     "issuer_window_start": window_start, "primary_class": category, "class_confidence": confidence,
                     "reason": reason, "next_action": action, "basis": basis, "expanded_window_recovery": expanded_window,
                     "governed_listing_status": held[key]["issuer"]["listing_status"], "reviewed_current_indexes": indexes[key],
                     "r80_primary_class": project["primary_class"], "r79_primary_gap": project["r79_primary_gap"]})
    data = _csv_bytes(rows)
    out.write_bytes(data)
    observed = Counter(row["primary_class"] for row in rows)
    return {"schema": _ROLLING_SCHEMA, "projects": len(rows), "cutoff": cutoff, "issuer_window_start": window_start,
            "near_window_start": near_window_start, "class_counts": {
                key: observed.get(key, 0) for key in (*"ABCDEF", "RESOLVED", "UNRESOLVED")
            }, "expanded_window_recoveries": window_recoveries,
            "class_confidence_counts": dict(Counter(row["class_confidence"] for row in rows)),
            "inputs_sha256": {"prior": previous_sha256, "prior_evidence": historical_sha256, "journal": journal_sha256,
                              "holder_bindings": holders["bindings_sha256"]},
            "output_sha256": sha256(data).hexdigest()}
