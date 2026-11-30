"""Check reason and gate identifiers emitted by production code and research receipts."""

import argparse
import ast
from collections import defaultdict
import csv
import gzip
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
import subprocess
import tarfile


CATALOG = Path("web/assets/reason_codes_v1.json")
REFERENCE = Path("docs/development/reason_codes_v1.md")
CATEGORIES = {"DATA_GAP", "RULE_LIMIT", "ACCESS_BLOCK", "ENGINEERING"}
CODE = re.compile(r"(?:[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)*|[A-Z]+[0-9]+(?:-[0-9]+)?)\Z")
REASON_FIELD = re.compile(r"(?:^|_)(?:reason|subreason)(?:_code)?$")
GATE_FIELD = re.compile(r"(?:^|_)(?:gate|gate_code)$")
REASON_COLLECTION = re.compile(r"(?:^|_)(?:reasons|reason_codes|reason_counts|by_reason|reason_cell_counts)$")
GATE_COLLECTION = re.compile(r"(?:^|_)(?:gates|gate_counts|by_open_gate)$")
RECEIPT_ENDINGS = (".csv", ".csv.gz", ".json", ".json.gz", ".jsonl", ".jsonl.gz", ".tar.gz", ".tgz")
PYTHON_DIRS = ("src", "tools")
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


def _append(uses, code, location):
    if isinstance(code, str) and CODE.fullmatch(code):
        uses.setdefault(code, location)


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
        _append(uses, data, location)
    elif _semantic_field(field, REASON_COLLECTION):
        _append(uses, data, location)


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
                    _append(uses, value, path)
            else:
                _append(uses, value, path)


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


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate reason catalog field: {key}")
        result[key] = value
    return result


def load_catalog(root):
    catalog = json.loads((root / CATALOG).read_bytes(), object_pairs_hook=_unique_object)
    if catalog.keys() != {"version", "codes"} or catalog["version"] != "reason-codes-v1":
        raise ValueError("Expected the versioned reason-codes-v1 catalog")
    for code, entry in catalog["codes"].items():
        if not CODE.fullmatch(code) or entry.keys() != {"category", "en", "zh-Hant"}:
            raise ValueError(f"Invalid catalog entry: {code}")
        if entry["category"] not in CATEGORIES or any(not entry[lang].strip() for lang in ("en", "zh-Hant")):
            raise ValueError(f"Missing category or description: {code}")
    return catalog["codes"]


def catalog_markdown(catalog):
    lines = [
        "# 關卡與原因代碼 v1", "",
        "這份索引由 web/assets/reason_codes_v1.json 產生。網站證據框採用相同說明。",
        "新增程式輸出代碼時，先更新登錄檔，再執行 python -B tools/check_reason_codes.py --write-doc。",
        "掃描範圍包含程式中明確的原因欄與關卡輸出，以及本輪新增或修改的研究收據。",
        "使用 --receipt PATH 可驗證額外的實際執行收據，使用 --all-receipts 可驗證歷史收據。",
        "歷史文字說明與證據原文不受代碼檢查影響。", "",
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
    uses = {}
    scan_code(root, uses)
    scan_receipts(root, uses, (path.resolve() for path in args.receipt), args.base, args.all_receipts)
    catalog = load_catalog(root)
    unknown = set(uses) - set(catalog)
    for code in sorted(unknown):
        print(f"{code}: {uses[code]}")
    if unknown:
        parser.exit(1, f"{len(unknown)} unregistered reason or gate code(s)\n")
    markdown = catalog_markdown(catalog)
    reference = root / REFERENCE
    if args.write_doc:
        reference.write_text(markdown, encoding="utf-8")
    elif reference.read_text(encoding="utf-8") != markdown:
        parser.exit(1, "Reason reference differs from the catalog. Run with --write-doc.\n")
    print(f"Verified {len(uses)} emitted codes against {len(catalog)} registered codes.")


if __name__ == "__main__":
    main()
