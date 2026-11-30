"""Acquire and replay source evidence for cutoff-current Census attributes."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path

from au_ree_v3.contracts import canonical_json
from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.documents import DocumentCache, DocumentError
from au_ree_v3.issuer_publication import PUBLICATION_SCHEMA, file_url, index_url, parse_index, select_latest, verify_publisher_edition
from au_ree_v3.issuer_status import (
    FIELDS, INDEX_FIELDS, INDEX_POLICY_SHA, INDEX_SCOPE_SCHEMA, POLICY_SHA, SCHEMA,
    TENEMENT_SCOPE_SCHEMA, current_claims,
)
from au_ree_v3.migration.project_registry import ASSETS, read_archived_registry_inputs
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.sources import ContentStore, HttpResult, _capture, _write_manifest, fetch_public, validate_edition_proofs


_REASONS = {
    "PRIVATE_LISTING_STATUS_NOT_ATTESTED_AT_CUTOFF", "HISTORICAL_PRIVATE_STATUS_NEEDS_CUTOFF_EVIDENCE",
    "CORPORATE_FORM_DOES_NOT_ESTABLISH_CURRENT_PRIVATE_LISTING_STATUS", "HISTORICAL_TICKER_NEEDS_CUTOFF_LISTING_EVIDENCE",
    "QUOTE_DOES_NOT_BIND_EXCHANGE_TICKER_TO_PROJECT_ISSUER", "CURRENT_OPERATOR_OR_DEVELOPER_ROLE_NOT_ATTESTED",
    "HISTORICAL_OPERATOR_NEEDS_CURRENT_SCOPE_AND_DATE", "OWNERSHIP_REFERENCE_DOES_NOT_ESTABLISH_CURRENT_DEVELOPER",
}
_EVIDENCE_MISSING = "PUBLIC_EVIDENCE_MISSING"
_KINDS = {column: kind for kind, (column, _) in FIELDS.items()}


def _store_json(path, value):
    path.write_text(canonical_json(value) + "\n", encoding="utf-8")


def _targets(receipt):
    targets, historical = defaultdict(dict), defaultdict(set)
    for cell in receipt["cells"]:
        project, column, reason = cell["project_id"], cell["column_id"], cell["after"]["formal"]["reason"]
        if column in _KINDS and reason in _REASONS | {_EVIDENCE_MISSING}:
            targets[project][_KINDS[column]] = reason
        if reason == _EVIDENCE_MISSING:
            for source in cell["routes"]:
                historical[source["source_sha256"]].add((project, column))
    if len(receipt["cells"]) != 475 or sum(map(len, historical.values())) != 19:
        raise ValueError("Issuer review requires the frozen Census key cohort and 19 publication targets")
    return targets, historical


def _response(folder, tag, url, max_bytes):
    path = folder / f"{tag}.json"
    cache = ContentStore(folder / "cas")
    if path.is_file():
        receipt = json.loads(path.read_bytes())
        payload = cache.read(receipt["sha256"]) if receipt.get("sha256") else None
        result = HttpResult(**{key: val for key, val in receipt.items() if key in HttpResult.__dataclass_fields__}, payload=payload)
        return result, receipt
    result = fetch_public(url, "GET", 25, max_bytes)
    receipt = {key: val for key, val in asdict(result).items() if key != "payload"}
    receipt["requested_url"] = url
    if result.payload is not None:
        receipt.update(sha256=cache.put(result.payload), bytes=len(result.payload))
    _store_json(path, receipt)
    return result, receipt


def _capture_with_publication(url, response, project_ids, issuer, edition_record, profile, cas, prior, by_sha, expected=()):
    key = "publisher-" + sha256(url.encode()).hexdigest()[:24]
    seed = {"source_key": key, "source_keys": [key], "project_ids": sorted(project_ids),
            "references": ["APPROVED_CENSUS_ISSUER_CURRENT_METHOD"], "publisher": issuer, "url": url,
            "kind": "pdf", "historical_sha256": list(expected)}
    event, edition = _capture(seed, response, cas, profile, prior, by_sha)
    if not edition:
        return event, None
    if edition["same_url_predecessor_sha256"]:
        return {**event, "publication_review_reason": "SAME_URL_DIFFERENT_SOURCE_EDITION"}, None
    record = {"schema": PUBLICATION_SCHEMA, "source_sha256": edition["sha256"], "capture_sha256": edition["receipt_sha256"],
              **edition_record}
    reference = cas.put((canonical_json(record) + "\n").encode())
    try:
        proof = verify_publisher_edition(record, receipt=event, edition=edition, timezone=profile.timezone, reference_sha=reference)
    except ValueError:
        return {**event, "publication_review_reason": "PUBLISHER_EDITION_LINK_UNCONFIRMED"}, None
    edition["temporal_evidence"].append(asdict(proof))
    proofs = validate_edition_proofs(cas, edition, profile.timezone)
    temporal = evaluate_temporal(source_sha256=edition["sha256"], cutoff=profile.research_cutoff.isoformat(),
                                 observation_role="DOCUMENT", acquired_at=edition["acquired_at"],
                                 reacquired_at=edition["reacquired_at"], evidence=proofs)
    if temporal.status != "ELIGIBLE":
        return event, None
    edition["temporal_decision"] = temporal.to_dict()
    return event, edition


def _issuer_download(code, profile, folder):
    url = index_url(code)
    index_response, request = _response(folder, code + "-index", url, 3 * 1024 * 1024)
    request["requested_url"] = url
    if index_response.status != "FETCHED":
        return {"index_lookup": request, "lookup_status": index_response.status}, None, None
    try:
        issuer = parse_index(index_response.payload, code)
        latest, reason = select_latest(issuer, profile.research_cutoff, profile.timezone)
    except (ValueError, TypeError, KeyError):
        return {"index_lookup": request, "lookup_status": "OFFICIAL_INDEX_RESPONSE_UNREPLAYABLE"}, None, None
    output = {"index_lookup": request, "issuer": issuer["displayName"], "lookup_status": reason}
    if latest is None:
        return output, None, None
    key = latest["documentKey"]
    response, download = _response(folder, f"{code}-pdf-{key}", file_url(key), 64 * 1024 * 1024)
    output.update(announcement={**latest, "url": file_url(key)}, document_lookup=download, lookup_status=response.status)
    if response.status != "FETCHED":
        return output, None, None
    proof = {"kind": "ASX_OFFICIAL_INDEX", "code": code, "document_key": key, "index": {
        "url": url, "final_url": index_response.final_url, "http_status": index_response.http_status,
        "sha256": request["sha256"], "body": index_response.payload.decode()}}
    return output, response, proof


def _current_group(code, projects, profile, folder, targets, cas, prior, by_sha):
    report, response, proof = _issuer_download(code, profile, folder)
    event, edition, assessments = None, None, {}
    if response is not None:
        source = report["document_lookup"]["sha256"]
        try:
            document = DocumentCache().pdf(response.payload, source)
        except DocumentError as error:
            report["lookup_status"] = str(error)
        else:
            for project in projects:
                claims, reason = current_claims(document, {"source_key": "issuer-preflight"}, project, report["issuer"], code)
                assessments[project.project_id] = reason, sorted(set(claims) & targets[project.project_id].keys())
            relevant = [project for project, (_, kinds) in assessments.items() if kinds]
            if relevant:
                event, edition = _capture_with_publication(report["announcement"]["url"], response, relevant,
                                                          report["issuer"], proof, profile, cas, prior, by_sha)
    cases = []
    for project in projects:
        key = project.project_id
        reason, confirmed = assessments.get(key, (report["lookup_status"], ()))
        if confirmed and edition is None:
            reason = (event or {}).get("publication_review_reason", "PUBLIC_DATE_UNPROVEN")
        cases.append({"project_id": key, "code": code, "targets": targets[key],
                      "capture_sha256": edition["receipt_sha256"] if edition and key in edition["project_ids"] else None,
                      "lookup_status": reason, "assessed_kinds": confirmed})
    return cases, event, edition


def _historical_attempts(historical, v2, folder, profile, cas, prior, by_sha):
    source_catalog = {row["sha256"]: row for row in json.loads(read_archived_registry_inputs(v2)[ASSETS]) if row["role"] == "snapshot"}
    for digest, keys in sorted(historical.items()):
        source = source_catalog[digest]
        url = source["url"]
        response, request = _response(folder, digest + "-historical-download", url, 64 * 1024 * 1024)
        exact = request.get("sha256") == digest
        event, edition = None, None
        if exact and response.final_url.startswith("https://announcements.asx.com.au/asxpdf/"):
            event, edition = _capture_with_publication(
                url, response, {project for project, _ in keys}, "ASX", {"kind": "ASX_DATED_EDITION_PATH"},
                profile, cas, prior, by_sha, (digest,),
            )
        yield ({"source_sha256": digest, "requested_url": url, "request": request, "exact_bytes": exact,
                "qualification": "EXACT_EDITION_PUBLIC_BY_CUTOFF" if edition else "PUBLIC_DATE_UNPROVEN",
                "temporal_decision": edition["temporal_decision"] if edition else None,
                "keys": [[project, column] for project, column in sorted(keys)]}, event, edition)


def acquire_tenement_current_sources(profile, manifest, prior_bindings, scope_plan, download_cache, store):
    """Stage exact official latest PDFs for explicitly registered project identity witnesses."""
    if prior_bindings["schema"] != SCHEMA or prior_bindings["policy_sha256"] != POLICY_SHA:
        raise ValueError("Current acquisition must extend the existing approved issuer bindings")
    events, editions = list(manifest["events"]), list(manifest["editions"])
    prior, by_sha = defaultdict(list), defaultdict(list)
    for event in events:
        if event["status"] == "PUBLIC_CAPTURED":
            capture = (event["receipt_sha256"], {key: val for key, val in event.items() if key != "receipt_sha256"})
            prior[event["requested_url"]].append(capture)
            by_sha[event["sha256"]].append(capture)
    groups = defaultdict(list)
    cases = {row["project_id"]: row for row in prior_bindings["cases"]}
    for project, scope in scope_plan.items():
        row = cases[project]
        if not row["code"] or row.get("capture_sha256"):
            raise ValueError("An unresolved registered issuer is required for a supplemental scope")
        groups[row["code"]].append((project, scope))
    requests = {}
    for code, planned in sorted(groups.items()):
        report, response, proof = _issuer_download(code, profile, download_cache)
        requests[code] = report
        if response is None:
            raise ValueError(f"Official pinned latest acquisition has no current edition for {code}: {report['lookup_status']}")
        digest = sha256(response.payload).hexdigest()
        if any(scope["expected_current_sha256"] != digest for _, scope in planned):
            raise ValueError(f"Latest official publication differs from the reviewed exact original for {code}")
        event, edition = _capture_with_publication(report["announcement"]["url"], response,
                                                  [project for project, _ in planned], report["issuer"], proof,
                                                  profile, store, prior, by_sha)
        if edition is None:
            raise ValueError(f"Official pinned latest edition could not be bound for {code}")
        events.append(event)
        editions.append(edition)
        for project, scope in planned:
            cases[project] = {**cases[project], "capture_sha256": edition["receipt_sha256"], "lookup_status": None,
                              "tenement_scope": scope, "assessed_kinds": ["ASX_CODE", "UNLISTED_COMPANY"]}
    bindings = {**prior_bindings, "schema": TENEMENT_SCOPE_SCHEMA, "cases": list(cases.values())}
    return events, editions, bindings, requests


def _indexed_publisher_record(code, document_key, folder):
    url = index_url(code)
    response, result = _response(folder, code + "-index", url, 3 * 1024 * 1024)
    if response.status != "FETCHED":
        return None, result
    parse_index(response.payload, code)
    return {"kind": "ASX_OFFICIAL_INDEX", "code": code, "document_key": document_key, "index": {
        "url": url, "final_url": response.final_url, "http_status": response.http_status,
        "sha256": result["sha256"], "body": response.payload.decode(),
    }}, result


def _indexed_scope_groups(prior_bindings, scope_plan, projects):
    cases = {row["project_id"]: dict(row) for row in prior_bindings["cases"]}
    groups = defaultdict(list)
    for project in projects:
        key = project.project_id
        plan = scope_plan[key]
        old = cases.get(key, {"project_id": key, "code": project.listing_code, "capture_sha256": None})
        targets = {kind: "DECISION_10_CURRENT_LISTING_REVIEW" for kind in INDEX_FIELDS}
        cases[key] = {**old, "targets": {**targets, **old.get("targets", {})}, "index_lookup_reason": plan["reason"]}
        if witness := plan.get("witness"):
            groups[witness["code"], witness["document_key"]].append((key, witness))
    return cases, groups


def _index_scoped_edition(code, document_key, planned, profile, cas, folder, by_url, prior, by_sha):
    url = file_url(document_key)
    ids = {key for key, _ in planned}
    expected = {witness["expected_source_sha256"] for _, witness in planned}
    if len(expected) != 1:
        raise ValueError("A single official document key cannot reference several source editions")
    edition = next((row for row in by_url.get(url, ())
                    if row["sha256"] in expected and ids <= set(row["project_ids"])
                    and any(proof["kind"] == "PUBLISHER_EDITION_RECORD"
                            and proof["reference"] == f"{index_url(code)}#{document_key}"
                            for proof in row["temporal_evidence"])), None)
    if edition:
        return None, edition, {"status": "EXACT_EXISTING_INDEXED_CAPTURE"}
    proof, index = _indexed_publisher_record(code, document_key, folder)
    if not proof:
        return None, None, {"status": "OFFICIAL_INDEX_FETCH_UNAVAILABLE", "index": index}
    response, download = _response(folder, f"{code}-pdf-{document_key}", url, 64 * 1024 * 1024)
    if response.status != "FETCHED" or download["sha256"] not in expected:
        return None, None, {"status": "OFFICIAL_PROJECT_EDITION_READBACK_MISMATCH", "download": download}
    issuer = parse_index(proof["index"]["body"], code)["displayName"]
    event, edition = _capture_with_publication(url, response, ids, issuer, proof, profile, cas, prior, by_sha)
    return event, edition, {"status": "EXACT_NEW_INDEXED_CAPTURE" if edition else "OFFICIAL_INDEXED_EDITION_UNBOUND",
                            "index": index, "download": download}


def acquire_indexed_current_sources(profile, projects, manifest, prior_bindings, scope_plan, download_cache, store):
    """Bind reviewed Project quotes to independent issuer-index attributes on exact capture bytes."""
    if prior_bindings["schema"] not in {SCHEMA, TENEMENT_SCOPE_SCHEMA} or prior_bindings["policy_sha256"] != POLICY_SHA:
        raise ValueError("Keep the pinned incumbent issuer bindings when adding indexed scopes")
    if set(scope_plan) != {project.project_id for project in projects}:
        raise ValueError("The indexed issuer review must cover the project registry")
    cases, groups = _indexed_scope_groups(prior_bindings, scope_plan, projects)
    events, editions = list(manifest["events"]), list(manifest["editions"])
    prior, by_sha, by_url = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in editions:
        by_url[row["url"]].append(row)
    for row in events:
        if row["status"] == "PUBLIC_CAPTURED":
            capture = (row["receipt_sha256"], {key: val for key, val in row.items() if key != "receipt_sha256"})
            prior[row["requested_url"]].append(capture)
            by_sha[row["sha256"]].append(capture)
    requests = {}
    for (code, document_key), planned in sorted(groups.items()):
        event, edition, report = _index_scoped_edition(code, document_key, planned, profile, store, download_cache,
                                                       by_url, prior, by_sha)
        requests[document_key] = report
        if event is not None and edition is not None:
            events.append(event)
            editions.append(edition)
        for key, witness in planned:
            if edition:
                cases[key]["index_scope"] = {**witness, "capture_sha256": edition["receipt_sha256"]}
            else:
                cases[key]["index_lookup_reason"] = report["status"]
    bindings = {**prior_bindings, "schema": INDEX_SCOPE_SCHEMA, "index_policy_sha256": INDEX_POLICY_SHA,
                "cases": [cases[key] for key in sorted(cases)]}
    return events, editions, bindings, requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("profile", "manifest", "funnel", "v2", "store", "download-cache", "out", "bindings"):
        parser.add_argument(f"--{field}", type=Path, required=field not in {"funnel", "v2"})
    parser.add_argument("--prior-bindings", type=Path)
    parser.add_argument("--tenement-scope-plan", type=Path)
    parser.add_argument("--indexed-scope-plan", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    args.download_cache.mkdir(parents=True, exist_ok=True)
    profile = load_profile(args.profile)
    projects = load_registry(profile.registry_path).projects
    base = args.manifest.read_bytes()
    manifest = json.loads(base)
    cas = ContentStore(args.store)
    if args.indexed_scope_plan:
        if args.prior_bindings is None:
            parser.error("--indexed-scope-plan requires --prior-bindings")
        prior = json.loads(args.prior_bindings.read_bytes())
        scope = json.loads(args.indexed_scope_plan.read_bytes())
        events, editions, bindings, requests = acquire_indexed_current_sources(
            profile, projects, manifest, prior, scope, args.download_cache, cas,
        )
        _store_json(args.bindings, bindings)
        _store_json(args.out / "issuer_acquisition_receipt.json", {"documents": requests, "binding_schema": INDEX_SCOPE_SCHEMA})
        _write_manifest(profile, tuple(project.project_id for project in projects), events, editions, cas, None, args.out,
                        purpose="INDEPENDENT_CURRENT_ISSUER_INDEX_AND_PROJECT_SCOPE", input_manifests=[
                            {"sha256": sha256(base).hexdigest(), "purpose": "FROZEN_SOURCE_INPUT"},
                        ])
        return
    if args.tenement_scope_plan:
        if args.prior_bindings is None:
            parser.error("--tenement-scope-plan requires --prior-bindings")
        prior = json.loads(args.prior_bindings.read_bytes())
        scope = json.loads(args.tenement_scope_plan.read_bytes())
        events, editions, bindings, requests = acquire_tenement_current_sources(
            profile, manifest, prior, scope, args.download_cache, cas,
        )
        _store_json(args.bindings, bindings)
        _store_json(args.out / "issuer_acquisition_receipt.json", {"issuers": requests, "binding_schema": TENEMENT_SCOPE_SCHEMA})
        _write_manifest(profile, tuple(project.project_id for project in projects), events, editions, cas, None, args.out,
                        purpose="CURRENT_ISSUER_TENEMENT_SCOPE_EVIDENCE", input_manifests=[
                            {"sha256": sha256(base).hexdigest(), "purpose": "FROZEN_SOURCE_INPUT"},
                        ])
        return
    if args.funnel is None or args.v2 is None:
        parser.error("the original cohort acquisition requires --funnel and --v2")
    funnel = args.funnel.read_bytes()
    targets, historical = _targets(json.loads(funnel))
    prior = cas.prior_captures()
    remembered = {capture for records in prior.values() for capture, _ in records}
    for row in manifest["events"]:
        capture = row.get("receipt_sha256")
        if row["status"] == "PUBLIC_CAPTURED" and capture not in remembered:
            immutable = json.loads(cas.read(capture))
            if immutable != {key: value for key, value in row.items() if key != "receipt_sha256"}:
                raise ValueError("Frozen source event differs from its readable capture receipt")
            prior[row["requested_url"]].append((capture, immutable))
    by_sha = defaultdict(list)
    for captures in prior.values():
        for capture in captures:
            by_sha[capture[1]["sha256"]].append(capture)
    events, editions = list(manifest["events"]), list(manifest["editions"])
    groups, cases, historical_results = defaultdict(list), [], []
    for project in projects:
        if project.project_id in targets:
            if project.listing_code:
                groups[project.listing_code].append(project)
            else:
                cases.append({"project_id": project.project_id, "code": None, "targets": targets[project.project_id],
                              "capture_sha256": None, "lookup_status": "NO_REGISTERED_ASX_ISSUER_INDEX"})
    downloads = {}
    with ThreadPoolExecutor(max_workers=5) as workers:
        for code, result in zip(sorted(groups), workers.map(lambda code: _issuer_download(code, profile, args.download_cache), sorted(groups)), strict=True):
            downloads[code] = result[0]
    for code, group in sorted(groups.items()):
        checked, event, edition = _current_group(code, group, profile, args.download_cache, targets, cas, prior, by_sha)
        cases.extend(checked)
        if edition:
            events.append(event)
            editions.append(edition)
    for report, event, edition in _historical_attempts(historical, args.v2, args.download_cache, profile, cas, prior, by_sha):
        historical_results.append(report)
        if edition:
            events.append(event)
            editions.append(edition)
    planned = {"schema": SCHEMA, "cutoff": profile.research_cutoff.isoformat(), "policy_sha256": POLICY_SHA,
               "funnel_sha256": sha256(funnel).hexdigest(), "cases": sorted(cases, key=lambda row: row["project_id"])}
    _store_json(args.bindings, planned)
    _store_json(args.out / "issuer_acquisition_receipt.json", {
        **planned, "schema": "issuer-current-acquisition-receipt-v1", "issuers": downloads,
        "historical_publication": historical_results, "index_results": dict(Counter(row["index_lookup"]["status"] for row in downloads.values())),
        "target_reasons": dict(Counter(reason for row in cases for reason in row["targets"].values())),
        "new_source_editions": len(editions) - len(manifest["editions"]),
    })
    _write_manifest(profile, tuple(project.project_id for project in projects), events, editions, cas, None, args.out,
                    input_manifests=[*manifest.get("input_manifests", ()),
                                     {"sha256": sha256(base).hexdigest(), "purpose": "FROZEN_SOURCE_INPUT"}],
                    purpose="CURRENT_ISSUER_AND_EXACT_PUBLICATION_EVIDENCE")


if __name__ == "__main__":
    main()
