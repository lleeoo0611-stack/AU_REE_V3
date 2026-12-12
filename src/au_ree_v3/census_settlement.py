"""Re-evaluate and close one fixed set of Census display gaps without changing formal data."""

from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import re

from .census_recalculation import recalculate
from .census_binding_loop import RULES, UNSETTLED, snapshot_hash, stop_check, terminal_summary
from .census_display import standard_coverage
from .census_display_evidence import display_temporal
from .census_display_standard import cell
from .census_evidence_locations import resource_attempts_from_text
from .census_field_binding import coordinate_leads, latest_title_list
from .census_government_requery import coordinate_matches
from .census_resource_review import assess_mre, stage_and_class_applicability
from .census_rule_trial import is_resource_field
from .census_table_selection import original_inventory, select_table, table_options
from .census_terminal_review import audit_terminal, final_report, proposal_queue, review_unselected, settle_gaps
from .researcher_resource_rules import (
    COORDINATES,
    LATEST_TITLES,
    OCR_LABELLED,
    SCOPE,
    TENEMENT,
    publication_bound,
)

SEED = 20261212


def _phrases(prior):
    fields = {"deposit_type": 50, "latest_study": 20, "development_stage": 20, "planned_start": 20}
    counts = defaultdict(Counter)
    for mark in prior["attempts"]:
        f = mark["column_id"]
        if f in fields:
            counts[f].update(
                a["candidate_value"]
                for a in mark["binding_attempts"]
                if a.get("binding_detail") == "VOCABULARY_UNMATCHED" and a.get("candidate_value")
            )
    return {f: counts[f].most_common(n) for f, n in fields.items()}


def _positions(reg, scope, survey, qualified, cutoff, build):
    for sha, edition in sorted(scope.items()):
        if edition["kind"] != "pdf":
            continue
        clock = publication_bound(display_temporal(qualified, edition), cutoff)
        for page, text in enumerate(survey.pages(sha), 1):
            if not re.search(r"\d{2}°|\d{2}\.\d{2}|\d{6}", text):
                continue
            for n, line, context, pair, scoped in coordinate_leads(text, reg):
                reason = (
                    "" if scoped and clock else "PROJECT_SCOPE_UNBOUND" if clock else "PUBLICATION_DATE_UNBOUND"
                )
                proof = {
                    "sha256": sha,
                    "page": page,
                    "quote": line,
                    "context_quote": context,
                    "locator": f"PDF page {page}, line {n}",
                    "source_url": edition["url"],
                    "rule_id": COORDINATES,
                    "read_method": ["text_layer"],
                    "candidate_value": pair["value"],
                    "coordinates": pair["coordinates"],
                    "blocking_reason": reason,
                    **clock,
                }
                if not reason:
                    proof["clause"] = {**pair, "binding_basis": "PROJECT_POSITION_PAIR"}
                    proof["entry"] = build("coordinates", proof, reg)
                yield proof


def _field_candidates(key, reg, scope, items, mark, build):
    _, f = key
    if f == "tenements":
        chosen = latest_title_list(items, reg)
        if not chosen:
            return []
        chosen.update(rule_id=LATEST_TITLES, eligible_rule_set=[TENEMENT])
        chosen["entry"] = build(f, chosen, reg)
        mark["binding_attempts"].append(chosen)
        mark["selection_blocker"] = ""
        return [chosen]
    if f in {"development_stage", "planned_start", "latest_study", "deposit_type"}:
        retained = []
        for row in items:
            # Reject attributed peer sections in multi-project compendia.
            if len(scope.get(row["sha256"], {}).get("project_ids", ())) > 1 and mark.get("selection_blocker"):
                row["binding_detail"] = "VALUE_CONFLICT"
                continue
            retained.append(row)
        items = retained
    if f == "planned_start" and items:
        last = max(i["publication_sort_day"] for i in items)
        mark["superseded"] = [
            {"year": i["candidate_value"], "day": i["publication_sort_day"], "sha256": i["sha256"]}
            for i in items
            if i["publication_sort_day"] < last
        ]
    return items


