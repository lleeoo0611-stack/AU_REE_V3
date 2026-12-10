"""Verify supplemental public editions for the Census display projection."""

from collections import defaultdict
from dataclasses import asdict, replace
from datetime import UTC, datetime
from functools import lru_cache
from hashlib import sha256
import json
import re
from urllib.parse import parse_qs, urlsplit

from .archived_publication import verify_archived_publication
from .contracts import canonical_json
from .contracts.temporal import TemporalEvidence, evaluate_temporal
from .development import reported_calendar_date
from .documents import DocumentError
from .issuer_publication import (
    PUBLICATION_SCHEMA, archive_index_url, file_url, index_url, is_dated_asx_pdf, parse_archive_index,
    parse_weblink_archive, verify_publisher_edition, weblink_archive_feed,
)
from .issuer_status import bind_index_scope, discover_named_project_witnesses, index_scope_aliases
from .public_intake_schedule import verify_intake_objects
from .public_source_intake import RECEIPT_SCHEMA
from .sources import validate_edition_proofs

SCHEMA = "census-public-disclosure-intakes-v1"
ARCHIVE_SCHEMA = "census-public-disclosure-intakes-v2"
_RNS_NUMBER = re.compile(r"[0-9]{4}[A-Z]")
_RNS_CLOCK = re.compile(r"[0-9]{2}:[0-9]{2}:[0-9]{2} (\d{1,2} [A-Za-z]+ \d{4})")
_LOCATED_ON = re.compile(r"(?:^|\band )(?P<deposit>[A-Z][\w–-]*(?: [A-Z][\w–-]*){0,4}) is located on (?P<title>EL\s*\d{1,6})\b")
_RNS_RESOURCE_CLASSES = re.compile(
    r"(?P<scope>.+?) has been classified as (?P<classes>[A-Za-z, &]+) in accordance with the JORC Code \(\d{4} Edition\)\.", re.I,
)
_RNS_INDICATED_RESOURCE = re.compile(
    r"^Indicated Mineral Resource of (?P<mass>\d+(?:\.\d+)?) Mt at (?P<grade>\d+(?:\.\d+)?) ppm TREO"
    r"(?: representing \d+(?:\.\d+)?% of the total inventory)?\.?$", re.I,
)
_RNS_ESTIMATE_METHODS = re.compile(
    r"^The Mineral Resource is reported above a \d+(?:\.\d+)? ppm TREO-Ce for open pit method of mining and value of REO "
    r"in individual operation ISR cell for covering of processing cost with zero profit cut-off\.$", re.I,
)


def exact_public_response(store, captures, url, mime):
    matches = [row for row in captures if row["url"] == url and row["status"] == "FETCHED"]
    if len(matches) != 1:
        raise ValueError("A public disclosure requires one unambiguous capture")
    row, = matches
    response = row["response"]
    if (response["final_url"], response["http_status"], response["response_mime"]) != (url, 200, mime):
        raise ValueError("Public disclosure changed its locator or response type")
    verify_intake_objects(store, row)
    return response


def public_intake_rows(store, digest):
    report = json.loads(store.read(digest))
    if report["schema"] != RECEIPT_SCHEMA:
        raise ValueError("Publication bound requires an exact public intake receipt")
    return report["entries"]


