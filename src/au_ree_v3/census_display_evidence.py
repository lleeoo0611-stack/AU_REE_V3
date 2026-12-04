"""Read pinned source evidence for the display-only Census projection."""

from collections import defaultdict
from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from .census_historical_studies import archived_feasibility_facts, cited_study_facts, historical_study_facts, reported_study_facts
from .census_jorc_tenements import jorc_report_title_facts
from .census_metadata import public_source_url
from .contracts.temporal import archived_publication_metadata
from .deposit_classification import APPROVED_LABELS, SCOPED_CLAY_VERSION, matches_scoped_clay_host
from .development import (
    STUDY_RESULTS_RELEASED, STUDY_STAGES, bind_native_quote, read_exploration_evidence, read_milestone_evidence,
    read_publication_milestone, reported_calendar_date,
)
from .documents import DocumentError
from .exchange_listing import same_registered_issuer
from .geography import review_tenement_representatives, tenement_publication_url
from .issuer_publication import (
    PUBLICATION_SCHEMA, is_dated_asx_pdf, verify_publisher_edition,
)
from .issuer_status import bind_index_scope, index_scope_aliases
from .issuer_title_schedule import historical_issuer_title_rows, quarterly_issuer_title_rows
from .official_geography import government_point_cells
from .public_intake_schedule import verify_intake_objects
from .public_source_intake import RECEIPT_SCHEMA
from .project_scope_evidence import bind_project_section, read_scope_register, verify_registered_scope
from .resource_display_layout import reviewed_layout_records
from .resource_statement_text import original_resource_quote, registered_resource_scope
from .resource_table_binding import original_line_span
from .sources import validate_edition_proofs

_TENEMENT = re.compile(r"\b(?:EL|E|ML|M|RL|PL|P|EPM|MDL|ELA|MPLA)\s*\d{1,5}(?:\s*/\s*\d{1,6})?\b")
_TENEMENT_CLAUSE = re.compile(r"\b(?:tenements?|licen[cs]e[sd]?)\b", re.I)
_TITLE_TOKEN = r"(?:MIN|EL|ML|RL|EPM|MDL|MPLA|ELA)\s*\d{1,6}(?:\s*/\s*\d{1,6})?|[EMP]\s*\d{1,3}\s*/\s*\d{1,6}"
_TITLE_ID = re.compile(rf"(?:{_TITLE_TOKEN})(?![\w/])", re.I)
_TITLE_LIST = rf"(?:{_TITLE_TOKEN})(?![\w/])(?:\s*(?:,|&|\band\b)\s*(?:{_TITLE_TOKEN})(?![\w/]))*"
_ISSUER_PROJECT_SCHEDULE = re.compile(r"^Project Holder Status Granted Ownership$", re.I)
_TITLE_NOUN = r"(?:licen[cs]es?|tenements?|leases?|permits?)"
_TITLE_WORDS = r"(?:(?:one|two|three|four|adjacent|contiguous|granted|exploration|mining|retention)\s+){0,6}"
_TITLE_EXTENT = r"(?:(?:northern|southern|eastern|western|northeastern|northwestern|southeastern|southwestern)(?: and )?\s*){0,2}"
_TITLE_SCHEDULE = re.compile(r"^Summary of Tenements for Quarter Ended (\d{1,2} [A-Za-z]+ \d{4}) \(ASX Listing Rule 5\.3\.3\)$", re.I)
_SCHEDULE_ID = re.compile(rf"(?:{_TITLE_TOKEN}|(?:MC|MPL)\s*\d{{1,6}})", re.I)
_SCHEDULE_HEADERS = re.compile(r"^Location\s+Project Name\s+Tenement.*Registered Owner\S*\s+%\s*Interest\s+Status$", re.I)
_ANNUAL_TITLES = re.compile(r"^\(\w\) Schedule of interests in mining tenements$", re.I)
_ANNUAL_TITLE_COLUMNS = re.compile(r"^Location\s+Tenement\s+Percentage held\s*/\s*earning\*?$", re.I)
_ANNUAL_DATE = re.compile(r"\bThe information is current as at (\d{1,2} [A-Za-z]+ \d{4})\.", re.I)
_TITLE_REGION = re.compile(r"^(?:West(?:ern)? Australia|South Australia|New South Wales|Northern Territory|Queensland|Tasmania|Victoria)$", re.I)
_NT_GEMIS_PDF = re.compile(r"https://geoscience\.nt\.gov\.au/gemis/server/api/core/bitstreams/[a-f0-9-]{36}/content")
_NT_TITLE_REPORT = re.compile(r"(?:Partial Relinquishment Report|Group Annual Report|Combined Group Annual and Final Report)", re.I)
_NESTED_STUDY = re.compile(r"(?P<asset>.+) development study within (?P<parent>.+)", re.I)
RESOURCE_FIELDS = {"ore_mt": "ore_mt", "treo_grade_pct": "grade", "contained_treo_kt": "contained_treo_kt"}
QUALIFIED_STOCK_CODE = re.compile(r"[A-Z0-9]{2,6}")
RESOURCE_CELL = re.compile(r"([\d,.]+)\s*(Mt|kt|t|ppm|%|million tonnes)", re.I)
# These labels identify an actual row. Class names elsewhere on a page are not sufficient.
ROW_CLASS = re.compile(
    r"^\s*(?:(?P<mi>measured\s*(?:\+|and|&)\s*indicated)|(?P<inf>inferred)(?!\s*(?:\+|and|&))"
    r"|(?P<total>(?:(?:global|combined|grand)\s+)?total))(?=\s|$)", re.I,
)


