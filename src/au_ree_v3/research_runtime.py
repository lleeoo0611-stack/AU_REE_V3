"""Transactional graph, measures and downstream study products over one SQLite Store."""
import hashlib
import json

from . import research_features, indicators, knowledge, material_flow, research_decision, spatial
from .contracts import ContractViolation
from .research_graph import encode, insert


def integrity(db):
    check = db.execute("PRAGMA integrity_check").fetchall()
    bad = db.execute("PRAGMA foreign_key_check").fetchall()
    if check != [("ok",)] or bad or db.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise ContractViolation("database integrity violation")
    return {"integrity_check": "ok", "foreign_key_check": len(bad)}


def fingerprint(db):
    """Hash logical state, including role and order, independently of free pages and WAL state."""
    audit = {}
    for name, ddl in db.execute("""SELECT name,sql FROM sqlite_schema WHERE type='table'
                               AND name NOT LIKE 'sqlite_%' ORDER BY name"""):
        table = '"' + name.replace('"','""') + '"'
        n = len(db.execute(f"SELECT * FROM {table} LIMIT 0").description)
        order = ','.join(str(i+1) for i in range(n))
        digest = hashlib.sha256(ddl.encode())
        count = 0
        for row in db.execute(f"SELECT * FROM {table} ORDER BY {order}"):
            digest.update(encode(row).encode() + b"\n")
            count += 1
        audit[name] = {"rows": count, "sha256": digest.hexdigest()}
    return {"tables": audit, "sha256": hashlib.sha256(encode(audit).encode()).hexdigest()}


def migrate(store, board, formal, sources, links, observations, manifest):
    """One-time pinned imports. No reader of legacy results is needed during build."""
    from .migration.research_archive import import_archive, bind_operands
    from .migration.research_links import import_links
    db = store.connection
    with store.transaction():
        baseline = import_archive(db, board, formal, sources)
        cutoff, = db.execute("SELECT cutoff FROM archive_batch WHERE batch_id=?", (baseline["batch_id"],)).fetchone()
        insert(db, "study_context", study_id=baseline["batch_id"], cutoff=cutoff, origin="frozen replay")
        covers = research_features.register_families(db, sources / "cas")
        replay = research_decision.import_decisions(store, observations, manifest=manifest)
        bound = bind_operands(db, baseline["batch_id"])
        relations = import_links(db, json.loads(links.read_bytes()))
        knowledge.index_facts(db)
        return {"archive": baseline, "covers": covers, "raw": replay, "operands": bound,
                "relations": relations, **integrity(db)}


def rebuild(store, *, cas=None, release_id=None):
    db = store.connection
    with store.transaction():
        material_flow.register_formulas(db)
        result = {}
        if cas is not None:
            result["flows"] = material_flow.verify_flows(db, cas)
        options = {"store": store, "release_id": release_id} if release_id else {}
        result["decision"] = research_decision.rebuild_decisions(db, **options)
        knowledge.index_facts(db)
        result["gis"] = spatial.rebuild_spatial(db)
        result["features"] = research_features.rebuild_features(db)
        result["indicators"] = indicators.refresh(db)
        result["edges"] = dict(db.execute("SELECT status,count(*) FROM graph_edge GROUP BY status"))
        return {**result, **integrity(db)}
