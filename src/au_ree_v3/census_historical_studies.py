"""Verify dates and asset scopes from published study notices."""

import json
import re
import unicodedata

from .census_public_disclosures import exact_public_response, public_intake_rows
from .contracts import ContractViolation
from .contracts.temporal import TemporalEvidence, evaluate_temporal
from .development import (
    DATED_STUDY_POLICY_V2, STUDY_STAGES, bind_native_quote, dated_study_policy_definition,
    publication_calendar_date, study_results_released,
)
from .documents import DocumentError
from .forecast import review_bound_production_scenario
from .issuer_publication import PUBLICATION_SCHEMA, archive_index_url, parse_archive_index, verify_publisher_edition
from .issuer_status import index_scope_aliases
from .project_attributes import validate_attribute_cell
from .project_scope_evidence import verify_registered_scope
from .public_source_intake import RECEIPT_SCHEMA
from .resource_statement_text import original_resource_quote
from .table_geometry import join_positioned_text, open_table_geometry, word_center_within

_STAGE_NAMES = {"Scoping": "Scoping Study", "PFS": "Pre-Feasibility Study", "DFS": "Definitive Feasibility Study"}
_STUDY_ROLES = {"COMPLETED", "STUDY_RESULTS_RELEASED"}
_LINKED_STUDY_SECTIONS = "census-linked-study-sections-v1"
_DATE_ORDINAL = re.compile(r"(?<=\d)(?:st|nd|rd|th)(?= )", re.I)
_REPORTED_BFS_RESULTS = re.compile(
    r"^Financial outcomes of the (?P<scope>.+?) Project[’']s Optimi[sz]ed Bankable Feasibility Study "
    r"are as below [–—-] as reported to the ASX on (?P<day>\d{1,2} [A-Za-z]+ \d{4})\.$", re.I,
)
_FINANCIAL_RESULT = re.compile(r"^Internal rate of return \d+(?:\.\d+)?%$", re.I)
_FILED_DFS = re.compile(r"\bis pleased to provide an updated Definitive Feasibility Study \(DFS\) for Stage \d+ of\b", re.I)
_DFS_ATTACHMENT = re.compile(r"^The Executive Summary of the DFS is attached to this announcement\b", re.I)
_SCOPING_UPDATE = re.compile(r"\breports the outcomes of an updated Scoping Study for its \d+%-owned\b", re.I)
_REPORT_RESOURCE = re.compile(r"\bbased on the Mineral Resource Estimate announced on (\d{1,2} [A-Za-z]+ \d{4})\b", re.I)
_STUDY_FORM = {
    "Scoping": r"scoping study",
    "PFS": r"(?:pre[- ]?feasibility study(?: \(PFS\))?|PFS)",
    "DFS": r"(?:definitive feasibility study(?: \(DFS\))?|DFS)",
}
_DATED_RELEASE_CLAIM = (
    r"^(?:{issuer}|the company) released (?:an?|the) (?:updated |revised )?{study} for (?:the )?{scope}"
    r"(?: \([^)]{{1,80}}\))? on (?P<date>\d{{1,2}} [A-Za-z]+ \d{{4}})\.$"
)
_RESULTS_NOTICE = (
    r"(?:is pleased to release details of the|provides (?:additional )?details in relation to the"
    r" (?:key )?assumptions and outcomes of the) {scope} {study}\b"
)
_STUDY_OUTCOME = re.compile(
    r"\b(?:NPV\w*(?:[.\d]*)?\b[^.!?]{0,150}\bIRR\b|"
    r"outcomes have confirmed the economic viability)\b", re.I,
)
_NARROW_STUDY_ID = re.compile(r"\b[A-Z]{2,10}\d{1,5}$")
_ARCHIVED_FEASIBILITY = "census-archived-feasibility-results-v1"
_MINE_PROPOSAL = r"\b(?:mine|mining)\b[^.!?]{{0,125}}\bat {asset}(?!\w)"
_STUDY_LOCATOR_POLICY = dated_study_policy_definition(DATED_STUDY_POLICY_V2)
_STUDY_LOCATION = re.compile(
    r"\b(?:bankable feasibility stud(?:y|ies)|feasibility stud(?:y|ies)|BFS|"
    + "|".join(_STUDY_LOCATOR_POLICY["stage_patterns"].values()) + r")\b", re.I,
)
_STUDY_LOCATION_CUE = re.compile(
    r"\b(?:publish\w*|releas\w*|complet\w*|result\w*|delivers?|confirm\w*|NPV|IRR|outcomes?)\b", re.I,
)


