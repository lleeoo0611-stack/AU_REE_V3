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
DATE = (r"(?:(?:early |mid[ -]|late )|(?:(?:[0-3]?\d )?(?:January|February|March|April|May|June|"
        r"July|August|September|October|November|December),? ))?(?:19|20)\d\d")
DATE_LITERAL = re.compile(rf"\b{DATE}\b(?![-/–]\d)",re.I)
UNCERTAIN = re.compile(r"\b(?:not|never|proposed|may(?!,?\s+(?:19|20)\d\d\b)|might|should|planned|expected|scheduled|if|targeted|will|would|"
                       r"assuming|assumes?|target|aims?|aiming|estimated to|intends?|subject to|could|anticipates?|due|pilot|early works|enabling works|testwork|"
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


def dates(text):
    """Enumerate reported calendar literals without assigning a date role."""
    return [m[0] for m in DATE_LITERAL.finditer(text) if calendar(m[0])]


def dated_claim(text):
    """Only return source prefixes ending at the one action-bound literal."""
    for match in DATE_LITERAL.finditer(text):
        claim = text[:match.end()]
        event = milestone(claim)
        if event and event[1]==match[0]:
            return claim, event[1]
    raise ValueError("no explicit event date")


# Restrict the grammatical slots on either side of the action. In particular a
# study in "testing for the study" is the object of a preposition, not the subject.
_AUX = r"(?:,?\s+(?:was|has been|had been|is))?,?\s+"
_COMPLETION = r"(?:completed|finished|finalised|finalized)"
_START = r"(?:commenced|began|started|achieved)"
_QUALIFIER = r"(?:\s*\((?:DFS|PFS|MRE)\))?"
_NAME = r"[\w&’'%-]+(?:\s+[\w&’'%-]+){0,11}"
_LOCATION = rf"(?:(?:\s+(?:for|on|at|from)\s+{_NAME}(?:\s+\([A-Z0-9]{{2,10}}\))?)|(?: based on [^,.;]{{1,85}},))?"
_TASK = re.compile(r"\b(?:drilling|preparation|work|works|review|testing|assessment|design|program|"
                   r"campaign|estimate of|permit|equipment|funding|construction of|engineering|"
                   r"study of|upgrade|component|converted|survey|drillholes?|schedule|analysis|update|application|"
                   r"and|while|but|before|after|when|once|until|announced|released|published)\b",re.I)
_INDIRECT = re.compile(r"\b(?:for|of|on|towards?|to support|supporting|underlying|into|in|under|during|within|"
                       r"related to|associated with|contributing to)\s+(?:(?:the|an?|its|our)\s+)?"
                       r"(?:(?!(?:and|but|while)\b)[\w’-]+\s+){0,4}[“\"]?$",re.I)
_DATE_LINK = rf"\s+(?:in|on)\s+(?P<date>{DATE})\b(?![-/–]\d)"


def _events(quote, term, started):
    action = _START if started else _COMPLETION
    noun = rf"(?<![-\w])(?:{term})\b[”\"]?{_QUALIFIER}"
    # An active verb must govern the milestone itself, not any intervening activity.
    active = rf"\b{action}\s+(?:(?:an?|the|its|our)\s+)?(?:(?:updated|commercial|comprehensive|revised|maiden)\s+)?[“\"]?{noun}"
    passive = rf"{noun}(?P<scope>{_LOCATION}){_AUX}{action}\b"
    link = _DATE_LINK
    if started:
        # An explicit time qualifier can also directly follow a production start.
        link = rf"\s+(?:(?:in|on)\s+|(?=early |mid[ -]|late ))(?P<date>{DATE})\b(?![-/–]\d)"
        passive += rf"(?: at {_NAME})?"
    for expression in (active + _LOCATION, passive):
        for hit in re.finditer(expression + link, quote, re.I):
            subject = hit.groupdict().get("scope") is not None
            prefix = quote[:hit.start()]
            outcome = re.search(r"\b(?:an |the )?outcome of (?:an? |the )?$",prefix,re.I)
            if subject and _INDIRECT.search(prefix) and not outcome:
                continue
            if _TASK.search(hit[0]) or not calendar(hit["date"]):
                continue
            yield hit["date"]


def milestone(quote):
    """Return one dated achievement. Keep calendar May distinct from modal may."""
    if not quote or UNCERTAIN.search(quote):
        return None
    heading = re.fullmatch(rf"\s*[•*-]?\s*({DATE})\s+[—–-]\s+([^,.;]+)(?:,.*)?[.]?",quote,re.I)
    if heading and calendar(heading[1]) and not re.search(r"\b(?:19|20)\d\d\b",heading[2]):
        # A dated timeline label governs only the immediately following clause.
        if len(re.findall(rf"\b(?:{_START}|{_COMPLETION})\b",quote,re.I))==1:
            quote = f"{heading[2]} in {heading[1]}"
    matches = [(s,t) for s,t in zip(STAGES,TERMS) if re.search(rf"(?<![-\w])(?:{t})\b",quote,re.I)]
    if len(matches)!=1:
        return None
    stage, term = matches[0]
    started = stage in STAGES[4:]
    if started and re.search(r"\b(?:power station|camp|offices?|road|dam|accommodation|village|pipeline|"
                             r"early works|railway|facility|refinery|costs|laboratory|warehouse)\b",quote,re.I):
        return None
    tokens = list(_events(quote,term,started))
    if not started and not tokens:
        completion = rf"\bcompletion of (?:the |a |an )?(?:{term}){_DATE_LINK}"
        matches = list(re.finditer(completion,quote,re.I))
        if (len(matches)==1 and calendar(matches[0]["date"]) and not _INDIRECT.search(quote[:matches[0].start()])
                and not re.search(r"\b(?:following the planned|proposed|prior to|before|anticipating)\b",quote,re.I)):
            return stage,matches[0]["date"],"COMPLETED"
    if len(tokens)==1 and len(re.findall(rf"\b{_START if started else _COMPLETION}\b",quote,re.I))==1:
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
