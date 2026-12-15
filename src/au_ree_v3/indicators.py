"""Observation-driven goals and versioned work, independent of presentation dimensions."""
from collections import defaultdict
import json
import re

from .material_flow import CATALOGUE
from .research_graph import encode, insert, key

SCHEMA = (
    """CREATE TABLE study_context(study_id TEXT NOT NULL PRIMARY KEY, cutoff TEXT NOT NULL, origin TEXT NOT NULL)""",
    """CREATE TABLE indicator_definition(
        code TEXT PRIMARY KEY NOT NULL, version TEXT NOT NULL, definition TEXT NOT NULL,
        routes TEXT NOT NULL CHECK(json_valid(routes)))""",
    """CREATE TABLE indicator_result(
        id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL REFERENCES graph_node,
        indicator TEXT NOT NULL REFERENCES indicator_definition, fact_id TEXT REFERENCES fact,
        status TEXT NOT NULL, reason TEXT NOT NULL, UNIQUE(project_id,indicator,fact_id))""",
    "CREATE INDEX indicator_fact ON indicator_result(fact_id)",
    """CREATE TABLE project_group(
        project_id TEXT NOT NULL REFERENCES graph_node, dimension TEXT NOT NULL,
        label TEXT NOT NULL, fact_id TEXT REFERENCES fact, PRIMARY KEY(project_id,dimension,label))""",
    """CREATE TABLE research_task(
        id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL REFERENCES graph_node,
        indicator TEXT NOT NULL REFERENCES indicator_definition, required TEXT NOT NULL CHECK(json_valid(required)),
        available TEXT NOT NULL CHECK(json_valid(available)), transformation TEXT NOT NULL,
        downstream TEXT NOT NULL CHECK(json_valid(downstream)), priority INTEGER NOT NULL,
        state TEXT NOT NULL, source_status TEXT NOT NULL, stop_rule TEXT NOT NULL,
        evidence TEXT DEFAULT '[]' NOT NULL CHECK(json_valid(evidence)), fingerprint TEXT NOT NULL DEFAULT '',
        active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)))""",
    "CREATE INDEX pending_work ON research_task(active,priority,project_id)",
    """CREATE TABLE task_attempt(
        task_id TEXT NOT NULL REFERENCES research_task, fingerprint TEXT NOT NULL,
        method TEXT NOT NULL, rule TEXT NOT NULL, elapsed_ms INTEGER NOT NULL CHECK(elapsed_ms>=0),
        outcome TEXT NOT NULL, PRIMARY KEY(task_id,fingerprint,method,rule))""",
    """CREATE VIEW attributed_fact AS SELECT * FROM fact f WHERE NOT EXISTS
        (SELECT 1 FROM read_fact rf WHERE rf.fact_id=f.id AND rf.scope_match=0)""",
    """CREATE VIEW research_results AS
        SELECT r.indicator,r.status AS result_type,r.reason,f.*
        FROM indicator_result r JOIN fact f ON f.id=r.fact_id""",
    """CREATE VIEW current_work AS
        SELECT t.* FROM research_task t WHERE active=1 AND NOT EXISTS
          (SELECT 1 FROM task_attempt a WHERE a.task_id=t.id AND a.fingerprint=t.fingerprint)
        ORDER BY priority,id""",
)

# Names denote physical quantities, not assignment to a single preferred observation.
GOALS = {
    "ore_mass": ("Ore tonnage", ()),
    "treo_grade": ("TREO grade", ()),
    "contained_treo": ("Contained TREO", ("contained_treo", "mineral_treo")),
    "ndpr": ("NdPr oxide mass", ("ndpr",)),
    "dytb": ("DyTb oxide mass", ("dytb",)),
    "magnet_share": ("Declared magnet oxides / TREO", ("magnet_share",)),
    "reo_per_tonne": ("REO per tonne of ore", ("reo_per_tonne",)),
    "recoverable_reo": ("Recoverable REO", ("recoverable_reo",)),
    "annual_supply": ("Annual supply by product and period", ("annual_supply",)),
    "development_stage": ("Development maturity", ()),
    "infrastructure_distance": ("Distance by point role and infrastructure", ()),
    "economics": ("Economic measures by currency, period and scenario", ()),
}

