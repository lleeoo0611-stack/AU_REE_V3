"""Replay the fixed Census data-gap cohort against a local source CAS."""

import argparse
from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
import tarfile

from au_ree_v3.census_input_diagnosis import census_cell_key, survey_frozen_data_gaps
from au_ree_v3.census_metadata import load_projection_policy
from au_ree_v3.contracts import canonical_json
from au_ree_v3.geography import verified_title_containment
from au_ree_v3.government_title_editions import load_government_title_spec
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.official_geography import (
    government_point_cells, review_government_dataset_points, validate_government_point_cell,
)
from au_ree_v3.project_scope_evidence import read_scope_register
from au_ree_v3.registry import load_census_columns, load_profile, load_registry
from au_ree_v3.sources import ContentStore


def read_json(path):
    return json.loads(path.read_bytes())


def checked(path, expected):
    body = path.read_bytes()
    if sha256(body).hexdigest() != expected:
        raise ValueError(f"Frozen evidence fingerprint mismatch for {path}")
    return body


def read_grid(path, columns, expected_sha):
    rows = list(csv.reader(StringIO(checked(path, expected_sha).decode("utf-8-sig"))))
    if (len(rows) != 94 or rows[0] != [col["label"] for col in columns]
            or len({row[0] for row in rows[1:]}) != 93):
        raise ValueError("Candidate baseline does not preserve the 93×51 grid")
    return rows, {(row[0], col["id"]): value for row in rows[1:] for col, value in zip(columns, row, strict=True)}


def frozen_selections(docs, r101):
    r99 = read_json(docs / "round_summary_r99.json")
    if r101["coverage"]["formal_scientific"] != r99["coverage"]["formal_scientific"]:
        raise ValueError("The selected resource view changed since the frozen archive")
    names = {"ore_mt": "ore_mt", "treo_grade_pct": "grade", "contained_treo_kt": "contained_treo_kt"}
    result = defaultdict(dict)
    with tarfile.open(docs / "census_original_attribute_coverage_v1.tar.gz") as archive:
        manifest = archive.extractfile("candidate_release_manifest.json").read()
        if sha256(manifest).hexdigest() != r99["candidate_id"]:
            raise ValueError("Frozen Census candidate archive has the wrong manifest")
        pins = json.loads(manifest)["output_hashes"]
        expected = pins["census/cell_status.csv"]
        observations_sha = pins["observations/observations.jsonl"]
        if any(replay["actual"]["observations/observations.jsonl"] != observations_sha
               for replay in r101["verification"]["two_science_replays"]):
            raise ValueError("Frozen observations do not match the R101 science replays")
        with tarfile.open(fileobj=BytesIO(archive.extractfile("candidate_supplement.tar.gz").read())) as supplement:
            body = supplement.extractfile(expected).read()
            observed = supplement.extractfile(observations_sha).read()
        if sha256(body).hexdigest() != expected or sha256(observed).hexdigest() != observations_sha:
            raise ValueError("Frozen resource selection view changed")
    for cell in csv.DictReader(StringIO(body.decode())):
        column = cell["column_id"]
        if cell["value_origin"].startswith("FORMAL_"):
            result[cell["project_id"]][names.get(column, column)] = cell
    for line in observed.splitlines():
        item = json.loads(line)
        native = result[item["project_id"]]
        seed = native.get("ore_mt", {})
        if not all(seed.get(key) == item[key] for key in ("source_sha256", "statement_id", "scope_id")):
            continue
        if item["selected_for_census"] and item["outcome"] == "VALIDATED":
            native.setdefault(item["variable"], item)
        elif item["reason"] == "COMPOSITION_SOURCE_PRECISION_CONFLICT":
            native.setdefault("_held", {})[item["variable"]] = item
    return result


def geography_projection(config, manifest, manifest_sha, assets, registry, release):
    rows, cells, sites = defaultdict(dict), {}, defaultdict(dict)
    projects = {entry.project_id: entry for entry in registry.projects}
    editions = defaultdict(list)
    for entry in manifest["editions"]:
        editions[entry["sha256"]].append(entry)
    titles = read_json(config / "government_point_dataset_bindings_v5.json")["representative_tenements"]
    for path in ("government_point_dataset_bindings_v5.json", "government_point_scope_v1.json"):
        report = review_government_dataset_points(config / path, manifest, manifest_sha, assets, registry, release)
        candidates = report["candidates"]
        tenements = {r["project_id"]: r for r in report.get("representative_tenements", {}).get("cases", ())}
        for project in sorted(candidates.keys() | tenements.keys()):
            rows[project][path] = {"points": candidates.get(project, ()), "representative": tenements.get(project)}
        for key, cell in government_point_cells(report).items():
            validate_government_point_cell({**cell, "project_id": key[0], "column_id": key[1]})
            if cell["geometry_role"] == "REPRESENTATIVE_POINT_TENEMENT":
                cells[key] = cell
                continue
            project = projects[key[0]]
            point = report["selected"][key[0]]
            if point["native_name"].casefold().split() not in [
                name.casefold().split() for name in (*index_scope_aliases(project), project.name)
            ]:
                continue
            identity = (point["source_sha256"], str(point["native_id"]))
            if identity not in sites[key[0]]:
                proof = verified_title_containment(titles, key[0], point["coordinates"], manifest,
                                                   editions, ContentStore(assets))
                sites[key[0]][identity] = {"proof": proof, "cells": {}}
            sites[key[0]][identity]["cells"][key] = cell
    for project, matches in sites.items():
        rows[project]["site_title_containment"] = [row["proof"] for row in matches.values()]
        qualified = [row for row in matches.values() if row["proof"]["within"]]
        if len(qualified) > 1:
            rows[project]["site_title_conflict"] = True
            cells.pop((project, "latitude"), None)
            cells.pop((project, "longitude"), None)
        elif qualified:
            cells.update(qualified[0]["cells"])
    return rows, cells


