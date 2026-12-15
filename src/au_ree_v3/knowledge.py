"""Persistent research graph traversal. Connectivity never confers research eligibility."""

import json
import re

from .research_graph import anchor, edge, insert, key, node


SCHEMA = (
    """CREATE TABLE edition_relation (
        relationship_id TEXT PRIMARY KEY,
        edge_id TEXT NOT NULL UNIQUE REFERENCES graph_edge(id),
        project_id TEXT NOT NULL REFERENCES graph_node(id),
        project_name TEXT NOT NULL,
        issuer TEXT,
        report TEXT NOT NULL REFERENCES document_version(sha256),
        report_day TEXT,
        original TEXT REFERENCES document_version(sha256),
        original_day TEXT,
        estimate TEXT REFERENCES graph_node(id),
        relation TEXT NOT NULL,
        witness_hash TEXT NOT NULL CHECK(length(witness_hash)=64),
        witness TEXT NOT NULL CHECK(json_valid(witness)),
        fields TEXT NOT NULL CHECK(json_type(fields)='array'),
        projection_allowed INTEGER NOT NULL CHECK(projection_allowed=0)
    ) STRICT""",
    "CREATE INDEX edition_by_project ON edition_relation(project_id,report_day)",
    "CREATE INDEX edition_by_report ON edition_relation(report,project_id)",
    "CREATE INDEX edition_by_origin ON edition_relation(original,project_id)",
    """CREATE VIEW graph_relation AS
       SELECT e.*,a.sha256,a.page,a.locator,a.quote,
              r.relationship_id,r.relation AS archived_relation,r.project_id,
              r.report,r.report_day,r.original,r.original_day,r.estimate
       FROM graph_edge e LEFT JOIN evidence_anchor a ON e.anchor_id=a.id
       LEFT JOIN edition_relation r ON r.edge_id=e.id""",
    """CREATE VIEW project_estimate AS
       SELECT p.subject_id AS project_id,p.object_id AS estimate_id,
              s.object_id AS statement_id,
              CASE WHEN s.status='conflict' THEN 'conflict' ELSE p.status END AS status,
              p.eligible AND coalesce(s.eligible,0) AS eligible,p.rule,p.version,
              s.anchor_id, s.valid_from
       FROM (SELECT DISTINCT subject_id,object_id,status,eligible,rule,version
             FROM graph_edge WHERE relation='HAS_ESTIMATE') p
       LEFT JOIN graph_edge s ON s.subject_id=p.object_id AND s.relation='HAS_STATEMENT'""",
)


def _lineage(reverse=False):
    before, after = ("object_id", "subject_id") if reverse else ("subject_id", "object_id")
    # UNION on the identifier alone terminates even with shared inputs and erroneous cycles.
    return f"""WITH RECURSIVE path(id) AS (
        SELECT :key
        UNION SELECT e.{after} FROM graph_edge e JOIN path ON e.{before}=path.id
        WHERE e.relation='DERIVED_FROM' AND e.status!='conflict'
    ) """


