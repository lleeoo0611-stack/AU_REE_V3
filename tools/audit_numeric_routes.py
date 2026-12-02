"""Assess fixed Census numeric routes from exact candidate and formal build artifacts."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from au_ree_v3.native_table_work import recovered_cohort_records
from au_ree_v3.numeric_routes import assess_numeric_routes
from au_ree_v3.research_delta import ResearchBuild


def _digest(data):
    return sha256(data).hexdigest()


def _read_json(path):
    data = path.read_bytes()
    return json.loads(data), _digest(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--display", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    queue, queue_sha = _read_json(args.queue)
    database = args.database.read_bytes()
    receipt, receipt_sha = _read_json(args.display / "display_package_receipt.json")
    display_path = args.display / "census_display.json"
    display, display_sha = _read_json(display_path)
    build = ResearchBuild.load(args.build)
    database_sha = _digest(database)
    if (receipt["status"] != "PASS" or receipt["build_receipt_sha256"] != build.receipt_sha
            or receipt["files"][display_path.name] != display_sha or receipt["release_id"] != display["release_id"]
            or receipt["input_files"]["historical_cohort_sqlite"] != database_sha
            or receipt["statement_relationships"]["database_sha256"] != database_sha):
        raise ValueError("Numeric routes require the exact verified display, build and candidate SQLite artifacts")
    rows = {row["candidate_id"]: row for row in recovered_cohort_records(database)}
    output = assess_numeric_routes(queue, rows, build, relationships=receipt["statement_relationships"],
                                   displayed=display["review_only"])
    output["input_sha256"] = {"queue": queue_sha, "display_receipt": receipt_sha, "display": display_sha}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(output["coverage"], sort_keys=True))


if __name__ == "__main__":
    main()
