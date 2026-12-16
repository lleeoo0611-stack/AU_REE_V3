"""SQLite repository for immutable versions and explicit observation transitions."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar

from .contracts import (
    AcceptedResearchValue,
    ContractViolation,
    DerivedValue,
    Entity,
    EntityKind,
    EntityRelationship,
    EvidenceAnchor,
    NormalizedObservation,
    RawObservation,
    Record,
    ResearchRelease,
    ResourceScope,
    Source,
    ValidatedObservation,
    ValidationOutcome,
    canonical_json,
)
from .contracts.temporal import TEMPORAL_POLICY_VERSION, TemporalDecision, evaluate_temporal
from .contracts.milestone import valid_event
from .research_schema import ADMISSION_SCHEMA, MEASUREMENT_SCHEMA, SCHEMA as RESEARCH_SCHEMA
from .derived_value_admission import validate_scientific_derivation
from .resource_adjudication import publication_bound_origin
from .resource_policy import (
    CENSUS_RESOURCE_RULE, CENSUS_RESOURCE_USE, MCDA_RESOURCE_USE, NATIVE_RESOURCE_CANDIDATE, RESOURCE_RULE,
    EFFECTIVE_DATE_BY_PUBLICATION, EFFECTIVE_DATE_PUBLICATION_RULE,
    ESTIMATE_DATE_UPPER_BOUND, FIRST_PUBLICATION_UPPER_BOUND, FIRST_PUBLIC_RESOURCE_RULE, RELEASE_PIN,
    RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256,
)
from .semantics import SemanticAssessment, SemanticStatus, assess_semantic_use

APPLICATION_ID = 0x41555233
SCHEMA_VERSION = 6


def _resource_date_upper_bound(raw, source):
    payload = json.loads(raw.original_payload)
    date = payload.get("effective_date_upper_bound")
    proof = payload.get("estimate_date_evidence")
    flagged = EFFECTIVE_DATE_BY_PUBLICATION in payload.get("research_flags", ())
    if date is None and proof is None and not flagged:
        return None, None, None
    try:
        origin = publication_bound_origin(payload.get("reaffirmed_estimate_evidence"), proof, raw.source_sha,
                                         source.publication_date)
    except (KeyError, TypeError, ValueError) as error:
        raise ContractViolation("Resource publication bound lacks an exact reaffirmed estimate origin") from error
    subject = origin.source_sha256 if origin else raw.source_sha
    expected_date = origin.publication_date if origin else source.publication_date
    if (not isinstance(proof, dict) or date != proof.get("date") or date != expected_date
            or raw.effective_date is not None or raw.observation_role != "HISTORICAL_MEASUREMENT"
            or payload.get("extraction_strategy") != "native-resource-table-v1"
            or payload.get("date_basis") != ESTIMATE_DATE_UPPER_BOUND
            or proof.get("rule") != FIRST_PUBLIC_RESOURCE_RULE or proof.get("mode") != FIRST_PUBLICATION_UPPER_BOUND
            or proof.get("source_sha256") != subject
            or not all(proof.get(key) for key in ("locator", "quote", "date_witness", "caption_evidence"))):
        raise ContractViolation("Resource publication upper bound requires exact statement evidence")
    policy = proof.get("estimate_publication_policy")
    if (flagged and policy != EFFECTIVE_DATE_PUBLICATION_RULE) or (not flagged and policy is not None):
        raise ContractViolation("Resource publication upper bound requires its versioned method flag")
    return date, policy, origin


def _validate_resource_chemistry(raw, candidate, scope):
    payload = json.loads(raw.original_payload)
    if "chemical_correction" not in payload:
        return
    from .cerium_reconciliation import replay_cerium_quantity

    proof = payload.get("chemical_reconciliation")
    if not isinstance(proof, dict) or proof.get("quantities", {}).get(raw.variable) != payload["chemical_correction"]:
        raise ContractViolation("Resource chemistry normalization requires exact original quantity evidence")
    try:
        replay_cerium_quantity(raw, candidate, scope, proof)
    except (ArithmeticError, KeyError, TypeError, ValueError) as error:
        raise ContractViolation("Resource chemistry normalization could not be replayed") from error


def _verified_resource_material(raw, candidate, scope, anchor):
    payload = json.loads(raw.original_payload)
    if "heavy_mineral_conversion" not in payload:
        return False
    from .resource_basis import replay_heavy_mineral_grade

    try:
        replay_heavy_mineral_grade(raw, candidate, scope)
        proof = payload["heavy_mineral_conversion"]
        witnesses = (proof["grade_value"], proof["hm_value"])
        if any(witness["physical_page"] != anchor.page or
               anchor.quote[witness["start_column"] - 1:witness["end_column"]] != witness["text"]
               for witness in witnesses):
            raise ValueError("Heavy-mineral inputs must match exact spans of their native row anchor")
    except (ArithmeticError, KeyError, TypeError, ValueError) as error:
        raise ContractViolation("Resource material normalization could not be replayed") from error
    return True

_MIGRATIONS = {
    1: (
        """CREATE TABLE sources (
            source_key TEXT NOT NULL, sha256 TEXT NOT NULL, source_version TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(source_key, sha256), UNIQUE(source_key, source_version)
        )""",
        """CREATE TABLE verified_sources (
            source_key TEXT NOT NULL, sha256 TEXT NOT NULL, byte_count INTEGER NOT NULL CHECK(byte_count >= 0),
            PRIMARY KEY(source_key, sha256), FOREIGN KEY(source_key, sha256) REFERENCES sources
        )""",
        """CREATE TABLE entities (
            entity_id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL, native_namespace TEXT NOT NULL,
            native_id TEXT NOT NULL, parent_id TEXT REFERENCES entities, payload TEXT NOT NULL,
            UNIQUE(kind, native_namespace, native_id)
        )""",
        """CREATE TABLE scopes (
            scope_id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL REFERENCES entities,
            deposit_id TEXT REFERENCES entities, parent_scope_id TEXT REFERENCES scopes, payload TEXT NOT NULL
        )""",
        """CREATE TABLE anchors (
            anchor_id TEXT PRIMARY KEY NOT NULL, source_key TEXT NOT NULL, source_sha TEXT NOT NULL,
            payload TEXT NOT NULL, FOREIGN KEY(source_key, source_sha) REFERENCES sources
        )""",
        """CREATE TABLE relationships (
            relationship_id TEXT PRIMARY KEY NOT NULL, subject_id TEXT NOT NULL REFERENCES entities,
            object_id TEXT NOT NULL REFERENCES entities, anchor_id TEXT NOT NULL REFERENCES anchors,
            payload TEXT NOT NULL
        )""",
        """CREATE TABLE raw_observations (
            raw_record_id TEXT PRIMARY KEY NOT NULL, observation_id TEXT NOT NULL,
            project_id TEXT NOT NULL REFERENCES entities,
            scope_id TEXT NOT NULL REFERENCES scopes, source_key TEXT NOT NULL, source_sha TEXT NOT NULL,
            anchor_id TEXT REFERENCES anchors, payload TEXT NOT NULL, FOREIGN KEY(source_key, source_sha) REFERENCES sources
        )""",
        """CREATE INDEX raw_by_observation_id ON raw_observations(observation_id)""",
        """CREATE TABLE candidates (
            candidate_id TEXT PRIMARY KEY NOT NULL, raw_record_id TEXT NOT NULL REFERENCES raw_observations,
            payload TEXT NOT NULL
        )""",
        """CREATE TABLE validations (
            validation_id TEXT PRIMARY KEY NOT NULL, candidate_id TEXT NOT NULL REFERENCES candidates,
            payload TEXT NOT NULL
        )""",
        """CREATE TABLE validation_anchors (
            validation_id TEXT NOT NULL REFERENCES validations, anchor_id TEXT NOT NULL REFERENCES anchors,
            PRIMARY KEY(validation_id, anchor_id)
        )""",
        """CREATE TABLE releases (
            release_id TEXT PRIMARY KEY NOT NULL, payload TEXT NOT NULL
        )""",
        """CREATE TABLE release_projects (
            release_id TEXT NOT NULL REFERENCES releases, project_id TEXT NOT NULL REFERENCES entities,
            PRIMARY KEY(release_id, project_id)
        )""",
        """CREATE TABLE accepted_values (
            acceptance_id TEXT PRIMARY KEY NOT NULL, validation_id TEXT NOT NULL REFERENCES validations,
            release_id TEXT NOT NULL REFERENCES releases, selection_key TEXT NOT NULL, payload TEXT NOT NULL,
            UNIQUE(release_id, selection_key)
        )""",
        """CREATE INDEX accepted_values_by_release ON accepted_values(release_id, validation_id)""",
        """CREATE TABLE derived_values (
            derived_id TEXT PRIMARY KEY NOT NULL, release_id TEXT NOT NULL REFERENCES releases,
            project_id TEXT NOT NULL REFERENCES entities, scope_id TEXT NOT NULL REFERENCES scopes,
            payload TEXT NOT NULL
        )""",
        """CREATE TABLE derived_inputs (
            derived_id TEXT NOT NULL REFERENCES derived_values, position INTEGER NOT NULL,
            raw_record_id TEXT NOT NULL REFERENCES raw_observations, PRIMARY KEY(derived_id, position)
        )""",
    ),
    2: (
        """CREATE TABLE temporal_decisions (
            validation_id TEXT PRIMARY KEY NOT NULL REFERENCES validations,
            raw_record_id TEXT NOT NULL REFERENCES raw_observations,
            source_key TEXT NOT NULL, source_sha TEXT NOT NULL, cutoff TEXT NOT NULL,
            policy_version TEXT NOT NULL, decision_id TEXT NOT NULL, payload TEXT NOT NULL,
            FOREIGN KEY(source_key, source_sha) REFERENCES sources
        )""",
    ),
    3: (
        """CREATE TABLE semantic_assessments (
            assessment_id TEXT PRIMARY KEY NOT NULL, purpose TEXT NOT NULL,
            policy_version TEXT NOT NULL, source_sha256 TEXT NOT NULL, payload TEXT NOT NULL
        )""",
        """CREATE TABLE semantic_assessment_inputs (
            assessment_id TEXT NOT NULL REFERENCES semantic_assessments,
            raw_record_id TEXT NOT NULL REFERENCES raw_observations,
            PRIMARY KEY(assessment_id, raw_record_id)
        )""",
        """CREATE TABLE semantic_assessment_anchors (
            assessment_id TEXT NOT NULL REFERENCES semantic_assessments,
            anchor_id TEXT NOT NULL REFERENCES anchors, PRIMARY KEY(assessment_id, anchor_id)
        )""",
        """CREATE INDEX temporal_decision_by_raw_and_id ON temporal_decisions(raw_record_id, decision_id)""",
    ),
    4: RESEARCH_SCHEMA,
    5: MEASUREMENT_SCHEMA,
    6: ADMISSION_SCHEMA,
}

# Each entry lists the table, stable key and relational fields in its JSON payload.
_TABLES = {
    Source: ("sources", ("source_key", "sha256"), ("source_version",)),
    Entity: ("entities", ("entity_id",), ("kind", "native_namespace", "native_id", "parent_id")),
    ResourceScope: ("scopes", ("scope_id",), ("project_id", "deposit_id", "parent_scope_id")),
    EntityRelationship: ("relationships", ("relationship_id",), ("subject_id", "object_id", "anchor_id")),
    EvidenceAnchor: ("anchors", ("anchor_id",), ("source_key", "source_sha")),
    RawObservation: (
        "raw_observations", ("raw_record_id",),
        ("observation_id", "project_id", "scope_id", "source_key", "source_sha", "anchor_id"),
    ),
    NormalizedObservation: ("candidates", ("candidate_id",), ("raw_record_id",)),
    ValidatedObservation: ("validations", ("validation_id",), ("candidate_id",)),
    ResearchRelease: ("releases", ("release_id",), ()),
    AcceptedResearchValue: ("accepted_values", ("acceptance_id",), ("validation_id", "release_id", "selection_key")),
    DerivedValue: ("derived_values", ("derived_id",), ("release_id", "project_id", "scope_id")),
    SemanticAssessment: ("semantic_assessments", ("assessment_id",), ("purpose", "policy_version", "source_sha256")),
}
R = TypeVar("R", bound=Record)


class RecordConflict(ContractViolation):
    """An existing immutable identity was submitted with different contents."""


class SourceDigestMismatch(ContractViolation):
    """Source bytes do not match the declared immutable SHA-256."""


class Store:
    """Apply schema migrations and persist batches through a single SQLite writer."""

    def __init__(self, path: str | Path, *, trusted_temporal_evidence_ids: Iterable[str] = ()):
        self._trusted_temporal_evidence_ids = frozenset(trusted_temporal_evidence_ids)
        self._db = sqlite3.connect(path, isolation_level=None)
        try:
            self._db.execute("PRAGMA foreign_keys = ON")
            self._migrate()
        except BaseException:
            self._db.close()
            raise

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *_exceptions) -> None:
        self._db.close()

    @contextmanager
    def transaction(self):
        """Commit one batch or roll back all its statements on failure."""
        if self._db.in_transaction:
            raise RuntimeError("nested store transactions are unsupported")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield self
            self._db.commit()
        except BaseException:
            self._db.rollback()
            raise

    def _migrate(self) -> None:
        with self.transaction():
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            application_id = self._db.execute("PRAGMA application_id").fetchone()[0]
            if application_id != APPLICATION_ID:
                tables = self._db.execute("SELECT name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'")
                if application_id or version or tables.fetchone():
                    raise ContractViolation("SQLite database does not belong to AU_REE_V3")
                self._db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            if not 0 <= version <= SCHEMA_VERSION:
                raise ContractViolation(f"unsupported SQLite schema version {version}")
            for target in range(version + 1, SCHEMA_VERSION + 1):
                for statement in _MIGRATIONS[target]:
                    if target >= 4:
                        # A restored earlier user_version can contain newer objects.
                        # Only accept an exact definition, never shadow a partial migration.
                        name = statement.replace("UNIQUE INDEX", "INDEX").split()[2].split("(")[0]
                        existing = self._db.execute("SELECT sql FROM sqlite_schema WHERE name=?", (name,)).fetchone()
                        if existing:
                            if existing[0] != statement:
                                raise ContractViolation(f"schema collision for {name}")
                            continue
                    self._db.execute(statement)
                self._db.execute(f"PRAGMA user_version = {target}")

    @property
    def connection(self) -> sqlite3.Connection:
        """Shared typed SQL extensions use the same transaction as the original ledger."""
        return self._db

    def get(self, record_type: type[R], key: str | tuple[str, ...]) -> R | None:
        """Read a record by its versioned key or an unambiguous legacy Observation ID."""
        record = self._get_exact(record_type, key)
        if record is not None or record_type is not RawObservation:
            return record
        observation_id = key[0] if isinstance(key, tuple) else key
        rows = self._db.execute(
            "SELECT payload FROM raw_observations WHERE observation_id = ? LIMIT 2", (observation_id,)
        ).fetchall()
        if len(rows) > 1:
            raise RecordConflict(f"Observation ID {observation_id!r} has multiple editions; supply a raw_record_id")
        return record_type.from_dict(json.loads(rows[0][0])) if rows else None

    def _get_exact(self, record_type: type[R], key: str | tuple[str, ...]) -> R | None:
        table, keys, _ = _TABLES[record_type]
        params = key if isinstance(key, tuple) else (key,)
        if len(params) != len(keys):
            raise ContractViolation(f"{record_type.__name__} requires {len(keys)} key fields")
        where = " AND ".join(f"{field} = ?" for field in keys)
        row = self._db.execute(f"SELECT payload FROM {table} WHERE {where}", params).fetchone()
        return record_type.from_dict(json.loads(row[0])) if row else None

    def records(self, record_type: type[R]) -> list[R]:
        table, keys, _ = _TABLES[record_type]
        rows = self._db.execute(f"SELECT payload FROM {table} ORDER BY {', '.join(keys)}")
        return [record_type.from_dict(json.loads(payload)) for (payload,) in rows]

    def derivations_for_release(self, release_id: str) -> tuple[DerivedValue, ...]:
        rows = self._db.execute(
            "SELECT payload FROM derived_values WHERE release_id = ? ORDER BY derived_id", (release_id,)
        )
        return tuple(DerivedValue.from_dict(json.loads(payload)) for (payload,) in rows)

    def derivation_input_keys(self, derived_id: str) -> tuple[str, ...]:
        rows = self._db.execute(
            "SELECT raw_record_id FROM derived_inputs WHERE derived_id = ? ORDER BY position", (derived_id,)
        )
        return tuple(key for (key,) in rows)

    def raw_for_candidate(self, candidate_id: str) -> RawObservation:
        """Follow the immutable source-edition binding selected at insertion."""
        row = self._db.execute(
            "SELECT raw_record_id FROM candidates WHERE candidate_id = ?", (candidate_id,)
        ).fetchone()
        if row is None:
            raise ContractViolation(f"missing NormalizedObservation {candidate_id!r}")
        return self._required(RawObservation, row[0])

    def accepted_for_release(self, release_id: str) -> list[AcceptedResearchValue]:
        """Read governed selections for downstream research, with archive-only rows excluded."""
        release = self._required(ResearchRelease, release_id)
        if release.temporal_policy_version is None:
            return []
        rows = self._db.execute(
            "SELECT payload FROM accepted_values WHERE release_id = ? ORDER BY acceptance_id", (release_id,)
        )
        accepted = [AcceptedResearchValue.from_dict(json.loads(payload)) for (payload,) in rows]
        for value in accepted:
            self.selection_temporal_trace(value, release)
        return accepted

    def validation_temporal_trace(self, validation_id: str) -> dict | None:
        """Expose the immutable gate receipt, including candidate and conflict decisions."""
        row = self._db.execute(
            "SELECT payload FROM temporal_decisions WHERE validation_id = ?", (validation_id,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def selection_temporal_trace(self, accepted: AcceptedResearchValue, release: ResearchRelease) -> dict:
        """Recheck a stored selection against its raw evidence edition and release pins."""
        if self.get(AcceptedResearchValue, accepted.acceptance_id) != accepted:
            raise ContractViolation("temporal trace requires the stored acceptance")
        if accepted.release_id != release.release_id:
            raise ContractViolation("temporal trace requires the acceptance's immutable release")
        validation = self._required(ValidatedObservation, accepted.validation_id)
        return self.require_temporal_eligible(validation, release)

    def _required(self, record_type: type[R], key: str | tuple[str, ...]) -> R:
        record = self.get(record_type, key)
        if record is None:
            raise ContractViolation(f"missing {record_type.__name__} {key!r}")
        return record

    def _require_transaction(self) -> None:
        if not self._db.in_transaction:
            raise RuntimeError("store writes require transaction()")

    def add_source(self, source: Source, content: bytes) -> bool:
        """Register exact source bytes as verified after computing SHA-256."""
        self._require_transaction()
        actual = hashlib.sha256(content).hexdigest()
        if actual != source.sha256:
            raise SourceDigestMismatch(f"{source.source_key}: expected {source.sha256}, received {actual}")
        self.add(source)
        cursor = self._db.execute(
            "INSERT INTO verified_sources VALUES (?, ?, ?) ON CONFLICT(source_key, sha256) DO NOTHING",
            (source.source_key, source.sha256, len(content)),
        )
        return cursor.rowcount == 1

    def source_verified(self, source_key: str, sha256: str) -> bool:
        return self._db.execute(
            "SELECT 1 FROM verified_sources WHERE source_key = ? AND sha256 = ?", (source_key, sha256)
        ).fetchone() is not None

    def add(self, record: Record) -> bool:
        """Insert an immutable record once. An identical replay returns False."""
        self._require_transaction()
        table, keys, extra_columns = _TABLES[type(record)]
        key = tuple(getattr(record, name) for name in keys)
        existing = self._get_exact(type(record), key)
        payload = record.to_dict()
        if existing is not None:
            if canonical_json(existing.to_dict()) != canonical_json(payload):
                raise RecordConflict(f"{type(record).__name__} {key!r} already has different contents")
            return False

        semantic_inputs = self._validate_semantic_assessment(record) if isinstance(record, SemanticAssessment) else None
        decision = self._validate_links(record) if semantic_inputs is None else None
        columns = (*keys, *extra_columns, "payload")
        placeholders = ", ".join("?" for _ in columns)
        values = [getattr(record, column) for column in columns[:-1]]
        if isinstance(record, NormalizedObservation):
            raw_key = self._candidate_raw_key(record)
            values[-1] = raw_key
        try:
            self._db.execute(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
                (*values, canonical_json(payload)),
            )
        except sqlite3.IntegrityError as error:
            if error.sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE":
                raise RecordConflict(f"{type(record).__name__} {key!r} conflicts with an existing identity: {error}") from error
            raise ContractViolation(str(error)) from error

        if isinstance(record, ValidatedObservation):
            self._db.executemany(
                "INSERT INTO validation_anchors VALUES (?, ?)",
                [(record.validation_id, anchor_id) for anchor_id in record.evidence_anchor_ids],
            )
            raw = self.raw_for_candidate(record.candidate_id)
            self._db.execute(
                "INSERT INTO temporal_decisions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.validation_id, raw.raw_record_id, raw.source_key, raw.source_sha, record.cutoff,
                    TEMPORAL_POLICY_VERSION, decision.decision_id, canonical_json(decision.to_dict()),
                ),
            )
        elif isinstance(record, ResearchRelease):
            self._db.executemany(
                "INSERT INTO release_projects VALUES (?, ?)",
                [(record.release_id, project_id) for project_id in record.cohort],
            )
        elif isinstance(record, DerivedValue):
            self._db.executemany(
                "INSERT INTO derived_inputs VALUES (?, ?, ?)",
                [
                    (record.derived_id, i, self._required(RawObservation, observation_id).raw_record_id)
                    for i, observation_id in enumerate(record.input_observation_ids)
                ],
            )
        elif isinstance(record, SemanticAssessment):
            self._db.executemany(
                "INSERT INTO semantic_assessment_inputs VALUES (?, ?)",
                [(record.assessment_id, raw_id) for raw_id in semantic_inputs],
            )
            self._db.executemany(
                "INSERT INTO semantic_assessment_anchors VALUES (?, ?)",
                [(record.assessment_id, anchor_id) for anchor_id in record.evidence_anchor_ids],
            )
        return True

    def _require_project(self, project_id: str) -> Entity:
        project = self._required(Entity, project_id)
        if project.kind != EntityKind.PROJECT:
            raise ContractViolation(f"{project_id!r} must be a project")
        return project

    def _validate_links(self, record: Record) -> TemporalDecision | None:
        if isinstance(record, Entity) and record.kind == EntityKind.DEPOSIT:
            self._require_project(record.parent_id)
        elif isinstance(record, ResourceScope):
            self._require_project(record.project_id)
            if record.deposit_id is not None:
                deposit = self._required(Entity, record.deposit_id)
                if deposit.kind != EntityKind.DEPOSIT or deposit.parent_id != record.project_id:
                    raise ContractViolation("scope deposit must belong to its project")
            if record.parent_scope_id is not None:
                parent = self._required(ResourceScope, record.parent_scope_id)
                same_deposit = parent.deposit_id is None or record.deposit_id == parent.deposit_id
                if parent.project_id != record.project_id or not same_deposit:
                    raise ContractViolation("parent scope belongs to another project or deposit")
        elif isinstance(record, RawObservation):
            self._validate_raw(record)
        elif isinstance(record, ValidatedObservation):
            return self._validate_assessment(record)
        elif isinstance(record, ResearchRelease):
            if record.temporal_policy_version != TEMPORAL_POLICY_VERSION:
                raise ContractViolation("new releases require the supported temporal policy")
            if record.release_mode == "FORMAL" and (
                not record.temporal_evidence_ids
                or not self._trusted_temporal_evidence_ids.issuperset(record.temporal_evidence_ids)
            ):
                raise ContractViolation("formal releases require operator-approved temporal evidence pins")
            for project_id in record.cohort:
                self._require_project(project_id)
        elif isinstance(record, AcceptedResearchValue):
            self._validate_acceptance(record)
        elif isinstance(record, DerivedValue):
            self._validate_derivation(record)
        return None

    def _validate_raw(self, raw: RawObservation) -> None:
        scope = self._required(ResourceScope, raw.scope_id)
        if scope.project_id != raw.project_id or (raw.deposit_id is not None and raw.deposit_id != scope.deposit_id):
            raise ContractViolation("observation scope must identify the same project and deposit")
        if raw.anchor_id is not None:
            anchor = self._required(EvidenceAnchor, raw.anchor_id)
            if (anchor.source_key, anchor.source_sha) != (raw.source_key, raw.source_sha):
                raise ContractViolation("observation evidence is from another source version")

    def _validate_semantic_assessment(self, assessment: SemanticAssessment) -> tuple[str, ...]:
        context = assessment.normalized_context
        expected = assess_semantic_use(
            context, purpose=assessment.purpose, observation_ids=assessment.observation_ids,
            source_sha256=assessment.source_sha256, evidence_anchor_ids=assessment.evidence_anchor_ids,
            transforms=assessment.transforms,
        )
        if expected != assessment:
            raise ContractViolation("semantic assessment differs from the versioned use policy")
        inputs = [self._required(RawObservation, key) for key in assessment.observation_ids]
        raw_keys = {item.raw_record_id for item in inputs}
        if len(raw_keys) != len(inputs):
            raise ContractViolation("semantic assessment repeats an observation edition through an alias")
        known = (
            ("project_id", context.project_id), ("scope_id", context.scope_id), ("deposit_id", context.deposit_id),
            ("statement_id", context.statement_id), ("observation_role", context.observation_role),
            ("effective_date", context.effective_date), ("event_date", context.event_date),
        )
        for item in inputs:
            if item.source_sha != assessment.source_sha256 or any(
                value is not None and getattr(item, field) != value for field, value in known
            ):
                raise ContractViolation("semantic assessment conflicts with exact source, identity, scope, or time lineage")
        sources = {(item.source_key, item.source_sha) for item in inputs}
        for anchor_id in assessment.evidence_anchor_ids:
            anchor = self._required(EvidenceAnchor, anchor_id)
            if (anchor.source_key, anchor.source_sha) not in sources:
                raise ContractViolation("semantic assessment anchor belongs to another source edition")
        if not {item.anchor_id for item in inputs if item.anchor_id}.issubset(assessment.evidence_anchor_ids):
            raise ContractViolation("semantic assessment needs the original anchors of all bound observations")
        for transform in assessment.transforms:
            if "input_observation_ids" in transform and not set(transform["input_observation_ids"]).issubset(
                assessment.observation_ids
            ):
                raise ContractViolation("semantic transform cites an observation outside the assessment")
            if "evidence_anchor_ids" in transform and not set(transform["evidence_anchor_ids"]).issubset(
                assessment.evidence_anchor_ids
            ):
                raise ContractViolation("semantic transform cites evidence outside the assessment")
        for relation in context.identities:
            if relation.confidence == "DOCUMENTED" and not set(relation.evidence_anchor_ids).issubset(
                assessment.evidence_anchor_ids
            ):
                raise ContractViolation("documented identity relation lacks bound evidence")
            if relation.source_sha256 != assessment.source_sha256:
                raise ContractViolation("identity relation uses a different source edition")
        self._validate_semantic_timing(assessment, inputs, sources)
        return tuple(sorted(raw_keys))

    def _validate_semantic_timing(self, assessment, inputs, sources) -> None:
        context = assessment.normalized_context
        if assessment.status in {SemanticStatus.COMPARABLE_DIRECT, SemanticStatus.COMPARABLE_DERIVED}:
            if any(item.anchor_id is None or item.raw_value is None for item in inputs):
                raise ContractViolation("comparable semantic assessment requires reported values and anchors")
            if not all(self.source_verified(*key) for key in sources):
                raise ContractViolation("comparable semantic assessment requires verified original source bytes")
        if context.temporal_decision_id is None:
            if context.temporal_status is not None:
                raise ContractViolation("semantic timing claims must identify the exact temporal decision")
            return
        for item in inputs:
            decisions = self._db.execute(
                """SELECT payload, cutoff FROM temporal_decisions
                   WHERE raw_record_id = ? AND source_key = ? AND source_sha = ? AND decision_id = ?""",
                (item.raw_record_id, item.source_key, item.source_sha, context.temporal_decision_id),
            )
            if not any(
                json.loads(payload)["status"] == context.temporal_status
                and context.research_cutoff in {None, cutoff} for payload, cutoff in decisions
            ):
                raise ContractViolation("semantic assessment lacks a bound temporal decision for an input observation")

    def _validate_assessment(self, assessment: ValidatedObservation) -> TemporalDecision:
        candidate = self._required(NormalizedObservation, assessment.candidate_id)
        raw = self.raw_for_candidate(candidate.candidate_id)
        anchors = [self._required(EvidenceAnchor, key) for key in assessment.evidence_anchor_ids]
        source_key = (raw.source_key, raw.source_sha)
        source = self._required(Source, source_key)
        decision = self._temporal_decision(assessment, raw, source)
        if assessment.temporal_decision_id != decision.decision_id:
            raise ContractViolation("validation requires the recomputed temporal decision ID")
        if assessment.outcome != ValidationOutcome.VALIDATED:
            return decision
        if decision.status != "ELIGIBLE":
            raise ContractViolation(f"observation is ineligible for this cutoff: {decision.reason}")
        if not self.source_verified(*source_key):
            raise ContractViolation("validated observations require verified source bytes")
        if raw.anchor_id not in assessment.evidence_anchor_ids:
            raise ContractViolation("validated observations require their original evidence anchor")
        raw_anchor = self._required(EvidenceAnchor, raw.anchor_id)
        if raw.variable == "study_maturity_ord" and assessment.comparable:
            scope = self._required(ResourceScope, raw.scope_id)
            if (not valid_event(raw, candidate, json.loads(raw.original_payload), scope.name,
                                {a.anchor_id:a for a in anchors})
                    or any((a.source_key,a.source_sha)!=source_key or not a.quote or not a.locator
                           or (not a.page and not (a.role=="ASX_DATED_EDITION_PATH" and a.quote==source.url))
                           for a in anchors) or source.publication_date!=raw.reported_publication_date):
                raise ContractViolation("development event lacks bound issuer, date or project evidence")
            return decision
        if any(
            (anchor.source_key, anchor.source_sha) != source_key or anchor.page != raw_anchor.page
            or (anchor.page is None and not anchor.locator)
            for anchor in anchors
        ):
            raise ContractViolation("this evidence profile requires anchored evidence from the same source page")
        if raw.raw_value is None or candidate.value is None:
            raise ContractViolation("validated observations require a reported and normalized value")
        scope = self._required(ResourceScope, raw.scope_id).name
        _validate_resource_chemistry(raw, candidate, scope)
        if assessment.comparable:
            bases = (
                (candidate.material_basis, raw.material_basis),
                (candidate.chemical_basis, raw.chemical_basis),
                (candidate.denominator_basis, raw.denominator_basis),
            )
            changed_basis = any(normalized != original for normalized, original in bases)
            verified_conversion = _verified_resource_material(raw, candidate, scope, raw_anchor)
            if changed_basis and not verified_conversion:
                raise ContractViolation("this evidence profile does not authorize unbound basis changes")
            if not raw.statement_id or not raw.category or "exploration target" in raw.category.casefold().replace("_", " "):
                raise ContractViolation("comparable resource values require an identifiable non-target statement and category")
        return decision

    def _verified_publication_bound_origin(self, validation, raw, source, origin):
        payload = json.loads(raw.original_payload)
        proof = payload["reaffirmed_estimate_evidence"]
        witnesses = [item for item in proof["measurements"] if item["variable"] == raw.variable]
        if len(witnesses) != 1:
            raise ContractViolation("Reaffirmation requires one independently stored original quantity")
        position, = witnesses
        original = self._required(ValidatedObservation, position.get("original_validation_id"))
        original_raw = self.raw_for_candidate(original.candidate_id)
        original_source = self._required(Source, (original_raw.source_key, original_raw.source_sha))
        origin_payload = json.loads(original_raw.original_payload)
        shared = ("scope_id", "project_id", "variable", "category", "material_basis", "chemical_basis", "denominator_basis")
        if (original.temporal_decision_id != origin.decision_id or original.cutoff != validation.cutoff
                or original.rules_sha != validation.rules_sha or original.outcome != ValidationOutcome.VALIDATED
                or original_raw.source_sha != origin.source_sha256 or original_raw.source_sha == source.sha256
                or original_raw.statement_id != proof["original_statement_id"]
                or any(getattr(original_raw, key) != getattr(raw, key) for key in shared)
                or origin_payload.get("estimate_date_evidence") != payload["estimate_date_evidence"]
                or origin_payload.get("reaffirmed_estimate_evidence")
                or not self.source_verified(original_raw.source_key, original_raw.source_sha)):
            raise ContractViolation("Reaffirmation must match the validated original statement, cutoff and quantities")
        for candidate, reading, prefix in ((original.candidate_id, original_raw, "original_"), (validation.candidate_id, raw, "")):
            normalized = self._required(NormalizedObservation, candidate)
            if (normalized.value != position["normalized_value"] or normalized.unit != position["unit"]
                    or reading.raw_value != position[prefix + "reported_value"]
                    or reading.raw_unit != position[prefix + "reported_unit"]):
                raise ContractViolation("Reaffirmation numeric bridge differs from original or repeated measurements")
        if self._temporal_decision(original, original_raw, original_source).to_dict() != origin.to_dict():
            raise ContractViolation("Reaffirmation must preserve the independently replayed original bound")

    def _temporal_decision(
        self, validation: ValidatedObservation, raw: RawObservation, source: Source,
    ) -> TemporalDecision:
        bound, bound_rule, origin = _resource_date_upper_bound(raw, source)
        if origin is not None:
            self._verified_publication_bound_origin(validation, raw, source, origin)
        return evaluate_temporal(
            source_sha256=source.sha256, cutoff=validation.cutoff,
            publication_date=source.publication_date, available_date=source.available_date,
            acquired_at=source.acquired_at, reacquired_at=validation.reacquired_at or source.reacquired_at,
            availability_role=source.availability_role,
            effective_date=raw.effective_date, event_date=raw.event_date,
            reported_publication_date=raw.reported_publication_date, observation_role=raw.observation_role,
            evidence=validation.temporal_evidence,
            historical_date_upper_bound=bound, historical_bound_publication_rule=bound_rule,
            historical_bound_origin=origin,
        )

    def require_temporal_eligible(self, validation: ValidatedObservation, release: ResearchRelease) -> dict:
        if self.get(ValidatedObservation, validation.validation_id) != validation:
            raise ContractViolation("temporal gate requires the stored validation")
        if self.get(ResearchRelease, release.release_id) != release:
            raise ContractViolation("temporal gate requires the stored release")
        if release.temporal_policy_version != TEMPORAL_POLICY_VERSION:
            raise ContractViolation("release has no supported temporal policy; its values remain archive-only")
        if validation.outcome != ValidationOutcome.VALIDATED or not validation.comparable:
            raise ContractViolation("this selection profile requires a validated, comparable observation")
        if validation.cutoff != release.cutoff or validation.rules_sha != release.rules_sha:
            raise ContractViolation("selection cutoff and rules must match the release")
        raw = self.raw_for_candidate(validation.candidate_id)
        if raw.project_id not in release.cohort:
            raise ContractViolation("selected observation project is outside the release cohort")
        source = self._required(Source, (raw.source_key, raw.source_sha))
        if not self.source_verified(raw.source_key, raw.source_sha):
            raise ContractViolation("temporal eligibility requires verified source bytes")
        row = self._db.execute(
            """SELECT raw_record_id, source_key, source_sha, cutoff, policy_version, decision_id, payload
               FROM temporal_decisions WHERE validation_id = ?""",
            (validation.validation_id,),
        ).fetchone()
        if row is None:
            raise ContractViolation("historical validation has no persisted temporal decision")
        decision = self._temporal_decision(validation, raw, source)
        pins = (
            raw.raw_record_id, raw.source_key, raw.source_sha, validation.cutoff,
            TEMPORAL_POLICY_VERSION, decision.decision_id, canonical_json(decision.to_dict()),
        )
        if row != pins or validation.temporal_decision_id != decision.decision_id:
            raise ContractViolation("stored temporal decision does not match the observation edition and policy")
        if decision.status != "ELIGIBLE" or decision.decision_id not in release.temporal_decision_ids:
            raise ContractViolation("release must pin an eligible temporal decision")
        if release.release_mode == "FORMAL":
            approved = self._trusted_temporal_evidence_ids.intersection(release.temporal_evidence_ids)
            required = set(decision.evidence_ids)
            if decision.historical_bound_origin_decision_id is not None:
                _, _, origin = _resource_date_upper_bound(raw, source)
                required.update(origin.matching_evidence_ids)
            if (
                not approved.issuperset(release.temporal_evidence_ids)
                or not approved.issuperset(required)
                or decision.evidence_ids != decision.matching_evidence_ids
            ):
                raise ContractViolation("formal selections require exact-edition temporal evidence approved by the operator")
        return json.loads(row[-1])

    def _validate_acceptance(self, accepted: AcceptedResearchValue) -> None:
        release = self._required(ResearchRelease, accepted.release_id)
        validation = self._required(ValidatedObservation, accepted.validation_id)
        self.require_temporal_eligible(validation, release)
        raw = self.raw_for_candidate(validation.candidate_id)
        payload = json.loads(raw.original_payload)
        methods = {"effective_date_upper_bound", "reported_cutoff_evidence", "chemical_reconciliation"}
        extended = {"reaffirmed_estimate_evidence", "reported_base_cutoff_evidence", "resource_chemistry_evidence",
                    "heavy_mineral_conversion"}
        resource_policy = (release.result_fingerprints or {}).get(RELEASE_PIN)
        if (methods & payload.keys() and resource_policy not in {RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256}
                or extended & payload.keys() and resource_policy != RESOURCE_POLICY_V4_SHA256):
            raise ContractViolation("New resource methods require their governed release policy")
        declared_use = payload.get("research_use")
        if declared_use == NATIVE_RESOURCE_CANDIDATE:
            raise ContractViolation("Candidate-only native resource cannot be selected")
        if declared_use == MCDA_RESOURCE_USE and accepted.reason != RESOURCE_RULE:
            raise ContractViolation("Native MCDA resource must use the governed resource selection rule")
        if (accepted.reason == CENSUS_RESOURCE_RULE) != (declared_use == CENSUS_RESOURCE_USE):
            raise ContractViolation("Census resource selection must match its declared scientific use")

    def _validate_derivation(self, derived: DerivedValue) -> None:
        scope = self._required(ResourceScope, derived.scope_id)
        release = self._required(ResearchRelease, derived.release_id)
        if scope.project_id != derived.project_id or derived.project_id not in release.cohort:
            raise ContractViolation("derived value is outside its Project scope or release cohort")
        if derived.assessment is not None or release.release_mode == "FORMAL":
            validate_scientific_derivation(self, release, derived)
            return
        accepted_inputs = {
            self.raw_for_candidate(self._required(ValidatedObservation, accepted.validation_id).candidate_id).raw_record_id
            for accepted in self.accepted_for_release(derived.release_id)
        }
        for observation_id in derived.input_observation_ids:
            observed = self._required(RawObservation, observation_id)
            if observed.scope_id != derived.scope_id or observed.raw_record_id not in accepted_inputs:
                raise ContractViolation("derived inputs must be accepted for the same scope and release")

    def _candidate_raw_key(self, candidate: NormalizedObservation) -> str:
        raw = (
            self._get_exact(RawObservation, candidate.raw_record_id)
            if candidate.raw_record_id is not None
            else self.get(RawObservation, candidate.observation_id)
        )
        if raw is None or raw.observation_id != candidate.observation_id:
            raise ContractViolation("candidate must identify the exact original observation edition")
        return raw.raw_record_id

    def integrity(self) -> dict:
        return {
            "integrity_check": [row[0] for row in self._db.execute("PRAGMA integrity_check")],
            "foreign_key_check": [list(row) for row in self._db.execute("PRAGMA foreign_key_check")],
        }
