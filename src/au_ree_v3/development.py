"""Review source-bound development milestone assertions as shadow observations."""

from collections import Counter
from dataclasses import asdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re

from .contracts import EvidenceAnchor, RawObservation, canonical_json
from .contracts.temporal import evaluate_temporal
from .documents import DocumentCache, DocumentError, PDFDocument
from .fresh_decision import POLICY_SHA256, load_policy
from .registry import load_profile, load_registry
from .sources import ContentStore, IntegrityError, SCHEMA as SOURCE_SCHEMA, validate_edition_proofs

SCHEMA = "source-bound-development-events-v1"
_STAGE_TERMS = {
    "MRE": r"\b(?:MRE|Mineral Resource Estimate)\b",
    "Scoping": r"\bScoping Study\b",
    "PFS": r"\b(?:PFS|Pre[- ]?Feasibility Study)\b",
    "DFS": r"\b(?:DFS|Definitive Feasibility Study)\b",
    "Construction": r"\bConstruction\b",
    "Production": r"\bProduction\b",
}
_NEGATED = re.compile(r"\b(?:not|never)\s+(?:(?:yet|been)\s+)*(?:completed|finished|started|commenced|released|published)\b", re.I)
_FUTURE = re.compile(r"\b(?:will|would)\s+(?:(?:have|been|be)\s+)*(?:commence|begin|start|undertake|complete|release|publish|finish)\w*\b"
                     r"|\b(?:plan(?:s|ned)?|expect(?:s|ed)?|intend(?:s|ed)?|target(?:s|ed)?|schedul(?:e[ds]?|ing))\b"
                     r"\s+(?:to|for|that)\b.{0,40}\b(?:complete|commence|begin|start|publish|launch|undertake|"
                     r"completion|commencement|production)\w*\b", re.I)
_COMPLETED = re.compile(r"\b(?:completed|finalised|finalized|finished|released|published)\b", re.I)
_COMMENCED = re.compile(r"\b(?:has\s+)?(?:commenced|began|started|achieved)\b", re.I)
_EARLY_WORKS = re.compile(r"\b(?:early (?:site access|construction|works)|site mobili[sz]ation|enabling works)\b", re.I)
_DATE_LITERAL = re.compile(r"(?:(?:[1-3]?[0-9])\s+)?(?:January|February|March|April|May|June|July|August|September|"
                           r"October|November|December)\s+[12][0-9]{3}", re.I)
_STUDY_RESULTS_RELEASE = (
    r"(?:\b(?:released|published)\s+(?:the|a)\s+"
    r"|\b(?:is\s+pleased\s+to\s+(?:announce|report)|announces|reports)\s+the\s+results\s+of\s+(?:the|a)\s+)"
    r"(?:(?:final|updated|revised|enhanced)\s+)?"
)
_ISSUER_NOTICE = re.compile(r"\b(?:ASX|RNS)\s+(?:announcement|release)\b", re.I)
_PLANNED_STUDY_RELEASE = re.compile(r"\b(?:planned|expected|scheduled|targeted)\s+for\s+(?:release|publication)\b", re.I)
_UNCERTAIN_STUDY_RELEASE = re.compile(r"\b(?:if|whether|unless|may have|could have|possibly|reportedly)\b", re.I)
STUDY_RESULTS_RELEASED = "STUDY_RESULTS_RELEASED"
STUDY_STAGES = frozenset({"Scoping", "PFS", "DFS"})
DATED_STUDY_POLICY_VERSION = "census-dated-study-event-v1"
DATED_STUDY_POLICY_V2 = "census-dated-study-event-v2"
DATED_STUDY_POLICY_V3 = "census-dated-study-event-v3"
DATED_STUDY_POLICY_V4 = "census-dated-study-event-v4"
PUBLICATION_MILESTONE_POLICY = "census-milestone-publication-v1"
PUBLICATION_MILESTONE_ROLE = "MILESTONE_BY_PUBLICATION"
PUBLICATION_MILESTONE_STAGES = STUDY_STAGES | {"MRE"}
_PUBLICATION_ACT = re.compile(
    r"\b(?:is pleased to (?:announce|report|release|advise)|announces|reports|releases|publishes|"
    r"(?:has )?(?:released|published)|has completed)\b", re.I,
)
_PUBLICATION_NOTICE = re.compile(r"\b(?:(?:ASX|RNS)\s+(?:announcement|release)|market announcement|media release)\b", re.I)
_ASX_ISSUER = re.compile(r"\b(?:Limited|Ltd)\b.{0,115}(?:\b(?:ASX|RNS)\s*:\s*[A-Z0-9]{2,8}\b|\bthe Company\b)", re.I)
_MILESTONE_RESULT = re.compile(r"\b\d+(?:[.,]\d+)*\s*(?:Mt|kt|ppm|tpa|ktpa|years?|%)(?=\s|$|[,.;])", re.I)
_ATTACHED_EXCHANGE = re.compile(
    r"\bCompany Announcements Office Australian Securities Exchange(?: Limited)?\b"
    r".{0,180}\battached a Market Release titled\b", re.I,
)
_STUDY_RELEASE_PATTERNS = {
    DATED_STUDY_POLICY_VERSION: _STUDY_RESULTS_RELEASE,
    DATED_STUDY_POLICY_V2: _STUDY_RESULTS_RELEASE.replace(r"\s+results\s+", r"\s+(?:results|outcomes)\s+"),
    DATED_STUDY_POLICY_V3: _STUDY_RESULTS_RELEASE.replace(r"\s+results\s+", r"\s+(?:results|outcomes)\s+"),
    DATED_STUDY_POLICY_V4: _STUDY_RESULTS_RELEASE.replace(r"\s+results\s+", r"\s+(?:results|outcomes)\s+"),
}
_FILED_NOTICE = re.compile(r"\bASX\s+release\b", re.I)
_FILED_STUDY_RELEASE = r"\bis\s+pleased\s+to\s+release\s+(?:the|a)\s+"
_FILED_RESULTS_HEADING = re.compile(r"(?:\d+\.\s*)?(?:key\s+)?study\s+(?:results|outcomes)(?:\s+and\s+metrics)?", re.I)
_FILED_RESULT_VALUE = re.compile(r"\b\d+(?:[.,]\d+)*\s+(?:Mt|kt|tpa|ktpa|years?)\b", re.I)
FILED_STUDY_WITNESSES = (
    ("title", "DEVELOPMENT_FILED_STUDY_TITLE"),
    ("heading", "DEVELOPMENT_FILED_STUDY_RESULTS_HEADING"),
    ("result", "DEVELOPMENT_FILED_STUDY_RESULT"),
)
MILESTONE_SCOPE_SECTION_LIMIT = 950
_COMPLETION_DATE = r"(?:\s+\((?:DFS|PFS|BFS)\))?(?:\s+(?:was|has been|had been))?\s+(?:completed|finalised|finalized|finished)\s+(?:in|on)\s+"
_LEADING_EVENT_DATE = r"^(?:in|on)\s+{date},\s+[\w &’'.-]{{1,90}}?\s+{event}"


