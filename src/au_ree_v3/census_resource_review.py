"""Survey each registered statement and make reproducible scoped Census dispositions."""

import re

from .census_binding_loop import UNSETTLED
from .census_rule_trial import is_resource_field
from .census_display_standard import cell, entry
from .census_evidence_locations import is_resource_definition
from .census_field_binding import registered_subject_conflict
from .census_binding_resources import MI_FIELDS, inferred_proof
from .issuer_status import index_scope_aliases
from .observations import NUMBER
from .researcher_resource_rules import INFERRED_ONLY, SCOPE, publication_bound
from .census_display_evidence import display_temporal
from .resource_statement_text import registered_resource_scope

_MRE = re.compile(r"\b(?:mineral resources?(?: estimates?)?|MRE|JORC)\b", re.I)
_NON_STATEMENT = re.compile(r"\b(?:exploration target|not (?:a |an |yet |been )?(?:mineral|estimate)|"
                            r"no (?:current |JORC[- ]compliant )?mineral resource|"
                            r"terms? (?:and definitions?|used)|glossary|competent person|criteria|commentary|"
                            r"reasonable prospects for eventual economic extraction|reporting (?:standard|code))\b", re.I)
_TENTATIVE = re.compile(r"\b(?:potential (?:for|to)|could|aims? to|planned|expected|may|will)\b", re.I)
_MASS = re.compile(rf"(?<![\d.]){NUMBER}\s*(?:Mt\b|[kM]?tonnes\b|million tonnes\b)", re.I)
_TREO = re.compile(r"\b(?:TREO|REO|rare earth oxides?|heavy mineral sands?|niobium|Nb2O5)\b", re.I)
_AFFIRM = re.compile(r"\b(?:announces?|published|released|containing|comprises?|estimated|maiden|initial|total)\b", re.I)
_TITLE = re.compile(r"\b(?:Table\s+[A-Z]?\d|Statement of Mineral Resources|Mineral Resource Estimate)\b", re.I)
_OTHER_COMMODITY = re.compile(r"\b(?:gold|tin|lithium|iron ore|coal|zinc|nickel|copper|uranium)\s+(?:mineral\s+)?resources?\b", re.I)
_STAGE_COLUMNS = frozenset({"planned_start", "forecast_annual_output", "product"})
_EXPLORATION_CODES = {"A", "A1", "A2"}


def _names(project):
    names = [re.escape(alias) for alias in index_scope_aliases(project) if len(alias) >= 4]
    return re.compile(r"(?<!\w)(?:" + "|".join(names) + r")(?!\w)", re.I) if names else re.compile(r"(?!)")


def _line_role(text, window, names):
    if _NON_STATEMENT.search(text) or is_resource_definition(text):
        return "NOT_A_VALUE"
    if _OTHER_COMMODITY.search(text) and not _TREO.search(text):
        return "OTHER_COMMODITY"
    if _TENTATIVE.search(text) and not _MASS.search(text):
        return "NOT_A_VALUE"
    if (_MASS.search(window) and _TREO.search(window) and names.search(window)
            and (_AFFIRM.search(text) or _TITLE.search(text))):
        return "SCOPED_MRE"
    if not (_MASS.search(window) or _TITLE.search(text)):
        return "NOT_A_VALUE"
    return "UNRESOLVED"


def _page_mentions(edition, page, text, method, project, registry):
    names = _names(project)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    for index, quote in enumerate(lines):
        if not _MRE.search(quote):
            continue
        window = " ".join(lines[max(0,index - 3):index + 5])
        role = "OTHER_PROJECT" if registered_subject_conflict(quote, "", "", project, registry) else _line_role(quote, window, names)
        yield {"sha256": edition["sha256"], "page": page, "quote": quote, "read_method": method,
               "locator": f"{method} PDF page {page}, line {index + 1}", "role": role}


