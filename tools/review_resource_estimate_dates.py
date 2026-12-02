"""Review the current Census resource-date evidence with the fixed temporal policy."""

import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
import tarfile
from time import perf_counter

from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.documents import DocumentCache, DocumentError
from au_ree_v3.fresh_observations import bind_source_plan
from au_ree_v3.issuer_publication import is_dated_asx_pdf
from au_ree_v3.native_table_discovery import discover_page_rows
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.resource_display_layout import reviewed_layout_records
from au_ree_v3.resource_policy import EFFECTIVE_DATE_BY_PUBLICATION, EFFECTIVE_DATE_PUBLICATION_RULE
from au_ree_v3.resource_sources import ResourceSourceReader, plan_source_editions
from au_ree_v3.resource_statement_binding import discover_first_publication_witness, first_publication_upper_bound
from au_ree_v3.resource_statement_qualifiers import reported_estimate_caption_date
from au_ree_v3.resource_statement_text import registered_resource_scope
from au_ree_v3.resource_table_layout import Span
from au_ree_v3.sources import ContentStore, IntegrityError, add_publisher_edition_proof, validate_edition_proofs

_SCOPE_LOCATOR = re.compile(r"PDF page (\d+), lines? (\d+)(?:[-–]\d+)?")


def _scope_spans(record):
    spans = []
    for anchor in record["caption_anchors"]:
        found = _SCOPE_LOCATOR.match(anchor["locator"])
        if found:
            spans.append(Span(int(found[1]), int(found[2]), 1, len(anchor["text"]), anchor["text"]))
    return tuple(spans)


def _proofs(content, edition, profile):
    claims = edition["temporal_evidence"]
    publisher = [row for row in claims if row["kind"] == "PUBLISHER_EDITION_RECORD"]
    if is_dated_asx_pdf(edition["url"]) and (not publisher or any(
        not content.path(row["reference_sha256"]).is_file() for row in publisher
    )):
        original = {**edition, "temporal_evidence": [row for row in claims if row not in publisher]}
        try:
            restored = add_publisher_edition_proof(content, original, {"kind": "ASX_DATED_EDITION_PATH"}, profile)
        except ValueError:
            if publisher:
                raise
        else:
            if not publisher:
                edition = restored
    return validate_edition_proofs(content, edition, profile.timezone)


def _temporal_bound(edition, proofs, document, scope, caption, spec, cutoff):
    official_days = {p.public_on for p in proofs if p.kind == "PUBLISHER_EDITION_RECORD"}
    if len(official_days) != 1:
        return {"status": "BLOCKED", "reason": "ESTIMATE_DATE_UNBOUND", "detail": "Same-edition publisher date not verified."}
    day, = official_days
    if spec is None:
        witness = discover_first_publication_witness(document, scope, day)
        spec = first_publication_upper_bound(document, {
            "publication_date": day, "estimate_publication_policy": EFFECTIVE_DATE_PUBLICATION_RULE,
            "first_publication": witness,
        }, caption, effective_date=None)
    if spec is None or spec["date"] != day:
        return {"status": "BLOCKED", "reason": "ESTIMATE_DATE_UNBOUND"}
    decision = evaluate_temporal(
        source_sha256=edition["sha256"], cutoff=cutoff, publication_date=day,
        acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"],
        historical_date_upper_bound=day, historical_bound_publication_rule=EFFECTIVE_DATE_PUBLICATION_RULE,
        evidence=proofs,
    )
    if decision.status != "ELIGIBLE":
        return {"status": "BLOCKED", "reason": decision.reason}
    return {"status": "PASS", "date_upper_bound": day, "effective_date": None,
            "research_flag": EFFECTIVE_DATE_BY_PUBLICATION, "witness": spec, "temporal_decision": decision.to_dict()}


def _printed_date(edition, proofs, cutoff, printed, witness):
    decision = evaluate_temporal(source_sha256=edition["sha256"], cutoff=cutoff, effective_date=printed["date"],
                                 acquired_at=edition["acquired_at"], evidence=proofs)
    return {"status": "PASS" if decision.status == "ELIGIBLE" else "BLOCKED", "reason": decision.reason,
            "effective_date": printed["date"], "printed_date": printed, "witness": witness,
            "temporal_decision": decision.to_dict()}