def _canonical_sha(value) -> str:
    return sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _flatten(text: str) -> str:
    return " ".join(text.split())


def _classification(stage: str, quote: str) -> tuple[str, str]:
    mentioned = {name for name, expression in _STAGE_TERMS.items() if re.search(expression, quote, re.I)}
    if stage not in mentioned:
        return "INSUFFICIENT_CONTEXT", "DECLARED_STAGE_NOT_IN_EVIDENCE"
    if len(mentioned) > 1:
        return "INSUFFICIENT_CONTEXT", "MULTIPLE_MILESTONE_STAGES_IN_REVIEW_SPAN"
    if _NEGATED.search(quote):
        return "NOT_COMPLETED", "EXPLICITLY_NOT_COMPLETED"
    if _FUTURE.search(quote):
        return "PLANNED", "FUTURE_OR_CONDITIONAL_LANGUAGE"
    if stage in {"Construction", "Production"}:
        if re.search(r"\b(?:pilot|bench|trial|test|demonstration)\b", quote, re.I):
            return "INSUFFICIENT_CONTEXT", "TRIAL_ACTIVITY_DOES_NOT_ESTABLISH_PROJECT_STAGE"
        if stage == "Construction" and _EARLY_WORKS.search(quote):
            return "EARLY_WORKS", "EARLY_OR_ENABLING_WORKS_DO_NOT_ESTABLISH_FORMAL_CONSTRUCTION"
        started = r"(?:commenced|began|started|achieved)"
        if _COMMENCED.search(quote) and re.search(rf"\b{stage}\s+(?:(?:has|had)\s+)?{started}\b"
                                                 rf"|\b{started}\s+(?:commercial\s+)?{stage}\b", quote, re.I):
            return "ATTAINED", "EXPLICIT_STAGE_COMMENCEMENT"
    elif _COMPLETED.search(quote):
        return "COMPLETED", "EXPLICIT_COMPLETION_LANGUAGE"
    elif stage in STUDY_STAGES:
        terms = _STAGE_TERMS[stage]
        began = r"(?:commenced|began|started)"
        if re.search(rf"{terms}\s+(?:has\s+)?{began}\b|\b{began}\s+(?:(?:the|a)\s+)?{terms}", quote, re.I):
            return "ONGOING", "STUDY_COMMENCEMENT_WITHOUT_COMPLETION"
    return "MENTIONED", "NO_COMPLETION_OR_COMMENCEMENT_CLAIM"


def review_development_language(quote: str) -> tuple[tuple[str, str, str], ...]:
    """Identify quoted milestone roles without attributing the result to a Project."""
    return tuple((stage, *_classification(stage, quote)) for stage, expression in _STAGE_TERMS.items()
                 if re.search(expression, quote, re.I))


def reported_calendar_date(token: str | None) -> str | None:
    """Keep a reported date at the precision actually disclosed."""
    if token is None:
        return None
    token = re.sub(r"(?<=[A-Za-z]), (?=[12][0-9]{3}$)", " ", token)
    if _DATE_LITERAL.fullmatch(token):
        pattern = "%d %B %Y" if token[0].isdigit() else "%B %Y"
        parsed = datetime.strptime(token.title(), pattern)
        return parsed.date().isoformat() if token[0].isdigit() else parsed.strftime("%Y-%m")
    if re.fullmatch(r"(?:early |mid[ -]|late )?[12][0-9]{3}", token, re.I):
        return token[-4:]
    raise ValueError("D1 binding date must be a reported calendar day, month, or year")


def _native_quote_start(view, quote, context):
    if context is None:
        if not quote or view.count(quote) != 1:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "REVIEW_QUOTE_NOT_UNIQUE_ON_PAGE")
        return view.index(quote)
    context = _flatten(context)
    outer, inner = view.find(context), context.find(quote)
    if (not quote or not context or min(outer, inner) < 0
            or outer != view.rfind(context) or inner != context.rfind(quote)):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "REVIEW_QUOTE_CONTEXT_NOT_UNIQUE_ON_PAGE")
    return outer + inner


def bind_native_quote(document: PDFDocument, source_key: str, page: int, quote: str, purpose: str,
                      *, context: str | None = None) -> EvidenceAnchor:
    """Pin one native occurrence in the existing page view, optionally by its enclosing text."""
    view = _flatten(document.locate(page).text)
    quote = _flatten(quote)
    start = _native_quote_start(view, quote, context)
    span = {"view": "NATIVE_PDF_WHITESPACE_FOLDED", "scope": "PAGE", "start": start, "end": start + len(quote)}
    return EvidenceAnchor(
        anchor_id=_canonical_sha([SCHEMA, source_key, document.source_sha256, page, span, quote, purpose]),
        source_key=source_key, source_sha=document.source_sha256, page=page, quote=quote,
        locator=f"PDF page {page}, native whitespace-folded characters {start}-{start + len(quote)}",
        text_span=span, role=purpose,
    )


