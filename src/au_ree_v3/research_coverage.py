"""Auditable study populations. The reference is a set of keys and checks, never a source of values."""
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from .contracts import ContractViolation
from .research_graph import insert, key
from .indicators import GOALS

SCHEMA = (
    """CREATE TABLE study_reference(
       id INTEGER PRIMARY KEY CHECK(id=1), fingerprint TEXT NOT NULL, cutoff TEXT)""",
    """CREATE TABLE reference_project(
       project_id TEXT PRIMARY KEY NOT NULL REFERENCES graph_node,
       criteria TEXT NOT NULL CHECK(json_valid(criteria)))""",
    """CREATE TABLE reference_observation(
       fact_id TEXT PRIMARY KEY NOT NULL REFERENCES fact, original_role TEXT,
       traced INTEGER NOT NULL, signature TEXT NOT NULL)""",
    """CREATE TABLE reference_split(
       fact_id TEXT PRIMARY KEY NOT NULL REFERENCES reference_observation, fold INTEGER NOT NULL,
       split TEXT NOT NULL CHECK(split IN ('train','holdout')), CHECK(fold BETWEEN 0 AND 4))""",
    """CREATE TABLE reference_work(
       task_id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL REFERENCES reference_project,
       indicator TEXT NOT NULL REFERENCES indicator_definition, fingerprint TEXT NOT NULL,
       UNIQUE(project_id,indicator))""",
    """CREATE VIEW goal_evidence AS
       SELECT i.project_id,i.indicator,i.fact_id,i.status,s.kind,s.reason,s.value,s.unit,s.complete,
              a.sha256,a.page,a.locator,d.integrity,r.original_role,
              r.fact_id IS NOT NULL AS historical,
              coalesce(r.original_role=i.indicator,0) AS previously_routed
       FROM indicator_result i JOIN fact_semantic s ON s.fact_id=i.fact_id
       JOIN fact f ON f.id=i.fact_id LEFT JOIN evidence_anchor a ON a.id=f.anchor_id
       LEFT JOIN document_version d USING(sha256) LEFT JOIN reference_observation r ON r.fact_id=i.fact_id
       WHERE i.status NOT IN ('model','conflict','unknown')""",
    """CREATE VIEW goal_status AS
       SELECT p.id AS project_id,p.name,g.code AS indicator,t.id AS task_id,t.state,t.active,
              t.required,t.available,t.transformation,t.downstream,t.evidence,t.priority,
              w.task_id AS previous_task,w.fingerprint AS previous_fingerprint,t.fingerprint,
              EXISTS(SELECT 1 FROM goal_evidence r WHERE r.project_id=p.id AND r.indicator=g.code) AS present
       FROM graph_node p CROSS JOIN indicator_definition g
       LEFT JOIN research_task t ON t.project_id=p.id AND t.indicator=g.code
       LEFT JOIN reference_work w ON w.project_id=p.id AND w.indicator=g.code
       WHERE p.kind='Project'""",
    "CREATE INDEX task_goal ON research_task(project_id,indicator)",
)
RULE = "physical-observation-v1"


def traceable(db):
    """Require an exact edition and locator, or a complete path to located source leaves."""
    proven = {fid for fid, in db.execute("""SELECT f.id FROM fact f JOIN evidence_anchor a ON f.anchor_id=a.id
        JOIN document_version d USING(sha256) WHERE d.integrity='EXACT_SHA'
        AND (a.page IS NOT NULL OR length(trim(a.locator))>0)""")}
    proven.update(fid for fid, in db.execute("""SELECT e.subject_id FROM graph_edge e
        JOIN evidence_anchor a ON a.id=e.anchor_id JOIN document_version d USING(sha256)
        JOIN fact f ON f.id=e.subject_id WHERE e.rule='exact registry field' AND e.status='verified'
        AND e.relation='SUPPORTED_BY' AND e.eligible=0 AND a.sha256=e.object_id AND length(a.locator)>0
        AND f.project_id=a.metadata->>'$.project_id' AND d.integrity='EXACT_SHA'"""))
    links = defaultdict(set)
    for output, dep in db.execute("""SELECT subject_id,object_id FROM graph_edge
            WHERE relation='DERIVED_FROM' AND status!='conflict'"""):
        links[output].add(dep)
    proven.difference_update(links)
    while additions := {out for out, deps in links.items() if out not in proven and deps <= proven}:
        proven.update(additions)
    return proven


