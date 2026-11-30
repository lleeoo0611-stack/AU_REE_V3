"""Exact Git-object and chronology regressions for archive publication evidence."""

from base64 import b64encode
from copy import deepcopy
from datetime import datetime
from hashlib import sha1, sha256
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from au_ree_v3 import archived_publication as archive
from au_ree_v3.contracts import canonical_json
from au_ree_v3.contracts.temporal import ARCHIVED_V2_PUBLICATION, TemporalEvidence, evaluate_temporal


_TAIPEI = ZoneInfo("Asia/Taipei")
_SOURCE = b"%PDF-1.7\nfixture exact source"
_SHA = sha256(_SOURCE).hexdigest()
_URL = "https://example.org/exact.pdf"


def _oid(kind: str, data: bytes) -> str:
    return sha1(f"{kind} {len(data)}\0".encode() + data).hexdigest()


def _entry(mode: str, name: str, oid: str) -> bytes:
    return f"{mode} {name}\0".encode() + bytes.fromhex(oid)


def _b64(data: bytes) -> str:
    return b64encode(data).decode("ascii")


def _reference(record: dict) -> str:
    return sha256(canonical_json(record).encode() + b"\n").hexdigest()


def _fixture(*, committed="2026-11-25T15:51:36+08:00", acquired="2026-11-03T08:31:30+00:00", url=_URL,
             blob_mode="100644", blob_bytes=_SOURCE, author_offset=0):
    source_path = f"data/snapshots/{_SHA}.pdf"
    catalogue = json.dumps({"snapshots": [{"key": "issuer-report", "kind": "pdf", "url": url,
                                            "sha256": _SHA, "path": source_path,
                                            "acquired_at": acquired, "available_date": "2026-11-03"}]}).encode()
    snapshots = _entry(blob_mode, f"{_SHA}.pdf", _oid("blob", blob_bytes))
    data_tree = (_entry("100644", "manifest.json", _oid("blob", catalogue)) +
                 _entry("40000", "snapshots", _oid("tree", snapshots)))
    root = _entry("40000", "data", _oid("tree", data_tree))
    epoch = int(datetime.fromisoformat(committed).timestamp())
    offset = datetime.fromisoformat(committed).strftime("%z")
    commit = (f"tree {_oid('tree', root)}\nauthor Fixture <fixture@example.org> {epoch + author_offset} {offset}\n"
              f"committer Fixture <fixture@example.org> {epoch} {offset}\n\nReviewed source\n").encode()
    pin = _oid("commit", commit)
    record = {
        "schema": archive.ARCHIVED_PUBLICATION_SCHEMA, "source_sha256": _SHA, "project_ids": ["AU-FIXTURE"],
        "kind": "pdf", "bytes": len(_SOURCE), "url": url, "source_key": "issuer-report",
        "acquired_at": acquired, "public_on": datetime.fromisoformat(committed).astimezone(_TAIPEI).date().isoformat(),
        "v2_commit": pin, "v2_committer_at": committed, "v2_snapshot_path": source_path,
        "v2_blob_oid": _oid("blob", blob_bytes), "v2_catalogue_path": "data/manifest.json",
        "v2_catalogue_locator": "/snapshots/0", "v2_catalogue_available_date": "2026-11-03",
        "v2_catalogue_sha256": sha256(catalogue).hexdigest(),
        "v2_objects": {"commit": _b64(commit), "catalogue": _b64(catalogue),
                      "trees": {_oid("tree", tree): _b64(tree) for tree in (root, data_tree, snapshots)}},
    }
    return record, patch.multiple(archive, V2_COMMIT=pin, V2_CATALOGUE_SHA256=sha256(catalogue).hexdigest(),
                                  _CASES={_SHA: SimpleNamespace(project_id="AU-FIXTURE", catalogue_index=0,
                                                               kind="pdf", native_kind="pdf", host="example.org")})


def _verify(record, *, original=_SOURCE, reference=None, cutoff=archive.RESEARCH_CUTOFF):
    return archive.verify_archived_publication(record, original=original, timezone=_TAIPEI,
                                               reference_sha=reference or _reference(record), cutoff=cutoff)


