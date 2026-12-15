"""Reconcile the Store decision matrix and explain exclusions without scoring candidate facts."""
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata

from .comparability import (research_share, composition_comparison, MREO_VARIABLE, OXIDE_VARIABLES, TOTAL_REO_15, resource_bundle,
                            resource_context, resource_semantic_context, reported_inventory_bounds)
from .contracts import ContractViolation, canonical_json
from .decision import rank_panel
from .documents import DocumentCache, DocumentError
from .fresh_decision import (POLICY_V4, comparison_panels, criterion_utility, load_policy,
                             policy_sha256, scenario_weights)
from .geography import INFRASTRUCTURE_LAYERS
from .research_inputs import CENSUS_RESOURCE_RULE, archived_decision_inputs
from .sources import ContentStore, IntegrityError


def _route(code):
    if code in INFRASTRUCTURE_LAYERS:
        return "qualified site and complete official " + INFRASTRUCTURE_LAYERS[code] + " layer"
    return {
        "D1": "dated completed milestone with explicit project scope",
        "T1": "reviewed TD1 through TD7 with no unverifiable item",
        "C1": "financial milestone codebook remains exploratory",
        "R1": "selected ore, grade and reported total from one resource statement",
        "S1": "same eligible mineral resource and selected four oxides over the complete TREO definition",
    }[code]


def _checked_utilities(db, policy):
    definitions = {code: (unit, json.loads(d), version) for code,unit,d,version in
                   db.execute("SELECT code,unit,definition,version FROM decision_criterion")}
    approved = {code:(d["unit"],d,policy_sha256(POLICY_V4)) for code,d in policy["criteria"].items()}
    if definitions != approved:
        raise ContractViolation("stored criterion rules differ from pinned definitions")
    sql = """SELECT m.code,m.unit,m.value,m.utility,count(a.id) FROM decision_matrix m
             LEFT JOIN decision_lineage l ON l.project_id=m.project_id AND l.code=m.code
             LEFT JOIN fact f ON f.id=l.fact_id AND f.project_id=m.project_id AND f.status='verified'
             LEFT JOIN evidence_anchor a ON a.id=f.anchor_id
             WHERE m.state='COMPARABLE' GROUP BY m.code,m.project_id"""
    for code, unit, value, utility, size in db.execute(sql):
        rule = policy["criteria"][code]
        if code == "R1":
            legal_units = {"kt", "kt TREO"}
        else:
            legal_units = {rule["unit"]}
        number = Decimal(value)
        if not number.is_finite() or unit not in legal_units or criterion_utility(number, rule) != utility:
            raise ContractViolation("invalid criterion amount, unit or utility")
        if size not in {"R1": {3}, "S1": {4,7}}.get(code, {1}):
            raise ContractViolation("criterion lineage lacks required verified project observations")


def _decision_rows(db, policy):
    _checked_utilities(db, policy)
    rows, counts = defaultdict(dict), defaultdict(Counter)
    for project, code, state, reason, utility, version in db.execute(
            "SELECT project_id,code,state,reason,utility,version FROM decision_matrix ORDER BY 1,2"):
        if version != policy_sha256(POLICY_V4):
            raise ContractViolation("decision audit needs the approved matrix version")
        rows[project][code] = {"state": state, "reason": reason, "utility": utility}
        counts[code][reason] += 1
    target = {p for p, in db.execute("SELECT id FROM graph_node WHERE kind='Project'")}
    if set(rows) != target or any(row.keys() != policy["criteria"].keys() for row in rows.values()):
        raise ContractViolation("decision matrix misses projects or criteria")
    return rows, {
        code: dict(definition=definition, requirement=_route(code), reasons=dict(counts[code]),
                   projects=len(rows), eligible=sum(row[code]["state"] == "COMPARABLE" for row in rows.values()))
        for code, definition in policy["criteria"].items()
    }


def _ranks(matrix, weights, policy):
    if len(matrix) < policy["minimum_cohort"]:
        return {}
    return {
        scenario: {method: {k: v.rank for k,v in results.items()} for method,results in
                   rank_panel(matrix, values, policy["promethee_threshold"]).items()}
        for scenario, values in weights.items()
    }


