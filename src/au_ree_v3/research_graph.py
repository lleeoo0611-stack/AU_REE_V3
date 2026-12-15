"""Typed, evidence-backed extensions to Store. Importers and native readers share one writer."""

from decimal import Decimal, InvalidOperation
from functools import lru_cache
import hashlib
import json
import re
import sqlite3

from .contracts import ContractViolation


RELATIONS = (
    "OWNS", "OPERATES", "CONTAINS", "PART_OF", "HAS_DEPOSIT", "HAS_ESTIMATE",
    "HAS_STATEMENT", "HAS_MATERIAL", "HAS_MINERAL", "HAS_OBSERVATION", "REPORTED_IN",
    "SUPPORTED_BY", "DERIVED_FROM", "REFERENCES", "RESTATES", "SUPERSEDES",
    "CONFLICTS_WITH", "INPUT_TO", "OUTPUT_OF", "TRANSFORMS_TO", "COMPARABLE_WITH",
)

SCHEMA = (
    """CREATE TABLE graph_node(
        id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL CHECK(length(kind)>0), name TEXT NOT NULL)""",
    "CREATE INDEX node_kind ON graph_node(kind, name)",
    """CREATE TABLE node_alias(
        node_id TEXT NOT NULL REFERENCES graph_node, alias TEXT NOT NULL, source_sha TEXT REFERENCES document_version,
        PRIMARY KEY(node_id,alias,source_sha))""",
    "CREATE UNIQUE INDEX alias_key ON node_alias(node_id,alias,ifnull(source_sha,''))",
    "CREATE INDEX node_by_alias ON node_alias(alias COLLATE NOCASE)",
    """CREATE TABLE node_version(
        node_id TEXT NOT NULL REFERENCES graph_node, version TEXT NOT NULL, valid_from TEXT,
        valid_to TEXT, metadata TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metadata)),
        CHECK(valid_to>=valid_from), PRIMARY KEY(node_id,version))""",
    """CREATE TABLE document_version(
        sha256 TEXT PRIMARY KEY NOT NULL REFERENCES graph_node CHECK(length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
        document_id TEXT, title TEXT, url TEXT, published_at TEXT, acquired_at TEXT,
        pages INTEGER CHECK(pages IS NULL OR (pages>0 AND typeof(pages)='integer')), cas_path TEXT,
        integrity TEXT NOT NULL DEFAULT 'unconfirmed', media_type TEXT)""",
    "CREATE INDEX publication_order ON document_version(document_id,published_at)",
    """CREATE TABLE document_provenance(
        sha256 TEXT NOT NULL REFERENCES document_version, receipt_id TEXT NOT NULL,
        project_id TEXT REFERENCES graph_node, temporal_status TEXT NOT NULL,
        metadata TEXT DEFAULT '{}' CHECK(json_valid(metadata)), PRIMARY KEY(sha256,receipt_id,project_id))""",
    "CREATE UNIQUE INDEX source_trace ON document_provenance(sha256,receipt_id,ifnull(project_id,''))",
    "CREATE INDEX project_sources ON document_provenance(project_id,sha256)",
    """CREATE TABLE evidence_anchor(
        id TEXT PRIMARY KEY NOT NULL, sha256 TEXT REFERENCES document_version,
        page INTEGER CHECK(page IS NULL OR (page>0 AND typeof(page)='integer')), locator TEXT, quote TEXT,
        metadata TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metadata)))""",
    "CREATE INDEX anchors_in_document ON evidence_anchor(sha256,page)",
    """CREATE TABLE fact(
        id TEXT PRIMARY KEY NOT NULL REFERENCES graph_node, project_id TEXT NOT NULL REFERENCES graph_node,
        subject_id TEXT NOT NULL REFERENCES graph_node, quantity TEXT NOT NULL CHECK(length(quantity)>0),
        value TEXT NOT NULL, unit TEXT, numeric_value TEXT, normalized_value TEXT, normalized_unit TEXT,
        statement_id TEXT REFERENCES graph_node, scope TEXT, material TEXT, basis TEXT, species TEXT, category TEXT,
        cutoff TEXT, effective_date TEXT, precision TEXT, uncertainty TEXT,
        anchor_id TEXT REFERENCES evidence_anchor, status TEXT NOT NULL
        CHECK(status IN ('formal','verified','candidate','experimental','model','conflict')),
        origin TEXT NOT NULL, lineage_id TEXT, metadata TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metadata)))""",
    "CREATE INDEX facts_for_project ON fact(project_id,quantity,status)",
    "CREATE INDEX facts_for_subject ON fact(subject_id,quantity)",
    "CREATE INDEX facts_for_statement ON fact(statement_id,quantity,category)",
    "CREATE INDEX facts_by_proof ON fact(anchor_id)",
    "CREATE INDEX facts_by_lineage ON fact(lineage_id)",
    """CREATE TABLE fact_validation(
        fact_id TEXT NOT NULL REFERENCES fact, purpose TEXT NOT NULL, rule TEXT NOT NULL, version TEXT NOT NULL,
        status TEXT NOT NULL, reason TEXT, metadata TEXT DEFAULT '{}' CHECK(json_valid(metadata)),
        PRIMARY KEY(fact_id,purpose,rule,version))""",
    """CREATE TABLE graph_edge(
        id TEXT NOT NULL PRIMARY KEY, subject_id TEXT NOT NULL REFERENCES graph_node,
        relation TEXT NOT NULL CHECK(relation IN %s), object_id TEXT NOT NULL REFERENCES graph_node,
        anchor_id TEXT REFERENCES evidence_anchor, valid_from TEXT, valid_to TEXT, rule TEXT NOT NULL,
        version TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('candidate','verified','conflict')),
        eligible INTEGER NOT NULL CHECK(eligible IN (0,1)), metadata TEXT DEFAULT '{}' CHECK(json_valid(metadata)),
        CHECK(valid_to>=valid_from), CHECK(eligible=0 OR (status='verified' AND anchor_id IS NOT NULL)),
        CHECK(relation!='CONFLICTS_WITH' OR (eligible=0 AND status='conflict')),
        CHECK(relation!='REFERENCES' OR eligible=0))""" % (RELATIONS,),
    "CREATE INDEX forward_edges ON graph_edge(subject_id,relation,object_id)",
    "CREATE INDEX reverse_edges ON graph_edge(object_id,relation,subject_id)",
    """CREATE TABLE edge_evidence(
        edge_id TEXT NOT NULL REFERENCES graph_edge, anchor_id TEXT NOT NULL REFERENCES evidence_anchor,
        PRIMARY KEY(edge_id,anchor_id))""",
    """CREATE TABLE edge_validation(
        edge_id TEXT NOT NULL REFERENCES graph_edge, purpose TEXT NOT NULL, rule TEXT NOT NULL,
        version TEXT NOT NULL, status TEXT NOT NULL, reason TEXT, PRIMARY KEY(edge_id,purpose,rule,version))""",
    """CREATE VIEW observation_evidence AS
        SELECT f.*,a.sha256,a.page,a.locator,a.quote,d.published_at,d.url,d.integrity
        FROM fact f LEFT JOIN evidence_anchor a ON a.id=f.anchor_id
        LEFT JOIN document_version d ON d.sha256=a.sha256""",
    """CREATE VIEW relationship_proof AS
        SELECT g.*,a.sha256,a.page,a.locator,a.quote
        FROM graph_edge g LEFT JOIN edge_evidence e ON e.edge_id=g.id
        LEFT JOIN evidence_anchor a ON a.id=coalesce(e.anchor_id,g.anchor_id)""",
)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def key(*parts):
    return hashlib.sha256(encode(parts).encode()).hexdigest()