QUERIES = {
    "history": """SELECT p.project_id,p.estimate_id,p.statement_id,p.status,p.eligible,p.rule,p.version,
                    n.name AS scope,min(p.valid_from) AS valid_from,min(d.published_at) AS published_at,
                    json_group_array(DISTINCT json_object(
                      'anchor_id',p.anchor_id,'sha256',a.sha256,'page',a.page,'locator',a.locator,
                      'category',f.category,'cutoff',f.cutoff,'effective_date',f.effective_date
                    )) AS evidence
                   FROM project_estimate p JOIN graph_node n ON n.id=p.estimate_id
                   LEFT JOIN evidence_anchor a ON a.id=p.anchor_id
                   LEFT JOIN document_version d ON d.sha256=a.sha256
                   LEFT JOIN fact f ON f.project_id=p.project_id AND f.statement_id=p.statement_id
                       AND f.anchor_id=p.anchor_id
                   WHERE p.project_id=:key
                   GROUP BY p.project_id,p.estimate_id,p.statement_id,p.status,p.eligible,p.rule,p.version
                   ORDER BY valid_from,published_at,p.estimate_id,p.statement_id""",
    "deposit": """SELECT DISTINCT f.* FROM fact f JOIN graph_node n ON n.id=:key
                   LEFT JOIN graph_edge g ON g.object_id=f.id AND g.subject_id=n.id
                       AND g.relation='HAS_OBSERVATION' AND g.status!='conflict'
                   WHERE n.kind='Deposit' AND (f.subject_id=n.id OR g.id IS NOT NULL)
                   ORDER BY f.id""",
    "evidence": _lineage() + """
        SELECT DISTINCT f.id AS fact_id,f.project_id,f.quantity,f.value,f.unit,f.status,
               f.statement_id,a.id AS anchor_id,a.sha256,a.page,a.locator,a.quote,a.metadata,
               f.origin,json_extract(f.metadata,'$.binding') AS table_binding,
               d.title,d.url,d.published_at,d.cas_path,d.integrity
        FROM path p JOIN fact f ON f.id=p.id LEFT JOIN evidence_anchor a
          ON a.id=f.anchor_id OR a.id IN (
            SELECT v.anchor_id FROM graph_edge e JOIN edge_evidence v ON v.edge_id=e.id
            WHERE e.subject_id=f.id AND e.relation IN ('REPORTED_IN','SUPPORTED_BY'))
        LEFT JOIN document_version d ON d.sha256=a.sha256
        ORDER BY f.id,a.id""",
    "upstream": _lineage() + """
        SELECT n.id,n.kind,n.name,f.quantity,f.value,f.unit,f.status,f.anchor_id,
               e.subject_id AS output_id,e.rule,e.version,e.metadata
        FROM path p JOIN graph_node n ON n.id=p.id LEFT JOIN fact f ON f.id=p.id
        JOIN graph_edge e ON e.object_id=p.id AND e.relation='DERIVED_FROM'
            AND e.status!='conflict' AND e.subject_id IN path
        WHERE p.id!=:key ORDER BY n.id,e.subject_id,e.id""",
    "projects": """SELECT DISTINCT n.id AS project_id,n.name FROM graph_node n JOIN (
          SELECT project_id FROM document_provenance WHERE sha256=:key
          UNION SELECT project_id FROM edition_relation WHERE report=:key OR original=:key
          UNION SELECT f.project_id FROM fact f JOIN evidence_anchor a ON a.id=f.anchor_id
              WHERE a.sha256=:key
          UNION SELECT f.project_id FROM fact f JOIN graph_edge e ON e.subject_id=f.id
              WHERE e.relation IN ('REPORTED_IN','SUPPORTED_BY') AND e.object_id=:key
        ) x ON x.project_id=n.id WHERE n.kind='Project' ORDER BY n.id""",
    "versions": """WITH RECURSIVE family(id) AS (
          SELECT :key UNION SELECT estimate_id FROM project_estimate WHERE statement_id=:key
          UNION SELECT statement_id FROM project_estimate WHERE estimate_id=:key
          UNION SELECT subject_id FROM graph_edge WHERE relation='REPORTED_IN' AND object_id=:key
          UNION SELECT e.subject_id FROM graph_edge e JOIN family f ON f.id=e.object_id
              WHERE e.relation IN ('RESTATES','SUPERSEDES') AND e.status='verified'
          UNION SELECT e.object_id FROM graph_edge e JOIN family f ON f.id=e.subject_id
              WHERE e.relation IN ('RESTATES','SUPERSEDES') AND e.status='verified'
        ) SELECT * FROM graph_relation
          WHERE relation IN ('REFERENCES','RESTATES','SUPERSEDES') AND
                (subject_id IN family OR object_id IN family OR report=:key OR original=:key)
          ORDER BY report_day,id""",
    "conflicts": """SELECT e.*,a.sha256 AS witness_sha,a.page AS witness_page,
                       a.locator AS witness_locator,a.quote AS witness_quote
        FROM graph_relation e LEFT JOIN edge_evidence v ON v.edge_id=e.id AND v.anchor_id!=e.anchor_id
        LEFT JOIN evidence_anchor a ON a.id=v.anchor_id
        WHERE (e.status='conflict' OR e.relation='CONFLICTS_WITH')
          AND (:key IN (e.project_id,e.subject_id,e.object_id,e.report,e.original)
               OR EXISTS (SELECT 1 FROM fact f
                          WHERE f.project_id=:key AND f.id IN (e.subject_id,e.object_id)))
        ORDER BY e.id,a.id""",
    "downstream": _lineage(True) + """
        SELECT i.project_id,i.indicator,i.fact_id,i.status,i.reason
        FROM path p JOIN indicator_result i ON i.fact_id=p.id
        UNION SELECT d.project_id,d.code,l.fact_id,d.state,d.reason
        FROM path p JOIN decision_lineage l ON p.id=l.fact_id
        JOIN decision_matrix d USING(project_id,code)
        ORDER BY 1,2,3""",
    "missing": """SELECT t.project_id,t.indicator,req.value AS missing,t.available,
                      t.transformation,t.downstream,t.state,t.stop_rule
                   FROM research_task t JOIN json_each(t.required) req
                   WHERE t.active=1 AND (:key IN (t.project_id,t.indicator,t.id))
                     AND NOT EXISTS (SELECT 1 FROM json_each(t.available) a WHERE a.value=req.value)
                   ORDER BY t.project_id,t.indicator,t.id,req.key""",
    "eligibility": """SELECT d.project_id,d.code,d.value,d.unit,d.version,d.state,d.reason,
                     (SELECT json_group_array(fact_id) FROM (
                        SELECT fact_id FROM decision_lineage l WHERE l.project_id=d.project_id
                        AND l.code=d.code ORDER BY fact_id)) AS fact_ids,
                     (SELECT json_group_array(json_object(
                        'panel',panel,'method',method,'scenario',scenario,'rank',rank)) FROM (
                        SELECT r.panel,r.method,r.scenario,r.rank FROM decision_weight w
                        JOIN ranking_result r ON r.panel=w.panel AND r.scenario=w.scenario
                        WHERE r.project_id=d.project_id AND w.code=d.code AND d.state='COMPARABLE'
                        ORDER BY r.panel,r.method,r.scenario)) AS rankings
                    FROM decision_matrix d WHERE d.project_id=:key ORDER BY d.code""",
}


