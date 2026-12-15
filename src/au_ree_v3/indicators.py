"""Observation-driven goals and versioned work, independent of presentation dimensions."""
from collections import defaultdict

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

# Import vocabulary only. No grade or mass is inferred from a display position.
ALIASES = {
    "ore_mt": "ore_mass", "ore_tonnage": "ore_mass", "mi_ore_mt": "ore_mass", "inf_ore_mt": "ore_mass",
    "mi_treo_grade": "treo_grade", "inf_treo_grade": "treo_grade", "treo_grade_pct": "treo_grade",
    "mi_treo_kt": "contained_treo", "inf_treo_kt": "contained_treo", "contained_treo_kt": "contained_treo",
    "forecast_annual_output": "annual_supply", "process_recovery_pct": "recovery",
    "npv": "economics", "capex": "economics", "opex": "economics", "irr": "economics",
}
DIMENSIONS = {"geological_setting": "geology", "deposit_type": "geology", "mineral": "carrier",
              "mineral_carrier": "carrier", "development_stage": "maturity", "process": "process",
              "process_stage": "process"}
ROUTES = {goal: [CATALOGUE[f][0].split() for f in choices] or [[goal]]
          for goal, (_, choices) in GOALS.items()}


def _dependents(role):
    found = set()
    frontier = [role]
    while frontier:
        item = frontier.pop()
        for name, routes in ROUTES.items():
            if name != role and name not in found and any(item in route for route in routes):
                found.add(name)
                frontier.append(name)
    return sorted(found)


def _groups(db):
    db.execute("DELETE FROM project_group")
    for dimension, expr in (("material", "material"), ("classification", "category"), ("availability", "status")):
        db.execute(f"""INSERT INTO project_group SELECT project_id,?,{expr},MIN(id) FROM fact
            WHERE length(trim({expr}))>0 GROUP BY project_id,{expr}""", (dimension,))
    for q, dimension in DIMENSIONS.items():
        db.execute("""INSERT OR IGNORE INTO project_group SELECT project_id,?,value,min(id)
            FROM attributed_fact WHERE quantity=? AND status NOT IN ('model','conflict') GROUP BY project_id,value""",
                   (dimension, q))
    db.execute("""INSERT INTO project_group SELECT project_id,'comparability',code,NULL FROM decision_matrix
               WHERE state='COMPARABLE'""")
    for dimension in sorted(set(DIMENSIONS.values()) | {"classification", "material", "availability", "comparability"}):
        db.execute("""INSERT INTO project_group SELECT n.id,?,'UNKNOWN',NULL FROM graph_node n
                   WHERE n.kind='Project' AND NOT EXISTS(SELECT 1 FROM project_group g
                   WHERE g.project_id=n.id AND g.dimension=?)""", (dimension, dimension))


def _role(q, species):
    if q in ("oxide_mass", "element_mass") and species:
        return species
    if q == "grade" and species == "TREO":
        return "treo_grade"
    return ALIASES.get(q, q)


def _schedule(db, project, goal, roles, sources, comparable):
    # Prefer the closest route within ONE context. Its inputs are leads, not a licence to calculate.
    options = []
    for i, needs in enumerate(ROUTES[goal]):
        contexts = defaultdict(dict)
        for role in needs:
            for context, fid in roles.get(role, ()):
                contexts[context].setdefault(role, []).append(fid)
        for group in list(contexts.values()) or [{}]:
            options.append((len(needs)-len(group), i, sorted(group), needs))
    absent, route, available, required = min(options)
    evidence = sorted({fid for role in required + [goal] for _, fid in roles.get(role, ())})
    formula = GOALS[goal][1][route] if GOALS[goal][1] else "direct"
    downstream = sorted(set(_dependents(goal)).union(*(_dependents(n) for n in required)) - {goal})
    priority = (0 if roles.get(goal) else 1 if not absent else 2 if len(downstream)>1 else
                3 if comparable and goal in {"contained_treo", "magnet_share"} else 4)
    ident = key(project, goal)
    values = dict(project_id=project, indicator=goal, required=required, available=available,
                  transformation=formula, downstream=downstream, priority=priority,
                  state="obtain" if absent else "validate" if formula == "direct" else "check compatibility",
                  source_status="registered" if sources else "unknown", evidence=evidence,
                  stop_rule="wait for changed evidence, method or rule after attempted work")
    fingerprint = key("goal-v1", formula, CATALOGUE.get(formula), required, sources, evidence)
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
    roles, admitted = defaultdict(list), set()
    sql = """SELECT id,quantity,species,status,origin,statement_id,scope,category,cutoff,effective_date
             FROM attributed_fact WHERE project_id=? ORDER BY id"""
    for fid, q, species, state, origin, statement, *scope in db.execute(sql, (project,)):
        role = _role(q, species)
        if state not in ("conflict", "model"):
            roles[role].append(((statement or fid, *scope), fid))
        if role not in GOALS:
            continue
        if state == "formal":
            admitted.add(role)
            state = "formal-derived" if "DERIVED" in origin else "formal-direct"
        insert(db, "indicator_result", id=key(role, fid), project_id=project, indicator=role, fact_id=fid,
               status=state, reason=origin)
    sources = db.execute("""SELECT sha256,receipt_id,temporal_status FROM document_provenance
                            WHERE project_id=? ORDER BY 1,2""", (project,)).fetchall()
    comparable = db.execute("SELECT 1 FROM decision_matrix WHERE project_id=? AND state='COMPARABLE'",
                            (project,)).fetchone()
    for goal in sorted(GOALS.keys() - admitted):
        if not roles.get(goal):
            insert(db, "indicator_result", id=key("unknown", goal, project), project_id=project,
                   indicator=goal, fact_id=None, status="unknown", reason="no eligible observation")
        _schedule(db, project, goal, roles, sources, comparable)


def refresh(db):
    if not db.in_transaction:
        raise RuntimeError("indicator refresh requires a transaction")
    for code, (name, formulas) in GOALS.items():
        insert(db, "indicator_definition", code=code, version="1", definition=name, routes=formulas)
    db.execute("DELETE FROM indicator_result")
    db.execute("UPDATE research_task SET active=0")
    for project, in db.execute("SELECT id FROM graph_node WHERE kind='Project' ORDER BY id"):
        _project(db, project)
    _groups(db)
    return dict(db.execute("SELECT status,count(*) FROM indicator_result GROUP BY status"))