def open_inputs(config, docs, *, source_manifest_sha=None):
    files = tuple(config / name for name in (
        "project_tenement_anchors_v1.json", "wa_tenement_bindings_v1.json", "issuer_copy_targets_v1.json",
        "development_milestone_bindings_v16.json", "census_named_study_releases_v1.json",
        "census_historical_study_releases_v1.json", "census_archived_feasibility_results_v1.json",
        "resource_table_geometry_review_v13.json", "census_interpreted_deposits_v2.json", "census_named_sedimentary_hosts_v1.json",
        "census_alternative_study_editions_v1.json", "production_forecast_bindings_v12.json", "census_reported_production_envelopes_v1.json",
        "census_reported_product_shipments_v1.json", "census_published_mine_site_points_v1.json",
        "census_government_title_readback_v1.json", "government_title_editions_v1.json",
        "census_issuer_archive_bounds_v1.json", "issuer_link_discovery_v1.json", "census_estimate_year_bindings_v1.json", "census_native_magnet_groups_v1.json",
        "census_reported_group_lanes_v1.json", "census_referenced_estimate_publications_v1.json", "census_explicit_cutoff_references_v1.json", "census_magnet_resource_summaries_v1.json", "census_original_estimate_citations_v1.json",
        "census_reported_cutoff_table_context_v1.json", "census_complete_oxide_headers_v1.json", "census_dated_absence_witnesses_v1.json", "census_linked_study_sections_v1.json", "census_positioned_exploration_v1.json", "census_resource_scope_sections_v1.json",
        "census_raster_resources_v1.json", "census_raster_oxide_classes_v1.json", "census_paired_cerium_mass_v1.json",
        "census_reported_dytb_endowments_v1.json",
        "census_oxide_label_roles_v1.json", "region_ocr_v1.json",
    )) + (docs / "round_summary_r100.json", docs / "government_title_edition_receipt_v1.json")
    raw = {p.stem: p.read_bytes() for p in files}
    inputs = {key: json.loads(body) for key, body in raw.items()}
    named_studies = inputs["census_named_study_releases_v1"]
    if (named_studies["schema"] != "census-named-study-releases-v1" or source_manifest_sha is not None
            and named_studies["source_manifest_sha256"] != source_manifest_sha):
        raise ValueError("Named study bindings require the frozen source manifest")
    if inputs["census_historical_study_releases_v1"]["schema"] != "census-historical-study-releases-v1":
        raise ValueError("Unexpected historical study binding schema")
    if source_manifest_sha is not None and inputs["census_interpreted_deposits_v2"]["source_manifest_sha256"] != source_manifest_sha:
        raise ValueError("Interpreted deposit bindings require the frozen source manifest")
    pin = inputs["census_government_title_readback_v1"]
    if any(sha256(raw[key]).hexdigest() != pin[field] for key, field in (
            ("government_title_edition_receipt_v1", "frozen_verification_sha256"),
            ("government_title_editions_v1", "frozen_binding_sha256"))):
        raise ValueError("Government title evidence differs from the frozen verification")
    if sha256(raw["issuer_link_discovery_v1"]).hexdigest() != inputs["census_issuer_archive_bounds_v1"]["link_plan_sha256"]:
        raise ValueError("Publisher discovery plan differs from the frozen estimate-date verification")
    pins = {p.name: sha256(raw[p.stem]).hexdigest() for p in files}
    for name in ("source_link_discovery.py", "issuer_publication.py", "resource_statement_binding.py", "table_geometry.py", "census_jorc_tenements.py", "development.py",
                 "census_historical_studies.py", "census_interpreted_deposits.py", "deposit_classification.py", "attribute_batches.py", "exchange_listing.py",
                 "project_scope_evidence.py", "resource_statement_qualifiers.py", "resource_display_layout.py",
                 "census_native_magnet_groups.py", "classified_oxide_mass.py", "census_reported_group_lanes.py",
                 "census_class_section_resources.py", "census_oxide_label_roles.py", "census_resource_compilation.py", "census_combined_resource_grid.py",
                 "census_display_development.py", "census_estimate_dates.py", "census_resource_window.py", "census_scoped_restatements.py",
                 "census_public_disclosures.py", "census_estimate_editions.py", "census_display_oxide_geometry.py",
                 "census_raster_resources.py", "documents.py", "forecast.py", "census_forecast_display.py", "resource_basis.py",
                 "census_published_site_points.py", "census_composition_formulas.py", "derivation_math.py",
                 "resource_statement_text.py"):
        pins[name] = sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
    return inputs, pins


def checked_source_bytes(path, expected):
    body = path.read_bytes()
    if sha256(body).hexdigest() != expected:
        raise ValueError(f"Input fingerprint mismatch: {path}")
    return body


def recovered_tenement_geography(bundle, manifest, store, registry, projects):
    """Build display-only representative points from replayed historical archive editions."""
    if not bundle or not (pin := bundle.get("archived_tenement_plan_sha256")):
        return None
    plan = json.loads(store.read(pin))
    spec = plan["bindings"]
    if plan["schema"] != "census-archived-tenement-plan-v1":
        raise ValueError("Recovered WA archive inputs do not match the pinned tenement plan")
    opened = _recovered_tenement_intakes(plan, store)
    spec = {**spec, "bindings": [row for row in spec["bindings"] if row["layer_sha256"] in opened]}
    editions = defaultdict(list)
    for edition in manifest["editions"]:
        editions[edition["sha256"]].append(edition)
    occupied = {key for key, project in projects.items() if project["entries"].get("coordinates")}
    selected, _ = review_tenement_representatives(spec, manifest, editions, store, registry, occupied, pin)
    return {"cells": [{**row, "project_id": pid, "column_id": axis}
                      for (pid, axis), row in government_point_cells({"selected": selected}).items()]}


def _recovered_tenement_intakes(plan, store):
    observed = set()
    for pin in plan["intake_sha256s"]:
        try:
            receipt = json.loads(store.read(pin))
        except FileNotFoundError:
            continue
        if receipt.get("schema") != RECEIPT_SCHEMA or len(receipt["entries"]) != 1:
            raise ValueError("Expected one archived tenement acquisition per receipt")
        row, = receipt["entries"]
        response = row.get("response") or {}
        if (row["status"] != "FETCHED" or response.get("http_status") != 200
                or response.get("final_url") != row["url"]
                or tenement_publication_url(row["url"]) in {None, "DIRECT"}
                or response.get("sha256") not in plan["bindings"]["layers"]):
            raise ValueError("Unexpected original in the recovered WA archive plan")
        try:
            verify_intake_objects(store, row)
        except FileNotFoundError:
            continue
        observed.add(response["sha256"])
    return observed


def source_anchor(edition, *, page=None, quote="", locator="", published_at="", **metadata):
    if layout_capture := edition.get("display_layout_capture_sha256"):
        metadata.update(layout_capture_sha256=layout_capture, display_capture_sha256=edition["receipt_sha256"])
    if recapture := edition.get("display_recapture_sha256"):
        metadata.update(recovered_source_intake_sha256=recapture, historical_capture_sha256=edition["receipt_sha256"])
    if intake := edition.get("display_disclosure_capture_sha256"):
        metadata.update(intake_sha256=intake, index_intake_sha256=edition["display_disclosure_index_intake_sha256"])
    if archive := edition.get("display_archived_publication_sha256"):
        metadata.update(archived_publication_sha256=archive, **archived_publication_metadata(edition["temporal_decision"]))
    return {"sha256": edition["sha256"], "url": public_source_url(edition["final_url"]) or "",
            "page": page, "quote": quote, "locator": locator, "published_at": published_at,
            "metadata": metadata}


def native_formal_quote(row, survey):
    """Recover a verbatim line only when the original locates it unambiguously."""
    if not row["physical_page"] or not row["raw_value"]:
        return ""
    pages = survey.pages(row["source_sha256"])
    page = int(row["physical_page"])
    if not 0 < page <= len(pages):
        return ""
    token = re.compile(r"(?<![\d.,])" + re.escape(row["raw_value"]) + r"(?![\d.,])")
    matches = [" ".join(line.split()) for line in pages[page - 1].splitlines() if token.search(line)]
    if len(matches) == 1:
        return matches[0]
    bound = [line for line in matches if row["source_row"] and line.casefold().startswith(row["source_row"].casefold())]
    return bound[0] if len(bound) == 1 else ""


