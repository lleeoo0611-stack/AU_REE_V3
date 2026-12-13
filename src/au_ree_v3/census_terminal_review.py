"""Account for display gaps, simulate alternative rules and audit independent PDF views."""

from collections import defaultdict
import json
import re

from .census_binding_loop import (
    MISSING,
    UNSETTLED,
    audit_result,
    audit_sample,
    snapshot_hash,
    terminal_summary,
    validate_terminal,
)
from .census_display_standard import cell
from .census_field_binding import FIELD_RULES, resolve_binding
from .census_resource_review import measurement_exclusion
from .census_rule_trial import is_resource_field

DECISION = "NEEDS_RESEARCHER_DECISION"
ABSENT = "NOT_IN_SOURCES"
DRAFTS = {
    "APPLICABILITY_UNPROVEN": "未能確定研究階段時，是否另列有具名產品或時程的早期情境？",
    "VALUE_CONFLICT": "同版或同日多值是否依原報段落與用途並列展示？",
    "PROJECT_SCOPE_UNBOUND": "是否另列發行人或區域層級資料，明示沒有單案歸屬？",
    "PUBLICATION_DATE_UNBOUND": "是否另列日期未證實的來源索引，不納入截日統計？",
    "COLUMN_ROLE": "是否另列未確定欄義的原表片段及原始標籤？",
    "JORC_CLASSIFICATION_UNBOUND": "是否另列未區分資源類別的原報總數？",
    "LOCATION_UNBOUND": "是否在詳情另外顯示原報非礦址點及位置角色？",
    "RESOURCE_STATEMENT_UNBOUND": "是否另列不同估算或試驗範圍的原報組成，保留各自分母？",
    "FIELD_BINDING_UNBOUND": "是否增列不同於既有欄位定義的原文描述？",
    "EVIDENCE_UNBOUND": "是否另列僅有原件定位、未證明欄位用途的線索？",
    "NO_SELECTED_MRE": "是否並列多份估算的完整欄組，保留單表範圍？",
    "SOURCE_NOT_DISCLOSED": "是否另列選定估算以外的元素資訊與口徑？",
}


def _table_anchor(project, survey):
    for item in project["cells"]["mre_scope"]["entries"]:
        e = item["evidence"]
        if e.get("sha256") and e.get("page") and survey.pages(e["sha256"]):
            return {
                "table_id": item.get("statement_id") or snapshot_hash([e["sha256"], e["page"], e["locator"]]),
                **{k: e.get(k) for k in ("sha256", "page", "quote", "locator")},
            }


def _observations(field, mark, index):
    attempts = [*mark["binding_attempts"], *(index[ref] for ref in mark["attempts"])]
    for a in attempts:
        if field == "coordinates" and (a.get("locator") or "").startswith("feature=") and a.get("candidate_value"):
            yield {k: a[k] for k in ("sha256", "locator", "quote", "candidate_value", "blocking_reason")}
            continue
        if not (a.get("sha256") and a.get("quote") and a.get("page") and a.get("candidate_value")):
            continue
        if field == "coordinates" and not a.get("coordinates") and not a.get("clause"):
            continue
        if is_resource_field(field) and not re.search(r"\d", str(a["candidate_value"])):
            continue
        if re.search(r"0\s+5\s+10\s*km|MGA\s*zone|\bazimuth\b|hole\s*id", a["quote"], re.I):
            continue
        yield {
            k: a.get(k)
            for k in (
                "sha256",
                "page",
                "locator",
                "quote",
                "candidate_value",
                "unit",
                "blocking_reason",
                "read_method",
                "binding_detail",
            )
        }


def _proposal(field, gate, pid, review, record):
    if len(review["tied"]) > 1 and is_resource_field(field):
        return ("NO_SELECTED_MRE", pid, DRAFTS["NO_SELECTED_MRE"])
    if gate == "NO_SELECTED_MRE":
        return gate, pid, "哪些原件可以核實估算歸屬與範圍？尚不能選定估算。"
    if gate == "VALUE_CONFLICT" and field == "coordinates":
        return gate, pid, "同一登記範圍有多個官方點，是否按圖層並列位置及各自的座標基準？"
    if gate == "APPLICABILITY_UNPROVEN":
        return gate, pid, DRAFTS[gate]
    if field == "deposit_type" and record and record.get("binding_detail") == "VOCABULARY_UNMATCHED":
        term = str(record["candidate_value"]).lower()
        label = re.sub("[^a-z0-9]+", "_", term).strip("_")
        return (
            gate,
            "deposit:" + label,
            f"是否將明示礦床類型的 {term} 納入展示詞彙（草案 deposit_{label}），排除礦物清單與文獻引用？",
        )
    return gate, "all_fields", DRAFTS.get(gate, DRAFTS["EVIDENCE_UNBOUND"])