class ArchivedPublicationTests(unittest.TestCase):
    def test_exact_commit_tree_blob_and_public_acquisition_verify_without_git(self):
        record, trust = _fixture()
        with trust, patch("subprocess.run", side_effect=AssertionError("proof replay called Git")):
            result = _verify(record)
        self.assertEqual(result.source_sha256, _SHA)
        self.assertEqual(result.public_on, "2026-11-25")
        self.assertEqual(result.kind, ARCHIVED_V2_PUBLICATION)
        self.assertEqual(result.reference_sha256, _reference(record))
        self.assertEqual(result.reference, "sha256:" + _reference(record))

    def test_same_url_different_raw_bytes_and_unapproved_scope_fail(self):
        record, trust = _fixture()
        with trust:
            with self.assertRaisesRegex(ValueError, "Original bytes"):
                _verify(record, original=_SOURCE + b"additional edition")
            with self.assertRaisesRegex(ValueError, "original path, scope"):
                _verify({**record, "project_ids": ["AU-FIXTURE", "AU-OTHER"]})
            with self.assertRaisesRegex(ValueError, "outside the approved"):
                _verify({**record, "source_sha256": "a" * 64})

    def test_resealing_altered_commit_tree_or_catalogue_does_not_authenticate(self):
        for name, failure in (("commit", "commit fingerprint"),
                              ("catalogue", "catalogue is not the blob"),
                              ("trees", "subtree fingerprint")):
            with self.subTest(object=name):
                record, trust = _fixture()
                altered = deepcopy(record)
                stored = altered["v2_objects"]
                if name == "trees":
                    stored["trees"][next(iter(stored["trees"]))] = _b64(b"invalid tree")
                else:
                    stored[name] = _b64(b"invalid " + name.encode())
                with trust, self.assertRaisesRegex(ValueError, failure):
                    _verify(altered)

    def test_blob_path_cannot_be_a_symlink_or_prove_another_object(self):
        cases = [({"blob_mode": "120000"}, "not a regular"), ({"blob_bytes": b"wrong blob"}, "Original bytes")]
        for kwargs, failure in cases:
            with self.subTest(kwargs=kwargs):
                record, trust = _fixture(**kwargs)
                with trust, self.assertRaisesRegex(ValueError, failure):
                    _verify(record)

    def test_missing_or_nonpublic_catalogue_url_cannot_supply_temporal_evidence(self):
        for url in (None, "", "https://reader:pass@example.org/file", "https://127.0.0.1/report.pdf"):
            with self.subTest(url=url):
                record, trust = _fixture(url=url)
                with trust, self.assertRaisesRegex(ValueError, "no matching public source record"):
                    _verify(record)

    def test_cutoff_day_uses_taipei_offset_and_is_strict(self):
        record, trust = _fixture(committed="2026-11-27T16:00:00+00:00")
        self.assertEqual(record["public_on"], "2026-11-28")
        with trust, self.assertRaisesRegex(ValueError, "on or after the research cutoff"):
            _verify(record)
        record, trust = _fixture(committed="2026-11-27T15:59:59+00:00")
        with trust:
            self.assertEqual(_verify(record).public_on, "2026-11-27")

    def test_conflicting_acquisition_authorship_and_unbound_envelope_are_rejected(self):
        for kwargs, failure in (({"acquired": "2026-11-26T00:00:00+08:00"}, "chronology disagree"),
                                ({"author_offset": 1}, "conflicting Git chronology")):
            record, trust = _fixture(**kwargs)
            with trust, self.assertRaisesRegex(ValueError, failure):
                _verify(record)
        record, trust = _fixture()
        with trust, self.assertRaisesRegex(ValueError, "envelope reference fingerprint mismatch"):
            _verify(record, reference="a" * 64)

    def test_temporal_join_preserves_independent_proof_and_detects_conflict(self):
        record, trust = _fixture()
        with trust:
            proof = _verify(record)
        publisher = TemporalEvidence(_SHA, "PUBLISHER_EDITION_RECORD", "2026-11-23", "publisher", "1" * 64)
        args = {"source_sha256": _SHA, "cutoff": "2026-11-28", "observation_role": "DOCUMENT"}
        joined = evaluate_temporal(**args, publication_date="2026-11-23", evidence=[proof, publisher])
        control = evaluate_temporal(**args, publication_date="2026-11-23", evidence=[publisher])
        self.assertEqual((joined.status, control.status), ("ELIGIBLE", "ELIGIBLE"))
        self.assertIs(joined.relies_on_archived_publication, False)
        self.assertEqual(joined.archived_publication_upper_bound, "2026-11-25")
        self.assertEqual(joined.publication_date, "2026-11-23")
        none = evaluate_temporal(**args)
        archive_only = evaluate_temporal(**args, evidence=[proof])
        self.assertEqual((none.status, archive_only.status), ("CANDIDATE", "ELIGIBLE"))
        self.assertIs(archive_only.relies_on_archived_publication, True)
        self.assertIsNone(archive_only.publication_date)
        conflict = evaluate_temporal(**args, publication_date="2026-11-27", evidence=[proof])
        self.assertEqual(conflict.status, "CONFLICT")