def sql_value(value):
    if isinstance(value, (dict, list, tuple)):
        return encode(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("non-finite decimal")
        return str(value)
    return value


@lru_cache(maxsize=256)
def _insert_statement(table, names):
    if not all(re.fullmatch(r"[A-Za-z][a-zA-Z0-9_]*", n) for n in (table, *names)):
        raise ValueError("invalid SQL identifier")
    return f'INSERT INTO "{table}" ({",".join(names)}) VALUES ({",".join("?" for _ in names)}) ON CONFLICT DO NOTHING'


def insert(db, table, **fields):
    """Allow an exact replay only. IS also compares nullable keys and applies SQLite column affinity."""
    if not db.in_transaction:
        raise RuntimeError("research writes require a Store transaction")
    params = tuple(map(sql_value, fields.values()))
    statement = _insert_statement(table, tuple(fields))
    if db.execute(statement, params).rowcount:
        return True
    where = " AND ".join(f'"{k}" IS ?' for k in fields)
    if db.execute(f'SELECT 1 FROM "{table}" WHERE {where}', params).fetchone() is None:
        raise ContractViolation(f"immutable {table} identity conflict")
    return False


def node(db, id, kind, name=None):
    if not isinstance(id, str) or not id.strip():
        raise ValueError("missing entity identifier")
    row = db.execute("SELECT kind FROM graph_node WHERE id=?", (id,)).fetchone()
    if row is None:
        insert(db, "graph_node", id=id, kind=kind, name=name or id)
    elif row[0] != kind:
        raise ContractViolation("entity kind mismatch")
    return id


def document(db, sha256, **fields):
    node(db, sha256, "DocumentVersion", fields.get("title"))
    insert(db, "document_version", sha256=sha256, **fields)
    return sha256


def anchor(db, sha256, page=None, locator=None, quote=None, metadata=None):
    if sha256:
        document(db, sha256)
        total, = db.execute("SELECT pages FROM document_version WHERE sha256=?", (sha256,)).fetchone()
        if total and page is not None and int(page) > total:
            raise ContractViolation("page exceeds registered original")
    data = dict(sha256=sha256, page=page, locator=locator, quote=quote, metadata=metadata or {})
    ident = key("anchor", data)
    insert(db, "evidence_anchor", id=ident, **data)
    return ident


def edge(db, subject_id, relation, object_id, *, anchor_id=None, rule, version="1",
         status="candidate", eligible=False, **fields):
    data = dict(subject_id=subject_id, relation=relation, object_id=object_id,
                anchor_id=anchor_id, rule=rule, version=version, status=status, eligible=int(eligible), **fields)
    ident = data.pop("id", None) or key("relation", data)
    insert(db, "graph_edge", id=ident, **data)
    if anchor_id:
        insert(db, "edge_evidence", edge_id=ident, anchor_id=anchor_id)
    insert(db, "edge_validation", edge_id=ident, purpose="assertion", rule=rule, version=version,
           status=status, reason="use qualified" if eligible else "no automatic admission")
    return ident


def fact(db, project_id, quantity, value, **fields):
    if value is None or not str(value).strip():
        raise ValueError("missing observation value")
    if not db.execute("SELECT 1 FROM graph_node WHERE id=? AND kind='Project'", (project_id,)).fetchone():
        raise ContractViolation("unregistered project")
    for name in ("numeric_value", "normalized_value"):
        if fields.get(name) is not None:
            try:
                if not Decimal(str(fields[name])).is_finite():
                    raise ValueError("non-finite quantity")
            except InvalidOperation as exc:
                raise ValueError("invalid decimal quantity") from exc
    fields.setdefault("subject_id", project_id)
    fields.setdefault("origin", "observed")
    fields.setdefault("status", "candidate")
    data = dict(project_id=project_id, quantity=quantity, value=str(value), **fields)
    ident = data.pop("id", None) or key("observation", data)
    node(db, ident, "Observation", quantity)
    insert(db, "fact", id=ident, **data)
    link = dict(anchor_id=fields.get("anchor_id"), rule="fact-lineage",
                status={"formal": "verified", "verified": "verified", "conflict": "conflict"}.get(fields["status"],"candidate"))
    subjects = {fields["subject_id"]}
    if not db.execute("SELECT 1 FROM document_version WHERE sha256=?", (fields["subject_id"],)).fetchone():
        subjects.add(project_id)
    for subject in sorted(subjects):
        edge(db, subject, "HAS_OBSERVATION", ident, **link)
    if link["anchor_id"]:
        sha, = db.execute("SELECT sha256 FROM evidence_anchor WHERE id=?", (link["anchor_id"],)).fetchone()
        if sha:
            edge(db, ident, "REPORTED_IN", sha, **link)
            edge(db, ident, "SUPPORTED_BY", sha, **link)
    return ident


def supported_edition(db, left_sha, right_sha, project_id, statement_id):
    """Affirm direct, purpose-approved two-sided proof. Callers still match scientific scope.

    Links in the archived retrieval experiment never authorize input substitution,
    including its validated restatement. A chain of citations is not transitive.
    """
    if not all((left_sha, right_sha, project_id, statement_id)) or left_sha == right_sha:
        return False
    row = db.execute("""
        SELECT 1 FROM graph_edge g
        WHERE g.relation='RESTATES' AND g.eligible AND g.status='verified'
          AND g.metadata->>'$.project_id'=:project
          AND g.metadata->>'$.statement_id'=:statement
          AND g.metadata->>'$.purpose'='scientific derivation'
          AND ((g.subject_id=:one AND g.object_id=:two)
            OR (g.object_id=:one AND g.subject_id=:two))
          AND NOT EXISTS(SELECT 1 FROM graph_edge c WHERE c.status='conflict'
            AND c.subject_id IN (:one,:two) AND c.object_id IN (:one,:two))
          AND (SELECT count(DISTINCT a.sha256)
               FROM edge_evidence e JOIN evidence_anchor a ON a.id=e.anchor_id
               JOIN document_version d ON d.sha256=a.sha256
               WHERE e.edge_id=g.id AND d.integrity='EXACT_SHA'
               AND a.sha256 IN (:one,:two) AND a.page IS NOT NULL
               AND length(trim(a.locator))>0 AND length(trim(a.quote))>0)=2
          AND NOT EXISTS(SELECT 1 FROM graph_edge u WHERE u.eligible
             AND u.relation='SUPERSEDES' AND u.object_id IN (:one,:two,:statement))
          AND EXISTS(SELECT 1 FROM observation_evidence
               WHERE statement_id=:statement AND project_id=:project AND subject_id=project_id
                 AND sha256 IN (:one,:two) AND status IN ('formal','verified')
                 AND length(scope)>0 AND length(category)>0 AND length(cutoff)>0
                 AND length(material)>0 AND length(basis)>0 AND length(effective_date)>0
               GROUP BY scope,category,cutoff,material,basis,effective_date
               HAVING count(DISTINCT sha256)=2)
        LIMIT 1""", {"one": left_sha, "two": right_sha, "project": project_id, "statement": statement_id})
    return row.fetchone() is not None


def _recheck_missing(db, cas):
    from .sources import ContentStore

    from pathlib import Path
    store = ContentStore(Path(cas))
    for digest, in list(db.execute("SELECT sha256 FROM document_version WHERE integrity='unconfirmed'")):
        if store.path(digest).is_file():
            store.read(digest)
            # This changes availability only. The historical capture clock is immutable.
            db.execute("UPDATE document_version SET integrity='EXACT_SHA', cas_path=? WHERE sha256=?",
                       ("cas/objects/" + digest, digest))


def _edition_pairs(db):
    """Inspect all multi-document contexts, including those without a linking edge."""
    from itertools import combinations
    pairs = []
    for pid, statement, shas in db.execute("""
        SELECT project_id,statement_id,group_concat(DISTINCT sha256)
        FROM observation_evidence WHERE statement_id IS NOT NULL AND subject_id=project_id
        GROUP BY project_id,statement_id HAVING count(DISTINCT sha256)>1 ORDER BY 1,2"""):
        for left, right in combinations(sorted(shas.split(",")), 2):
            allowed = supported_edition(db, left, right, pid, statement)
            pairs.append(dict(project=pid, statement=statement, documents=[left, right],
                              proof=allowed,
                              reason="check input scope" if allowed else "no approved statement substitution"))
    return pairs


def _edge_review(db):
    """Index the strength of each claim separately from the use granted by the original rule."""
    db.execute("""
        INSERT INTO edge_validation(edge_id,purpose,rule,version,status,reason)
        SELECT e.id,'evidence review','relation role','1',
          CASE WHEN e.status='conflict' THEN 'conflict'
               WHEN e.relation IN ('REFERENCES','RESTATES','SUPERSEDES') THEN 'edition'
               WHEN e.relation IN ('DERIVED_FROM','TRANSFORMS_TO','INPUT_TO','OUTPUT_OF') THEN 'derivation'
               WHEN e.relation IN ('HAS_ESTIMATE','HAS_STATEMENT') THEN 'estimate'
               WHEN e.relation IN ('REPORTED_IN','SUPPORTED_BY') THEN 'source'
               WHEN e.relation IN ('OWNS','OPERATES','HAS_DEPOSIT','HAS_MINERAL') THEN 'entity'
               ELSE 'structure' END,
          CASE WHEN r.relation='incompatible classification' THEN 'different resource classes'
               WHEN e.status='conflict' THEN coalesce(v.reason,'conflicting assertion')
               WHEN r.relation IS NOT NULL THEN 'retrieval only / '||r.relation
               WHEN e.relation='REFERENCES' THEN 'citation only'
               WHEN d.integrity='unconfirmed' THEN 'exact version unavailable'
               WHEN a.sha256 IS NULL THEN 'no document anchor'
               WHEN e.status='candidate' THEN 'candidate evidence'
               WHEN e.eligible=0 THEN 'validated for original purpose only'
               ELSE 'restricted to qualified purpose' END
        FROM graph_edge e
        LEFT JOIN edition_relation r ON r.edge_id=e.id
        LEFT JOIN evidence_anchor a ON a.id=e.anchor_id
        LEFT JOIN document_version d ON d.sha256=a.sha256
        LEFT JOIN (SELECT f.anchor_id,min(v.reason) reason FROM fact f JOIN fact_validation v ON f.id=v.fact_id
                   WHERE f.status='conflict' GROUP BY f.anchor_id) v ON v.anchor_id=e.anchor_id
        WHERE true ON CONFLICT(edge_id,purpose,rule,version) DO UPDATE SET
        status=excluded.status,reason=excluded.reason WHERE reason IS NOT excluded.reason OR status!=excluded.status""")
    return dict(db.execute("""SELECT status,count(*) FROM edge_validation
        WHERE purpose='evidence review' AND rule='relation role' AND version='1' GROUP BY 1 ORDER BY 1"""))


def evidence_audit(db, *, cas=None):
    """Inventory purpose, project, lineage and location in the current Store transaction."""
    from collections import Counter
    from .spatial import review_sites, replay_point_layers

    if not db.in_transaction:
        raise RuntimeError("research writes require a Store transaction")
    if cas is not None:
        _recheck_missing(db, cas)
        register_identity_evidence(db,cas)
    roles = _edge_review(db)
    conflicts = [dict(project=pid, statement=statement, quantity=q, cutoff=cutoff,
                      evidence=sorted(ids.split(",")), values=sorted(values.split("|")), unit=unit)
                 for pid, statement, q, cutoff, ids, values, unit in db.execute("""
        SELECT project_id,statement_id,quantity,cutoff,group_concat(id),group_concat(value,'|'),unit
        FROM fact WHERE status='conflict'
        GROUP BY project_id,statement_id,quantity,cutoff,scope,material,basis,category,unit ORDER BY 1,2,3,4,7,5""")]
    estimates = db.execute("SELECT count(DISTINCT estimate_id),count(DISTINCT project_id) FROM project_estimate").fetchone()
    editions = dict(db.execute("SELECT relation,count(*) FROM edition_relation GROUP BY 1"))
    sites = review_sites(db)
    if cas is not None:
        reread = replay_point_layers(db, cas)
        sites["offline_replay"] = dict(sorted(Counter(r["result"] for r in reread.values()).items()))
        sites["replay_digest"] = key(reread)
    return dict(edges=sum(roles.values()), roles=roles, editions=editions,
                conflicts=conflicts, aliases=db.execute("SELECT count(*) FROM node_alias").fetchone()[0],
                contexts=estimates[0], projects=estimates[1], pairs=_edition_pairs(db),
                sites=sites)


def register_identity_evidence(db,cas):
    """Rebind registry facts by stable project key and exact field. No ownership or listing inference."""
    from .registry import load_registry
    from .sources import ContentStore
    from pathlib import Path

    state_en = {"南澳大利亞州":"South Australia","西澳大利亞州":"Western Australia","北領地":"Northern Territory",
                "維多利亞州":"Victoria","新南威爾斯州":"New South Wales","昆士蘭州":"Queensland","塔斯馬尼亞州":"Tasmania"}
    fields = {"location":"state","project_name":"name","developer":"developer","state":"state","listing":"listing_code"}
    store = ContentStore(Path(cas))
    cache = {}
    for fid,pid,q,value,sha in db.execute("""SELECT f.id,f.project_id,f.quantity,f.value,a.sha256
          FROM fact f JOIN evidence_anchor a ON a.id=f.anchor_id JOIN document_version d USING(sha256)
          WHERE f.origin IN ('REGISTRY_MAPPING','REGISTRY_SNAPSHOT') AND d.integrity='EXACT_SHA'
            AND NOT length(coalesce(a.locator,'')) ORDER BY 1"""):
        if sha not in cache:
            if not store.path(sha).exists():
                continue
            registry = load_registry(store.path(sha))
            if registry.sha256!=sha:
                raise ValueError("registry digest changed")
            cache[sha] = {p.project_id:(i,p) for i,p in enumerate(registry.projects)}
        if pid not in cache[sha] or q not in fields:
            continue
        index,project = cache[sha][pid]
        field = fields[q]
        reported = getattr(project,field)
        if not reported or (value!=reported and not (q=="location" and value==state_en.get(reported))):
            continue
        aid = anchor(db,sha,locator=f"/projects/{index}/{field}",quote=reported,
                     metadata={"project_id":pid,"use":"identity only","field":field})
        edge(db,fid,"SUPPORTED_BY",sha,anchor_id=aid,rule="exact registry field",version="1",
             status="verified",eligible=False,metadata={"purpose":"identity only","translated":value!=reported})