def _study_release_expression(stage, policy, named_scope):
    name = rf"[“\"']?{re.escape(named_scope)}\s+" if named_scope else ""
    return f"{_STUDY_RELEASE_PATTERNS[policy]}{name}{_STAGE_TERMS[stage]}"


def study_results_released(stage: str, quote: str, *, policy: str = DATED_STUDY_POLICY_VERSION, named_scope="") -> bool:
    """Recognize the issuer's act of disclosing results for one named study type."""
    return (
        stage in STUDY_STAGES
        and not (_FUTURE.search(quote) or _NEGATED.search(quote) or _UNCERTAIN_STUDY_RELEASE.search(quote))
        and bool(re.search(_study_release_expression(stage, policy, named_scope), quote, re.I))
    )


def _date_in_event(date_token: str, event_quote: str) -> bool:
    return bool(re.search(rf"\b(?:in|on)\s+{re.escape(date_token)}\b", event_quote, re.I))


def calendar_precedes(earlier: str, later: str) -> bool:
    """Order canonical calendar dates only when their reported precision cannot overlap."""
    return earlier < later and not later.startswith(earlier + "-")


def _title_identity(text):
    return re.sub(r"\brare earths\b", "rare earth", text.casefold()).split()


def _attached_release_matches(stage, token, statement, publication, scope, cover, heading):
    if not publication or not scope or not cover or not heading or not re.fullmatch(r"\d{1,2} [A-Za-z]+ \d{4}", token):
        return False
    if not (cover.page + 1 == heading.page == statement.page == publication.page == scope.page
            and len({item.source_sha for item in (statement, publication, scope, cover, heading)}) == 1
            and publication.text_span["end"] <= heading.text_span["start"] < statement.text_span["start"]):
        return False
    day, month, year = token.split()
    date_token = rf"\b0?{int(day)}(?:st|nd|rd|th)? {month} {year}\b"
    title = re.fullmatch(rf"{_STAGE_TERMS[stage]}\s+results", heading.quote, re.I)
    attached = _ATTACHED_EXCHANGE.search(cover.quote)
    statement_result = re.search(
        rf"\bannounce(?:s)? the completion of the {re.escape(scope.quote)}\s+{_STAGE_TERMS[stage]}\b",
        statement.quote, re.I,
    )
    return bool(token in publication.quote and title and attached and statement_result
                and re.search(date_token, cover.quote[:attached.start()], re.I)
                and _title_identity(cover.quote[attached.end():].strip(" –—:-"))
                == _title_identity(f"{scope.quote} {heading.quote}"))


def _filed_study_matches(stage, token, statement, publication, scope, title, heading, result):
    """Verify a dated exchange notice that itself files the named study and its outcomes."""
    if not all((publication, scope, title, heading, result)) or not re.fullmatch(r"\d{1,2} [A-Za-z]+ \d{4}", token):
        return False
    witnesses = statement, publication, scope, title, heading, result
    if (len({anchor.source_sha for anchor in witnesses}) != 1 or len({anchor.source_key for anchor in witnesses}) != 1
            or not publication.page == scope.page == statement.page < title.page
            or not title.page + 1 == heading.page == result.page
            or not publication.text_span["end"] <= statement.text_span["start"] <= scope.text_span["start"]
            or not scope.text_span["end"] <= statement.text_span["end"]
            or not heading.text_span["end"] <= result.text_span["start"]):
        return False
    return bool(
        token in publication.quote and _FILED_NOTICE.search(publication.quote)
        and re.search(rf"{_FILED_STUDY_RELEASE}{_STAGE_TERMS[stage]}", statement.quote, re.I)
        and re.fullmatch(rf"{re.escape(scope.quote)}\s+{_STAGE_TERMS[stage]}", title.quote, re.I)
        and _FILED_RESULTS_HEADING.fullmatch(heading.quote)
        and _FILED_RESULT_VALUE.search(result.quote)
    )


def dated_study_policy_definition(policy: str) -> dict:
    definition = {
        "stage_patterns": {stage: _STAGE_TERMS[stage] for stage in sorted(STUDY_STAGES)},
        "study_release": _STUDY_RELEASE_PATTERNS[policy], "study_completion": _COMPLETED.pattern,
        "completion_date": _COMPLETION_DATE, "leading_event_date": _LEADING_EVENT_DATE,
        "planned": _FUTURE.pattern, "negated": _NEGATED.pattern,
        "planned_study_release": _PLANNED_STUDY_RELEASE.pattern,
        "uncertain_study_release": _UNCERTAIN_STUDY_RELEASE.pattern,
        "issuer_notice": _ISSUER_NOTICE.pattern,
        "scope_section_limit": MILESTONE_SCOPE_SECTION_LIMIT,
        "history_order": "NONOVERLAPPING_REPORTED_CALENDAR_PRECISION",
    }
    if policy == DATED_STUDY_POLICY_V3:
        definition["attached_exchange_notice"] = {
            "notice": _ATTACHED_EXCHANGE.pattern, "ordering": "EXCHANGE_COVER_THEN_NAMED_RESULTS",
            "witnesses": ["ISSUER_DATE", "EXCHANGE_COVER", "NAMED_RESULTS_HEADING", "SCOPED_COMPLETION_ANNOUNCEMENT"],
        }
    if policy == DATED_STUDY_POLICY_V4:
        definition["filed_study_results"] = {
            "notice": _FILED_NOTICE.pattern, "release_claim": _FILED_STUDY_RELEASE,
            "heading": _FILED_RESULTS_HEADING.pattern, "numeric_result": _FILED_RESULT_VALUE.pattern,
            "ordering": "SAME_PAGE_SCOPED_NOTICE_THEN_NAMED_STUDY_AND_OUTCOMES",
            "witnesses": [role for _, role in FILED_STUDY_WITNESSES],
        }
    return definition