DIMENSIONS = {"geological_setting": "geology", "deposit_type": "deposit type", "mineral": "carrier",
              "mineral_carrier": "carrier", "mineral_mention": "carrier", "development_stage": "maturity",
              "process": "process", "process_mention": "process", "process_stage": "process",
              "mining_method": "process", "mre_status": "estimate maturity", "product": "product",
              "occurrence": "occurrence", "mineral_host": "occurrence"}
ROUTES = {goal: [name for name, (_, _, output, _) in CATALOGUE.items() if output==goal]
          for goal in GOALS}


def _dependents(role):
    found = set()
    frontier = [role]
    while frontier:
        item = frontier.pop()
        for requirements, _, output, _ in CATALOGUE.values():
            if output != role and output not in found and item in requirements.split():
                found.add(output)
                frontier.append(output)
    return sorted(found & GOALS.keys())


def _deposit_groups(db):
    # Descriptive only. In particular, clay-hosted does not imply a tested exchangeable fraction.
    tokens = {
        "carbonatite": r"carbonatite|碳酸岩",
        "mineral sands": r"重礦物砂|礦砂|砂礦|heavy.mineral.sand|mineral sands?",
        "clay": r"黏土|clay|^iac$",
        "alluvium": r"alluv|沖積",
        "regolith": r"風化殼|regolith|laterit",
    }
    for pid, fid, label in db.execute("""SELECT project_id,id,value FROM attributed_fact
             WHERE quantity='deposit_type' AND status NOT IN ('conflict','model') ORDER BY id"""):
        if re.search("exploration model|探勘模型|限展示",label,re.I):
            continue
        for name, pattern in tokens.items():
            if re.search(pattern,label,re.I):
                db.execute("INSERT OR IGNORE INTO project_group VALUES(?,?,?,?)",(pid,"geology",name,fid))
        if re.fullmatch(r"iac|離子吸附黏土型稀土礦床|ion.adsorption clay",label,re.I):
            db.execute("INSERT OR IGNORE INTO project_group VALUES(?,?,?,?)",
                       (pid,"occurrence","reported ion adsorption",fid))


def _groups(db):
    db.execute("DELETE FROM project_group")
    _deposit_groups(db)
    for dimension, expr in (("material", "material"), ("classification", "category"), ("availability", "status")):
        db.execute(f"""INSERT INTO project_group SELECT project_id,?,{expr},MIN(id) FROM attributed_fact
            WHERE length(trim({expr}))>0 AND status NOT IN ('model','conflict') GROUP BY project_id,{expr}""",
                   (dimension,))
    for q, dimension in DIMENSIONS.items():
        db.execute("""INSERT OR IGNORE INTO project_group SELECT project_id,?,value,min(id)
            FROM attributed_fact WHERE quantity=? AND status NOT IN ('model','conflict') GROUP BY project_id,value""",
                   (dimension, q))
    db.execute("""INSERT OR IGNORE INTO project_group SELECT project_id,'carrier',species,min(id)
           FROM attributed_fact WHERE quantity='mineral_fraction' AND length(species)>0
           AND status NOT IN ('model','conflict') GROUP BY project_id,species""")
    db.execute("""INSERT INTO project_group SELECT f.project_id,'evidence',d.integrity,min(f.id)
           FROM attributed_fact f JOIN evidence_anchor a ON f.anchor_id=a.id JOIN document_version d USING(sha256)
           GROUP BY f.project_id,d.integrity""")
    db.execute("""INSERT INTO project_group SELECT project_id,'completeness',
           printf('%d/%d',count(DISTINCT indicator),?),NULL FROM indicator_result
           WHERE status NOT IN ('conflict','unknown','model') GROUP BY project_id""", (len(GOALS),))
    db.execute("""INSERT INTO project_group SELECT project_id,'comparability',code,NULL FROM decision_matrix
               WHERE state='COMPARABLE'""")
    dimensions = {"material","classification","availability","comparability","evidence","completeness"}
    for dimension in sorted(set(DIMENSIONS.values()) | dimensions):
        db.execute("""INSERT INTO project_group SELECT n.id,?,'UNKNOWN',NULL FROM graph_node n
                   WHERE n.kind='Project' AND NOT EXISTS(SELECT 1 FROM project_group g
                   WHERE g.project_id=n.id AND g.dimension=?)""", (dimension, dimension))


