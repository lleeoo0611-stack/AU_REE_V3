"""Project interpreted deposit styles from exact publisher editions into Census."""

from dataclasses import asdict
import re

from .census_display_evidence import recovered_exploration_edition, source_anchor
from .contracts.temporal import date_bounds, evaluate_temporal
from .deposit_classification import APPROVED_LABELS, matches_reported_mineral_sands, read_interpreted_deposit
from .development import bind_native_quote, reported_calendar_date
from .documents import DocumentError
from .exchange_listing import same_registered_issuer
from .issuer_status import index_scope_aliases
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


def interpreted_deposit_facts(spec, editions, registry, survey, timezone, cutoff):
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


def _reported_style_statement(pin, edition, project, document):
    key, scope = edition["source_key"], pin["scope"]
    cover = bind_native_quote(document, key, 1, pin["title"], "DEPOSIT_METHOD_PROJECT_SCOPE")
    if (pin["registered_name"] != project.name or not re.match(rf"{re.escape(scope)}\b", project.name, re.I)
            or not re.search(rf"\b{re.escape(scope)}\b", cover.quote, re.I)):
        return None, ()
    issuer = pin["issuer"]
    authority = bind_native_quote(document, key, issuer["page"], issuer["quote"], "DEPOSIT_METHOD_ISSUER",
                                  context=issuer.get("context"))
    if not same_registered_issuer(authority.quote, project.developer):
        return None, ()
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


def reported_mineral_sand_facts(pins, editions, registry, survey, timezone, cutoff):
    """Verify the exact report, reported date, subject section and source wording."""
    for pin in pins:
        pid, sha = pin["project_id"], pin["source_sha256"]
        edition = next((row for row in editions[pid] if row["project_ids"] == [pid] and
                        (row["sha256"], row["receipt_sha256"], row["kind"]) ==
                        (sha, pin["capture_sha256"], "pdf")), None)
        if not edition or not (document := survey.document(sha)):
            continue
        try:
            witnesses = validate_edition_proofs(survey.cas, edition, timezone)
            printed = bind_native_quote(document, edition["source_key"], 1, pin["printed_date"],
                                        "DEPOSIT_METHOD_REPORT_DATE")
            day = reported_calendar_date(_ORDINAL.sub(r"\1 ", printed.quote))
            decision = evaluate_temporal(source_sha256=sha, cutoff=cutoff, observation_role="DOCUMENT",
                                         acquired_at=edition["acquired_at"], evidence=witnesses)
            statement, anchors = _reported_style_statement(pin, edition, registry[pid], document)
        except (OSError, ValueError, DocumentError):
            continue
        if (not statement or decision.status != "ELIGIBLE"
                or date_bounds(day)[1] > date_bounds(decision.earliest_proven_public_date)[1]):
            continue
        proof = source_anchor(
            edition, page=statement.page, quote=statement.quote, locator=statement.locator,
            rule="census-scoped-reported-mineral-sands-v1", decision=19, scope=pin["scope"],
            temporal_decision=decision.to_dict(), exact_public_by=decision.earliest_proven_public_date,
            report_date=day, anchors=[asdict(anchor) for anchor in (*anchors, printed)], display_only=True,
        )
        yield pid, APPROVED_LABELS[pin["code"]], proof, {"scope": pin["scope"], "statement_date": day,
                                                       "date_basis": "SOURCE_REPORTED_DATE"}
