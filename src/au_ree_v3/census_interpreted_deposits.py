"""Project interpreted deposit styles from exact publisher editions into Census."""

from dataclasses import asdict
import re

from .attribute_batches import NativeRegion, bind_jorc_geology_row
from .census_display_evidence import recovered_exploration_edition, source_anchor
from .census_public_disclosures import exact_archived_government_pdf, replay_public_disclosure
from .contracts.temporal import date_bounds, evaluate_temporal
from .deposit_classification import (
    APPROVED_LABELS, matches_named_sedimentary_heavy_minerals, matches_reported_mineral_sands,
    read_interpreted_deposit, reported_geological_host,
)
from .development import bind_native_quote, reported_calendar_date
from .documents import DocumentError
from .exchange_listing import same_registered_issuer
from .issuer_status import bind_index_scope, index_scope_aliases
from .project_scope_evidence import bind_project_section
from .sources import validate_edition_proofs

SCHEMA = "census-interpreted-deposits-v1"
_SCOPE_SUFFIX = re.compile(r"\s+(?:(?:prospect|deposit)\s+)?area$", re.I)
_ISSUER = re.compile(r"^(.+?)\s+\(ASX:\s*([A-Z0-9]{2,6})\)(?:\s|$)")
_ORDINAL = re.compile(r"^(\d{1,2})(?:st|nd|rd|th) ")


def _scope_name(text):
    return _SCOPE_SUFFIX.sub("", " ".join(text.split())).casefold()


def registered_interpretation(claim, project):
    """Confirm the claim's own narrow scope and the registered issuer identity."""
    _, delimiter, narrow = project.name.partition(" — ")
    accepted = (narrow,) if delimiter else index_scope_aliases(project)
    if _scope_name(claim.scope) not in set(map(_scope_name, accepted)):
        return False
    issuer = _ISSUER.match(claim.anchors[3].quote)
    return bool(issuer and issuer[2] == project.listing_code and
                same_registered_issuer(issuer[1], project.developer))


def interpreted_deposit_facts(spec, editions, registry, survey, timezone, cutoff, *, sedimentary=None):
    """Require identical bytes, native F-19 anchors and the shared temporal gate."""
    if spec["schema"] != SCHEMA:
        raise ValueError("Unsupported interpreted deposit Census schema")
    for binding in spec["bindings"]:
        pid, sha = binding["project_id"], binding["source_sha256"]
        edition = next((row for row in editions[pid] if pid in row["project_ids"] and
                        (row["sha256"], row["receipt_sha256"], row["kind"]) ==
                        (sha, binding["archive_capture_sha256"], "pdf")), None)
        if not edition or not (document := survey.document(sha)):
            continue
        intake = binding["recapture_intake_sha256"]
        try:
            restored, proofs = recovered_exploration_edition(edition, intake, survey.cas, timezone)
            if not restored:
                continue
            temporal = evaluate_temporal(source_sha256=sha, cutoff=cutoff, observation_role="DOCUMENT",
                                         publication_date=proofs[0].public_on, acquired_at=restored["acquired_at"],
                                         evidence=proofs)
            claim = read_interpreted_deposit(binding["native_claim"], edition, document)
        except (OSError, ValueError, DocumentError):
            continue
        if (temporal.status != "ELIGIBLE" or temporal.publication_date != claim.publication_date
                or not registered_interpretation(claim, registry[pid])):
            continue
        statement = claim.anchors[0]
        proof = source_anchor(
            {**edition, "display_recapture_sha256": intake},
            page=statement.page, quote=statement.quote, locator=statement.locator,
            published_at=claim.publication_date, rule=SCHEMA, decision=19, scope=claim.scope,
            temporal_decision=temporal.to_dict(), anchors=[asdict(anchor) for anchor in claim.anchors],
            display_only=True,
        )
        yield pid, APPROVED_LABELS[claim.term], proof, {"scope": claim.scope, "statement_date": claim.publication_date}
    yield from reported_mineral_sand_facts(spec.get("reported_mineral_sands", ()), editions, registry,
                                          survey, timezone, cutoff)
    if sedimentary is not None:
        if sedimentary["schema"] != "census-named-sedimentary-hosts-v1":
            raise ValueError("Unsupported Census sedimentary host schema")
        yield from reported_mineral_sand_facts(sedimentary["bindings"], editions, registry, survey, timezone, cutoff)
    yield from dated_host_facts(spec.get("reported_hosts", ()), editions, registry, survey, timezone, cutoff)