def dated_study_matches(stage, role, token, statement, publication, *, policy=DATED_STUDY_POLICY_VERSION,
                        attachment=(), named_scope=""):
    if not token or stage not in STUDY_STAGES:
        return False
    if role == "COMPLETED":
        return _classification(stage, statement.quote)[0] == role and bool(
            re.search(rf"{_STAGE_TERMS[stage]}{_COMPLETION_DATE}{re.escape(token)}\b", statement.quote, re.I)
        )
    if role == STUDY_RESULTS_RELEASED and attachment:
        if _FUTURE.search(statement.quote) or _NEGATED.search(statement.quote) or _UNCERTAIN_STUDY_RELEASE.search(statement.quote):
            return False
        if policy == DATED_STUDY_POLICY_V4 and len(attachment) == 4:
            return _filed_study_matches(stage, token, statement, publication, *attachment)
        return policy == DATED_STUDY_POLICY_V3 and len(attachment) == 3 and _attached_release_matches(
            stage, token, statement, publication, *attachment
        )
    if role != STUDY_RESULTS_RELEASED or not study_results_released(
        stage, statement.quote, policy=policy, named_scope=named_scope,
    ):
        return False
    results = _study_release_expression(stage, policy, named_scope)
    return (
        re.search(_LEADING_EVENT_DATE.format(date=re.escape(token), event=results), statement.quote, re.I)
        is not None or (
            publication is not None and publication.page == statement.page
            and token in publication.quote and _ISSUER_NOTICE.search(publication.quote) is not None
        )
    )


def _scope_anchors(binding, document, key, page, statement):
    scope = bind_native_quote(document, key, page, binding["scope_quote"], "DEVELOPMENT_PROJECT_SCOPE",
                              context=binding.get("scope_context"))
    if "scope_section_quote" in binding:
        section = bind_native_quote(
            document, key, page, binding["scope_section_quote"], "DEVELOPMENT_SCOPE_SECTION",
        )
        if (len(section.quote) > MILESTONE_SCOPE_SECTION_LIMIT or not all(
            section.text_span["start"] <= ref.text_span["start"] <= ref.text_span["end"] <= section.text_span["end"]
            for ref in (statement, scope)
        )):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "MILESTONE_OUTSIDE_PROJECT_SCOPE_SECTION")
        return scope, section
    gap = max(statement.text_span["start"], scope.text_span["start"]) - min(
        statement.text_span["end"], scope.text_span["end"],
    )
    if gap > 160:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_NOT_LOCAL_TO_MILESTONE")
    return scope, None


def publication_milestone_policy_definition():
    return {
        "stages": {stage: _STAGE_TERMS[stage] for stage in sorted(PUBLICATION_MILESTONE_STAGES)},
        "publisher": _ASX_ISSUER.pattern, "publication_action": _PUBLICATION_ACT.pattern,
        "publication_notice": _PUBLICATION_NOTICE.pattern, "outcome_value": _MILESTONE_RESULT.pattern,
        "planned": _FUTURE.pattern, "negated": _NEGATED.pattern, "uncertain": _UNCERTAIN_STUDY_RELEASE.pattern,
        "event_date_role": "REPORT_PUBLICATION", "completion_date_role": "UPPER_BOUND_ONLY",
    }


def publication_milestone_matches(stage, token, anchors):
    """A dated issuance binds the completion upper bound to publication of the actual report."""
    by_role = {anchor.role: anchor for anchor in anchors}
    statement, scope, publication, issuer, title, outcome = (by_role.get(role) for role in (
        "DEVELOPMENT_STAGE_CLAIM", "DEVELOPMENT_PROJECT_SCOPE", "DEVELOPMENT_PUBLICATION_DATE",
        "DEVELOPMENT_PUBLICATION_ISSUER", "DEVELOPMENT_PUBLICATION_TITLE", "DEVELOPMENT_PUBLISHED_RESULT",
    ))
    if not (all((statement, scope, publication, issuer, title, outcome)) and stage in PUBLICATION_MILESTONE_STAGES
            and token and len({(anchor.source_sha, anchor.page) for anchor in by_role.values()}) == 1):
        return False
    pattern = r"\b(?:MRE|Mineral Resource(?: Estimate)?)\b" if stage == "MRE" else _STAGE_TERMS[stage]
    claim = statement.quote
    outcome_is_study_evidence = (re.search(pattern, outcome.quote, re.I) if stage == "MRE" else
                                 re.search(r"\b(?:NPV|IRR|capex|production|mine life|operating cost)\b", outcome.quote, re.I))
    return bool(
        token in publication.quote and _PUBLICATION_NOTICE.search(publication.quote)
        and _ASX_ISSUER.search(issuer.quote) and _PUBLICATION_ACT.search(claim)
        and not any(rule.search(claim) for rule in (_FUTURE, _NEGATED, _UNCERTAIN_STUDY_RELEASE))
        and re.search(pattern, claim, re.I) and re.search(pattern, title.quote, re.I)
        and scope.quote.casefold() in title.quote.casefold() and _MILESTONE_RESULT.search(outcome.quote)
        and outcome_is_study_evidence
        and statement.text_span["start"] <= issuer.text_span["start"] < issuer.text_span["end"] <= statement.text_span["end"]
        and statement.text_span["start"] <= scope.text_span["start"] < scope.text_span["end"] <= statement.text_span["end"]
    )


