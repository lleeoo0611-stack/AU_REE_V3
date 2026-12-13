"""Survey each registered statement and make reproducible scoped Census dispositions."""

import re

from .census_binding_loop import MISSING, UNSETTLED
from .census_rule_trial import is_resource_field
from .census_display_standard import cell, entry
from .census_evidence_locations import is_resource_definition
from .census_field_binding import registered_subject_conflict
from .census_estimate_scope import competing_section, foreign_measurement, foreign_table
from .census_binding_resources import MI_FIELDS, inferred_proof
from .issuer_status import index_scope_aliases
from .observations import NUMBER
from .researcher_resource_rules import INFERRED_ONLY, SCOPE, publication_bound
from .census_display_evidence import display_temporal
from .resource_statement_text import registered_resource_scope

_MRE = re.compile(r"\b(?:mineral resources?(?: estimates?)?|MRE|JORC)\b", re.I)
_ACTUAL_RESOURCE = re.compile(r"\b(?:mineral resources?|MRE|JORC\s+(?:(?:20\d{2}|inferred|measured|indicated)\s+){0,3}resources?)\b", re.I)
_CHECKLIST = re.compile(r"\b(?:JORC.{0,52}(?:Table[ -]*1\b|checklist|report template)|Table[ -]*1.{0,30}JORC)\b", re.I)
_INSUFFICIENT = re.compile(r"\b(?:insufficient|not sufficient|not suitable|not warranted|cannot be used)\b.{0,85}\b"
                           r"(?:mineral resource|MRE)\b|\bno (?:reported |current |historical |published )?mineral resources?\b", re.I)
_ECONOMIC_TARGET = re.compile(r"\b(?:upon|earn-in|milestone payment|performance rights|will vest|not less than|\(or greater\))\b", re.I)
_NON_STATEMENT = re.compile(r"\b(?:exploration target|not (?:a |an |yet |been )?(?:mineral|estimate)|"
                            r"no (?:current |JORC[- ]compliant )?mineral resource|"
                            r"terms? (?:and definitions?|used)|glossary|competent person|criteria|commentary|"
                            r"reasonable prospects for eventual economic extraction|reporting (?:standard|code))\b", re.I)
_TENTATIVE = re.compile(r"\b(?:potential (?:for|to)|could|aims? to|planned|expected|may|will)\b", re.I)
_MASS = re.compile(rf"(?<![\d.]){NUMBER}\s*(?:Mt\b|[kM]?tonnes\b|million tonnes\b)", re.I)
_TREO = re.compile(r"\b(?:TREO|REO|rare earth oxides?|heavy mineral sands?|niobium|Nb2O5)\b", re.I)
_AFFIRM = re.compile(r"\b(?:announces?|published|released|containing|comprises?|estimated|maiden|initial|total)\b", re.I)
_TITLE = re.compile(r"\b(?:Table\s+[A-Z]?\d|Statement of Mineral Resources|Mineral Resource Estimate)\b", re.I)
_OTHER_COMMODITY = re.compile(
    r"\b(?:gold|tin|lithium|iron ore|coal|zinc|nickel|copper|uranium|graphite|titanium)\s+(?:mineral\s+)?resources?\b|"
    r"\b(?:titanium|lithium|gold|graphite|zinc|lead|copper)[ -]+(?:project|deposit|mine)\b|"
    r"(?:%|ppm|g\s*/\s*t)\s*(?:Cu|Au|Ag|TGC|Zn|Pb|Ni|Li[,z2][O0]|TiO2|nickel|lithium)(?=\b|\d)|"
    r"\b(?:nickel and cobalt|(?:magmatic )?nickel sulphide|lithium pegmatite|sulphide mineral resource|"
    r"rutile|ilmenite|spodumene|commodity page|leucoxene|tin project)\b|\bGrade\s*\(Li[2z][O0]\)|"
    r"\b(?:Total Graphitic Carbon|zinc, lead and silver|Zn\s*\+\s*Pb)\b|g/t\s+cut[- ]off", re.I)
