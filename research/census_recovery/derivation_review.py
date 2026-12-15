"""Replay Census dependency checks without loading legacy workspaces or writing to selection."""

from collections import Counter, defaultdict
from itertools import product
import json
from pathlib import Path

from au_ree_v3.census_balance import resolve_balances
from au_ree_v3.census_class_lanes import class_subtotals
from au_ree_v3.census_class_section_resources import reported_contained_partition_facts
from au_ree_v3.census_binding_resources import checked_hm_pairs, published_magnet_residual, reported_ndpr_group
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.census_display_standard import cell, entry
from au_ree_v3.census_display_statement_context import oxide_disclosure_counts
from au_ree_v3.census_recalculation import CONTAINED, GROUPS, TARGETS, calculate, resolved_calculation
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.normalization import reported_interval
from au_ree_v3.observations import digest
from research.census_recovery.binding_review import compare_reported
from research.census_recovery.materialize import direct_oxides

RULE = "annual-resource-oxide-grid-v1"
PARTITIONS = Path(__file__).resolve().parents[2] / "config/research_profiles/census_reported_group_lanes_v1.json"
MASS_FIELDS = frozenset(("mre_scope", "mre_date", "mre_cutoff", *CONTAINED, *sum(CONTAINED.values(), ())))
COUNT = "elements_reported"
FORMULAS = frozenset(TARGETS) | {COUNT}
PLAN = ("product", "forecast_annual_output", "planned_start")


def prerequisite(f, cells):
    if f == "elements_reported":
        return sorted(k for k in cells if k.startswith("el_"))
    if f in TARGETS:
        return list(TARGETS[f])
    if f in PLAN:
        return ["latest_study"] + ([] if f == "product" else ["product"])
    if f.startswith(("el_", "mi_", "inf_", "mre_date", "mre_cutoff")):
        return ["mre_scope"]
    return []


def dependencies(fields, cells):
    pending = set(fields)
    while pending:
        ready = sorted(f for f in pending if not pending.intersection(prerequisite(f, cells))
                       and not pending.intersection(alternative_fields(f, cells)))
        if not ready:
            raise ValueError("circular prerequisites", pending)
        yield from ready
        pending.difference_update(ready)


def lineage(record):
    e = record["evidence"]
    m = e["metadata"]
    record["lineage_id"] = digest(
        [record["statement_id"], e["sha256"], e["locator"], record["basis"], record["raw_value"], record["unit"]]
    )
    if record["origin"] == "DISPLAY_DERIVATION":
        record["input_ids"] = []
        for o in m["operands"]:
            source = o["evidence"]
            oid = o.get("lineage_id") or digest(
                [
                    record["statement_id"],
                    source["sha256"],
                    source["locator"],
                    o["species"],
                    o["value"],
                    "% of TREO" if record["material"] == "REPORTED_TREO" else o["unit"],
                ]
            )
            o["lineage_id"] = oid
            record["input_ids"].append(oid)
        m.update(rule=m["formula_id"], input_ids=record["input_ids"])
    return record


def supplemental(panel, ledger, td, survey, cutoff, *, pid=None):
    # Cross-cell controls only. Keep all arithmetic out of the newer project's aggregate fields.
    if pid is None:
        (pid,) = ledger["project_ids"]
    context = pid, {ledger["sha256"]: ledger}, survey, {ledger.get("display_temporal_key", ledger["receipt_sha256"]): td}, cutoff
    first = next(iter(panel.values()))
    meta = first["evidence"]["metadata"]
    terms = [reported_interval(item["raw_value"]) for item in panel.values()]
    total = [sum(row) for row in zip(*terms, strict=True)]
    control = reported_interval(meta["reported_total"])
    audit = dict(
        project_id=pid,
        statement_id=first["statement_id"],
        published_total=meta["reported_total"],
        individual_sum=list(map(str, total)),
        published_interval=list(map(str, control[1:])),
        intervals_overlap=max(total[1], control[1]) <= min(total[2], control[2]),
        input_ids=[x["lineage_id"] for x in panel.values()],
        unit="ppm",
        note="按原報逐位精度計，總品位與各項加總區間未交疊時，不採用重算總品位。下列同列合計均僅作算術檢查。",
    )
    for field, names in GROUPS.items():
        if not all(k in panel for k in names):
            continue
        value, proof, extra = calculate(field, [panel[k] for k in names], context)
        audit[field] = lineage(entry(value, "DISPLAY_DERIVATION", proof, **extra))
    return audit


