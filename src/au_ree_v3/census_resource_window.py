"""Review dated Census source windows without attributing neighboring estimates."""

from datetime import date
import re

from .development import bind_native_quote
from .documents import DocumentError
from .issuer_publication import current_window_start
from .issuer_status import index_scope_aliases

RESOURCE_SIGNAL = re.compile(r"\bmineral\s+resources?\b|\bresource\s+estimat\w*\b|\bMRE\b", re.I)
_NON_ESTIMATE_RESOURCE = re.compile(
    r"\b(?:"
    r"(?:for )?reporting of exploration results,\s*(?:exploration targets,\s*)?mineral resources? and ore reserves"
    r"|(?:exploration results,\s*|results,\s*)?mineral resources? and ore reserves[’”'\x22]\s*\(?(?:the\s+)?(?:2012\s+)?JORC"
    r"|of exploration results,\s*exploration targets,\s*mineral resources and ore reserves"
    r"|exploration for and evaluation of mineral resources"
    r"|amortised in proportion to the depletion of the mineral resources"
    r"|acquisition,\s*identification and delineation of quality mineral resource projects"
    r"|mineral resources? bulletin\s+\d+|mineral resource industry"
    r"|reserve and resource estimates are expressions of judgement"
    r"|exploration results,\s*exploration targets,?\s+and mineral resources?\s+is based on information compiled by"
    r"|mineral resources pte ltd"
    r"|information to inform a maiden mineral resource estimation"
    r"|upon reporting to the ASX a mineral resource in accordance with the JORC"
    r"|subject to (?P<option_issuer>[A-Z]{2,6}) shareholder approval and (?P=option_issuer) releasing to the ASX "
    r"a JORC compliant mineral resource estimation\s*\(MRE\) of [\d,.]+ million tonnes"
    r"|targeting a maiden JORC mineral resource"
    r"|required to support the estimation of a maiden mineral resource under the JORC Code"
    r"|any mineral resource estimate that may follow"
    r"|no mineral resource has yet been estimated at [\w -]{2,60}, and there is no certainty that the drilling "
    r"program will result in the estimation of a mineral resource"
    r"|this data set cannot be used for (?:an? )?MRE"
    r"|progressed maiden mineral resource estimate\s*\([“\x22]?mre[”\x22]?\)"
    r" and phase \d+ metallurgical optimi[sz]ation work on [\w’' -]{2,90},"
    r" with the maiden mre expected to be completed in the coming weeks"
    r")\b", re.I,
)
_SECTION_SCOPE = re.compile(
    r"^Mineral Resources Statement The following information is provided in accordance with Listing Rule 5\.21\. "
    r"Summary Estimate of Mineral Resources for (?P<subject>[\w -]{2,80}?) Project as at \d{1,2} [A-Za-z]+ \d{4}\.",
    re.I,
)
_ADJACENT_RESOURCE = re.compile(
    r"^The [\w -]{2,80} Project is adjacent to and shares a [\w ]{2,50} with "
    r"[^()]{2,55}\(ASX:\s*(?P<code>[A-Z0-9]{2,6})\) (?P<subject>[^();.]{2,140}) "
    r"\(Mineral Resource estimate [^()]{1,85}\)\.$", re.I,
)
_ADJACENT_CITATION = re.compile(
    r"^\d{1,2}\s+(?P<code>[A-Z0-9]{2,6}) ASX announcement dated \d{1,2} [A-Za-z]+ \d{4}: "
    r"(?P<subject>[^();.]{2,100}) MRE\.$", re.I,
)
_PROFILE_SCHEMA = "census-resource-scope-sections-v1"
_JORC_FORM_HEADING = re.compile(r"^\s*Criteria\s{2,}(?P<explanation>JORC Code explanation)\s{2,}(?P<commentary>Commentary)\s*$")
_JORC_FORM_QUESTION = re.compile(
    r"\b(?:logged to a level of detail to support appropriate Mineral Resource estimation, mining studies and metallurgical studies"
    r"|hole surveys\), trenches, mine workings and other locations used in Mineral Resource estimation"
    r"|Whether the data spacing and distribution is sufficient to establish the degree of geological and grade continuity "
    r"appropriate for the Mineral Resource and Ore Reserve estimation procedure\(s\) and classifications applied)\.",
    re.I,
)