_CITED_ESTIMATE = re.compile(r"\b(?:refer(?:s|red)? to|see ASX|announcement entitled|ASX (?:announcement|release))\b", re.I)
_GENERIC_REFERENCES = re.compile(r"\b(?:annual report|ore reserves?|as at 20\d{2}|estimates? remain|the parameters|previously reported)\b", re.I)
_CONTENTS = re.compile(r"\.{5,}\s*\d+\s*$|\b(?:competent persons? for|table of contents|list of tables)\b", re.I)
_NO_ESTIMATE = re.compile(r"\b(?:not (?:yet |previously )?(?:announced|reported|estimated|established)|no (?:official |current )?estimate)\b"
                           r".{0,80}\b(?:mineral resources?|MRE)\b", re.I)
_PROJECT_CHANGE = re.compile(r"\b(?:infill drilling|planned scoping study|impaired|write[- ]off|decreas(?:e|ed) by|"
                              r"acquisition shares|tenement has expired|expenditure on further exploration)\b", re.I)
_NAMED_CAPTION = re.compile(r"^(?:Table [\w.-]+\s*(?::|[-–—])?\s*)?(?P<name>[A-Z][A-Za-z'-]+(?: [A-Z][A-Za-z'-]+){0,3})"
                            r"\s+(?:Deposit|Project):\s+Mineral Resource", re.I | re.ASCII)

_SUPPORTING_STATEMENT = re.compile(
    r"\b(?:has been prepared in accordance with|was prepared in accordance with|was classified as inferred|"
    r"has been classified in accordance with|quoted above has been estimated by|owned by Mineral Resources|"
    r"driven by the following)\b", re.I)
_ESTIMATE_SUBJECT = re.compile(
    r"(?i:resource estimate(?:\s*\(MRE\))? for)\s+(?P<name>[A-Z][A-Za-z'-]+(?: [A-Z][A-Za-z'-]+){0,3})"
    r"\s+(?i:of|at|contains)\b")
_COMMODITY_TITLE = re.compile(r"\b(?:Lithium pegmatite|magmatic nickel sulphide) deposits?\s*\("
                              r"(?P<name>[A-Za-z][A-Za-z-]+)(?=\s|[–—])", re.I)
_ROW_MASS = re.compile(rf"(?<![\d.])({NUMBER})\s*(Mt|Bt)\b", re.I)
_ROW_GRADE = re.compile(rf"(?<![\d.])({NUMBER})\s*(ppm|%)\s*TREO(?:\b|$)", re.I)

_STAGE_COLUMNS = frozenset({"planned_start", "forecast_annual_output", "product"})
_EXPLORATION_CODES = {"A", "A1", "A2"}


def _names(project):
    names = [re.escape(alias) for alias in index_scope_aliases(project) if len(alias) >= 4]
    return re.compile(r"(?<!\w)(?:" + "|".join(names) + r")(?!\w)", re.I) if names else re.compile(r"(?!)")


# Interpret unfinished or conditional estimates before treating a mass as a declaration.
_CONDITIONAL_ESTIMATE = re.compile(
    r"\bsubject to\b.{0,135}\breleasing\b.{0,95}\b(?:MRE|mineral resource)\b.{0,235}\bwithin \d+ years\b|"
    r"\bmilestone payment\b.{0,110}\bon delineation\b.{0,70}\bJORC resource\b|"
    r"\bany mineral resource estimate.{1,12}that may follow\b|"
    r"\bbefore developing and reporting a (?:JORC[- ]compliant )?mineral resource estimate\b|"
    r"\bprogressed (?:a )?maiden mineral resource estimate\b.{0,180}\bmaiden MRE expected to be\b", re.I)
_CP_ONLY = re.compile(
    r"\binformation in this report relating to mineral resource estimation is based on work\b|"
    r"\btechnical parameters underpinning the mineral resource estimate\b.{0,90}\bcontinue to apply\b", re.I)
_FOREIGN_GRADE = re.compile(
    r"\bg\s*/\s*t\s*(?:gold|Au)\b|\bgold heap leach\b|\bAu\s+for\s+\d+\s*koz\b|"
    r"\btonnes\s*\|?\s*Au\b|\bAu\s*metal\b|%\s*(?:Fe|nickel)\s+cut[- ]off\b|"
    r"\bgrade\s*\(\s*Li2O\s*\)|g/t\s+cut[- ]off\b", re.I)