def announcement_display_evidence(edition, day):
    recapture = edition.get("display_recapture_sha256") if edition.get("display_announcement_recapture") else None
    url = public_source_url(edition["final_url"]) or public_source_url(edition["url"]) or ""
    proof = {"sha256": edition["sha256"], "url": url, "published_at": day, "locator": "Frozen source manifest",
             "publisher_edition_proofs": [recapture] if recapture else [
                 p["reference_sha256"] for p in edition["temporal_evidence"] if p["kind"] == "PUBLISHER_EDITION_RECORD"
             ],
             "temporal_decision_id": edition["display_recapture_decision_id"] if recapture else edition["temporal_decision"]["decision_id"]}
    if recapture:
        proof["historical_capture_sha256"] = edition["receipt_sha256"]
        proof["locator"] = "Official ASX PDF edition path"
    if capture := edition.get("display_disclosure_capture_sha256"):
        proof.update(intake_sha256=capture, index_intake_sha256=edition["display_disclosure_index_intake_sha256"],
                     locator="Verified public ASX disclosure")
    if capture := edition.get("display_dated_capture_sha256"):
        proof.update(historical_capture_sha256=capture, locator="Verified dated official ASX capture",
                     publisher_edition_proofs=[capture], temporal_decision_id=edition["display_announcement_temporal_decision"]["decision_id"])
    if witness := edition.get("display_announcement_scope"):
        proof.update(page=witness["page"], quote=witness["quote"], scope=witness["scope"])
    if archive := edition.get("display_archived_publication_sha256"):
        proof.update(archived_publication_sha256=archive, locator=witness["locator"], rns_number=witness["rns_number"],
                     scope_locator=witness["scope_locator"], **archived_publication_metadata(edition["temporal_decision"]))
    return proof


def latest_announcement_evidence(pid, editions, publications, archive):
    dated = [(day, row["sha256"], row) for row in editions
             if (day := row.get("display_announcement_day") or publications.get((pid, row["sha256"])))
             and (row["kind"] == "pdf" or row.get("display_archived_publication_sha256"))]
    use = lambda row: (*row[:2], bool(row[2].get("display_disclosure_capture_sha256") or row[2].get("display_dated_capture_sha256")))
    day, _, chosen = max(dated, key=use, default=("", "", None))
    if archive and archive["published_at"] > day:
        day, origin, proof = archive["published_at"], "OFFICIAL_ANNOUNCEMENT_INDEX", archive
    elif chosen:
        origin, proof = "SOURCE_MANIFEST", announcement_display_evidence(chosen, day)
    else:
        return
    return day, origin, proof


def published_dates(sources, survey, timezone, cutoff):
    """Read the dates of approved publisher proofs, keeping acquisition time distinct."""
    seen = {}
    for editions in sources.values():
        for edition in editions:
            receipt = edition["receipt_sha256"]
            if receipt in seen or not any(p["kind"] == "PUBLISHER_EDITION_RECORD" for p in edition["temporal_evidence"]):
                continue
            try:
                proofs = validate_edition_proofs(survey.cas, edition, timezone)
            except (OSError, ValueError):
                seen[receipt] = None
                continue
            days = {p.public_on for p in proofs if p.kind == "PUBLISHER_EDITION_RECORD"}
            seen[receipt] = next(iter(days)) if len(days) == 1 else None
    candidates = defaultdict(set)
    for pid, editions in sources.items():
        for edition in editions:
            if (day := seen.get(edition["receipt_sha256"])) and day <= cutoff:
                candidates[pid, edition["sha256"]].add(day)
    return {key: next(iter(days)) for key, days in candidates.items() if len(days) == 1}


def normalized_title_reference(text):
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def tenement_facts(inputs, registry, editions, survey):
    for row in inputs["project_tenement_anchors_v1"]["entries"]:
        pid, sha = row["project_id"], row["source_sha256"]
        edition, document = editions.get((pid, sha)), survey.document(sha)
        if not edition or document is None:
            continue
        try:
            proof = verify_registered_scope(document, edition, registry[pid], row, "tenements")
        except DocumentError:
            continue
        yield pid, row["name"], source_anchor(edition, page=proof.page, quote=proof.quote, locator=proof.locator)
    for row in inputs["wa_tenement_bindings_v1"]["bindings"]:
        pid, sha, page = row["project_id"], row["issuer_sha256"], row["issuer_page"]
        edition, document = editions.get((pid, sha)), survey.document(sha)
        if not edition or document is None:
            continue
        for first, last in row["issuer_lines"]:
            try:
                quote = " ".join(" ".join(document.locate(page, line=n).text for n in range(first, last + 1)).split())
            except DocumentError:
                continue
            if row["project_marker"].casefold() not in quote.casefold():
                continue
            for title in row["licences"]:
                candidates = re.findall(r"\b[A-Z]{1,4}\s*\d+\s*/\s*\d+\b", quote)
                if normalized_title_reference(title) in {normalized_title_reference(token) for token in candidates}:
                    yield pid, title, source_anchor(edition, page=page, quote=quote,
                                                    locator=f"PDF page {page}, lines {first}-{last}")


def display_temporal(eligibility, edition):
    return eligibility.get(edition.get("display_temporal_key", edition["receipt_sha256"]))


def _scoped_clay_evidence(pin, project, edition, document, temporal, cutoff):
    key, page, quote = edition["source_key"], pin["page"], pin["quote"]
    scope = pin["scope"]
    statement = bind_index_scope(document, key, project, {"scope": scope, "page": page, "quote": quote})
    if not matches_scoped_clay_host(statement.quote, scope):
        return None
    issuer = bind_native_quote(document, key, pin["issuer_page"], pin["issuer_quote"], "DEPOSIT_METHOD_ISSUER")
    owner = re.fullmatch(r"(.+) \(ASX:\s*([A-Z0-9]{3,6})\)", issuer.quote)
    if not owner or owner[2] != project.listing_code:
        return None
    if not same_registered_issuer(owner[1], project.developer):
        return None
    publication = bind_native_quote(document, key, 1, pin["date_token"], "DEPOSIT_METHOD_PUBLICATION_DATE")
    day = reported_calendar_date(publication.quote)
    if (not day or len(day) != 10 or day > cutoff or temporal.publication_date not in {None, day}
            or edition.get("publication_date") not in {None, day}):
        return None
    return source_anchor(
        edition, page=page, quote=statement.quote, locator=statement.locator, published_at=day,
        rule=SCOPED_CLAY_VERSION, decision=19, scope=scope, temporal_decision=temporal.to_dict(),
        issuer=asdict(issuer), publication=asdict(publication), statement_anchor=asdict(statement),
        display_only=True, interpretation="CLAY_HOST_IONIC_NOT_CONFIRMED",
    )


