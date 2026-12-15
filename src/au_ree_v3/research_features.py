"""Immutable SQL feature sets and held-out shadow predictions for evidence review."""
from collections import Counter, defaultdict
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re

from .documents import DocumentError, pdf_pages
from .evidence_learning import grouped_folds
from .research_graph import insert, key
from .sources import ContentStore
from .table_role_model import (
    FEATURE_VERSION, MODEL_VERSION, TRAINING_DEPENDENCIES, class_scores, features, fit_coefficients,
)

COVER = "cover-whitespace-first-500-v1"
POLICY = "observation-features-v1"
SCHEMA = (
    """CREATE TABLE report_family(
        sha256 TEXT NOT NULL REFERENCES document_version, version TEXT NOT NULL,
        family TEXT NOT NULL, PRIMARY KEY(sha256, version))""",
    """CREATE TABLE feature_set(
        id TEXT PRIMARY KEY NOT NULL, version TEXT NOT NULL, policy TEXT NOT NULL, grouping_rule TEXT NOT NULL)""",
    """CREATE TABLE feature_row(
        set_id TEXT NOT NULL REFERENCES feature_set, fact_id TEXT NOT NULL REFERENCES fact,
        sha256 TEXT NOT NULL REFERENCES document_version, family TEXT, issuers TEXT NOT NULL CHECK(json_valid(issuers)),
        fold INTEGER CHECK(fold BETWEEN 0 AND 4), split TEXT NOT NULL CHECK(split IN ('train','holdout','quarantine')),
        reason TEXT, vector TEXT NOT NULL CHECK(json_valid(vector)), PRIMARY KEY(set_id,fact_id),
        CHECK((split='quarantine' AND fold IS NULL AND reason IS NOT NULL) OR
              (split!='quarantine' AND fold IS NOT NULL AND family IS NOT NULL AND json_array_length(issuers)>0)))""",
    "CREATE INDEX features_by_split ON feature_row(set_id,split)",
    """CREATE TABLE feature_model(
        id TEXT PRIMARY KEY NOT NULL, set_id TEXT NOT NULL REFERENCES feature_set, version TEXT NOT NULL,
        coefficients TEXT NOT NULL CHECK(json_valid(coefficients)),
        libraries TEXT NOT NULL CHECK(json_valid(libraries)), UNIQUE(id,set_id))""",
    """CREATE TABLE shadow_prediction(
        model_id TEXT NOT NULL, set_id TEXT NOT NULL, fact_id TEXT NOT NULL, label TEXT NOT NULL,
        PRIMARY KEY(model_id,fact_id), FOREIGN KEY(model_id,set_id) REFERENCES feature_model(id,set_id),
        FOREIGN KEY(set_id,fact_id) REFERENCES feature_row(set_id,fact_id))""",
)

_ELIGIBLE = """SELECT f.id, f.project_id, f.sha256, f.quote, f.value, f.metadata, f.status, f.integrity, f.origin, d.document_id
    FROM observation_evidence f JOIN document_version d ON d.sha256=f.sha256
    WHERE d.media_type='application/pdf' AND f.page IS NOT NULL AND length(trim(f.quote))>0"""


def record_cover(db, sha, text):
    """Use the same family definition as the historical grouped-fold harness."""
    cover = " ".join(text.lower().split())[:500]
    if not cover:
        return False
    return insert(db, "report_family", sha256=sha, version=COVER, family=sha256(cover.encode()).hexdigest())


def register_families(db, cas):
    """One-time cover index for archived editions. No external I/O during feature builds."""
    originals = ContentStore(Path(cas))
    rows = db.execute(f"""SELECT DISTINCT sha256 FROM ({_ELIGIBLE})
        WHERE integrity='EXACT_SHA' AND sha256 NOT IN (SELECT sha256 FROM report_family WHERE version=?)
        ORDER BY sha256""", (COVER,))
    counts = Counter()
    for sha, in rows:
        try:
            pages = pdf_pages(originals.read(sha), 1)
        except (DocumentError, FileNotFoundError):
            counts["unavailable"] += 1
        else:
            counts["indexed" if record_cover(db, sha, pages[0]) else "blank"] += 1
    return dict(counts)


def _issuer_keys(db):
    keys = defaultdict(set)
    sql = """SELECT project_id,quantity,value FROM observation_evidence
        WHERE quantity IN ('developer','listing') AND subject_id=project_id
          AND integrity='EXACT_SHA' AND status IN ('formal','verified','candidate')"""
    for pid, kind, value in db.execute(sql):
        if kind == "listing":
            match = re.fullmatch(r"(?:(ASX|LSE|TSX|AIM)\s*:\s*)?([A-Z][A-Z0-9]{1,5})", value.strip())
            if match and match[2] not in {"NA", "NONE", "NIL", "NULL", "FALSE", "TRUE", "YES", "NO", "OTHER"}:
                keys[pid].add((match[1] or "ASX") + ":" + match[2])
        else:
            name = re.sub(r"\b(?:limited|ltd|plc|pty)\b|\W", "", value.casefold())
            if name not in {"", "na", "none", "unknown", "unbound", "unresolved"}:
                keys[pid].add("issuer:" + name)
    return keys


def _holdout(grouped, folds, labeled):
    """Choose a whole fold by available direct support, before fitting or scoring."""
    if len(set(folds.values())) < 2:
        return None
    support = Counter(folds[r["sha"]] for r in grouped if r["id"] in labeled)
    if len(support) < 2:
        # A lone direct group cannot supply an independent evaluation.
        return min(set(folds.values()) - set(support))
    total = sum(support.values())
    return min(support, key=lambda fold: (abs(5 * support[fold] - total), fold))