def _rows(cursor):
    keys = [d[0] for d in cursor.description]
    return [dict(zip(keys, row, strict=True)) for row in cursor]


def query(db, operation, key):
    """Run a bound, read-only traversal by native ID. 'projects' takes a document SHA."""
    if operation not in QUERIES:
        raise ValueError(f"Unknown graph operation: {operation}")
    return _rows(db.execute(QUERIES[operation], {"key": key}))


def edges(db, key, reverse=False):
    column = "object_id" if reverse else "subject_id"
    return _rows(db.execute(f"SELECT * FROM graph_relation WHERE {column}=? ORDER BY id", (key,)))


def _panel(db, f):
    """Keep scoped native caption mentions separate even when reports repeat their titles."""
    if not f["sha256"] or not f["caption"] or not f["anchor_id"]:
        return None
    spans = json.loads(f["caption"])
    if not isinstance(spans, list) or not spans:
        return None
    if not all(isinstance(s, dict) and s.get("text") and s.get("physical_page") and s.get("locator") for s in spans):
        return None
    title = " ".join(span["text"] for span in spans)
    if not re.search(r"\bmineral resources?\b", title, re.I) or re.search(r"\b(reserves?|targets?)\b", title, re.I):
        return None
    statement = node(db, key("caption", f["project_id"], f["sha256"], spans), "ResourceStatement", title)
    for s in spans:
        aid = anchor(db, f["sha256"], s["physical_page"], s["locator"], s["text"])
        edge(db, statement, "REPORTED_IN", f["sha256"], anchor_id=aid, rule="scoped-table-title")
    return statement