def scoped_clay_facts(bundle, editions, registry, survey, eligible, cutoff):
    """Resolve exact disclosure bindings without passing values to the research store."""
    if not (bundle and (reference := bundle.get("scoped_clay_plan_sha256"))):
        return
    spec = json.loads(survey.cas.read(reference))
    if spec["schema"] != SCOPED_CLAY_VERSION:
        raise ValueError("Unsupported scoped clay host schema")
    for pin in spec["records"]:
        pid, sha = pin["project_id"], pin["source_sha256"]
        project = registry[pid]
        if pin["issuer_page"] not in {1, 2}:
            raise ValueError("Clay host issuer identity requires a cover or introduction")
        for edition in reversed(editions[pid]):
            if edition["sha256"] != sha or edition["kind"] != "pdf" or pid not in edition["project_ids"]:
                continue
            temporal = display_temporal(eligible, edition)
            if not temporal or (temporal.status, temporal.source_sha256, temporal.cutoff) != ("ELIGIBLE", sha, cutoff):
                continue
            if not (document := survey.document(sha)):
                continue
            try:
                proof = _scoped_clay_evidence(pin, project, edition, document, temporal, cutoff)
            except (DocumentError, ValueError):
                continue
            if proof:
                yield pid, APPROVED_LABELS["iac"], proof, {"scope": pin["scope"], "statement_date": proof["published_at"]}
                break


def _project_name(project):
    match = re.sub(r"\s+(?:resource )?scope$", "", project.name.split(" — ")[0], flags=re.I)
    return re.sub(r"\s+(?:Rare Earths?|REE|Critical Minerals?|Mineral Sands|Exploration|Project)\b.*$", "", match, flags=re.I).strip()


def _nested_deposit_witnesses(project, edition, document, temporal, pin):
    registered = _NESTED_STUDY.fullmatch(project.name)
    if not registered or not temporal.publication_date or document.source_sha256 != edition["sha256"]:
        return
    asset, parent = registered["asset"], registered["parent"]
    official = tuple(original_resource_quote(document, pin[key]["page"], pin[key]["quote"])
                     for key in ("scope", "cover"))
    scope, cover = official
    issuer = re.fullmatch(r"(?P<issuer>.+?) \(ASX: (?P<ticker>[A-Z0-9]+)\).+", scope.text) if scope else None
    relationship = (rf"\bfor the {re.escape(asset)} Rare Earths? Project, located within the Company[’']s "
                    rf"100%[- ]\s*owned {re.escape(parent)} Project\b")
    cover_suffix = f" | ASX: {project.listing_code}"
    if (not issuer or issuer["ticker"] != project.listing_code or not same_registered_issuer(issuer["issuer"], project.developer)
            or not re.search(relationship, scope.text, re.I) or not cover or not cover.text.endswith(cover_suffix)
            or reported_calendar_date(cover.text.removesuffix(cover_suffix)) != temporal.publication_date):
        return
    details = {"published_at": temporal.publication_date, "temporal_decision_id": temporal.decision_id,
               "rule": "census-nested-deposit-evidence-v1", "scope": asset,
               "parent_scope": parent, "scope_anchor": asdict(scope), "publication_anchor": asdict(cover)}
    for key in ("tenure", "geology"):
        if not (witness := original_resource_quote(document, pin[key]["page"], pin[key]["quote"])):
            continue
        evidence = source_anchor(edition, page=witness.page, quote=witness.text, locator=witness.locator, **details)
        fields = {"scope": asset, "statement_date": temporal.publication_date}
        if key == "tenure":
            label = rf"The {re.escape(asset)} deposit is located entirely within (?P<licence>{_TITLE_TOKEN})\."
            if match := re.fullmatch(label, witness.text, re.I):
                yield "tenements", match["licence"], "ORIGINAL_TENEMENT_REFERENCE", evidence, fields
        elif matches_scoped_clay_host(witness.text, asset):
            evidence["metadata"].update(decision=19, interpretation="CLAY_HOST_IONIC_NOT_CONFIRMED", display_only=True)
            yield "deposit_type", APPROVED_LABELS["iac"], "INTERPRETED_DEPOSIT_STYLE", evidence, fields


def nested_deposit_facts(project, scoped, survey, qualified, profile):
    """Replay issuer-defined nested asset scope without applying its facts to the parent."""
    for pin in profile.get("nested_deposit_records", ()):
        sha = pin["source_sha256"]
        edition = scoped.get(sha)
        if pin["project_id"] != project.project_id or not edition or edition["project_ids"] != [project.project_id]:
            continue
        temporal = display_temporal(qualified, edition)
        if not temporal or (temporal.status, temporal.source_sha256) != ("ELIGIBLE", sha):
            continue
        if document := survey.document(sha):
            yield from _nested_deposit_witnesses(project, edition, document, temporal, pin)


def _legacy_tenement_references(project, edition, survey, temporal):
    """Recognize exact title IDs only in a clause naming the mapped project."""
    name = _project_name(project)
    if len(name) < 4:
        return
    pattern = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)", re.I)
    for page, native in enumerate(survey.pages(edition["sha256"]), 1):
        lines = native.splitlines()
        for line_no, line in enumerate(lines, 1):
            quote = " ".join(line.split())
            if not pattern.search(quote) or not _TENEMENT_CLAUSE.search(quote):
                continue
            for match in _TENEMENT.finditer(quote):
                text = " ".join(match[0].split())
                if "/" not in text and not re.match(r"^(?:EL|ML|RL|EPM|MDL|MPLA|ELA)\b", text):
                    continue
                proof = source_anchor(edition, page=page, quote=quote, locator=f"PDF page {page}, line {line_no}",
                                      published_at=temporal.publication_date or "", role="ISSUER_REPORTED_TENEMENT",
                                      native_title=re.sub(r"\s+", "", text), temporal_decision_id=temporal.decision_id, rule="census-display-original-facts-v1")
                yield text, proof


def _title_clauses(name):
    alias = rf"(?<!\w){re.escape(name)}(?!\w)"
    direction = r"(?:\b(?:North|South|East|West|Northern|Southern|Eastern|Western)\s+)?"
    entity = rf"{direction}{alias}(?: [\w–-]+){{0,6}}\s+(?:project|prospect|deposit)\b"
    return re.compile(
        rf"(?:{entity}(?:\s+tenements?)?|{alias})\s*\(\s*(?P<parenthetical>{_TITLE_LIST})\s*\)"
        rf"|{entity}(?:\s+tenements?\s+(?:comprises?|consists? of)|"
        rf"\s+(?:comprises?|consists? of|is (?:located|situated) (?:(?:predominantly|mostly|partly) )?(?:within|on))\s+{_TITLE_WORDS}{_TITLE_NOUN})"
        rf"\s+(?P<direct>{_TITLE_LIST})(?:\s+while\s+the\s+{_TITLE_EXTENT}(?:extremities|portions)\s+extend\s+in\s*to\s+"
        rf"(?P<extension>{_TITLE_LIST}))?"
        rf"|(?P<host>{_TITLE_TOKEN})\s+which hosts\s+the\s+{entity}"
        rf"|\bthe company (?:announced that it had|has) acquired\s+{_TITLE_WORDS}{_TITLE_NOUN}\s+"
        rf"(?P<acquired>{_TITLE_LIST})(?:\s+that (?:cover|are located) [^().;]{{1,110}})?\s*"
        rf"\(\s*the\s+{entity}\s*\)", re.I,
    )