def _coverage(edition, survey, ocr, registry, project):
    sha = edition["sha256"]
    doc = survey.document(sha)
    if not doc:
        return {"sha256": sha, "pages": 0, "unreadable": []}, [], []
    native = tuple(doc.pages)
    images = ocr.image_pages(sha, native, ("",))
    images = set(images) | {n for n, text in enumerate(native, 1) if not text.strip()}
    table_rows = survey.native_rows(sha, include_classified=True)
    state = {"sha256": sha, "pages": len(native), "image_pages": len(images), "unreadable": [],
             "table_pages": sorted({row.physical_page for row in table_rows}), "methods": ["text_layer", "table_structure"]}
    hits, leads = [], []
    for row in table_rows:
        caption = row.cells[0].caption
        labels = [span.to_dict() for span in caption]
        if not any(c.variable in {"ore_mt", "grade", "contained_treo_kt"} for c in row.cells):
            continue
        if anchor := registered_resource_scope({"caption_anchors": labels}, project):
            leads.append({"sha256": sha, "page": anchor.page, "quote": anchor.text, "locator": anchor.locator,
                          "read_method": "table_structure", "role": "SCOPED_MRE"})
    for page, text in enumerate(native, 1):
        views = [("text_layer", text)]
        if page in images:
            image_text = ocr.read(sha, page)
            if not image_text.strip() and not text.strip():
                state["unreadable"].append(page)
            if image_text.strip():
                views.append(("ocr", image_text))
        for method, content in views:
            for hit in _page_mentions(edition, page, content, method, project, registry):
                if hit["role"] == "SCOPED_MRE" and method == "text_layer":
                    leads.append(hit)
                elif hit["role"] in {"NOT_A_VALUE", "OTHER_PROJECT", "OTHER_COMMODITY"}:
                    hits.append(hit | {"status": "EXCLUDED", "exclusion": hit["role"]})
                else:
                    leads.append(hit | {"role": "UNRESOLVED"})
    if not state["unreadable"]:
        state.update(all_pages_read=True, methods=[*state["methods"], "ocr"], attempt_result="NOT_IN_SOURCE")
    return state, hits, leads


def _present_mre(edition, hit, temporal, cutoff, project):
    if hit["role"] != "SCOPED_MRE" or not (clock := publication_bound(temporal, cutoff)):
        return None
    proof = {**hit, **clock, "url": edition["url"], "rule_id": SCOPE,
             "metadata": {"reviewed_statement": True, "published_at_upper_bound": clock["published_at_upper_bound"],
                          "temporal_decision_id": clock["temporal_decision_id"]}}
    value = "有 MRE（展示證據）"
    return {**proof, "candidate_value": value, "blocking_reason": "", "attempt_result": "LOCATED",
            "clause": {"value": value}, "entry": entry(value, "AS_REPORTED_RESOURCE", proof, scope=project.name)}


def assess_mre(project, editions, survey, ocr, registry, qualified, cutoff, missing):
    """Distinguish an actual statement from exhaustive negative review or missing bytes."""
    documents, excluded, candidates, undecided = [], [], [], []
    pairs = [(e, _coverage(e, survey, ocr, registry, project)) for e in editions.values() if e["kind"] == "pdf"]
    for edition, (doc, excluded_hits, leads) in pairs:
        documents.append(doc)
        excluded.extend(excluded_hits)
        temporal = display_temporal(qualified, edition)
        for hit in leads:
            if result := _present_mre(edition, hit, temporal, cutoff, project):
                candidates.append(result)
            else:
                undecided.append(hit)
    absent = bool(documents) and not (missing or undecided or candidates) and all(d.get("all_pages_read") for d in documents)
    return {"documents": documents, "excluded": excluded, "missing_sha256": sorted(missing),
            "candidates": candidates, "ambiguous": undecided, "absent": absent}