def _leads(needs, roles):
    # Account for unvalidated raw evidence per statement, even when its
    # incomplete basis does not permit admission to the scientific solver.
    groups = defaultdict(dict)
    for role in needs:
        for fid, state, _, _, _, _, scope in roles[role]+roles["blocked:"+role]:
            if state in ("conflict","model"):
                continue
            statement, *context, anchor = scope
            k = (statement or fid, *context, anchor or fid)
            groups[k].setdefault(role, []).append(fid)
    return [(v,"raw input requires scope and source verification",[]) for v in groups.values()] or [({},"",[])]


def _best(goal, checks, roles):
    options = []
    for i, formula in enumerate(ROUTES[goal]):
        needs = CATALOGUE[formula][0].split()
        for present, reason, outputs in checks.get(formula) or _leads(needs, roles):
            # Keep exactly one coherent statement per route. References from
            # competing statements must not appear as usable operands.
            options.append((len(needs)-len(present), -bool(outputs), -len(present), i, formula,
                            needs, sorted(present), sorted({x for ids in present.values() for x in ids}), reason))
    return min(options) if options else (1, 0, 0, 0, "direct", [goal], [], [], "")


def _priority(goal, approved, downstream, available):
    if (goal == "magnet_share" and "R1" in approved and "S1" not in approved
            or goal == "contained_treo" and "S1" in approved and "R1" not in approved):
        return 0
    if len(downstream)>1 and available:
        return 1
    if available and goal in {"contained_treo","treo_grade","ore_mass","magnet_share"}:
        return 2
    return 4 if goal in {"development_stage","economics"} else 3


def _disposition(goals, blocked, absent, reason, sources):
    if goals:
        if any(r[1]=='experimental' for r in goals):
            return "derived experimentally"
        if any(r[2] for r in goals):
            return "standardized" if any(r[3] for r in goals) else "direct observation"
        return "context incomplete"
    if not absent:
        return reason or "validation required"
    if blocked:
        return "conflicting evidence" if any(r[1]=='conflict' for r in blocked) else "quantity or basis unconfirmed"
    return "missing compatible input" if sources else "no registered evidence"


def _schedule(db, project, goal, roles, checks, sources, approved):
    absent, _, _, _, formula, required, available, evidence, reason = _best(goal, checks, roles)
    direct, blocked = roles[goal], roles["blocked:"+goal]
    evidence = sorted(set(evidence) | {r[0] for r in direct+blocked})
    if direct and not any(r[1]=="experimental" for r in direct):
        evidence = sorted(r[0] for r in direct+blocked)
        required, available, formula = [goal], [goal], "direct"
    downstream = sorted(set(_dependents(goal)).union(*(_dependents(n) for n in required)) - {goal})
    priority = _priority(goal, approved, downstream, available)
    ident = key(project, goal)
    values = dict(project_id=project, indicator=goal, required=required, available=available,
                  transformation=formula, downstream=downstream, priority=priority,
                  state=_disposition(direct, blocked, absent, reason, sources),
                  source_status="registered" if sources else "unknown", evidence=evidence,
                  stop_rule="wait for changed evidence, method or rule after attempted work")
    witnesses = [r for n in sorted(set(required+[goal])) for prefix in ("","blocked:") for r in roles[prefix+n]]
    fingerprint = key("goal-v2", formula, CATALOGUE.get(formula), required, sources, evidence, witnesses, reason)
    db.execute("""INSERT INTO research_task(id,project_id,indicator,required,available,transformation,
        downstream,priority,state,source_status,evidence,stop_rule,fingerprint) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET required=excluded.required,available=excluded.available,
        transformation=excluded.transformation,downstream=excluded.downstream,priority=excluded.priority,
        state=excluded.state,source_status=excluded.source_status,evidence=excluded.evidence,
        stop_rule=excluded.stop_rule,fingerprint=excluded.fingerprint,active=1""",
               (ident, *(encode(v) if isinstance(v, list) else v for v in values.values()), fingerprint))


def ready(db, method, rule):
    """A new method or policy may revisit even a previously stopped task."""
    return db.execute("""SELECT id,project_id,indicator,required,available,fingerprint FROM research_task t
             WHERE active AND NOT EXISTS (SELECT 1 FROM task_attempt a WHERE a.task_id=t.id
              AND a.fingerprint=t.fingerprint AND a.method=? AND a.rule=?) ORDER BY priority,id""", (method,rule))