def excluded_input(item):
    metadata = item["evidence"].get("metadata", {})
    return any(metadata.get(k) is False for k in ("derivation_eligible", "disclosure_count_eligible"))


def measure(i, field, items, project, scope, survey, proof, cutoff):
    """A historical distribution is not an ore grade, even when every species is printed."""

    if any(excluded_input(v) for v in items):
        raise ValueError("歷史展示限定值不得作為合計輸入。")
    if any(v.get("material") == "REPORTED_TREO_VALUATION_BASKET" for v in items):
        raise ValueError("估值樣本涉及未估區，僅展示原報組成。")
    if len({v["statement_id"] for v in items}) != 1:
        raise ValueError("各項不屬同一聲明。")
    edition = scope.get(items[0]["evidence"]["sha256"])
    if not edition:
        raise ValueError("缺同案原件版本。")
    td = TemporalDecision(**edition["temporal_decision"])
    if items[0]["evidence"]["metadata"].get("rule") == RULE:
        panel = {
            k: v
            for k, c in project["cells"].items()
            if k.startswith("el_")
            for v in c["entries"]
            if v["statement_id"] == items[0]["statement_id"]
        }
        audit = supplemental(panel, edition, td, survey, cutoff, pid=i)
        proof["closure"] = {k: v for k, v in audit.items() if k not in GROUPS}
        if not audit["intervals_overlap"]:
            raise ValueError("同版分項合計與原報總品位的捨入區間未交疊。")
    key = edition.get("display_temporal_key", edition["receipt_sha256"])
    value, ev, detail = resolved_calculation(field, items, (i, scope, survey, {key: td}, cutoff))
    return lineage(entry(value, "DISPLAY_DERIVATION", ev, **detail))


def alternative_fields(field, cells):
    """Control inputs can change eligibility, but none is a mandatory addend."""
    if field in CONTAINED:
        return sorted(MASS_FIELDS.intersection(cells).difference(CONTAINED, CONTAINED[field]))
    if field not in GROUPS:
        return ()
    check = set(GROUPS["magnet_reo"])
    if field == "ndpr":
        check.add("magnet_reo")
    elif field == "hree_dytb":
        check.update(("inf_treo_grade", "magnet_reo", "ndpr"))
    return sorted(check.intersection(cells).difference(GROUPS[field]))


def fallback(pid, field, cells, scope, survey, cutoff, audit):
    """Retry approved independent panels only. Never override a scope or arithmetic conflict."""
    required = GROUPS["magnet_reo"]
    if field not in GROUPS or not all(k in cells for k in required):
        return
    by_field = {f: cells[f]["entries"] for f in (*required, *alternative_fields(field, cells))}
    if any(excluded_input(v)
           or v.get("material") in ("REPORTED_TREO_VALUATION_BASKET", "INDICATIVE_MIX")
           or v.get("evidence_grade") == "OCR_UNCHECKED" or "OCR_UNCHECKED" in v["badges"]
           for entries in by_field.values() for v in entries):
        return
    if all(len(by_field[k]) == 1 for k in required):
        parts = [by_field[k][0] for k in required]
        if all(v.get("material", "").startswith("HEAVY_MINERAL") for v in parts):
            h = parts[0]["evidence"]["sha256"]
            if h not in scope:
                return
            e = scope[h]
            key = e.get("display_temporal_key", e["receipt_sha256"])
            qualified = {key: TemporalDecision(**e["temporal_decision"])}
            project = dict(project_id=pid, cells=cells)
            for _, value, proof, extra in checked_hm_pairs(project, [field], scope, survey, qualified, cutoff, audit):
                return value, proof, extra
    sources = {"ndpr": ("magnet_reo",), "hree_dytb": ("inf_treo_grade", "magnet_reo", "ndpr")}.get(field)
    if not sources or not all(len(by_field.get(k, ())) == 1 for k in sources):
        return
    items = [by_field[k][0] for k in sources]
    h = items[0]["evidence"].get("sha256")
    if h not in scope or pid not in scope[h]["project_ids"]:
        return
    temporal = TemporalDecision(**scope[h]["temporal_decision"])
    if not publication_bound(temporal, cutoff):
        return
    if field == "ndpr":
        return reported_ndpr_group(cells, items[0], survey)
    return published_magnet_residual(*items, survey)


