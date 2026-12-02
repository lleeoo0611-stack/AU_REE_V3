"""Project source-bound display facts from the current, exact Census input cohort."""

from collections import defaultdict
from hashlib import sha256
from urllib.parse import urlsplit
import json
import re

from .census_display_evidence import restored_display_edition, source_anchor
from .census_metadata import public_source_url
from .contracts import ContractViolation, canonical_json
from .contracts.temporal import evaluate_temporal
from .development import STUDY_STAGES
from .documents import DocumentError
from .exchange_listing import canonical_issuer_name
from .issuer_status import discover_named_project_witnesses
from .native_table_discovery import is_measured_indicated_label
from .project_attributes import validate_attribute_cell
from .resource_statement_qualifiers import bind_statement_qualifiers
from .resource_statement_text import registered_resource_scope
from .resource_table_binding import layout_line_spans
from .sources import validate_edition_proofs


_METHOD = "census-display-original-facts-v1"
_STUDY_ROLES = {"COMPLETED", "STUDY_RESULTS_RELEASED"}
_WEBSITE = re.compile(r"(?<![@.\w/])(?:https?://|www\.)[a-z\d.-]+\.[a-z]{2,}(?=\s|[/:.,;)\]]|$)", re.I)
_TENEMENT = re.compile(r"\b(?:EL|E|ML|M|RL|PL|P|EPM|MDL|ELA|MPLA)\s*\d{1,5}(?:\s*/\s*\d{1,6})?\b")
_TENEMENT_CLAUSE = re.compile(r"\b(?:tenements?|licen[cs]e[sd]?)\b", re.I)
_DATE = r"(?:(?:Q[1-4]|H[12]|early|mid|late)[ -]?)?20\d{2}"
_START = re.compile(
    rf"\b(?:(?:first (?:commercial )?(?:production|products? produced)|"
    rf"project production commencement)\s*(?:[:–—-]|(?:targeted|expected|scheduled|planned)(?:\s+(?:in|for))?)"
    rf"\s*(?P<after>{_DATE}(?:\s*/\s*{_DATE})?)|(?P<before>{_DATE})\s*\(start of production\))\b",
    re.I,
)
_CLASSES = (
    (re.compile(r"(?:(?:ALL|Total) )?Inferred", re.I), "INFERRED_ONLY", "inf"),
    (re.compile(r"(?:(?:Grand|Combined|Global) )?Total", re.I), "TOTAL", None),
)
_OXIDES = frozenset("la2o3 ceo2 pr6o11 nd2o3 sm2o3 eu2o3 gd2o3 tb4o7 dy2o3 ho2o3 er2o3 tm2o3 yb2o3 lu2o3 y2o3".split())
_FIELDS = {"ore_mt": "ore_mt", "grade": "treo_grade", "contained_treo_kt": "treo_kt"}
_UNITS = {"ore_mt": {"mt"}, "grade": {"ppm", "%"}, "contained_treo_kt": {"kt"}}


def _plain(value):
    return " ".join(value.split())


def _key(value):
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _issuer_matches(name, host):
    words = canonical_issuer_name(name).split()
    core = [word for word in words if word not in {"limited", "ltd", "nl", "pty", "plc", "resources", "metals", "mines", "minerals",
                                                 "technology", "corporation", "rare", "earths"}]
    label = host.removeprefix("www.").split(".", 1)[0].lower()
    return bool(core and len(label) >= 3 and (
        label == _key("".join(words)) or label.endswith("ltd") and label[:-3] == _key("".join(core))
        or any(len(_key(word)) >= 3 and label.startswith(_key(word)) for word in core)
    ))


def exact_display_editions(editions, survey, timezone, cutoff):
    """Verify immutable source bytes and temporal proof once for the display batch."""
    checked = {}
    for group in editions.values():
        for edition in group:
            capture, digest = edition["receipt_sha256"], edition["sha256"]
            if capture in checked or edition["kind"] != "pdf" or not survey.cas.path(digest).is_file():
                continue
            try:
                proofs = validate_edition_proofs(survey.cas, edition, timezone)
                temporal = evaluate_temporal(source_sha256=digest, cutoff=cutoff, publication_date=edition["publication_date"],
                                             observation_role="DOCUMENT",
                                             acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs)
            except (OSError, ValueError, TypeError):
                continue
            if temporal.status == "ELIGIBLE":
                checked[capture] = temporal
    return checked