def _omit(rows, panel, code, policy):
    """Dropping one criterion may expand the sample. Neither contrast changes the official panel."""
    kept = [c for c in panel["criterion_codes"] if c != code]
    weights = scenario_weights(kept, policy)
    expanded = {p: {c: row[c]["utility"] for c in kept} for p, row in rows.items()
                if all(row[c]["state"] == "COMPARABLE" for c in kept)}
    fixed = {p: expanded[p] for p in panel["eligible_projects"]}
    return dict(fixed=_ranks(fixed, weights, policy), expanded=_ranks(expanded, weights, policy),
                complete=sorted(expanded), added=sorted(expanded.keys() - fixed.keys()))


def _reconcile(db, results):
    ranks, changes = {}, {}
    for name, result in results.items():
        for scenario, methods in result["point_rankings"].items():
            for method, points in methods.items():
                for project, values in points.items():
                    ranks[name,scenario,method,project] = values["score"], values["rank"]
        for scenario, effects in result["leave_one_out"].items():
            for effect in effects:
                for project, values in effect["projects"].items():
                    changes[name,scenario,effect["type"],effect["removed"],project] = values
    actual = {(n,s,m,p): (v,r) for n,s,m,p,v,r in db.execute("SELECT * FROM ranking_result")}
    sensitivity = {(n,s,t,c,p): json.loads(v) for n,s,t,c,p,v in db.execute("SELECT * FROM sensitivity_result")}
    if ranks != actual or changes != sensitivity:
        raise ContractViolation("persisted point scores or sensitivities differ from decision replay")
    return {"rankings": len(ranks), "sensitivities": len(changes)}


# These phrases identify possible stock amounts. Imprecise disclosures and reserve
# headings are reported separately; even a numerical match does not prove scope.
_DIRECT = re.compile(
    r"(?P<approx>approx(?:imately)?\.?\s+|about\s+|[~≈]\s*)?"
    r"(?<![\d,.])(?P<token>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*"
    r"(?P<unit>kilo[- ]?tonnes|kt|t|tonnes)\s+(?:of\s+)?contained\s+treo\b", re.I
)


def _unselected_tokens(text, page, ore, grade):
    """Test just the published-mass precision gate. This conveys no identity or approval."""
    if (ore.raw.raw_unit != "Mt" or grade.raw.raw_unit not in {"%", "ppm"}
            or not all(re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", x.raw.raw_value or "")
                       for x in (ore, grade))):
        return []
    a, b = (Decimal(x.raw.raw_value.replace(",", "")) for x in (ore,grade))
    da, db = (Decimal((0,(5,),x.as_tuple().exponent-1)) for x in (a,b))
    leads = []
    for match in _DIRECT.finditer(text):
        token = Decimal(match["token"].replace(",", ""))
        amount = token / 1000 if match["unit"].lower() in {"t","tonnes"} else token
        low, high = reported_inventory_bounds(a, da, b, db, amount, grade.raw.raw_unit == "%")
        leads.append({"page":page, "token":match["token"], "unit":match["unit"],
                      "approximate":bool(match["approx"]), "kt":str(amount),
                      "interval_kt":[str(low),str(high)], "point_inside":low<=amount<=high})
    return leads


def source_probe(pages, ore, grade):
    """Record candidate headers, including reserve and heavy mineral lookalikes, never as observations."""
    labels = defaultdict(list)
    anchor = grade.anchor
    inventory_leads = []
    for page, raw in enumerate(pages, 1):
        text = unicodedata.normalize("NFKC", raw).lower()
        if re.search(r"contained\s+treo", text):
            labels["contained TREO in reserve context" if "ore reserve" in text
                   else "contained TREO mention"].append(page)
            inventory_leads.extend(_unselected_tokens(text,page,ore,grade))
        if re.search(r"\bmreo\b|magnet(?:ic)? (?:rare earth|reo)", text):
            labels["magnet mention"].append(page)
        if re.search(r"\bdy\s*tb\b|terbium and dysprosium", text):
            labels["combined DyTb mention"].append(page)
        header = any(all(k.lower() in line for k in OXIDE_VARIABLES)
                     and "=" not in line and "total rare earth" not in line for line in text.splitlines())
        if not all(k.lower() in text for k in OXIDE_VARIABLES):
            continue
        if header:
            labels["four component line"].append(page)
        if re.search(r"\bore reserve\b", text):
            labels["includes reserve"].append(page)
        if re.search(r"\bthm\b", text):
            labels["includes heavy mineral basis"].append(page)
    target = " ".join(pages[anchor.page-1].split()) if anchor.page and anchor.page<=len(pages) else ""
    return dict(pages=len(pages), grade_anchor_found=bool(anchor.quote and " ".join(anchor.quote.split()) in target),
                page_candidates=dict(labels), unselected_prose_leads=inventory_leads)