def _scoped_tenement_literals(document, project):
    name = _project_name(project)
    if not document or len(name) < 4:
        return
    detail = project.name.partition(" — ")[2].casefold()
    narrow = detail.removesuffix(" resource scope") if detail.endswith(" resource scope") else ""
    if narrow and not _TITLE_ID.fullmatch(narrow):
        return
    clauses = _title_clauses(name)
    for page, native in enumerate(document.pages, 1):
        if name.casefold() not in native.casefold():
            continue
        lines = native.splitlines()
        for index, line in enumerate(lines):
            if name.casefold() not in line.casefold():
                continue
            window = " ".join(" ".join(part.split()) for part in lines[max(index - 1, 0):index + 3])
            for claim in clauses.finditer(window):
                quote = original_resource_quote(document, page, claim[0])
                if not quote:
                    continue
                for members in filter(None, claim.groups()):
                    for title in _TITLE_ID.finditer(members):
                        if not narrow or normalized_title_reference(title[0]) == normalized_title_reference(narrow):
                            yield title[0], quote


def filed_report_title_cover(document, project, edition):
    """Read the historical title list named on an authenticated government report cover."""
    if document is None or not _NT_GEMIS_PDF.fullmatch(edition["final_url"]):
        return
    name, _, qualifier = project.name.partition(" — ")
    registry_titles = {normalized_title_reference(token[0]) for token in _TITLE_ID.finditer(qualifier)}
    if not registry_titles:
        return
    for page, native in enumerate(document.pages[:2], 1):
        lines = [" ".join(line.split()) for line in native.splitlines() if line.strip()]
        holders = [line for line in lines if line.startswith("Title Holder:") and
                   normalized_title_reference(line.partition(":")[2]) == normalized_title_reference(project.developer)]
        if len(holders) != 1 or not (holder := original_resource_quote(document, page, holders[0])):
            continue
        for title, report_type, raw in zip(lines, lines[1:], lines[2:]):
            if (title.casefold() != name.casefold() or not _NT_TITLE_REPORT.fullmatch(report_type)
                    or not re.fullmatch(_TITLE_LIST, raw, re.I)):
                continue
            ids = {normalized_title_reference(m[0]): m[0] for m in _TITLE_ID.finditer(raw)}
            if ids.keys() == registry_titles and (quote := original_resource_quote(document, page, f"{title} {report_type} {raw}")):
                for identity, literal in sorted(ids.items()):
                    yield identity, literal, quote, holder


def _title_schedule_date(text, cutoff):
    if found := _TITLE_SCHEDULE.fullmatch(" ".join(text.split())):
        try:
            day = reported_calendar_date(found[1])
        except ValueError:
            return None
        return day if len(day) == 10 and day <= cutoff else None


def _scheduled_title_literals(document, project, state_names, cutoff):
    if not document or not state_names or " — " in project.name:
        return
    name = _project_name(project).casefold()
    states = {state.casefold() for state in state_names}
    for page, native in enumerate(document.pages, 1):
        lines = native.splitlines()
        for n, text in enumerate(lines):
            if not (day := _title_schedule_date(text, cutoff)):
                continue
            header = next((i for i in range(n + 1, min(n + 5, len(lines)))
                           if _SCHEDULE_HEADERS.fullmatch(" ".join(lines[i].split()))), None)
            if header is not None:
                yield from _title_schedule_rows(document, page, lines[header + 1:], name, states, day)


def _title_schedule_rows(document, page, lines, name, states, day):
    for raw in lines:
        if not raw.strip():
            break
        fields = re.split(r"\s{2,}", raw.strip())
        if len(fields) != 7 or fields[0].casefold() not in states or fields[1].casefold() != name:
            continue
        title, status = fields[2], fields[-1]
        if status.casefold() not in {"current", "live", "granted"} or not _SCHEDULE_ID.fullmatch(title):
            continue
        if quote := original_resource_quote(document, page, " ".join(fields)):
            yield title, quote, day, status


def _annual_title_date(document, latest):
    matches = []
    for page, native in enumerate(document.pages, 1):
        if "ASX ADDITIONAL INFORMATION" not in native.upper():
            continue
        for found in _ANNUAL_DATE.finditer(" ".join(native.split())):
            try:
                day = reported_calendar_date(found[1])
            except ValueError:
                continue
            if len(day) == 10 and day <= latest and (original := original_resource_quote(document, page, found[0])):
                matches.append((day, original))
    return matches[0] if len(matches) == 1 else None


def _annual_section_rows(document, date_page):
    for page in range(date_page, len(document.pages) + 1):
        visible = document.pages[page - 1]
        if "ASX ADDITIONAL INFORMATION" not in visible.upper():
            continue
        lines = tuple(visible.splitlines())
        for i, text in enumerate(lines):
            if not _ANNUAL_TITLES.fullmatch(text.strip()):
                continue
            header = next((j for j in range(i + 1, min(i + 6, len(lines)))
                           if _ANNUAL_TITLE_COLUMNS.fullmatch(" ".join(lines[j].split()))), None)
            if header is not None:
                yield page, lines[header + 1:]


def _annual_rows_by_region(rows, states):
    active = False
    for text in rows:
        raw = text.strip()
        if _TITLE_REGION.fullmatch(raw):
            state = raw.casefold().replace("west australia", "western australia")
            active = state in states
        elif active and (fields := re.split(r"\s{2,}", raw)) and len(fields) == 3:
            yield raw, fields


def _annual_title_literals(document, project, state_names, temporal):
    code = project.listing_code or ""
    detail = project.name.partition(" — ")[2]
    if not document or not code or detail and detail.casefold() != code.casefold():
        return
    limit = min(temporal.cutoff, temporal.publication_date or temporal.cutoff)
    if not (dated := _annual_title_date(document, limit)):
        return
    day, date_proof = dated
    issuer = re.compile(rf"^{re.escape(code)}\s+\d+(?:\.\d+)?%\s*[-–]\s*(?P<status>Granted|Current|Live)$", re.I)
    name = _project_name(project).casefold()
    for page, rows in _annual_section_rows(document, date_proof.page):
        for raw, (title_name, printed_project, ownership) in _annual_rows_by_region(rows, {s.casefold() for s in state_names}):
            title = re.split(r"\s+[-–]\s+", title_name, maxsplit=1)[0]
            status = issuer.fullmatch(ownership)
            if (printed_project.casefold() == name and _TITLE_ID.fullmatch(title) and status
                    and (quote := original_resource_quote(document, page, raw))):
                yield title, quote, day, status["status"], date_proof