def apply_mre_absence(board, states, marks, reviews, keywords_sha):
    """Record reviewed absence only for the display-purpose MRE and element cells."""
    for project in board["projects"]:
        pid = project["project_id"]
        review = reviews.get(pid)
        if not review or not review["absent"]:
            continue
        documents = review["documents"]
        matched = {a["sha256"] for a in review["excluded"]}
        proof = {"documents": documents, "attempts": review["excluded"] + [
                 {"sha256": d["sha256"], "status": "NO_MATCH"} for d in documents if d["sha256"] not in matched],
                 "keywords_sha256": keywords_sha, "reviewed_display_status": "NO_MRE_IN_REVIEWED_SOURCES"}
        for field, previous in project["cells"].items():
            key = pid, field
            if key not in marks or states[key]["state"] != UNSETTLED or not is_resource_field(field):
                continue
            if marks[key].get("ocr_candidates") or any(
                    item.get("entry") or (item.get("value_check") or {}).get("status") == "PASS"
                    for item in marks[key]["binding_attempts"]):
                continue
            project["cells"][field] = cell(status="NO_MRE_IN_REVIEWED_SOURCES", reason="NO_SELECTED_MRE",
                                            reviewed=sorted(d["sha256"] for d in documents))
            states[key] = {"state": "NOT_IN_SOURCES", "evidence": proof, "changed": True, "numeric": False}



def _exploration_proof(cells, survey):
    if cells["latest_study"]["entries"]:
        return None
    entries = cells["development_stage"]["entries"]
    coded = [item for item in entries if item.get("code") in _EXPLORATION_CODES or item["value"] in _EXPLORATION_CODES]
    if any(re.search(r"completed|final investment|production|已完成|可行性|scoping|PFS|DFS|BFS", item["value"], re.I)
           for item in entries):
        return None
    for item in coded:
        proof = item["evidence"]
        if (proof.get("sha256") and proof.get("page") and proof.get("locator") and
                survey.witness(proof["sha256"], proof["page"], proof.get("quote"))):
            return proof | {"development_stage": item.get("code") or item["value"]}
    return None

def stage_and_class_applicability(board, states, marks, survey):
    """Use already projected qualifying stages or selected Inferred-only scope."""
    for project in board["projects"]:
        pid, cells = project["project_id"], project["cells"]
        fields = {field for field in _STAGE_COLUMNS | MI_FIELDS
                  if (pid, field) in marks and states[pid, field]["state"] == UNSETTLED}
        if fields & _STAGE_COLUMNS and (proof := _exploration_proof(cells, survey)):
            for field in fields & _STAGE_COLUMNS:
                native = {**proof, "rule_id": "NOT_APPLICABLE_STAGE"}
                cells[field] = cell(status="NOT_APPLICABLE", reason="NOT_APPLICABLE_STAGE") | {"applicability_evidence": native}
                states[pid, field] = {"state": "NOT_APPLICABLE", "evidence": native,
                                      "rules": [native["rule_id"]], "changed": True}
        if fields & MI_FIELDS and (proof := inferred_proof(project, survey)):
            for field in fields & MI_FIELDS:
                native = proof | {"rule_id": INFERRED_ONLY}
                cells[field] = cell(status="NOT_APPLICABLE", reason="CENSUS_VALUE_NOT_APPLICABLE") | {"applicability_evidence": native}
                states[pid,field] = {"state": "NOT_APPLICABLE", "evidence": native, "rules": [INFERRED_ONLY], "changed": True}


def audit_reviewed_mre(evidence, project, field, registry, survey):
    """Recheck a documented no-MRE conclusion with independent PDF text blocks."""
    import pymupdf

    result = {"project_id": project.project_id, "column_id": field, "status": "CHECKED",
              "detail": "INDEPENDENT_ORIGINAL_PDF_BLOCKS_CHECKED"}
    for document in evidence["documents"]:
        sha = document["sha256"]
        with pymupdf.open(stream=survey.cas.read(sha), filetype="pdf") as raw:
            for number, page in enumerate(raw, 1):
                text = "\n".join(block[4] for block in page.get_text("blocks", sort=True))
                matches = _page_mentions({"sha256": sha}, number, text, "layout_blocks", project, registry)
                for match in matches:
                    if match["role"] == "SCOPED_MRE":
                        return result | {"status": "MISSED_COMPATIBLE_VALUE", "evidence": match}
    return result