def _register_tables(pid, fields, marks, scope, inventory, review):
    labels = defaultdict(set)
    for sha in scope:
        for table in inventory.get(sha, ()):
            for item in table["cells"]:
                if item["row_label"]:
                    labels[sha, item["page"]].add(item["column_label"])
    review["columns_by_page"] = {f"{s}:{p}": sorted(v) for (s, p), v in labels.items()}
    for f in fields:
        for a in marks[pid, f]["binding_attempts"]:
            k = a.get("sha256"), a.get("page")
            if k not in labels or not a.get("candidate_value") or not is_resource_field(f):
                continue
            matches = [
                c
                for t in inventory.get(k[0], ())
                for c in t["cells"]
                if c["page"] == k[1]
                and c["row_label"]
                and c["column_label"]
                and c["value"] == str(a["candidate_value"])
            ]
            direct = [
                c
                for c in matches
                if c["role"]
                and f.endswith(c["role"])
                and c["unit"]
                and c["classification"]
                and (not a.get("unit") or a["unit"].casefold() == c["unit"].casefold())
            ]
            if direct and len({(c["row_label"], c["column_label"]) for c in direct}) == 1:
                a["physical_column"] = direct[0]
            elif matches and a.get("classification") and a.get("unit"):
                # A prose row may contain an inline label. Do not inherit a
                # page-edge table heading over a whole sentence.
                text = " ".join(a["quote"].split())
                aligned = [
                    c
                    for c in matches
                    if c["quote"] == text and c["classification"] == a["classification"].casefold()
                ]
                unit = a["unit"]
                literal = re.escape(str(a["candidate_value"])) + r"\s*" + re.escape(unit)
                if aligned and re.search(
                    r"\b(?:Inferred|Indicated|Measured) Mineral Resource of " + literal + r"\b", text, re.I
                ):
                    a["physical_column"] = {
                        **aligned[0],
                        "column_label": "Mineral Resource " + unit,
                        "unit": unit,
                        "role": "ore_mt",
                        "binding": "inline_label",
                    }
                elif aligned and re.search(literal + r"\s+TREO\b", text, re.I):
                    a["physical_column"] = {
                        **aligned[0],
                        "column_label": "TREO " + unit,
                        "unit": unit,
                        "role": "treo_grade",
                        "binding": "inline_label",
                    }


def _project_review(proj, reg, fields, scope, inventory, documents, env, ocr, preview, marks, offers, build):
    _, survey, manifest, registry, _, _, _, qualified, _ = env
    pid = reg.project_id
    cutoff = manifest["cutoff"]
    selection, table, clock = select_table(proj, reg, scope, inventory, qualified, cutoff, fields)
    report = {"documents": [documents[sha] for sha in sorted(scope) if sha in documents], "selection": selection}
    if not proj["cells"]["mre_scope"]["entries"] and any(is_resource_field(f) for f in fields):
        result = assess_mre(reg, scope, survey, ocr, registry, qualified, cutoff, set())
        report["mre_rescan"] = result
    _register_tables(pid, fields, marks, scope, inventory, report)
    for f in fields:
        key = pid, f
        if f=="mre_status" and "mre_rescan" in report:
            # Existence is independent of selecting a table or a particular resource class.
            offers[key] = [hit for hit in report["mre_rescan"]["candidates"]
                           if hit["role"]=="SCOPED_MRE" and hit["read_method"]=="text_layer"
                           and re.search(r"\b(?:TREO|REEs?|REO|rare earths?)\b", hit["context_quote"],re.I)]
        elif is_resource_field(f):
            offers.pop(key, None)
        else:
            offers[key] = _field_candidates(key, reg, scope, offers.get(key, []), marks[key], build)
    if table:
        for f, item in table_options(table, clock, scope[table["sha256"]], fields, preview):
            offers.setdefault((pid, f), []).append(item)
            marks[pid, f]["binding_attempts"].append(item)
    if "coordinates" in fields:
        rows = list(_positions(reg, scope, survey, qualified, cutoff, build))
        marks[pid, "coordinates"]["binding_attempts"].extend(rows)
        offers[pid, "coordinates"].extend(i for i in rows if i.get("entry"))
    return report