def publication_calendar_date(token):
    """Keep a publication day, including native day-of-month ordinal text."""
    return reported_calendar_date(re.sub(r"^(\d{1,2})(?:st|nd|rd|th)(?= )", r"\1", token)) if token else None


def read_publication_milestone(binding, edition, document, proofs, cutoff):
    """Read a source-bound milestone under Decision 20 without feeding the D1 reader."""
    key, page = edition["source_key"], binding["page"]
    anchors = tuple(bind_native_quote(document, key, page, binding[field], role,
                                      context=binding.get(f"{field}_context"))
                    for field, role in (
        ("quote", "DEVELOPMENT_STAGE_CLAIM"), ("scope_quote", "DEVELOPMENT_PROJECT_SCOPE"),
        ("publication_quote", "DEVELOPMENT_PUBLICATION_DATE"), ("issuer_quote", "DEVELOPMENT_PUBLICATION_ISSUER"),
        ("title_quote", "DEVELOPMENT_PUBLICATION_TITLE"), ("result_quote", "DEVELOPMENT_PUBLISHED_RESULT"),
    ))
    token = binding["publication_date_token"]
    if not publication_milestone_matches(binding["stage"], token, anchors):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_REPORT_PUBLICATION_OR_OUTCOME_UNBOUND")
    published = publication_calendar_date(token)
    if len(published or "") != 10:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_PUBLICATION_REQUIRES_REPORTED_DAY")
    temporal = evaluate_temporal(
        source_sha256=edition["sha256"], cutoff=cutoff, observation_role="HISTORICAL_EVENT",
        publication_date=published, reported_publication_date=published, event_date=published,
        acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs,
    )
    return published, token, anchors, temporal


def _event_claim(binding, statement, publication_anchor, published_date, attachment=(), *, named_scope=""):
    claim_state, reason = _classification(binding["stage"], statement.quote)
    policy = binding.get("event_policy", DATED_STUDY_POLICY_VERSION)
    if policy not in _STUDY_RELEASE_PATTERNS:
        raise DocumentError("CODE_ERROR", "UNRECOGNIZED_DATED_STUDY_POLICY")
    dated_study_policy = "event_policy" in binding
    if (dated_study_policy and claim_state == "MENTIONED" and binding["stage"] in STUDY_STAGES
            and _PLANNED_STUDY_RELEASE.search(statement.quote)):
        claim_state, reason = "PLANNED", "FUTURE_OR_CONDITIONAL_LANGUAGE"
    date_token = binding.get("event_date_token")
    attached_notice = binding.get("event_date_source") == "ATTACHED_EXCHANGE_NOTICE"
    filed_notice = binding.get("event_date_source") == "FILED_ISSUER_STUDY_RESULTS"
    if attached_notice and policy != DATED_STUDY_POLICY_V3:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "ATTACHED_EXCHANGE_NOTICE_POLICY_UNBOUND")
    if filed_notice and (policy != DATED_STUDY_POLICY_V4 or not attachment):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "FILED_ISSUER_STUDY_RESULTS_UNBOUND")
    if binding.get("event_date_role") == STUDY_RESULTS_RELEASED:
        if not (attached_notice or filed_notice or study_results_released(
            binding["stage"], statement.quote, policy=policy, named_scope=named_scope,
        )):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "ISSUER_STUDY_RESULTS_RELEASE_UNBOUND")
        claim_state, reason = STUDY_RESULTS_RELEASED, "EXPLICIT_ISSUER_STUDY_RESULTS_RELEASE"
    release_date = binding.get("event_date_source") == "SAME_ISSUER_NOTICE"
    if release_date or attached_notice or filed_notice:
        if (claim_state != STUDY_RESULTS_RELEASED or date_token is not None or publication_anchor is None
                or publication_anchor.page != statement.page
                or not (attachment if attached_notice or filed_notice else _ISSUER_NOTICE.search(publication_anchor.quote))):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "STUDY_RESULTS_RELEASE_DATE_UNBOUND")
        date_token = binding["publication"]["date_token"]
    if date_token is not None and not (release_date or attached_notice or filed_notice) and not _date_in_event(date_token, statement.quote):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EVENT_DATE_NOT_BOUND_TO_QUOTE")
    if (dated_study_policy and claim_state in {"COMPLETED", STUDY_RESULTS_RELEASED}
            and not dated_study_matches(binding["stage"], claim_state, date_token, statement, publication_anchor,
                                        policy=policy, attachment=attachment, named_scope=named_scope)):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "DATE_NOT_BOUND_TO_STUDY_EVENT")
    event_date = reported_calendar_date(date_token)
    if (dated_study_policy and event_date and published_date
            and calendar_precedes(published_date, event_date)):
        raise DocumentError("SCIENTIFIC_CONFLICT", "HISTORICAL_STUDY_EVENT_AFTER_ISSUER_PUBLICATION")
    return claim_state, reason, date_token, event_date


def _attached_release(binding, document, key, scope):
    if filed := binding.get("filed_study_results"):
        if not all(name in filed for name, _ in FILED_STUDY_WITNESSES):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "FILED_ISSUER_STUDY_RESULTS_UNBOUND")
        return (scope, *(bind_native_quote(document, key, filed[name]["page"], filed[name]["quote"], role)
                         for name, role in FILED_STUDY_WITNESSES))
    spec = binding.get("attached_release")
    if spec is None:
        return ()
    return (scope, *(bind_native_quote(document, key, spec[name]["page"], spec[name]["quote"], role)
                     for name, role in (("cover", "DEVELOPMENT_EXCHANGE_COVER"),
                                        ("heading", "DEVELOPMENT_STUDY_RESULTS_HEADING"))))


