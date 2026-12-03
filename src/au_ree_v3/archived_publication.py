"""Portable exact-edition public-time evidence from the fixed V2 Git archive."""

from base64 import b64decode, b64encode
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone as utc
from hashlib import sha1, sha256
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .contracts import canonical_json
from .contracts.temporal import ARCHIVED_V2_PUBLICATION, TemporalEvidence


ARCHIVED_PUBLICATION_SCHEMA = "v2-archived-publication-v1"
V2_COMMIT = "0dff6beb5aca52e565c37289e3ab295737e76942"
V2_CATALOGUE_PATH = "data/manifest.json"
V2_CATALOGUE_SHA256 = "6adc8956eddf51b0280cf1af9b8e3091206aa3bdbf358c6d9d681aa8173f367b"
RESEARCH_CUTOFF = "2026-11-28"
RESEARCH_TIMEZONE = "Asia/Taipei"
_SHA1 = re.compile(r"[0-9a-f]{40}")
_GIT_CLOCK = re.compile(rb".+ <[^\r\n]*> ([0-9]+) ([+-])([0-9]{2})([0-9]{2})")


@dataclass(frozen=True, slots=True)
class _ArchiveCase:
    project_id: str
    catalogue_index: int
    kind: str
    native_kind: str
    host: str


_CASES = {
    "73936d124c5ce52038f968db521713ba86e72b92c847fb391254ebc47c0f0d51":
        _ArchiveCase("AU-ee5ca893d12883df35f1", 46, "pdf", "pdf", "cdn-api.markitdigital.com"),
    "c0de51d6c074432a65021864590f87035d66889c4e55e8d9280006c79ab586c4":
        _ArchiveCase("AU-7c198d219aa1db3e291f", 83, "pdf", "pdf", "wcsecure.weblink.com.au"),
    "cb23be1e28cbd8c2500e275363e46cfa217008de390f716582da6368e65343f1":
        _ArchiveCase("AU-0832169526bb5ec07626", 88, "csv", "government_csv", "dem-sdp.s3-ap-southeast-2.amazonaws.com"),
    "d02c9266e500ee396195a299e15436f4faef5613c2a6393ea6493a6e7c7a5d6f":
        _ArchiveCase("AU-1345edd8165c10930e94", 14, "pdf", "pdf", "www.arultd.com"),
    "e41fa365bd85fe16c468809804da59a3918326cd9990997e0c9ce8535b5e0950":
        _ArchiveCase("AU-0098e17a63e7c05c213f", 93, "html", "html", "www.londonstockexchange.com"),
}
APPROVED_ARCHIVED_SOURCES = tuple(sorted(_CASES))


def _case(digest: str) -> _ArchiveCase:
    if not isinstance(digest, str) or digest not in _CASES:
        raise ValueError("V2 archive SHA is outside the approved five exact editions")
    return _CASES[digest]


def _git_oid(kind: str, payload: bytes) -> str:
    header = f"{kind} {len(payload)}\0".encode("ascii")
    return sha1(header + payload).hexdigest()


def _header(commit: bytes, name: bytes) -> bytes:
    matches = [line[len(name) + 1:] for line in commit.split(b"\n\n", 1)[0].splitlines()
               if line.startswith(name + b" ")]
    if len(matches) != 1:
        raise ValueError("V2 commit header is missing or ambiguous")
    return matches[0]


def _checked_commit_root(commit: bytes) -> str:
    if _git_oid("commit", commit) != V2_COMMIT:
        raise ValueError("V2 archive commit fingerprint does not match the fixed scientific ref")
    root = _header(commit, b"tree").decode("ascii")
    if not _SHA1.fullmatch(root):
        raise ValueError("V2 commit has an invalid tree")
    return root


def _git_clock(header: bytes) -> datetime:
    match = _GIT_CLOCK.fullmatch(header)
    if match is None or int(match[3]) > 23 or int(match[4]) > 59:
        raise ValueError("V2 commit lacks an authenticated offset timestamp")
    sign = 1 if match[2] == b"+" else -1
    offset = timedelta(minutes=sign * (int(match[3]) * 60 + int(match[4])))
    return datetime.fromtimestamp(int(match[1]), utc(offset))


def _commit_time(commit: bytes) -> datetime:
    authored = _git_clock(_header(commit, b"author"))
    committed = _git_clock(_header(commit, b"committer"))
    if authored > committed:
        raise ValueError("V2 archive has a conflicting Git chronology")
    return committed


