"""SQLite projections for governed decisions. Only Store selections or exact archived replay are inputs."""

from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import json

from .comparability import resource_context
from .contracts import ContractViolation, Entity, ResearchRelease, canonical_json
from .decision import LEAVE_OUT_VERSION, POINT_METHOD_VERSION
from .derivations import registered_formula
from .fresh_decision import POLICY_V4, criterion_rows, comparison_panels, load_policy, policy_sha256
from .research_graph import anchor, edge, fact, insert, node
from .research_inputs import (
    CENSUS_RESOURCE_RULE, archived_decision_inputs, checked_research_inputs, decision_witness,
)
from .resource_policy import RELEASE_PIN


def _project_measurement(db, item, origin, selected):
    """Expose one already validated Store record as a graph fact, with its original ID."""
    raw, normalized, proof = item.raw, item.candidate, item.anchor
    details = {"table": proof.table, "row": proof.row, "column": proof.column}
    evidence = anchor(db, raw.source_sha, proof.page, proof.locator, proof.quote, details)
    statement_id = raw.statement_id
    if statement_id:
        node(db, statement_id, "ResourceStatement")
        edge(db, raw.project_id, "HAS_STATEMENT", statement_id, rule="native statement", anchor_id=evidence,
             status="verified" if selected else "candidate")
    state = "conflict" if item.validation.outcome == "SCIENTIFIC_CONFLICT" else "candidate"
    row = json.loads(raw.original_payload)
    cutoff = [row.get(k) for k in ("cutoff_grade", "cutoff_unit", "cutoff_analyte")]
    return fact(db, raw.project_id, raw.variable, raw.raw_value, id=raw.observation_id,
               status="verified" if selected else state, origin=origin,
               unit=raw.raw_unit, normalized_value=normalized.value, normalized_unit=normalized.unit,
               statement_id=statement_id, scope=raw.scope_id, material=raw.material_basis,
               species=raw.chemical_basis, basis=raw.denominator_basis, category=raw.category,
               effective_date=raw.effective_date, anchor_id=evidence,
               cutoff=" ".join(map(str, cutoff)) if None not in cutoff else None)


def _bind_observation(store, statement, item, snapshot, rule, unavailable):
    db = store.connection
    for record in (item.anchor, item.raw, item.candidate, item.validation):
        store.add(record)
    raw, normalized, proof = item.raw, item.candidate, item.anchor
    oid = _project_measurement(db, item, "archived-raw", rule)
    inputs = (item.validation, normalized, raw, statement.source, statement.scope, proof, statement.decision)
    witness = decision_witness(snapshot, rule, [canonical_json(x.to_dict()) for x in inputs])
    insert(db, "decision_binding", fact_id=oid, validation_id=item.validation.validation_id,
           snapshot=snapshot, selection_rule=rule, replay_status="BLOCKED" if unavailable else "PASS",
           validation_sha=witness)
    insert(db, "fact_validation", fact_id=oid, purpose="frozen observation replay",
           status=item.validation.outcome, reason=item.validation.reason, rule=item.validation.rules_sha,
           version=snapshot, metadata={"missing_live_proof": unavailable, "anchor": proof.anchor_id})


def import_decisions(store, observations_path, *, manifest, bindings=None):
    """One-time restoration. No release, new selection or trust credential is created."""
    from .migration.decision_archive import OBSERVATIONS, SOURCES, review

    originals, statements, proposal, missing = review(observations_path, manifest, bindings=bindings)
    ids = set()
    blocked = []
    for statement in statements:
        store.add(statement.project)
        store.add(statement.scope)
        store.add_source(statement.source, originals[statement.source.sha256])
        for item in statement.measurements:
            oid = item.raw.observation_id
            if oid in ids:
                raise ContractViolation("duplicate archived observation identity")
            ids.add(oid)
            rule = proposal.selection_rule(oid) if oid in proposal.selected else None
            unavailable = missing.get(statement.source.sha256)
            if unavailable and rule:
                blocked.append(oid)
            _bind_observation(store, statement, item, OBSERVATIONS, rule, unavailable)
    for pid, formal_id in store.connection.execute(
            """SELECT f.project_id,f.id FROM fact f JOIN archive_entry a ON a.fact_id=f.id
               WHERE f.status='formal' AND a.formal_variable='contained_treo_kt'"""):
        insert(store.connection, "decision_reference", project_id=pid, formal_id=formal_id)
    insert(store.connection, "decision_snapshot", snapshot=OBSERVATIONS, manifest=SOURCES,
           total=len(ids), selected=len(proposal.selected))
    return dict(snapshot=OBSERVATIONS, manifest=SOURCES, observations=len(ids), pdfs=len(originals),
                frozen_selections=len(proposal.selected), missing_publisher_receipts=missing,
                independently_rechecked=len(proposal.selected)-len(blocked), blocked_live_selection=sorted(blocked))


