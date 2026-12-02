"""Replay issuer and location purposes on fixed archival Census keys."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import re

from au_ree_v3.documents import DocumentCache
from au_ree_v3.fresh_research import verify_source_manifest
from au_ree_v3.geography import SITE_ROLES, official_point_role
from au_ree_v3.issuer_status import INDEX_POLICY_VERSION, current_claims, discover_named_project_witnesses, review_issuer_status
from au_ree_v3.official_geography import review_government_dataset_points
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.sources import ContentStore

from census_v2_coverage_diagnostic import json_bytes, purpose_followup_input, read_json


def _check(gate, status, reason, method, evidence, sources):
    return {"check": gate, "status": status, "reason": reason, "method": method,
            "evidence": evidence, "source_sha256s": sorted(sources)}


def _project_editions(manifest, verified, project_id, digests, kind):
    best = {}
    for row in manifest["editions"]:
        if (row["receipt_sha256"] in verified and row["sha256"] in digests
                and project_id in row["project_ids"] and row["kind"] == kind):
            best.setdefault(row["sha256"], []).append(row)
    return [min(best[digest], key=lambda row: (row["temporal_decision"]["status"] != "ELIGIBLE", row["receipt_sha256"]))
            for digest in sorted(best)]


def _issuer_original(edition, project, content, cache):
    digest, source_key = edition["sha256"], edition["source_key"]
    document = cache.pdf(content.read(digest), digest)
    claims, reason = current_claims(document, edition, project, project.developer, project.listing_code)
    return {
        "source_sha256": digest, "capture_sha256": edition["receipt_sha256"], "physical_pages_read": len(document.pages),
        "publication_date": edition["publication_date"], "document_time": edition["temporal_decision"],
        "named_witnesses": list(discover_named_project_witnesses(document, source_key, project)),
        "native_claims": {kind: asdict(claim) for kind, claim in sorted(claims.items())}, "native_claim_reason": reason,
    }


def _issuer_checks(key, project, associated, manifest, verified, content, cache, verdict):
    editions = _project_editions(manifest, verified, key[0], associated, "pdf")
    originals = [_issuer_original(row, project, content, cache) for row in editions]
    checked = {row["source_sha256"] for row in originals}
    status = verdict["status"] if originals else "NOT_RUN"
    reason = verdict["reason"] or "NO_VERIFIED_ISSUER_LISTING_ATTRIBUTE"
    evidence = {"bound_listing_verdict": verdict, "issuer_listing_code": project.listing_code,
                "original_claims_and_project_evidence": originals}
    attempt = _check("ISSUER_LISTING_PURPOSE", status, reason, INDEX_POLICY_VERSION, evidence, checked)
    return status, reason, checked, [attempt]


def _publisher_rows(edition, project, content, cache):
    digest = edition["sha256"]
    document = cache.csv(content.read(digest), digest)
    columns = ("MINERAL_DEPOSIT_NO", "DEPOSIT_NAME", "DEPOSIT_SYNONYMS", "DEPOSIT_CLASS", "COMMODITIES",
               "LONGITUDE_GDA2020", "LATITUDE_GDA2020", "HORIZ_ACCRCY_M")
    indexes = {name: document.rows[0].index(name) for name in columns}
    name = project.name.split()[0].casefold()
    records = []
    for number, row in enumerate(document.rows[1:], 2):
        if name not in re.findall(r"\w+", row[indexes["DEPOSIT_NAME"]].casefold()):
            continue
        result = {name: row[index] for name, index in indexes.items()}
        role = official_point_role(result["DEPOSIT_CLASS"])
        records.append({"locator": f"CSV record {number}", "fields": result, "purpose_location_role": role,
                        "verified_mine_or_deposit_role": role in SITE_ROLES})
    return {"source_sha256": digest, "capture_sha256": edition["receipt_sha256"],
            "document_time": edition["temporal_decision"], "records_examined": len(document.rows) - 1, "named_rows": records}


def _location_checks(key, project, archived_sources, manifest, verified, content, cache, appraisal):
    editions = _project_editions(manifest, verified, key[0], archived_sources, "csv")
    originals = [_publisher_rows(row, project, content, cache) for row in editions]
    checked = {row["source_sha256"] for row in originals}
    native = appraisal["candidates"].get(key[0], [])
    evidence = {"exact_publisher_rows": originals, "governed_point_candidates": native,
                "existing_approved_site_selection": appraisal["selected"].get(key[0]),
                "governed_point_binding_sha256": appraisal["binding_sha256"]}
    selected = key[0] in appraisal["selected"]
    status = "PASS" if selected else "BLOCKED" if originals else "NOT_RUN"
    reason = "GOVERNED_OFFICIAL_SITE_SELECTED" if selected else "NO_GOVERNED_MINE_OR_DEPOSIT_SITE_BINDING"
    attempt = _check("LOCATION_PURPOSE", status, reason, "government-point-dataset-and-raw-role", evidence, checked)
    return status, reason, checked, [attempt]


def audit_metadata(profile, manifest_path, assets, frozen):
    rows, traces, _, _, decision, _ = purpose_followup_input(frozen)
    manifest, manifest_sha = read_json(manifest_path)
    settings = load_profile(profile)
    registry = load_registry(settings.registry_path)
    projects = {project.project_id: project for project in registry.projects}
    content, cache = ContentStore(assets), DocumentCache()
    sources = verify_source_manifest(settings, manifest, registry, content)
    verified = set(sources["verified_capture_sha256"])
    editions = {row["receipt_sha256"]: row for row in manifest["editions"]}
    issuer_rows, _ = review_issuer_status(settings, projects, editions, verified, content, cache)
    issuer = {(row["project_id"], row["column_id"]): row for row in issuer_rows}
    appraisal = review_government_dataset_points(settings.government_geography_path, manifest, manifest_sha,
                                                 assets, registry, manifest_sha)
    report = []
    for key, archived_sources in sorted(decision.items()):
        project = projects[key[0]]
        family = rows[key]["family"]
        if family == "issuer":
            associated = {trace["source_sha256"] for trace in traces[key]["native_reread"]} | archived_sources
            finding = _issuer_checks(key, project, associated, manifest, verified, content, cache, issuer[key])
        elif family == "geography":
            finding = _location_checks(key, project, archived_sources, manifest, verified, content, cache, appraisal)
        else:
            continue
        status, reason, checked, attempts = finding
        report.append({"project_id": key[0], "column_id": key[1], "status": status, "reason": reason,
                       "checked_original_sha256": sorted(checked), "attempted_checks": attempts})
    if len(report) != 4:
        raise ValueError("Archival metadata audit requires the exact two issuers and two coordinate keys")
    return {"schema": "census-archival-metadata-purpose-v1", "source_manifest_sha256": manifest_sha, "per_key": report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("profile", "manifest", "assets", "frozen", "out"):
        parser.add_argument(f"--{argument}", type=Path, required=True)
    inputs = parser.parse_args()
    result = audit_metadata(inputs.profile, inputs.manifest, inputs.assets, inputs.frozen)
    with inputs.out.open("xb") as stream:
        stream.write(json_bytes(result))