def _tree_entry(tree: bytes, name: bytes, *, directory: bool) -> str:
    matches, start = [], 0
    while start < len(tree):
        end = tree.find(b"\0", start)
        if end < 0 or end + 21 > len(tree):
            raise ValueError("V2 archive has a malformed tree entry")
        mode, separator, path = tree[start:end].partition(b" ")
        if not separator or not path or b"/" in path or mode not in {b"40000", b"100644", b"100755", b"120000", b"160000"}:
            raise ValueError("V2 archive has an invalid Git tree entry")
        if path == name:
            expected = {b"40000"} if directory else {b"100644", b"100755"}
            if mode not in expected:
                raise ValueError("V2 archive path is not a regular tree or file")
            matches.append(tree[end + 1:end + 21].hex())
        start = end + 21
    if len(matches) != 1:
        raise ValueError("V2 archive path is absent or ambiguous in the fixed tree")
    return matches[0]


def _checked_tree(oid: str, raw: bytes) -> bytes:
    if _git_oid("tree", raw) != oid:
        raise ValueError("V2 archive subtree fingerprint mismatch")
    return raw


def _public_locator(url: str, case: _ArchiveCase) -> bool:
    if not isinstance(url, str) or any(character.isspace() for character in url):
        return False
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.netloc == case.host
            and parsed.path.startswith("/") and not parsed.fragment)


def _snapshot_record(catalogue: bytes, source_sha: str, case: _ArchiveCase) -> dict:
    if sha256(catalogue).hexdigest() != V2_CATALOGUE_SHA256:
        raise ValueError("V2 acquisition catalogue does not match the reviewed fingerprint")
    document = json.loads(catalogue)
    snapshot = document["snapshots"][case.catalogue_index]
    if (snapshot["sha256"] != source_sha or snapshot["kind"] != case.native_kind
            or snapshot["path"] != f"data/snapshots/{source_sha}.{case.kind}"
            or not isinstance(snapshot["key"], str) or not snapshot["key"].strip()
            or not _public_locator(snapshot.get("url"), case)):
        raise ValueError("V2 acquisition catalogue has no matching public source record")
    return snapshot


def _clock_fields(commit: bytes, snapshot: dict, timezone: ZoneInfo, cutoff: str) -> dict:
    if timezone.key != RESEARCH_TIMEZONE or date.fromisoformat(cutoff).isoformat() != cutoff:
        raise ValueError("V2 archive evidence requires a Taipei calendar cutoff")
    committed = _commit_time(commit)
    upper_bound = committed.astimezone(timezone).date()
    if upper_bound >= date.fromisoformat(cutoff):
        raise ValueError("V2 archive commit is on or after the research cutoff")
    acquired_at = snapshot.get("acquired_at")
    acquired = datetime.fromisoformat(acquired_at)
    if acquired.utcoffset() is None or acquired > committed:
        raise ValueError("V2 acquisition and commit chronology disagree")
    if available := snapshot.get("available_date"):
        if date.fromisoformat(available) > upper_bound:
            raise ValueError("V2 availability cannot follow the commit that contains the edition")
    return {"acquired_at": acquired_at, "public_on": upper_bound.isoformat(),
            "v2_committer_at": committed.isoformat(), "v2_catalogue_available_date": available}


def _objects(commit: bytes, read_tree, read_catalogue):
    root_oid = _checked_commit_root(commit)
    root = _checked_tree(root_oid, read_tree(root_oid))
    data_oid = _tree_entry(root, b"data", directory=True)
    data = _checked_tree(data_oid, read_tree(data_oid))
    snapshots_oid = _tree_entry(data, b"snapshots", directory=True)
    snapshots = _checked_tree(snapshots_oid, read_tree(snapshots_oid))
    catalogue_oid = _tree_entry(data, b"manifest.json", directory=False)
    catalogue = read_catalogue(catalogue_oid)
    if _git_oid("blob", catalogue) != catalogue_oid:
        raise ValueError("V2 archive acquisition catalogue is not the blob pinned by the commit")
    return snapshots, catalogue, {root_oid: root, data_oid: data, snapshots_oid: snapshots}


def _verified_fields(source_sha, original, snapshot, snapshots, commit, case, timezone, cutoff):
    blob_oid = _tree_entry(snapshots, snapshot["path"].rsplit("/", 1)[-1].encode(), directory=False)
    if sha256(original).hexdigest() != source_sha or _git_oid("blob", original) != blob_oid:
        raise ValueError("Original bytes do not match the exact V2 snapshot and SHA-256")
    clocks = _clock_fields(commit, snapshot, timezone, cutoff)
    return {
        "schema": ARCHIVED_PUBLICATION_SCHEMA, "source_sha256": source_sha,
        "project_ids": [case.project_id], "kind": case.kind, "bytes": len(original),
        "url": snapshot["url"], "source_key": snapshot["key"],
        "v2_commit": V2_COMMIT, "v2_snapshot_path": snapshot["path"], "v2_blob_oid": blob_oid,
        "v2_catalogue_path": V2_CATALOGUE_PATH, "v2_catalogue_locator": f"/snapshots/{case.catalogue_index}",
        "v2_catalogue_sha256": V2_CATALOGUE_SHA256,
        **clocks,
    }