def _scope(db, f, proof):
    """An explicit statement remains its own edition unless correspondence has separate proof."""
    pid, statement = f["project_id"], f["statement_id"] or _panel(db, f)
    if not statement:
        # Scope alone is a candidate, never permission to attach another observation.
        if f["quantity"] != "mre_scope" or not f["anchor_id"]:
            return
        statement = node(db, key("scope-statement", pid, f["id"]), "ResourceStatement", f["value"])
    estimate = node(db, key("statement-estimate", pid, statement), "ResourceEstimate", f["scope"])
    edge(db, pid, "HAS_ESTIMATE", estimate, **proof)
    edge(db, estimate, "HAS_STATEMENT", statement, valid_from=f["effective_date"] or None, **proof)
    edge(db, statement, "HAS_OBSERVATION", f["id"], **proof)
    if f["scope"]:
        scope = node(db, key("scope", pid, statement, f["scope"]), "ResourceScope", f["scope"])
        edge(db, scope, "PART_OF", statement, **proof)
    if f["sha256"]:
        edge(db, statement, "REPORTED_IN", f["sha256"], **proof)
        insert(db, "node_version", node_id=estimate, version=key(statement, f["sha256"], f["effective_date"]),
               valid_from=f["effective_date"], metadata={"sha256": f["sha256"], "statement": statement})


_ENTITY_QUANTITIES = {
    "developer": "Company", "tenements": "Tenement", "deposit_type": "DepositType",
    "geological_setting": "GeologicalSetting", "mineral_mention": "Mineral",
    "product": "Product", "processing_facility": "ProcessingFacility", "process_mention": "Process",
}


def _entities(f):
    if kind := _ENTITY_QUANTITIES.get(f["quantity"]):
        yield kind, f["value"]
    if f["quantity"] == "coordinates" and f["native_name"]:
        if f["geometry_role"] == "OFFICIAL_MINE_POINT":
            yield "Mine", f["native_name"]
        elif f["geometry_role"] == "OFFICIAL_DEPOSIT_POINT":
            yield "Deposit", f["native_name"]
    if f["deposit_scope"] and f["deposit_scope"] in (f["quote"] or ""):
        yield "Deposit", f["deposit_scope"]


def index_facts(db):
    """Refresh per-project mention and statement edges without ownership or eligibility inference."""
    before = db.total_changes
    facts = _rows(db.execute("""
        SELECT f.id,f.project_id,f.quantity,f.value,f.statement_id,f.scope,f.category,
               f.effective_date,f.anchor_id,f.status,a.sha256,a.quote,
               json_extract(f.metadata,'$.geometry_role') AS geometry_role,
               CASE WHEN EXISTS(SELECT 1 FROM read_fact r WHERE r.fact_id=f.id AND r.scope_match=1)
                    THEN json_extract(f.metadata,'$.binding.caption_anchors') END AS caption,
               coalesce(json_extract(a.metadata,'$.native_name'),
                        json_extract(f.metadata,'$.native_name')) AS native_name,
               json_extract(a.metadata,'$.deposit_scope') AS deposit_scope
        FROM fact f LEFT JOIN evidence_anchor a ON a.id=f.anchor_id
        WHERE f.status NOT IN ('experimental','model')
          AND f.subject_id=f.project_id
          AND (f.statement_id IS NOT NULL OR caption IS NOT NULL OR f.quantity IN
             ('mre_scope','coordinates','developer','tenements','deposit_type','geological_setting',
              'mineral_mention','product','processing_facility','process_mention') OR json_extract(a.metadata,'$.deposit_scope') IS NOT NULL)
        ORDER BY f.id"""))
    for f in facts:
        pid = f["project_id"]
        proof = dict(rule="explicit-entity-mention", anchor_id=f["anchor_id"],
                     status="conflict" if f["status"] == "conflict" else "candidate")
        if f["quantity"] not in ("product", "forecast_annual_output", "planned_start"):
            _scope(db, f, proof)
        for kind, label in _entities(f):
            entity = node(db, key("mention", pid, kind, label), kind, label)
            edge(db, entity, "HAS_OBSERVATION", f["id"], **proof)
            if kind == "Deposit":
                edge(db, pid, "HAS_DEPOSIT", entity, **proof)
            elif kind == "Mineral":
                edge(db, pid, "HAS_MINERAL", entity, **proof)
    return db.total_changes - before