def attempt(db, task, fingerprint, method, rule, milliseconds, outcome):
    if not db.execute("SELECT 1 FROM research_task WHERE id=? AND active AND fingerprint=?",
                      (task, fingerprint)).fetchone():
        raise ValueError("stale research work")
    return insert(db, "task_attempt", task_id=task, fingerprint=fingerprint, method=method,
                  rule=rule, elapsed_ms=milliseconds, outcome=outcome)


def _project(db, project):
    roles, checks, admitted = defaultdict(list), defaultdict(list), set()
    sql = """SELECT f.id,s.indicator,s.kind,f.status,f.origin,s.complete,s.value,s.reason,s.rule,s.species,
                    f.statement_id,f.scope,f.category,f.cutoff,f.effective_date,f.anchor_id
             FROM attributed_fact f JOIN fact_semantic s ON s.fact_id=f.id WHERE f.project_id=?
             AND (f.status!='experimental' OR f.id IN active_flow)
             AND f.id NOT IN (SELECT object_id FROM graph_edge WHERE relation='SUPERSEDES' AND eligible=1)
             ORDER BY f.id"""
    for fid, role, kind, state, origin, complete, value, reason, version, species, *scope in db.execute(sql,(project,)):
        item = (fid,state,complete,value,reason,version,scope)
        if state in ("conflict","model") or not role and kind in GOALS:
            roles["blocked:"+kind].append(item)
            continue
        roles[role or kind].append(item)
        if kind in ("oxide_mass","element_mass") and species:
            roles[species].append(item)
        if role not in GOALS:
            continue
        if state == "formal":
            admitted.add(role)
            state = "formal-derived" if "DERIVED" in origin else "formal-direct"
        insert(db, "indicator_result", id=key(role, fid), project_id=project, indicator=role, fact_id=fid,
               status=state, reason=reason)
    for name,available,reason,outputs in db.execute("""SELECT formula_id,available,reason,outputs FROM
            flow_applicability WHERE project_id=? ORDER BY context_id,formula_id""",(project,)):
        checks[name].append((json.loads(available), reason, json.loads(outputs)))
    # A parser upgrade records another read. Scheduling depends on actual
    # evidence and temporal decisions, not the number of equivalent reads.
    sources = db.execute("""SELECT DISTINCT p.sha256,
              CASE WHEN r.id IS NULL THEN p.receipt_id ELSE json_remove(p.metadata,'$.panel_request') END,
              p.temporal_status,d.integrity,r.temporal_decision
              FROM document_provenance p JOIN document_version d USING(sha256)
              LEFT JOIN document_read r ON p.receipt_id=r.id
              WHERE p.project_id=? ORDER BY 1,2,3,4,5""", (project,)).fetchall()
    approved = {r[0] for r in db.execute("SELECT code FROM decision_matrix WHERE project_id=? AND state='COMPARABLE'",
                                         (project,))}
    for goal in sorted(admitted):
        db.execute("UPDATE research_task SET state='completed' WHERE id=?", (key(project,goal),))
    for goal in sorted(GOALS.keys() - admitted):
        if not roles[goal]:
            insert(db, "indicator_result", id=key("unknown", goal, project), project_id=project,
                   indicator=goal, fact_id=None, status="unknown", reason="no eligible observation")
        _schedule(db, project, goal, roles, checks, sources, approved)


def refresh(db):
    if not db.in_transaction:
        raise RuntimeError("indicator refresh requires a transaction")
    for code, (name, formulas) in GOALS.items():
        insert(db, "indicator_definition", code=code, version="1", definition=name, routes=formulas)
    db.execute("DELETE FROM indicator_result")
    db.execute("UPDATE research_task SET active=0")
    for project, in db.execute("SELECT id FROM graph_node WHERE kind='Project' ORDER BY id"):
        _project(db, project)
    # A completed observation does not trigger acquisition work. Its
    # eligibility for a formal model remains separately visible in the matrix.
    db.execute("""UPDATE research_task SET active=0 WHERE active=1 AND
             state IN ('standardized','derived experimentally','direct observation')""")
    _groups(db)
    return dict(db.execute("SELECT status,count(*) FROM indicator_result GROUP BY status"))
