"""Discover physical prerequisites in a single Store and evaluate only coherent paths.

The caller owns the transaction. Reconstruct the active graph from source facts
on every refresh. Older outputs remain queryable, but a revised input can no
longer keep one of those outputs in the active comparison set.
"""
from collections import Counter, defaultdict
import json

from . import material_flow as flow
from .research_graph import insert, key

FLOW_SCHEMA = (
    """CREATE TABLE flow_chemistry(
        grade_id TEXT PRIMARY KEY NOT NULL REFERENCES fact,
        definition TEXT NOT NULL CHECK(json_valid(definition)))""",
    """CREATE TABLE flow_applicability(
        project_id TEXT NOT NULL REFERENCES graph_node, statement_id TEXT NOT NULL REFERENCES graph_node,
        context_id TEXT NOT NULL, formula_id TEXT NOT NULL, available TEXT NOT NULL CHECK(json_valid(available)),
        missing TEXT NOT NULL CHECK(json_valid(missing)), reason TEXT NOT NULL,
        eligible INTEGER NOT NULL CHECK(eligible>=0),
        outputs TEXT NOT NULL CHECK(json_valid(outputs)), PRIMARY KEY(context_id, formula_id))""",
    "CREATE INDEX applicability_by_goal ON flow_applicability(project_id,formula_id)",
    """CREATE VIEW active_flow AS
       SELECT DISTINCT j.value AS fact_id FROM flow_applicability a, json_each(a.outputs) j""",
)

# One complete statement identity is necessary. Source identity is also checked
# at the operand level since the same statement can appear in a restatement.
CONTEXT = ("project_id", "statement_id", "scope", "category", "cutoff", "effective_date")
ROLES = sorted({role for fields in flow.CATALOGUE.values() for role in fields[0].split()})
MULTIPLE = {"oxide_grade", "oxide_share", "mineral_fraction", "mineral_treo_grade"}


def _blocked(db):
    return {x for edge in db.execute("""SELECT subject_id,object_id FROM graph_edge
        WHERE relation='CONFLICTS_WITH' AND status='conflict'""") for x in edge} | {
        x for x, in db.execute("SELECT object_id FROM graph_edge WHERE relation='SUPERSEDES' AND eligible=1")}


def _roots(db):
    excluded = _blocked(db)
    sql = """SELECT f.id FROM attributed_fact f
      JOIN evidence_anchor a ON a.id=f.anchor_id
      WHERE f.status IN ('verified','candidate','formal')
        AND f.statement_id IS NOT NULL AND length(f.category)>0 AND length(f.scope)>0
        AND f.unit != '' AND a.sha256 IS NOT NULL
        AND NOT EXISTS(SELECT 1 FROM graph_edge g WHERE g.subject_id=f.id AND g.relation='DERIVED_FROM')
        AND NOT EXISTS(SELECT 1 FROM document_provenance p WHERE p.sha256=a.sha256
          AND p.project_id=f.project_id AND p.temporal_status IN ('INELIGIBLE','AFTER_CUTOFF','CONFLICT'))
      ORDER BY f.id"""
    for fid, in db.execute(sql):
        row = flow.lookup(db, fid, resolve=True)
        if excluded.intersection((fid, row["statement_id"], row["sha256"])):
            continue
        try:
            meta = flow.evidence_ok(row)
        except ValueError:
            continue
        if meta.get("display_only") or meta.get("conflicting_original_definitions") or meta.get("formula"):
            continue
        if any(flow.matches(r, row) for r in ROLES):
            yield row


def _validate_chain(db, inputs):
    """All external references must prove the same edition for this purpose."""
    from itertools import combinations
    from . import research_graph
    sources = flow.source_versions(inputs, [flow.evidence_ok(r) for r in inputs])
    pid, statement = inputs[0]["project_id"], inputs[0]["statement_id"]
    for left, right in combinations(sources, 2):
        if not research_graph.supported_edition(db, left, right, pid, statement):
            raise ValueError("no approved same-estimate relation")


def _physical_unit(role):
    if role == "annual_feed":
        return "kt/yr"
    if role.endswith(("_grade", "_share")) or role in ("recovery", "mineral_fraction"):
        return "%"
    return "kt"


def _options(role, rows):
    """Prefer measurements over recomputations of the same operand.

    Reject unresolved competing numbers rather than taking an arbitrary
    product over them. Carriers and individual oxide columns are distinct.
    """
    groups = defaultdict(list)
    for row in rows:
        groups[row["species"] if role in MULTIPLE else role].append(row)
    for members in groups.values():
        source = [r for r in members if r["status"] != "experimental"] or members
        if len(source) == 1:
            yield source[0]
            continue
        candidates = [(flow.amount(r, _physical_unit(role)), r) for r in source]
        if max(a.low for a, _ in candidates) > min(a.high for a, _ in candidates):
            raise ValueError("contradictory intervals for one operand")
        yield min(candidates, key=lambda x: (x[0].high - x[0].low, x[1]["id"]))[1]


def _record(candidates, row):
    for role in ROLES:
        if flow.matches(role, row):
            candidates[role].append(row)