def freeze(db, source, fingerprint, expected):
    """Read a frozen, closed SQLite file once. Refuse key reuse, drift and incomplete transfer."""
    with closing(sqlite3.connect(Path(source).resolve().as_uri()+"?mode=ro&immutable=1", uri=True)) as ref:
        digest = fingerprint(ref)["sha256"]
        if not expected or expected != digest:
            raise ContractViolation("study reference fingerprint mismatch")
        cutoff = ref.execute("SELECT max(cutoff) FROM study_context").fetchone()[0]
        insert(db, "study_reference", id=1, fingerprint=digest, cutoff=cutoff)
        prior = defaultdict(list)
        for p, code in ref.execute("SELECT project_id,code FROM decision_matrix WHERE state='COMPARABLE' ORDER BY 1,2"):
            prior[p].append(code)
        for pid, in ref.execute("SELECT id FROM graph_node WHERE kind='Project' ORDER BY id"):
            insert(db, "reference_project", project_id=pid, criteria=prior[pid])
        roles = dict(ref.execute("SELECT id,indicator FROM research_results"))
        proven = traceable(ref)
        current = {r[0]:key(r) for r in db.execute("SELECT * FROM fact")}
        for row in ref.execute("SELECT * FROM fact ORDER BY id"):
            fid, signature = row[0], key(row)
            if current.get(fid) != signature:
                raise ContractViolation(f"missing or changed reference observation {fid}")
            insert(db, "reference_observation", fact_id=fid, original_role=roles.get(fid),
                   traced=int(fid in proven), signature=signature)
        for fid, fold, split in ref.execute("""SELECT DISTINCT fact_id,fold,split FROM feature_row
                WHERE split!='quarantine' ORDER BY 1,2,3"""):
            insert(db, "reference_split", fact_id=fid, fold=fold, split=split)
        for t, p, code, sig in ref.execute("SELECT id,project_id,indicator,fingerprint FROM research_task WHERE active"):
            insert(db, "reference_work", task_id=t, project_id=p, indicator=code, fingerprint=sig)
    return digest


def _metric(code, definition, evidence, ids, hits, previous, reasons, changed=(), exempt=()):
    population = set(ids)
    base = population - set(exempt)
    current, past = base.intersection(hits), base.intersection(previous)
    missing = base - current
    exclusions = Counter(reasons.get(i, "insufficient evidence") for i in missing)
    return dict(code=code, definition=definition, rule=RULE, evidence=evidence,
                numerator=len(current), denominator=len(base), unknown=len(missing),
                not_applicable=len(population-base), rate=len(current)/len(base) if base else None,
                previous=len(past), added=len(current-past), withdrawn=len(past-current),
                corrected=len((current & past).intersection(changed)), net=len(current)-len(past),
                exclusions=dict(sorted(exclusions.items())), members=sorted(current))


def _groups(db):
    groups = defaultdict(lambda:defaultdict(list))
    for p, dimension, label in db.execute("SELECT project_id,dimension,label FROM project_group ORDER BY 1,2,3"):
        groups[p][dimension].append(label)
    return groups


def _projects(db, ids, groups):
    roles = defaultdict(list)
    for p, g, fid, old, complete, status, why, historical in db.execute("""
        SELECT project_id,indicator,fact_id,previously_routed,complete,status,reason,historical
        FROM goal_evidence ORDER BY 1,2,3"""):
        roles[p,g].append((fid,old,complete,status,why,historical))
    result = []
    for p,name,g,t,state,active,req,avail,route,down,evidence,priority,prev,_,_,_ in db.execute(
            "SELECT * FROM goal_status ORDER BY project_id,indicator"):
        if p not in ids:
            continue
        facts = roles[p,g]
        state = state or ("completed" if facts else "not evaluated")
        reason = state if not facts else " / ".join(sorted({f[4] or f[3] for f in facts}))
        result.append(dict(project_id=p, name=name, indicator=g, state=state, reason=reason, task_id=t,
                           facts=[f[0] for f in facts], previous=any(f[1] for f in facts),
                           existing_inputs=any(f[5] for f in facts), present=bool(facts),
                           complete=any(f[2] for f in facts), status=sorted({f[3] for f in facts}),
                           required=json.loads(req or '[]'), available=json.loads(avail or '[]'),
                           downstream=json.loads(down or '[]'), evidence=json.loads(evidence or '[]'),
                           formula=route or "direct", priority=priority, groups=groups[p], prior_task=prev,
                           pending=bool(active)))
    return result


def _period(metric, measured, prior_count):
    metric["as_of"] = measured
    denominator = metric.setdefault("previous_denominator", prior_count)
    metric["previous_rate"] = metric["previous"]/denominator if denominator else None


def indicator_metrics(projects, ids, measured, pinned):
    result = []
    for code, (name, _) in GOALS.items():
        selected = [p for p in projects if p["indicator"] == code]
        def subset(field):
            return {p["project_id"] for p in selected if p[field]}
        metric = _metric(code, name, "physically matched observations including qualified experimental units",
                         ids, subset("present"), subset("previous"), {p["project_id"]:p["reason"] for p in selected})
        metric.update(complete=len(subset("complete")), reused=len(subset("existing_inputs")-subset("previous")),
                      new_evidence=len(subset("present")-subset("existing_inputs")))
        _period(metric, measured, len(ids.intersection(pinned)))
        result.append(metric)
    return result


def _facts(db, ids):
    query = """SELECT f.id,f.project_id,f.status,f.normalized_value,f.normalized_unit,s.complete,
        s.value,s.unit,s.reason,r.traced,r.fact_id,s.indicator,r.original_role,f.origin,s.kind
        FROM fact f JOIN fact_semantic s ON s.fact_id=f.id
        LEFT JOIN reference_observation r ON r.fact_id=f.id ORDER BY f.id"""
    return [row for row in db.execute(query) if row[1] in ids]


