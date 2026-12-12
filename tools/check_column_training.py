"""Offline shadow experiment on independently grouped original-document labels."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import tarfile

from au_ree_v3.documents import DocumentCache, DocumentError
from au_ree_v3.sources import ContentStore
from au_ree_v3.table_role_corpus import shadow_column, Originals
from au_ree_v3.table_role_model import audit_partitions, evaluate, fit_model


def fingerprint(body):
    return sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def raw_positions(db):
    connection = sqlite3.connect(db.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        records = connection.execute(
            "SELECT r.source_sha,a.payload,r.payload FROM raw_observations r JOIN anchors a "
            "ON r.anchor_id=a.anchor_id AND r.source_sha=a.source_sha ORDER BY r.raw_record_id"
        ).fetchall()
        result = []
        for digest, proof, payload in records:
            anchor, raw = json.loads(proof), json.loads(payload)
            result.append(
                dict(
                    source_sha256=digest,
                    pdf_page=anchor["page"],
                    page_markers=[anchor["quote"]],
                    variable=raw["variable"],
                    value=raw["raw_value"].replace(",", ""),
                )
            )
        return result
    finally:
        connection.close()


def train_hints(records, claims, store, manifest, display):
    groups = defaultdict(set)
    for row in records:
        if row["partition"] == "TRAIN":
            groups[row["source_sha256"]].add((row["project_id"], row["issuer"], row["family"]))
    developers = {
        p["project_id"]: p["cells"]["developer"]["entries"][0]["value"]
        for p in display["projects"]
        if p["cells"]["developer"]["entries"]
    }
    registered = Originals(store, manifest, developers)
    hold = [
        {r[field] for r in records if r["partition"] == "HOLDOUT"}
        for field in ("source_sha256", "project_id", "issuer", "family")
    ]
    for digest in sorted(set(c["source_sha256"] for c in claims) - set(groups) - hold[0]):
        projects = {p for edition in registered.editions[digest] for p in edition["project_ids"]}
        if len(projects) != 1 or projects & hold[1]:
            continue
        pid = next(iter(projects))
        if not (doc := registered.reader(digest, pid)):
            continue
        group = registered.group(digest, pid, doc)
        if group[2] and not any(v in forbidden for v, forbidden in zip(group, hold, strict=True)):
            groups[digest].add(group[1:])
    outcomes, additions, docs = Counter(), {}, {}
    cache = DocumentCache()
    seen = {row["instance_id"] for row in records}
    for item in claims:
        source, page = item["source_sha256"], item.get("pdf_page")
        if not page or not store.path(source).is_file():
            outcomes["missing_original_or_page"] += 1
            continue
        if len(groups[source]) != 1:
            outcomes["outside_unique_training_group"] += 1
            continue
        if source not in docs:
            try:
                docs[source] = cache.pdf(store.read(source), source).pages
            except DocumentError:
                docs[source] = ()
        pages = docs[source]
        if not 0 < page <= len(pages):
            outcomes["unreadable"] += 1
            continue
        group = (source, *next(iter(groups[source])))
        extra = shadow_column(
            group, page, pages[page - 1], item["variable"], item["value"], item.get("page_markers")
        )
        if not extra:
            outcomes["no_unique_column"] += 1
        elif extra["instance_id"] in seen:
            outcomes["existing_label"] += 1
        else:
            pos = extra["instance_id"]
            if pos in additions:
                if additions[pos] and extra["role"] != additions[pos]["role"]:
                    additions[pos] = None
                outcomes["duplicate_position"] += 1
            else:
                additions[pos] = extra
                outcomes["new_position"] += 1
    return [x for x in additions.values() if x], outcomes


def run(archive, sqlite, claims, cas, manifest, display):
    with tarfile.open(archive) as source:
        rows = [
            json.loads(line)
            for line in gzip.decompress(source.extractfile("labeled_instances.jsonl.gz").read()).splitlines()
        ]
    observations = raw_positions(sqlite)
    links = [(v["source_sha256"], v["pdf_page"]) for v in observations]
    inputs = ContentStore(cas), json.loads(manifest.read_bytes()), json.loads(display.read_bytes())
    native, sqlite_reasons = train_hints(rows, observations, *inputs)
    assert sum(sqlite_reasons.values()) == len(observations)
    data = claims.read_bytes()
    if data.startswith(b"\x1f\x8b"):
        data = gzip.decompress(data)
    hints = [o for project in json.loads(data)["projects"] for o in project.get("observations", ())]
    extra, reasons = train_hints(rows + native, hints, *inputs)
    assert sum(reasons.values()) == len(hints)
    extended = rows + native + extra
    result = {
        "inputs": {p.name: sha256(p.read_bytes()).hexdigest() for p in (manifest, display, sqlite)},
        "sqlite_dispositions": sqlite_reasons,
        "sqlite_new_labels": len(native),
        "sqlite_anchors": len(links),
        "sqlite_positions_sha256": fingerprint(links),
        "claims_sha256": sha256(data).hexdigest(),
        "archive_sha256": sha256(archive.read_bytes()).hexdigest(),
        "claims": len(hints),
        "dispositions": reasons,
        "new_labels": len(extra),
        "split": audit_partitions(extended),
        "shadow_only": True,
        "experiments": {},
    }
    for name, train in (("base", rows), ("sqlite", rows + native), ("augmented", extended)):
        model = fit_model(train)
        _, answers = evaluate(model, train)
        tests = [a for a in answers if a["task"] == "COLUMN"]
        scored = {}
        for mode in ("rules", "model", "rules_then_model", "agreement"):
            predictions = []
            for item in tests:
                rule = item["rule_role"]
                predicted = (item["model"] or {}).get("role")
                choice = {
                    "rules": rule,
                    "model": predicted,
                    "rules_then_model": rule if rule not in (None, "OTHER") else predicted,
                    "agreement": rule if rule == predicted else None,
                }[mode]
                predictions.append(choice)
            scored[mode] = {
                "correct": sum(v == t["expected"] for v, t in zip(predictions, tests, strict=True)),
                "predicted": sum(v is not None for v in predictions),
                "total": len(tests),
            }
        result["experiments"][name] = {
            "train_columns": sum(a["task"] == "COLUMN" and a["partition"] == "TRAIN" for a in train),
            "training_columns_with_sqlite_page": sum(
                a["task"] == "COLUMN"
                and a["partition"] == "TRAIN"
                and (a["source_sha256"], a["physical_page"]) in links
                for a in train
            ),
            "model_sha256": fingerprint(model),
            "holdout_predictions": tests,
            "scores": scored,
        }
    return result


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for name in ("archive", "sqlite", "claims", "cas", "manifest", "display"):
        parser.add_argument("--" + name, type=Path, required=True)
    print(json.dumps(run(**vars(parser.parse_args())), sort_keys=True))