def _layout_disposition(case, edition, registry, content, cache, profile, cutoff):
    try:
        proofs = _proofs(content, edition, profile)
        if not proofs:
            return {"status": "BLOCKED", "reason": "SOURCE_CUTOFF_UNPROVEN"}
        records = reviewed_layout_records(
            (case,), editions={edition["receipt_sha256"]: edition}, projects=registry, content=content, cache=cache,
        )
        first = records[0]
        captions = _scope_spans(first)
        printed = reported_estimate_caption_date(first["display_scope"])
        if printed:
            return _printed_date(edition, proofs, cutoff, printed, first["caption_anchors"])
        if not captions:
            return {"status": "BLOCKED", "reason": "ESTIMATE_DATE_UNBOUND"}
        document = cache.pdf(content.read(edition["sha256"]), edition["sha256"], case["page"])
        return _temporal_bound(edition, proofs, document, case["scope_name"], captions, None, cutoff)
    except OSError:
        return {"status": "BLOCKED", "reason": "SOURCE_UNAVAILABLE"}
    except (ValueError, DocumentError) as error:
        return {"status": "BLOCKED", "reason": "EVIDENCE_UNBOUND", "detail": str(error)}


def _native_dispositions(edition, project, content, cache, profile):
    try:
        proofs = _proofs(content, edition, profile)
        days = {p.public_on for p in proofs if p.kind == "PUBLISHER_EDITION_RECORD"}
        if len(days) != 1:
            return ()
        whole = cache.pdf(content.read(edition["sha256"]), edition["sha256"])
    except (OSError, ValueError, DocumentError):
        return ()
    cutoff = profile.research_cutoff.isoformat()
    found = {}
    for page, text in enumerate(whole.pages, start=1):
        if "resource" not in text.casefold():
            continue
        for row in discover_page_rows(whole, page=page):
            if not {"ore_mt", "grade"} <= {cell.variable for cell in row.cells}:
                continue
            caption = row.cells[0].caption
            scope = registered_resource_scope({"caption_anchors": [x.to_dict() for x in caption]}, project)
            if scope is None or (page, scope.locator) in found:
                continue
            printed = reported_estimate_caption_date(scope.text)
            if printed:
                verdict = _printed_date(edition, proofs, cutoff, printed, [x.to_dict() for x in caption])
            else:
                tokens = project.name.partition(" — ")[0].split()
                references = [" ".join(tokens[:n]) for n in (1, 2, 3) if n <= len(tokens)]
                checked = [_temporal_bound(edition, proofs, whole, alias, caption, None, cutoff) for alias in references]
                verdict = next((r for r in checked if r["status"] == "PASS"), checked[0])
            found[page, scope.locator] = {
                **verdict, "scope": scope.text, "source_sha256": edition["sha256"],
                "physical_page": page, "capture_sha256": edition["receipt_sha256"],
            }
    return tuple(found.values())


def _preserved_dates(bundle, release_id, source_sha):
    with tarfile.open(bundle) as package:
        raw = package.extractfile("candidate_release_manifest.json").read()
        manifest = json.loads(raw)
        if sha256(raw).hexdigest() != release_id or manifest["source_manifest_hash"] != source_sha:
            raise IntegrityError("Preserved Census dates require the named release and source manifest")
        with tarfile.open(fileobj=BytesIO(package.extractfile("candidate_supplement.tar.gz").read())) as archive:
            pin = manifest["output_hashes"]["census/cell_status.csv"]
            data = archive.extractfile(pin).read()
        if sha256(data).hexdigest() != pin:
            raise IntegrityError("Preserved census dates differ from their release fingerprint")
    values = {}
    for row in csv.DictReader(StringIO(data.decode())):
        if (row["evidence_state"] == "FORMAL_DIRECT" and row["statement_id"] and row["selection_id"]
                and row["effective_date"] and row["value"] and row["temporal_status"] == "ELIGIBLE"):
            key = row["project_id"], row["statement_id"]
            values.setdefault(key, {"status": "PASS", "preserved_release": release_id,
                                    **{k: row[k] for k in ("project_id", "statement_id", "effective_date", "scope",
                                                          "source_sha256", "temporal_decision_id", "locator")}})
    return tuple(values.values())