def recovered_display_editions(editions, survey, timezone, cutoff, qualified, intakes):
    """Apply the Temporal Gate to restored copies without changing frozen editions."""
    checked = {}
    if not intakes:
        return checked
    for edition in (e for group in editions.values() for e in group):
        receipt, digest = edition["receipt_sha256"], edition["sha256"]
        if receipt in qualified or receipt in checked or edition["kind"] != "pdf" or not survey.cas.path(digest).is_file():
            continue
        try:
            restored, proofs = restored_display_edition(edition, intakes, survey.cas, timezone)
            if not restored:
                continue
            temporal = evaluate_temporal(source_sha256=digest, cutoff=cutoff,
                                         publication_date=edition["publication_date"] or proofs[0].public_on,
                                         observation_role="DOCUMENT", acquired_at=restored["acquired_at"], evidence=proofs)
        except (OSError, ValueError, TypeError):
            continue
        if temporal.status == "ELIGIBLE":
            checked[receipt] = restored["receipt_sha256"], temporal
    return checked


def display_editions(sources, publications, survey, registry, timezone, cutoff, intakes):
    """Join per-edition recapture proofs to the display view only."""
    qualified = exact_display_editions(sources, survey, timezone, cutoff)
    recovered = recovered_display_editions(sources, survey, timezone, cutoff, qualified, intakes)
    for receipt, (_, temporal) in recovered.items():
        qualified[receipt] = temporal
    view = defaultdict(list)
    for pid, editions in sources.items():
        for edition in editions:
            if restored := recovered.get(edition["receipt_sha256"]):
                reference, temporal = restored
                edition = {**edition, "display_recapture_sha256": reference,
                           "display_recapture_decision_id": temporal.decision_id}
                witness = None
                if len(edition["project_ids"]) > 1 and (doc := survey.document(edition["sha256"])):
                    witness = next(discover_named_project_witnesses(doc, edition["source_key"], registry[pid]), None)
                key = pid, edition["sha256"]
                agreed_date = publications.get(key, temporal.publication_date) == temporal.publication_date
                if agreed_date and (len(edition["project_ids"]) == 1 or witness):
                    edition["display_announcement_recapture"] = True
                    edition["display_announcement_scope"] = witness
                    publications.setdefault(key, temporal.publication_date)
            view[pid].append(edition)
    return view, qualified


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


def issuer_websites(project, edition, survey, temporal):
    """Bind a corporate domain printed by a matching legal entity in the issuer document."""
    name = canonical_issuer_name(project.developer)
    if not name or " & " in name:
        return
    name = name.removesuffix(" ltd").removesuffix(" nl").removesuffix(" plc")
    if len(name) < 3:
        return
    # Allow an omitted legal suffix; issuer name and corporate site must both be in the cover.
    pattern = re.compile(r"(?<!\w)" + r"[\s.,]+".join(map(re.escape, name.split())) + r"(?!\w)", re.I)
    for page, native in enumerate(survey.pages(edition["sha256"])[:3], 1):
        lines = [_plain(line) for line in native.splitlines()]
        issuer = next((line for line in lines if pattern.search(line)), "")
        if not issuer:
            continue
        for line_no, line in enumerate(lines, 1):
            for match in _WEBSITE.finditer(line):
                url = match[0] if "://" in match[0] else "https://" + match[0]
                host = urlsplit(url).hostname
                if not host or not _issuer_matches(project.developer, host) or not public_source_url(url):
                    continue
                proof = source_anchor(edition, page=page, quote=line, locator=f"PDF page {page}, line {line_no}",
                                      published_at=temporal.publication_date or "", issuer_quote=issuer,
                                      temporal_decision_id=temporal.decision_id, rule=_METHOD)
                yield url, proof


