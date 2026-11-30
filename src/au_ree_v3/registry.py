"""Load the versioned research cohort and identity-only reference data."""

from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

PROFILE_SCHEMA = "fresh-research-baseline-v1"
REGISTRY_SCHEMA = "project-registry-v1"
CATALOG_SCHEMA = "source-seed-catalog-v1"
CENSUS_COLUMNS_SCHEMA = "census-column-contract-v1"
PROJECT_ID_COLUMN = "專案ID"
PROJECT_ID = re.compile(r"AU-[a-f0-9]{20}")
SHA256 = re.compile(r"[a-f0-9]{64}")


@dataclass(frozen=True, slots=True)
class IdentityLink:
    related_id: str
    role: str
    status: str
    source_sha256: str
    locator: str


@dataclass(frozen=True, slots=True)
class Project:
    project_id: str
    name: str
    state: str
    developer: str | None
    listing_code: str | None
    identity_links: tuple[IdentityLink, ...]


@dataclass(frozen=True, slots=True)
class ProjectRegistry:
    projects: tuple[Project, ...]
    sha256: str


@dataclass(frozen=True, slots=True)
class ResearchProfile:
    profile_id: str
    research_cutoff: date
    timezone: ZoneInfo
    registry_path: Path
    source_catalog_path: Path
    census_columns_path: Path
    project_count: int
    census_column_count: int
    sha256: str
    attribute_bindings_path: Path | None = None
    attribute_milestones_path: Path | None = None
    oxide_derivation_policy_path: Path | None = None
    attribute_batches_path: Path | None = None
    census_member_disclosure: bool = False
    resource_selection_policy_sha256: str | None = None
    decision_policy_version: str | None = None
    census_composition_formulas_path: Path | None = None
    issuer_status_path: Path | None = None
    attribute_deposit_classification_path: Path | None = None
    government_geography_path: Path | None = None
    census_applicability_path: Path | None = None
    census_source_attributions_path: Path | None = None
    project_holders_path: Path | None = None
    issuer_announcement_window_months: int = 12
    acquisition_freeze_path: Path | None = None


def _read(path: Path, version: str) -> tuple[dict, str]:
    data = path.read_bytes()
    payload = json.loads(data)
    if not isinstance(payload, dict) or payload.get("schema_version") != version:
        raise ValueError(f"Expected {version} at {path}")
    return payload, sha256(data).hexdigest()


def _pinned_profile_path(directory: Path, entry: dict) -> Path:
    path = Path(entry["path"])
    if path.is_absolute() or ".." in path.parts or path == Path("."):
        raise ValueError("Profile file path must be relative to the profile directory")
    path = (directory / path).resolve()
    if not path.is_relative_to(directory):
        raise ValueError("Profile file path points outside its directory")
    if sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
        raise ValueError(f"Profile fingerprint differs from {path}")
    return path


