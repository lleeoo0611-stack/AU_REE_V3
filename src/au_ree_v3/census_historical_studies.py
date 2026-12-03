"""Verify the issuer and historical asset name of an exact public study notice."""

import json
import re

from .census_public_disclosures import exact_public_response
from .contracts.temporal import evaluate_temporal
from .development import bind_native_quote, publication_calendar_date
from .documents import DocumentError
from .issuer_publication import PUBLICATION_SCHEMA, verify_publisher_edition
from .project_scope_evidence import verify_registered_scope
from .public_source_intake import RECEIPT_SCHEMA
from .table_geometry import join_positioned_text, open_table_geometry, word_center_within

_STAGE_NAMES = {"Scoping": "Scoping Study", "PFS": "Pre-Feasibility Study", "DFS": "Definitive Feasibility Study"}
_DATE_ORDINAL = re.compile(r"(?<=\d)(?:st|nd|rd|th)(?= )", re.I)


def _official_capture(pin, store, timezone, cutoff):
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
    return evaluate_temporal(source_sha256=sha, cutoff=cutoff, observation_role="DOCUMENT",
                             publication_date=proof.public_on, acquired_at=response["at"], evidence=(proof,))


def _region(reader, page, pin):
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
        title = _region(reader, page, notice["title"])
        statement = _region(reader, page, notice["statement"])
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