def _context_exclusion(quote, window, names, companion):
    """Require an explicit non-estimate clause or a non-REE commodity witness."""
    if _MASS.search(quote) and _TREO.search(quote):
        return None
    if _CONDITIONAL_ESTIMATE.search(window) and re.search(
            r"\b(?:progressed|releasing|delineation|any mineral resource estimate|reporting a)\b", quote, re.I):
        if not _AFFIRM.search(quote) or re.search(r"\b(?:progressed|releasing|delineation)\b", quote, re.I):
            return "NOT_A_VALUE", window
    if _CP_ONLY.search(window) and not _MASS.search(window):
        return "NOT_A_VALUE", window
    if _TREO.search(window) or names.search(quote):
        return None
    if _FOREIGN_GRADE.search(window):
        return "OTHER_COMMODITY", window
    # An image-only unit row can complement the identical table heading on this page.
    if re.match(r"Table\s+\d+\b", quote, re.I) and companion:
        alternate = " ".join(companion.split())
        start = alternate.find(quote)
        if start >= 0:
            sample = alternate[start:start + len(quote) + 165]
            if _FOREIGN_GRADE.search(sample) and not _TREO.search(sample):
                return "OTHER_COMMODITY", sample
    return None


_DEPOSIT_TITLE = re.compile(
    r"^(?:Table [\w.-]+\s*[:–-]?\s*)?(?P<name>[A-Z][A-Za-z'-]+(?: [A-Z][A-Za-z'-]+){0,3})"
    r" Deposit:? Mineral Resource Estimate\b")
_ANALOGUE = re.compile(r"\b(?:a notable example is|as a comparison|regional analogue|closest to EL\d+ is)\b", re.I)


def _measurement_role(quote, before, after, project, registry):
    names = _names(project)
    nearby = " ".join([*before, quote, *after])
    if _TREO.search(quote) and names.search(quote):
        return None
    if not _TREO.search(quote) and (_FOREIGN_GRADE.search(quote) or _OTHER_COMMODITY.search(quote)):
        return "OTHER_COMMODITY"
    if not _TREO.search(nearby) and (_FOREIGN_GRADE.search(nearby) or _OTHER_COMMODITY.search(nearby)):
        return "OTHER_COMMODITY"
    if names.search(quote):
        return None
    if _ANALOGUE.search(" ".join([*before[-2:], quote])):
        return "OTHER_PROJECT"
    if names.search(nearby):
        return None
    if (_DEPOSIT_TITLE.match(quote) or _ESTIMATE_SUBJECT.search(nearby)
            or registered_subject_conflict(nearby, "", "", project, registry)):
        return "OTHER_PROJECT"
    return None


def measurement_exclusion(hit, project, registry, survey, ocr):
    """Resolve every occurrence of an exact extracted line, including repeated rows."""
    sha, number = hit["sha256"], hit["page"]
    pages = survey.pages(sha)
    if not 0 < number <= len(pages):
        return None
    quote = " ".join(hit["quote"].split())
    views = (("text_layer", pages[number - 1]), ("ocr", ocr.records.get((sha, number), {}).get("text", "")))
    matches = []
    names = _names(project)
    for method, text in views:
        lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
        for i, line in enumerate(lines):
            if line != quote:
                continue
            before, after = lines[max(0, i - 7):i], lines[i + 1:i + 3]
            role = _measurement_role(quote, before, after, project, registry)
            context = " ".join([*before, quote, *after])
            if not role and not names.search(context):
                heading = competing_section(lines, i, project, registry, names)
                if heading:
                    role, context = "OTHER_PROJECT", heading + " | " + context
            if not role:
                return None
            matches.append((role, method, context))
    if len({role for role, _, _ in matches}) != 1:
        return None
    return {**hit, "status": "EXCLUDED", "exclusion": matches[0][0],
            "context_method": matches[0][1], "context_quote": matches[0][2]}


