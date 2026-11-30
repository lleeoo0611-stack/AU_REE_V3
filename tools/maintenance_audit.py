"""Enforce development-governance maintenance requirements against the Git merge base."""

import argparse
import ast
import json
from pathlib import Path
import re
import sys

from architecture_audit import ImportEvidence, source_files, source_metrics
from engineering_benchmark import git, module_name
from maintenance_profiles import historical_input_violations, profile_inventory
from au_ree_v3.contracts.round_summary import FORECAST_PATH, GOVERNANCE_ADOPTION_SUMMARIES, SUMMARY_PATH, round_summary_violations

MAX_NEW_FILE_LINES = 1_000
MAX_TOOLS_PYTHON_NET_GROWTH = 300
GROWTH_EXPLANATION_LINES = 1_000
MAX_RESEARCH_ADDED_BYTES = 5_000_000
MAINTENANCE_FIELD = re.compile(r"^Maintenance:[ \t]*(.+?)[ \t]*$", re.MULTILINE)
GROWTH_EXPLANATION = re.compile(r"^Reason:\s*(\S[^|]*)\|\s*Removed or merged:\s*(\S.*)$", re.IGNORECASE)


def python_lines(raw):
    return len(raw.splitlines())


def file_length_report(base, candidate):
    violations = []
    for path, raw in sorted(candidate.items()):
        if not path.endswith(".py"):
            continue
        new = python_lines(raw)
        old = python_lines(base[path]) if path in base else 0
        if new > MAX_NEW_FILE_LINES and (path not in base or old > MAX_NEW_FILE_LINES and new > old):
            violations.append({"path": path, "baseline": old, "candidate": new})
    return violations


def report_metrics(files):
    measures = source_metrics(files)
    return {key: value for key, value in measures.items() if key != "function_scores"}


def prohibited_tool_imports(files):
    tool_paths = {path.removeprefix("tools/") for path in files if path.startswith("tools/") and path.endswith(".py")}
    bare_tools = {module_name(Path(path)) for path in tool_paths}
    targets = {"tools", *(f"tools.{name}" for name in bare_tools), *bare_tools}
    for path, raw in sorted(files.items()):
        if not path.startswith("src/") or not path.endswith(".py"):
            continue
        module = module_name(Path(path.removeprefix("src/")))
        imports = ImportEvidence(module, path, ast.parse(raw, filename=path), targets)
        imports.collect_assignments()
        imports.collect_accesses(lambda _: None)
        yield from imports.edges
        for node in imports.nodes:
            if isinstance(node, ast.Import):
                qualified = [name.name for name in node.names if name.name.startswith("tools.")]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                qualified = [node.module] if (node.module or "").startswith("tools.") else []
            else:
                qualified = []
            for target in qualified:
                if target not in targets:
                    yield {"origin": module, "target": target, "path": path, "line": node.lineno, "kind": "IMPORT"}
        for imported in imports.dynamic:
            target = imported["resolved_target"] or ""
            if target.startswith("tools.") and target not in targets:
                yield {"origin": module, "target": target, "path": path, "line": imported["line"],
                       "kind": "LITERAL_MODULE_IMPORT"}


def count_maintained_lines(files, roots=("src/", "tools/")):
    return sum(python_lines(raw) for path, raw in files.items() if path.startswith(roots) and path.endswith(".py"))


def maintenance_errors(body, net_growth):
    if body is None:
        return ["Net Python growth over 1,000 lines requires a PR Maintenance explanation."] if net_growth > GROWTH_EXPLANATION_LINES else []
    fields = [field.strip() for field in MAINTENANCE_FIELD.findall(body)]
    if len(fields) != 1 or not fields[0]:
        return ["Provide one nonempty Maintenance: line in the PR body."]
    if net_growth > GROWTH_EXPLANATION_LINES and not GROWTH_EXPLANATION.fullmatch(fields[0]):
        return ["For net Python growth over 1,000 use Maintenance: Reason: ... | Removed or merged: ..."]
    return []


def budget_report(base, candidate):
    added = {path: len(candidate[path]) for path in sorted(candidate.keys() - base.keys()) if path.startswith("docs/research/")}
    return {"limit_bytes": MAX_RESEARCH_ADDED_BYTES, "added_bytes": sum(added.values()), "new_files": added}