def _host_release_anchors(document, key, pin, project):
    party = pin["issuer"]
    issuer = bind_native_quote(document, key, party["page"], party["quote"], "DEPOSIT_METHOD_ISSUER",
                               context=party.get("context"))
    if not same_registered_issuer(issuer.quote, project.developer):
        return ()
    if code_spec := pin.get("ticker"):
        signing = bind_native_quote(document, key, code_spec["page"], code_spec["quote"], "ASX_TICKER_ANCHOR",
                                    context=code_spec.get("context"))
        ticker = re.fullmatch(r"ASX(?:\s+Code)?\s*:\s*([A-Z0-9]{2,8})", signing.quote, re.I)
        if not ticker or ticker[1] != project.listing_code:
            return ()
    else:
        board = pin["board_authorisation"]
        signing = bind_native_quote(document, key, board["page"], board["quote"], "ISSUER_EXCHANGE_AUTHORISATION")
        authorisation = (
            r"This announcement has been authori[sz]ed for release by the Company[’']s Board of Directors\."
            rf"|The Board of Directors of {re.escape(issuer.quote)} authori[sz]ed this announcement to be given to ASX\."
        )
        if not re.fullmatch(authorisation, signing.quote, re.I):
            return ()
    clock = pin["publication"]
    printed = bind_native_quote(document, key, clock["page"], clock["quote"], "DEPOSIT_METHOD_PUBLICATION_DATE",
                                context=clock.get("context"))
    return issuer, signing, printed


def _licensed_jorc_host(document, key, pin, project):
    license_id = project.name.partition(" — ")[2].removesuffix(" resource scope")
    location = pin["jorc"]
    if not re.fullmatch(r"MIN\d{3,7}", license_id) or license_id != location["license"]:
        return ()
    region = NativeRegion(pin["page"], *location["lines"], location["column"])
    statement, criterion = bind_jorc_geology_row(document, key, region, pin["quote"])
    cover = bind_native_quote(document, key, 1, location["cover_scope"], "DEPOSIT_METHOD_PROJECT_SCOPE")
    local = bind_native_quote(document, key, region.page, location["local_scope"], "DEPOSIT_METHOD_PROJECT_SCOPE")
    parent = project.name.partition(" — ")[0]
    named_scope = re.compile(rf"\b{re.escape(license_id)}\b.*\b{re.escape(parent)}\b", re.I)
    prior_lines = document.locate(region.page).text.splitlines()[:region.start_line - 1]
    if (not named_scope.search(cover.quote)
            or not re.fullmatch(
                rf"(?:This report covers the area of mining licence {license_id}(?: owned by [A-Za-z]+)?|"
                rf"The new resource estimation model covers {license_id})\.", local.quote, re.I,
            ) or not any(local.quote in " ".join(line.split()) for line in prior_lines)):
        return ()
    return statement, criterion, cover, local


def _narrative_host(document, key, pin, project):
    qualifier = project.name.partition(" — ")[2]
    if qualifier and not _registered_issuer_qualifier(pin, project, qualifier):
        return ()
    if section := pin.get("section"):
        region = NativeRegion(pin["page"], **pin["region"]) if "region" in pin else None
        start, statement, end = bind_project_section(
            document, key, pin["page"], subject=pin["scope"], quote=pin["quote"], region=region, **section,
        )
        return statement, start, end
    statement = bind_index_scope(document, key, project, {part: pin[part] for part in ("scope", "page", "quote")})
    return (statement,)


def _registered_issuer_qualifier(pin, project, qualifier):
    """Distinguish a registry issuer suffix from a nested geological scope."""
    return bool(
        "capture_sha256" in pin and pin.get("ticker") and pin.get("issuer_qualifier") == qualifier
        and re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", qualifier)
        and re.match(rf"{re.escape(qualifier)}\b", project.developer, re.I)
    )