def _line_role(text, window, names):
    if (_NON_STATEMENT.search(text) or _INSUFFICIENT.search(text) or _ECONOMIC_TARGET.search(text)
            or _CONTENTS.search(text) or _NO_ESTIMATE.search(text) or _CHECKLIST.search(text)
            or _SUPPORTING_STATEMENT.search(text)
            or is_resource_definition(text) or not _ACTUAL_RESOURCE.search(text)):
        return "NOT_A_VALUE"
    target = bool(names.search(window) and _TREO.search(window))
    if (_OTHER_COMMODITY.search(text) or _OTHER_COMMODITY.search(window)) and not target:
        return "OTHER_COMMODITY"
    if _ECONOMIC_TARGET.search(window) and re.search(r"\b(?:of which at least|must be an?|minimum of)\b", text, re.I):
        return "NOT_A_VALUE"
    if (other := _ESTIMATE_SUBJECT.search(text)) and not names.search(other["name"]):
        return "OTHER_PROJECT"
    if (re.search(r"\b(?:notable example|as a comparison|regional analogue)\b", window, re.I)
            and not names.search(text)):
        return "OTHER_PROJECT"
    if (_TENTATIVE.search(text) or _PROJECT_CHANGE.search(text)) and not (_AFFIRM.search(text) and _MASS.search(text)):
        return "NOT_A_VALUE"
    if _MASS.search(window) and target and (_AFFIRM.search(text) or _TITLE.search(text)):
        return "SCOPED_MRE"
    if not (_MASS.search(window) or _TITLE.search(text)) or (_CITED_ESTIMATE.search(text) and not _MASS.search(text)):
        return "NOT_A_VALUE"
    if (_GENERIC_REFERENCES.search(text) or _NO_ESTIMATE.search(window) or _ECONOMIC_TARGET.search(window)) and not target and not _MASS.search(text):
        return "NOT_A_VALUE"
    if (caption := _NAMED_CAPTION.match(text)) and not names.search(caption["name"]) and _OTHER_COMMODITY.search(window):
        return "OTHER_PROJECT"
    return "UNRESOLVED"


def _quantity_pair(span):
    mass = _ROW_MASS.search(span)
    grade = _ROW_GRADE.search(span)
    return (mass[1].replace(",", ""), mass[2].lower(), grade[1].replace(",", ""), grade[2].lower()) if mass and grade else None


def _other_statement_links(pages, project, registry):
    names = _names(project)
    pairs = {}
    aliases = {}
    for text in pages:
        for label in _COMMODITY_TITLE.finditer(text):
            if not names.search(label["name"]):
                aliases[label["name"].casefold()] = label[0]
        lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
        for i, quote in enumerate(lines):
            if not (_ACTUAL_RESOURCE.search(quote) and _ROW_MASS.search(quote)):
                continue
            nearby = " ".join(lines[max(0, i - 4):i + 3])
            key = _quantity_pair(nearby)
            if not key:
                continue
            if names.search(nearby):
                pairs[key] = None
            elif key not in pairs and registered_subject_conflict(nearby, "", "", project, registry):
                pairs[key] = nearby
    return aliases, pairs


def _local_subject(quote, window, lines, index, project, registry, names, text):
    role = _line_role(quote, window, names)
    if role in {"SCOPED_MRE", "UNRESOLVED"} and not names.search(quote):
        section = competing_section(lines, index, project, registry, names)
        if section and not names.search(window):
            role, window = "OTHER_PROJECT", section + " | " + window
        elif section or (role == "SCOPED_MRE" and registered_subject_conflict(quote, "", "", project, registry)):
            role = "UNRESOLVED"
    if role == "UNRESOLVED" and foreign_measurement(quote, window):
        role = "OTHER_COMMODITY"
    if role == "UNRESOLVED" and _TITLE.match(quote) and (foreign := foreign_table(quote, text)):
        role, window = "OTHER_COMMODITY", foreign
    return role, window


