"""Reopen missing display roles against page-local paragraphs and existing typed witnesses."""

from collections import Counter
import re

from .census_display_evidence import display_temporal, replay_study_milestones
from .census_display_recovery import issuer_websites, public_studies
from .census_display_standard import entry
from .census_issuer_contacts import corroborated_company_sites
from .census_field_binding import FIELD_RULES, corroborated_title_statements, descriptive_value, local_project_context, newest_binding, resolve_binding
from .issuer_status import index_scope_aliases
from .researcher_resource_rules import DESCRIPTIVE, publication_bound

_HINT = {
    "deposit_type": r"hosted|deposit|carbonatite|regolith|mineral sands?|ionic|ion[ -]adsorption|placer|laterit|alkaline",
    "development_stage": r"study|DFS|BFS|PFS|FID|exploration stage|production|construction",
    "latest_study": r"study|DFS|BFS|PFS|feasibility",
    "planned_start": r"production|commissio|start.up|first product",
    "forecast_annual_output": r"per annum|tpa|ktpa|annually|per year|t/y",
    "product": r"produce|product|concentrate|carbonate|hydroxide",
    "tenements": r"\b(?:EL|ML|E|M|P|PL|EPM|EPL|MIN|EXL)\s*\d",
}
HINTS = {k:re.compile(v,re.I) for k,v in _HINT.items()}
_BOUNDARY = re.compile(r"[.!?]\s*$|^\s*(?:[•●]|Table\s+\d+)")


def paragraphs(body, fields):
    """Join adjacent physical lines only within the same sentence or heading."""
    lines = [" ".join(x.split()) for x in body.splitlines()]
    for i, line in enumerate(lines):
        if not line:
            continue
        for field in fields:
            if not HINTS[field].search(line):
                continue
            # In a tenement schedule each physical row may have its own
            # project column. Use preceding headings for context only.
            if field == "tenements":
                yield field, i + 1, line, " ".join(lines[max(0, i - 3):i])
                continue
            left, right = i, i + 1
            while left > max(0,i-2) and lines[left-1] and not _BOUNDARY.search(lines[left-1]):
                left -= 1
            while (right < min(len(lines),i+3) and lines[right]
                   and not _BOUNDARY.search(lines[right-1]) and not lines[right].startswith("•")):
                right += 1
            quote = " ".join(lines[left:right])
            if len(quote) <= 620:
                yield field, left+1, quote, " ".join(lines[max(0,left-3):left])


def _assertion(field, quote):
    if field=="tenements":
        return True
    label = descriptive_value(field, quote)
    if not label:
        return False
    if field=="deposit_type":
        if re.search(r"clay|kaolin",quote,re.I) and not re.search(
                r"(?:clay[- ](?:hosted|type)|hosted (?:within|in|by) (?:the )?(?:kaolin |weathered )?clay)",quote,re.I):
            return False
        return not re.search(r"conceptual|analog|district|may be|similar to|comparison|within the observed|potential|exploration target", quote,re.I)
    if field in ("product","forecast_annual_output","planned_start"):
        return (re.search(r"\b(?:DFS|PFS|feasibility|scoping|commercial production|production target|annual production)\b",quote,re.I)
                and not re.search(r"market|sample|testwork|pilot|bench|laboratory|water",quote,re.I))
    return label["code"] in {"A","DFS","BFS","PFS","Scoping"}


def _clauses(project, registry, edition, pages, wanted, clock, build, counts):
    cover = " ".join(pages[0].split())[:1100]
    seen = set()
    if "tenements" in wanted:
        for page, line, quote, clause in corroborated_title_statements(project, registry, edition, pages):
            record = dict(clock, sha256=edition["sha256"], page=page, quote=quote, locator=f"PDF page {page}, line {line}",
                          context_quote=quote, source_url=edition["url"], source_role="ORIGINAL",
                          rule_id=FIELD_RULES["tenements"], candidate_value=clause["value"], clause=clause,
                          blocking_reason="", read_method=["text_layer"], attempt_result="LOCATED")
            record["entry"] = build("tenements", record, project)
            yield "tenements", record
    for number, body in enumerate(pages,1):
        for field,line,quote,prior in paragraphs(body,wanted):
            if (field,number,quote) in seen:
                continue
            seen.add((field,number,quote))
            counts[field] += 1
            if not _assertion(field,quote) or not local_project_context(quote,prior,cover,project,edition):
                continue
            value, _ = resolve_binding(field,quote,prior+" "+quote,project,edition,clock["publication_sort_day"],
                                       cover=cover,preceding=prior,registry=registry)
            if not value:
                continue
            record = dict(clock,sha256=edition["sha256"],page=number,quote=quote,locator=f"PDF page {number}, line {line}",
                          context_quote=prior+" "+quote, source_url=edition["url"],source_role="ORIGINAL",
                          rule_id=FIELD_RULES[field],candidate_value=value["value"],clause=value,
                          blocking_reason="",read_method=["text_layer"],attempt_result="LOCATED")
            record["entry"] = build(field,record,project)
            yield field,record


