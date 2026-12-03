"""Heal missing exact CAS objects from pinned immutable research references."""

from hashlib import sha256
import json
from zoneinfo import ZoneInfo

from .archived_publication import (
    APPROVED_ARCHIVED_SOURCES, V2_COMMIT, archived_snapshot_paths, make_archived_publication, read_archived_snapshot,
)
from .contracts import canonical_json
from .sources import SCHEMA, ContentStore, IntegrityError, validate_edition_proofs


def _missing(content, digest):
    path = content.path(digest)
    return not path.exists() and not path.is_symlink()


def restore_event_receipts(manifest, content):
    """Restore only when the serialized event hashes to its own immutable receipt key."""
    restored = set()
    for event in manifest["events"]:
        digest = event.get("receipt_sha256")
        if not digest or not _missing(content, digest):
            continue
        fields = {key: value for key, value in event.items() if key != "receipt_sha256"}
        payload = canonical_json(fields).encode()
        if sha256(payload).hexdigest() == digest:
            content.put(payload)
            restored.add(digest)
    return sorted(restored)


def _restore_snapshot(content, repository, digest, snapshots):
    if not _missing(content, digest) or digest not in snapshots:
        return False
    try:
        payload = read_archived_snapshot(repository, digest, snapshots[digest])
    except ValueError:
        return False
    content.put(payload)
    return True


def _restore_archive_proofs(content, repository, editions):
    restored = []
    for edition in editions:
        digest = edition["sha256"]
        reference = edition.get("archived_publication_reference_sha256")
        if not reference or digest not in APPROVED_ARCHIVED_SOURCES or not _missing(content, reference):
            continue
        try:
            record = make_archived_publication(repository, digest)
        except ValueError:
            continue
        payload = canonical_json(record).encode() + b"\n"
        if sha256(payload).hexdigest() == reference:
            content.put(payload)
            restored.append(reference)
    return sorted(restored)


def _unavailable_proofs(content, editions, timezone):
    unavailable = []
    for edition in editions:
        try:
            content.read(edition["sha256"])
            validate_edition_proofs(content, edition, timezone)
        except (OSError, ValueError) as error:
            unavailable.append({"source_sha256": edition["sha256"], "receipt_sha256": edition["receipt_sha256"],
                                "detail": str(error) if isinstance(error, IntegrityError) else type(error).__name__})
    return unavailable


def restore_source_readback(manifest_path, expected_sha, store, out, repository):
    """Recover frozen bytes without creating new source editions or publication dates."""
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw)
    if sha256(raw).hexdigest() != expected_sha or manifest["schema"] != SCHEMA:
        raise ValueError("Source readback requires the exact frozen manifest SHA")
    if out.exists():
        raise ValueError("Source readback reports require a fresh output directory")
    content = ContentStore(store)
    editions = manifest["editions"]
    snapshots = archived_snapshot_paths(repository)
    source_ids = sorted({edition["sha256"] for edition in editions})
    restored = [digest for digest in source_ids if _restore_snapshot(content, repository, digest, snapshots)]
    events = restore_event_receipts(manifest, content)
    archive_proofs = _restore_archive_proofs(content, repository, editions)
    missing = [digest for digest in source_ids if _missing(content, digest)]
    unavailable = _unavailable_proofs(content, editions, ZoneInfo(manifest["timezone"]))
    report = {"schema": "source-cas-readback-v1", "source_manifest_sha256": expected_sha, "archived_repository_commit": V2_COMMIT,
              "status": "BLOCKED" if unavailable else "PASS", "restored_source_sha256s": restored,
              "restored_event_receipt_sha256s": events, "restored_archive_proof_sha256s": archive_proofs,
              "missing_source_sha256s": missing, "unavailable_edition_proofs": unavailable}
    out.mkdir(parents=True, exist_ok=False)
    payload = canonical_json(report).encode() + b"\n"
    (out / "source_cas_readback.json").write_bytes(payload)
    return {**report, "receipt_sha256": content.put(payload)}
