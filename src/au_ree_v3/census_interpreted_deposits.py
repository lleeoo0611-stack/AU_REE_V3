"""Project interpreted deposit styles from exact publisher editions into Census."""

from dataclasses import asdict
import re

from .census_display_evidence import recovered_exploration_edition, source_anchor
from .contracts.temporal import evaluate_temporal
from .deposit_classification import APPROVED_LABELS, read_interpreted_deposit
from .documents import DocumentError
from .exchange_listing import canonical_issuer_name
from .issuer_status import index_scope_aliases

SCHEMA = "census-interpreted-deposits-v1"
_SCOPE_SUFFIX = re.compile(r"\s+(?:(?:prospect|deposit)\s+)?area$", re.I)
_ISSUER = re.compile(r"^(.+?)\s+\(ASX:\s*([A-Z0-9]{2,6})\)(?:\s|$)")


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
                canonical_issuer_name(issuer[1]) == canonical_issuer_name(project.developer))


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