def _project_name(project):
    match = re.sub(r"\s+(?:resource )?scope$", "", project.name.split(" — ")[0], flags=re.I)
    return re.sub(r"\s+(?:Rare Earths?|REE|Critical Minerals?|Mineral Sands|Exploration|Project)\b.*$", "", match, flags=re.I).strip()


def tenement_references(project, edition, survey, temporal):
    """Recognize exact title IDs only in a clause naming the mapped project."""
    name = _project_name(project)
    if len(name) < 4:
        return
    pattern = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)", re.I)
    for page, native in enumerate(survey.pages(edition["sha256"]), 1):
        lines = native.splitlines()
        for line_no, line in enumerate(lines, 1):
            quote = _plain(line)
            if not pattern.search(quote) or not _TENEMENT_CLAUSE.search(quote):
                continue
            for match in _TENEMENT.finditer(quote):
                text = _plain(match[0])
                if "/" not in text and not re.match(r"^(?:EL|ML|RL|EPM|MDL|MPLA|ELA)\b", text):
                    continue
                proof = source_anchor(edition, page=page, quote=quote, locator=f"PDF page {page}, line {line_no}",
                                      published_at=temporal.publication_date or "", role="ISSUER_REPORTED_TENEMENT",
                                      native_title=re.sub(r"\s+", "", text), temporal_decision_id=temporal.decision_id, rule=_METHOD)
                yield text, proof


def planned_production_dates(forecasts, scoped, survey, eligible):
    """Bind an explicit schedule clause to the same verified production study."""
    results = defaultdict(list)
    for context in forecasts:
        sha = context["evidence"]["sha256"]
        source = scoped.get(sha)
        temporal = eligible.get(source["receipt_sha256"]) if source else None
        if not temporal or len(source["project_ids"]) != 1:
            continue
        for page, native in enumerate(survey.pages(sha), 1):
            for line_no, line in enumerate(native.splitlines(), 1):
                quote = _plain(line)
                for match in _START.finditer(quote):
                    token = match["after"] or match["before"]
                    proof = source_anchor(source, page=page, quote=quote, locator=f"PDF page {page}, line {line_no}",
                                          published_at=context["statement_date"], trigger=match[0], role="ENGINEERING_PLAN",
                                          temporal_decision_id=temporal.decision_id, rule=_METHOD)
                    results[sha, context["scope"], context["statement_date"]].append((token, proof))
    for (sha, study, day), rows in sorted(results.items()):
        tokens = {re.sub(r"\s+", " ", token.casefold()) for token, _ in rows}
        if len(tokens) == 1:
            token, proof = rows[0]
            yield token, study, day, proof


def _context(roles, key):
    witness = roles.get(key, {})
    return witness.get("value") if witness.get("status") == "BOUND" else None


def _measurement_items(row, tag, material):
    for item in row.cells:
        variable, unit = item.variable, (item.unit or "").casefold()
        if not item.header or not item.raw_rounding_interval or not variable:
            continue
        if variable in _FIELDS and tag and unit in _UNITS[variable]:
            if variable != "grade" or item.chemical_basis == "TREO":
                yield f"{tag}_{_FIELDS[variable]}", item
        species = variable.removesuffix("_ppm")
        if (species in _OXIDES and unit in {"ppm", "%"} and item.chemical_basis
                and item.chemical_basis.casefold() == species and (material or unit == "ppm")):
            yield f"el_{species}", item


def classified_native_row(line, page, row):
    spans = layout_line_spans(line, page, row)
    if not spans:
        return None
    label = re.sub(r"\s*(?:[*†‡]+|\([a-z0-9]+\))$", "", spans[0].text, flags=re.I)
    if is_measured_indicated_label(label):
        return "MEASURED_INDICATED_TOTAL", "mi"
    if label.casefold() == "all" and len(spans) > 1:
        label += " " + spans[1].text
    return next(((category, tag) for pattern, category, tag in _CLASSES if pattern.fullmatch(label)), None)