def _protected_ocr_controls(project, scope, inventory, ocr, open_fields):
    """Rebind pinned OCR text to fresh physical labels outside the writable cohort."""
    pid = project["project_id"]
    controls = {}
    for field, cell in project["cells"].items():
        if field in open_fields or not field.startswith(("mi_", "inf_")) or cell["status"] != "PRESENT":
            continue
        for item in cell["entries"]:
            if item["origin"] != "AS_REPORTED_RESOURCE":
                continue
            proof = item["evidence"]
            h, page = proof["sha256"], proof["page"]
            text = ocr.records.get((h, page), {}).get("text")
            if not text or h not in scope:
                continue
            attempts = controls.setdefault((pid, field), {"binding_attempts": []})["binding_attempts"]
            for role, match in resource_attempts_from_text(scope[h], page, text, "ocr"):
                if (role == field and match["candidate_value"] == item["raw_value"]
                        and match.get("unit") and match["unit"].casefold() == item["raw_unit"].casefold()):
                    attempts.append({**match, "rule_id": OCR_LABELLED})
    _register_tables(pid, [f for _, f in controls], controls, scope, inventory, {})
    return controls


def _label_rates(marks):
    output = {}
    for rule in (OCR_LABELLED, SCOPE):
        pool = [
            [a for a in m["binding_attempts"] if a["rule_id"] == rule and a.get("candidate_value")]
            for m in marks.values()
        ]
        count = sum(bool(g) for g in pool)
        bound = sum(any(a.get("physical_column") for a in group) for group in pool)
        output[rule] = {"candidates": count, "labelled": bound, "ratio": bound / count if count else None}
    return output


def _funnel(marks, chosen, funnel, states):
    report = funnel(marks, chosen)
    for rule, record in report.items():
        gaps = []
        for key, m in sorted(marks.items()):
            passed = [a for a in m["binding_attempts"] if a["rule_id"] == rule and not a["blocking_reason"]]
            if not passed or rule in chosen.get(key, {}).get("rules", ()):
                continue
            ev = states[key]["evidence"]
            reason = (
                m.get("selection_blocker")
                or ev.get("failed_condition")
                or ev.get("blocking_reason")
                or states[key]["state"]
            )
            if states[key]["state"] == "PRESENT":
                reason = "Written through " + ", ".join(states[key]["rules"])
            gaps.append(
                {
                    "cell": key,
                    "reason": reason,
                    "state": states[key]["state"],
                    "candidates": [
                        {k: a.get(k) for k in ("sha256", "page", "candidate_value", "quote")} for a in passed
                    ],
                }
            )
        record["passed_not_written"] = gaps
        if record["passed"] != record["written"] + len(gaps):
            raise ValueError(f"Rule funnel drift: {rule}")
    return report


def _iteration(states, active, chosen, marks, funnel, history, queue):
    rows = [{"project_id": p, "column_id": f, **row} for (p, f), row in sorted(states.items())]
    numeric = Counter(states[k]["evidence_grade"] for k in chosen if states[k].get("numeric"))
    history.append(sum(numeric.values()))
    return {
        "iteration": len(history),
        "rechecked": len(active),
        "terminal_states": terminal_summary(rows),
        "progress_numeric_present": history[-1],
        "progress_numeric_by_grade": dict(numeric),
        "rules": _funnel(marks, chosen, funnel, states),
        "decision_queue": queue,
    }


