"""Verify source-version publication clocks for the Census binding workflow."""

from collections import defaultdict
from dataclasses import asdict
import json
from urllib.parse import urlsplit

from .census_display_evidence import display_temporal
from .census_public_disclosures import exact_public_response, frozen_asx_publication, public_intake_rows
from .contracts.temporal import evaluate_temporal
from .issuer_publication import PUBLICATION_SCHEMA, file_url, index_url, is_index_url, parse_index, verify_publisher_edition
from .sources import validate_edition_proofs


def _index_evidence(store, intakes):
    indexes = defaultdict(list)
    for intake in intakes:
        rows = public_intake_rows(store, intake)
        for row in rows:
            url = row["url"]
            if row["status"] != "FETCHED" or not is_index_url(url):
                continue
            response = exact_public_response(store, rows, url, "application/json")
            raw = store.read(response["sha256"])
            code = urlsplit(url).path.split("/")[-2]
            for item in parse_index(raw, code)["items"]:
                if item["documentKey"]:
                    indexes[file_url(item["documentKey"])].append((intake, url, response, raw, code, item))
    return indexes


def _indexed_proofs(edition, store, indexes, timezone, captured):
    if not captured:
        return ()
    capture = edition["receipt_sha256"]
    receipt = json.loads(store.read(capture))
    result = []
    for intake, url, response, raw, code, item in indexes.get(edition["url"], ()):
        record = {
            "schema": PUBLICATION_SCHEMA, "kind": "ASX_OFFICIAL_INDEX",
            "source_sha256": edition["sha256"], "capture_sha256": capture,
            "code": code, "document_key": item["documentKey"],
            "index": {**response, "url": index_url(code), "body": raw.decode("utf-8")},
        }
        try:
            proof = verify_publisher_edition(record, receipt=receipt, edition=edition, timezone=timezone,
                                             reference_sha=response["sha256"])
        except ValueError:
            continue
        result.append((proof, {"intake_sha256": intake, "json_path": "$.data.items[documentKey=" + item["documentKey"] + "].date",
                               "quote": item["date"], "headline": item.get("headline"), "url": url}))
    return tuple(result)


def _clock(edition, store, timezone, cutoff, indexes, inherited):
    try:
        captured = validate_edition_proofs(store, edition, timezone)
    except (OSError, ValueError, KeyError, TypeError):
        return inherited, (), "EVIDENCE_UNBOUND"
    exact_asx = frozen_asx_publication(edition, store, timezone, cutoff)
    official = _indexed_proofs(edition, store, indexes, timezone, captured)
    extra = [(proof, location) for proof, location in official]
    if exact_asx:
        proof = exact_asx[1]
        extra.append((proof, {"url": proof.reference, "quote": proof.public_on, "locator": "ASX PDF edition URL"}))
    stated = {p.public_on for p in captured if p.kind == "PUBLISHER_EDITION_RECORD"}
    stated.update(p.public_on for p, _ in extra)
    if inherited and inherited.publication_date:
        stated.add(inherited.publication_date)
    references = [asdict(p) for p in captured] + [{**asdict(p), **at} for p, at in extra]
    if len(stated) > 1:
        return None, references, "DATE_CONFLICT"
    if not extra:
        return inherited, references, ""
    decision = evaluate_temporal(source_sha256=edition["sha256"], cutoff=cutoff, publication_date=next(iter(stated)),
                                 reported_publication_date=edition.get("publication_date"), observation_role="DOCUMENT",
                                 acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"],
                                 evidence=(*captured, *(p for p, _ in extra)))
    return decision, references, ""


def disclosure_clock(row, survey, cutoff, pins, inherited):
    """A bundled PDF response has its own capture contract, distinct from a single-URL receipt."""
    from .census_public_disclosures import replay_public_disclosure
    key = row["receipt_sha256"], row["url"], row["sha256"]
    pin = pins.get(key)
    if not pin or not inherited or not set(row["project_ids"]) <= set(pin["project_ids"]):
        return None, (), "EVIDENCE_UNBOUND"
    try:
        current, decision = replay_public_disclosure(pin,survey,cutoff)
    except (OSError, ValueError, KeyError, TypeError):
        return None, (), "EVIDENCE_UNBOUND"
    if any(current[k]!=row.get(k) for k in ("display_temporal_key","temporal_evidence","acquired_at","final_url")):
        return None, (), "EVIDENCE_UNBOUND"
    if decision.publication_date!=inherited.publication_date:
        return None, current["temporal_evidence"], "DATE_CONFLICT"
    return decision, current["temporal_evidence"], ""


def publication_inventory(source_manifest, editions, qualified, survey, cutoff, intakes=(), disclosures=None):
    """Read every frozen original by SHA and retain distinct evidence and capture roles."""
    pins = {(p["intake_sha256"],p["url"],p["source_sha256"]):p for p in (disclosures or {}).get("records",())}
    indexes = _index_evidence(survey.cas, intakes)
    versions = defaultdict(dict)
    manifest_keys = defaultdict(set)
    for row in source_manifest["editions"]:
        versions[row["sha256"]][row["receipt_sha256"]] = row
        manifest_keys[row["sha256"]].update(row["project_ids"])
    fixed = set(versions)
    for pid, sources in editions.items():
        for row in sources:
            key = row.get("display_temporal_key", row["receipt_sha256"])
            versions[row["sha256"]][key] = row
    output = []
    for sha, captures in sorted(versions.items()):
        projects = sorted(set().union(manifest_keys[sha], *(row["project_ids"] for row in captures.values())))
        record = {"sha256": sha, "project_ids": projects, "fixed_manifest": sha in fixed, "captures": []}
        try:
            survey.cas.read(sha)
        except (OSError, ValueError) as error:
            record["status"] = "SOURCE_NOT_ACQUIRED" if isinstance(error, FileNotFoundError) else "SOURCE_VERSION_UNBOUND"
            record["captures"] = [{"capture_sha256": row["receipt_sha256"], "url": row["url"]}
                                  for _, row in sorted(captures.items())]
        else:
            record["status"] = "READ"
            for key, row in sorted(captures.items()):
                previous = display_temporal(qualified, row)
                if pins and row.get("display_disclosure_capture_sha256"):
                    decision, references, issue = disclosure_clock(row, survey, cutoff, pins, previous)
                else:
                    decision, references, issue = _clock(row, survey.cas, survey.research_timezone, cutoff, indexes, previous)
                if decision is not None and decision.status == "ELIGIBLE" and not issue:
                    qualified[key] = decision
                else:
                    qualified.pop(key, None)
                record["captures"].append({
                    "capture_sha256": row["receipt_sha256"], "url": row["url"], "project_ids": row["project_ids"],
                    "declared_publication": row.get("publication_date"), "acquired_at": row.get("acquired_at"),
                    "reacquired_at": row.get("reacquired_at"), "role": "DOCUMENT", "evidence": references,
                    "previous_publication": previous.publication_date if previous else None,
                    "publication_date": decision.publication_date if decision else None,
                    "decision": decision.to_dict() if decision else None,
                    "reason": issue or (decision.reason if decision else "PUBLICATION_DATE_UNBOUND"),
                })
        output.append(record)
    return output