def native_resource_facts(project, edition, survey, temporal):
    """Use classified native rows and explicitly bound oxide material and unit evidence."""
    digest = edition["sha256"]
    document = survey.document(digest)
    for row in survey.native_rows(digest, include_classified=True):
        caption = row.cells[0].caption
        scope = registered_resource_scope({"caption_anchors": [part.to_dict() for part in caption]}, project)
        if not scope:
            continue
        line = document.locate(row.physical_page, line=row.row_line).text
        classification = classified_native_row(line, row.physical_page, row.row_line)
        if not classification:
            continue
        category, tag = classification
        try:
            qualifiers = bind_statement_qualifiers(document, caption, physical_page=row.physical_page, row_line=row.row_line,
                                                   row_text=line, reviewed=survey.date_candidates(digest))["roles"]
        except (DocumentError, ValueError):
            continue
        if qualifiers["CUTOFF"]["status"] == "CONFLICT" or qualifiers["MATERIAL_BASIS"]["status"] == "CONFLICT":
            continue
        cutoff = _context(qualifiers, "CUTOFF")
        material = _context(qualifiers, "MATERIAL_BASIS")
        measurement = tuple(_measurement_items(row, tag, material))
        if not measurement:
            continue
        statement = sha256(canonical_json([digest, row.physical_page, row.caption_line, row.row_line]).encode()).hexdigest()
        estimate = _context(qualifiers, "ESTIMATE_EFFECTIVE_DATE") or {}
        context = {"category": category, "scope": scope.text, "statement_date": estimate.get("date", "")}
        scope_proof = source_anchor(edition, page=scope.page, quote=scope.text, locator=scope.locator,
                                    published_at=temporal.publication_date or "",
                                    temporal_decision_id=temporal.decision_id, rule=_METHOD)
        yield "mre_status", "有 MRE（展示證據）", scope_proof, context
        yield "mre_scope", scope.text, scope_proof, context
        if estimate:
            witness = qualifiers["ESTIMATE_EFFECTIVE_DATE"]["witnesses"][0]
            proof = source_anchor(edition, page=witness["physical_page"], quote=witness["quote"],
                                  locator=witness["locator"], temporal_decision_id=temporal.decision_id, rule=_METHOD)
            yield "mre_date", estimate["date"], proof, {**context, "date_basis": "ESTIMATE_EFFECTIVE_DATE"}
        if cutoff:
            witness = qualifiers["CUTOFF"]["witnesses"][0]
            proof = source_anchor(edition, page=witness["physical_page"], quote=witness["quote"],
                                  locator=witness["locator"], temporal_decision_id=temporal.decision_id, rule=_METHOD)
            value = " ".join(x for x in (cutoff["operator"], cutoff["amount"], cutoff["unit"], cutoff["analyte"]) if x)
            yield "mre_cutoff", value, proof, context
        for field, item in measurement:
            proof = source_anchor(edition, page=row.physical_page, quote=_plain(line), locator=item.value.locator,
                                  published_at=temporal.publication_date or "", header=item.header.to_dict(),
                                  cutoff=cutoff, material=material, roles=qualifiers, table_scope=scope.text,
                                  earliest_proven_public_date=temporal.earliest_proven_public_date,
                                  temporal_decision_id=temporal.decision_id, rule=_METHOD)
            extra = {"raw_value": item.value.text, "raw_unit": item.unit, "unit": item.unit,
                     "basis": item.chemical_basis or "", "category": category, "scope": scope.text,
                     "statement_date": estimate.get("date", ""), "statement_id": statement,
                     "material": (material or {}).get("basis", "材料未另註 · 資源表原報"),
                     "native_precision": item.raw_rounding_interval}
            yield field, item.value.text, proof, extra