def _granted_project_titles(document, project, edition, temporal):
    if document is None or not temporal.publication_date:
        return
    names = {name.casefold() for name in index_scope_aliases(project)}
    for page, native in enumerate(document.pages, 1):
        lines = tuple(native.splitlines())
        for index, text in enumerate(lines[1:-1], 1):
            if (not _ISSUER_PROJECT_SCHEDULE.fullmatch(" ".join(text.split()))
                    or lines[index - 1].strip().casefold() != "tenement"
                    or lines[index + 1].strip().casefold() != "number"):
                continue
            heading = tuple(original_line_span(lines, n + 1, page).to_dict() for n in (index - 1, index, index + 1))
            for line in lines[index + 2:]:
                if not line.strip():
                    continue
                columns = re.split(r"\s{2,}", line.strip())
                if len(columns) != 6:
                    break
                project_name, title, holder, status, printed_date, interest = columns
                if (project_name.casefold() not in names or not _TITLE_ID.fullmatch(title)
                        or status.casefold() != "granted" or not re.fullmatch(r"\d+(?:\.\d+)?%", interest)
                        or not re.fullmatch(r"\d{1,2}\s+[A-Za-z]{3,9}\s+(?:\d{2}|\d{4})", printed_date)):
                    continue
                quote = original_resource_quote(document, page, " ".join(columns))
                if quote:
                    yield title, source_anchor(
                        edition, page=page, quote=quote.text, locator=quote.locator, header_anchors=heading,
                        published_at=temporal.publication_date, role="ISSUER_REPORTED_TENEMENT_AS_OF_SCHEDULE",
                        native_title=normalized_title_reference(title), temporal_decision_id=temporal.decision_id,
                        binding_publisher_scope=project_name, holder=holder, reported_status=status,
                        raw_grant_date=printed_date, issuer_interest=interest, rule="census-issuer-granted-title-schedule-v1",
                    )


_ISSUER_OWNED_TITLE = re.compile(rf"\b(?P<interest>\d+(?:\.\d+)?%)[ -]+owned\s+(?P<title>{_TITLE_TOKEN})\b", re.I)
_ISSUER_SECTION_END = re.compile(r"^(?:.{3,100}\s+Project|Corporate|Financial Summary|Overview)$", re.I)


def _issuer_section_titles(document, edition, temporal):
    witness = edition.get("display_announcement_scope") or {}
    start = witness.get("printed_section_name")
    physical = witness.get("page")
    if document is None or not start or not physical or not temporal.publication_date:
        return
    lines = tuple(line.strip() for line in document.pages[physical - 1].splitlines() if line.strip())
    opening = [index for index, line in enumerate(lines) if " ".join(line.split()) == start]
    if len(opening) != 1:
        return
    first, = opening
    stop = next((i for i in range(first + 1, len(lines)) if _ISSUER_SECTION_END.fullmatch(lines[i])), None)
    if stop is None:
        return
    section = " ".join(lines[first + 1:stop])
    for match in _ISSUER_OWNED_TITLE.finditer(section):
        quote = " ".join(match[0].split())
        try:
            anchors = bind_project_section(document, edition["source_key"], physical, start=start, end=lines[stop],
                                           subject=start, quote=quote)
        except DocumentError:
            continue
        title = match["title"]
        yield title, source_anchor(edition, page=physical, quote=quote, locator=anchors[1].locator,
                                   published_at=temporal.publication_date, role="ISSUER_REPORTED_TENEMENT",
                                   native_title=normalized_title_reference(title), temporal_decision_id=temporal.decision_id,
                                   issuer_interest=match["interest"], registry_project_name=witness["registry_project_name"],
                                   section_anchors=[anchor.to_dict() for anchor in anchors],
                                   rule="census-issuer-named-section-title-v1")


def tenement_references(project, editions, survey, qualified, *, state_names=()):
    """Read existing exact links, then explicit title clauses from eligible original pages."""
    checked = [(edition, time) for edition in editions.values()
               if (time := display_temporal(qualified, edition)) and time.status == "ELIGIBLE"]
    original = [fact for edition, time in checked for fact in _legacy_tenement_references(project, edition, survey, time)]
    if original:
        yield from original
        return
    for edition, time in checked:
        for item in edition.get("display_archived_rns_tenements", ()):
            title = item["title"]
            yield title, source_anchor(edition, quote=item["quote"], locator=item["locator"],
                published_at=time.publication_date, role="ISSUER_REPORTED_TENEMENT", native_title=normalized_title_reference(title),
                deposit_scope=item["deposit"], schedule_date=time.publication_date, temporal_decision_id=time.decision_id,
                rule="census-archived-rns-jorc-tenure-v1")
        document = survey.document(edition["sha256"])
        for identity, title, quote, holder in filed_report_title_cover(document, project, edition):
            proof = source_anchor(edition, page=quote.page, quote=quote.text, locator=quote.locator,
                                  published_at=time.publication_date or "", role="HISTORICAL_ISSUER_REPORTED_TENEMENT",
                                  native_title=identity, holder_anchor={"quote": holder.text, "locator": holder.locator},
                                  temporal_decision_id=time.decision_id, rule="census-nt-filed-title-cover-v1")
            yield title, proof
        for title, quote in _scoped_tenement_literals(document, project):
            proof = source_anchor(edition, page=quote.page, quote=quote.text, locator=quote.locator,
                                  published_at=time.publication_date or "", role="ISSUER_REPORTED_TENEMENT",
                                  native_title=normalized_title_reference(title), temporal_decision_id=time.decision_id,
                                  rule="census-title-clause-v1")
            yield title, proof
        for title, quote, scope, section, heading in jorc_report_title_facts(document, edition, project):
            yield title, source_anchor(edition, page=quote.physical_page, quote=quote.text, locator=quote.locator,
                                       published_at=time.publication_date or "", role="ISSUER_REPORTED_TENEMENT",
                                       native_title=normalized_title_reference(title), temporal_decision_id=time.decision_id,
                                       project_scope=scope.to_dict(), section=section.to_dict(), commentary_heading=heading.to_dict(),
                                       rule="census-jorc-exploration-tenure-v1")
        yield from _granted_project_titles(document, project, edition, time)
        yield from _issuer_section_titles(document, edition, time)
        for title, day, quote, meta in (*quarterly_issuer_title_rows(document, project, time),
                                        *historical_issuer_title_rows(document, project, time, state_names)):
            yield title, source_anchor(edition, page=quote.page, quote=quote.text, locator=quote.locator,
                published_at=time.publication_date or "", native_title=normalized_title_reference(title), schedule_date=day,
                temporal_decision_id=time.decision_id, rule="census-issuer-title-register-v1", **meta)
        if state_names:
            for title, quote, day, status in _scheduled_title_literals(document, project, state_names, time.cutoff):
                proof = source_anchor(edition, page=quote.page, quote=quote.text, locator=quote.locator,
                                      published_at=time.publication_date or "", role="ISSUER_REPORTED_TENEMENT_AS_OF_SCHEDULE",
                                      native_title=normalized_title_reference(title), temporal_decision_id=time.decision_id,
                                      schedule_date=day, reported_status=status, rule="census-quarterly-title-schedule-v1")
                yield title, proof
            for title, quote, day, status, date_proof in _annual_title_literals(document, project, state_names, time):
                proof = source_anchor(edition, page=quote.page, quote=quote.text, locator=quote.locator,
                                      published_at=time.publication_date or "", role="ISSUER_REPORTED_TENEMENT_AS_OF_SCHEDULE",
                                      native_title=normalized_title_reference(title), temporal_decision_id=time.decision_id,
                                      schedule_date=day, date_anchor={"page":date_proof.page,"quote":date_proof.text,"locator":date_proof.locator},
                                      reported_status=status, rule="census-annual-listed-title-schedule-v1")
                yield title, proof


