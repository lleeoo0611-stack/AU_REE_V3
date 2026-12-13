"""Check reason and gate identifiers emitted by production code and research receipts."""

import argparse
import ast
from collections import defaultdict
import csv
import gzip
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path

from au_ree_v3.reason_catalog import (
    BLOCKING_GATE_CODES, CATALOG, CENSUS_DERIVATION_PURPOSES, REFERENCE, load_catalog, load_legacy_crosswalk,
)
import re
import subprocess
import tarfile


CODE = re.compile(r"(?:[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)*|[A-Z]+[0-9]+(?:-[0-9]+)?)\Z")
REASON_FIELD = re.compile(r"(?:^|_)(?:reason|subreason)(?:_code)?$")
GATE_FIELD = re.compile(r"(?:^|_)(?:gate|gate_code)$")
REASON_COLLECTION = re.compile(r"(?:^|_)(?:reasons|reason_codes|reason_counts|by_reason|reason_cell_counts)$")
GATE_COLLECTION = re.compile(r"(?:^|_)(?:gates|gate_counts|by_open_gate)$")
RECEIPT_ENDINGS = (".csv", ".csv.gz", ".json", ".json.gz", ".jsonl", ".jsonl.gz", ".tar.gz", ".tgz")
PYTHON_DIRS = ("src", "tools")
NATIVE_ALIASES = Path("docs/development/native_census_reason_aliases_v1.json")
NATIVE_RELEASE_IDS = {
    "donor": "b61ca9bb9ff4bcb521976f5df311270b341faf9a5b61d3ff228a013bd0764b3c",
    "receiver": "3976ea48c524944df07bcce77a456ad02b926249d7a01c62a2a751779af6d1a9",
}
CANONICAL_FIELDS = {"final_reason", "blocking_gate", "blocking_reason"}
ADDED_LINE = re.compile(r"^@@ .* \+(\d+)(?:,(\d+))? @@")
OUTCOME = re.compile(
    r"(?:PASS|FAIL|BLOCKED|NOT_RUN|UNKNOWN|ELIGIBLE|INELIGIBLE|NOT_APPLICABLE|"
    r"COMPARABLE|NOT_COMPARABLE|INSUFFICIENT_CONTEXT|EVIDENCE_INSUFFICIENT|"
    r"COMPARABLE_DERIVED|SCIENTIFIC_CONFLICT|TIME_CONFLICT|CANDIDATE|SHADOW|VALIDATED)"
)
# These contracts serialize a code from a positional parameter named differently.
POSITIONAL = {
    "check": {1}, "DocumentError": {1}, "FetchError": {0}, "SourceError": {0},
}
GATE_CONTAINERS = {"checks", "build_gates", "validation_checks", "gate_reasons", "purpose_checks"}
OUTPUT_FIELD_MAPS = {"_SOURCE_STATUS_REASON", "_SEARCH_STATUS_REASON"}


def _semantic_field(name, field):
    return isinstance(name, str) and field.search(name.lower()) is not None


def _literal(node):
    return node.value if isinstance(node, ast.Constant) else None


