"""One-time edition-receipt adapter. Replay proofs without promoting a citation to identity."""

import json
from hashlib import sha256

from ..contracts import canonical_json, EntityRelationship
from ..research_graph import anchor, edge, insert, node

RULE = "resource-edition-retrieval-v1"
LINKS_SHA = "2520497da195f8dce5471c7e02954902ffada40d0a8bae76d180dd6b69a7078a"
# relation, assertion status, left and right entity types
SEMANTICS = {
    "named panel": ("PART_OF", "candidate", "Table", "PanelGroup"),
    "retrieval only": ("REFERENCES", "candidate", "DocumentContext", "DocumentContext"),
    "incompatible classification": ("CONFLICTS_WITH", "conflict", "DocumentContext", "DocumentContext"),
    "archived citation": ("REFERENCES", "candidate", "ResourceStatement", "ResourceEstimate"),
    "restatement": ("RESTATES", "verified", "ResourceStatement", "ResourceEstimate"),
}


def _digest(value):
    return sha256((canonical_json(value) + "\n").encode()).hexdigest()


def _identity(*parts):
    return _digest(["census-binding-review-v1", RULE, *parts])


def _check(row):
    link = EntityRelationship(**row["link"])
    witness = row["anchor"]
    if row["rule"] != RULE or row["projection_allowed"] is not False or link.relation not in SEMANTICS:
        raise ValueError("unexpected edition policy")
    if link.anchor_id != _digest(witness) or link.relationship_id != _identity(
        link.subject_id, link.object_id, link.relation, link.anchor_id
    ):
        raise ValueError("edition witness identity mismatch")
    p = row["project"]
    if link.relation in ("archived citation", "restatement"):
        if (witness["scope"]["project_id"] != p or link.object_id != row["estimate"]
                or row["estimate"] != _identity("origin", p, witness["origin_statement"])
                or not row["fields"] or sorted(witness["fields"]) != row["fields"]):
            raise ValueError("inconsistent edition scope or field proof")
        if link.relation == "restatement" and witness["recalculation"]["relation"] != "restatement":
            raise ValueError("missing restatement proof")
    elif link.object_id != _identity(p, row["original"]) or row["estimate"]:
        raise ValueError("wrong original edition")
    elif link.relation != "named panel" and link.subject_id != _identity(p, row["report"]):
        raise ValueError("wrong referencing document")
    return link


def _positions(proof):
    """Pair both proof locations when present. A date-only citation gives no original page."""
    if "fields" in proof:
        for field in sorted(proof["fields"]):
            pair = proof["fields"][field]
            yield pair["reported"], pair["primary"]
    elif "other" in proof:
        yield proof["selected"], proof["other"]
    elif "original_page" in proof:
        yield proof, dict(page=proof["original_page"], line=proof["original_line"])
    else:
        yield proof, {}


def _proof(db, sha, location):
    if location.get("sha256", sha) != sha:
        raise ValueError("witness points outside the asserted document")
    locator = location.get("locator")
    if "line" in location:
        locator = f"line {location['line']}"
    if "offset" in location:
        locator = f"offset {location['offset']}"
    return anchor(db, sha, location.get("page"), locator, location.get("quote"))


def _persist(db, row):
    link = _check(row)
    relation, status, left, right = SEMANTICS[link.relation]
    witness = row["anchor"]
    project, report, original = row["project"], row["report"], row["original"]
    a = node(db, link.subject_id, left)
    b = node(db, link.object_id, right, (witness.get("scope") or {}).get("name"))
    positions = list(_positions(witness))
    reports = [_proof(db, report, r) for r, _ in positions]
    originals = [_proof(db, original, o) for _, o in positions] if original else []
    edge_id = edge(db, a, relation, b, rule=RULE, id=link.relationship_id,
                   status=status, anchor_id=reports[0])
    for proof in set(reports + originals):
        insert(db, "edge_evidence", edge_id=edge_id, anchor_id=proof)
    for proof in reports:
        edge(db, a, "REPORTED_IN", report, rule=RULE, anchor_id=proof)
    for proof in originals:
        edge(db, b, "REPORTED_IN", original, rule=RULE, anchor_id=proof)
    if row["estimate"]:
        statement = node(db, witness["origin_statement"], "ResourceStatement")
        edge(db, project, "HAS_ESTIMATE", b, rule=RULE, anchor_id=originals[0])
        edge(db, b, "HAS_STATEMENT", statement, rule=RULE, anchor_id=originals[0])
    insert(db, "edge_validation", edge_id=edge_id, purpose="projection", rule=RULE,
           version="1", status="blocked", reason=link.relation)
    insert(db, "edition_relation", relationship_id=link.relationship_id, edge_id=edge_id,
           project_id=project, project_name=row["project_name"], issuer=row["issuer"],
           report=report, original=original, report_day=row["edition_days"][report],
           original_day=row["edition_days"].get(original), estimate=row["estimate"],
           relation=link.relation, witness_hash=link.anchor_id, witness=witness,
           fields=row["fields"], projection_allowed=0)


def rebuild_links(db):
    """Reconstruct every legacy field from durable nodes, edges and original witnesses."""
    rows = db.execute("""
        SELECT r.relationship_id,e.subject_id,e.object_id,r.relation,r.witness_hash,
               r.project_id,r.project_name,r.report,r.report_day,r.original,r.original_day,
               r.issuer,r.estimate,e.rule,r.witness,r.fields,r.projection_allowed,e.eligible
        FROM edition_relation r JOIN graph_edge e ON r.edge_id=e.id ORDER BY r.relationship_id""")
    result = []
    for rid, a, b, role, proof, p, name, h, day, orig, when, issuer, est, rule, data, fields, allowed, eligible in rows:
        dates = {h: day}
        if orig:
            dates[orig] = when
        result.append(dict(
            link=dict(relationship_id=rid, subject_id=a, object_id=b, relation=role, anchor_id=proof),
            project=p, project_name=name, issuer=issuer, report=h, original=orig, rule=rule,
            projection_allowed=bool(allowed or eligible), edition_days=dates,
            estimate=est, anchor=json.loads(data), fields=json.loads(fields),
        ))
    return result


def import_links(db, receipt):
    """Import inside a Store transaction. A mismatch rolls the batch back before returning."""
    evidence = receipt.get("evidence", receipt)
    if evidence["schema"] != RULE or evidence["projection_allowed"] is not False:
        raise ValueError("unsupported edition receipt")
    if not db.in_transaction:
        raise RuntimeError("edition import requires a Store transaction")
    links = sorted(evidence["links"], key=lambda r: r["link"]["relationship_id"])
    # Pin un-hashed metadata as well, including project, edition days and restrictions.
    if _digest(links) != LINKS_SHA:
        raise ValueError("unexpected archived edition set")
    db.execute("SAVEPOINT edition_import")
    try:
        for row in links:
            _persist(db, row)
        if links != rebuild_links(db):
            raise ValueError("edition receipt reconciliation failed")
    except BaseException:
        db.execute("ROLLBACK TO edition_import")
        raise
    finally:
        db.execute("RELEASE edition_import")
    return len(links)
