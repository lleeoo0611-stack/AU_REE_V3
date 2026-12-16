"""Issuer milestones. A date must govern the action, never the document or a study title."""
import re
from datetime import datetime

STAGES = ("MRE","Scoping","PFS","DFS","Construction","Production")
EVIDENCE = {"DATED_DFS_REAFFIRMED": "DFS", "ROUTE_SPECIFIC_SCOPING": "Scoping",
            "DATED_PFS_COMPLETED": "PFS", "DATED_PFS_COMPLETION_NOT_CURRENT_OPERATING_STATUS": "PFS",
            "dated mineral resource completion":"MRE", "dated construction start":"Construction",
            "dated commercial operations":"Production"}
TERMS = (r"MRE|Mineral Resource Estimate", r"Scoping Study", r"PFS|Pre[- ]?Feasibility Study|Preliminary Feasibility Study",
         r"DFS|Definitive Feasibility Study", "Construction", r"Production|Mining operations")
DATE = r"(?:(?:early |mid[ -]|late )|(?:(?:[0-3]?\d )?[A-Z][a-z]+,? ))?(?:19|20)\d\d"
UNCERTAIN = re.compile(r"\b(?:not|never|proposed|may(?! [12]\d{3})|planned|expected|scheduled|if|targeted|will|would|"
                       r"assuming|assumes?|would|might|target|aims?|aiming|estimated to|intends?|subject to|could|anticipates?|due|pilot|early works|enabling works|testwork|"
                       r"trial|demonstration|suspended|ceased|care and maintenance)\b",re.I)


def calendar(token):
    if not isinstance(token,str) or not re.fullmatch(DATE,token,re.I):
        return None
    if re.fullmatch(r"(?:early |mid[ -]|late )?\d{4}",token,re.I):
        return token[-4:]
    day = token[0].isdigit()
    try:
        return datetime.strptime(token.replace(",","").title(), "%d %B %Y" if day else "%B %Y").strftime(
            "%Y-%m-%d" if day else "%Y-%m")
    except ValueError:
        return None


def milestone(quote):
    """Return a unique attained event and verb-bound calendar literal, including reported precision."""
    if not quote or UNCERTAIN.search(quote):
        return None
    matches = [(s,t) for s,t in zip(STAGES,TERMS) if re.search(rf"\b(?:{t})\b",quote,re.I)]
    if len(matches)!=1:
        return None
    stage, term = matches[0]
    # Milestone timelines explicitly associate a leading year with the attained study.
    dated_row = re.fullmatch(rf"({DATE})\s*[–—:-]\s*(?:the )?(?:{term}) (?:was )?completed(?:,.*)?[.]?",quote,re.I)
    if dated_row and calendar(dated_row[1]) and stage in STAGES[:4]:
        return stage,dated_row[1],"COMPLETED"
    started = stage in STAGES[4:]
    verb = r"commenced|began|started|achieved" if started else r"completed|finished|finalised|finalized"
    action = rf"\b(?:{verb})\b"
    target = rf"\b(?:{term})\b"
    # Only the study or a scoped study can be the grammatical subject. A place
    # after "on" is not a date, and "drilling for the DFS" dates the drilling.
    if re.search(r"\b(?:drilling|works?|review|revision|program(?:me)?|test(?:ing)?|design|update|preparation|"
                 r"campaign|survey|construction|funding|evaluation|approval|activities|permits?|consultation)"
                 r"\s+(?:associated with|on|to support|for|of|in|towards|under)\b[^.;]{0,75}"+target,quote,re.I):
        return None
    if started and re.search(r"\b(?:power station|camp|offices?|road|dam|accommodation|village|pipeline|"
                             r"early works|railway|facility|refinery|costs|laboratory|warehouse)\b",quote,re.I):
        return None
    dated = rf"\s+(?:in|on)\s+({DATE})\b"
    after = r"(?: at [A-Z][A-Za-z -]{1,45}?)?" if started else ""
    name = r"(?: (?:on|for|at) (?:the )?(?:(?!(?:activities|campaign|review|program|testing|update|drilling|design|converted|to|resources|equipment)\b)[\w’'-]+ ){1,8}(?:project|deposit|mine|operation|prospect))?"
    clause = rf"{target}(?:\s*\([‘“\"]?(?:DFS|MRE|PFS|BFS)[’”\"]?\))?{name},?(?: was| has been| had been)?(?: successfully)? {action}"
    reverse = rf"{action} (?:a |an |the )?(?:[‘“\"])?{target}[”\"]?"
    if started:
        reverse = rf"{action} (?:commercial )?{target}"
        scoped = rf"{target} (?:at [A-Za-z'-]+(?: [A-Za-z'-]+)? )?(?:was )?{action}"
    else:
        scoped = rf"{target}(?: \(DFS\))? for (?!drilling|the review|testing)[A-Z][a-z]+ (?:was )?{action}"
    pattern = rf"(?:{clause}{after}|{scoped}{after}|{reverse}){dated}"
    tokens = [t for t in re.findall(pattern,quote,re.I) if calendar(t)]
    if not started and not tokens:
        for regex in (rf"\bcompletion of (?:the |a |an )?{target}{name}{dated}",
                      rf"^(?:in|on) ({DATE}),? (?:the |a |an )?{clause}\b"):
            tokens.extend(t for t in re.findall(regex,quote,re.I) if calendar(t))
    if not started and re.match(r"(?i)^(?:a |an |the )?(?:"+term+r") based on [^,]{1,85}, was completed in ",quote):
        tokens = re.findall(rf"was completed{dated}",quote,re.I)
    if len(tokens)==1:
        return stage, tokens[0], "ATTAINED" if started else "COMPLETED"