def _check_inventory(db, project, fields, comparison):
    ore, grade = fields["ore_mt"], fields["grade"]
    if resource_context(ore) != resource_context(grade) or ore.candidate.unit != "Mt":
        raise ContractViolation("mismatched resource statement")
    suffix = {"ppm": "ppm", "%": "pct"}[grade.candidate.unit]
    formula = registered_formula(f"contained-treo-from-mt-{suffix}-v1")
    with localcontext() as ctx:
        ctx.prec = len(ore.candidate.value) + len(grade.candidate.value) + 12
        computed = Decimal(ore.candidate.value) * Decimal(grade.candidate.value) * Decimal(formula.factor)
    reported = fields.get("contained_treo_kt")
    if reported and comparison["state"] != "COMPARABLE":
        raise ContractViolation("selected inventory failed the governed R1 check")
    mass = Decimal(reported.candidate.value) if reported else computed
    formal_id, original = db.execute(
        """SELECT f.id,f.value FROM fact f JOIN decision_reference a ON a.formal_id=f.id
           WHERE f.project_id=? AND a.project_id=f.project_id AND f.status='formal'""",
        (project,)).fetchone()
    if mass != Decimal(original):
        raise ContractViolation("inventory no longer equals the formally accepted mass")
    insert(db, "decision_inventory", project_id=project, ore_id=ore.raw.observation_id,
           grade_id=grade.raw.observation_id, reported_id=reported.raw.observation_id if reported else None,
           formal_id=formal_id, computed_kt=str(computed), inventory_kt=original,
           method="reported" if reported else "derived", formula_version=formula.formula_id)


def _verify_snapshot(db, inputs, criteria):
    by_project = defaultdict(dict)
    for entry in inputs:
        project = by_project[entry.raw.project_id]
        if entry.raw.variable in project:
            raise ContractViolation("ambiguous frozen selection")
        project[entry.raw.variable] = entry
    for project, fields in by_project.items():
        _check_inventory(db, project, fields, criteria[project]["R1"])
    return len(by_project)


def _write_matrix(db, rows, policy, version, source):
    for code, definition in policy["criteria"].items():
        insert(db, "decision_criterion", code=code, version=version, unit=definition["unit"], definition=definition)
    for project, criteria in rows.items():
        for code, item in criteria.items():
            insert(db, "decision_matrix", code=code, project_id=project, value=item["accepted_value"],
                   unit=item["unit"], utility=item["utility"], state=item["state"], reason=item["reason"],
                   version=version, context={"source": source, "scientific_context": item["scientific_context"],
                                             "derivation": item["derivation"]})
            for lineage in item["lineage"]:
                insert(db, "decision_lineage", project_id=project, code=code, fact_id=lineage["observation_id"])