def csv_bytes(rows, *, grid=False):
    stream = StringIO(newline="")
    if grid:
        csv.writer(stream, quoting=csv.QUOTE_ALL).writerows(rows)
        return stream.getvalue().encode("utf-8-sig")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    for row in rows:
        writer.writerow({key: canonical_json(value) if isinstance(value, (dict, list, tuple)) else value
                         for key, value in row.items()})
    return stream.getvalue().encode()


def write_results(out, worklist, dispositions, rows, columns, baseline):
    out.mkdir(parents=True, exist_ok=True)
    changes = {census_cell_key(row): row["new_cell"]["value"] for row in dispositions if row["result"] == "RESOLVED"}
    if any(baseline[key] for key in changes):
        raise ValueError("Evidence delta overwrites a populated candidate baseline cell")
    after = baseline | changes
    projected = [rows[0], *([after[row[0], col["id"]] for col in columns] for row in rows[1:])]
    files = {
        "data_gap_worklist.csv.gz": gzip.compress(csv_bytes(worklist), mtime=0),
        "data_gap_disposition.csv.gz": gzip.compress(csv_bytes(dispositions), mtime=0),
        "census_93x51_preview.csv": csv_bytes(projected, grid=True),
        "census_projection_delta.json": (canonical_json(
            [{"project_id": key[0], "column_id": key[1], "value": value} for key, value in sorted(changes.items())]
        ) + "\n").encode(),
    }
    for name, body in files.items():
        (out / name).write_bytes(body)
    return {"fingerprints": {name: sha256(body).hexdigest() for name, body in files.items()},
            "before": sum(bool(value) for value in baseline.values()), "added": len(changes),
            "after": sum(bool(value) for value in after.values())}


def run(repo, sources, assets, baseline_csv, out):
    config, docs = repo / "config/research_profiles", repo / "docs/research"
    r101, predecessor = (read_json(docs / f"round_summary_r{number}.json") for number in (101, 103))
    manifest_sha = r101["verification"]["source_manifest_sha256"]
    manifest = json.loads(checked(sources, manifest_sha))
    profile = load_profile(config / "au_ree_census_evidence_fill_v16.json")
    registry = load_registry(profile.registry_path)
    policy = load_projection_policy(load_census_columns(profile.census_columns_path))
    definitions = {col["column_id"]: col for col in policy.rows}
    columns = [{"id": col["column_id"], "label": col["display_name"]} for col in policy.rows]
    rows, baseline = read_grid(baseline_csv, columns, predecessor["verification"]["output_sha256"]["census_93x51_preview.csv"])
    if {key[0] for key in baseline} != {project.project_id for project in registry.projects} or len(baseline) != 4743:
        raise ValueError("Baseline Project or column identity changed")
    geo, government_cells = geography_projection(config, manifest, manifest_sha, assets, registry, r101["candidate_id"])
    worklist, dispositions, source_verification = survey_frozen_data_gaps(
        docs=docs, settings=profile, registry=registry, manifest=manifest, manifest_sha=manifest_sha,
        assets=assets, baseline=baseline, selected=frozen_selections(docs, r101), definitions=definitions,
        geography=geo, government_cells=government_cells,
        tenement_anchors=read_scope_register(config / "project_tenement_anchors_v1.json", "tenements"),
        known_aliases=read_scope_register(config / "project_scope_aliases_v1.json", "aliases"),
        title_spec=load_government_title_spec(profile.project_holders_path,
                                              read_json(profile.project_holders_path)["government_title_editions"]),
    )
    if len({census_cell_key(row) for row in worklist}) != 641 or len(dispositions) != 641:
        raise ValueError("Fixed cohort requires exactly 641 unique dispositions")
    projection = write_results(out, worklist, dispositions, rows, columns, baseline)
    result = {"cutoff": manifest["cutoff"], "source_manifest_sha256": manifest_sha,
              "cohort_sha256": sha256(canonical_json(sorted(census_cell_key(row) for row in worklist)).encode()).hexdigest(),
              "by_task": dict(sorted(Counter(row["task"] + ":" + row["result"] for row in dispositions).items())),
              "counts": dict(Counter(row["result"] for row in dispositions)), "projection": projection,
              "source_verification": {"status": source_verification["status"],
                                      "verified_editions": len(source_verification["verified_capture_sha256"]),
                                      "expected_editions": len(manifest["editions"]),
                                      "unavailable_editions": sum(row["status"] == "BLOCKED"
                                                                  for row in source_verification["failures"])},
              "project_count": len({row["project_id"] for row in worklist}), "unprocessed_cells": 0}
    (out / "data_gap_replay.json").write_text(canonical_json(result) + "\n", encoding="utf-8")
    return result


def prohibit_connections(event, _):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise RuntimeError("This replay accepts only local research inputs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    for arg in ("sources", "assets", "baseline-csv", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    sys.addaudithook(prohibit_connections)
    print(canonical_json(run(args.repo, args.sources, args.assets, args.baseline_csv, args.out)))


if __name__ == "__main__":
    main()