def _vector(meta, quote, literal):
    binding = json.loads(meta).get("binding")
    tiers = binding.get("header_tier_anchors", []) if isinstance(binding, dict) else []
    header = " ".join(s["text"] for s in tiers)
    return features(dict(geometry={}, adjacent_rows=[], header=header, caption=quote, literal=literal))


def _rows(db):
    issuers = _issuer_keys(db)
    family = dict(db.execute("SELECT sha256,family FROM report_family WHERE version=?", (COVER,)))
    labeled = {row[0] for row in db.execute(
        "SELECT id FROM fact WHERE status='formal' AND origin='FORMAL_SELECTION'")}
    routed = {row[0] for row in db.execute("SELECT fact_id FROM read_fact WHERE scope_match=0")}
    rows, grouped = [], []
    aliases = defaultdict(set)
    for pid, keys in issuers.items():
        aliases[pid].update(keys)
    for fid, pid, sha, quote, literal, meta, status, integrity, origin, doc in db.execute(_ELIGIBLE + " ORDER BY f.id"):
        if doc:
            aliases[pid].add("edition:" + doc)
        reason = next((why for test, why in [
            (integrity != "EXACT_SHA", "unverified source bytes"),
            (status not in {"formal", "candidate", "verified"}, "not a source observation"),
            (origin in {"FORMAL_DERIVED", "DISPLAY_DERIVATION"}, "derived target"),
            (fid in routed, "unresolved source subject"),
            (not issuers[pid], "issuer unknown"),
            (not family.get(sha), "cover unknown"),
        ] if test), None)
        if not reason:
            grouped.append(dict(pid=pid, sha=sha, family=family[sha], id=fid))
        rows.append(dict(fact_id=fid, sha256=sha, family=family.get(sha), issuers=sorted(issuers[pid]),
                         vector=_vector(meta, quote, literal), reason=reason))
    folds = grouped_folds(grouped, aliases)
    holdout = _holdout(grouped, folds, labeled)
    for row in rows:
        fold = None if row["reason"] else folds[row["sha256"]]
        row.update(fold=fold, split="quarantine" if fold is None else "holdout" if fold == holdout else "train")
    return rows


def overlap(db, set_id):
    """Audit disjointness from persisted memberships, including transitive aliases."""
    sql = """WITH members AS (
        SELECT r.*, f.project_id,d.document_id FROM feature_row r JOIN fact f ON f.id=r.fact_id
        JOIN document_version d USING(sha256) WHERE set_id=? AND r.split!='quarantine'
    ), keys AS (
        SELECT split,'source' AS kind,sha256 AS token FROM members
        UNION SELECT split,'project',project_id FROM members
        UNION SELECT split,'cover',family FROM members
        UNION SELECT split,'edition',document_id FROM members WHERE length(document_id)>0
        UNION SELECT split,'issuer',i.value FROM members,json_each(issuers) i
    ) SELECT kind,token FROM keys GROUP BY kind,token HAVING count(DISTINCT split)>1"""
    return db.execute(sql, (set_id,)).fetchall()


def rebuild_features(db):
    """Snapshot deterministic features computed only from SQLite, never from labels or predictions."""
    rows = _rows(db)
    set_id = key(POLICY, FEATURE_VERSION, COVER, rows)
    insert(db, "feature_set", id=set_id, version=FEATURE_VERSION, policy=POLICY, grouping_rule=COVER)
    for row in rows:
        insert(db, "feature_row", set_id=set_id, **row)
    if overlap(db, set_id):
        raise ValueError("overlapping train and holdout membership")
    counts = Counter(row["split"] for row in rows)
    return {"set_id": set_id, "rows": len(rows), "overlaps": 0, **{k: counts[k] for k in ("train", "holdout", "quarantine")}}


def fit_shadow(db, set_id):
    """Optional training. Only formal direct facts supply labels. No promotion path."""
    if overlap(db, set_id):
        raise ValueError("overlapping train and holdout membership")
    query = """SELECT r.fact_id, r.vector, r.split, f.quantity, f.status, f.origin FROM feature_row r
        JOIN fact f ON f.id=r.fact_id WHERE r.set_id=? AND r.split!='quarantine' ORDER BY r.fact_id"""
    training, held, actual = [], [], {}
    for fid, vector, split, label, status, origin in db.execute(query, (set_id,)):
        if split == "holdout":
            held.append((fid, json.loads(vector)))
            if status == "formal" and origin == "FORMAL_SELECTION":
                actual[fid] = label
        elif status == "formal" and origin == "FORMAL_SELECTION":
            training.append((json.loads(vector), label))
    if not held or len({label for _, label in training}) < 2:
        raise ValueError("insufficient direct training labels or independent documents")
    coefficients = fit_coefficients(training)
    libraries = {name: version(name) for name in TRAINING_DEPENDENCIES}
    model_id = key(set_id, MODEL_VERSION, coefficients, libraries)
    insert(db, "feature_model", id=model_id, set_id=set_id, version=MODEL_VERSION,
           coefficients=coefficients, libraries=libraries)
    correct = 0
    for fid, vector in held:
        scores = class_scores(coefficients, vector)
        label = coefficients["classes"][max(range(len(scores)), key=scores.__getitem__)]
        correct += int(actual.get(fid) == label)
        insert(db, "shadow_prediction", model_id=model_id, set_id=set_id, fact_id=fid, label=label)
    return dict(model_id=model_id, labels=len(training), predictions=len(held),
                direct_support=len(actual), direct_correct=correct)