def valid_event(raw, candidate, data, scope, anchors):
    claim = anchors.get(raw.anchor_id)
    context = anchors.get(data.get("scope_anchor_id"))
    release = anchors.get(data.get("publication_anchor_id"))
    if not claim or not context or not release or len({claim.anchor_id,context.anchor_id,release.anchor_id}) != 3:
        return False
    stage = EVIDENCE.get(data.get("evidence_basis"))
    token = data.get("event_date_token")
    published = data.get("publication_token")
    if stage=="Production" and re.search(r"mining operations",claim.quote,re.I):
        if not token or not any(a.role=="scope in same issuer study" and
              re.search(rf"mine and concentrator since {re.escape(token)}\b",a.quote,re.I)
              for a in anchors.values()):
            return False
    on_cover = (release.role=="DEVELOPMENT_PUBLICATION_DATE" and release.page==1
                and published and published in (release.quote or ""))
    official = False
    if release.role=="ASX_DATED_EDITION_PATH" and release.page is None and release.quote:
        match = re.fullmatch(r"https://announcements[.]asx[.]com[.]au/asxpdf/(\d{8})/pdf/[A-Za-z0-9]+[.]pdf",release.quote)
        official = bool(match and raw.reported_publication_date and
                        match[1]==raw.reported_publication_date.replace("-","") and
                        data.get("official_edition")==release.quote and release.source_sha==raw.source_sha)
    return bool(stage and raw.status=="REPORTED" and raw.observation_role=="HISTORICAL_EVENT"
                and raw.quantity_kind=="DEVELOPMENT_MILESTONE" and raw.variable=="study_maturity_ord"
                and raw.raw_value==claim.quote and data.get("scope_label")==scope and context.page==claim.page
                and claim.role=="DEVELOPMENT_STAGE_CLAIM" and context.role=="DEVELOPMENT_PROJECT_SCOPE"
                and (on_cover or official) and context.quote
                and calendar(published)==raw.reported_publication_date and raw.reported_publication_date
                and milestone(claim.quote)==(stage,token,data.get("claim_state"))
                and calendar(token)==raw.event_date and raw.event_date<=raw.reported_publication_date
                and candidate.unit=="ordinal" and candidate.value==str(STAGES.index(stage)+1))