def load_profile(path: Path | str) -> ResearchProfile:
    """Load profile configuration and verify the immutable input components."""
    path = Path(path).resolve()
    payload, digest = _read(path, PROFILE_SCHEMA)
    inputs = payload["inputs"]
    project_count = payload["project_count"]
    census_column_count = payload["census_column_count"]
    if type(project_count) is not int or project_count <= 0:
        raise ValueError("Profile project count must be positive")
    if type(census_column_count) is not int or census_column_count <= 0:
        raise ValueError("Profile Census column count must be positive")
    cutoff = date.fromisoformat(payload["research_cutoff"])
    issuer_window = payload.get("issuer_announcement_window_months", 12)
    if type(issuer_window) is not int or not 0 < issuer_window <= (cutoff.year - 1) * 12 + cutoff.month - 1:
        raise ValueError("Issuer announcement window requires a positive calendar month count within the date range")
    profile_id = payload["profile_id"]
    if not isinstance(profile_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", profile_id):
        raise ValueError("Profile ID must be a stable lowercase identifier")
    attribute_inputs = {"attribute_bindings", "attribute_milestones"}
    member_disclosure = payload.get("census_member_disclosure", False)
    if type(member_disclosure) is not bool:
        raise ValueError("Census member disclosure requires a boolean profile setting")
    if attribute_inputs.intersection(inputs) not in (set(), attribute_inputs) or (
        "attribute_batches" in inputs and not attribute_inputs.issubset(inputs)
    ):
        raise ValueError("Profile attribute bindings and milestone inputs must be pinned together")
    resource_policy = payload.get("resource_selection_policy_sha256")
    decision_policy = payload.get("decision_policy_version")
    if resource_policy is not None and (
        not isinstance(resource_policy, str) or not SHA256.fullmatch(resource_policy)
    ):
        raise ValueError("Profile resource selection policy requires a SHA-256 pin")
    if decision_policy is not None and (
        not isinstance(decision_policy, str) or not re.fullmatch(r"fresh-decision-policy-v[1-9][0-9]*", decision_policy)
    ):
        raise ValueError("Profile decision policy requires an explicit version")
    if (resource_policy is None) != (decision_policy is None):
        raise ValueError("Profile resource selection and decision policy changes must be pinned together")
    return ResearchProfile(
        profile_id=profile_id,
        research_cutoff=cutoff,
        timezone=ZoneInfo(payload["timezone"]),
        registry_path=_pinned_profile_path(path.parent, inputs["project_registry"]),
        source_catalog_path=_pinned_profile_path(path.parent, inputs["source_seed_catalog"]),
        census_columns_path=_pinned_profile_path(path.parent, inputs["census_columns"]),
        project_count=project_count, census_column_count=census_column_count, sha256=digest,
        attribute_bindings_path=_pinned_profile_path(path.parent, inputs["attribute_bindings"])
        if "attribute_bindings" in inputs else None,
        attribute_milestones_path=_pinned_profile_path(path.parent, inputs["attribute_milestones"])
        if "attribute_milestones" in inputs else None,
        oxide_derivation_policy_path=_pinned_profile_path(path.parent, inputs["oxide_derivation_policy"])
        if "oxide_derivation_policy" in inputs else None,
        attribute_batches_path=_pinned_profile_path(path.parent, inputs["attribute_batches"])
        if "attribute_batches" in inputs else None,
        census_member_disclosure=member_disclosure,
        resource_selection_policy_sha256=resource_policy,
        decision_policy_version=decision_policy,
        census_composition_formulas_path=_pinned_profile_path(path.parent, inputs["census_composition_formulas"])
        if "census_composition_formulas" in inputs else None,
        issuer_status_path=_pinned_profile_path(path.parent, inputs["issuer_status"])
        if "issuer_status" in inputs else None,
        attribute_deposit_classification_path=_pinned_profile_path(path.parent, inputs["attribute_deposit_classification"])
        if "attribute_deposit_classification" in inputs else None,
        government_geography_path=_pinned_profile_path(path.parent, inputs["government_geography"])
        if "government_geography" in inputs else None,
        census_applicability_path=_pinned_profile_path(path.parent, inputs["census_applicability"])
        if "census_applicability" in inputs else None,
        census_source_attributions_path=_pinned_profile_path(path.parent, inputs["census_source_attributions"])
        if "census_source_attributions" in inputs else None,
        project_holders_path=_pinned_profile_path(path.parent, inputs["project_holders"])
        if "project_holders" in inputs else None,
        issuer_announcement_window_months=issuer_window,
        acquisition_freeze_path=_pinned_profile_path(path.parent, inputs["acquisition_freeze"])
        if "acquisition_freeze" in inputs else None,
    )


def _validate_link(link: IdentityLink, parent: str, cohort_ids: set[str]) -> None:
    if not PROJECT_ID.fullmatch(link.related_id) or link.related_id in cohort_ids:
        raise ValueError(f"Invalid external alias {link.related_id!r} for {parent}")
    if link.role != "DOCUMENTED_CANONICAL_ALIAS" or not link.status:
        raise ValueError(f"Invalid historical identity role for {parent}")
    if not SHA256.fullmatch(link.source_sha256) or not link.locator:
        raise ValueError(f"Historical alias has insufficient reference metadata for {parent}")


def load_registry(path: Path | str) -> ProjectRegistry:
    """Read frozen Project IDs and attributed display metadata without inferring identity."""
    payload, digest = _read(Path(path), REGISTRY_SCHEMA)
    rows = payload["projects"]
    if not rows:
        raise ValueError("Project registry is empty")
    ids = [row["project_id"] for row in rows]
    id_set = set(ids)
    if len(id_set) != len(ids) or any(not PROJECT_ID.fullmatch(value) for value in ids):
        raise ValueError("Project registry contains duplicate or malformed IDs")
    projects = []
    aliases = set()
    for row in rows:
        links = tuple(IdentityLink(**link) for link in row["identity_links"])
        project = Project(**{**row, "identity_links": links})
        if not project.name or not project.state:
            raise ValueError(f"Missing registry identity label for {project.project_id}")
        for link in links:
            _validate_link(link, project.project_id, id_set)
            if link.related_id in aliases:
                raise ValueError(f"Historical alias appears more than once: {link.related_id}")
            aliases.add(link.related_id)
        projects.append(project)
    return ProjectRegistry(tuple(projects), digest)


def load_census_columns(path: Path | str) -> tuple[str, ...]:
    """Return the exact ordered headings of the frozen starting column contract."""
    payload, _ = _read(Path(path), CENSUS_COLUMNS_SCHEMA)
    columns = tuple(payload["columns"])
    if (not columns or columns[0] != PROJECT_ID_COLUMN or len(columns) != len(set(columns))
            or any(not isinstance(name, str) or not name.strip() for name in columns)):
        raise ValueError("Census heading order is invalid or contains duplicate or empty names")
    return columns