def _rank(a):
    return (
        bool(a.get("unit")),
        bool(a.get("blocking_reason")),
        bool(a.get("candidate_value")),
        len(a.get("quote", "")),
    )


def _located_candidates(field, mark, index):
    candidates = list(_observations(field, mark, index))
    if field == "coordinates" and mark.get("selection_blocker") == "VALUE_CONFLICT":
        # Same feature may appear via the baseline route and the full layer scan.
        features = {(a["sha256"], a["locator"]): a for a in candidates
                    if (a.get("locator") or "").startswith("feature=")}
        candidates = list(features.values()) or candidates
    return candidates


def _review_anchor(anchor, inventory, proof, gate, witness, missing):
    review = inventory["selection"]
    if anchor and "section_readback" in inventory:
        unresolved = sorted(t["table_id"] for t in review["tables"] if t["blocking_reason"]
                            and (t["sha256"], t["page"]) == (anchor["sha256"], anchor["page"]))
        if unresolved:
            proof["rejected_tables_at_anchor"] = unresolved
            if not witness and not missing and gate not in {"SOURCE_NOT_DISCLOSED", "JORC_CLASSIFICATION_UNBOUND"}:
                gate = proof["blocking_reason"] = inventory.get("section_blocker", "COLUMN_ROLE")
    return gate


def review_unselected(project, inventory, prior, marks, index, survey, ocr, registry, keywords_sha):
    """Certify a negative only after reconciling every numeric lead against the complete scan."""
    pid = project["project_id"]
    scan = inventory.get("mre_rescan", {})
    selection = inventory["selection"]
    scope = project["cells"]["mre_scope"]
    if (scope["entries"] or scope["status"] not in {"NO_MRE_IN_REVIEWED_SOURCES", "NEEDS_VERIFICATION"}
            or selection["tied"]
            or not reviews_absent(inventory) or scan["candidates"] or scan["ambiguous"]
            or scan["missing_sha256"] or any(t["blocking_reason"] not in {
                "PROJECT_SCOPE_UNBOUND", "RESOURCE_STATEMENT_UNBOUND"} for t in selection["tables"])):
        return
    documents = scan["documents"]
    sources = {doc["sha256"] for doc in documents}
    if (not sources or any(not doc.get("all_pages_read") or doc.get("unreadable") for doc in documents)
            or sources != {doc["sha256"] for doc in inventory["documents"]}
            or not sources.issuperset(scope["reviewed_sha256"])):
        return
    fields = [f for p, f in marks if p == pid and prior[p, f]["open_blocker"] == "NO_SELECTED_MRE"]
    if not fields:
        return
    checked = {}
    for field in fields:
        rows = []
        for hit in _located_candidates(field, marks[pid, field], index):
            if hit["sha256"] not in sources:
                return
            row = measurement_exclusion(hit, registry[pid], registry, survey, ocr)
            if not row:
                return
            rows.append(row)
        checked[field] = rows
    # Preserve the complete mention index once, and a source-level witness per cell.
    samples = {}
    for mention in scan["excluded"]:
        samples.setdefault(mention["sha256"], mention)
    examples = [samples.get(h, {"sha256": h, "status": "NO_MATCH"}) for h in sorted(sources)]
    proof = {"documents": documents, "keywords_sha256": keywords_sha, "attempts": examples,
             "scope": "reviewed_documents", "prior_display_status": scope["status"],
             "reviewed_display_status": "NO_MRE_IN_REVIEWED_SOURCES",
             "mention_index_sha256": snapshot_hash(scan["excluded"])}
    if validate_terminal(ABSENT, proof):
        inventory["unselected_review"] = {"proof": proof, "measurements": checked}