def report_violations(old, new, profiles, size, lengths, tool_imports, maintenance, tool_lines, summaries):
    checks = {
        "No source dependency cycles": not new["static_cycles"],
        "No static cross-module private references": not new["private_reference_sites"],
        "Maximum AST branch score does not increase": (new["branch_score_max"] or 0) <= (old["branch_score_max"] or 0),
        "Cross-module duplicate function groups do not increase": len(new["cross_module_duplicate_groups"]) <= len(old["cross_module_duplicate_groups"]),
        "Python file lengths comply": not lengths,
        "Source imports no tools": not tool_imports,
        "Tools Python net growth is at most 300 lines": tool_lines["net"] <= tool_lines["limit"],
        "Research round summaries match their contract": not summaries,
        "All active research profiles are referenced": not profiles["unreferenced"],
        "Retired profiles are unused and preserved": not profiles["retired_still_referenced"] and not any(profiles["retirement_violations"].values()),
        "Pinned historical inputs match the immutable Git trees": not profiles["historical_input_violations"],
        "New research receipts fit the tracked byte budget": size["added_bytes"] <= size["limit_bytes"],
        "PR Maintenance field complies": not maintenance,
    }
    return {label: "PASS" if passed else "FAIL" for label, passed in checks.items()}


def audit(base, candidate, body, show_blob=None):
    old, new = report_metrics(base), report_metrics(candidate)
    profiles = profile_inventory(candidate, base)
    profiles["historical_input_violations"] = historical_input_violations(candidate, show_blob) if show_blob else []
    size = budget_report(base, candidate)
    lengths = file_length_report(base, candidate)
    tool_imports = list(prohibited_tool_imports(candidate))
    old_lines, new_lines = (count_maintained_lines(files) for files in (base, candidate))
    maintenance = maintenance_errors(body, new_lines - old_lines)
    old_tools, new_tools = (count_maintained_lines(files, ("tools/",)) for files in (base, candidate))
    tool_lines = {"merge_base": old_tools, "candidate": new_tools, "net": new_tools - old_tools,
                  "limit": MAX_TOOLS_PYTHON_NET_GROWTH}
    summaries = round_summary_violations(base, candidate)
    checks = report_violations(old, new, profiles, size, lengths, tool_imports, maintenance, tool_lines, summaries)
    return {"schema": "repository-maintenance-audit-v1", "status": "FAIL" if "FAIL" in checks.values() else "PASS",
            "checks": checks, "baseline_architecture": old, "candidate_architecture": new,
            "python_lines": {"merge_base": old_lines, "candidate": new_lines, "net": new_lines - old_lines},
            "python_tools_lines": tool_lines, "round_summary_violations": summaries,
            "length_violations": lengths, "src_to_tools_imports": tool_imports, "research_profiles": profiles,
            "research_receipt_budget": size, "maintenance_errors": maintenance}


def audit_tree(repository, revision):
    files = source_files(repository, revision, [])
    paths = git(repository, "ls-tree", "-rz", "--name-only", revision, "--",
                "tools/", "docs/research/", *GOVERNANCE_ADOPTION_SUMMARIES)
    for name in paths.decode().split("\0"):
        if ((name.startswith("tools/") and name.endswith(".py")) or name in GOVERNANCE_ADOPTION_SUMMARIES
                or SUMMARY_PATH.fullmatch(name) or FORECAST_PATH.fullmatch(name)):
            files[name] = git(repository, "show", f"{revision}:{name}")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    parser.add_argument("--base", required=True, help="Git ref used to find the merge base with --candidate.")
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--out", type=Path, required=True)
    body = parser.add_mutually_exclusive_group(required=True)
    body.add_argument("--maintenance-file", help="Raw PR body file or - to read stdin.")
    body.add_argument("--no-pr", action="store_true", help="Check a direct push lacking an associated PR.")
    args = parser.parse_args()
    merge_base = git(args.repository, "merge-base", "--", args.base, args.candidate).decode().strip()
    candidate = git(args.repository, "rev-parse", "--verify", "--end-of-options", args.candidate + "^{commit}").decode().strip()
    source_sets = [audit_tree(args.repository, revision) for revision in (merge_base, candidate)]
    text = (sys.stdin.read() if args.maintenance_file == "-" else Path(args.maintenance_file).read_text()) if args.maintenance_file else None

    def show_blob(commit, path):
        return git(args.repository, "show", f"{commit}:{path}")

    receipt = {"merge_base": merge_base, "candidate": candidate, **audit(*source_sets, text, show_blob=show_blob)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for label, status in receipt["checks"].items():
        print(f"{status}: {label}")
    print(f"Details: {args.out}")
    return int(receipt["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