def _study_scope_proof(document, source_key, project, record):
    """Confirm a dated study's named asset and its separation in the issuer's portfolio."""
    subject = record["subject_scope"]
    cover, owner, portfolio = (record[key] for key in ("cover", "ownership", "portfolio"))
    title_words = " ".join(subject.split()[:-1])
    cover_pattern = rf"(?:The )?{re.escape(title_words)}(?: [\w -]{{2,45}})? Project"
    owner_phrase = re.escape(f"{subject} ({record['tenement']})")
    if (not subject.endswith(" Project") or not re.fullmatch(cover_pattern, cover["quote"], re.I)
            or not re.search(rf"\b(?:\d{{1,3}}%-owned|owned)\s+{owner_phrase}", owner["quote"], re.I)
            or _has_project_name(owner["quote"], project)
            or portfolio["subject_quote"].casefold() != title_words.casefold()
            or not _has_project_name(portfolio["target_quote"], project)):
        return None
    if not re.fullmatch(r"M\d{1,4}/\d{1,8}", record["tenement"]):
        return None
    anchors = {
        "study_title": (1, cover["quote"]), "study_type": (1, "Scoping Study Results"),
        "study_ownership": (owner["physical_page"], owner["quote"]),
        "issuer_listing": (portfolio["physical_page"], f"ASX Code {project.listing_code}"),
        "portfolio_subject": (portfolio["physical_page"], portfolio["subject_quote"]),
        "portfolio_target": (portfolio["physical_page"], portfolio["target_quote"]),
    }
    try:
        return {key: bind_native_quote(document, source_key, page, quote, key).to_dict()
                for key, (page, quote) in anchors.items()}
    except DocumentError:
        return None


def _study_attribution(document, source_key, project, record):
    """Replay only pages bearing the exact study heading and no target scope reference."""
    if not (study := _study_scope_proof(document, source_key, project, record)):
        return {}
    heading = record["subject_scope"].upper()
    sections = {}
    for page in record["physical_pages"]:
        if not 1 <= page <= len(document.pages):
            continue
        raw = document.locate(page).text
        lines = [" ".join(line.split()) for line in raw.splitlines() if line.strip()]
        if heading not in lines[:8] or _has_project_name(raw, project):
            continue
        flat = " ".join(raw.split())
        hits = tuple(RESOURCE_SIGNAL.finditer(flat))
        if not hits:
            continue
        try:
            title = bind_native_quote(document, source_key, page, heading, "STUDY_PAGE_HEADING")
        except DocumentError:
            continue
        first, last = hits[0], hits[-1]
        start, end = first.start(), last.end()
        sections[page] = [{
            "subject_scope": record["subject_scope"], "subject_tenement": record["tenement"],
            "kind": "NAMED_STUDY_PAGE", "locator": title.locator, "display_quote": title.quote,
            "quote": flat[start:end], "start": start, "end": end, "study_scope_evidence": study,
        }]
    return sections


def _has_project_name(text, project):
    normalized = " " + re.sub(r"[\W_]+", " ", text.casefold()).strip() + " "
    names = (re.sub(r"[\W_]+", " ", name.casefold()).strip() for name in index_scope_aliases(project))
    return any(f" {name} " in normalized for name in names if len(name) >= 4)


def _scope_reference(quote, target, other, kind):
    if target.project_id == other.project_id or _has_project_name(quote, target):
        return False
    if kind == "RESOURCE_SECTION":
        return _named_resource_section(quote, other)
    grammar = {"ADJACENT_RESOURCE": _ADJACENT_RESOURCE, "ADJACENT_CITATION": _ADJACENT_CITATION}.get(kind)
    match = grammar.fullmatch(quote) if grammar else None
    return bool(match and match["code"] == other.listing_code and _has_project_name(match["subject"], other))


def _named_resource_section(quote, other):
    """Require a single titled estimate and its attached Competent Person statement."""
    heading = _SECTION_SCOPE.match(quote)
    if not heading or not _has_project_name(heading["subject"], other):
        return False
    contents = quote[heading.end():].casefold()
    if "mineral resources statement" in contents or "summary estimate of mineral resources for" in contents:
        return False
    return contents.count("competent person statement") == 1 and contents.endswith(
        "continue to apply and have not materially changed."
    )


def _other_project_quotes(edition, survey, pid, scope_profile, registry):
    if scope_profile is None:
        return {}
    if scope_profile["schema"] != _PROFILE_SCHEMA:
        raise ValueError("Unexpected Census resource scope section schema")
    sha = edition["sha256"]
    records = [record for record in scope_profile["records"]
               if (record["project_id"], record["source_sha256"]) == (pid, sha)]
    studies = [record for record in scope_profile.get("study_scope_records", ())
               if (record["project_id"], record["source_sha256"]) == (pid, sha)]
    if not (records or studies) or pid not in edition["project_ids"] or not (document := survey.document(sha)):
        return {}
    if document.source_sha256 != sha:
        return {}
    source_key = edition["source_key"]
    by_page = _study_attribution(document, source_key, registry[pid], studies[0]) if len(studies) == 1 else {}
    for record in records:
        page, quote, kind = (record[k] for k in ("physical_page", "quote", "kind"))
        other = registry.get(record["subject_project_id"])
        if other is None or not _scope_reference(quote, registry[pid], other, kind):
            continue
        try:
            anchor = bind_native_quote(document, source_key, page, quote, kind)
        except DocumentError:
            continue
        by_page.setdefault(page, []).append({
            "subject_project_id": other.project_id, "kind": kind, "quote": anchor.quote,
            "locator": anchor.locator, "start": anchor.text_span["start"], "end": anchor.text_span["end"],
        })
    return by_page