def _negative_review(field, inventory, candidates):
    report = inventory.get("unselected_review", {})
    hits = report.get("measurements", {}).get(field)
    if hits is None or len(hits) != len(candidates) or any(
        any(hit.get(k) != v for k, v in candidate.items()) for hit, candidate in zip(hits, candidates)
    ):
        return None
    proof = report["proof"]
    evidence = proof | {"attempts": proof["attempts"] + hits, "excluded_measurements": len(hits)}
    if validate_terminal(ABSENT, evidence):
        if hits or inventory["mre_rescan"]["excluded"]:
            evidence["example"] = (hits or inventory["mre_rescan"]["excluded"])[0]
        return evidence
    return None


def _species_review(field, gate, anchor, inventory, survey, proof):
    if field.startswith("el_") and gate == "SOURCE_NOT_DISCLOSED" and anchor:
        token = field[3:]
        labels = inventory["columns_by_page"].get(f"{anchor['sha256']}:{anchor['page']}", [])
        native = survey.pages(anchor["sha256"])[anchor["page"] - 1].translate(
            str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
        )
        other = [x for x in inventory.get("species_pages",{}).get(field,[])
                 if x[:2]!=[anchor["sha256"],anchor["page"]]]
        if other:
            proof["other_species_pages"] = len(other)
            proof["unlinked_species_example"] = other[0]
            return None
        if token not in re.sub(r"\s+", "", native.lower()) and not any(token in s.lower() for s in labels):
            return ABSENT, proof | {
                "table_id": anchor["table_id"],
                "searched_species": token,
                "scope": "selected_resource_statement",
            }
    return None


def review_gap(key, mark, before, project, inventory, survey, index, missing):
    """Do not infer a negative from an incomplete read or from a rejected measurement."""
    pid, field = key
    review = inventory["selection"]
    docs = inventory["documents"]
    gate = before["open_blocker"]
    candidates = _located_candidates(field, mark, index)
    witness = max(candidates, key=_rank, default=None)
    anchor = _table_anchor(project, survey) if is_resource_field(field) else None
    proof = {"review_id": pid, "blocking_reason": gate, "candidate_count": len(candidates)}
    if witness:
        proof["example"] = witness
    if anchor:
        proof["selected_anchor"] = anchor
    if gate == "NO_SELECTED_MRE" and not anchor and not missing and is_resource_field(field):
        if evidence := _negative_review(field, inventory, candidates):
            return ABSENT, proof | evidence
    gate = _review_anchor(anchor, inventory, proof, gate, witness, missing)
    if species := _species_review(field, gate, anchor, inventory, survey, proof):
        return species
    if gate == "SOURCE_NOT_DISCLOSED" and anchor:
        proof["table_id"] = anchor["table_id"]
    if gate == "APPLICABILITY_UNPROVEN":
        proof["stage"] = project["cells"]["development_stage"]["status"]
    elif not witness and missing:
        return MISSING, proof | {"missing_sha256": sorted(missing)}
    elif is_resource_field(field) and (
        proof.get("rejected_tables_at_anchor") or gate
        in {"COLUMN_ROLE", "RESOURCE_STATEMENT_UNBOUND", "SOURCE_NOT_DISCLOSED", "JORC_CLASSIFICATION_UNBOUND"}
        or inventory.get("mre_rescan", {}).get("ambiguous")
        or len(review["tied"]) > 1
    ):
        proof["table_candidates"] = review["tied"]
    elif not witness and docs and all(doc["all_pages_read"] for doc in docs):
        if gate not in {"VALUE_CONFLICT", "JORC_CLASSIFICATION_UNBOUND", "NO_SELECTED_MRE"} and not (
            is_resource_field(field) and len(review["tied"]) > 1
        ):
            return ABSENT, proof | {"scope": "reviewed_documents", "document_set_sha256": snapshot_hash(docs)}
    if gate == "NO_SELECTED_MRE" and inventory.get("mre_rescan", {}).get("ambiguous"):
        proof["reference_only"] = inventory["mre_rescan"]["ambiguous"][0]
    if not docs and not witness and not missing:
        raise ValueError(f"No source coverage for {key}")
    failed = mark.get("selection_blocker") or (witness or {}).get("blocking_reason") or gate
    if gate == "APPLICABILITY_UNPROVEN":
        failed = gate
    proof.update(failed_condition=failed, alternatives=sorted(candidates, key=_rank, reverse=True)[:3])
    if not witness and docs and not proof.get("reference_only") and not anchor:
        doc = docs[0]
        reference = next(
            (
                (i, line.strip())
                for i, page in enumerate(survey.pages(doc["sha256"]), 1)
                for line in page.splitlines()
                if len(line.strip()) > 15
            ),
            None,
        )
        if reference:
            proof["reference_only"] = {"sha256": doc["sha256"], "page": reference[0], "quote": reference[1]}
    if gate in {"VALUE_CONFLICT", "NO_SELECTED_MRE", "JORC_CLASSIFICATION_UNBOUND"}:
        failed = gate
    proof["failed_condition"] = failed
    proof["policy_group"] = _proposal(field, failed, pid, review, witness)
    return DECISION, proof