def _save_panel(db, panel, definition, result, version):
    for scenario, weights in definition["scenario_weights"].items():
        insert(db, "decision_panel", panel=panel, scenario=scenario, cohort_count=result["eligible_count"],
               min_count=result["minimum_cohort"], status=result["status"],
               point_version=POINT_METHOD_VERSION, sensitivity_version=LEAVE_OUT_VERSION)
        for code, weight in weights.items():
            insert(db, "decision_weight", panel=panel, scenario=scenario, code=code, weight=weight, version=version)
        for method, ranking in result["point_rankings"].get(scenario, {}).items():
            for project, estimate in ranking.items():
                insert(db, "ranking_result", panel=panel, scenario=scenario, method=method, project_id=project, **estimate)
        for change in result["leave_one_out"].get(scenario, ()):
            for project, change_set in change["projects"].items():
                insert(db, "sensitivity_result", panel=panel, scenario=scenario, change_type=change["type"],
                       removed=change["removed"], project_id=project, metadata=change_set)


def _current_inputs(store, release_id, policy):
    release = store.get(ResearchRelease, release_id)
    expected = policy["r1_admission"]["selection_policy_sha256"]
    if not release or (release.result_fingerprints or {}).get(RELEASE_PIN) != expected:
        raise ContractViolation("wrong resource policy on decision release")
    db = store.connection
    inputs = checked_research_inputs(store, release, purpose="MCDA")
    for pid in release.cohort:
        project = store.get(Entity, pid)
        node(db, pid, "Project", project.name)
    for item in inputs:
        raw = item.raw
        previous = db.execute("SELECT replay_status FROM decision_binding WHERE fact_id=?",
                              (raw.observation_id,)).fetchone()
        if previous and previous[0] != "PASS":
            raise ContractViolation("archival evidence without its live receipt cannot be promoted")
        oid = _project_measurement(db, item, "archived-raw" if previous else "store-selection", True)
        insert(db, "fact_validation", fact_id=oid, purpose="research decision",
               status=item.validation.outcome, reason=item.validation.reason,
               rule=item.validation.rules_sha, version=release_id,
               metadata={"selection": item.accepted.acceptance_id, "anchor": item.anchor.anchor_id})
    return inputs


def rebuild_decisions(db, *, store=None, release_id=None):
    """Produce the matrix and sensitivities in the caller's transaction, from SQLite only."""
    if not db.in_transaction:
        raise RuntimeError("decision replay requires a Store transaction")
    if (store is None) != (release_id is None) or (store is not None and store.connection is not db):
        raise ContractViolation("provide the same Store and one release ID")
    policy = load_policy(POLICY_V4)
    snapshots = db.execute("SELECT snapshot,total,selected FROM decision_snapshot").fetchall()
    source = "no selections"
    frozen, inputs = (), ()
    if release_id:
        source = release_id
        inputs = _current_inputs(store, release_id, policy)
    elif snapshots:
        (source, total, expected), = snapshots
        frozen = archived_decision_inputs(db, source)
        if len(frozen) != expected or db.execute("SELECT count(*) FROM decision_binding").fetchone()[0] != total:
            raise ContractViolation("incomplete frozen observation bindings")
        inputs = [x for x in frozen if x.accepted.reason != CENSUS_RESOURCE_RULE]
    projects = [p for p, in db.execute("SELECT id FROM graph_node WHERE kind='Project' ORDER BY id")]
    criteria = criterion_rows(projects, inputs, policy, None)
    inventory = _verify_snapshot(db, frozen, criteria) if frozen else 0
    panels, results = comparison_panels(criteria, policy)
    fingerprint = policy_sha256(POLICY_V4)
    for table in ("decision_panel", "decision_matrix", "decision_weight", "decision_criterion"):
        db.execute(f"DELETE FROM {table}")
    _write_matrix(db, criteria, policy, fingerprint, source)
    for panel, definition in panels.items():
        _save_panel(db, panel, definition, results[panel], fingerprint)
    counts = Counter(code for row in criteria.values() for code, cell in row.items() if cell["state"] == "COMPARABLE")
    return dict(source=source, policy=fingerprint, inventory=inventory, comparable=sum(counts.values()),
                criteria=dict(counts), joint=results["issuer_resource_composition"]["eligible_count"],
                rankings=db.execute("SELECT count(*) FROM ranking_result").fetchone()[0],
                sensitivities=db.execute("SELECT count(*) FROM sensitivity_result").fetchone()[0])