def _typed(fields, project, edition, survey, temporal, clock, inputs):
    if "issuer_website" in fields:
        for site, proof in corroborated_company_sites(project, edition, survey, temporal):
            yield "issuer_website", entry(site, "ORIGINAL_ISSUER_REFERENCE", proof,
                                         statement_date=clock["publication_sort_day"], basis="歷史原件所載網址 · 未證實現況")
        for after in (False,True):
            for site,proof in issuer_websites(project,edition,survey,temporal,after_cover=after):
                if proof.get("page") and proof.get("quote"):
                    yield "issuer_website", entry(site,"ORIGINAL_ISSUER_REFERENCE",proof)
    if fields.intersection({"latest_study","development_stage"}):
        for stage, day, scope, proof in public_studies(
                project, edition, survey, temporal, inputs.get("census_linked_study_sections_v1")):
            if not day or not proof.get("page") or day > clock["publication_sort_day"]:
                continue
            for f in ("latest_study","development_stage"):
                if f in fields:
                    yield f, entry(stage+" · "+day,"PUBLISHED_MILESTONE",proof,statement_date=day,
                                   scope=scope, context={"stage":stage},code=stage)


def _typed_record(item, clock):
    proof = item["evidence"]
    return {**proof, **clock, "entry":item, "candidate_value":item["value"], "rule_id":DESCRIPTIVE,
            "blocking_reason":"", "attempt_result":"LOCATED", "source_role":"ORIGINAL","read_method":["text_layer"]}


def linked_inputs(proj, fields, scope, env, build, audit):
    inputs,survey,manifest,registry,_,_,_,qualified,_ = env
    project = registry[proj["project_id"]]
    wanted = sorted(set(fields).intersection(HINTS))
    counts = Counter()
    aliases = index_scope_aliases(project)
    for h,edition in sorted(scope.items()):
        temporal = display_temporal(qualified,edition)
        clock = publication_bound(temporal,manifest["cutoff"])
        if not clock or project.project_id not in edition["project_ids"] or edition["kind"] != "pdf":
            continue
        pages = survey.pages(h)
        if not pages:
            continue
        if wanted:
            yield from _clauses(project,registry,edition,pages,wanted,clock,build,counts)
        for f,item in _typed(set(fields),project,edition,survey,temporal,clock,inputs):
            proof = item["evidence"]
            if proof.get("quote") and survey.witness(h,proof["page"],proof["quote"]):
                yield f,_typed_record(item,clock)
        for src,target in (("latest_study","development_stage"),("development_stage","latest_study")):
            if target not in fields:
                continue
            for item in proj["cells"][src]["entries"]:
                proof = item["evidence"]
                if (item["origin"] == "PUBLISHED_MILESTONE" and proof.get("sha256")==h and item.get("scope")
                        and proof.get("page") and survey.witness(h,proof["page"],proof["quote"])):
                    yield target,_typed_record(item,clock)
        if "latest_announcement" in fields and clock["published_at"] and aliases:
            cover = " ".join(pages[0].split())
            if re.search(r"\bASX\b",cover,re.I) and any(n.casefold() in cover.casefold() for n in aliases):
                proof = dict(clock,sha256=h,url=edition["url"],page=1,locator="PDF page 1",quote=cover[:420])
                yield "latest_announcement",_typed_record(entry(clock["published_at"],"SOURCE_EVIDENCE",proof),clock)
    if "development_stage" in fields:
        for item, clock in replay_study_milestones(proj, inputs, scope, registry, survey, manifest):
            yield "development_stage", _typed_record(item, clock)
    audit["paragraphs_checked"] = dict(counts)


def extend_linked(proj, fields, scope, env, build, review, marks, proposals, candidates):
    pid = proj["project_id"]
    alternatives = {}
    for f,item in linked_inputs(proj,fields,scope,env,build,review):
        key = pid,f
        marks[key]["binding_attempts"].append(item)
        alternatives.setdefault(key,[]).append(item)
    for key,rows in alternatives.items():
        if proposals.get(key) or marks[key].get("selection_blocker"):
            continue
        if key[1] == "tenements":
            proposals[key] = candidates(key,env[3][pid],scope,rows,marks[key],build)
            continue
        selected, issue = newest_binding([dict(row,value=row["candidate_value"]) for row in rows])
        if issue:
            marks[key]["selection_blocker"] = issue
        elif selected:
            proposals[key] = [selected]