def configured_websites(inputs, registry):
    for row in inputs["issuer_copy_targets_v1"]:
        project = registry[row["project_id"]]
        url = public_source_url(row["issuer_locator"])
        if url and project.developer and normalized_title_reference(project.developer) == normalized_title_reference(row["issuer"]):
            yield project.project_id, url, {"locator": "issuer_copy_targets_v1.json", "url": url,
                                           "metadata": {"issuer": row["issuer"], "role": "REGISTERED_ISSUER_REFERENCE"}}


def study_facts(inputs, editions, registry, survey, timezone, cutoff):
    spec = inputs["development_milestone_bindings_v16"]
    named = inputs.get("census_named_study_releases_v1", {})
    branches = (("bindings", spec["bindings"]), ("publication_milestone_bindings", spec["publication_milestone_bindings"]),
                ("named_study", named.get("bindings", ())))
    for branch, rows in branches:
        named_study = branch == "named_study"
        for row in rows:
            pid, sha, stage = row["project_id"], row["source_sha256"], row["stage"]
            if stage not in STUDY_STAGES and stage != "MRE":
                continue
            edition, document = editions.get((pid, sha)), survey.document(sha)
            if not edition or document is None or edition["receipt_sha256"] != row["receipt_sha256"]:
                continue
            if named_study and (edition["project_ids"] != [pid] or row.get("event_date_source") != "SAME_ISSUER_NOTICE"
                                or row.get("event_date_role") != STUDY_RESULTS_RELEASED):
                continue
            try:
                restored, proofs = display_edition_proofs(edition, inputs, survey, timezone)
                if not restored:
                    continue
                if branch == "publication_milestone_bindings":
                    published, _, anchors, decision = read_publication_milestone(row, restored, document, proofs, cutoff)
                    event, date_role = published, "PUBLICATION_UPPER_BOUND"
                else:
                    state, _, _, event, _, published, anchors, decision = read_milestone_evidence(
                        row, restored, document, proofs, cutoff, named_study=named_study,
                    )
                    if state not in {"COMPLETED", STUDY_RESULTS_RELEASED}:
                        continue
                    date_role = "PUBLICATION_UPPER_BOUND" if state == STUDY_RESULTS_RELEASED else "COMPLETED_EVENT_DATE"
                    event = event or published if state == STUDY_RESULTS_RELEASED else event
            except (OSError, ValueError, DocumentError):
                continue
            if decision.status == "ELIGIBLE" and event:
                first = anchors[0]
                if restored["receipt_sha256"] != edition["receipt_sha256"]:
                    edition = {**edition, "display_recapture_sha256": restored["receipt_sha256"]}
                evidence = source_anchor(edition, page=first.page, quote=first.quote, locator=first.locator,
                                         published_at=published or decision.publication_date or "",
                                         temporal_decision_id=decision.decision_id)
                if named_study:
                    evidence["metadata"]["scope_anchor"] = anchors[1].to_dict()
                    evidence["metadata"]["announcement_anchor"] = anchors[2].to_dict()
                yield pid, stage, event, date_role, row["scope"], evidence
    for case, edition, scope, proof in historical_study_facts(
        inputs["census_historical_study_releases_v1"]["bindings"], editions, registry, survey, timezone, cutoff,
    ):
        statement = proof["statement"]
        rebound = {**edition, "display_recapture_sha256": case["notice"]["intake_sha256"]}
        evidence = source_anchor(rebound, page=statement["page"], quote=statement["quote"], locator=statement["locator"],
                                 published_at=proof["published_at"], **proof["metadata"])
        yield case["project_id"], case["stage"], proof["published_at"], "PUBLICATION_UPPER_BOUND", scope, evidence
    yield from cited_study_facts(inputs["census_historical_study_releases_v1"].get("cited_releases", ()),
                                registry, survey, timezone, cutoff)
    yield from reported_study_facts(inputs["census_historical_study_releases_v1"].get("reported_results", ()),
                                   registry, survey, timezone, cutoff)
    yield from archived_feasibility_facts(inputs.get("census_archived_feasibility_results_v1", {}),
                                          registry, survey, cutoff)


def recovered_exploration_edition(edition, intake_sha, store, timezone):
    """Rebind an exact restored copy through the same dated official announcement URL."""
    locator = edition["final_url"]
    if not intake_sha or not is_dated_asx_pdf(locator):
        return None, ()
    intake = json.loads(store.read(intake_sha))
    if intake["schema"] != RECEIPT_SCHEMA:
        raise ValueError("Recovery requires a pinned public source intake receipt")
    rows = [row for row in intake["entries"] if row["url"] == locator and row["status"] == "FETCHED"]
    if len(rows) != 1:
        return None, ()
    row = rows[0]
    capture = row["response"]
    if (capture["sha256"] != edition["sha256"] or capture["final_url"] != locator
            or capture["http_status"] != 200 or capture["response_mime"] != "application/pdf"):
        return None, ()
    verify_intake_objects(store, row)
    # The recapture has its own receipt and clock. The immutable ASX date supplies publisher time.
    rebound = {**edition, "url": locator, "receipt_sha256": intake_sha, "acquired_at": capture["at"], "reacquired_at": None}
    witness = {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH",
               "source_sha256": edition["sha256"], "capture_sha256": intake_sha}
    proof = verify_publisher_edition(witness, receipt={"requested_url": row["url"], "final_url": capture["final_url"]},
                                    edition=rebound, timezone=timezone, reference_sha=intake_sha)
    return rebound, (proof,)


def restored_display_edition(edition, intakes, store, timezone):
    """Try each independently pinned receipt for this exact frozen PDF."""
    for intake_sha in intakes:
        rebound, proofs = recovered_exploration_edition(edition, intake_sha, store, timezone)
        if rebound:
            return rebound, proofs
    return None, ()


def display_edition_proofs(edition, inputs, survey, timezone):
    try:
        return edition, validate_edition_proofs(survey.cas, edition, timezone)
    except FileNotFoundError:
        return restored_display_edition(edition, inputs.get("recovery_intake_sha256s", ()), survey.cas, timezone)


def exploration_facts(inputs, editions, survey, timezone, cutoff):
    for row in inputs["development_milestone_bindings_v16"]["exploration_bindings"]:
        pid, sha = row["project_id"], row["source_sha256"]
        edition = editions.get((pid, sha))
        if not edition or edition["receipt_sha256"] != row["receipt_sha256"]:
            continue
        document = survey.document(sha)
        if not document:
            continue
        try:
            recovered, proofs = display_edition_proofs(edition, inputs, survey, timezone)
            if not recovered:
                continue
            event, token, publication, anchors, decision = read_exploration_evidence(row, recovered, document, proofs, cutoff)
        except (OSError, ValueError):
            continue
        if decision.status == "ELIGIBLE":
            first = anchors[0]
            proof = source_anchor(edition, page=first.page, quote=first.quote, locator=first.locator,
                                  published_at=publication, temporal_decision_id=decision.decision_id)
            if recovered["receipt_sha256"] != edition["receipt_sha256"]:
                proof["metadata"].update(recovered_source_intake_sha256=recovered["receipt_sha256"],
                                         historical_capture_sha256=edition["receipt_sha256"])
            yield pid, event, token, row["scope"], proof