def mass_alternatives(pid, field, cells, scope, survey, cutoff):
    """Use certified HM conversions and source-checked class partitions only for contained TREO."""
    if not MASS_FIELDS.issubset(cells) or not cells[CONTAINED[field][0]]["entries"]:
        return
    project = dict(project_id=pid, cells=cells)
    qualified = {e.get("display_temporal_key", e["receipt_sha256"]): TemporalDecision(**e["temporal_decision"])
                 for e in scope.values()}
    context = project, scope, survey, qualified, cutoff
    if field == "mi_treo_kt":
        bindings = json.loads(PARTITIONS.read_bytes())["reported_contained_partitions"]
        if any(pin["project_id"] == pid and pin["source_sha256"] in scope for pin in bindings):
            # A checked printed contained-mass column takes precedence over rounded ore × grade.
            entries = {f: c["entries"] for f, c in cells.items()}
            for _, value, proof, extra in reported_contained_partition_facts(
                    entries, bindings, pid, scope, survey, qualified, cutoff):
                meta = proof["metadata"]
                meta["formula_id"] = meta["display_formula"]["id"]
                meta["input_ids"] = [digest([proof["sha256"], row]) for row in meta["class_rows"].values()]
                yield entry(value, "DISPLAY_DERIVATION", proof, **extra, input_ids=meta["input_ids"])
            return
    for name, offer in class_subtotals(*context):
        if name == field:
            yield lineage(offer["entry"])
    review = {"species_pages": {}}
    for name, value, proof, extra in resolve_balances(*context, review):
        if name == field:
            yield lineage(entry(value, "DISPLAY_DERIVATION", proof, **extra))


def evaluate(pid, field, cells, scope, survey, conflict, cutoff, *, controls=True):
    items = {f: cells[f]["entries"] for f in prerequisite(field, cells)}
    if field == COUNT:
        if conflict:
            return [], dict(conflict=conflict)
        items, counts = direct_oxides(items), []
        for value, proof, extra in oxide_disclosure_counts(items):
            components = [
                v for vs in items.values() for v in vs if v["statement_id"] == extra["statement_id"]
            ]
            proof["metadata"].update(
                input_ids=[digest(v) for v in components],
                time_and_scope=components[0]["evidence"]["metadata"],
                rule="oxide_disclosure_counts",
                formula="distinct published oxide fields / 15",
                precision="INTEGER_COUNT",
            )
            counts.append(entry(value, "REVIEWED_ORIGINALS", proof, **extra))
        return counts, {"statements": len(counts)}
    audit = dict(missing=[k for k, v in items.items() if not v], rejected=[])
    if any(v.get("material") == "INDICATIVE_MIX" for rows in items.values() for v in rows):
        audit["rejected"].append("歷史礦床示意組成不能用於現行資源彙總。")
        items = {k: [v for v in vals if v.get("material") != "INDICATIVE_MIX"] for k, vals in items.items()}
        audit["missing"] = [k for k, v in items.items() if not v]
    if conflict:
        return [], dict(audit, conflict=conflict)
    choices = []
    for values in product(*items.values()):
        try:
            choices.append(measure(pid, field, values, dict(cells=cells), scope, survey, audit, cutoff))
        except ValueError as exc:
            audit["rejected"].append(str(exc))
    if controls and not choices and not cells[field]["entries"] and "closure" not in audit:
        if field in CONTAINED:
            choices.extend(mass_alternatives(pid, field, cells, scope, survey, cutoff))
        elif result := fallback(pid, field, cells, scope, survey, cutoff, audit):
            value, proof, extra = result
            choices.append(lineage(entry(value, "DISPLAY_DERIVATION", proof, **extra)))
        if choices:
            audit["alternative"] = choices[0]["evidence"]["metadata"]["formula_id"]
    audit["eligible"] = len(choices)
    if len(choices) == 1 and cells[field]["entries"]:
        if comparison := compare_reported(choices[0], cells[field]["entries"], items):
            audit["display_comparison"] = comparison
    return choices if len(choices) == 1 else [], audit


def input_trace(item):
    """Keep printed units and values beside the normalized quantities and their identity."""
    proof = item["evidence"]
    metadata = proof.get("metadata", {})
    context = ("excluded_from_estimate", "interpretation_anchor", "section", "historical_scope",
               "printed_species_sum", "reported_total", "disclosure_count_eligible")
    fields = ("origin", "statement_id", "scope", "category", "material", "basis", "statement_date",
              "value", "unit", "raw_value", "raw_unit", "lineage_id", "native_precision")
    ev = ("sha256", "page", "locator", "quote", "temporal_decision_id")
    return dict(entry_id=digest(item), **{k: item[k] for k in fields if item.get(k)},
                evidence={k: proof[k] for k in ev if proof.get(k)},
                constraints={k: metadata[k] for k in context if k in metadata}, cutoff=metadata.get("cutoff"))


