"""Find live research profile references and verify exact retirements."""

import ast
from collections import Counter, defaultdict, deque
import gzip
from hashlib import sha256
import json
from pathlib import PurePosixPath
import subprocess
import re

PROFILE_ROOT = "config/research_profiles/"
RETIRED_ROOT = PROFILE_ROOT + "_retired/"
RETIREMENT_INDEX = RETIRED_ROOT + "README.md"
EXECUTABLE_ROOTS = ("src/", "tools/", "tests/", ".github/workflows/", "web/", "config/research_policies/")
CURRENT_ENTRY_POINT = "docs/development/CURRENT.md"
FROZEN_PROFILE_INPUTS = "docs/research/census_frozen_profile_input_manifest_v1.json"
REFERENCE_SUFFIXES = {".py", ".sh", ".yml", ".yaml", ".js", ".mjs", ".ts", ".toml", ".json"}
GIT_OBJECT_ID = re.compile(r"[a-f0-9]{40}")
SHA256 = re.compile(r"[a-f0-9]{64}")
RETIREMENT_ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|\s*([^|]+?)\s*\|$", re.M)


def json_object(raw):
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        return {}
    return value if isinstance(value, dict) else {}


def reference_pattern(names):
    alternatives = b"|".join(re.escape(name.encode()) for name in sorted(names))
    return re.compile(rb"(?<![\w.-])(?:" + alternatives + rb")(?![\w.-])") if alternatives else re.compile(rb"(?!)")


def references(raw, pattern):
    return {value.decode() for value in pattern.findall(raw)}


def executable_references(path, raw, pattern):
    if not path.endswith(".py"):
        return references(raw, pattern)
    nodes = list(ast.walk(ast.parse(raw, filename=path)))
    prose = {node.value for node in nodes if isinstance(node, ast.Expr)}
    return {label for node in nodes if isinstance(node, ast.Constant) and node not in prose and isinstance(node.value, str)
            for label in references(node.value.encode(), pattern)}


def research_manifest(path, raw):
    if (path.startswith(("docs/research/", "archive/")) and path.endswith((".json", ".json.gz"))
            and "manifest" in PurePosixPath(path).name):
        return json_object(gzip.decompress(raw) if path.endswith(".gz") else raw)
    return {}


def manifest_references(data):
    schema = str(data.get("schema", ""))
    if schema.startswith("v3-native-research-release-"):
        yield from ((None, digest) for digest in data.get("input_artifacts", {}).values())
        yield from data.get("profile_artifacts", {}).items()
    elif schema == "research-version-input-manifest-v1":
        yield from ((item["path"].removeprefix(PROFILE_ROOT), item["sha256"])
                    for row in data["releases"] for item in row["profile_inputs"].values())


def historical_input_violations(files, show_blob):
    issues = []
    for path, raw in files.items():
        manifest = research_manifest(path, raw)
        if manifest.get("schema") != "research-version-input-manifest-v1":
            continue
        for row in manifest["releases"]:
            commit = row["input_tree_commit"]
            for item in row["profile_inputs"].values():
                name, digest = item["path"], item["sha256"]
                valid = (GIT_OBJECT_ID.fullmatch(commit) and SHA256.fullmatch(digest)
                         and name.startswith(PROFILE_ROOT) and ".." not in PurePosixPath(name).parts)
                if valid:
                    try:
                        valid = sha256(show_blob(commit, name)).hexdigest() == digest
                    except (OSError, subprocess.CalledProcessError):
                        valid = False
                if not valid:
                    issues.append({"manifest": path, "input_tree_commit": commit, "profile_path": name,
                                   "expected_sha256": digest})
    return issues


def active_profiles(files):
    return {path.removeprefix(PROFILE_ROOT): raw for path, raw in files.items()
            if path.startswith(PROFILE_ROOT) and not path.startswith(RETIRED_ROOT)}


def profile_reachability(files, base, active, retired):
    labels = defaultdict(set)
    by_digest = defaultdict(set)
    for label, raw in {**active, **retired}.items():
        labels[PurePosixPath(label).name].add(label)
        by_digest[sha256(raw).hexdigest()].add(label)
    pattern = reference_pattern(labels)
    found, frozen = defaultdict(set), defaultdict(set)
    for path, raw in files.items():
        if path == CURRENT_ENTRY_POINT or (path.startswith(EXECUTABLE_ROOTS) and PurePosixPath(path).suffix in REFERENCE_SUFFIXES):
            for match in executable_references(path, raw, pattern):
                for label in labels[match]:
                    found[label].add(path)
        manifest = research_manifest(path, raw)
        for name, digest in manifest_references(manifest):
            matches = by_digest[digest]
            if name:
                matches = matches & {name}
            if len(matches) == 1:
                label = next(iter(matches))
                found[label].add(path)
                # Historical input trees are still verified by historical_input_violations.
                if (path == FROZEN_PROFILE_INPUTS and raw == base.get(path)
                        and manifest["schema"] == "research-version-input-manifest-v1"):
                    frozen[label].add(path)
    pending = deque(sorted(found))
    while pending:
        owner = pending.popleft()
        if owner not in active:
            continue
        for match in references(active[owner], pattern):
            for label in labels[match] - {owner}:
                if label not in found:
                    pending.append(label)
                found[label].add(PROFILE_ROOT + owner)
    return found, frozen


def active_successor(old, entries, active):
    visited = {old}
    while target := entries.get(old):
        if target in active:
            return True
        if target in visited:
            return False
        visited.add(target)
        old = target
    return False


def retirement_violations(files, base, retired, active):
    text = files.get(RETIREMENT_INDEX, b"").decode()
    items = RETIREMENT_ROW.findall(text)
    entries = {old: successor for old, successor, _ in items}
    duplicate = sorted(old for old, n in Counter(old for old, _, _ in items).items() if n > 1)
    missing = sorted(retired.keys() - entries.keys())
    stale = sorted(entries.keys() - retired.keys())
    successors = sorted(old for old in entries if not active_successor(old, entries, active))
    changed = sorted(label for label, raw in retired.items()
                     if (original := base.get(PROFILE_ROOT + label, base.get(RETIRED_ROOT + label))) is not None and raw != original)
    discarded = sorted(path.removeprefix(PROFILE_ROOT) for path, raw in base.items()
                       if path.startswith(PROFILE_ROOT) and path not in files and path != RETIREMENT_INDEX
                       and (path.removeprefix(PROFILE_ROOT) not in retired or raw != retired[path.removeprefix(PROFILE_ROOT)]))
    return {"missing_index": missing, "stale_index": stale, "duplicate_index": duplicate,
            "successor_missing": successors, "bytes_changed": changed, "discarded": discarded}


def profile_inventory(files, base):
    active = active_profiles(files)
    retired = {path.removeprefix(RETIRED_ROOT): raw for path, raw in files.items()
               if path.startswith(RETIRED_ROOT) and path != RETIREMENT_INDEX}
    found, frozen = profile_reachability(files, base, active, retired)
    return {"active_count": len(active), "referenced_count": len(active.keys() & found.keys()),
            "references": {label: sorted(found[label]) for label in sorted(found)},
            "unreferenced": sorted(active.keys() - found.keys()), "retired_count": len(retired),
            "retired_still_referenced": sorted(label for label in retired if found.get(label, set()) - frozen.get(label, set())),
            "retired_frozen_references": {label: sorted(frozen[label]) for label in sorted(retired.keys() & frozen.keys())},
            "retirement_violations": retirement_violations(files, base, retired, active)}