def _unpack(encoded, limit: int) -> bytes:
    if not isinstance(encoded, str) or len(encoded) > limit * 4 // 3 + 4:
        raise ValueError("V2 archive proof object exceeds the supported size")
    decoded = b64decode(encoded, validate=True)
    if len(decoded) > limit:
        raise ValueError("V2 archive proof object exceeds the supported size")
    return decoded


def verify_archived_publication(record: dict, *, original: bytes, timezone: ZoneInfo, reference_sha: str,
                                cutoff: str = RESEARCH_CUTOFF) -> TemporalEvidence:
    """Authenticate the exact PDF, HTML or native CSV and its portable Git proof."""
    try:
        source_sha = record["source_sha256"]
        case = _case(source_sha)
        encoded = record["v2_objects"]
        commit = _unpack(encoded["commit"], 16_384)
        snapshots, catalogue, trees = _objects(
            commit, lambda oid: _unpack(encoded["trees"][oid], 262_144),
            lambda _: _unpack(encoded["catalogue"], 1_048_576),
        )
        fields = _verified_fields(source_sha, original, _snapshot_record(catalogue, source_sha, case), snapshots,
                                  commit, case, timezone, cutoff)
        if encoded.keys() != {"commit", "trees", "catalogue"} or encoded["trees"].keys() != trees.keys():
            raise ValueError("V2 archive proof contains unbound Git objects")
        if record != {**fields, "v2_objects": encoded}:
            raise ValueError("V2 archive proof disagrees with its original path, scope or acquisition")
        if sha256(canonical_json(record).encode() + b"\n").hexdigest() != reference_sha:
            raise ValueError("V2 archive envelope reference fingerprint mismatch")
    except (AttributeError, IndexError, KeyError, TypeError, UnicodeError) as error:
        raise ValueError("V2 archive proof structure is invalid") from error
    return TemporalEvidence(source_sha, ARCHIVED_V2_PUBLICATION, fields["public_on"],
                            f"sha256:{reference_sha}", reference_sha)


def _read_git(repository: Path, kind: str, oid: str) -> bytes:
    try:
        return subprocess.run(
            ["git", "-C", str(repository), "--no-replace-objects", "cat-file", kind, oid],
            capture_output=True, check=True,
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
        ).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError("Fixed V2 Git object unavailable for offline evidence creation") from error


def archived_snapshot_paths(repository: Path) -> dict[str, str]:
    """List fixed archived snapshots for byte recovery, independent of date eligibility."""
    payload = _read_git(repository, "blob", f"{V2_COMMIT}:{V2_CATALOGUE_PATH}")
    if sha256(payload).hexdigest() != V2_CATALOGUE_SHA256:
        raise ValueError("V2 acquisition catalogue does not match the reviewed fingerprint")
    return {row["sha256"]: row["path"] for row in json.loads(payload)["snapshots"] if row.get("path") and row.get("sha256")}


def read_archived_snapshot(repository: Path, digest: str, path: str) -> bytes:
    """Read an exact original without borrowing any of the V2 time or selection rules."""
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or not re.fullmatch(rf"data/snapshots/{digest}\.[a-z0-9]+", path):
        raise ValueError("V2 snapshot path does not identify the requested SHA")
    payload = _read_git(repository, "blob", f"{V2_COMMIT}:{path}")
    if sha256(payload).hexdigest() != digest:
        raise ValueError("V2 snapshot bytes do not match the requested SHA")
    return payload


def make_archived_publication(repository: Path, source_sha256: str) -> dict:
    """Build evidence offline from readonly, fixed V2 Git objects."""
    case = _case(source_sha256)
    commit = _read_git(repository, "commit", V2_COMMIT)
    snapshots, catalogue, trees = _objects(
        commit, lambda oid: _read_git(repository, "tree", oid), lambda oid: _read_git(repository, "blob", oid),
    )
    snapshot = _snapshot_record(catalogue, source_sha256, case)
    blob = _tree_entry(snapshots, snapshot["path"].rsplit("/", 1)[-1].encode(), directory=False)
    original = _read_git(repository, "blob", blob)
    record = _verified_fields(source_sha256, original, snapshot, snapshots, commit, case,
                              ZoneInfo(RESEARCH_TIMEZONE), RESEARCH_CUTOFF)
    return {**record, "v2_objects": {"commit": b64encode(commit).decode("ascii"),
                                  "trees": {oid: b64encode(raw).decode("ascii") for oid, raw in trees.items()},
                                  "catalogue": b64encode(catalogue).decode("ascii")}}