def _source_check(cas, cache, ore, grade):
    if cas is None:
        return None
    digest = grade.source.sha256
    try:
        source = ContentStore(Path(cas)).read(digest)
        document = cache.pdf(source, digest)
    except (OSError, DocumentError, IntegrityError) as err:
        return {"status": "BLOCKED", "cause": type(err).__name__}
    return {"sha256": digest, "verified": True, **source_probe(document.pages, ore, grade)}


def _inventory(db, pid, fields, matrix, cas, cache):
    grade = fields["grade"][0]
    payload = json.loads(grade.raw.original_payload)
    members = resource_semantic_context(grade).treo_members
    missing, restrictions = [], []
    if not fields.get("contained_treo_kt"):
        missing.append("reported same-statement TREO inventory, not calculated mass")
    if grade.accepted.reason == CENSUS_RESOURCE_RULE:
        restrictions.append("selected for descriptive or derived use only")
    legacy = resource_bundle(fields)
    if grade.raw.category == "INFERRED_ONLY":
        restrictions.append("inferred-only outside composition comparison")
    if not grade.raw.effective_date:
        restrictions.append("publication upper bound cannot replace the S1 estimate date")
    if payload.get("cutoff_analyte") != "TREO" and not legacy.comparable:
        restrictions.append("cutoff outside base composition admission")
    if set(members) != set(TOTAL_REO_15):
        missing.append("exact 15-oxide TREO denominator including yttrium")
    selected = {k: fields[v][0] for k,v in OXIDE_VARIABLES.items() if fields.get(v)}
    primary = resource_context(grade)
    eligible = {k: f for k,f in selected.items() if resource_context(f) == primary}
    if not fields.get(MREO_VARIABLE) and len(eligible) != len(OXIDE_VARIABLES):
        missing.append("approved same-statement selection of whole-ore ppm for " + ", ".join(sorted(OXIDE_VARIABLES.keys() - eligible.keys()))
                       + " or explicitly defined same-statement MREO")
    experimental = research_share(fields,load_policy(POLICY_V4)["s1_admission"])
    refs = db.execute("""SELECT f.quantity, f.id, a.page, a.sha256 = ? FROM fact f
                    JOIN evidence_anchor a ON a.id=f.anchor_id
                    WHERE f.project_id=? AND f.quantity IN ('ndpr','dytb','hree_dytb','magnet_reo')
                    ORDER BY f.quantity, f.id""", (grade.source.sha256,pid)).fetchall()
    alternate = composition_comparison(fields,resource_bundle(fields,r1_v2=True,method_decisions=True,
                                       extended_methods=True),load_policy(POLICY_V4)["s1_admission"])
    inventory, method = db.execute("SELECT inventory_kt,method FROM decision_inventory WHERE project_id=?",
                                   (pid,)).fetchone()
    blocked, = db.execute("""SELECT count(*) FROM decision_binding b JOIN fact f ON b.fact_id=f.id
                         WHERE f.project_id=? AND b.selection_rule IS NOT NULL AND b.replay_status!='PASS'""",
                         (pid,)).fetchone()
    return dict(grade_id=grade.raw.observation_id, source=grade.source.sha256, page=grade.anchor.page,
                alternate=experimental,original_definition=alternate.reason,
                grade=[grade.candidate.value,grade.candidate.unit], inventory_kt=inventory, method=method,
                statement=grade.raw.statement_id, scope=grade.scope.scope_id, effective=grade.raw.effective_date,
                upper_bound=payload.get("effective_date_upper_bound"), category=grade.raw.category,
                cutoff=[payload.get("cutoff_grade"),payload.get("cutoff_unit"),payload.get("cutoff_analyte")],
                label=payload.get("reported_chemical_label"), treo_members=list(members),
                selected_oxides=sorted(eligible), selected_aggregate=bool(fields.get(MREO_VARIABLE)),
                comparable={code:matrix[code]["reason"] for code in ("R1","S1")}, base_resource=legacy.reason,
                missing=missing, restrictions=restrictions, live_blocked=blocked, separate_clues=refs,
                source_check=_source_check(cas,cache,fields["ore_mt"][0],grade))