def read_milestone_evidence(binding, edition, document, proofs, cutoff, *, named_study=False):
    """Read one source-bound claim without projecting a stage or decision score."""
    page, key, digest = binding["page"], edition["source_key"], edition["sha256"]
    statement = bind_native_quote(document, key, page, binding["quote"], "DEVELOPMENT_STAGE_CLAIM",
                                  context=binding.get("quote_context"))
    scope, section = _scope_anchors(binding, document, key, page, statement)
    publication = binding.get("publication")
    publication_anchor = None
    if publication:
        publication_anchor = bind_native_quote(
            document, key, publication["page"], publication["quote"], "DEVELOPMENT_PUBLICATION_DATE",
        )
        if publication["date_token"] not in publication_anchor.quote:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "PUBLICATION_DATE_NOT_BOUND_TO_QUOTE")
    published_date = reported_calendar_date(publication["date_token"]) if publication else None
    attachment = _attached_release(binding, document, key, scope)
    claim_state, reason, date_token, event_date = _event_claim(
        binding, statement, publication_anchor, published_date, attachment,
        named_scope=scope.quote if named_study else "",
    )
    reached = claim_state in {"COMPLETED", "ATTAINED", STUDY_RESULTS_RELEASED}
    role = "HISTORICAL_EVENT" if reached else "ENGINEERING_PLAN" if claim_state == "PLANNED" else "DOCUMENT"
    decision = evaluate_temporal(
        source_sha256=digest, cutoff=cutoff, observation_role=role, publication_date=published_date,
        acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"],
        event_date=event_date if reached else None, evidence=proofs,
    )
    anchors = ([statement, scope] + ([publication_anchor] if publication_anchor else [])
               + ([section] if section else []) + list(attachment[1:]))
    return claim_state, reason, role, event_date, date_token, published_date, anchors, decision


EXPLORATION_POLICY_VERSION = "dated-exploration-census-v1"
EXPLORATION_ROLE = "DATED_EXPLORATION_ACTIVITY"
EXPLORATION_LABELS = {"A1": "探勘", "A2": "探勘"}
EXPLORATION_RULES = {
    "A1": "EXPLORATION_WITHOUT_SELECTED_MRE",
    "A2": "EXPLORATION_WITH_SELECTED_MRE",
}
_EXPLORATION_ACTIVITY = re.compile(
    r"\b(?:drill\w*|assay\w*|geochem\w*|rock\s+chip|sampl\w*|soil\s+survey|RAB|air[ -]?core)\b", re.I,
)
_EXPLORATION_DONE = re.compile(
    r"\b(?:completed|commenced|conducted|undertook|undertaken|drilled|assayed|collected|submitted|"
    r"intersected|intercepts|performed|returned|received|identified|reported|discovery|results|generated|yielded|included)\b", re.I,
)
_EXPLORATION_NOT_ACTUAL = re.compile(
    r"\b(?:will|would|planned|proposed|expected|anticipated|envisaged|intends? to|plans? to|not conducted|"
    r"not carried out|not completed|not commenced|no drilling|no samples|no assays)\b", re.I,
)
_EXPLORATION_RESULTS = re.compile(r"\bis pleased to (?:report|announce|advise)\b", re.I)
_EXPLORATION_ISSUER_NOTICE = re.compile(r"\b(?:ASX|RNS)\s+(?:announcement|release)\b", re.I)
_EXPLORATION_DATE_INTRO = r"\b(?:in|on|during|dated|during the month of|release,)\s+"
_EXPLORATION_REFERENCE_TITLE = r"\b(?:ASX|RNS)\s+(?:release|announcement)\s*:\s*[“\"][^”\"]{1,150}[”\"]\s+"
EXPLORATION_POLICY_SHA = _canonical_sha({
    "policy_version": EXPLORATION_POLICY_VERSION, "decision": 11, "scope": "CENSUS_DISPLAY_ONLY",
    "role": EXPLORATION_ROLE, "labels": EXPLORATION_LABELS, "rules": EXPLORATION_RULES,
    "historical_stage_rules_commit": "8b451918e5fb0237db54cc205392a152f598adc2",
    "historical_stage_rules_sha256": "aa20003b05d5a791d33dea75ca61b87cf12a5926e02081a220779fd0bf7828a4",
    "activity": {"pattern": _EXPLORATION_ACTIVITY.pattern, "completion": _EXPLORATION_DONE.pattern,
                 "excluded": _EXPLORATION_NOT_ACTUAL.pattern, "results_disclosure": _EXPLORATION_RESULTS.pattern,
                 "release_notice": _EXPLORATION_ISSUER_NOTICE.pattern, "date_introduction": _EXPLORATION_DATE_INTRO,
                 "reference_title": _EXPLORATION_REFERENCE_TITLE},
})


def exploration_code(has_selected_mre: bool):
    """Apply the V2 A1/A2 split to one V3 selected-MRE state."""
    if type(has_selected_mre) is not bool:
        raise ValueError("Exploration stage requires a verified selected-MRE state")
    return "A2" if has_selected_mre else "A1"


def _span_gap(first, second):
    left, right = first.text_span, second.text_span
    return max(left["start"], right["start"]) - min(left["end"], right["end"])


def _exploration_results_date_matches(date_token, statement, release_date, result):
    if release_date is None or release_date.role != "DEVELOPMENT_EXPLORATION_RESULTS_DATE":
        return False
    if (release_date.page != statement.page or release_date.text_span["end"] > statement.text_span["start"]
            or release_date.text_span["start"] > 350 or date_token not in release_date.quote
            or not (_EXPLORATION_RESULTS.search(statement.quote) or _EXPLORATION_ISSUER_NOTICE.search(release_date.quote))):
        return False
    if result is None:
        return bool(_EXPLORATION_ACTIVITY.search(statement.quote) and _EXPLORATION_DONE.search(statement.quote))
    return bool(
        result.role == "DEVELOPMENT_EXPLORATION_RESULT" and result.page == statement.page
        and result.text_span["start"] >= statement.text_span["end"] and _span_gap(result, statement) <= 500
        and _EXPLORATION_ACTIVITY.search(result.quote) and _EXPLORATION_DONE.search(result.quote)
        and not _EXPLORATION_NOT_ACTUAL.search(result.quote)
    )