def review(profile_path, sources, bindings, geometry, assets, preserved=()):
    profile = load_profile(profile_path)
    raw = sources.read_bytes()
    manifest, source_sha = json.loads(raw), sha256(raw).hexdigest()
    cutoff = profile.research_cutoff.isoformat()
    layout = json.loads(geometry.read_bytes())
    if layout["source_manifest_sha256"] != source_sha or manifest["cutoff"] != cutoff:
        raise IntegrityError("Estimate review requires the same fixed source manifest and cutoff")
    plan = plan_source_editions(json.loads(bindings.read_bytes()), manifest, source_sha)
    cache, content = DocumentCache(), ContentStore(assets)
    for _, edition, _ in plan.matches:
        try:
            _proofs(content, edition, profile)
        except (OSError, ValueError):
            continue
    reader = ResourceSourceReader(assets, plan, cache)
    traces, statements = bind_source_plan(plan, reader, method_decisions=True, extended_methods=True)
    registry = {row.project_id: row for row in load_registry(profile.registry_path).projects}
    dispositions, attempted = defaultdict(list), defaultdict(list)
    by_capture = {row["receipt_sha256"]: row for row in manifest["editions"]}
    selected_sources = set()
    matches = {(row["case_id"], edition["sha256"]): edition for row, edition, _ in plan.matches}
    for bound in statements:
        if not bound.statement.primary:
            continue
        src, project = bound.source.sha256, bound.project.entity_id
        spec = bound.statement.estimate_date_evidence
        if bound.statement.effective_date:
            result = {"status": "PASS" if bound.decision.status == "ELIGIBLE" else "BLOCKED",
                      "effective_date": bound.statement.effective_date, "temporal_decision": bound.decision.to_dict()}
        elif spec and not bound.statement.reaffirmed_estimate_evidence:
            edition = matches[bound.case_id, src]
            made = {**spec, "estimate_publication_policy": EFFECTIVE_DATE_PUBLICATION_RULE}
            try:
                proofs = _proofs(content, edition, profile)
                result = _temporal_bound(edition, proofs, reader.documents[src], bound.statement.scope, (), made, cutoff)
            except (ValueError, OSError):
                result = {"status": "BLOCKED", "reason": "ESTIMATE_DATE_UNBOUND", "detail": "Same-edition publisher date not verified."}
        else:
            result = {"status": "BLOCKED", "reason": "ESTIMATE_DATE_UNBOUND"}
        dispositions[project].append({**result, "scope": bound.statement.scope, "source_sha256": src,
                                      "case_id": bound.case_id, "statement_id": bound.statement_id})
        if result["status"] == "PASS":
            selected_sources.add((project, src))
    for row in traces:
        if row.get("project_id") in registry:
            attempted[row["project_id"]].append(row.get("outcome", "NOT_RUN"))
    for case in layout.get("layout_cases", ()):
        edition, project = by_capture[case["capture_sha256"]], case["project_id"]
        if (project, edition["sha256"]) in selected_sources:
            continue
        result = _layout_disposition(case, edition, registry, content, cache, profile, cutoff)
        dispositions[project].append({**result, "scope": case["scope_name"], "source_sha256": edition["sha256"],
                                      "physical_page": case["page"], "capture_sha256": edition["receipt_sha256"]})
        if result["status"] == "PASS":
            selected_sources.add((project, edition["sha256"]))
    observed = {(pid, row.get("statement_id")) for pid, rows in dispositions.items() for row in rows
                if row["status"] == "PASS" and row.get("effective_date")}
    for row in preserved:
        pid = row["project_id"]
        if (pid, row["statement_id"]) not in observed:
            dispositions[pid] = [item for item in dispositions[pid] if item.get("statement_id") != row["statement_id"]
                                 or not item.get("date_upper_bound")]
            dispositions[pid].append(row)
        selected_sources.add((pid, row["source_sha256"]))
    inspected = defaultdict(set)
    for edition in manifest["editions"]:
        digest = edition["sha256"]
        if edition["kind"] != "pdf" or not content.path(digest).is_file():
            continue
        for project in edition["project_ids"]:
            if (project, digest) in selected_sources:
                continue
            new = _native_dispositions(edition, registry[project], content, cache, profile)
            inspected[project].add(digest)
            dispositions[project].extend(new)
            if any(row["status"] == "PASS" for row in new):
                selected_sources.add((project, digest))
    rows = [
        {"project_id": pid, "project": p.name, "estimates": dispositions[pid],
         "binding_attempts": attempted[pid], "distinct_native_edition_inputs": len(inspected[pid]),
         "status": "PASS" if any(e["status"] == "PASS" for e in dispositions[pid]) else "BLOCKED",
         "reason": None if dispositions[pid] else "ESTIMATE_DATE_EVIDENCE_UNBOUND"}
        for pid, p in registry.items()
    ]
    return {"cutoff": cutoff, "source_manifest_sha256": source_sha, "policy": EFFECTIVE_DATE_PUBLICATION_RULE,
            "cases": rows, "project_statuses": dict(Counter(row["status"] for row in rows)),
            "native_resource_binding_cases": len(traces)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("profile", "sources", "bindings", "geometry", "assets", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--preserve", nargs=2, metavar=("RELEASE_BUNDLE", "RELEASE_ID"))
    args = parser.parse_args()
    start = perf_counter()
    preserved = _preserved_dates(*args.preserve, sha256(args.sources.read_bytes()).hexdigest()) if args.preserve else ()
    result = review(args.profile, args.sources, args.bindings, args.geometry, args.assets, preserved)
    args.out.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"projects": len(result["cases"]), "wall_seconds": round(perf_counter()-start, 3),
                      **result["project_statuses"]}))


if __name__ == "__main__":
    main()