def audit_mre_window(editions, publications, survey, pid, cutoff, *, registry=None, scope_profile=None):
    """Audit the dated PDF window and keep every excluded raster or undated edition explicit."""
    since = current_window_start(date.fromisoformat(cutoff), months=36).isoformat()
    result = {"since": since, "cutoff": cutoff, "reviewed": [], "excluded": [], "resource_mentions": []}
    pdfs = {e["sha256"]: e for e in editions if e["kind"] == "pdf"}
    report_dates = {sha: publications.get((pid, sha)) for sha in pdfs}
    in_window = {sha for sha, day in report_dates.items() if day and since <= day <= cutoff}
    incomplete = False
    for sha in sorted(pdfs):
        if sha not in in_window:
            result["excluded"].append({"source_sha256": sha, "reason": "PUBLICATION_DATE_UNBOUND" if not report_dates[sha] else None,
                                       "outside_window": bool(report_dates[sha])})
            continue
        pages = survey.pages(sha)
        if not pages:
            incomplete = True
            result["excluded"].append({"source_sha256": sha, "reason": "SOURCE_NOT_ACQUIRED"})
            continue
        attribution = _other_project_quotes(pdfs[sha], survey, pid, scope_profile, registry)
        matches, non_estimates = resource_window_mentions(pages, attribution=attribution)
        if matches:
            result["resource_mentions"].append({"source_sha256": sha, "pages": matches})
        if non_estimates:
            result.setdefault("non_estimate_mentions", []).append({"source_sha256": sha, "page_quotes": non_estimates})
        if attribution:
            result.setdefault("other_project_mentions", []).append({
                "source_sha256": sha, "url": pdfs[sha].get("final_url") or pdfs[sha]["url"],
                "pages": [{"physical_page": page, "bindings": bindings} for page, bindings in sorted(attribution.items())],
            })
        readable = list(survey.readable_pages(sha))
        excluded = sorted(set(range(1, len(pages) + 1)) - set(readable))
        if readable:
            result["reviewed"].append({"source_sha256": sha, "pages": readable, "excluded_pages": excluded})
        else:
            result["excluded"].append({"source_sha256": sha, "reason": "SOURCE_TEXT_UNREADABLE",
                                       "pages": excluded})
    result["no_mre_in_reviewed_sources"] = bool(result["reviewed"]) and not incomplete and not result["resource_mentions"]
    return result


def _jorc_explanation_evidence(body):
    """Read prescriptive JORC text in its printed column and map each word back to the page."""
    lines = [line for line in body.splitlines() if line.strip()]
    headings = [(n, match) for n, line in enumerate(lines[:8]) if (match := _JORC_FORM_HEADING.fullmatch(line))]
    if len(headings) != 1:
        return ()
    heading, columns = headings[0]
    left, right = columns.start("explanation"), columns.start("commentary")
    fragments, coordinates = [], []
    page_offset = lane_offset = 0
    for number, line in enumerate(lines):
        for word in re.finditer(r"\S+", line):
            size = len(word[0])
            if number > heading and left <= word.start() < word.end() <= right:
                fragments.append(word[0])
                coordinates.append((lane_offset, lane_offset + size, page_offset, page_offset + size))
                lane_offset += size + 1
            page_offset += size + 1
    lane = " ".join(fragments)
    return tuple((match[0], tuple((page_start, page_end) for lane_start, lane_end, page_start, page_end in coordinates
                                 if match.start() <= lane_start < lane_end <= match.end()))
                 for match in _JORC_FORM_QUESTION.finditer(lane))


def _is_reviewable_signal(signal, ignored, explanation):
    if any(start <= signal.start() and signal.end() <= end for start, end in ignored):
        return False
    words = [(signal.start() + word.start(), signal.start() + word.end())
             for word in re.finditer(r"\S+", signal[0])]
    return not any(all(any(left <= start and end <= right for left, right in spans) for start, end in words)
                   for _, spans in explanation)


def resource_window_mentions(pages, *, attribution=None):
    """Retain substantive signals and separately audit exact non-estimate phrases."""
    possible, excluded = [], []
    for number, body in enumerate(pages, 1):
        flat = " ".join(body.split())
        if not RESOURCE_SIGNAL.search(flat):
            continue
        non_estimates = tuple(_NON_ESTIMATE_RESOURCE.finditer(flat))
        explanation = _jorc_explanation_evidence(body)
        quotes = list(dict.fromkeys([*(match[0] for match in non_estimates), *(quote for quote, _ in explanation)]))
        if quotes:
            proof = {"physical_page": number, "quotes": quotes}
            if explanation:
                proof["jorc_explanation"] = [{"quote": quote, "native_word_spans": [list(span) for span in spans]}
                                             for quote, spans in explanation]
            excluded.append(proof)
        ignored = [m.span() for m in non_estimates]
        for proof in (attribution or {}).get(number, ()):
            start, end = proof["start"], proof["end"]
            if flat[start:end] == proof["quote"]:
                ignored.append((start, end))
        if any(_is_reviewable_signal(m, ignored, explanation) for m in RESOURCE_SIGNAL.finditer(flat)):
            possible.append(number)
    return possible, excluded