def composition_trials(inventories, rows, policy):
    """Factorial counterfactuals on the same frozen R1 cohort. No editing of contracts or observations."""
    from itertools import combinations
    axes = ("inferred","publication upper bound","cutoff","chemical definition")
    projects,homogeneous = {},defaultdict(list)
    for pid,record in inventories.items():
        if rows[pid]["R1"]["state"]!="COMPARABLE":
            continue
        required = []
        if record["category"]=="INFERRED_ONLY":
            required.append(axes[0])
        if not record["effective"]:
            required.append(axes[1])
        if record["cutoff"][2]!="TREO" and record["base_resource"]!="RELEASE_BOUND_COMPARABLE_SELECTION":
            required.append(axes[2])
        if (set(record["treo_members"])!=set(TOTAL_REO_15) or
                record["original_definition"]=="COMPOSITION_TREO_CHEMICAL_DEFINITION_UNBOUND"):
            required.append(axes[3])
        original = rows[pid]["S1"]["state"]=="COMPARABLE"
        alternate = record["alternate"]
        # Never score an unknown denominator, even in the nominal chemistry relaxation.
        possible = bool(alternate["value"] and not record["live_blocked"] and set(record["treo_members"])==set(TOTAL_REO_15))
        projects[pid] = dict(required=required,original=original,possible=possible,reason=alternate["reason"],
                             proof=alternate["proof"],publisher_missing=bool(record["live_blocked"]))
        if possible:
            group = "/".join((record["category"],record["cutoff"][2],str(record["effective"] or "upper bound")))
            homogeneous[group].append(pid)
    weights = scenario_weights(["R1","S1"],policy)
    trials = []
    for size in range(len(axes)+1):
        for removed in combinations(axes,size):
            matrix = {}
            for pid,item in projects.items():
                if item["original"]:
                    utility = rows[pid]["S1"]["utility"]
                elif item["possible"] and item["required"] and set(item["required"])<=set(removed):
                    utility = criterion_utility(Decimal(inventories[pid]["alternate"]["value"]),policy["criteria"]["S1"])
                else:
                    continue
                matrix[pid] = {"R1":rows[pid]["R1"]["utility"],"S1":utility}
            trials.append(dict(relax=list(removed),eligible=sorted(matrix),excluded=sorted(projects.keys()-matrix.keys()),
                               rankings=_ranks(matrix,weights,policy)))
    return dict(mode="experimental only",projects=projects,trials=trials,homogeneous=dict(homogeneous))


def decision_audit(db, *, cas=None):
    """Replay every admitted panel and separately test the revised cohort after one criterion is removed."""
    policy = load_policy(POLICY_V4)
    rows, criteria = _decision_rows(db, policy)
    panels, results = comparison_panels(rows, policy)
    reconciliation = _reconcile(db, results)
    sample = {}
    for name, panel in panels.items():
        weights = panel["scenario_weights"]
        actual = {(s,c): w for s,c,w in db.execute(
            "SELECT scenario,code,weight FROM decision_weight WHERE panel=?", (name,))}
        if actual != {(s,c): w for s, values in weights.items() for c,w in values.items()}:
            raise ContractViolation("matrix weights disagree with approved scenario")
        sample[name] = {"eligible": panel["eligible_projects"], "status": results[name]["status"],
                        "ranks": _ranks(panel["benefit_matrix"], weights, policy)}
    panel = panels["issuer_resource_composition"]
    omit = {code: _omit(rows, panel, code, policy) for code in panel["criterion_codes"]}
    snapshot = db.execute("""SELECT s.snapshot FROM decision_snapshot s JOIN decision_matrix m
                        ON s.snapshot=m.context->>'$.source' LIMIT 1""").fetchone()
    inventories = {}
    if snapshot:
        cache = DocumentCache()
        groups = defaultdict(lambda: defaultdict(list))
        for item in archived_decision_inputs(db, snapshot[0]):
            groups[item.raw.project_id][item.raw.variable].append(item)
        inventories = {pid:_inventory(db,pid,fields,rows[pid],cas,cache) for pid,fields in sorted(groups.items())}
    return {"policy": policy_sha256(POLICY_V4), "evidence_policy":policy["v2_rule_artifacts"]["config/evidence_policy.json"], "criteria": criteria, "panels": sample,
            "reconciliation": reconciliation, "experimental_removals": omit,
            "study_removals": {code:_omit(rows,panels["issuer_resource_study"],code,policy)
                               for code in panels["issuer_resource_study"]["criterion_codes"]}, "frozen_inventory": inventories,
            "composition_trials": composition_trials(inventories,rows,policy) if inventories else {},
            "matrix_sha256": sha256(canonical_json(rows).encode()).hexdigest()}