def formula_family(field):
    if field == COUNT:
        return "distinct published oxide fields / 15"
    if field in GROUPS:
        return "census-display-oxide-sum-v1"
    if field in TARGETS:
        return "contained-treo-from-mt-ppm-v1 | contained-treo-from-mt-pct-v1"
    return None


def accepted_links(projects):
    links = defaultdict(set)
    for pid, pr in projects.items():
        for c in pr["cells"].values():
            for v in c["entries"]:
                links[v["evidence"].get("sha256")].add(pid)
    return links


def register(scopes, pid, ed, members, cutoff):
    h = ed["sha256"]
    existing = scopes[pid].get(h)

    def preference(row):
        td = row["temporal_decision"]
        return (
            pid not in row["project_ids"],
            not td["publication_date"],
            td["cutoff"] != cutoff,
            pid not in row.get("issuer_listing", {}),
            td["earliest_proven_public_date"] or "",
            row["receipt_sha256"],
        )

    scoped = ed if pid in ed["project_ids"] else dict(ed, project_ids=sorted(members | {pid}))
    if not existing or preference(scoped) < preference(existing):
        scopes[pid][h] = scoped


def scope_index(editions, board):
    """Use existing approved entry links only. A new route cannot grant itself project ownership."""
    from research.census_recovery.statement_review import eligibility

    links = accepted_links({p["project_id"]: p for p in board["projects"]})
    cutoff = board["cutoff"]
    scoped = defaultdict(dict)
    for edition in editions:
        h = edition["sha256"]
        members = set(edition["project_ids"])
        for pid in members | links[h]:
            bound = dict(edition, project_ids=sorted(members | {pid}))
            if eligibility(bound, pid, h, cutoff):
                register(scoped, pid, edition, members, cutoff)
    return scoped


def review_one(route, cells, scope, survey, cutoff, use_controls):
    pid, field = route["project_id"], route["column_id"]
    fields = prerequisite(field, cells)
    inputs = {k: [input_trace(v) for v in cells[k]["entries"]] for k in fields}
    present = [k for k in fields if inputs[k]]
    controls = {k: [input_trace(v) for v in cells[k]["entries"]] for k in alternative_fields(field, cells)
                if cells[k]["entries"]}
    logic = formula_family(field)
    row = dict(project_id=pid, column_id=field, route=route["gate"], formula=logic, inputs=inputs, controls=controls,
               missing=[k for k in fields if not inputs[k]], decision=route.get("decision"))
    if not logic:
        # These depend on a completed study and/or a product. Neither implies a rate or a date.
        return dict(row, result="plan evidence", reason=route["reason"]), []
    conflict = route["reason"] if route["gate"] == "statement or value conflict" else None
    values, audit = evaluate(pid, field, cells, scope, survey, conflict, cutoff, controls=use_controls)
    if values:
        result = "derived"
    elif len(present) == len(fields) or audit.get("rejected") or conflict:
        result = "incompatible inputs"
    else:
        result = "partial inputs" if present else "absent inputs"
    row.update(result=result, audit=audit, reason=route["reason"])
    return row, values


def changeset(board, routes, additions):
    """Overlay accepted display inputs only. A derived replay cannot replace an existing cell."""
    if board["candidate_id"] != routes["candidate"]:
        raise ValueError("mismatched candidate")
    cells = {p["project_id"]: p["cells"].copy() for p in board["projects"]}
    pending = defaultdict(dict)
    for row in routes["cells"]:
        if row["added"]:
            continue
        pid, field = row["project_id"], row["column_id"]
        if field in pending[pid] or cells[pid][field]["status"] in ("PRESENT", "NOT_APPLICABLE"):
            raise ValueError("invalid or duplicate gap", pid, field)
        pending[pid][field] = row
    for change in additions:
        pid, field = change["project_id"], change["column_id"]
        values = [change["entry"], *change.get("extra_entries", ())]
        if field not in pending[pid] or cells[pid][field]["entries"]:
            raise ValueError("not a new gap", pid, field)
        if any("VERIFIED" in v["badges"] or v.get("formal_key") for v in values):
            raise ValueError("display additions cannot nominate formal science")
        cells[pid][field] = cell(values)
    return cells, pending


