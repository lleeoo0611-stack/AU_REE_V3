"""SQLite projections for governed decisions. Only Store selections or exact archived replay are inputs."""

from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import json

from .comparability import resource_context
from .contracts import ContractViolation, Entity, ResearchRelease, canonical_json
from .decision import LEAVE_OUT_VERSION, POINT_METHOD_VERSION
from .decision_audit import decision_audit as decision_audit
from .derivations import registered_formula
from .fresh_decision import POLICY_V4, criterion_rows, criterion_utility, comparison_panels, load_policy, policy_sha256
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


# The v4 weights and clipping rules do not themselves authorize a score.
# These names come from the pinned evidence-resolution-v15-peer-scope definition.
_MILESTONES = {"DATED_DFS_REAFFIRMED": "DFS", "ROUTE_SPECIFIC_SCOPING": "Scoping",
               "DATED_PFS_COMPLETED": "PFS", "DATED_PFS_COMPLETION_NOT_CURRENT_OPERATING_STATUS": "PFS"}
_TRANSPARENCY = {"DISCLOSED": 1, "EXPLICIT_UNKNOWN": 1, "INSUFFICIENT": 0}


def _dated_milestone(item, data, definition):
    from .development import reported_calendar_date, review_development_language

    raw = item.raw
    name = definition["meaning"].get(item.candidate.value)
    token = data.get("event_date_token")
    if (not name or name != _MILESTONES.get(data.get("evidence_basis"))
            or raw.observation_role != "HISTORICAL_EVENT" or not raw.event_date
            or not isinstance(token, str) or not token or token not in (item.anchor.quote or "")
            or data.get("scope_label") != item.scope.name
            or data.get("scope_anchor_id") == item.anchor.anchor_id
            or data.get("scope_anchor_id") not in item.validation.evidence_anchor_ids):
        return False
    try:
        return reported_calendar_date(token) == raw.event_date and any(
            stage == name and state == "COMPLETED" for stage, state, _ in
            review_development_language(item.anchor.quote))
    except ValueError:
        return False


def _disclosure_review(item, data, definition):
    # Each of the seven adjudications is required, including explicit, reviewed insufficiency.
    reviews = data.get("reviewed_items")
    if (data.get("definition_version") != definition["definition_version"] or not isinstance(reviews, dict)
            or set(reviews) != {f"TD{i}" for i in range(1, 8)}):
        return False
    total = 0
    for entry in reviews.values():
        if (not isinstance(entry, dict) or entry.get("state") not in _TRANSPARENCY
                or not entry.get("rationale") or not entry.get("scope")
                or entry["scope"] != item.scope.scope_id
                or entry.get("anchor") not in item.validation.evidence_anchor_ids):
            return False
        total += _TRANSPARENCY[entry["state"]]
    with localcontext() as ctx:
        ctx.prec = 34
        return Decimal(item.candidate.value) == Decimal(total * 100) / 7


def _distance_selection(code, item, data):
    from .geography import INFRASTRUCTURE_LAYERS, SITE_ROLES

    return (data.get("geometry_role") in SITE_ROLES and data.get("layer") == INFRASTRUCTURE_LAYERS[code]
            and data.get("distance_crs") == "EPSG:3577" and data.get("complete_layer") is True
            and data.get("measure") == "STRAIGHT_LINE_SPATIAL_PROXIMITY"
            and data.get("site_anchor") != data.get("layer_anchor")
            and all(data.get(k) in item.validation.evidence_anchor_ids for k in ("site_anchor", "layer_anchor"))
            and item.raw.raw_unit == "km" and Decimal(item.raw.raw_value) == Decimal(item.candidate.value))


def supplementary_eligible(code, item, policy):
    """Pass through only already validated release inputs. Commercial scores are exploratory."""
    definition = policy["criteria"][code]
    validation, raw = item.validation, item.raw
    if (code == "C1" or raw.status not in {"REPORTED", "DERIVED"}
            or raw.variable != definition["variable"] or item.candidate.unit != definition["unit"]
            or item.temporal_trace.get("status") != "ELIGIBLE" or not validation.comparable
            or validation.outcome != "VALIDATED" or validation.temporal_decision_id != item.temporal_trace.get("decision_id")
            or raw.anchor_id != item.anchor.anchor_id or raw.source_sha != item.source.sha256
            or item.raw.scope_id != item.scope.scope_id or raw.source_key != item.source.source_key
            or validation.candidate_id != item.candidate.candidate_id or item.accepted.validation_id != validation.validation_id
            or item.candidate.observation_id != raw.observation_id or item.accepted.reason == CENSUS_RESOURCE_RULE
            or item.anchor.anchor_id not in validation.evidence_anchor_ids
            or raw.project_id != item.scope.project_id or item.anchor.source_sha != item.source.sha256
            or raw.observation_role != ("HISTORICAL_EVENT" if code == "D1" else "HISTORICAL_MEASUREMENT")):
        return False
    data = json.loads(raw.original_payload)
    try:
        value = Decimal(item.candidate.value)
        if not value.is_finite() or value < 0:
            return False
        if code == "T1":
            return _disclosure_review(item, data, definition)
        if code == "D1":
            return _dated_milestone(item, data, definition)
        return code in {"I1", "I2", "I3", "I4"} and _distance_selection(code, item, data)
    except (ArithmeticError, ValueError, TypeError):
        return False


def _apply_supplementary(rows, inputs, policy):
    by_quantity = defaultdict(list)
    for item in inputs:
        by_quantity[item.raw.project_id, item.raw.variable].append(item)
    for project, criteria in rows.items():
        for code, definition in policy["criteria"].items():
            if code in {"R1", "S1"}:
                continue
            cell = criteria[code]
            items = by_quantity[project, definition["variable"]]
            if not items:
                cell["reason"] = "NO_APPROVED_SELECTION"
            elif len(items) != 1 or not supplementary_eligible(code, items[0], policy):
                cell["reason"] = "PURPOSE_DIMENSIONS_INCOMPATIBLE"
            else:
                item, = items
                value = item.candidate.value
                cell.update(state="COMPARABLE", reason="RELEASE_BOUND_COMPARABLE_SELECTION",
                            accepted_value=value, utility=criterion_utility(Decimal(value), definition),
                            source_token=item.raw.raw_value, unit=definition["unit"], lineage=[item.lineage()],
                            scientific_context={"scope_id": item.scope.scope_id, "source_sha256": item.source.sha256,
                                                "validation_rules": item.validation.rules_sha,
                                                "event_date": item.raw.event_date,
                                                "variable": item.raw.variable})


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
    _apply_supplementary(criteria, inputs, policy)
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