def reviews_absent(review):
    return review.get("mre_rescan", {}).get("absent", False) and not review["selection"]["selected"]


def settle_gaps(states, marks, prior, projects, inventory, survey, index, missing):
    for key, mark in marks.items():
        if states[key]["state"] != UNSETTLED:
            continue
        pid, f = key
        result, proof = review_gap(
            key, mark, prior[key], projects[pid], inventory[pid], survey, index, missing.get(key, ())
        )
        states[key] = {"state": result, "evidence": proof, "changed": True, "numeric": False}
        if result == ABSENT and is_resource_field(f) and reviews_absent(inventory[pid]):
            projects[pid]["cells"][f] = cell(
                status="NO_MRE_IN_REVIEWED_SOURCES",
                reason="NO_SELECTED_MRE",
                reviewed=sorted(doc["sha256"] for doc in inventory[pid]["documents"]),
            )
            if proof.get("mention_index_sha256"):
                sample = proof.get("example", {})
                projects[pid]["cells"][f]["mre_review"] = {
                    "measurement_count": proof["excluded_measurements"],
                    "mention_index_sha256": proof["mention_index_sha256"],
                    "sample": {k: sample[k] for k in ("sha256", "page", "quote", "context_quote", "exclusion") if k in sample},
                }
        if result == MISSING:
            projects[pid]["cells"][f] = cell(status="NO_SOURCE", reason="SOURCE_NOT_ACQUIRED")


def proposal_queue(states, inventory):
    """Dry-run a supplementary disclosure panel, never mutate science or count bare hits."""
    groups = defaultdict(list)
    for key, row in sorted(states.items()):
        if row["state"] == DECISION:
            groups[tuple(row["evidence"]["policy_group"])].append(key)
    result = []
    for (gate, subject, draft), keys in groups.items():
        examples, unlocks, projects = [], [], {}
        for key in keys:
            pid, field = key
            ev = states[key]["evidence"]
            a = ev.get("example") or ev.get("selected_anchor") or ev.get("reference_only")
            if a:
                examples.append({"project_id": pid, "column_id": field, **a})
            if gate == "NO_SELECTED_MRE":
                projects[pid] = inventory[pid]["selection"]
            # Only explicitly located, typed, non-ambiguous alternatives can
            # be projected in the simulated supplemental panel.
            choices = {
                str(x["candidate_value"])
                for x in ev["alternatives"]
                if x.get("unit")
                and x.get("page")
                and x.get("quote")
                and str(x["candidate_value"]) in x["quote"]
                and re.search(r"\d", str(x["candidate_value"]))
            }
            if len(choices) == 1 and gate not in {
                "NO_SELECTED_MRE",
                "PUBLICATION_DATE_UNBOUND",
                "APPLICABILITY_UNPROVEN",
                "PROJECT_SCOPE_UNBOUND",
            }:
                unlocks.append([pid, field, next(iter(choices))])
        if len(examples) < 3:
            for pid, field in keys:
                for table in inventory[pid]["selection"]["tables"]:
                    if table["title"]:
                        item = {
                            "project_id": pid,
                            "column_id": field,
                            "sha256": table["sha256"],
                            "page": table["page"],
                            "quote": table["title"],
                            "reference": "context only",
                        }
                        if item not in examples:
                            examples.append(item)
                    if len(examples) >= 3:
                        break
        if len(examples) < 3:
            for key in keys:
                for a in states[key]["evidence"]["alternatives"]:
                    item = {"project_id": key[0], "column_id": key[1], **a}
                    if item not in examples:
                        examples.append(item)
        result.append(
            {
                "failure_condition": gate,
                "subject": subject,
                "proposal": draft,
                "cells": keys,
                "examples": examples[:3],
                "unlock_count": len(unlocks),
                "retain_count": 0,
                "simulation_sha256": snapshot_hash(unlocks),
                "dry_run": unlocks,
                "purpose": "supplemental_display_only",
                "changes_approved_rule": False,
                "affected": len(keys),
                "project_tables": projects,
            }
        )
    return sorted(
        result, key=lambda x: (-x["unlock_count"], -x["affected"], x["subject"], x["failure_condition"])
    )