def _check(db, candidates, name, inputs):
    _validate_chain(db, inputs)
    if name in flow.PAIRS and inputs[0]["quantity"].endswith("_equivalent"):
        raise ValueError("reverse conversion would reuse its source")
    if name.endswith("_from_share") and inputs[-1]["status"] == "experimental":
        raise ValueError("computed share cannot regenerate mass")
    if name in ("hm_mass", "carrier_mass", "mineral_treo") and db.execute(
            "SELECT 1 FROM flow_check WHERE statement_id=? AND conflicts!='[]'",
            (inputs[0]["statement_id"],)).fetchone():
        raise ValueError("HM mass conflicts with reported interval")
    if name == "contained_treo":
        result, _ = flow.evaluate(name, inputs)
        for measured in candidates.get(name, []):
            stated = flow.amount(measured, "kt")
            if stated.low > result.high or stated.high < result.low:
                raise ValueError("reported TREO and ore times grade intervals conflict")
    ids = [r["id"] for r in inputs]
    if "missing" in flow.preflight(db, name, ids):
        raise ValueError("required inputs missing")
    return ids


def _try_recipe(db, name, candidates, present, attempted, record):
    from itertools import product
    from .contracts import ContractViolation
    roles = flow.definition(name, "1")["requirements"]
    record["available"] = {role: sorted(r["id"] for r in candidates[role]) for role in roles if candidates.get(role)}
    record["missing"] = sorted(set(roles) - record["available"].keys())
    if record["missing"]:
        return False
    try:
        options = []
        for role in roles:
            choices = candidates[role]
            if role == "contained_treo" and name == "magnet_share":
                # Use the common ore × grade path for both numerator and
                # denominator when available. Do not divide two independently
                # rounded figures or mix two different physical rows.
                shared = [r for r in choices if r["status"] == "experimental"
                          and json.loads(r["metadata"]).get("formula") == "contained_treo"]
                choices = shared or choices
            options.append(list(_options(role, choices)))
    except ValueError as exc:
        record["blocked"].add(str(exc))
        return False
    changed = False
    for inputs in product(*options):
        signature = (name, *(r["id"] for r in inputs))
        if signature in attempted:
            continue
        attempted.add(signature)
        try:
            ids = _check(db, candidates, name, inputs)
        except ContractViolation:
            raise
        except ValueError as exc:
            record["blocked"].add(str(exc))
            continue
        record["eligible"] += 1
        # Persistence errors must abort the transaction. No failure here can
        # be reclassified as chemistry or shrink the preflight denominator.
        fid = flow.calculate(db, name, ids)["fact_id"]
        if fid not in present:
            present.add(fid)
            record["outputs"].append(fid)
            _record(candidates, flow.lookup(db, fid))
            changed = True
    return changed


def _solve(db, ctx, roots):
    # Rebuild exclusively from source rows. Never seed a later invocation with
    # outputs of an earlier invocation. This invalidates stale downstream facts.
    candidates = defaultdict(list)
    attempted, present = set(), set()
    for row in roots:
        _record(candidates, row)
    order = sorted(flow.CATALOGUE, key=lambda name: name == "magnet_share")
    records = {name: {"blocked": set(), "outputs": [], "eligible": 0} for name in order}
    progress = True
    while progress:
        progress = False
        for name, record in records.items():
            if _try_recipe(db, name, candidates, present, attempted, record):
                progress = True
    for name, record in records.items():
        failures = sorted(record.pop("blocked"))
        finished = record["outputs"]
        reason = "complete" if finished else "missing compatible operands"
        if failures:
            reason = ("partial: " if finished else "") + ", ".join(failures)
        insert(db, "flow_applicability", project_id=ctx[0], statement_id=ctx[1], context_id=key(*ctx),
               formula_id=name, reason=reason, **record)


def _definitions(db):
    from .research_inputs import archived_decision_inputs
    from .comparability import resource_semantic_context
    # Use the signed grade context, not a downstream score. Only observations
    # in that exact scientific statement/edition can use this evidence.
    for snapshot, in db.execute("SELECT snapshot FROM decision_snapshot ORDER BY snapshot"):
        for item in archived_decision_inputs(db, snapshot):
            if item.raw.variable != "grade":
                continue
            members = resource_semantic_context(item).treo_members
            refs = json.loads(item.raw.original_payload).get("statement_context")
            if members and refs:
                definition = dict(chemical_species=members, references=refs, grade_id=item.raw.observation_id,
                                  source_sha=item.source.sha256, rule=item.accepted.reason)
                insert(db, "flow_chemistry", grade_id=item.raw.observation_id, definition=definition)


def expand(db, cas=None):
    """Return a deterministic account, including routes with no usable context."""
    if not db.in_transaction:
        raise RuntimeError("flow expansion requires Store transaction")
    from .mineral_assemblage import relative_assemblages
    distributions = relative_assemblages(db, cas) if cas is not None else []
    flow.register_formulas(db)
    _definitions(db)
    db.execute("DELETE FROM flow_applicability")
    contexts = defaultdict(list)
    for row in _roots(db):
        contexts[tuple(row[k] for k in CONTEXT)].append(row)
    for ctx, inputs in contexts.items():
        _solve(db, ctx, inputs)
    counts = Counter()
    reasons = Counter()
    for name, reason, count in db.execute("""SELECT formula_id,reason,json_array_length(outputs)
                                             FROM flow_applicability ORDER BY context_id,formula_id"""):
        counts[name] += count
        reasons[reason] += 1
    return {"composition_ids": distributions, "contexts": len(contexts), "completed": sum(counts.values()),
            "outputs": {name: counts[name] for name in sorted(flow.CATALOGUE)},
            "assessments": dict(reasons)}