def exact_dated_asx_pdf(store, pin, timezone):
    """Verify a frozen intake and recover its publisher date from the exact ASX PDF path."""
    url, sha, intake = (pin[key] for key in ("url", "source_sha256", "intake_sha256"))
    response = exact_public_response(store, public_intake_rows(store, intake), url, "application/pdf")
    if response["sha256"] != sha:
        raise ValueError("The ASX intake does not contain the pinned PDF edition")
    edition = {"sha256": sha, "url": url, "final_url": url, "receipt_sha256": intake, "acquired_at": response["at"]}
    record = {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH", "source_sha256": sha, "capture_sha256": intake}
    proof = verify_publisher_edition(record, receipt={"requested_url": url, "final_url": url}, edition=edition,
                                     timezone=timezone, reference_sha=intake)
    return edition, proof


def exact_archived_government_pdf(store, pin, timezone):
    """Prove a public archive bound for the same PDF served by its government publisher."""
    url, digest = pin["url"], pin["source_sha256"]
    publisher = urlsplit(url)
    if (publisher.scheme != "https" or not publisher.netloc.endswith(".gov.au")
            or publisher.fragment or publisher.query or not publisher.path.lower().endswith(".pdf")):
        raise ValueError("A government PDF archive requires a public publisher document URL")
    lookup = pin["archive_lookup_url"]
    parsed = urlsplit(lookup)
    query = parse_qs(parsed.query)
    if (parsed.scheme, parsed.netloc, parsed.path, parsed.fragment) != ("https", "archive.org", "/wayback/available", "") or (
            query.get("url") != [url]):
        raise ValueError("The public archive index must identify the exact publisher URL")
    index = exact_public_response(store, public_intake_rows(store, pin["archive_lookup_intake_sha256"]),
                                  lookup, "application/json")
    indexed = json.loads(store.read(index["sha256"]))
    snapshot = indexed["archived_snapshots"]["closest"]
    stamp = snapshot["timestamp"]
    listed = urlsplit(snapshot["url"])
    if (indexed["url"] != url or snapshot["available"] is not True or snapshot["status"] != "200"
            or not re.fullmatch(r"\d{14}", stamp)
            or listed._replace(scheme="https").geturl() != f"https://web.archive.org/web/{stamp}/{url}"):
        raise ValueError("The archive index does not attest the exact original response")
    archive_url = f"https://web.archive.org/web/{stamp}id_/{url}"
    archive_intake = pin["archive_intake_sha256"]
    direct = exact_public_response(store, public_intake_rows(store, pin["intake_sha256"]), url, "application/pdf")
    archived = exact_public_response(store, public_intake_rows(store, archive_intake), archive_url, "application/pdf")
    instant = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    if ((direct["sha256"], archived["sha256"]) != (digest, digest)
            or instant > datetime.fromisoformat(archived["at"])):
        raise ValueError("Publisher and public archive do not have the same PDF edition")
    edition = {"sha256": digest, "url": url, "final_url": url, "kind": "pdf",
               "receipt_sha256": pin["intake_sha256"], "source_key": f"display-archive-{digest[:24]}",
               "acquired_at": direct["at"], "archived_capture_sha256": archive_intake}
    proof = TemporalEvidence(digest, "ARCHIVED_PUBLIC_CAPTURE", instant.astimezone(timezone).date().isoformat(),
                             archive_url, archive_intake)
    return edition, proof


def _weblink_document_locator(edition, records):
    matches = [record for record in records if record["url"] == edition["url"]]
    if len(matches) != 1:
        raise ValueError("Issuer archive does not identify one exact original request URL")
    record, = matches
    if edition.get("same_url_predecessor_sha256") or record["bytes"] != edition["bytes"]:
        raise ValueError("Issuer archive listing does not identify the unchanged captured PDF")
    return record


def replay_weblink_publication(store, pin, edition, code, timezone):
    """Join the issuer feed to the exchange archive and the unchanged frozen source."""
    if (pin["ticker"] != code or pin["capture_sha256"] != edition["receipt_sha256"]
            or pin["source_sha256"] != edition["sha256"] or pin["project_id"] not in edition["project_ids"]):
        raise ValueError("The issuer archive requires the pinned project source capture")
    year = pin["year"]
    issuer = exact_public_response(store, public_intake_rows(store, pin["issuer_page_intake_sha256"]),
                                   pin["issuer_page_url"], "text/html")
    feed_url, account = weblink_archive_feed(store.read(issuer["sha256"]), pin["frame_url"], year)
    if feed_url != pin["feed_url"]:
        raise ValueError("The issuer page does not identify the claimed feed URL")
    feed = exact_public_response(store, public_intake_rows(store, pin["feed_intake_sha256"]), feed_url, "application/json")
    rows = parse_weblink_archive(store.read(feed["sha256"]), code, account, year, timezone)
    record = _weblink_document_locator(edition, rows)
    index = archive_index_url(code, year)
    exchange = exact_public_response(store, public_intake_rows(store, pin["exchange_index_intake_sha256"]), index, "text/html")
    refs = [row for row in parse_archive_index(store.read(exchange["sha256"]), code, year)
            if (row["archive_day"], row["headline"]) == (record["archive_day"], record["headline"])]
    if len(refs) != 1 or refs[0]["document_id"] != pin["exchange_document_id"]:
        raise ValueError("Official exchange index does not corroborate the issuer's announcement identity")
    original = validate_edition_proofs(store, edition, timezone)
    proof = TemporalEvidence(edition["sha256"], "PUBLISHER_EDITION_RECORD", record["archive_day"],
                             f"{index}#{refs[0]['document_id']}", exchange["sha256"])
    return proof, original, {"issuer_page_sha256": issuer["sha256"], "issuer_feed_sha256": feed["sha256"],
                             "issuer_feed_record": record, "exchange_record": refs[0],
                             "exchange_index_sha256": exchange["sha256"], "original_capture_sha256": edition["receipt_sha256"],
                             "archive_intake_sha256s": {key: value for key, value in pin.items() if key.endswith("_intake_sha256")}}


_FAMILY_SCOPE = re.compile(r"(?:Area|Block|Phase|Stage)\s+\w+", re.I)
_REGISTERED_AREA = re.compile(r"(?:\b(?:area|blocks?|phase|stage)\b)", re.I)
_OTHER_COMMODITY = re.compile(r"^\s+(?:gold|nickel|lithium|copper|uranium)\b", re.I)


def _archive_scope_alias(headline, project):
    parent, _, detail = project.name.partition(" — ")
    if _REGISTERED_AREA.search(detail):
        area = re.sub(r"\s+area$", "", detail, flags=re.I)
        if not re.search(rf"(?<!\w){re.escape(area)}(?!\w)", headline, re.I):
            return None
    for name in sorted(index_scope_aliases(project), key=len, reverse=True):
        if _FAMILY_SCOPE.fullmatch(name) and parent.removesuffix(" Project").casefold() not in headline.casefold():
            continue
        if any(not _OTHER_COMMODITY.match(headline[match.end():])
               for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", headline, re.I)):
            return name
    return None


def _archive_index_project(headline, projects):
    matches = [(project, alias) for project in projects if (alias := _archive_scope_alias(headline, project))]
    return matches[0] if len(matches) == 1 else None


def _annual_index_rows(record, store, cutoff):
    url = record.get("url", "")
    params = parse_qs(urlsplit(url).query)
    try:
        code, year = params["asxCode"][0], int(params["year"][0])
        if url != archive_index_url(code, year):
            return
        response = exact_public_response(store, (record,), url, "text/html")
        raw = store.read(response["sha256"])
        rows = parse_archive_index(raw, code, year)
    except (IndexError, KeyError, ValueError, OSError, TypeError):
        return
    for row in rows:
        if row["archive_day"] <= cutoff:
            yield code, year, row, response


def official_announcement_index_facts(bundle, registry, store, cutoff):
    """Use dated originals of publisher metadata for the display announcement field."""
    if bundle is None:
        return {}
    by_issuer = defaultdict(list)
    for project in registry.values():
        if project.listing_code:
            by_issuer[project.listing_code].append(project)
    latest = {}
    for receipt_sha in bundle.get("annual_asx_archive_intakes", ()):
        capture = json.loads(store.read(receipt_sha))
        if capture["schema"] != RECEIPT_SCHEMA:
            raise ValueError("Unknown ASX annual index capture receipt")
        for record in capture["entries"]:
            for code, year, row, response in _annual_index_rows(record, store, cutoff):
                if not (witness := _archive_index_project(row["headline"], by_issuer[code])):
                    continue
                project, scope = witness
                day = row["archive_day"]
                if day <= latest.get(project.project_id, {}).get("published_at", ""):
                    continue
                source = response["sha256"]
                url = archive_index_url(code, year)
                subject = sha256(canonical_json({"issuer": code, **row}).encode()).hexdigest()
                locator = f"ASX annual announcement table, {code} {year}, row {row['document_id']}"
                proof = TemporalEvidence(subject, "PUBLISHER_EDITION_RECORD", day, f"{url}#{row['document_id']}", source)
                decision = evaluate_temporal(source_sha256=subject, cutoff=cutoff, publication_date=day,
                                             acquired_at=response["at"], evidence=(proof,), observation_role="DOCUMENT")
                if decision.status == "ELIGIBLE":
                    latest[project.project_id] = {"sha256": source, "page": None, "quote": row["headline"],
                        "url": url, "locator": locator, "published_at": day, "metadata": {
                            "role": "OFFICIAL_ANNOUNCEMENT_INDEX_METADATA", "scope_witness": scope,
                            "subject_sha256": subject, "intake_sha256": receipt_sha, "captured_at": response["at"],
                            "temporal_decision_id": decision.decision_id, "archive_document_id": row["document_id"],
                            "date_basis": "ASX_ARCHIVE_MARKET_CALENDAR_DAY",
                        }}
    return latest


def _publisher_witness(store, captures, pin, url):
    if is_dated_asx_pdf(url):
        return {"kind": "ASX_DATED_EDITION_PATH"}, None
    code, key, index_capture = (pin[k] for k in ("ticker", "document_key", "index_intake_sha256"))
    index = index_url(code)
    if file_url(key) != url:
        raise ValueError("ASX index key does not identify the captured PDF URL")
    response = exact_public_response(store, captures(index_capture), index, "application/json")
    body = store.read(response["sha256"])
    return {
        "kind": "ASX_OFFICIAL_INDEX", "code": code, "document_key": key,
        "index": {"url": index, "final_url": index, "http_status": 200,
                  "sha256": response["sha256"], "body": body.decode("utf-8")},
    }, response["sha256"]


def _review_edition(pin, captures, survey, timezone, cutoff, known_sha):
    intake, digest, url = (pin[k] for k in ("intake_sha256", "source_sha256", "url"))
    if known_sha.get(url, {digest}) != {digest}:
        raise ValueError("A changed URL cannot inherit the earlier edition's publication date")
    response = exact_public_response(survey.cas, captures(intake), url, "application/pdf")
    if response["sha256"] != digest:
        raise ValueError("Disclosure SHA differs from the verified capture")
    edition = {"sha256": digest, "source_key": f"display-asx-{digest[:24]}", "receipt_sha256": intake,
               "edition_id": sha256(f"{url}\n{digest}".encode()).hexdigest(),
               "url": url, "final_url": url, "kind": "pdf", "acquired_at": response["at"], "reacquired_at": None}
    witness, index_sha = _publisher_witness(survey.cas, captures, pin, url)
    record = {**witness, "schema": PUBLICATION_SCHEMA, "source_sha256": digest, "capture_sha256": intake}
    proof = verify_publisher_edition(record, receipt={"requested_url": url, "final_url": url},
                                    edition=edition, timezone=timezone, reference_sha=index_sha or intake)
    temporal = evaluate_temporal(source_sha256=digest, cutoff=cutoff, publication_date=proof.public_on,
                                 acquired_at=response["at"], evidence=(proof,), observation_role="DOCUMENT")
    if temporal.status != "ELIGIBLE":
        raise ValueError("Public disclosure has no exact edition proof by the cutoff")
    edition.update(temporal_evidence=[asdict(proof)], temporal_decision=temporal.to_dict(),
                   display_temporal_key=sha256(f"{intake}\n{url}\n{digest}".encode()).hexdigest(),
                   display_disclosure_capture_sha256=intake,
                   display_disclosure_index_intake_sha256=pin.get("index_intake_sha256"))
    return edition, temporal


def replay_public_disclosure(pin, survey, cutoff):
    """Verify a pinned auxiliary disclosure without making it a general project edition."""
    url = pin["url"]
    known = {sha for sha, editions in survey.editions.items()
             if any(url in (edition["url"], edition["final_url"]) for edition in editions)}
    return _review_edition(pin, lambda key: public_intake_rows(survey.cas, key), survey,
                           survey.research_timezone, cutoff, {url: known} if known else {})


def _project_witnesses(pin, edition, registry, survey):
    document = survey.cache.pdf(survey.cas.read(edition["sha256"]), edition["sha256"])
    ticker = pin.get("ticker")
    for pid in pin["project_ids"]:
        project = registry[pid]
        if ticker and ticker != project.listing_code:
            continue
        witness = next(discover_named_project_witnesses(document, edition["source_key"], project), None)
        if not witness and ticker and _qualified_issuer_verified(document, edition, project):
            witness = _qualified_project_heading(document, edition["source_key"], project, registry)
        if witness:
            yield pid, witness


_COMMODITY_PROJECT = (
    r"(?:REEs?|Rare Earths?|Niobium|Nb|Scandium|Gallium|Heavy|Critical Minerals?|Exploration)"
)


def _qualified_issuer_verified(document, edition, project):
    if edition.get("display_disclosure_index_intake_sha256"):
        return True
    publisher = re.compile(rf"\bASX\s*:\s*{re.escape(project.listing_code)}\b", re.I)
    name = re.compile(r"(?<!\w)" + re.escape(project.developer) + r"(?!\w)", re.I)
    return any(publisher.search(text) and name.search(" ".join(text.split())) for text in document.pages[:4])


def _issuer_project_stem(project):
    primary, _, strict_detail = project.name.partition(" — ")
    if re.search(r"\bscope$", strict_detail, re.I):
        return None
    identified = re.fullmatch(rf"(?P<stem>.+?)\s+{_COMMODITY_PROJECT}(?:[\s–-]+{_COMMODITY_PROJECT})*\s+Project",
                              primary, re.I)
    return identified["stem"] if identified else None


def _qualified_project_heading(document, source_key, project, registry):
    if not (stem := _issuer_project_stem(project)):
        return None
    similar = [p for p in registry.values() if p.listing_code == project.listing_code
               and p.name.casefold().startswith(stem.casefold() + " ")]
    if len(similar) != 1:
        return None
    heading = re.compile(rf"{re.escape(stem)}(?:[\s–-]+{_COMMODITY_PROJECT})*\s+Project", re.I)
    for page, native in enumerate(document.pages, 1):
        for line in native.splitlines():
            title = " ".join(line.split())
            if not heading.fullmatch(title):
                continue
            alias_project = replace(project, name=title)
            witness = {"page": page, "scope": re.sub(r"\s+Project$", "", title, flags=re.I), "quote": title}
            try:
                anchor = bind_index_scope(document, source_key, alias_project, witness)
            except DocumentError:
                continue
            return {**witness, "scope_anchor": anchor.to_dict(), "printed_section_name": title,
                    "registry_project_name": project.name}
    return None


def frozen_asx_publication(edition, store, timezone, cutoff):
    """Verify the publisher clock for exact frozen bytes, independently of project scope."""
    url, digest, capture = (edition[key] for key in ("final_url", "sha256", "receipt_sha256"))
    if edition["kind"] != "pdf" or not is_dated_asx_pdf(url):
        return None
    try:
        prior = validate_edition_proofs(store, edition, timezone)
        if not any(p.reference_sha256 == capture and p.kind == "ARCHIVED_PUBLIC_CAPTURE" for p in prior):
            return None
        receipt = json.loads(store.read(capture))
        record = {"kind": "ASX_DATED_EDITION_PATH", "schema": PUBLICATION_SCHEMA,
                  "source_sha256": digest, "capture_sha256": capture}
        proof = verify_publisher_edition(record, receipt=receipt, edition=edition, timezone=timezone, reference_sha=capture)
        temporal = evaluate_temporal(source_sha256=digest, cutoff=cutoff, publication_date=proof.public_on,
                                     acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"],
                                     reported_publication_date=edition["publication_date"], observation_role="DOCUMENT",
                                     evidence=(*prior, proof))
    except (ValueError, OSError, TypeError):
        return None
    return temporal, proof


def dated_frozen_asx_disclosure(edition, project, survey, timezone, cutoff):
    """Bind the latest-announcement display to the project named in the original."""
    result = frozen_asx_publication(edition, survey.cas, timezone, cutoff)
    if result is None:
        return None
    temporal, proof = result
    digest, capture = edition["sha256"], edition["receipt_sha256"]
    doc = survey.document(digest)
    if temporal.status != "ELIGIBLE" or doc is None:
        return None
    witness = next(discover_named_project_witnesses(doc, edition["source_key"], project), None)
    if witness:
        return {**edition, "display_announcement_day": proof.public_on, "display_dated_capture_sha256": capture,
                "display_announcement_temporal_decision": temporal.to_dict(), "display_announcement_scope": witness}
    return None


def _fragment_text(fragment):
    return " ".join(fragment.text.split())


def archived_rns_witness(exchange, article, project):
    """Bind the exchange's release metadata to the same archived RNS article."""
    first = article.fragments[:20]
    native = [_fragment_text(fragment) for fragment in first]
    outer = [_fragment_text(fragment) for fragment in exchange.fragments]
    names = re.escape(project.name).replace(r"Earths\ ", r"Earths?\ ")
    scope = next((fragment for fragment in first if re.search(rf"\b{names}\b", _fragment_text(fragment), re.I)), None)
    if len(native) < 3 or not scope or native[1].casefold() != project.developer.casefold():
        return None
    for index in range(len(outer) - 5):
        label, number, released, clock, source, service = outer[index:index + 6]
        date = _RNS_CLOCK.fullmatch(clock)
        if ((label, released, source, service) == ("RNS Number", "Released On", "Source", "RNS")
                and _RNS_NUMBER.fullmatch(number) and date
                and native[0] == f"RNS Number : {number}" and native[2] == date[1]):
            return {"page": None, "quote": exchange.fragments[index + 3].text, "scope": project.name,
                    "locator": exchange.fragments[index + 3].locator, "scope_locator": scope.locator,
                    "rns_number": number, "day": reported_calendar_date(native[2])}
    return None


def archived_rns_tenements(article):
    """Read explicit deposit-to-title clauses in the native JORC tenure section."""
    texts = [_fragment_text(fragment) for fragment in article.fragments]
    heading, next_heading = "Mineral tenement and land tenure status", "Exploration done by other parties"
    if texts.count(heading) != 1 or texts.count(next_heading) != 1:
        return []
    results = []
    for fragment in article.fragments[texts.index(heading) + 1:texts.index(next_heading)]:
        results.extend({"title": match["title"], "deposit": match["deposit"], "quote": fragment.text,
                        "locator": fragment.locator} for match in _LOCATED_ON.finditer(_fragment_text(fragment)))
    return results


def archived_rns_issuer_sites(article):
    """Recognize an explicitly identified issuer investor hub with an exact printed URL."""
    for introduction, link in zip(article.fragments, article.fragments[1:]):
        if (re.search(r"\bour (?:Interactive )?Investor hub here:$", _fragment_text(introduction), re.I)
                and re.fullmatch(r"https://investors\.[a-zA-Z0-9.-]+/", _fragment_text(link))):
            yield {"url": _fragment_text(link), "quote": link.text, "locator": link.locator,
                   "introduction": {"quote": introduction.text, "locator": introduction.locator}}


def archived_rns_indicated_resource(article, project):
    """Read an expressly reported Indicated aggregate with no Measured class in that statement."""
    alias = re.escape(project.name.split(" Rare Earth")[0])
    names = re.compile(rf"^The {alias} (?:REE|Rare Earths?) Mineral Resource$", re.I)
    fragments = [(fragment, _fragment_text(fragment)) for fragment in article.fragments]
    classifications = {}
    for fragment, text in fragments:
        if (match := _RNS_RESOURCE_CLASSES.fullmatch(text)) and names.fullmatch(match["scope"]):
            if match["classes"].casefold() != "indicated and inferred":
                return None
            classifications.setdefault(text.casefold(), (fragment, match["scope"]))
    observations = [(fragment, match) for fragment, text in fragments if (match := _RNS_INDICATED_RESOURCE.fullmatch(text))]
    methods = [fragment for fragment, text in fragments if _RNS_ESTIMATE_METHODS.fullmatch(text)]
    if len(classifications) != 1 or len(observations) != 1 or len(methods) != 1:
        return None
    (classification, scope), = classifications.values()
    (observation, quantities), = observations
    method, = methods
    return {"scope": scope, "mass": quantities["mass"], "grade": quantities["grade"],
            "statement": {"quote": observation.text, "locator": observation.locator},
            "classes": {"quote": classification.text, "locator": classification.locator},
            "mining_methods": {"quote": method.text, "locator": method.locator}}


def _archived_rns(reference, survey, registry, timezone, cutoff):
    record = json.loads(survey.cas.read(reference))
    digest = record["source_sha256"]
    original = survey.cas.read(digest)
    proof = verify_archived_publication(record, original=original, timezone=timezone,
                                        reference_sha=reference, cutoff=cutoff)
    if record["kind"] != "html" or len(record["project_ids"]) != 1:
        return None
    pid, = record["project_ids"]
    article = survey.cache.embedded_html(original, digest)
    project = registry[pid]
    if not (witness := archived_rns_witness(survey.cache.html(original, digest), article, project)):
        return None
    temporal = evaluate_temporal(source_sha256=digest, cutoff=cutoff, publication_date=witness["day"],
                                 acquired_at=record["acquired_at"], evidence=(proof,), observation_role="DOCUMENT")
    if temporal.status != "ELIGIBLE":
        return None
    url = record["url"]
    edition = {"sha256": digest, "source_key": record["source_key"], "receipt_sha256": reference,
               "kind": "html", "url": url, "final_url": url, "project_ids": [pid],
               "acquired_at": record["acquired_at"], "reacquired_at": None,
               "temporal_evidence": [asdict(proof)], "temporal_decision": temporal.to_dict(),
               "display_archived_publication_sha256": reference, "display_announcement_scope": witness,
               "display_archived_rns_tenements": archived_rns_tenements(article),
               "display_archived_rns_issuer_sites": list(archived_rns_issuer_sites(article)),
               "display_archived_rns_indicated_resource": archived_rns_indicated_resource(article, project)}
    return pid, edition, temporal


def supplemental_display_editions(bundle, survey, registry, timezone, cutoff):
    """Replay scoped pre-cutoff publications while keeping frozen source inputs independent."""
    if bundle is None:
        return {}, {}, {}
    if bundle["schema"] not in {SCHEMA, ARCHIVE_SCHEMA}:
        raise ValueError("Unsupported supplemental Census disclosure intake")
    if any(not pin["project_ids"] or not set(pin["project_ids"]) <= registry.keys() for pin in bundle["records"]):
        raise ValueError("Supplemental Census disclosure references an unknown Project")
    known_sha = defaultdict(set)
    for group in survey.editions.values():
        for edition in group:
            for url in (edition["url"], edition["final_url"]):
                known_sha[url].add(edition["sha256"])

    @lru_cache(maxsize=None)
    def captures(digest):
        receipt = json.loads(survey.cas.read(digest))
        if receipt["schema"] != RECEIPT_SCHEMA:
            raise ValueError("Unknown public disclosure capture receipt")
        return receipt["entries"]

    editions, eligible, publications = defaultdict(list), {}, {}
    for pin in bundle["records"]:
        try:
            edition, temporal = _review_edition(pin, captures, survey, timezone, cutoff, known_sha)
            witnesses = dict(_project_witnesses(pin, edition, registry, survey))
        except (OSError, ValueError, DocumentError):
            continue
        if not witnesses:
            continue
        edition["project_ids"] = sorted(witnesses)
        survey.editions[edition["sha256"]].append(edition)
        eligible[edition["display_temporal_key"]] = temporal
        for pid, witness in witnesses.items():
            editions[pid].append({**edition, "display_announcement_scope": witness})
            publications[pid, edition["sha256"]] = temporal.publication_date
    if bundle["schema"] == ARCHIVE_SCHEMA:
        for reference in bundle["archived_publication_sha256s"]:
            try:
                restored = _archived_rns(reference, survey, registry, timezone, cutoff)
            except (OSError, ValueError, DocumentError, KeyError):
                continue
            if restored:
                pid, edition, temporal = restored
                survey.editions[edition["sha256"]].append(edition)
                eligible[reference] = temporal
                editions[pid].append(edition)
                publications[pid, edition["sha256"]] = temporal.publication_date
    return editions, eligible, publications
