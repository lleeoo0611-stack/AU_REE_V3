"""Content-addressed native PDF views with independently verifiable replicas."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .sources import ContentStore

try:
    import fcntl
except ImportError:
    fcntl = None


SCHEMA = "pdf-parse-cache-v1"
_ACTIVE = ContextVar("pdf_parse_cache", default=None)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


@lru_cache(maxsize=16)
def parser_source_fingerprint(*modules):
    """Fingerprint the known parser modules without including their install paths."""
    root = Path(__file__).parent
    returns = {module: sha256((root / module).read_bytes()).hexdigest() for module in modules}
    return sha256(_json(returns)).hexdigest()


@dataclass(frozen=True, slots=True)
class PDFViewKey:
    source_sha256: str
    parser: str
    version: str
    fingerprint: str
    parameters: dict = field(default_factory=dict)

    def metadata(self):
        return {"source_sha256": self.source_sha256, "parser": self.parser, "version": self.version,
                "fingerprint": self.fingerprint, "parameters": self.parameters}


class PDFParseCache:
    """Keep derived records outside the original source inventory."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.objects = ContentStore(self.root)
        self.hits = self.misses = self.unavailable = 0

    def _reference(self, key_sha256):
        return self.root / "refs" / key_sha256

    @contextmanager
    def _lock(self, key_sha256):
        path = self.root / "locks" / key_sha256
        handle = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = path.open("ab")
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        except OSError:
            if handle is not None:
                handle.close()
            yield False
        else:
            with handle:
                yield True

    def _read(self, reference):
        if reference.is_symlink():
            raise ValueError("Cache reference is a symbolic link")
        digest = reference.read_text(encoding="ascii")
        record = json.loads(gzip.decompress(self.objects.read(digest)))
        if (set(record) != {"schema", "key", "payload"} or record["schema"] != SCHEMA
                or sha256(_json(record["key"])).hexdigest() != reference.name):
            raise ValueError("Cache object disagrees with its source and parser key")
        return digest, record

    def _load(self, reference, decode):
        try:
            _, record = self._read(reference)
            return decode(record["payload"])
        except (OSError, ValueError, TypeError, KeyError, EOFError):
            return None

    def _index(self, reference, digest):
        reference.parent.mkdir(parents=True, exist_ok=True)
        staging_path = None
        try:
            with NamedTemporaryFile(dir=reference.parent, delete=False) as staged:
                staging_path = Path(staged.name)
                staged.write(digest.encode("ascii"))
            os.replace(staging_path, reference)
        finally:
            if staging_path is not None:
                staging_path.unlink(missing_ok=True)

    def get_or_build(self, key: PDFViewKey, compute, encode, decode):
        metadata = key.metadata()
        key_sha256 = sha256(_json(metadata)).hexdigest()
        reference = self._reference(key_sha256)
        if (value := self._load(reference, decode)) is not None:
            self.hits += 1
            return value
        # Recheck under a key-local lock so concurrent readers compute once.
        with self._lock(key_sha256) as locked:
            if locked and (value := self._load(reference, decode)) is not None:
                self.hits += 1
                return value
            self.misses += 1
            value = compute()
            if locked:
                self._save(reference, metadata, value, encode)
            else:
                self.unavailable += 1
            return value

    def _save(self, reference, metadata, value, encode):
        try:
            payload = _json({"schema": SCHEMA, "key": metadata, "payload": encode(value)})
            digest = self.objects.put(gzip.compress(payload, mtime=0))
            self._index(reference, digest)
        except (OSError, ValueError):
            self.unavailable += 1

    def inventory(self):
        """Read each referenced derived object and verify its parser identity."""
        results = {}
        for reference in sorted((self.root / "refs").glob("*")):
            if reference.name.startswith("."):
                continue
            digest, record = self._read(reference)
            results[reference.name] = {"object_sha256": digest, **record["key"]}
        return results

    def replicate(self, target):
        """Copy verified derived objects to a distinct local CAS and compare identities."""
        if self.root.resolve() == target.root.resolve():
            raise ValueError("PDF parse cache replica requires a distinct store")
        expected = self.inventory()
        for key_sha256, identity in expected.items():
            digest = identity["object_sha256"]
            copied = target.objects.put(self.objects.read(digest))
            if copied != digest:
                raise ValueError("PDF parse cache replica changed object SHA-256")
            target._index(target._reference(key_sha256), copied)
        if target.inventory() != expected:
            raise ValueError("PDF parse cache replica and primary inventories differ")
        return expected

    def statistics(self):
        return {"hits": self.hits, "misses": self.misses, "unavailable": self.unavailable}


def active_pdf_parse_cache():
    return _ACTIVE.get()


@contextmanager
def using_pdf_parse_cache(root):
    """Opt an execution scope into persistent parsed views."""
    cache = PDFParseCache(root)
    token = _ACTIVE.set(cache)
    try:
        yield cache
    finally:
        _ACTIVE.reset(token)