def explicit_exploration_event(date_token, quote):
    """Check explicit, completed exploration wording with a date in that statement."""
    marker = rf"{_EXPLORATION_DATE_INTRO}(?:[A-Za-z]+(?:\s+20\d{{2}})?\s+and\s+)?{re.escape(date_token)}\b"
    identified_date = re.search(marker, quote, re.I) or re.search(
        rf"{_EXPLORATION_REFERENCE_TITLE}{re.escape(date_token)}\b", quote, re.I,
    )
    return bool(identified_date and _EXPLORATION_ACTIVITY.search(quote) and _EXPLORATION_DONE.search(quote)
                and not _EXPLORATION_NOT_ACTUAL.search(quote))


def exploration_activity_matches(date_token, statement, scope, anchors=()):
    """Revalidate a historical activity date or a source's dated result release."""
    roles = {anchor.role: anchor for anchor in anchors}
    quote = statement.quote
    scoped = _span_gap(statement, scope) <= 160
    if section := roles.get("DEVELOPMENT_SCOPE_SECTION"):
        scoped = section.page == statement.page and len(section.quote) <= MILESTONE_SCOPE_SECTION_LIMIT and all(
            section.text_span["start"] <= anchor.text_span["start"] < anchor.text_span["end"] <= section.text_span["end"]
            for anchor in (statement, scope)
        )
    return (
        statement.role == "DEVELOPMENT_STAGE_CLAIM" and scope.role == "DEVELOPMENT_PROJECT_SCOPE"
        and statement.page == scope.page and scoped and not _EXPLORATION_NOT_ACTUAL.search(quote)
        and (explicit_exploration_event(date_token, quote)
             or _exploration_results_date_matches(date_token, statement, roles.get("DEVELOPMENT_EXPLORATION_RESULTS_DATE"),
                                                 roles.get("DEVELOPMENT_EXPLORATION_RESULT")))
    )


def exploration_date_role(token, statement, anchors):
    """Separate evidence about result disclosure from the date on which fieldwork took place."""
    if any(anchor.role == "DEVELOPMENT_EXPLORATION_RESULTS_DATE" for anchor in anchors):
        return "ISSUER_RESULTS_PUBLICATION_DATE"
    reference = rf"(?:{_EXPLORATION_REFERENCE_TITLE}|\b(?:ASX|RNS)\b[^.]{{0,80}}\b(?:on|dated|release,)\s+)"
    if re.search(rf"{reference}{re.escape(token)}\b", statement.quote, re.I):
        return "REFERENCED_RESULTS_PUBLICATION_DATE"
    return "EXPLORATION_ACTIVITY_DATE"


def read_exploration_evidence(binding, edition, document, proofs, cutoff):
    """Bind the event date and Project scope without touching the D1 milestone reader."""
    page, key = binding["page"], edition["source_key"]
    statement = bind_native_quote(document, key, page, binding["quote"], "DEVELOPMENT_STAGE_CLAIM",
                                  context=binding.get("quote_context"))
    scope, section = _scope_anchors(binding, document, key, page, statement)
    anchors = [statement, scope] + ([section] if section else [])
    if release := binding.get("release_date_quote"):
        anchors.append(bind_native_quote(document, key, page, release, "DEVELOPMENT_EXPLORATION_RESULTS_DATE"))
        if result := binding.get("results_quote"):
            anchors.append(bind_native_quote(document, key, page, result, "DEVELOPMENT_EXPLORATION_RESULT"))
    token = binding.get("event_date_token")
    if not token or not exploration_activity_matches(token, statement, scope, anchors[2:]):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "EXPLORATION_ACTIVITY_DATE_OR_SCOPE_UNBOUND")
    event_date, publication, decision = exploration_event_timing(token, edition, proofs, cutoff)
    return event_date, token, publication, anchors, decision


def exploration_event_timing(token, edition, proofs, cutoff):
    """Use the shared scope-independent temporal gate for a bound exploration event."""
    event_date = reported_calendar_date(token)
    published = edition.get("publication_date")
    decision = evaluate_temporal(
        source_sha256=edition["sha256"], cutoff=cutoff, observation_role="HISTORICAL_EVENT",
        publication_date=published, reported_publication_date=published, acquired_at=edition["acquired_at"],
        reacquired_at=edition["reacquired_at"], event_date=event_date, evidence=proofs,
    )
    known_publication = published or decision.earliest_proven_public_date
    if known_publication and calendar_precedes(known_publication, event_date):
        raise DocumentError("SCIENTIFIC_CONFLICT", "HISTORICAL_EXPLORATION_AFTER_ISSUER_PUBLICATION")
    return event_date, known_publication, decision