def _reported_host(pin, editions, project, survey, timezone, cutoff):
    scope = pin["scope"]
    if scope not in index_scope_aliases(project):
        return None
    edition, decision, document = _host_report_edition(pin, editions, survey, timezone, cutoff)
    if document is None or decision.status != "ELIGIBLE":
        return None
    key = edition["source_key"]
    release = _host_release_anchors(document, key, pin, project)
    if not release:
        return None
    day = reported_calendar_date(release[-1].quote)
    if "capture_sha256" in pin:
        if not _frozen_host_report_date(day, edition, decision):
            return None
    elif day != decision.publication_date:
        return None
    jorc = "jorc" in pin
    anchors = _licensed_jorc_host(document, key, pin, project) if jorc else _narrative_host(document, key, pin, project)
    if not anchors or not (code := reported_geological_host(anchors[0].quote, jorc_commentary=jorc)):
        return None
    statement = anchors[0]
    nested = pin.get("nested_scope")
    if nested:
        if len(anchors) != 3 or not (
            re.search(rf"\bnamed the {re.escape(nested)}\b", anchors[1].quote, re.I)
            and re.match(rf"The {re.escape(nested)}\b", statement.quote, re.I)
        ):
            return None
        scope = f"{scope} · {nested}"
    if jorc:
        scope = f'{project.name.partition(" — ")[0]} · {pin["jorc"]["license"]}'
    frozen = "capture_sha256" in pin
    date_proof = {
        "report_date": day, "exact_public_by": decision.earliest_proven_public_date,
        "capture_sha256": edition["receipt_sha256"],
    } if frozen else {}
    proof = source_anchor(edition, page=statement.page, quote=statement.quote, locator=statement.locator,
                          published_at="" if frozen else day, scope=scope,
                          rule="census-frozen-reported-host-v1" if frozen else "census-dated-reported-host-v1",
                          decision=19, interpretation=code, temporal_decision=decision.to_dict(),
                          anchors=[a.to_dict() for a in (*anchors, *release)], display_only=True, **date_proof)
    return APPROVED_LABELS[code], proof, {"scope": scope, "statement_date": day}


def _frozen_host_report_date(day, edition, decision):
    """Keep the date printed in the report distinct from its verified public bound."""
    reported = edition.get("publication_date")
    return bool(day and (not reported or reported == day)
                and date_bounds(day)[1] <= date_bounds(decision.earliest_proven_public_date)[1])


def dated_host_facts(pins, editions, registry, survey, timezone, cutoff):
    """Project reported geological hosts from exact dated publisher editions."""
    for pin in pins:
        pid = pin["project_id"]
        try:
            evidence = _reported_host(pin, editions, registry[pid], survey, timezone, cutoff)
        except (OSError, ValueError, DocumentError, KeyError):
            continue
        if evidence:
            yield pid, *evidence


def _named_sedimentary_style(pin, document, key):
    host = pin["stratigraphic_host"]
    if pin["code"] != "HEAVY_MINERAL_SANDS":
        return None, ()
    statement = bind_native_quote(document, key, pin["page"], pin["quote"], "DEPOSIT_METHOD_CLASSIFICATION_QUOTE")
    anchors = bind_project_section(document, key, host["page"], subject=pin["scope"],
                                   quote=host["quote"], start=host["start"], end=host["end"],
                                   neighboring_subjects=host.get("neighboring_subjects", ()))
    if not matches_named_sedimentary_heavy_minerals(statement.quote, anchors[1].quote, pin["scope"]):
        return None, ()
    return statement, (statement, *anchors)


def _reported_style_statement(pin, edition, project, document):
    key, scope = edition["source_key"], pin["scope"]
    cover = bind_native_quote(document, key, pin.get("title_page", 1), pin["title"], "DEPOSIT_METHOD_PROJECT_SCOPE")
    scope_pattern = rf"(?<!\w){re.escape(scope)}(?!\w)" if "stratigraphic_host" in pin else rf"^{re.escape(scope)}\b"
    if (pin["registered_name"] != project.name or not re.search(scope_pattern, project.name, re.I)
            or not re.search(rf"\b{re.escape(scope)}\b", cover.quote, re.I)):
        return None, ()
    issuer = pin["issuer"]
    authority = bind_native_quote(document, key, issuer["page"], issuer["quote"], "DEPOSIT_METHOD_ISSUER",
                                  context=issuer.get("context"))
    if not same_registered_issuer(authority.quote, project.developer):
        return None, ()
    if "stratigraphic_host" in pin:
        statement, witnesses = _named_sedimentary_style(pin, document, key)
        return statement, (cover, authority, *witnesses)
    quote, page = pin["quote"], pin["page"]
    if section := pin.get("section"):
        anchors = bind_project_section(document, key, page, subject=scope, quote=quote, **section)
        statement = anchors[1]
    else:
        if not re.search(rf"\b{re.escape(scope)}\b", quote, re.I):
            return None, ()
        statement = bind_native_quote(document, key, page, quote, "DEPOSIT_METHOD_CLASSIFICATION_QUOTE")
        anchors = (statement,)
    expansion = pin.get("glossary")
    glossary = bind_native_quote(document, key, expansion["page"], expansion["quote"],
                                 "DEPOSIT_METHOD_INTERPRETED_SYNONYM") if expansion else None
    if not matches_reported_mineral_sands(statement.quote, pin["code"], glossary.quote if glossary else ""):
        return None, ()
    return statement, (cover, authority, *anchors, *((glossary,) if glossary else ()))