def read_alternative_edition(pin, survey, timezone):
    """Replay a separately pinned ASX edition and its own immutable announcement date."""
    from .issuer_publication import PUBLICATION_SCHEMA, is_dated_asx_pdf, verify_publisher_edition
    from .public_intake_schedule import verify_intake_objects
    from .public_source_intake import RECEIPT_SCHEMA

    intake, digest, url = (pin[key] for key in ("intake_sha256", "source_sha256", "url"))
    if not is_dated_asx_pdf(url) or digest == pin["original_expected_sha256"]:
        raise ValueError("An alternative study edition requires its own dated ASX source")
    receipt = json.loads(survey.cas.read(intake))
    if receipt["schema"] != RECEIPT_SCHEMA:
        raise ValueError("An alternative study edition requires an exact public intake receipt")
    matches = [r for r in receipt["entries"] if r["url"] == url and r["status"] == "FETCHED"]
    if len(matches) != 1:
        raise ValueError("The alternative ASX edition has an ambiguous receipt")
    row, = matches
    capture = row["response"]
    if (capture["sha256"], capture["final_url"], capture["http_status"], capture["response_mime"]) != (
            digest, url, 200, "application/pdf"):
        raise ValueError("The alternative ASX edition differs from its capture")
    verify_intake_objects(survey.cas, row)
    edition = {"sha256": digest, "source_key": f"display-asx-{digest[:24]}", "receipt_sha256": intake,
               "edition_id": sha256(f"{url}\n{digest}".encode()).hexdigest(), "url": url, "final_url": url,
               "acquired_at": capture["at"], "reacquired_at": None}
    witness = {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH",
               "source_sha256": digest, "capture_sha256": intake}
    proof = verify_publisher_edition(witness, receipt={"requested_url": url, "final_url": url},
                                    edition=edition, timezone=timezone, reference_sha=intake)
    if proof.public_on != pin["release_day"]:
        raise ValueError("The alternative ASX edition disagrees with the pinned publication clock")
    return edition, proof


def alternative_study_facts(pin, cases, project, survey, timezone, cutoff):
    """Revalidate stage and rate bindings from a separately acquired source edition."""
    from .development import DATED_STUDY_POLICY_V2, bind_native_quote, study_results_released
    from .forecast import forecast_display_labels, review_bound_production_scenario

    edition, proof = read_alternative_edition(pin, survey, timezone)
    digest, day = edition["sha256"], proof.public_on
    document = survey.cache.pdf(survey.cas.read(digest), digest)
    release = pin["release_claim"]
    anchor = bind_native_quote(document, edition["source_key"], release["page"], release["quote"],
                               "DEVELOPMENT_STAGE_CLAIM")
    stage = pin["study_stage"]
    if day > cutoff or not study_results_released(stage, anchor.quote, policy=DATED_STUDY_POLICY_V2):
        return
    checked = []
    for case in cases:
        if case["case_id"] not in pin["cases"]:
            continue
        if (case["project_id"], case["source_sha256"]) != (project.project_id, pin["original_expected_sha256"]):
            raise ValueError("Alternative source and the registered study binding differ")
        result = review_bound_production_scenario(document, edition, case, (proof,), cutoff, project.name)
        if result["status"] == "VERIFIED_SHADOW":
            checked.append((case, result))
    if not checked:
        return
    case, _ = checked[0]
    witness = source_anchor(edition, page=anchor.page, quote=anchor.quote, locator=anchor.locator,
                            published_at=day, former_source_sha256=pin["original_expected_sha256"],
                            intake_sha256=edition["receipt_sha256"], rule=_METHOD)
    yield "latest_study", f"{stage} · {day}", "PUBLISHED_MILESTONE", witness, {
        "statement_date": day, "scope": case["study"], "date_basis": "RESULTS_RELEASE_DATE",
    }
    for case, verified in checked:
        raw = verified["raw_observation"]
        rate = verified["evidence"][0]
        context = verified["scenario_context"]
        product, period = forecast_display_labels(case["scenario"])
        witness = source_anchor(edition, page=rate["page"], quote=rate["quote"], locator=rate["locator"],
                                published_at=day, former_source_sha256=pin["original_expected_sha256"],
                                intake_sha256=edition["receipt_sha256"], rule=_METHOD)
        fields = {"statement_date": day, "scope": case["study"], "basis": context["chemical_basis"],
                  "statement_id": raw["scope_id"], "context": {**context, "period": period}}
        yield "product", product, case["role"], witness, fields
        prefix = context.get("precision_qualifier")
        amount = " ".join(v for v in (prefix, raw["raw_value"]) if v)
        yield "forecast_annual_output", amount, case["role"], witness, {
            **fields, "raw_value": raw["raw_value"], "raw_unit": raw["raw_unit"], "unit": raw["raw_unit"],
        }


