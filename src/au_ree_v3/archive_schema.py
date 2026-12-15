"""Reversible import provenance. Live research never requires a display grid."""

SCHEMA = (
    """CREATE TABLE archive_batch(
        batch_id TEXT PRIMARY KEY NOT NULL,
        cutoff TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
        formal_sha256 TEXT NOT NULL, corpus_sha256 TEXT NOT NULL,
        header TEXT NOT NULL CHECK(json_valid(header))
    )""",
    """CREATE TABLE archive_project(
        batch_id TEXT NOT NULL REFERENCES archive_batch,
        project_id TEXT NOT NULL REFERENCES graph_node,
        ordinal INTEGER NOT NULL CHECK(ordinal>=0), name TEXT NOT NULL,
        metadata TEXT NOT NULL CHECK(json_valid(metadata)),
        PRIMARY KEY(batch_id,project_id), UNIQUE(batch_id,ordinal)
    )""",
    """CREATE TABLE archive_capture(
        batch_id TEXT NOT NULL REFERENCES archive_batch,
        ordinal INTEGER NOT NULL CHECK(ordinal>=0),
        sha256 TEXT NOT NULL REFERENCES document_version,
        receipt_id TEXT NOT NULL, url TEXT NOT NULL, final_url TEXT NOT NULL,
        publication_date TEXT, public_by TEXT, acquired_at TEXT, reacquired_at TEXT,
        decision_id TEXT NOT NULL, cutoff TEXT NOT NULL, policy TEXT NOT NULL,
        status TEXT NOT NULL, reason TEXT NOT NULL,
        metadata TEXT NOT NULL CHECK(json_valid(metadata)),
        PRIMARY KEY(batch_id,ordinal)
    )""",
    "CREATE INDEX capture_lookup ON archive_capture(sha256,receipt_id)",
    """CREATE TABLE archive_disposition(
        batch_id TEXT NOT NULL, project_id TEXT NOT NULL, field TEXT NOT NULL,
        status TEXT NOT NULL, reason TEXT, metadata TEXT NOT NULL CHECK(json_valid(metadata)),
        PRIMARY KEY(batch_id,project_id,field),
        FOREIGN KEY(batch_id,project_id) REFERENCES archive_project
    )""",
    """CREATE TABLE archive_entry(
        fact_id TEXT PRIMARY KEY NOT NULL REFERENCES fact,
        batch_id TEXT NOT NULL, project_id TEXT NOT NULL,
        section TEXT NOT NULL CHECK(section IN ('cells','mre_details','disclosure_details','review')),
        field TEXT NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal>=0),
        formal_variable TEXT, raw_value TEXT NOT NULL, raw_unit TEXT NOT NULL,
        statement_date TEXT NOT NULL, formula_id TEXT, formula_sha256 TEXT, temporal_decision_id TEXT,
        published_at TEXT, url TEXT, entry_sha256 TEXT NOT NULL,
        evidence_fields TEXT NOT NULL CHECK(json_valid(evidence_fields)),
        evidence_extra TEXT NOT NULL CHECK(json_valid(evidence_extra)),
        FOREIGN KEY(batch_id,project_id) REFERENCES archive_project,
        UNIQUE(batch_id,project_id,section,field,ordinal),
        UNIQUE(batch_id,project_id,formal_variable)
    )""",
    "CREATE INDEX archive_science ON archive_entry(project_id,formal_variable)",
    """CREATE TABLE archive_operand(
        fact_id TEXT NOT NULL REFERENCES archive_entry, kind TEXT NOT NULL,
        ordinal INTEGER NOT NULL CHECK(ordinal>=0), input_id TEXT NOT NULL,
        input_fact_id TEXT REFERENCES fact,
        PRIMARY KEY(fact_id,kind,ordinal), CHECK(input_fact_id<>fact_id)
    )""",
    "CREATE INDEX archive_input ON archive_operand(input_fact_id)",
    """CREATE TABLE archive_review(
        batch_id TEXT NOT NULL, project_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
        legacy_id TEXT NOT NULL, outcome TEXT NOT NULL, reason TEXT NOT NULL,
        value TEXT NOT NULL, view TEXT NOT NULL,
        PRIMARY KEY(batch_id,project_id,ordinal),
        FOREIGN KEY(batch_id,project_id) REFERENCES archive_project
    )""",
)