def original_study_locations(document):
    """Locate native study mentions for review, including past and prospective roles."""
    for page, text in enumerate(document.pages, 1):
        lines = [" ".join(line.split()) for line in text.splitlines()]
        for index, line in enumerate(lines):
            if not _STUDY_LOCATION.search(unicodedata.normalize("NFKC", line)):
                continue
            window = " ".join(part for part in lines[max(0, index - 1):index + 3] if part)
            normalized = unicodedata.normalize("NFKC", window)
            if not _STUDY_LOCATION_CUE.search(normalized):
                continue
            yield {
                "page": page, "line": index + 1, "quote": line, "context": window,
                "recognized_stage_roles": [
                    stage for stage in sorted(STUDY_STAGES)
                    if study_results_released(stage, normalized, policy=DATED_STUDY_POLICY_V2)
                ],
            }


def _official_capture_proof(pin, store, timezone):
    key, url, sha = (pin[field] for field in ("intake_sha256", "url", "source_sha256"))
    intake = json.loads(store.read(key))
    if intake["schema"] != RECEIPT_SCHEMA:
        raise ValueError("Historical study source is not a pinned intake receipt")
    response = exact_public_response(store, intake["entries"], url, "application/pdf")
    if response["sha256"] != sha:
        raise ValueError("Historical study source differs from the pinned public PDF")
    edition = {"sha256": sha, "receipt_sha256": key, "url": url, "final_url": url}
    record = {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH", "source_sha256": sha, "capture_sha256": key}
    proof = verify_publisher_edition(record, receipt={"requested_url": url, "final_url": url},
                                    edition=edition, timezone=timezone, reference_sha=key)
    return response, proof


def _official_capture(pin, store, timezone, cutoff):
    response, proof = _official_capture_proof(pin, store, timezone)
    return evaluate_temporal(source_sha256=pin["source_sha256"], cutoff=cutoff, observation_role="DOCUMENT",
                             publication_date=proof.public_on, acquired_at=response["at"], evidence=(proof,))


def study_region(reader, page, pin):
    """Verify the exact native words of a bounded study disclosure."""
    area = tuple(pin["bbox"])
    lines = reader.word_lines(page)
    selected = [word for line in lines for word in line if word_center_within(word, area)]
    if not selected:
        raise ValueError("Historical study region contains no native words")
    quote = " ".join(join_positioned_text(selected).text.split())
    if quote != pin["quote"]:
        raise ValueError("Historical study region does not match the native words")
    locator = f"PDF page {page}, bounding box " + ", ".join(str(x) for x in area)
    return {"page": page, "quote": quote, "locator": locator, "bbox": area}


def _named_release(stage, scope, title, claim):
    study = _STAGE_NAMES[stage]
    findings = r"(?:confirms|demonstrates|establishes)"
    heading = rf"{study}\s+{findings}\b[^.?!]{{1,90}}\bfor\s+{re.escape(scope)}"
    release = (rf"[^.?!]{{1,90}}\bis pleased to announce that the {study} undertaken by\s+"
               rf"[^.?!]{{1,90}}\s+{findings}\b[^.?!]{{1,100}}\bof the {re.escape(scope)}\.")
    return bool(re.fullmatch(heading, title, re.I) and re.match(release, claim, re.I))


def _renaming(project, document, edition, pin):
    entry = pin["scope_witness"]
    current, former = entry["original_project_name"], entry["name"]
    registered = re.sub(r"\s+Project$", "", project.name, flags=re.I).casefold()
    grammar = rf"{re.escape(current)} \(formerly {re.escape(former)}\) (?:deposit|project)"
    if current.casefold() not in {registered, registered + "s"} or not re.fullmatch(grammar, entry["quote"], re.I):
        raise ValueError("Renaming does not identify the registered asset")
    return verify_registered_scope(document, edition, project, entry, "aliases")


def _read_study(case, edition, project, survey, timezone, cutoff):
    pid = project.project_id
    notice, alias = case["notice"], case["alias"]
    if (edition["project_ids"] != [pid] or edition["sha256"] != notice["source_sha256"]
            or edition["receipt_sha256"] != notice["frozen_receipt_sha256"]
            or edition["final_url"] != notice["url"]):
        return None
    current = _official_capture(notice, survey.cas, timezone, cutoff)
    later = _official_capture(alias, survey.cas, timezone, cutoff)
    if (current.status != "ELIGIBLE" or later.status != "ELIGIBLE" or later.publication_date < current.publication_date):
        return None
    data = survey.cas.read(edition["sha256"])
    old_doc = survey.cache.pdf(data, edition["sha256"])
    new_doc = survey.cache.pdf(survey.cas.read(alias["source_sha256"]), alias["source_sha256"])
    alias_edition = {"source_key": alias["url"], "sha256": alias["source_sha256"], "project_ids": [pid]}
    renamed = _renaming(project, new_doc, alias_edition, alias)
    issuer = case["issuer_abn"]
    if not re.fullmatch(r"ABN \d{2}(?: \d{3}){3}", issuer):
        return None
    parties = [bind_native_quote(doc, key, 1, issuer, "HISTORICAL_ISSUER_ID")
               for doc, key in ((old_doc, edition["source_key"]), (new_doc, alias_edition["source_key"]))]
    page = notice["physical_page"]
    date = bind_native_quote(old_doc, edition["source_key"], page, notice["date_token"], "ISSUER_NOTICE_DATE")
    notice_day = publication_calendar_date(_DATE_ORDINAL.sub("", date.quote))
    scope = notice["historical_scope"]
    former = alias["scope_witness"]["name"]
    if notice_day != current.publication_date or not scope.casefold().startswith(former.casefold() + " "):
        return None
    with open_table_geometry(data, "pymupdf") as reader:
        title = study_region(reader, page, notice["title"])
        statement = study_region(reader, page, notice["statement"])
    if not _named_release(case["stage"], scope, title["quote"], statement["quote"]):
        return None
    return {"statement": statement, "published_at": notice_day, "metadata": {
        "rule": "census-historical-issuer-study-v1", "temporal_decision_id": current.decision_id,
        "original_date_anchor": date.to_dict(), "title_anchor": title, "issuer_anchors": [p.to_dict() for p in parties],
        "historical_scope_alias": {"sha256": alias["source_sha256"], "url": alias["url"], "page": renamed.page,
                                   "quote": renamed.quote, "locator": renamed.locator, "published_at": later.publication_date,
                                   "intake_sha256": alias["intake_sha256"], "temporal_decision_id": later.decision_id},
    }}


def historical_study_facts(cases, editions, registry, survey, timezone, cutoff):
    for case in cases:
        pid = case["project_id"]
        project = registry.get(pid)
        edition = editions.get((pid, case["notice"]["source_sha256"]))
        if not project or not edition or case["stage"] not in _STAGE_NAMES:
            continue
        try:
            evidence = _read_study(case, edition, project, survey, timezone, cutoff)
        except (OSError, ValueError, DocumentError):
            continue
        if evidence:
            yield case, edition, project.name, evidence


def historical_forecast_cases(cases, editions, registry, survey, timezone, cutoff):
    """Attach annual rates to previously revalidated historical asset identities."""
    rated = (case for case in cases if case.get("annual_production"))
    for study, edition, _, evidence in historical_study_facts(rated, editions, registry, survey, timezone, cutoff):
        notice = study["notice"]
        digest = edition["sha256"]
        response, publication = _official_capture_proof(notice, survey.cas, timezone)
        document = survey.cache.pdf(survey.cas.read(digest), digest)
        restored = {**edition, "acquired_at": response["at"], "reacquired_at": None,
                    "display_recapture_sha256": notice["intake_sha256"]}
        for scenario in study["annual_production"]["scenarios"]:
            case = {**study["annual_production"]["binding"], "project_id": study["project_id"],
                    "scenario": scenario, "role": "FORECAST"}
            try:
                result = review_bound_production_scenario(
                    document, restored, case, (publication,), cutoff, notice["historical_scope"],
                )
            except (ValueError, DocumentError):
                continue
            if result["status"] == "VERIFIED_SHADOW":
                yield study["project_id"], restored, case, result, publication.public_on, evidence["metadata"]


def _read_study_citation(case, project, survey, timezone, cutoff):
    pin, code = case["report"], project.listing_code
    decision = _official_capture(pin, survey.cas, timezone, cutoff)
    if not code or decision.status != "ELIGIBLE":
        return None
    sha, page = pin["source_sha256"], pin["physical_page"]
    raw = survey.cas.read(sha)
    pdf = survey.cache.pdf(raw, sha)
    abn = pin["issuer_abn"]
    issuer = original_resource_quote(pdf, 1, f"{project.developer.upper()} {abn} ASX: {code}")
    if not re.fullmatch(r"ABN \d{2}(?: \d{3}){3}", abn) or not issuer:
        return None
    with open_table_geometry(raw, "pymupdf") as reader:
        citation = study_region(reader, page, pin["citation"])
        result = study_region(reader, page, pin["result"])
    reported = _REPORTED_BFS_RESULTS.fullmatch(citation["quote"])
    if not reported or not _FINANCIAL_RESULT.fullmatch(result["quote"]):
        return None
    scope, day = reported["scope"], publication_calendar_date(reported["day"])
    if not day or not day < decision.publication_date or not project.name.casefold().startswith(scope.casefold() + " "):
        return None
    archive = case["archive_intake_sha256"]
    year = int(day[:4])
    index = archive_index_url(code, year)
    response = exact_public_response(survey.cas, public_intake_rows(survey.cas, archive), index, "text/html")
    rows = [row for row in parse_archive_index(survey.cas.read(response["sha256"]), code, year)
            if row["archive_day"] == day and row["headline"].casefold() == f"Completion of {scope} Optimisation Study".casefold()]
    if len(rows) != 1:
        return None
    return {
        "sha256": sha, "url": pin["url"], "page": citation["page"], "quote": citation["quote"], "locator": citation["locator"],
        "published_at": decision.publication_date,
        "metadata": {"rule": "census-historical-study-releases-v1", "temporal_decision_id": decision.decision_id,
                     "report_intake_sha256": pin["intake_sha256"], "archive_intake_sha256": archive,
                     "archive_sha256": response["sha256"], "archive_url": index, "archive_record": rows[0],
                     "financial_result": result, "issuer_reference": {"quote": issuer.text, "locator": issuer.locator}},
    }, "BFS", day, scope


def cited_study_facts(cases, registry, survey, timezone, cutoff):
    """Replay a dated release citation against the exchange's matching archival entry."""
    for case in cases:
        pid = case["project_id"]
        try:
            result = _read_study_citation(case, registry[pid], survey, timezone, cutoff)
        except (OSError, ValueError, DocumentError):
            continue
        if result:
            proof, stage, day, scope = result
            yield pid, stage, day, "RESULTS_RELEASE_DATE", scope, proof


def _study_scope_patterns(project):
    aliases = (*index_scope_aliases(project), project.name.partition(" — ")[0])
    parent = r"(?:" + "|".join(re.escape(alias) for alias in sorted(set(aliases), key=lambda s: (-len(s), s))) + r")"
    _, qualifier, detail = project.name.partition(" — ")
    narrow = _NARROW_STUDY_ID.search(detail)
    return (re.escape(narrow[0]) if narrow else None, parent) if qualifier else (parent, parent)


def _issuer_study_day(stage, release, scope, issuer, publication):
    study = _STUDY_FORM[stage]
    actor = "|".join(map(re.escape, (issuer, issuer.split()[0])))
    dated = re.fullmatch(_DATED_RELEASE_CLAIM.format(issuer=f"(?:{actor})", study=study, scope=scope),
                        release, re.I)
    if dated:
        day = publication_calendar_date(dated["date"].lstrip("0"))
        return (day, "RESULTS_RELEASE_DATE") if day and day < publication else None
    if re.search(_RESULTS_NOTICE.format(scope=scope, study=study), release, re.I):
        return publication, "PUBLICATION_UPPER_BOUND"
    return None


def _reported_study(case, project, survey, timezone, cutoff):
    report = case["report"]
    stage = case["stage"]
    scope, parent = _study_scope_patterns(project)
    if not scope or stage not in _STUDY_FORM or not project.developer or not project.listing_code:
        return None
    temporal = _official_capture(report, survey.cas, timezone, cutoff)
    if temporal.status != "ELIGIBLE":
        return None
    sha, url = report["source_sha256"], report["url"]
    pdf = survey.cache.pdf(survey.cas.read(sha), sha)
    issuer = original_resource_quote(pdf, 1, report["issuer_cover"])
    ticker = re.compile(r"\bASX\s*:\s*([A-Z0-9]{2,8})\b", re.I)
    if (not issuer or not re.match(rf"^{re.escape(project.developer)}(?!\w)", issuer.text, re.I)
            or ticker.findall(issuer.text.upper()) != [project.listing_code]):
        return None
    release, result = (original_resource_quote(pdf, report[key]["page"], report[key]["quote"])
                       for key in ("release", "result"))
    if not release or not result or not (
            re.search(rf"(?<!\w){parent}(?!\w)", result.text, re.I) and _STUDY_OUTCOME.search(result.text)):
        return None
    event = _issuer_study_day(stage, release.text, scope, project.developer, temporal.publication_date)
    if not event:
        return None
    chronology = {
        "rule": "census-historical-study-releases-v1", "intake_sha256": report["intake_sha256"],
        "temporal_decision_id": temporal.decision_id,
        "issuer_witness": {"page": issuer.page, "quote": issuer.text, "locator": issuer.locator},
        "study_outcome": {"page": result.page, "quote": result.text, "locator": result.locator},
    }
    proof = {"sha256": sha, "url": url, "page": release.page, "quote": release.text,
             "locator": release.locator, "published_at": temporal.publication_date, "metadata": chronology}
    return stage, *event, project.name, proof


def reported_study_facts(cases, registry, survey, timezone, cutoff):
    """Replay scoped issuer results and keep the report date distinct from the event."""
    for case in cases:
        pid = case["project_id"]
        try:
            reported = _reported_study(case, registry[pid], survey, timezone, cutoff)
        except (OSError, ValueError, DocumentError, KeyError):
            continue
        if reported:
            yield pid, *reported


def _archived_exchange_notice(pin, code, title, day, store):
    document_id = pin["exchange_document_id"]
    if not re.fullmatch(r"\d{8}", document_id):
        raise ValueError("Expected the exact exchange document identifier")
    url = f"https://wcsecure.weblink.com.au/pdf/{code}/{document_id}.pdf"
    intake = public_intake_rows(store, pin["intake_sha256"])
    response = exact_public_response(store, intake, url, "application/pdf")
    if response["sha256"] != pin["source_sha256"]:
        raise ValueError("Archived notice differs from the pinned PDF edition")
    year = int(day[:4])
    archive = archive_index_url(code, year)
    index = exact_public_response(store, intake, archive, "text/html")
    rows = parse_archive_index(store.read(index["sha256"]), code, year)
    expected = {"document_id": document_id, "headline": title, "archive_day": day}
    if rows.count(expected) != 1:
        raise ValueError("Exchange archive does not identify the exact dated notice")
    reference = f"{archive}#{document_id}"
    proof = TemporalEvidence(response["sha256"], "PUBLISHER_EDITION_RECORD", day, reference, index["sha256"])
    return url, response, proof


def _archived_feasibility(case, project, survey, cutoff):
    asset, code = case["asset"], project.listing_code
    if not code or project.name != f"{asset} Project":
        return None
    pin = case["notice"]
    sha = pin["source_sha256"]
    pdf = survey.cache.pdf(survey.cas.read(sha), sha)
    title = bind_native_quote(pdf, sha, 1, pin["title"], "ARCHIVED_STUDY_TITLE")
    publication, release, mine, result = (
        original_resource_quote(pdf, 1, pin[key]) for key in ("date", "release", "mine_scope", "outcome")
    )
    if not all((publication, release, mine, result)):
        return None
    subject = rf"{re.escape(asset)} Rare Earths Feasibility Study"
    day = publication_calendar_date(publication.text)
    if (not day or not re.fullmatch(rf"Completion of the {subject}", title.quote, re.I)
            or not re.search(rf"\(ASX code {re.escape(code)}[,)]", release.text, re.I)
            or not re.search(rf"\bpleased to announce the completion of the {subject}\b", release.text, re.I)
            or not re.search(_MINE_PROPOSAL.format(asset=re.escape(asset)), mine.text, re.I)
            or not _STUDY_OUTCOME.search(result.text)):
        return None
    url, response, publication_proof = _archived_exchange_notice(pin, code, title.quote, day, survey.cas)
    temporal = evaluate_temporal(source_sha256=sha, cutoff=cutoff, observation_role="DOCUMENT",
                                 publication_date=day, acquired_at=response["at"], evidence=(publication_proof,))
    if temporal.status != "ELIGIBLE":
        return None
    anchor = lambda w: {"page": w.page, "quote": w.text, "locator": w.locator}
    proof = {"sha256": sha, "url": url, **anchor(release), "published_at": day, "metadata": {
        "rule": _ARCHIVED_FEASIBILITY, "temporal_decision_id": temporal.decision_id,
        "intake_sha256": pin["intake_sha256"], "publisher_archive": publication_proof.reference,
        "publisher_archive_sha256": publication_proof.reference_sha256, "original_study_title": title.to_dict(),
        "publication_anchor": anchor(publication), "mine_scope": anchor(mine), "study_outcome": anchor(result),
    }}
    return "Feasibility Study", day, "PUBLICATION_UPPER_BOUND", title.quote.removeprefix("Completion of the "), proof


def archived_feasibility_facts(profile, registry, survey, cutoff):
    """Display an exact issuer label after binding the original results to an exchange archive entry."""
    if profile.get("schema") != _ARCHIVED_FEASIBILITY:
        return
    for case in profile["records"]:
        pid = case["project_id"]
        try:
            fact = _archived_feasibility(case, registry[pid], survey, cutoff)
        except (OSError, ValueError, DocumentError, KeyError):
            continue
        if fact:
            yield pid, *fact


def selected_study(row, survey, cutoff):
    """Reproject the already validated typed assertion after reading every original anchor."""
    if row["value_origin"] != "SOURCE_EVIDENCE" or not row["metadata_evidence"]:
        return None
    metadata = json.loads(row["metadata_evidence"])
    assertion = metadata.get("assertion", {})
    stage, role = assertion.get("controlled_term"), assertion.get("role")
    if stage not in STUDY_STAGES or role not in _STUDY_ROLES:
        return None
    try:
        validate_attribute_cell(row)
    except (ValueError, ContractViolation, KeyError, TypeError):
        return None
    day = assertion["event_date"] or assertion["publication_date"]
    if not day or assertion["publication_date"] > cutoff:
        return None
    if not all(survey.witness(row["source_sha256"], a["page"], a["quote"]) for a in metadata["anchors"]):
        return None
    date_basis = "COMPLETED_EVENT_DATE" if role == "COMPLETED" else (
        "RESULTS_RELEASE_DATE" if assertion["event_date"] else "PUBLICATION_UPPER_BOUND"
    )
    return stage, day, date_basis, assertion["scope"], assertion["publication_date"]


def _linked_study_scope(project, stage, release, binding):
    parent, marker, subarea = project.name.partition(" — ")
    if not marker or stage not in _STAGE_NAMES:
        return None
    parent = re.sub(r"\s+Project$", "", parent, flags=re.I)
    subarea = re.sub(r"\s+(?:resource\s+)?scope$", "", subarea, flags=re.I)
    parent_pattern = rf"\b{re.escape(parent)}(?: Heavy Rare Earths?)? Project\b"
    study = re.escape(_STAGE_NAMES[stage])
    reference = rf"^{study} referred to in this announcement\b"
    methods = r"(?: via (?:open pit|underground)(?: and (?:open pit|underground))? mining methods)?"
    exact_scope = rf"\bbased solely on the development of the {re.escape(subarea)} deposit{methods}(?: \(the Project\))?\.?$"
    if (subarea and re.search(parent_pattern, release, re.I) and re.search(parent_pattern, binding, re.I)
            and re.search(reference, binding.removeprefix("The "), re.I) and re.search(exact_scope, binding, re.I)):
        return subarea
    return None


def _scoped_published_study(project, edition, document, temporal, pin):
    if edition.get("project_ids") != [project.project_id]:
        return None
    receipt = edition["receipt_sha256"]
    if edition.get("display_disclosure_capture_sha256") == receipt:
        dated = temporal.to_dict()
    elif edition.get("display_dated_capture_sha256") == receipt:
        dated = edition.get("display_announcement_temporal_decision") or {}
    else:
        return None
    day = dated.get("publication_date")
    if (not day or day > temporal.cutoff or temporal.status != "ELIGIBLE"
            or (dated.get("status"), dated.get("source_sha256"), dated.get("cutoff")) != (
                "ELIGIBLE", edition["sha256"], temporal.cutoff)):
        return None
    release, binding, cover = (original_resource_quote(document, pin[f"{key}_page"], pin[f"{key}_quote"])
                               for key in ("release", "scope", "publication"))
    if not all((release, binding, cover)) or publication_calendar_date(cover.text) != day:
        return None
    parent, _, qualifier = project.name.partition(" — ")
    stage = pin["stage"]
    text = unicodedata.normalize("NFKC", release.text)
    if not re.search(rf"\bASX\s*:\s*{re.escape(project.listing_code or '-')}\b", text, re.I):
        return None
    if stage == "DFS" and _FILED_DFS.search(text):
        scope = re.search(rf"\b(Stage \d+) of the {re.escape(parent)}\b", text, re.I)
        if not scope or qualifier or not _DFS_ATTACHMENT.match(binding.text):
            return None
        scope = f"{parent} · {scope[1]}"
    elif stage == "Scoping" and _SCOPING_UPDATE.search(text):
        resource = _REPORT_RESOURCE.search(binding.text)
        if (not resource or not re.search(rf"\b{re.escape(parent)}\b", text, re.I)
                or qualifier != f"As at {resource[1]} resource scope"):
            return None
        scope = parent
    else:
        return None
    return stage, day, scope, {
        "page": release.page, "quote": release.text, "locator": release.locator, "published_at": day,
        "temporal_decision_id": dated["decision_id"], "publisher_edition_capture_sha256": receipt,
        "publication_anchor": {"page": cover.page, "quote": cover.text, "locator": cover.locator},
        "study_scope_witness": {"page": binding.page, "quote": binding.text, "locator": binding.locator},
        "rule": _LINKED_STUDY_SECTIONS, "study_date_basis": "RESULTS_RELEASE_DATE",
    }


def linked_study_release(project, edition, document, temporal, profile):
    if not profile or profile.get("schema") != _LINKED_STUDY_SECTIONS:
        return None
    pins = [pin for pin in profile["records"] if (pin["project_id"], pin["source_sha256"]) == (project.project_id, edition["sha256"])]
    if len(pins) != 1:
        return None
    pin, = pins
    if pin.get("published_scope"):
        return _scoped_published_study(project, edition, document, temporal, pin)
    dated = edition.get("display_announcement_temporal_decision") or {}
    day, receipt = dated.get("publication_date"), edition["receipt_sha256"]
    if (not day or day > temporal.cutoff or temporal.status != "ELIGIBLE" or edition.get("display_dated_capture_sha256") != receipt
            or (dated.get("status"), dated.get("source_sha256"), dated.get("cutoff")) != (
                "ELIGIBLE", edition["sha256"], temporal.cutoff)):
        return None
    release = original_resource_quote(document, pin["release_page"], pin["release_quote"])
    binding = original_resource_quote(document, pin["scope_page"], pin["scope_quote"])
    stage = pin["stage"]
    if not release or not binding or not study_results_released(
            stage, unicodedata.normalize("NFKC", release.text), policy=DATED_STUDY_POLICY_V2):
        return None
    scope = _linked_study_scope(project, stage, release.text, binding.text)
    if scope and release.page < binding.page:
        proof = {"page": release.page, "quote": release.text, "locator": release.locator, "published_at": day,
                 "temporal_decision_id": dated["decision_id"], "publisher_edition_capture_sha256": receipt,
                 "study_scope_witness": {"page": binding.page, "quote": binding.text, "locator": binding.locator},
                 "rule": _LINKED_STUDY_SECTIONS}
        return stage, day, scope, proof
    return None