def government_title_readback(inputs, projects, editions, survey, cutoff):
    """Reopen exact official title bytes and reuse the frozen registration verdict."""
    from .government_title_editions import title_identity
    from .public_source_intake import RECEIPT_SCHEMA

    pin = inputs.get("census_government_title_readback_v1")
    if not pin:
        return
    if pin["schema"] != "census-government-title-readback-v1":
        raise ValueError("Unknown historical title readback schema")
    spec, historical = (inputs[k] for k in ("government_title_editions_v1", "government_title_edition_receipt_v1"))
    if historical["research_cutoff"] > cutoff or historical["governed_binding_sha256"] != pin["frozen_binding_sha256"]:
        raise ValueError("Historical title verification is outside the display study")
    by_capture = {e["receipt_sha256"]: e for group in editions.values() for e in group}
    bindings = {(b["project_id"], b["jurisdiction"], title_identity(b["tenement_id"])): b for b in spec["bindings"]}
    try:
        intake = json.loads(survey.cas.read(pin["intake_sha256"]))
    except FileNotFoundError:
        return
    if intake["schema"] != RECEIPT_SCHEMA:
        raise ValueError("Historical title readback requires the original recapture receipt")
    for jurisdiction in pin["jurisdictions"]:
        source = spec["sources"][jurisdiction]
        matches = [row for row in intake["entries"] if row["status"] == "FETCHED"
                   and row["response"]["sha256"] == source["source_sha256"]]
        if len(matches) != 1:
            continue
        try:
            facts = tuple(_registered_title_facts(
                jurisdiction, source, matches[0], historical["records"], bindings, projects, by_capture, survey, pin,
            ))
        except FileNotFoundError:
            continue
        yield from facts


def _registered_title_facts(jurisdiction, source, capture, records, bindings, projects, editions, survey, pin):
    from .government_title_editions import NativeHolder, read_government_title_rows, title_identity, verify_native_title_scope
    from .public_intake_schedule import verify_intake_objects

    verify_intake_objects(survey.cas, capture)
    digest = source["source_sha256"]
    cases = [r for r in records if r["jurisdiction"] == jurisdiction and r["holders"]]
    native = read_government_title_rows(survey.cas.read(digest), jurisdiction, (r["tenement_id"] for r in cases))
    for record in cases:
        pid, ident = record["project_id"], title_identity(record["tenement_id"])
        binding = bindings[pid, jurisdiction, ident]
        try:
            scope = verify_native_title_scope(binding, projects[pid], editions, editions, survey.cas, survey.cache)
        except (DocumentError, OSError, ValueError):
            continue
        if not scope:
            continue
        for holder in record["holders"]:
            proof, temporal = holder["evidence"], holder["temporal_decision"]
            if (holder["status"] != "VERIFIED" or temporal["status"] != "ELIGIBLE"
                    or (proof["source_sha256"], proof["source_capture_sha256"], proof["source_url"])
                    != (digest, source["receipt_sha256"], capture["url"])):
                continue
            native_match = [raw for raw in native.get(ident, ()) if isinstance(raw, NativeHolder)
                            and (raw.party, raw.locator) == (holder["legal_name"], proof["locator"])]
            if len(native_match) != 1:
                continue
            yield pid, ident, {"sha256": digest, "url": proof["source_url"], "locator": proof["locator"],
                               "quote": proof["quote"], "metadata": {
                                   "scope": scope, "edition_date": proof["effective_on"],
                                   "frozen_verification_sha256": pin["frozen_verification_sha256"],
                                   "intake_sha256": pin["intake_sha256"], "temporal_decision_id": temporal["decision_id"],
                               }}
