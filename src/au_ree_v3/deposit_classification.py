"""Versioned legacy deposit vocabulary and source-bound geological classifications."""

from hashlib import sha256
import json
import re

from .attribute_batches import BatchClaim, NativeClaimDeclined, NativeRegion
from .contracts import ContractViolation, canonical_json
from .development import bind_native_quote, reported_calendar_date
from .documents import DocumentError


POLICY_VERSION = "census-deposit-classification-v1"
INTERPRETED_VERSION = "census-deposit-classification-v2"
SCOPED_CLAY_VERSION = "census-scoped-clay-host-v1"
ADAPTER = "APPROVED_DEPOSIT_CLASSIFICATION"
CLAY_ROLE = "CLAY_HOST_IONIC_NOT_CONFIRMED"
INTERPRETED_ROLE = "INTERPRETED_DEPOSIT_STYLE"
SPECULATIVE_ROLE = "SPECULATIVE_DEPOSIT_STYLE"
DESCRIPTION_ROLE = "SOURCE_REPORTED_DEPOSIT_CONTEXT"
APPROVED_LABELS = {
    "iac": "黏土賦存型（離子吸附未確認）", "hard": "硬岩型礦床", "placer": "砂礦型礦床",
    "CARBONATITE_HOSTED_REO": "碳酸岩寄主型稀土礦床",
    "IONIC_ADSORPTION_CLAY_HOSTED_REE": "離子吸附黏土型稀土礦床",
    "HEAVY_MINERAL_SANDS": "重礦物砂礦床",
}
RULE_SHA256 = {
    "deposit_exact": "db755aec7769f2cae05b8a8818843e9512961a73c21cc30b3bfedb411502729f",
    "deposit_clays": "7f400260af908e923faaa45fc951dbb0f2db6d6b1380df21267087bb2b3c96f8",
    "deposit_speculative": "82d688279e537e37b391ec7cc3792cfd93fb7bfbdf12750694294c4fc991ff13",
    "deposit_rules": "a0aa2e02d818419d93778114580093c1efe859ace41cfe208287b19b99150a93",
}
V2_REF = "2af6f611e51eb4ac9dda73419d1afeba70d1307e"
BASELINE_FUNNEL_SHA = "e42f2466941846a6d5512143199cc543fe59f0b8dc30d339e90b55b310fb4c4d"
V2_BLOBS = {
    "src/au_ree_v2/census.py": "b6c21b9ff644d57724c90646cc677d22e0bcacd97c709db8a6c8b562d94cf97b",
    "src/au_ree_v2/census_policy.py": "e4a5f817411ca1753a4b596c5a38c5507a3d6d1835542d8b5270434b7ead4941",
    "config/summary_rules.json": "1d8d7a4a83657eaf81550886423f997313fcf5fb2139608d7607d4b02d9cf753",
    "config/researcher_rule_decisions.json": "fd0811034a5bfaeb5ea0a4a4a442a0e0dd14b166e343b2134f7227030ace6802",
}
_TENTATIVE = re.compile(r"\b(?:may|might|could|potential|prospective|possible|exploration model|under investigation)\b", re.I)
_NON_ASSERTION = re.compile(r"\b(?:not|no|never|comparable|analogous|similar|unlike|compared|whether)\b", re.I)
_INTERPRETATION = re.compile(r"\b(?:interpreted to be|hosted (?:in|within|by)|associated with)\b", re.I)
_ASSERTED_HOST_STYLE = re.compile(r"\b(?:is (?:a|an)|confirms (?:high[- ]grade )?)\s*", re.I)
_ISSUER_AUTHORITY = re.compile(r"\b(?:Limited|Ltd)\b.{0,110}\b(?:ASX|RNS|the Company)\b", re.I)
_EXCHANGE_NOTICE = re.compile(r"\b(?:ASX|RNS)\s+(?:ANNOUNCEMENT|RELEASE)\b", re.I)
_COMPETENT_DECLARATION = re.compile(r"\bCompetent Person\b", re.I)
_COMPETENT_CREDENTIAL = re.compile(r"\b(?:MAusIMM|FAusIMM|Australian Institute of Mining and Metallurgy|AIG)\b", re.I)
_STYLE_WORDING = {
    "CARBONATITE_HOSTED_REO": r"\bcarbonatite(?: dykes?| system| regolith| host)?\b",
    "IONIC_ADSORPTION_CLAY_HOSTED_REE": r"\bionic[- ]adsorption (?:clay|rare earths?)\b",
    "iac": r"\bclay(?:[- ]hosted| zones?)?\b",
    "hard": r"\bhard[- ]rock\b",
    "placer": r"\bplacer\b",
    "HEAVY_MINERAL_SANDS": r"\bheavy mineral sands?\b",
}
_CONFIRMED_CLAY = re.compile(r"\b(?:identified|confirmed|discovered)\b.{0,100}\bclay[- ]hosted\s+rare earth", re.I)
_DIRECT_TYPES = {
    "CARBONATITE_HOSTED_REO": re.compile(r"\bconfirmed the discovery of a new niobium-\s*REE mineralised carbonatite system\b", re.I),
    "IONIC_ADSORPTION_CLAY_HOSTED_REE": re.compile(r"\bis an ionic adsorption clay-hosted rare earth deposit\b", re.I),
    "HEAVY_MINERAL_SANDS": re.compile(
        r"\bheavy mineral sands at the [^.]{1,60} deposit are hosted within\b"
        r"|\bheavy mineral sand and rare earth element project\b",
        re.I,
    ),
}
POLICY_SHA = sha256(canonical_json({
    "version": POLICY_VERSION, "v2_ref": V2_REF, "rule_sha256": RULE_SHA256, "v2_blob_sha256": V2_BLOBS,
    "baseline_funnel_sha256": BASELINE_FUNNEL_SHA,
    "native_roles": ["CONFIRMED_DEPOSIT_TYPE", CLAY_ROLE, SPECULATIVE_ROLE], "labels": APPROVED_LABELS,
    "scope_binding": "SAME_PHYSICAL_PAGE_AND_NATIVE_VIEW_WITHIN_CLASSIFICATION_QUOTE",
    "tentative": _TENTATIVE.pattern, "confirmed_clay": _CONFIRMED_CLAY.pattern,
    "declared_types": {term: pattern.pattern for term, pattern in _DIRECT_TYPES.items()},
}).encode()).hexdigest()
INTERPRETED_SHA = sha256(canonical_json({
    "version": INTERPRETED_VERSION, "decision": 19, "labels": APPROVED_LABELS,
    "role": INTERPRETED_ROLE, "purpose": "CENSUS_DISPLAY_ONLY", "assertion": _INTERPRETATION.pattern,
    "excluded": _NON_ASSERTION.pattern, "tentative": _TENTATIVE.pattern, "meaning": _STYLE_WORDING,
    "asserted_host_style": _ASSERTED_HOST_STYLE.pattern, "issuer": _ISSUER_AUTHORITY.pattern,
    "issuer_notice": _EXCHANGE_NOTICE.pattern,
    "competent_declaration": _COMPETENT_DECLARATION.pattern, "competent_credential": _COMPETENT_CREDENTIAL.pattern,
    "witnesses": ["ISSUER_OR_COMPETENT_PERSON", "PUBLICATION", "NAMED_SCOPE", "INTERPRETATION", "EXACT_VERSIONED_SYNONYM"],
}).encode()).hexdigest()


