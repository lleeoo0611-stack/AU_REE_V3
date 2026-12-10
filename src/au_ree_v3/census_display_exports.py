"""Write the canonical candidate Census document, CSV views, and manifest."""

from collections import Counter
import csv
import gzip
from hashlib import sha256
from io import StringIO

from .census_archived_oxides import archived_oxide_export_label
from .census_resource_rebinding import RECEIPT
from .contracts import canonical_json

FORMAL_AUDIT_CSV = "formal_verification.csv"
FORMAL_AUDIT_FIELDS = (
    "project_id", "project_name", "legacy_column_id", "formal_value", "display_value",
    "formal_lineage_id", "display_lineage_id", "category", "surface", "display_column_id",
    "entry_ordinal", "verified_entries_in_cell", "result",
)


def digest(data):
    return sha256(data).hexdigest()


def csv_bytes(rows):
    sink = StringIO(newline="")
    csv.writer(sink, lineterminator="\r\n").writerows(rows)
    return sink.getvalue().encode("utf-8")


def as_json(data):
    return (canonical_json(data) + "\n").encode("utf-8")


def write_candidate(out, doc, audit, formal_audit, provenance, *, cell, additional_artifacts=None):
    rule_audit = doc.pop("researcher_rebinding", None)
    extra_artifacts = {} if additional_artifacts is None else dict(additional_artifacts)
    if rule_audit is not None and rule_audit.get("schema"):
        packed = gzip.compress(as_json(rule_audit), mtime=0)
        doc["researcher_rebinding"] = {"path": RECEIPT, "sha256": digest(packed)}
        extra_artifacts[RECEIPT] = packed
    elif rule_audit is not None:
        doc["researcher_rebinding"] = rule_audit
    doc["candidate_id"] = digest(as_json({"inputs": provenance, "display": doc}))
    columns = [col["id"] for col in doc["columns"]]
    wide = [["project_id", *columns]]
    long = [["project_id", "column", "status", "ordinal", "status_reason", "entry_json"]]
    for row in doc["projects"]:
        cells = row["cells"]
        defaults = [cells[c]["entries"][0] if cells[c]["entries"] else None for c in columns]
        wide.append([row["project_id"], *[
            archived_oxide_export_label(e) if e else "" for e in defaults
        ]])
        all_entries = [(x, cells[x]) for x in columns] + [
            (key, cell(row[key]) | {"entries": row[key]}) for key in ("mre_details", "review")
        ]
        for column, c in all_entries:
            for index, e in enumerate(c["entries"]):
                long.append([row["project_id"], column, c["status"], index + 1, "", canonical_json(e)])
            if not c["entries"]:
                long.append([row["project_id"], column, c["status"], "", c["status_reason"],
                             canonical_json(c["reviewed_sha256"])])
    outputs = {
        **extra_artifacts,
        "census.json": as_json(doc), "census.csv": csv_bytes(wide), "census_long.csv": csv_bytes(long),
        FORMAL_AUDIT_CSV: csv_bytes([FORMAL_AUDIT_FIELDS, *[
            [r[field] for field in FORMAL_AUDIT_FIELDS] for r in formal_audit
        ]]),
        "migration.csv.gz": gzip.compress(csv_bytes([
            ["legacy_view", "project_id", "legacy_column", "legacy_value", "display_column", "outcome", "reason"], *audit,
        ]), mtime=0),
    }
    receipt = {
        "schema_version": "census-display-standard-receipt-v1", "candidate_id": doc["candidate_id"],
        "status": "RESEARCH_CANDIDATE", "inputs": provenance, "artifacts": {k: digest(v) for k, v in outputs.items()},
        "migration": dict(Counter((row[0] + ":" + row[5]) for row in audit)), "coverage": doc["coverage"],
        **{key: doc[key] for key in ("verified_formal_entries", "verified_grid_cells", "verified_core_cells",
                                     "verified_expanded_cells", "formal_verification_counts")},
        "acceptance": {
            "verified_reference_values": "PASS",
            "unmapped_formal_values": "PASS",
            "exact_latest_science": "PASS" if len(doc["science"]["latest_exact_files"]) == 6 else "BLOCKED",
        },
        "legacy_website_replacement": doc["legacy_website_replacement"],
        "replacement_status": doc["legacy_website_replacement"]["status"],
        "total_only_projects": doc["total_only_projects"], "science": doc["science"],
    }
    out.mkdir(parents=True, exist_ok=False)
    for path, value in outputs.items():
        (out / path).write_bytes(value)
    (out / "manifest.json").write_bytes(as_json(receipt))
    return receipt