def _callee(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _strings(value):
    """Yield static alternatives without treating input text or lookup keys as output."""
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        yield value.value, value.lineno
    elif isinstance(value, (ast.List, ast.Tuple, ast.Set)):
        for element in value.elts:
            yield from _strings(element)
    elif isinstance(value, ast.IfExp):
        yield from _strings(value.body)
        yield from _strings(value.orelse)
    elif isinstance(value, ast.BoolOp):
        for operand in value.values:
            yield from _strings(operand)


class UseRegistry(dict):
    """Index static and runtime reason locations, including strict active fields."""

    def __init__(self):
        super().__init__()
        self.locations = defaultdict(set)
        self.canonical = {}
        self.blocking_gates = {}

    def setdefault(self, code, location):
        self.locations[code].add(location)
        return super().setdefault(code, location)


def _append(uses, code, location, field=""):
    if isinstance(code, str) and CODE.fullmatch(code):
        uses.setdefault(code, location)
    if isinstance(uses, UseRegistry) and field in CANONICAL_FIELDS and code not in ("", None):
        uses.canonical[str(code)] = location
        if field == "blocking_gate":
            uses.blocking_gates[str(code)] = location


def _function_reason_params(tree):
    functions = defaultdict(set)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            positional = (*node.args.posonlyargs, *node.args.args)
            offset = int(bool(positional) and positional[0].arg in {"self", "cls"})
            functions[node.name].update(index - offset for index, arg in enumerate(positional)
                                        if _semantic_field(arg.arg, REASON_FIELD))
    return functions


def _dict_values(node):
    for raw, value in zip(node.keys, node.values, strict=True):
        key = _literal(raw)
        if _semantic_field(key, REASON_FIELD) or _semantic_field(key, GATE_FIELD):
            yield value
        elif _semantic_field(key, GATE_COLLECTION) and isinstance(value, ast.Dict):
            yield from value.keys
        elif key in GATE_CONTAINERS and isinstance(value, ast.Dict):
            yield from value.keys
        elif _semantic_field(key, REASON_COLLECTION):
            yield from value.keys if isinstance(value, ast.Dict) else (value,)


def _assigned_values(node, source):
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    for target in targets:
        if isinstance(target, ast.Name):
            name = target.id
        elif isinstance(target, ast.Subscript):
            name = _literal(target.slice)
        else:
            continue
        if _semantic_field(name, REASON_FIELD) or _semantic_field(name, GATE_FIELD):
            yield node.value
        if name == "checks" and isinstance(node.value, ast.Dict):
            yield from node.value.keys
        if isinstance(name, str) and (name in OUTPUT_FIELD_MAPS or name.endswith(("_REASONS", "_REASON_CODES"))):
            if isinstance(node.value, ast.Dict):
                yield from node.value.values
            else:
                yield node.value
        if name == "_ORDER" and source.name == "cohort_admission.py":
            yield node.value


def _python_fields(tree, source):
    positions = _function_reason_params(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            yield from _dict_values(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            yield from _assigned_values(node, source)
        elif isinstance(node, ast.Call):
            name = _callee(node.func)
            for index in positions.get(name, set()) | POSITIONAL.get(name, set()):
                if 0 <= index < len(node.args):
                    yield node.args[index]
            for keyword in node.keywords:
                if _semantic_field(keyword.arg, REASON_FIELD) or _semantic_field(keyword.arg, GATE_FIELD):
                    yield keyword.value
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
            fields = node.value.elts
            first = _literal(fields[0]) if fields else None
            if len(fields) == 2 and isinstance(first, str) and OUTCOME.fullmatch(first):
                yield fields[1]


def _named_constants(tree):
    return {
        node.targets[0].id: node.value
        for node in tree.body if isinstance(node, ast.Assign)
        and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
    }


def scan_code(root, uses):
    for folder in PYTHON_DIRS:
        for source in sorted((root / folder).rglob("*.py")):
            if source.resolve() == (root / "tools/check_reason_codes.py").resolve():
                continue
            relative = source.relative_to(root)
            tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(relative))
            constants = _named_constants(tree)
            for value in _python_fields(tree, source):
                if isinstance(value, ast.Name):
                    value = constants.get(value.id, value)
                for reason, line in _strings(value):
                    _append(uses, reason, f"{relative}:{line}")


def _receipt_value(data, location, uses, field=""):
    if isinstance(data, dict):
        if _semantic_field(field, REASON_COLLECTION) or _semantic_field(field, GATE_COLLECTION):
            for code, value in data.items():
                if isinstance(value, (int, float, str)):
                    _append(uses, code, f"{location}.{code}")
        for key, value in data.items():
            child = f"{location}.{key}"
            if field in GATE_CONTAINERS:
                _append(uses, key, child)
            _receipt_value(value, child, uses, key)
    elif isinstance(data, list):
        for index, value in enumerate(data):
            _receipt_value(value, f"{location}[{index}]", uses, field)
    elif _semantic_field(field, REASON_FIELD) or _semantic_field(field, GATE_FIELD):
        _append(uses, data, location, field)
    elif _semantic_field(field, REASON_COLLECTION):
        _append(uses, data, location)


def _delta_reason(row, field, value):
    mapped = CENSUS_DERIVATION_PURPOSES.get(value)
    if mapped is None or field not in {"before_reason", "after_reason"}:
        return value
    side = field.removesuffix("_reason")
    if row.get(f"{side}_state") != "PRESENT" or not row.get(f"{side}_cell"):
        return value
    try:
        cell = json.loads(row[f"{side}_cell"])
        inputs = json.loads(cell.get("input_observation_ids", "[]")) if isinstance(cell, dict) else []
    except (TypeError, json.JSONDecodeError):
        return value
    if (isinstance(cell, dict) and cell.get("reason") == value and cell.get("value_state") == "PRESENT"
            and cell.get("value_origin") == cell.get("evidence_state") == "FORMAL_DERIVED"
            and cell.get("formula_id") and re.fullmatch(r"[a-f0-9]{64}", cell.get("formula_sha256") or "")
            and cell.get("temporal_status") == "ELIGIBLE" and isinstance(inputs, list) and inputs
            and all(isinstance(item, str) and re.fullmatch(r"[a-f0-9]{64}", item) for item in inputs)):
        return mapped
    return value


def _parse_csv(content, location, uses):
    reader = csv.DictReader(StringIO(content))
    for row in reader:
        for field, value in row.items():
            if not (_semantic_field(field, REASON_FIELD) or _semantic_field(field, GATE_FIELD)):
                continue
            path = f"{location}:{reader.line_num}:{field}"
            if value and value.startswith(("[", "{")):
                try:
                    _receipt_value(json.loads(value), path, uses, field)
                except json.JSONDecodeError:
                    _append(uses, value, path, field)
            else:
                _append(uses, _delta_reason(row, field, value), path, field)


def _parse_receipt(name, payload, location, uses):
    if name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(fileobj=BytesIO(payload), mode="r:gz") as archive:
            for member in archive:
                if member.isfile() and member.name.endswith(RECEIPT_ENDINGS):
                    with archive.extractfile(member) as body:
                        _parse_receipt(member.name, body.read(), f"{location}!{member.name}", uses)
        return
    if name.endswith(".gz"):
        payload = gzip.decompress(payload)
        name = name.removesuffix(".gz")
    content = payload.decode("utf-8-sig")
    if name.endswith(".csv"):
        _parse_csv(content, location, uses)
    elif name.endswith(".jsonl"):
        for line, item in enumerate(content.splitlines(), start=1):
            if item.strip():
                _receipt_value(json.loads(item), f"{location}:{line}", uses)
    else:
        _receipt_value(json.loads(content), location, uses)


def _changed_receipts(root, base):
    diff = subprocess.run(
        ["git", "diff", "-z", "--name-only", "--diff-filter=ACMRT", base, "HEAD", "--", "docs/research"],
        check=True, cwd=root, capture_output=True,
    )
    return (root / Path(name.decode()) for name in diff.stdout.split(b"\0") if name)


def scan_receipts(root, uses, paths=(), base=None, all_receipts=False):
    paths = set(paths)
    if all_receipts:
        paths.add(root / "docs/research")
    if base:
        paths.update(_changed_receipts(root, base))
    files = set()
    for path in paths:
        if not path.exists():
            raise ValueError(f"Receipt path does not exist: {path}")
        files.update(path.rglob("*") if path.is_dir() else [path])
    for path in sorted(files):
        if path.is_file() and path.name.endswith(RECEIPT_ENDINGS):
            location = path.relative_to(root) if path.is_relative_to(root) else path
            _parse_receipt(path.name, path.read_bytes(), str(location), uses)


def added_source_lines(root, base):
    if not base:
        return {}
    changes = subprocess.run(
        ["git", "diff", "--no-ext-diff", "--find-renames", "--no-color", "--unified=0", base, "--", *PYTHON_DIRS],
        check=True, cwd=root, capture_output=True, text=True,
    ).stdout
    result = defaultdict(set)
    path = ""
    for line in changes.splitlines():
        if line.startswith("+++ b/"):
            path = line.removeprefix("+++ b/")
        elif match := ADDED_LINE.match(line):
            start, count = int(match[1]), int(match[2]) if match[2] else 1
            result[path].update(range(start, start + count))
    return result


def native_alias_locations(root, catalog):
    """Allow only copied annotations at fixed paths inside an exact native artifact."""
    path = root / NATIVE_ALIASES
    if not path.is_file():
        return {}
    proof = json.loads(path.read_bytes())
    if proof["version"] != "native-census-reason-aliases-v1":
        raise ValueError("Unexpected archived native reason alias version")
    for role in ("donor", "receiver"):
        manifest = (root / proof[f"{role}_manifest"]).read_bytes()
        if sha256(manifest).hexdigest() != proof[f"{role}_release_id"] or proof[f"{role}_release_id"] != NATIVE_RELEASE_IDS[role] or (
            json.loads(manifest)["output_hashes"][proof["receipt_key"]] != proof[f"{role}_receipt_sha256"]
        ):
            raise ValueError(f"Native reason aliases lack their exact {role} release binding")
    with tarfile.open(root / proof["archive"], mode="r:gz") as archive:
        member = archive.getmember(proof["archive_member"])
        payload = archive.extractfile(member).read() if member.isfile() else b""
    if sha256(payload).hexdigest() != proof["receiver_receipt_sha256"]:
        raise ValueError("Native reason aliases require the exact archived receipt")
    prefix = f'{proof["archive"]}!{proof["archive_member"]}'
    native = UseRegistry()
    _parse_receipt(member.name, payload, prefix, native)
    accepted = {}
    for code, binding in proof["aliases"].items():
        paths = {prefix + location for location in binding["locations"]}
        if binding["canonical"] not in catalog or not paths or paths != native.locations[code]:
            raise ValueError(f"Invalid native archival reason binding: {code}")
        accepted[code] = paths
    return accepted


def archived_annotations(root, catalog):
    """Resolve historical reader annotations only inside the exact immutable receipt."""
    lookup = root / "docs/development/census_archive_reason_map.json"
    result = defaultdict(set)
    for location, record in json.loads(lookup.read_bytes()).items():
        file = (root / location).resolve()
        if file.parent != (root / "docs/research").resolve() or not file.name.endswith(".json.gz"):
            raise ValueError("Expected an archived research receipt")
        payload = file.read_bytes()
        if sha256(payload).hexdigest() != record["sha256"]:
            raise ValueError("Archive reason map requires the exact receipt")
        uses = UseRegistry()
        _parse_receipt(file.name, payload, location, uses)
        for code, target in record["aliases"].items():
            if target not in catalog or code not in uses or code in catalog:
                raise ValueError(f"Invalid archival annotation: {code}")
            result[code].update(uses.locations[code])
    return result


def audit_uses(uses, catalog, aliases, added, native=None):
    new_legacy = {}
    for code in (set(uses) & set(aliases)) - set(catalog):
        for location in uses.locations[code]:
            path, _, line = location.rpartition(":")
            if line.isdigit() and int(line) in added.get(path, ()):
                new_legacy[code] = location
    native = native or {}
    unknown = {}
    for code in set(uses) - set(catalog) - set(aliases):
        if unmatched := uses.locations[code] - native.get(code, set()):
            unknown[code] = min(unmatched)
    strict = {code: location for code, location in uses.canonical.items() if code not in catalog}
    gate_issues = {code: location for code, location in uses.blocking_gates.items() if code not in BLOCKING_GATE_CODES}
    return {"uncatalogued": unknown, "new_legacy_emissions": new_legacy,
            "noncanonical_active_output": strict, "invalid_blocking_gate": gate_issues}


def catalog_markdown(catalog):
    lines = [
        "# 通用關卡與原因代碼 v2 · Universal gates and reasons", "",
        "這份索引由 [v2 JSON](../../web/assets/reason_codes_v2.json) 產生，網站證據框使用同一份雙語說明。",
        "新增用途以通用代碼表示。來源、專案、引文、位置與科學語境留在欄格證據。",
        "歷史輸出使用 [舊代碼對照](../../web/assets/reason_code_legacy_crosswalk_v1.json) 閱讀，封存內容沿用原有位元組。",
        "逐格差異保留公式原有用途。具合格時間、公式及輸入血緣的正式組成衍生以 `FORMAL_VALUE_DERIVED` 核對。",
        "Generate this index with `PYTHONPATH=src python -B tools/check_reason_codes.py --write-doc`.", "",
        "| 代碼 | 類別 | 說明 | Description |", "| --- | --- | --- | --- |",
    ]
    lines.extend(
        f"| {code} | {entry['category']} | {entry['zh-Hant']} | {entry['en']} |"
        for code, entry in sorted(catalog.items())
    )
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Git merge base for added or changed tracked research receipts")
    parser.add_argument("--receipt", action="append", type=Path, default=[])
    parser.add_argument("--all-receipts", action="store_true")
    parser.add_argument("--write-doc", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    uses = UseRegistry()
    scan_code(root, uses)
    scan_receipts(root, uses, (path.resolve() for path in args.receipt), args.base, args.all_receipts)
    catalog = load_catalog(root)
    aliases = load_legacy_crosswalk(root, catalog)
    native = native_alias_locations(root, catalog)
    for code, refs in archived_annotations(root, catalog).items():
        native.setdefault(code, set()).update(refs)
    issues = audit_uses(uses, catalog, aliases, added_source_lines(root, args.base), native)
    for kind, findings in issues.items():
        for code, location in sorted(findings.items()):
            print(f"{kind}: {code}: {location}")
    if any(issues.values()):
        parser.exit(1, f"{sum(map(len, issues.values()))} invalid reason or gate code use(s)\n")
    markdown = catalog_markdown(catalog)
    reference = root / REFERENCE
    if args.write_doc:
        reference.write_text(markdown, encoding="utf-8")
    elif reference.read_text(encoding="utf-8") != markdown:
        parser.exit(1, "Reason reference differs from the catalog. Run with --write-doc.\n")
    print(f"Verified {len(uses)} emitted codes against {len(catalog)} universal codes, {len(aliases)} frozen aliases, "
          f"and {len(native)} exact-location native archive aliases.")


if __name__ == "__main__":
    main()