def _settle(board, prior, marks, offers, reviews, survey, index, apply, choose, funnel, ocr, registry, stamp, cascade=None):
    projects = {p["project_id"]: p for p in board["projects"]}
    parents = {(r["project_id"], r["column_id"]): r for r in prior["terminal_ledger"]}
    states = {k: {"state": UNSETTLED, "changed": False, "evidence": {}} for k in marks}
    if set(states) != {k for k, r in parents.items() if r["state"] == UNSETTLED}:
        raise ValueError("Open key set drift")
    missing = defaultdict(set)
    for row in prior["missing_originals"]:
        for pid, f in row["cells"]:
            if not survey.cas.path(row["sha256"]).exists():
                missing[pid, f].add(row["sha256"])
    for pid, project in projects.items():
        if "mre_rescan" in reviews[pid] and not any(p == pid and is_resource_field(f) for p, f in missing):
            review_unselected(project, reviews[pid], parents, marks, index, survey, ocr, registry,
                              stamp["absence_keywords_sha256"])
    history, iterations = [], []
    approved = {}
    while True:
        active = {k: m for k, m in marks.items() if states[k]["state"] == UNSETTLED}
        if stamp.get("completion") and not active:
            raise ValueError("An empty queue is not a convergence measurement")
        confirmation=bool(stamp.get("completion") and history and not history[-1])
        if cascade:
            cascade(active,confirmation)
        # Re-evaluate productive keys against projected stages before settling negative evidence.
        projected = {k: c for k in marks if (c := choose(offers.get(k, ()), set(RULES)))}
        if any(projected.get(k) != previous for k, previous in approved.items()):
            raise ValueError("Selection drift under fixed source and policy")
        chosen = {k: c for k, c in projected.items() if k in active}
        approved.update(chosen)
        apply(board, states, chosen)
        stage_and_class_applicability(board, states, active, survey)
        if not chosen and (not stamp.get("completion") or confirmation):
            settle_gaps(states, active, parents, projects, reviews, survey, index, missing)
        queue = proposal_queue(states, reviews)
        iterations.append(_iteration(states, active, chosen, active, funnel, history, queue))
        rows = [{"project_id": p, "column_id": f, **row} for (p, f), row in sorted(states.items())]
        iterations[-1].update(
            projection_sha256=snapshot_hash(
                [[*k, v["entry"]["value"]] for k, v in sorted(projected.items()) if v.get("entry")]
            ),
            selection_keys_evaluated=len(marks),
        )
        stop = stop_check(rows, history, None, None, require_audit=False)
        if stamp.get("completion"):
            iterations[-1].update(workset=sorted(active),selected=sorted(chosen),
                                  confirmation=confirmation,
                                  input_sha256=snapshot_hash([confirmation,sorted(active),sorted(approved.keys()-chosen.keys()),
                                                              stamp["completion"]["discovery_sha256"],stamp["policy_sha256"]]))
            if stop["all_cells_settled"]:
                stamp["completion"]["queue_drained"]=True
                break
        elif all(stop.values()):
            break
    return states, rows, history, iterations, stop


