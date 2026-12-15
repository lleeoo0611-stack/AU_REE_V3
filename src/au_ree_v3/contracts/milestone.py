"""Issuer milestones. A date must govern the action, never the document or a study title."""
import re
from datetime import datetime

STAGES = ("MRE","Scoping","PFS","DFS","Construction","Production")
EVIDENCE = {"DATED_DFS_REAFFIRMED": "DFS", "ROUTE_SPECIFIC_SCOPING": "Scoping",
            "DATED_PFS_COMPLETED": "PFS", "DATED_PFS_COMPLETION_NOT_CURRENT_OPERATING_STATUS": "PFS",
            "dated mineral resource completion":"MRE", "dated construction start":"Construction",
            "dated commercial operations":"Production"}
TERMS = (r"MRE|Mineral Resource Estimate", r"Scoping Study", r"PFS|Pre[- ]?Feasibility Study",
         r"DFS|Definitive Feasibility Study", "Construction", r"Production|Mining operations")
DATE = r"(?:(?:early |mid[ -]|late )|(?:(?:[0-3]?\d )?[A-Z][a-z]+,? ))?(?:19|20)\d\d"
UNCERTAIN = re.compile(r"\b(?:not|never|proposed|may|planned|expected|scheduled|if|targeted|will|would|"
                       r"subject to|could|anticipates?|due|pilot|early works|enabling works|testwork|"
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
    started = stage in STAGES[4:]
    verb = r"commenced|began|started|achieved" if started else r"completed|finished|finalised|finalized"
    action = rf"\b(?:{verb})\b"
    target = rf"\b(?:{term})\b"
    # Exclude a date belonging to a different activity or to software mentioned nearby.
    bridge = r"(?:(?!\b(?:and|but|while|drilling|review|campaign|plan|estimate of|program|update|design|permit|in|on)\b)[^.;:]){0,86}?"
    dated = rf"\s+(?:in|on)\s+({DATE})\b"
    after = r"(?: at [A-Z][A-Za-z -]{1,45}?)?" if started else ""
    pattern = rf"(?:{target}{bridge}{action}{after}|{action}{bridge}{target}[”\"]?){dated}"
    tokens = [t for t in re.findall(pattern,quote,re.I) if calendar(t)]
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
    return bool(stage and raw.status=="REPORTED" and raw.observation_role=="HISTORICAL_EVENT"
                and raw.quantity_kind=="DEVELOPMENT_MILESTONE" and raw.variable=="study_maturity_ord"
                and raw.raw_value==claim.quote and data.get("scope_label")==scope and context.page==claim.page
                and claim.role=="DEVELOPMENT_STAGE_CLAIM" and context.role=="DEVELOPMENT_PROJECT_SCOPE"
                and release.role=="DEVELOPMENT_PUBLICATION_DATE" and release.page==1
                and context.quote and published and published in (release.quote or "")
                and calendar(published)==raw.reported_publication_date and raw.reported_publication_date
                and milestone(claim.quote)==(stage,token,data.get("claim_state"))
                and calendar(token)==raw.event_date and raw.event_date<=raw.reported_publication_date
                and candidate.unit=="ordinal" and candidate.value==str(STAGES.index(stage)+1))
