"""SQLite decision work products. Inputs are immutable Store contracts, never a projection."""

SCHEMA = (
    """CREATE TABLE decision_snapshot(
        snapshot TEXT NOT NULL PRIMARY KEY, manifest TEXT NOT NULL, total INTEGER NOT NULL,
        selected INTEGER NOT NULL CHECK(selected>0 AND selected<=total))""",
    """CREATE TABLE decision_reference(
        project_id TEXT NOT NULL PRIMARY KEY REFERENCES graph_node,
        formal_id TEXT NOT NULL UNIQUE REFERENCES fact)""",
    """CREATE TABLE decision_binding(
        fact_id TEXT NOT NULL PRIMARY KEY REFERENCES fact,
        validation_id TEXT NOT NULL UNIQUE REFERENCES validations,
        snapshot TEXT NOT NULL, selection_rule TEXT,
        replay_status TEXT NOT NULL, validation_sha TEXT NOT NULL)""",
    """CREATE TABLE decision_inventory(
        project_id TEXT PRIMARY KEY NOT NULL REFERENCES graph_node,
        ore_id TEXT NOT NULL REFERENCES fact, grade_id TEXT NOT NULL REFERENCES fact,
        reported_id TEXT REFERENCES fact, formal_id TEXT NOT NULL REFERENCES fact,
        computed_kt TEXT NOT NULL, inventory_kt TEXT NOT NULL,
        method TEXT NOT NULL, formula_version TEXT NOT NULL)""",
    """CREATE TABLE decision_criterion(
        code TEXT PRIMARY KEY NOT NULL, version TEXT NOT NULL,
        unit TEXT NOT NULL, definition TEXT NOT NULL CHECK(json_valid(definition)))""",
    """CREATE TABLE decision_matrix(
        project_id TEXT NOT NULL REFERENCES graph_node, code TEXT NOT NULL REFERENCES decision_criterion,
        value TEXT, unit TEXT, utility REAL, state TEXT NOT NULL, reason TEXT NOT NULL,
        version TEXT NOT NULL, context TEXT NOT NULL CHECK(json_valid(context)),
        PRIMARY KEY(project_id,code),
        CHECK((state='COMPARABLE' AND value IS NOT NULL AND utility BETWEEN 0 AND 1)
           OR (state='UNKNOWN' AND value IS NULL AND utility IS NULL)))""",
    """CREATE TABLE decision_lineage(
        project_id TEXT NOT NULL, code TEXT NOT NULL, fact_id TEXT NOT NULL REFERENCES fact,
        PRIMARY KEY(project_id,code,fact_id),
        FOREIGN KEY(project_id,code) REFERENCES decision_matrix ON DELETE CASCADE)""",
    "CREATE INDEX decision_impact ON decision_lineage(fact_id)",
    """CREATE TABLE decision_weight(
        panel TEXT NOT NULL, scenario TEXT NOT NULL, code TEXT NOT NULL REFERENCES decision_criterion,
        weight REAL NOT NULL CHECK(weight BETWEEN 0 AND 1), version TEXT NOT NULL,
        PRIMARY KEY(panel,scenario,code))""",
    """CREATE TABLE decision_panel(
        panel TEXT NOT NULL, scenario TEXT NOT NULL, cohort_count INTEGER NOT NULL,
        min_count INTEGER NOT NULL, status TEXT NOT NULL, point_version TEXT NOT NULL,
        sensitivity_version TEXT NOT NULL, PRIMARY KEY(panel,scenario))""",
    """CREATE TABLE ranking_result(
        panel TEXT NOT NULL, scenario TEXT NOT NULL, method TEXT NOT NULL,
        project_id TEXT NOT NULL REFERENCES graph_node, score REAL NOT NULL, rank REAL NOT NULL,
        PRIMARY KEY(panel,scenario,method,project_id),
        FOREIGN KEY(panel,scenario) REFERENCES decision_panel ON DELETE CASCADE)""",
    """CREATE TABLE sensitivity_result(
        panel TEXT NOT NULL, scenario TEXT NOT NULL, change_type TEXT NOT NULL, removed TEXT NOT NULL,
        project_id TEXT NOT NULL REFERENCES graph_node, metadata TEXT NOT NULL CHECK(json_valid(metadata)),
        PRIMARY KEY(panel,scenario,change_type,removed,project_id),
        FOREIGN KEY(panel,scenario) REFERENCES decision_panel ON DELETE CASCADE)""",
)