def _page_mentions(edition, page, text, method, project, registry, cover="", previous_page="", links=None, companion=""):
    names = _names(project)
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    for index, quote in enumerate(lines):
        if not _MRE.search(quote):
            continue
        previous = " ".join(lines[max(0,index - 2):index])
        window = " ".join(lines[max(0,index - 2):index + 4])
        role, window = _local_subject(quote, window, lines, index, project, registry, names, text)
        if role == "UNRESOLVED" and (excluded := _context_exclusion(quote, window, names, companion)):
            role, window = excluded
        subject = quote if names.search(quote) else window
        if role == "UNRESOLVED" and links and not names.search(quote):
            aliases, pairs = links
            literal = pairs.get(_quantity_pair(window))
            alias = next((anchor for name, anchor in aliases.items()
                          if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", window, re.I)), None)
            if literal or alias:
                role = "OTHER_PROJECT" if literal else "OTHER_COMMODITY"
                window = window + " | " + (literal or alias)
        if role == "UNRESOLVED" and not names.search(window):
            attribution = next((context for context in (text, previous_page, cover)
                                if not names.search(context) and registered_subject_conflict("", "", context, project, registry)), "")
            historical_comparison = re.search(r"\b(?:notable example|as a comparison|regional analogue)\b", window, re.I)
            if historical_comparison or registered_subject_conflict(subject, previous, attribution, project, registry):
                role = "OTHER_PROJECT"
                if attribution and not registered_subject_conflict(subject, previous, "", project, registry):
                    # Keep the original adjacent context used to reject a nonlocal match.
                    window = (window + " | " + " ".join(attribution.split()))[:1800]
        yield {"sha256": edition["sha256"], "page": page, "quote": quote, "read_method": method,
               "locator": f"{method} PDF page {page}, nonempty line {index + 1}", "role": role,
               "context_quote": window}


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
    cover = " ".join(native[0].split())[:500]
    links = _other_statement_links(native, project, registry)
    hits, leads = [], []
    for row in table_rows:
        caption = row.cells[0].caption
        labels = [span.to_dict() for span in caption]
        if not any(c.variable in {"ore_mt", "grade", "contained_treo_kt"} for c in row.cells):
            continue
        if anchor := registered_resource_scope({"caption_anchors": labels}, project):
            hit = {"sha256": sha, "page": anchor.page, "quote": anchor.text, "locator": anchor.locator,
                   "read_method": "table_structure"}
            foreign = foreign_table(anchor.text, native[anchor.page - 1])
            if foreign and not any(c.variable in {"grade", "contained_treo_kt"} for c in row.cells):
                hits.append(hit | {"status": "EXCLUDED", "role": "OTHER_COMMODITY",
                                   "exclusion": "OTHER_COMMODITY", "context_quote": foreign})
            else:
                leads.append(hit | {"role": "SCOPED_MRE"})
    for page, text in enumerate(native, 1):
        views = [("text_layer", text)]
        if page in images:
            image_text = ocr.read(sha, page)
            if not image_text.strip() and not text.strip():
                state["unreadable"].append(page)
            if image_text.strip():
                views.append(("ocr", image_text))
        for method, content in views:
            for hit in _page_mentions(edition, page, content, method, project, registry, cover, native[page - 2] if page > 1 else "", links,
                                      views[-1][1] if len(views) == 2 and method == "text_layer" else ""):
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
        if not review:
            continue
        if not review["absent"]:
            key = pid, "mre_status"
            missing = review["missing_sha256"]
            if (missing and not (review["candidates"] or review["ambiguous"]) and key in marks
                    and states[key]["state"] == UNSETTLED):
                project["cells"]["mre_status"] = cell(status="NO_SOURCE", reason="SOURCE_NOT_ACQUIRED")
                states[key] = {"state": MISSING, "evidence": {"missing_sha256": missing,
                                "documents": review["documents"]}, "changed": True, "numeric": False}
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
    if not any(cells[f]["entries"] for f in _STAGE_COLUMNS):
        coded.extend(item for item in entries if item["origin"]=="PUBLISHED_EXPLORATION"
                     and item.get("statement_date") and item.get("scope")
                     and item["evidence"].get("metadata",{}).get("exploration_code") in _EXPLORATION_CODES)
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
                native = {**proof, "rule_id": "census-display-standard-v1:COMPLETED_SCOPING_OR_ABOVE"}
                cells[field] = cell(status="NOT_APPLICABLE", reason="CENSUS_VALUE_NOT_APPLICABLE") | {"applicability_evidence": native}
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
            cover = " ".join(raw[0].get_text().split())[:500]
            texts = ["\n".join(block[4] for block in page.get_text("blocks", sort=True)) for page in raw]
            links = _other_statement_links(texts, project, registry)
            previous = ""
            for number, text in enumerate(texts, 1):
                matches = _page_mentions({"sha256": sha}, number, text, "layout_blocks", project, registry, cover, previous, links)
                previous = text
                for match in matches:
                    if match["role"] == "SCOPED_MRE":
                        return result | {"status": "MISSED_COMPATIBLE_VALUE", "evidence": match}
    return result


# Public entry points for evidence-bound Census readback.
CONDITIONAL_ESTIMATE = _CONDITIONAL_ESTIMATE
exploration_proof = _exploration_proof
other_statement_links = _other_statement_links
page_mentions = _page_mentions