def audit_terminal(states, inventory, survey, registry, scopes, ocr, seed, *, full=False):
    """Independently re-open PDF blocks, retry literal binding on the alternate view."""
    rows = [dict(project_id=p, column_id=f, **s) for (p, f), s in sorted(states.items())]
    sample = audit_sample(rows, seed, full=full)
    outcomes = []
    import pymupdf

    cache = {}
    for pid, f in sample:
        proof = states[pid, f]["evidence"]
        a = proof.get("example") or proof.get("selected_anchor") or proof.get("reference_only")
        docs = inventory[pid]["documents"]
        if not a and docs:
            a = {"sha256": docs[0]["sha256"], "page": 1}
        check = {"project_id": pid, "column_id": f, "status": "BLOCKED"}
        if a and (a.get("locator") or "").startswith("feature="):
            features = json.loads(survey.cas.read(a["sha256"]))["features"]
            geometry = json.loads(a["quote"])["native_geometry"]
            if any(feature.get("geometry") == geometry for feature in features):
                check.update(sha256=a["sha256"], locator=a["locator"], method="native_geometry",
                             read_sha256=snapshot_hash(geometry), status="CHECKED")
        elif a and a.get("page"):
            sha, page = a["sha256"], a["page"]
            if (sha, page) not in cache:
                with pymupdf.open(stream=survey.cas.read(sha), filetype="pdf") as pdf:
                    cache[sha, page] = pdf[page - 1].get_text("text", sort=True)
            native = cache[sha, page]
            raster = ocr.records.get((sha, page), {}).get("text", "")
            text = native.strip() or raster.strip()
            check.update(
                sha256=sha,
                page=page,
                read_sha256=snapshot_hash(text),
                method="PyMuPDF" if native else "ocr",
                status="CHECKED" if text.strip() else "BLOCKED",
            )
            if proof.get("searched_species") and proof["searched_species"] in re.sub(r"\s+", "", text.lower()):
                check.update(status="MISSED_COMPATIBLE_VALUE", reason="oxide_on_selected_page")
            if f in FIELD_RULES and states[pid, f]["state"] == ABSENT and sha in scopes[pid]:
                for line in text.splitlines():
                    candidate, _ = resolve_binding(
                        f,
                        line,
                        line,
                        registry[pid],
                        scopes[pid][sha],
                        scopes[pid][sha].get("publication_date"),
                        registry=registry,
                    )
                    if candidate:
                        check.update(status="MISSED_COMPATIBLE_VALUE", quote=line, candidate=candidate)
                        break
        outcomes.append(check)
    return audit_result(sample, outcomes, seed)


def final_report(rows, queue, checks, failures):
    totals = terminal_summary(rows)
    columns = list(totals["counts"])
    lines = ["# Census 終態查核", "", "|欄位|" + "|".join(columns) + "|", "|---|" + "---:|" * len(columns)]
    for name, data in sorted(totals["by_column"].items()):
        lines.append("|" + name + "|" + "|".join(str(data[k]) for k in columns) + "|")
    lines.extend(["", "## 待決定事項", "維持現行規則的增量均為 0。試算僅限附註展示，不影響正式研究。"])
    for i, item in enumerate(queue):
        lines.append(
            f"- {item['subject']} {item['proposal']} 涉及 {item['affected']} 格，試算 {item['unlock_count']} 格"
        )
        if i < 20:
            for a in item["examples"]:
                place = f"p.{a['page']}" if a.get("page") else a["locator"]
                lines.append(
                    f"  - {a['project_id']} {a['column_id']} {a['sha256']} {place} {a.get('quote')}"
                )
    lines.extend(
        [
            "",
            "## table_reconcile_failures",
            *(f"- {x['table_id']} {x['check']} {x['alternate_tables']}" for x in failures),
            "",
            f"獨立覆核 {checks['status']}，完成 {checks['completed']}/{checks['sample_size']}，遺漏 {checks['missed']}。",
        ]
    )
    return ("\n".join(lines) + "\n").encode()