def _host_report_edition(pin, editions, survey, timezone, cutoff):
    sha, pid = pin["source_sha256"], pin["project_id"]
    if "archive_intake_sha256" in pin:
        edition, proof = exact_archived_government_pdf(survey.cas, pin, timezone)
        decision = evaluate_temporal(source_sha256=sha, cutoff=cutoff, observation_role="DOCUMENT",
                                     acquired_at=edition["acquired_at"], evidence=(proof,))
        return edition, decision, survey.cache.pdf(survey.cas.read(sha), sha)
    if "intake_sha256" in pin:
        edition, decision = replay_public_disclosure(pin, survey, cutoff)
        return edition, decision, survey.cache.pdf(survey.cas.read(sha), sha)
    edition = next((row for row in editions.get(pid, ()) if row["project_ids"] == [pid] and
                    (row["sha256"], row["receipt_sha256"], row["kind"]) ==
                    (sha, pin["capture_sha256"], "pdf")), None)
    if edition is None:
        return None, None, None
    witnesses = validate_edition_proofs(survey.cas, edition, timezone)
    decision = evaluate_temporal(source_sha256=sha, cutoff=cutoff, observation_role="DOCUMENT",
                                 acquired_at=edition["acquired_at"], evidence=witnesses)
    return edition, decision, survey.document(sha)


def reported_mineral_sand_facts(pins, editions, registry, survey, timezone, cutoff):
    """Verify the exact report, reported date, subject section and source wording."""
    for pin in pins:
        pid = pin["project_id"]
        try:
            edition, decision, document = _host_report_edition(pin, editions, survey, timezone, cutoff)
            if document is None or decision.status != "ELIGIBLE":
                continue
            archived = "archived_capture_sha256" in edition
            if archived:
                date_basis, day, report_date = "PUBLICATION_UPPER_BOUND", decision.earliest_proven_public_date, None
                dates = ()
            else:
                printed = bind_native_quote(document, edition["source_key"], pin.get("printed_date_page", 1),
                                            pin["printed_date"], "DEPOSIT_METHOD_REPORT_DATE",
                                            context=pin.get("printed_date_context"))
                day = reported_calendar_date(_ORDINAL.sub(r"\1 ", printed.quote))
                date_basis, report_date, dates = "SOURCE_REPORTED_DATE", day, (printed,)
            statement, anchors = _reported_style_statement(pin, edition, registry[pid], document)
        except (OSError, ValueError, DocumentError, KeyError):
            continue
        if (not statement or (not archived and "intake_sha256" in pin and day != decision.publication_date)
                or date_bounds(day)[1] > date_bounds(decision.earliest_proven_public_date)[1]):
            continue
        proof = source_anchor(
            edition, page=statement.page, quote=statement.quote, locator=statement.locator,
            rule="census-scoped-reported-mineral-sands-v1", decision=19, scope=pin["scope"],
            temporal_decision=decision.to_dict(), exact_public_by=decision.earliest_proven_public_date,
            report_date=report_date, anchors=[asdict(anchor) for anchor in (*anchors, *dates)], display_only=True,
            **({"archive_capture_sha256": edition["archived_capture_sha256"]} if archived else {}),
        )
        yield pid, APPROVED_LABELS[pin["code"]], proof, {"scope": pin["scope"], "statement_date": day,
                                                       "date_basis": date_basis}