def settle_checkpoint(
    board,
    prior,
    environment,
    marks,
    proposals,
    trial,
    ocr,
    preview,
    government,
    stamp,
    publications,
    apply,
    choose,
    build,
    funnel,
    versions,
    derived_group_attempt,
):
    _, survey, m, registry, _, _, editions, qualified, _ = environment
    cutoff = m["cutoff"]
    policy = Path(__file__).resolve().parents[2] / "config/research_profiles/region_ocr_v1.json"
    inventory, documents, failures = original_inventory(
        survey,
        editions,
        ocr,
        stamp["positioned_ocr_sha256"],
        prior.get("location_parent", board["candidate_id"]),
        sha256(policy.read_bytes()).hexdigest(),
        preview if stamp.get("completion") else None,
    )
    reviews, scopes, references = {}, {}, defaultdict(list)
    protected = {}
    for project in board["projects"]:
        pid = project["project_id"]
        fields = sorted(f for p, f in marks if pid == p)
        scope = versions(pid, editions[pid], trial["source_reviews"][pid], survey, qualified)
        scopes[pid] = scope
        protected.update(_protected_ocr_controls(project, scope, inventory, ocr, fields))
        reviews[pid] = _project_review(
            project,
            registry[pid],
            fields,
            scope,
            inventory,
            documents,
            environment,
            ocr,
            preview,
            marks,
            proposals,
            build,
        )
        if "location_parent" in prior:
            from .resource_section import recover_section
            recover_section(project, fields, scope, survey, qualified, cutoff, marks, proposals, reviews[pid])
            from .census_linked_inputs import extend_linked
            from .census_class_lanes import class_subtotals
            extend_linked(project,fields,scope,environment,build,reviews[pid],marks,proposals,_field_candidates)
            for field, offer in class_subtotals(project,scope,survey,qualified,cutoff):
                if field in fields:
                    marks[pid,field]["binding_attempts"].append(offer)
                    proposals.setdefault((pid,field),[]).append(offer)
        for e in project["cells"]["coordinates"]["entries"]:
            if e.get("latitude") and e.get("longitude"):
                references[pid].append((float(e["latitude"]), float(e["longitude"])))
        for a in marks.get((pid, "coordinates"), {}).get("binding_attempts", ()):
            if a.get("coordinates") and not a["blocking_reason"]:
                references[pid].append(tuple(map(float, a["coordinates"])))
    matches, geo = coordinate_matches(
        stamp["government_requery_sha256"],
        survey.cas,
        government[-1]["baseline_routes"],
        board,
        registry,
        cutoff,
        {p for p, f in marks if f == "coordinates"},
        references,
    )
    for pid, details in geo.items():
        for close in details["distance_matches"]:
            if close["ambiguous"] and not matches.get((pid, "coordinates")):
                marks[pid, "coordinates"]["selection_blocker"] = "VALUE_CONFLICT"
    for k, items in matches.items():
        if len({item["candidate_value"] for item in items}) > 1:
            marks[k]["selection_blocker"] = "VALUE_CONFLICT"
        marks[k]["binding_attempts"].extend(items)
        proposals[k] = items
    if "location_parent" in prior:
        stamp["location_parent"] = prior["location_parent"]
    def upstream(project):
        return {f:snapshot_hash(project["cells"][f]) for f in ("latest_study","development_stage","mre_scope")}
    seen_inputs={p["project_id"]:upstream(p) for p in board["projects"]}

    def cascade(active,confirmation=False):
        for project in board["projects"]:
            pid = project["project_id"]
            scope = scopes[pid]
            fields = {f for p,f in active if pid==p}
            args = project, scope, survey, qualified, cutoff, reviews[pid]
            results = list(recalculate(*args))
            if stamp.get("completion"):
                from .census_balance import resolve_balances
                from .census_species_match import match_species
                report=reviews[pid]
                current=upstream(project)
                changes=sorted(k for k,v in current.items() if seen_inputs[pid][k]!=v)
                if changes:
                    report.setdefault("reopened_by",[]).append(changes)
                    if "mre_scope" in changes:
                        recover_section(project,fields,scope,survey,qualified,cutoff,marks,proposals,report)
                    if {"latest_study","development_stage"}.intersection(changes):
                        again=sorted(fields.intersection({"latest_study","development_stage","planned_start",
                                                          "forecast_annual_output","product"}))
                        if again:
                            extend_linked(project,again,scope,environment,build,report,marks,proposals,_field_candidates)
                    seen_inputs[pid]=current
                results.extend(resolve_balances(*args))
                if confirmation or ("species_review" in report and "mre_scope" in changes):
                    for f,option in match_species(project,fields,report,inventory,scope,survey,qualified,cutoff):
                        if option in proposals.get((pid,f),()):
                            continue
                        marks[pid,f]["binding_attempts"].append(option)
                        proposals.setdefault((pid,f),[]).append(option)
            for field, value, proof, extra in results:
                if field not in fields:
                    continue
                metadata = proof["metadata"]
                check = {"status": "PASS", "method": metadata["formula_id"]}
                offer = derived_group_attempt(value, proof, extra, check)
                offer["binding_detail"] = check["method"]
                if metadata.get("direct_quote"):
                    offer["entry"]["origin"] = "AS_REPORTED_RESOURCE"
                    offer["binding_detail"] = "direct contained mass"
                if offer in proposals.get((pid,field),[]):
                    continue
                marks[pid, field]["binding_attempts"].append(offer)
                proposals.setdefault((pid, field), []).append(offer)
            reviews[pid].setdefault("calculation_history",[]).append(reviews[pid]["recalculation"])

    states, rows, history, iterations, stop = _settle(
        board, prior, marks, proposals, reviews, survey, trial["attempt_index"], apply, choose, funnel, ocr, registry, stamp,
        cascade if "location_parent" in prior else None
    )
    if stamp.get("completion"):
        from .census_balance import disposition
        from .census_species_match import remaining_categories
        from .evidence_learning import feedback_experiment
        completion=stamp["completion"]
        completion["remaining"] = disposition(rows, reviews)
        completion["categories"]=remaining_categories(rows,reviews)
        completion["governance_stop"]=set(completion["categories"]) <= {"DATA_GAP","ACCESS_BLOCK"}
        completion["status_changes"]=reconcile_display(board,rows,reviews)
        feedback_experiment(survey.cas.path(completion["database_sha256"]),board,survey.cas,completion["learning"])
    audit = audit_terminal(states, reviews, survey, registry, scopes, ocr, SEED)
    final = audit_terminal(states, reviews, survey, registry, scopes, ocr, SEED + 1, full=True)
    board["coverage"] = standard_coverage(board["projects"], board["columns"])
    all_rows = [r for r in prior["terminal_ledger"] if r["state"] != UNSETTLED] + rows
    queue = iterations[-1]["decision_queue"]
    combined = _label_rates({**protected, **marks})
    if any(not group["labelled"] for group in combined.values()):
        raise ValueError("Missing physically labelled OCR or scope controls")
    report = {
        "schema": "census-field-binding-loop-v3",
        "snapshot": stamp,
        "processed_keys": len(rows),
        "terminal_states": terminal_summary(rows),
        "terminal_ledger": sorted(all_rows, key=lambda r: (r["project_id"], r["column_id"])),
        "numeric_history": history,
        "iterations": iterations,
        "decision_queue": queue,
        "audit": audit,
        "final_audit": final,
        "stop_check": stop,
        "table_reconcile_failures": failures,
        "positioned_label_rates": _label_rates(marks),
        "positive_control_rates": _label_rates(protected),
        "control_cohort": [{"project_id": p, "column_id": f, **row} for (p, f), row in sorted(protected.items())],
        "phrases": _phrases(prior),
        "rule_funnel": _funnel(marks, {k: v for k, v in states.items() if v.get("rules")}, funnel, states),
        "project_reviews": reviews,
        "coordinate_matches": geo,
        "original_pages": sum(d["pages"] for d in documents.values()),
        "originals": len(documents),
        "processed_tables": sum(len(ts) for ts in inventory.values()),
        "table_inventory": inventory,
        "attempts": [{"project_id": p, "column_id": f, **a} for (p, f), a in sorted(marks.items())],
        "additional_attempt_index": prior["additional_attempt_index"],
        "government_requery": government[-1],
        "publication_audit": publications,
        "missing_originals": prior["missing_originals"],
        "ocr_pages": [{"sha256": s, "page": p, **v} for (s, p), v in sorted(ocr.records.items())],
    }
    return report, final_report(rows, queue, final, failures)


def reconcile_display(board,rows,reviews):
    """Remove stale negative assertions only on reviewed open cells. Never create a value here."""
    projects={p["project_id"]:p["cells"] for p in board["projects"]}
    changes=[]
    for row in rows:
        pid,f=row["project_id"],row["column_id"]
        current=projects[pid][f]
        if current["entries"] or current["status"]=="NOT_APPLICABLE":
            continue
        status=current["status"]
        if row["state"]=="NEEDS_RESEARCHER_DECISION" and status!="NEEDS_VERIFICATION":
            projects[pid][f]=cell()
        elif row["state"]=="NOT_IN_SOURCES" and status=="NEEDS_VERIFICATION":
            documents=reviews[pid]["documents"]
            if not documents or not all(x["all_pages_read"] for x in documents):
                continue
            projects[pid][f]=cell(status="NOT_REPORTED",reason="SOURCE_NOT_DISCLOSED",
                                  reviewed=sorted(x["sha256"] for x in documents))
        else:
            continue
        changes.append([pid,f,status,projects[pid][f]["status"]])
    return changes