def _review(binding, edition, document, proofs, cutoff, ordinal):
    claim_state, reason, role, event_date, date_token, published_date, anchors, decision = (
        read_milestone_evidence(binding, edition, document, proofs, cutoff)
    )
    statement, scope, *_ = anchors
    publication_anchor = next((ref for ref in anchors if ref.role == "DEVELOPMENT_PUBLICATION_DATE"), None)
    reached = claim_state in {"COMPLETED", "ATTAINED", STUDY_RESULTS_RELEASED}
    key, digest = edition["source_key"], edition["sha256"]
    observed = None
    if reached or claim_state == "PLANNED":
        scope_id = _canonical_sha([SCHEMA, binding["project_id"], binding["scope"]])
        observed = RawObservation(
            observation_id=_canonical_sha([SCHEMA, binding["project_id"], scope_id, statement.anchor_id]),
            project_id=binding["project_id"], scope_id=scope_id, source_key=key, source_sha=digest,
            variable="study_maturity_ord", quantity_kind="DEVELOPMENT_MILESTONE",
            raw_value=statement.quote, raw_unit=None, status="SHADOW", transform_version=SCHEMA,
            anchor_id=statement.anchor_id, event_date=event_date if reached else None,
            reported_publication_date=published_date, acquisition_date=edition["acquired_at"],
            observation_role=role, id_version=SCHEMA,
            original_payload={
                "stage": binding["stage"], "claim_state": claim_state, "event_date_token": date_token,
                "policy_ordinal": ordinal, "scope_label": binding["scope"],
                "scope_anchor_id": scope.anchor_id, "publication_anchor_id": (
                    publication_anchor.anchor_id if publication_anchor else None
                ),
            },
        )
    # A temporally eligible plan can be studied as a plan, not as a completed milestone.
    dated = reached and claim_state != STUDY_RESULTS_RELEASED and decision.status == "ELIGIBLE"
    return {
        "claim_state": claim_state, "reason": reason, "observation_role": role,
        "temporal_decision": decision.to_dict(), "temporal_evidence": [asdict(proof) for proof in proofs],
        "event_date": event_date if reached else None, "event_date_token": date_token,
        "shadow_ordinal": ordinal if dated else None, "ordinal_policy_sha256": POLICY_SHA256,
        "scope": binding["scope"], "evidence": [anchor.to_dict() for anchor in anchors],
        "raw_observation": observed.to_dict() if observed else None,
    }


def review_milestones(profile: Path, manifest: Path, assets: Path, bindings: Path, out: Path) -> dict:
    """Review exact native source spans and leave the formal D1 adapter unchanged."""
    settings = load_profile(profile)
    cutoff = settings.research_cutoff.isoformat()
    registry = {project.project_id for project in load_registry(settings.registry_path).projects}
    frozen_data = manifest.read_bytes()
    frozen_sha = sha256(frozen_data).hexdigest()
    sources = json.loads(frozen_data)
    binding_bytes = bindings.read_bytes()
    spec = json.loads(binding_bytes)
    if (spec["schema"] != SCHEMA or spec["source_manifest_sha256"] != frozen_sha or sources["schema"] != SOURCE_SCHEMA
            or (sources["profile_id"], sources["cutoff"], sources["timezone"])
            != (settings.profile_id, cutoff, settings.timezone.key)):
        raise ValueError("D1 binding, frozen manifest and research profile differ")
    ordinals = {label: int(ordinal) for ordinal, label in load_policy()["criteria"]["D1"]["meaning"].items()}
    if set(ordinals) != set(_STAGE_TERMS):
        raise ValueError("D1 policy stage vocabulary differs from the reviewed extractor")
    cases = spec["bindings"]
    if not cases or len({case["case_id"] for case in cases}) != len(cases):
        raise ValueError("D1 binding case IDs must be nonempty and unique")
    content = ContentStore(assets)
    editions = {item["receipt_sha256"]: item for item in sources["editions"]}
    cache = DocumentCache()
    views = {}
    results = []
    for binding in cases:
        project, digest, stage = (binding[name] for name in ("project_id", "source_sha256", "stage"))
        if project not in registry:
            raise ValueError("D1 binding Project ID lies outside the pinned cohort")
        edition = editions.get(binding["receipt_sha256"])
        row = {"case_id": binding["case_id"], "project_id": project, "stage": stage,
               "source_sha256": digest, "page": binding["page"]}
        try:
            if edition is None:
                raise DocumentError("SOURCE_UNAVAILABLE", "IMMUTABLE_EDITION_MISSING")
            if edition["sha256"] != digest or project not in edition["project_ids"] or edition["kind"] != "pdf":
                raise DocumentError("SCIENTIFIC_CONFLICT", "EDITION_OR_PROJECT_ID_MISMATCH")
            proofs = validate_edition_proofs(content, edition, settings.timezone)
            if not proofs:
                raise DocumentError("EVIDENCE_INSUFFICIENT", "EXACT_EDITION_PUBLIC_PROOF_MISSING")
            if digest not in views:
                views[digest] = cache.pdf(content.read(digest), digest)
            row.update(_review(binding, edition, views[digest], proofs, cutoff, ordinals[stage]))
        except DocumentError as error:
            row.update(claim_state=error.outcome, reason=str(error), shadow_ordinal=None)
        except OSError:
            row.update(claim_state="SOURCE_UNAVAILABLE", reason="SOURCE_OR_PROOF_BYTES_UNAVAILABLE", shadow_ordinal=None)
        except IntegrityError:
            row.update(claim_state="SCIENTIFIC_CONFLICT", reason="SOURCE_OR_PROOF_DIGEST_MISMATCH", shadow_ordinal=None)
        results.append(row)
    counts = Counter(row["claim_state"] for row in results)
    receipt = {
        "schema": SCHEMA, "research_profile_sha256": settings.sha256, "research_cutoff": cutoff,
        "source_manifest_sha256": frozen_sha, "bindings_sha256": sha256(binding_bytes).hexdigest(),
        "source_manifest_unique_sha256": len({item["sha256"] for item in sources["editions"]}),
        "case_states": dict(counts), "cases": results,
        "dated_eligible_milestone_assertions": sum(row["shadow_ordinal"] is not None for row in results),
        "formal_project_criterion_delta": 0, "formal_D1": "NOT_RUN",
        "status": "FAIL" if counts["SCIENTIFIC_CONFLICT"] or counts["CODE_ERROR"] else
                  "BLOCKED" if counts["SOURCE_UNAVAILABLE"] or counts["INSUFFICIENT_CONTEXT"] else "PASS",
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "development_milestones.json").write_text(canonical_json(receipt) + "\n", encoding="utf-8")
    return receipt