def load_deposit_routes(data, manifest_sha):
    spec = json.loads(data)
    if (spec["schema"] not in {POLICY_VERSION, INTERPRETED_VERSION} or spec["source_manifest_sha256"] != manifest_sha
            or spec["v2_ref"] != V2_REF or spec["v2_blob_sha256"] != V2_BLOBS
            or spec["baseline_funnel_sha256"] != BASELINE_FUNNEL_SHA):
        raise ContractViolation("Deposit rules require their pinned V2 authority and V3 source cohort")
    rules = spec["v2_parameters"]
    actual = {key: sha256((json.dumps(row, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()).hexdigest()
              for key, row in rules.items()}
    if actual != RULE_SHA256:
        raise ContractViolation("Deposit rules differ from the locked four V2 parameters")
    values = {key: row["value"] for key, row in rules.items()}
    projects = [row["project_id"] for row in spec["cases"]]
    if len(projects) != 27 or len(projects) != len(set(projects)):
        raise ContractViolation("Deposit scope requires unique fixed Project cases")
    cases = [*spec["cases"], *spec.get("supplemental_cases", ())]
    if len({row["case_id"] for row in cases}) != len(cases):
        raise ContractViolation("Supplemental deposit cases repeat a bound case identity")
    routes = [{**row, "adapter": ADAPTER, "legacy_rules": values} for row in cases]
    if spec["schema"] == INTERPRETED_VERSION:
        routes.extend(_interpreted_routes(spec, {row["case_id"] for row in cases}))
    elif "interpreted_synonyms" in spec or "interpreted_cases" in spec:
        raise ContractViolation("Interpreted deposit mappings require their governed schema")
    return [("DEPOSIT_TYPE", row) for row in routes]


def _interpreted_routes(spec, existing_ids):
    cases, synonyms = spec["interpreted_cases"], spec["interpreted_synonyms"]
    examples = {row["case_id"]: row for row in cases}
    terms = {row["term"].casefold(): row for row in synonyms}
    if (len(examples) != len(cases) or len(terms) != len(synonyms) or existing_ids.intersection(examples)
            or not {row["example_case_id"] for row in synonyms} <= set(examples)
            or not {row["synonym"]["quote"].casefold() for row in cases} <= set(terms)):
        raise ContractViolation("Interpreted deposit rules require distinct sourced examples and case IDs")
    for term, rule in terms.items():
        example = examples.get(rule["example_case_id"])
        if (not term or not example or rule["code"] not in _STYLE_WORDING
                or term != example["synonym"]["quote"].casefold()
                or not _interpretation_matches(example["statement"]["quote"], term, rule["code"])):
            raise ContractViolation("Interpreted deposit synonym lacks a matching original example")
    return [{**row, "adapter": ADAPTER, "decision": 19, "interpreted_code": terms[row["synonym"]["quote"].casefold()]["code"]}
            for row in cases]


def legacy_deposit_match(text, project_id, rules, *, host_review=None, selected_ore_sha=None):
    """Replay the original clay/exact/case-specific order for compatibility review."""
    level = None
    if text.casefold() in rules["deposit_clays"]:
        code, method = "iac", "clay"
    elif text in rules["deposit_exact"]:
        code, method = rules["deposit_exact"][text]
    elif host_review and (not host_review["selected_mre_required"]
                          or selected_ore_sha and selected_ore_sha == host_review["source_sha256"]):
        code, method = host_review["code"], "g4"
        if "evidence_level" in host_review:
            level = host_review["evidence_level"]
            if (level not in {"EXPLORATION_MODEL_ONLY", "DRILL_CONFIRMED_HOST"} or not host_review.get("scope")
                    or host_review.get("host_style") != "CLAY_HOSTED_REE" or code != "iac"):
                return None
            method = "clay"
    else:
        return None
    return {"code": code, "rule": rules["deposit_rules"][method],
            "qualifier": "IONIC_NOT_CONFIRMED" if code == "iac" else None,
            "potential_decision_required": project_id in rules["deposit_speculative"] or level == "EXPLORATION_MODEL_ONLY"}


def _anchor(document, key, spec, role):
    if "region" in spec:
        region = NativeRegion(page=spec["page"], **spec["region"])
        return region.anchor(document, key, spec["quote"], role)
    return bind_native_quote(document, key, spec["page"], spec["quote"], role, context=spec.get("context_quote"))


def _within(statement, item):
    if not (item and item.page == statement.page and item.quote in statement.quote):
        return False
    parent, child = (anchor.text_span or {} for anchor in (statement, item))
    view_keys = {"view", "scope", "start_line", "start_column"}
    return (all(parent.get(key) == child.get(key) for key in view_keys)
            and child.get("end_line", 0) <= parent.get("end_line", 0)
            and all(isinstance(span.get(key), int) for span in (parent, child) for key in ("start", "end"))
            and parent["start"] <= child["start"] < child["end"] <= parent["end"])


def matches_scoped_clay_host(quote, scope):
    """Match an affirmative host relation with the scope in its grammatical role."""
    if not scope or _TENTATIVE.search(quote) or _NON_ASSERTION.search(quote):
        return False
    named = rf"(?<!\w){re.escape(scope)}(?!\w)"
    clay = r"clay[- ]hosted (?:REE|rare earth elements?(?: \(REE\))?)"
    patterns = (
        rf"{named}(?: deposit)? is a {clay} deposit that has developed over an alkaline intrusion, "
        rf"referred to as the {named} intrusion\.",
        rf"The Mineral Resource estimate JORC \(20\d{{2}}\) of the {named} Project "
        rf"(?:now )?comprises [^.•]{{1,300}} {clay} deposits? \(Table \d+\)\.",
        rf"The [^().•]{{1,90}} project [^.•]{{1,160}} and contains "
        rf"one of the largest {clay} resources? in [^.•]{{1,80}} with a Mineral Resource Estimate of "
        rf"[\d,.]+\s*Mt\s*@\s*[\d,.]+\s*(?:ppm|%)\s+TREO \({named} deposit\)\.",
        rf"• Latest assays from the {named} Rare Earths? Project [^.•]{{1,250}} including:"
        rf"(?: o \d+(?:\.\d+)?m @ [\d,.]+ppm TREO [^.•]{{1,100}}){{1,3}}"
        r" • Mineralisation is hosted in a well-developed clay profile over a rare earth element "
        r"\(REE\) enriched granite\.",
    )
    return any(re.fullmatch(pattern, quote, re.I) for pattern in patterns)


def _interpretation_matches(claim, term, code):
    pattern = _STYLE_WORDING.get(code)
    if not pattern or _NON_ASSERTION.search(claim) or _TENTATIVE.search(claim):
        return False
    interpretation = rf"{_INTERPRETATION.pattern}(?: (?:associated with|a|an|the|weathered))*\s+"
    return bool(re.search(pattern, term, re.I) and re.search(
        rf"(?:{interpretation}|{_ASSERTED_HOST_STYLE.pattern}){re.escape(term)}\b", claim, re.I,
    ))


_MINERAL_SAND_STYLE = {
    "HEAVY_MINERAL_SANDS": (
        r"^The REE mineralisation at the Project is interpreted as an? "
        r"(?:unusually )?(?:high-grade, )?(?:lithified )?heavy mineral sands? system\.$",
        r"^The [^.]{1,150} of the [^.]{1,80} deposits? are hosted in heavy mineral sands? deposits?\.$",
        r"^The [^.]{1,65} deposit is a traditional mineral sands deposit\. Located in [^,.]{1,80}, "
        r"the deposit has significant zircon and rutile assemblages\.?$",
        r"^[\w -]{1,65} is a world-scale mineral sands deposit, containing a rich zircon-titanium HM assemblage$",
        r"^The [\w -]{1,65} deposit is hosted by fine[- ]grained,? silty sands of the [\w -]{1,85} Sands\. "
        r"The stratigraphic position and fine grain size distribution of the heavy mineral(?:s)? "
        r"is indicative that the sediments were laid down in a lower energy marine setting\.$",
    ),
    "placer": (r"^The deposit is an? (?:continuous, )?(?:strandline-type )?mineral sands? placer deposit\b",),
}


def matches_reported_mineral_sands(claim, code, glossary=""):
    """Recognize an asserted mineral-sand host or placer, with local abbreviation evidence."""
    if _NON_ASSERTION.search(claim) or _TENTATIVE.search(claim):
        return False
    if glossary and re.fullmatch(r"heavy mineral sands \(HMS\)", glossary, re.I):
        claim = re.sub(r"\bHMS\b", "heavy mineral sands", claim)
    return any(re.search(pattern, claim, re.I) for pattern in _MINERAL_SAND_STYLE.get(code, ()))


def matches_named_sedimentary_heavy_minerals(classification, host, scope):
    """Recognize a named fine-grained HM deposit with an explicit sand host."""
    named = re.escape(scope)
    return bool(
        scope and re.fullmatch(
            rf"{named} is (?:a|one of \w+) fine-grained heavy mineral \(HM\) deposits?"
            r"(?: held by [^.]{1,100})?\.",
            classification, re.I,
        ) and re.fullmatch(
            r"The zone of mineralisation grading in excess of [\d.]+% HM is hosted in "
            r"a single tabular horizon within the [A-Za-z][A-Za-z -]{1,70} Sand "
            r"\([A-Z]{2,6}\) geological unit\.",
            host, re.I,
        )
    )


_REPORTED_CLAY_RELATIONS = (
    r"(?:To date, )?drill results at [A-Za-z][\w -]{0,65} (?:have defined|are defining) "
    r"a (?:~?\d+(?:\.\d+)?\s*km wide )?zone of near[- ]surface clay[- ]hosted REE"
    r"(?: up to \d+(?:\.\d+)?\s*m thick)?(?:, but remaining open to the [\w , -]{1,80})?\.",
    r"The mineralisation is hosted in (?:weathered residual )?saprolitic clays? derived from [^.]+\.",
    r"(?:This )?proof[- ]of[- ]concept drilling (?:effectively )?demonstrated that substantial concentrations of "
    r"REEs? are hosted in the (?:deeper )?clay trap zones within the weathering profile [^.]+\.",
    r"The [A-Za-z][\w -]{0,49} Prospect is characterised by a [^.]{1,160} Total Rare Earth Oxide \(TREO\) "
    r"hosted within the clay weathering profile, extending over a [\d.]+ km by [\d,]+ metre area\.",
    r"[^.;]{1,350}\bassay results have been received[^.;]{1,220}"
    r"\bconfirm the presence of clay-hosted rare earth elements \(REE\) mineralisation\.",
    r"[A-Za-z][\w -]{1,60} drillhole assays confirm significant clay[- ]hosted REE",
    r"[A-Za-z][\w -]{1,45}[’']s maiden RC drilling program at [A-Za-z][\w -]{1,65} has confirmed "
    r"REE mineralisation hosted within clay saprolite(?:/granitoid and adjacent weathered zones)?\.",
    r"(?:[•] )?Shallow, broad, high-grade intersections in saprolitic clays now identified over a "
    r"significant area \([\d,]+ ?km[2²]\) at the [A-Za-z][\w -]{1,70} REE Project",
)
_REPORTED_CARBONATITE_RELATION = re.compile(
    r"Drilling at [A-Za-z][\w -]{1,70} has defined multiple carbonatite complexes hosting niobium[- ]dominant "
    r"mineralisation with strong rare earth element \(REE\) anomalism\. The "
    r"(?P<month>(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4}) "
    r"(?:Measured|Indicated|Inferred) Mineral Resource Estimate confirmed a significant REE endowment alongside "
    r"high-grade niobium, reported as Total Rare Earth Oxides \(TREO\)\.", re.I,
)
_REPORTED_JORC_SAND = re.compile(
    r"(?:• )?(?:[A-Z]{2,6} style, )?fine-grained heavy mineral sands? deposit within [A-Za-z][A-Za-z -]{1,80}\.",
    re.I,
)


def reported_geological_host(quote, *, jorc_commentary=False):
    """Read a geological relation without inferring an adsorption mechanism."""
    carbonatite = None if jorc_commentary else _REPORTED_CARBONATITE_RELATION.fullmatch(quote)
    # A validated calendar month in a resource title is not a modal verb.
    wording = quote
    if carbonatite:
        start, end = carbonatite.span("month")
        wording = quote[:start] + quote[end:]
    if _NON_ASSERTION.search(wording) or _TENTATIVE.search(wording):
        return None
    if jorc_commentary:
        return "HEAVY_MINERAL_SANDS" if _REPORTED_JORC_SAND.fullmatch(quote) else None
    if any(re.fullmatch(pattern, quote, re.I) for pattern in _REPORTED_CLAY_RELATIONS):
        return "iac"
    if carbonatite:
        return "CARBONATITE_HOSTED_REO"
    return None


def _interpreted_anchors(binding, edition, document):
    key = edition["source_key"]
    roles = {
        "statement": "DEPOSIT_METHOD_CLASSIFICATION_QUOTE", "scope": "DEPOSIT_METHOD_PROJECT_SCOPE",
        "synonym": "DEPOSIT_METHOD_INTERPRETED_SYNONYM",
    }
    try:
        return [_anchor(document, key, binding[name], role) for name, role in roles.items()]
    except DocumentError as error:
        fallback = binding.get("region_fallback")
        if not fallback or str(error) not in {
            "REVIEW_QUOTE_NOT_UNIQUE_ON_PAGE", "REVIEW_QUOTE_CONTEXT_NOT_UNIQUE_ON_PAGE",
        }:
            raise
        region = NativeRegion(page=binding["page"], **fallback)
        return [region.anchor(document, key, binding[name]["quote"], role) for name, role in roles.items()]


def read_interpreted_deposit(binding, edition, document):
    statement, scope, synonym = anchors = _interpreted_anchors(binding, edition, document)
    code = binding["interpreted_code"]
    if not (_within(statement, scope) and _within(statement, synonym)
            and _interpretation_matches(statement.quote, synonym.quote, code)):
        raise NativeClaimDeclined("EVIDENCE_INSUFFICIENT", "NO_ASSERTED_SCOPED_DEPOSIT_INTERPRETATION", anchors)
    key = edition["source_key"]
    if "competent_person" in binding and "issuer" in binding:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "AMBIGUOUS_INTERPRETATION_AUTHORITY")
    authority = (_anchor(document, key, binding["competent_person"], "DEPOSIT_METHOD_COMPETENT_PERSON")
                 if "competent_person" in binding else _anchor(document, key, binding["issuer"], "DEPOSIT_METHOD_ISSUER"))
    published = _anchor(document, key, binding["publication"], "DEPOSIT_METHOD_PUBLICATION_DATE")
    token = binding["publication"]["date_token"]
    if token not in published.quote or not _interpreted_authority(authority, published, scope):
        raise DocumentError("EVIDENCE_INSUFFICIENT", "INTERPRETATION_ISSUER_DATE_OR_AUTHORITY_UNBOUND")
    return BatchClaim(code, INTERPRETED_ROLE, scope.quote, "NAMED_PROJECT_DEPOSIT", reported_calendar_date(token),
                      None, None, (*anchors, authority, published))


def _interpreted_authority(authority, published, scope):
    if not authority or not published or authority.source_sha != published.source_sha:
        return False
    if authority.role == "DEPOSIT_METHOD_COMPETENT_PERSON":
        return bool(scope.quote.casefold() in authority.quote.casefold() and _COMPETENT_DECLARATION.search(authority.quote)
                    and _COMPETENT_CREDENTIAL.search(authority.quote))
    return bool(published.page <= authority.page <= published.page + 1 and _ISSUER_AUTHORITY.search(authority.quote)
                and _EXCHANGE_NOTICE.search(published.quote))


def interpreted_deposit_matches(assertion, anchors):
    roles = {anchor.role: anchor for anchor in anchors}
    statement, scope, synonym, issuer, publication = (roles.get(role) for role in (
        "DEPOSIT_METHOD_CLASSIFICATION_QUOTE", "DEPOSIT_METHOD_PROJECT_SCOPE",
        "DEPOSIT_METHOD_INTERPRETED_SYNONYM", "DEPOSIT_METHOD_ISSUER", "DEPOSIT_METHOD_PUBLICATION_DATE",
    ))
    return bool(statement and scope and synonym and scope.quote == assertion.scope
                and statement.quote == assertion.source_term and _within(statement, scope)
                and _within(statement, synonym)
                and _interpreted_authority(issuer or roles.get("DEPOSIT_METHOD_COMPETENT_PERSON"), publication, scope)
                and _interpretation_matches(statement.quote, synonym.quote, assertion.controlled_term))


def _v3_role(binding, claim, match):
    if binding.get("review_reason") or _TENTATIVE.search(claim):
        return None
    explicit = binding.get("explicit_type")
    if explicit in _DIRECT_TYPES and _DIRECT_TYPES[explicit].search(claim):
        return explicit, "CONFIRMED_DEPOSIT_TYPE"
    if match and not match["potential_decision_required"]:
        if match["code"] == "iac" and _CONFIRMED_CLAY.search(claim):
            return "iac", CLAY_ROLE
        if match["code"] in {"hard", "placer"} and explicit == match["code"]:
            return match["code"], "CONFIRMED_DEPOSIT_TYPE"
    return None


def read_deposit_claim(binding, edition, document):
    key = edition["source_key"]
    statement = _anchor(document, key, binding["statement"], "DEPOSIT_METHOD_CLASSIFICATION_QUOTE")
    anchors = [statement]
    if binding.get("scope"):
        scope = _anchor(document, key, binding["scope"], "DEPOSIT_METHOD_PROJECT_SCOPE")
        anchors.append(scope)
    if binding.get("legacy_term"):
        term = _anchor(document, key, binding["legacy_term"], "DEPOSIT_METHOD_LEGACY_WORDING")
        anchors.append(term)
        match = legacy_deposit_match(term.quote, binding["project_id"], binding["legacy_rules"]) if (
            _within(statement, term)
        ) else None
    else:
        match = None
    for context in binding.get("context", ()):
        anchors.append(_anchor(document, key, context, "DEPOSIT_METHOD_ORIGINAL_CONTEXT"))
    role = _v3_role(binding, statement.quote, match)
    if role is None or not binding.get("scope"):
        reason = binding.get("review_reason", "ORIGINAL_WORDING_DOES_NOT_ASSERT_APPROVED_DEPOSIT_TYPE")
        raise NativeClaimDeclined("CANDIDATE", reason, anchors)
    if not _within(statement, scope):
        raise NativeClaimDeclined("EVIDENCE_INSUFFICIENT", "DEPOSIT_SCOPE_NOT_IN_TYPE_QUOTE", anchors)
    published = _anchor(document, key, binding["publication"], "DEPOSIT_METHOD_PUBLICATION_DATE")
    token = binding["publication"]["date_token"]
    if token not in published.quote:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PUBLICATION_DATE_NOT_BOUND_TO_QUOTE")
    term, native_role = role
    return BatchClaim(term, native_role, scope.quote, "NAMED_PROJECT_DEPOSIT", reported_calendar_date(token),
                      None, None, (*anchors, published))


def deposit_claim_matches(assertion, anchors):
    """Validate the purpose-specific anchor chain of a projected D6 attribute."""
    roles = {anchor.role: anchor for anchor in anchors}
    statement = roles.get("DEPOSIT_METHOD_CLASSIFICATION_QUOTE")
    scope = roles.get("DEPOSIT_METHOD_PROJECT_SCOPE")
    publication = roles.get("DEPOSIT_METHOD_PUBLICATION_DATE")
    if (assertion.attribute_kind != "DEPOSIT_TYPE" or not (statement and scope and publication)
            or scope.quote != assertion.scope or not _within(statement, scope)
            or statement.quote != assertion.source_term or _TENTATIVE.search(statement.quote)):
        return False
    if assertion.controlled_term in _DIRECT_TYPES:
        return assertion.role == "CONFIRMED_DEPOSIT_TYPE" and bool(
            _DIRECT_TYPES[assertion.controlled_term].search(statement.quote)
        )
    term = roles.get("DEPOSIT_METHOD_LEGACY_WORDING")
    linked = _within(statement, term)
    if assertion.controlled_term == "iac":
        return linked and assertion.role == CLAY_ROLE and bool(_CONFIRMED_CLAY.search(statement.quote))
    return linked and assertion.role == "CONFIRMED_DEPOSIT_TYPE"


def deposit_description_reviews(census_receipt, editions):
    """Project assessed geological context only into the review pane."""
    receipt = census_receipt.get("attribute_assessments") or {}
    if receipt.get("deposit_classification_policy_sha256") != POLICY_SHA:
        return ()
    records = []
    for row in receipt["cases"]:
        role = row.get("description_role")
        if role not in {SPECULATIVE_ROLE, DESCRIPTION_ROLE}:
            continue
        edition = editions.get(row["capture_sha256"])
        anchor = row["review_evidence"][0]
        if (not edition or row["selection"] is not None or row["formal_deposit_type"] is not False
                or row["project_id"] not in edition["project_ids"]
                or edition["sha256"] != row["source_sha256"] or anchor["source_sha"] != edition["sha256"]
                or anchor["source_key"] != edition["source_key"] or anchor["role"] != "DEPOSIT_METHOD_CLASSIFICATION_QUOTE"
                or edition["temporal_decision"]["status"] != "ELIGIBLE"
                or row["review_temporal_decision_id"] != edition["temporal_decision"]["decision_id"]):
            raise ContractViolation("Deposit description does not match its eligible source evidence")
        temporal = edition["temporal_decision"]
        records.append({
            "project_id": row["project_id"], "data_role": role, "state": "CANDIDATE",
            "label": "原報礦床探勘模型" if role == SPECULATIVE_ROLE else "原報礦床地質敘述",
            "reason": row["reason"], "source_sha256": edition["sha256"],
            "source_capture_sha256": edition["receipt_sha256"], "source_url": edition["url"],
            "publication_date": edition.get("publication_date") or "",
            "locator": anchor["locator"], "quote": anchor["quote"],
            "scope": row.get("review_scope") or "原件報告中的地質敘述",
            "context": {"display_rule": POLICY_VERSION, "policy_sha256": POLICY_SHA,
                        "first_proven_public_date": temporal["earliest_proven_public_date"],
                        "temporal_decision_id": temporal["decision_id"]},
        })
    return tuple(records)


def registered_deposit_description(quote):
    """Identify an unambiguous existing deposit code in an affirmative description."""
    if _TENTATIVE.search(quote) or _NON_ASSERTION.search(quote):
        return None
    explicit = [code for code, pattern in _DIRECT_TYPES.items() if pattern.search(quote)]
    if len(explicit) == 1:
        return explicit[0], APPROVED_LABELS[explicit[0]]
    # A drill result may have a superscript citation flattened into the
    # mineralisation token. Preserve the raw quote and require a direct host
    # assertion, not a planned test, survey target or inferred mechanism.
    if re.search(
            r"\bdrilling (?:has )?(?:highlighted|intersected|identified|confirmed) "
            r"(?:(?:broad |shallow |multiple )?zones? of )?(?:shallow,? )?(?:flat[- ]l(?:ay|y)ing )?"
            r"clay[- ]hosted (?:REE|rare earths?) minerali[sz]ation(?:\d{1,2})?(?=\s|[.,;]|$)",
            quote, re.I) and not re.search(
                r"\b(?:if|target\w*|regionally|adjacent|nearby|other|elsewhere|conceptual|analogue)\b", quote, re.I):
        return "iac", APPROVED_LABELS["iac"]
    synonyms = {
        "placer": r"(?:alluvial|placer)(?: heavy mineral| REE)? deposits?",
        "iac": r"(?:ionic clays?|(?:regolith[- ]hosted clay|clay[- ]hosted) (?:rare earths?|REE)(?: element)? (?:deposits?|mineralisation|resources?))",
        "HEAVY_MINERAL_SANDS": r"heavy mineral sands? (?:deposits?|mineralisation|resources?)",
        "CARBONATITE_HOSTED_REO": r"carbonatite[- ]hosted (?:rare earths?|REE) (?:deposits?|mineralisation)",
    }
    styles = [k for k,v in synonyms.items() if re.search(r"\b"+v+r"\b",quote,re.I)]
    if len(styles)==1 and re.search(r"\b(?:occurs?|identified|hosts?|comprises?|expanding|contains?|confirmed|discovered|defines?|is an?)\b",quote,re.I) and not re.search(r"\b(?:target\w*|Chinese|geoscience|experience|uranium|explor\w* for|potential|seeking|search|regional|prospectivity)\b",quote,re.I):
        return styles[0], APPROVED_LABELS[styles[0]]
    if not (_INTERPRETATION.search(quote) or _ASSERTED_HOST_STYLE.search(quote) or _CONFIRMED_CLAY.search(quote)):
        return None
    order = ("IONIC_ADSORPTION_CLAY_HOSTED_REE", "CARBONATITE_HOSTED_REO", "HEAVY_MINERAL_SANDS", "iac", "hard", "placer")
    matched = [code for code in order if re.search(_STYLE_WORDING[code], quote, re.I)]
    if len(matched) == 1 or matched == ["IONIC_ADSORPTION_CLAY_HOSTED_REE", "iac"]:
        return matched[0], APPROVED_LABELS[matched[0]]
    return None
