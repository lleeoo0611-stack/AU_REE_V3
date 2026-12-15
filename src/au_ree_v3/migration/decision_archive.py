"""Verify the frozen observation edition against the actual source PDFs, without releasing it."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from ..contracts import ContractViolation, canonical_json
from ..contracts.temporal import TemporalEvidence
from ..documents import DocumentCache
from ..fresh_observations import bind_source_plan
from ..resource_audit import prepare_report
from ..resource_selection import propose_selections
from ..resource_sources import ResourceSourceReader, plan_sources

OBSERVATIONS = "7cd34c09d5758858c95db08a4ac1c897ce641b413791d8499e7009be7b849a79"
SOURCES = "e6549796e74b1b9955d5d89555551f391264c87b46dc67f435f61ef05c7b9d9f"
BINDINGS = "cbdae4552ef7e0b6a4d0da013e76e661a81c350f692f30cdaaff4a961d33c0a5"


class ArchivedReader:
    """Replay signed-off source metadata separately from present-day CAS verification.

    Only an absent publisher listing may use the immutable manifest's historical
    claim, never a bad digest, missing PDF or absent capture. Nothing here grants
    trust to Store's live release or acceptance API.
    """

    def __init__(self, assets, plan):
        self.reader = ResourceSourceReader(assets, plan, DocumentCache())
        self.missing = {}
        self.assets = assets

    def read(self, binding, edition, project):
        case, capture = self.reader.read(binding, edition, project)
        if capture is None:
            raise ContractViolation(f"cannot reopen archived edition {edition['sha256']}")
        if not capture.proofs:
            proofs = tuple(TemporalEvidence(**item) for item in edition["temporal_evidence"])
            for proof in proofs:
                path = self.assets / "objects" / proof.reference_sha256
                if not path.exists() and proof.kind == "PUBLISHER_EDITION_RECORD":
                    self.missing[edition["sha256"]] = proof.reference_sha256
                elif sha256(path.read_bytes()).hexdigest() != proof.reference_sha256:
                    raise ContractViolation("capture receipt mismatch")
            if edition["sha256"] not in self.missing:
                raise ContractViolation("failed to validate archived capture")
            capture = replace(capture, proofs=proofs)
        return case, capture


def review(observations_path, manifest, *, bindings=None):
    bindings = Path(bindings or Path(__file__).resolve().parents[3] / "config/research_profiles/resource_bindings_v17.json")
    raw = Path(observations_path)
    if sha256(raw.read_bytes()).hexdigest() != OBSERVATIONS or sha256(bindings.read_bytes()).hexdigest() != BINDINGS:
        raise ContractViolation("source contract or observation fingerprint mismatch")
    plan = plan_sources(bindings, Path(manifest), raw, raw.parent)
    if plan.manifest_sha != SOURCES:
        raise ContractViolation("unexpected observation source manifest")
    archive = ArchivedReader(raw.parent.parent, plan)
    cases, statements = bind_source_plan(plan, archive, method_decisions=True, extended_methods=True,
                                         classified_oxide=True)
    proposal = propose_selections(statements, r1_v2=True, method_decisions=True, extended_methods=True)
    _, rows = prepare_report(plan, archive.reader, cases, statements, proposal)
    output = "".join(canonical_json(row) + "\n" for row in rows).encode()
    if sha256(output).hexdigest() != OBSERVATIONS:
        raise ContractViolation("PDF re-extraction differs from frozen selections")
    return archive.reader.originals, statements, proposal, archive.missing