def retained_checks(board, projects, scoped, survey, use_controls):
    """Compare changed inputs to filled outputs without editing the frozen versions."""
    from research.census_recovery.evidence_links import compare_value

    for project in board["projects"]:
        pid, old = project["project_id"], project["cells"]
        cells = projects[pid]
        changed = {f for f in cells if cells[f] is not old[f]}
        if not changed:
            continue
        for f in sorted(FORMULAS.intersection(old)):
            inputs = set(prerequisite(f, cells)).union(alternative_fields(f, cells))
            if not old[f]["entries"] or not inputs.intersection(changed):
                continue
            values, audit = evaluate(pid, f, cells, scoped[pid], survey, None, board["cutoff"], controls=use_controls)
            yield dict(project_id=pid, column_id=f, changed=sorted(inputs.intersection(changed)),
                       retained=digest(old[f]), audit=audit,
                       comparison=[compare_value(v, old[f]["entries"]) for v in values])


def review_gaps(board, routes, editions, survey, additions=(), *, use_controls=True):
    """Topological replay reaches closure in one pass. Never fill a missing operand with zero."""
    projects, pending = changeset(board, routes, additions)
    scoped = scope_index(editions, board)
    rows, gains = [], []
    for pid, work in sorted(pending.items()):
        cells = projects[pid]
        for f in dependencies(work, cells):
            route = work[f]
            if f not in FORMULAS and route["gate"] != "missing prerequisite":
                continue
            row, values = review_one(route, cells, scoped[pid], survey, board["cutoff"], use_controls)
            rows.append(row)
            if cells[f]["entries"]:
                row["result"] = "direct addition"
            elif values:
                cells[f] = cell(values)
                row["outputs"] = [digest(v) for v in values]
                gains.append(dict(project_id=pid, column_id=f, method="recalculation",
                                  entry=values[0], extra_entries=values[1:],
                                  note="依同版聲明及合格分項重算，輸入與精度見證據。"))
    metrics = dict(formula_gaps=sum(bool(r["formula"]) for r in rows), additions=len(gains),
                   routes=dict(Counter(r["route"] for r in rows)), outcomes=dict(Counter(r["result"] for r in rows)))
    retained = list(retained_checks(board, projects, scoped, survey, use_controls))
    return dict(rows=rows, additions=gains, metrics=metrics, retained=retained)


def masked_replay(board, editions, survey):
    """Control, not yield. Hide every single unambiguous calculated display output in one batch."""
    projects, expected, work = [], {}, []
    for project in board["projects"]:
        cells = project["cells"].copy()
        pid = project["project_id"]
        for field in sorted(FORMULAS.intersection(cells)):
            values = cells[field]["entries"]
            if len(values) != 1 or values[0]["origin"] not in ("DISPLAY_DERIVATION", "REVIEWED_ORIGINALS"):
                continue
            if values[0]["badges"] != ["CALCULATED"]:
                continue
            expected[pid, field] = values[0]
            cells[field] = cell()
            work.append(dict(project_id=pid, column_id=field, added=False, gate="masked", reason="control"))
        projects.append(dict(project_id=pid, cells=cells))
    masked = dict(board, projects=projects)
    routes = dict(candidate=board["candidate_id"], cells=work)
    score = {}
    rows = []
    for use_controls, label in ((False, "operand_only"), (True, "linked_controls")):
        run = review_gaps(masked, routes, editions, survey, use_controls=use_controls)
        outputs = {(r["project_id"], r["column_id"]): r for r in run["additions"]}
        counts = Counter()
        for key, reference in sorted(expected.items()):
            choice = outputs.get(key, {})
            measured = choice.get("entry")
            match = measured and not choice["extra_entries"] and all(
                measured[k] == reference[k] for k in ("value", "unit"))
            if not measured:
                result = "abstained"
            elif not match:
                result = "different value or unit"
            elif (reference["statement_id"] != measured["statement_id"]
                  or reference["evidence"]["sha256"] != measured["evidence"]["sha256"]):
                result = "different statement or document"
            else:
                result = "matched"
            counts[result] += 1
            rows.append(dict(project_id=key[0], column_id=key[1], method=label, result=result,
                             expected=digest(reference), computed=digest(measured) if measured else None))
        score[label] = dict(counts)
    return dict(candidate=board["candidate_id"], n=len(expected), scores=score, rows=rows)
