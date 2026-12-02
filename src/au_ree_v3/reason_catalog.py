"""Validate the controlled reason vocabulary and its compatibility with frozen data."""

from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata

CATALOG = Path("web/assets/reason_codes_v2.json")
LEGACY_CATALOG = CATALOG.with_name("reason_codes_v1.json")
CROSSWALK = CATALOG.with_name("reason_code_legacy_crosswalk_v1.json")
REFERENCE = Path("docs/development/reason_codes_v2.md")
REGISTRY = Path("config/research_profiles/project_registry_2026-11-28.json")
HOLDERS = REGISTRY.with_name("project_holders_v3.json")
BLOCKING_GATE_CODES = frozenset({
    "ORIGINAL", "CUTOFF", "LOCATOR", "PROJECT_SCOPE", "RESOURCE_STATEMENT", "COLUMN_ROLE", "JORC_CATEGORY",
    "EFFECTIVE_DATE", "EVENT_DATE", "PUBLICATION_DATE", "MATERIAL_BASIS", "CHEMICAL_BASIS", "UNIT", "VALIDATION",
    "SELECTION", "CENSUS_PROJECTION", "FORMULA_INPUTS", "COMPATIBILITY", "EVIDENCE", "INTEGRITY",
    "RESOURCE_CUTOFF", "ARITHMETIC",
})
CATEGORIES = {"DATA_GAP", "RULE_LIMIT", "ACCESS_BLOCK", "ENGINEERING"}
CENSUS_DERIVATION_PURPOSES = {"CENSUS_COMPOSITION_DERIVATION": "FORMAL_VALUE_DERIVED"}
CODE = re.compile(r"[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)*\Z")
LEGACY_SHA256 = "a667cacc8cbf8b489d20b4f0230b0327e1af0f9d9a69f01295f097026778cd1c"
PROJECT_DESCRIPTORS = re.compile(r"\b(?:REE|Rare Earths?|Mineral Sands|Heavy Rare Earths?|Critical Minerals?|Exploration|Project|Mine)\b", re.I)
LEGAL_SUFFIXES = re.compile(r"\b(?:Pty|Ltd|Limited|PLC|NL|Corporation|Corp|LLC|Incorporated|Inc)\.?\s*$", re.I)
ORGANIZATION_DESCRIPTORS = re.compile(r"\s+(?:Rare Earths?|Technology Metals|Resources|Minerals|Metals|Mining|Holdings|Group)\s*$", re.I)
GENERIC_NAMES = frozenset(("ASSAY", "AUSTRALIAN", "CURRENT", "HEAVY", "CRITICAL", "STRATEGIC", "PUBLIC", "DISCLOSURE", "EVIDENCE", "EXPLORATION", "FUTURE",
                           "GOVERNMENT", "GROUP", "HOLDINGS", "INDUSTRIES", "METALS", "MINERALS", "MINING", "PROJECT", "RARE",
                           "RARE_EARTH", "RARE_EARTHS", "RESOURCE", "RESOURCES", "TENURE_UNDER_APPLICATION", "TITLE", "UNKNOWN"))
STATE_ALIASES = ("Australia", "New South Wales", "Northern Territory", "Queensland", "South Australia", "Tasmania", "Victoria", "Western Australia")


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate reason catalog field: {key}")
        result[key] = value
    return result


def word_key(text):
    normalized = unicodedata.normalize("NFKC", text).upper()
    return "_".join(re.findall(r"[^\W_]+", normalized))


def _legal_stem(value):
    while (shorter := LEGAL_SUFFIXES.sub("", value).strip()) != value:
        value = shorter
    return value


def _issuer_names(org):
    legal = _legal_stem(org)
    short = ORGANIZATION_DESCRIPTORS.sub("", legal).strip()
    return org, legal, short


def _project_stem(name):
    head = re.split(r"\s+[–—]\s+", name, maxsplit=1)[0]
    return PROJECT_DESCRIPTORS.split(head, maxsplit=1)[0].strip()


def identity_blacklist(registry, issuers):
    names = set(STATE_ALIASES)
    for row in registry:
        name = row["name"]
        names.update((row["project_id"], name, _project_stem(name), row.get("state") or ""))
        for org in (row.get("developer") or "").split(" / "):
            names.update(_issuer_names(org))
    for org in issuers:
        if org:
            names.update(_issuer_names(org))
    return frozenset(label for label in map(word_key, names) if len(label) >= 3 and label not in GENERIC_NAMES)


def registered_identities(root):
    projects = json.loads((root / REGISTRY).read_bytes())["projects"]
    holders = json.loads((root / HOLDERS).read_bytes())["projects"]
    issuers = [(row.get("issuer") or {}).get("legal_name") for row in holders]
    return identity_blacklist(projects, issuers)


def identity_matches(text, identities):
    label = "_" + word_key(text) + "_"
    return sorted(name for name in identities if f"_{name}_" in label or not name.isascii() and name in label)


def _entry_issues(codes, identities):
    issues = []
    for name, row in codes.items():
        if not CODE.fullmatch(name) or not isinstance(row, dict) or set(row) != {"category", "en", "zh-Hant"}:
            issues.append(f"Invalid catalog entry: {name}")
            continue
        if row["category"] not in CATEGORIES or any(not isinstance(row[lang], str) or not row[lang].strip()
                or len(row[lang].splitlines()) != 1 or "|" in row[lang] for lang in ("en", "zh-Hant")):
            issues.append(f"Missing category or one-line bilingual description: {name}")
            continue
        named = sorted(set(identity_matches(name, identities) + identity_matches(row["en"], identities)
                           + identity_matches(row["zh-Hant"], identities)))
        if named:
            issues.append(f"Catalog entry {name} identifies a project, issuer or jurisdiction: {', '.join(named)}")
    return issues


def load_catalog(root):
    data = json.loads((root / CATALOG).read_bytes(), object_pairs_hook=_object)
    if set(data) != {"version", "codes"} or data["version"] != "reason-codes-v2":
        raise ValueError("Expected the versioned reason-codes-v2 catalog")
    codes = data["codes"]
    if not isinstance(codes, dict) or not 1 <= len(codes) <= 100:
        raise ValueError("The universal reason catalog must contain 1–100 codes")
    if not BLOCKING_GATE_CODES <= codes.keys():
        raise ValueError("The universal catalog must include its blocking gates")
    if issues := _entry_issues(codes, registered_identities(root)):
        raise ValueError("\n".join(issues))
    return codes


def load_legacy_crosswalk(root, codes):
    payload = (root / LEGACY_CATALOG).read_bytes()
    data = json.loads((root / CROSSWALK).read_bytes(), object_pairs_hook=_object)
    if sha256(payload).hexdigest() != LEGACY_SHA256 or set(data) != {"version", "legacy_catalog_sha256", "codes"}:
        raise ValueError("The crosswalk must match the immutable legacy catalog")
    if data["version"] != "reason-legacy-crosswalk-v1" or data["legacy_catalog_sha256"] != LEGACY_SHA256:
        raise ValueError("Expected the versioned legacy-to-universal crosswalk")
    aliases = data["codes"]
    old = json.loads(payload, object_pairs_hook=_object)["codes"]
    if set(aliases) != set(old) or not set(aliases.values()) <= set(codes):
        raise ValueError("Each frozen legacy code requires one registered universal target")
    if any(aliases[key] != key for key in set(old) & set(codes)):
        raise ValueError("A shared legacy and universal code must retain its identity")
    return aliases