def _number(s):
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None


def _same_literal(text, token, unit):
    return bool(re.search(r"(?<![\d,.])" + re.escape(token) + r"(?![\d,.])", text)) and bool(unit)


def reported_resource_row_category(line):
    if match := ROW_CLASS.match(line):
        return {"mi": "MEASURED_INDICATED_TOTAL", "inf": "INFERRED_ONLY", "total": "TOTAL"}[match.lastgroup]
    return ""


def _reviewed_resource_rows(inputs):
    return {(case["project_id"], row["column_id"], row["value"]): row
            for case in inputs["round_summary_r100"]["display_coverage"]["target_projects"]
            for row in case.get("core_display", ()) if row["column_id"] in RESOURCE_FIELDS}


def _reviewed_layout_edition(case, by_capture, scoped_editions, survey):
    capture = case["capture_sha256"]
    if edition := by_capture.get(capture):
        return edition, edition
    frozen = survey.editions_by_capture.get(capture)
    if not frozen or not survey.research_timezone:
        return None, None
    current = scoped_editions.get(frozen["sha256"])
    if (not current or current["sha256"] != frozen["sha256"] or current["final_url"] != frozen["final_url"]
            or current["temporal_decision"]["status"] != "ELIGIBLE"
            or case["project_id"] not in current["project_ids"]):
        return None, None
    try:
        proven = validate_edition_proofs(survey.cas, frozen, survey.research_timezone)
    except (OSError, ValueError):
        return None, None
    if not proven:
        return None, None
    return frozen, {**current, "display_layout_capture_sha256": capture}


def reviewed_resource_layouts(inputs, project, scoped_editions, survey):
    """Replay the frozen Project-to-table bindings against the available original editions."""
    by_capture = {e["receipt_sha256"]: e for e in scoped_editions.values()}
    source_spec = inputs["resource_table_geometry_review_v13"]
    for case in source_spec["layout_cases"]:
        if case["project_id"] != project.project_id:
            continue
        original, edition = _reviewed_layout_edition(case, by_capture, scoped_editions, survey)
        if not original or not survey.cas.path(original["sha256"]).is_file():
            continue
        try:
            records = reviewed_layout_records([case], editions={case["capture_sha256"]: original},
                                              projects={project.project_id: project}, content=survey.cas, cache=survey.cache)
        except (OSError, ValueError):
            continue
        for record in records:
            yield edition, record


def _reviewed_layout_facts(inputs, project, targets, scoped_editions, survey, publications):
    for edition, record in reviewed_resource_layouts(inputs, project, scoped_editions, survey):
        key = next((k for k in targets if RESOURCE_FIELDS[k] == record["variable"]), None)
        if key is None:
            continue
        value, native, unit = targets[key], record["value_anchor"]["text"], record["native_unit"]
        printed = RESOURCE_CELL.fullmatch(value)
        if not printed or printed[2] != unit or native != printed[1]:
            continue
        proof = source_anchor(edition, page=record["physical_page"], quote=record["row_anchor"]["text"],
                              locator=record["value_anchor"]["locator"],
                              published_at=publications.get((project.project_id, edition["sha256"]), ""),
                              header=record["header_anchor"], material=record["display_context"]["material_basis"])
        yield key, value, native, unit, reported_resource_row_category(record["row_anchor"]["text"]), proof, record["display_scope"]


def resource_facts(inputs, pid, pending, scoped_editions, survey, project, publications):
    """Recover already displayed quantities by anchor, then by a physically bound native table."""
    claims = _reviewed_resource_rows(inputs)
    yielded = set()
    for legacy, value in pending.items():
        match = RESOURCE_CELL.fullmatch(value)
        if not match:
            continue
        claim = claims.get((pid, legacy, value))
        if not claim:
            continue
        sha, page = claim["sha256"], claim["page"]
        edition = scoped_editions.get(sha)
        document = survey.document(sha)
        linked = re.match(r"PDF page \d+, line (\d+)", claim["locator"])
        if not edition or not document or not linked:
            continue
        try:
            line = document.locate(page, line=int(linked[1])).text
        except DocumentError:
            continue
        token, unit = match.groups()
        if _same_literal(line, token, unit):
            evidence = source_anchor(edition, page=page, quote=" ".join(line.split()), locator=claim["locator"],
                                     published_at=publications.get((pid, sha), ""), basis=claim.get("material", ""))
            yielded.add(legacy)
            yield legacy, value, token, unit, reported_resource_row_category(line), evidence, ""
    targets = {key: value for key, value in pending.items() if key not in yielded}
    for hit in _reviewed_layout_facts(inputs, project, targets, scoped_editions, survey, publications):
        if hit[0] not in yielded:
            yielded.add(hit[0])
            yield hit
    targets = {key: (value, RESOURCE_CELL.fullmatch(value)) for key, value in targets.items() if key not in yielded}
    hits = defaultdict(list)
    for sha, edition in scoped_editions.items():
        if not targets or edition["kind"] != "pdf" or not survey.cas.path(sha).is_file():
            continue
        document = survey.document(sha)
        if not document:
            continue
        for row in survey.native_rows(sha):
            quote = document.locate(row.physical_page, line=row.row_line).text
            category = reported_resource_row_category(quote)
            for legacy, (value, match) in targets.items():
                if not match:
                    continue
                for item in row.cells:
                    if (item.variable != RESOURCE_FIELDS[legacy] or not item.unit
                            or item.unit.casefold() != {"million tonnes": "mt"}.get(match[2].casefold(), match[2].casefold())
                            or _number(item.value.text) != _number(match[1]) or _number(match[1]) is None):
                        continue
                    scope = registered_resource_scope({"caption_anchors": [a.to_dict() for a in item.caption]}, project)
                    if scope is None:
                        continue
                    evidence = source_anchor(edition, page=row.physical_page, quote=" ".join(quote.split()),
                                             locator=item.value.locator, published_at=publications.get((pid, sha), ""),
                                             table=" ".join(a.text for a in item.caption), chemistry=item.chemical_basis)
                    hits[legacy].append((legacy, value, item.value.text, item.unit, category, evidence, scope.text))
    for candidates in hits.values():
        # Multiple matching rows with different scopes or JORC classifications stay in legacy review.
        if len({(row[4], row[6], row[5]["metadata"]["chemistry"]) for row in candidates}) == 1:
            yield max(candidates, key=lambda row: (row[5]["published_at"], row[5]["sha256"], row[5]["locator"]))


def evidence_timezone(manifest):
    return ZoneInfo(manifest["timezone"])