def _metrics(db, ids, projects, model):
    facts = _facts(db, ids)
    observed = {p['project_id'] for p in projects if p['present']}
    previous = {p['project_id'] for p in projects if p['previous']}
    yield _metric("observations", "Projects with a target quantity", "local attribution and matching unit",
                  ids, observed, previous, {})
    all_ids = {r[0] for r in facts}
    reasons = {r[0]:r[8] for r in facts}
    # Apply today's predicates retrospectively, never assume an earlier unknown meant a failed test.
    semantic = {r[0] for r in facts if r[5]}
    baseline = {r[0] for r in facts if r[10]}
    semantics = _metric("semantics", "Observations with role-specific context", "meaning, subject and basis",
                  all_ids, semantic, semantic & baseline, reasons)
    trace = _metric("traceability", "Facts traceable to exact source leaves", "original digest with page or locator",
                  all_ids, traceable(db), {r[0] for r in facts if r[9]}, {})
    for stat in (semantics, trace):
        stat["previous_denominator"] = len(baseline)
        yield stat
    numeric = {r[0] for r in facts if r[2] not in ("conflict","model") and r[6] and r[7] and r[5]}
    standardized = {r[1] for r in facts if r[0] in numeric}
    earlier = {r[1] for r in facts if r[0] in numeric and r[10] and r[3] is not None and r[4]==r[7]}
    yield _metric("standardization", "Projects with a normalized measurement", "complete quantitative semantics",
                  ids, standardized, earlier, {})
    checks = list(db.execute("""SELECT project_id,context_id,formula_id,outputs,reason,eligible FROM flow_applicability
                     WHERE eligible>0"""))
    possible = {key(c,f):(set(json.loads(outputs)),reason,n) for p,c,f,outputs,reason,n in checks if p in ids}
    yield _metric("derivation", "Compatible formula contexts", "interval evaluation in a common context",
                  possible, {k for k,(v,_,n) in possible.items() if len(v)==n},
                  {k for k,(v,_,n) in possible.items() if len(baseline.intersection(v))==n},
                  {k:r for k,(_,r,_) in possible.items()})
    formal = {r[1] for r in facts if r[2]=='formal'}
    yield _metric("formal", "Projects with formal science", "authorized selection or approved derivative",
                  ids, formal, {r[1] for r in facts if r[2]=='formal' and r[10]}, {})
    old = {p:set(json.loads(c)) for p,c in db.execute("SELECT project_id,criteria FROM reference_project")}
    matrix = defaultdict(set)
    blocks = defaultdict(dict)
    for p,c,state,reason in db.execute("SELECT project_id,code,state,reason FROM decision_matrix ORDER BY 1,2"):
        if state=='COMPARABLE':
            matrix[p].add(c)
        else:
            blocks[p][c]=reason
    for label,codes in (("comparable",{model[0]}), ("model",set(model))):
        selected = ", ".join(sorted(codes))
        why = {p:" / ".join(sorted({blocks[p].get(c,"no approved input") for c in codes-matrix[p]})) for p in ids}
        yield _metric(label, "Eligible for " + selected, "approved matrix, all required criteria", ids,
                      {p for p in ids if codes<=matrix[p]}, {p for p in ids if codes<=old.get(p,set())}, why)


def report(db, *, cohort="all", dimension=None, label=None, model=("R1","S1")):
    """Use explicit cohort membership, never infer inapplicability from a missing row."""
    criteria = {c for c, in db.execute("SELECT code FROM decision_criterion")}
    if (criteria and not set(model)<=criteria) or bool(dimension) != bool(label):
        raise ValueError("invalid criteria or incomplete group filter")
    ids = {p for p, in db.execute("SELECT id FROM graph_node WHERE kind='Project'")}
    pinned = {p for p, in db.execute("SELECT project_id FROM reference_project")}
    if cohort not in {"fixed","all","additional"} or not model:
        raise ValueError("unknown cohort or empty model")
    if cohort == "fixed":
        ids &= pinned
    if cohort == "additional":
        ids -= pinned
    groups = _groups(db)
    if dimension:
        ids = {p for p in ids if label in groups[p].get(dimension,())}
    projects = _projects(db, ids, groups)
    metrics = list(_metrics(db, ids, projects, model))
    measured = db.execute("SELECT max(cutoff) FROM study_context").fetchone()[0]
    indicators = indicator_metrics(projects, ids, measured, pinned)
    for m in metrics:
        # Derivation uses a fixed set of compatible recipes rather than project counts.
        count = len(ids & pinned)
        if m["code"] == "derivation" and count:
            count = m["denominator"]
        _period(m, measured, count)
    return dict(rule=RULE, cohort=cohort, model=list(model), population=sorted(ids),
                as_of=measured,
                pinned=bool(pinned), reference_members=sorted(pinned & ids), indicators=indicators,
                metrics=metrics, projects=projects,
                tasks=dict(Counter(p["state"] for p in projects if p["prior_task"])))
