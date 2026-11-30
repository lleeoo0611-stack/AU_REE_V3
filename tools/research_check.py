"""Run scoped checks or the pinned research validation suite."""

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
STAGES = ("build", "replay_a", "replay_b", "oracle", "tests", "chromium")
INITIAL_GATES = {"F0", "F1", "F2", "F3"}
EXACT_FIXTURES = {
    "r79": ("880df84b0cfc1adbf589841c61b0f0c8d3277b8087dffa3bb01006fedb9f488f", (
        "AU_REE_GOVERNMENT_DATASET", "AU_REE_PURPOSE_ATTRIBUTE", "AU_REE_RESOURCE_METHOD",
    )),
    "r82": ("c2cdd903a8959adb2eacf628292ea9748b2b4b06ea3ab55640c97b14ad8c677e", (
        "AU_REE_RESOURCE_PUBLICATION",
    )),
}


@dataclass(frozen=True)
class Step:
    name: str
    argv: tuple[str, ...]
    receipt: Path | None = None


def read_json(path):
    return json.loads(path.read_bytes())


def fixture_environment(inputs, directory):
    if set(inputs) != EXACT_FIXTURES.keys():
        raise ValueError("Full plan requires separate pinned R79 and R82 fixture cohorts")
    variables = {}
    for role, entry in inputs.items():
        digest, prefixes = EXACT_FIXTURES[role]
        manifest = (directory / entry["manifest"]).resolve()
        store = (directory / entry["store"]).resolve()
        if sha256(manifest.read_bytes()).hexdigest() != digest or not (store / "objects").is_dir():
            raise ValueError(f"Exact fixture {role} does not match its frozen manifest and CAS")
        for prefix in prefixes:
            variables[f"{prefix}_MANIFEST"] = str(manifest)
            variables[f"{prefix}_ASSETS"] = str(store)
    return variables


def full_steps(plan_path):
    plan = read_json(plan_path)
    if plan.get("schema") != "research-verification-plan-v1" or set(plan.get("steps", {})) != set(STAGES):
        raise ValueError("Full plan requires build, both replays, Oracle, tests and Chromium")
    reference = (plan_path.parent / plan["reference_manifest"]).resolve()
    frozen = read_json(reference)
    if sha256(reference.read_bytes()).hexdigest() != plan["reference_release_id"]:
        raise ValueError("Full plan reference manifest does not match its pinned release ID")
    steps = []
    for name in STAGES:
        entry = plan["steps"][name]
        argv = entry.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and arg for arg in argv):
            raise ValueError(f"Full stage {name} requires an argument vector")
        receipt = entry.get("receipt")
        if name != "tests" and not receipt:
            raise ValueError(f"Full stage {name} requires execution evidence")
        steps.append(Step(name, tuple(argv), (plan_path.parent / receipt).resolve() if receipt else None))
    return tuple(steps), frozen["output_hashes"], fixture_environment(plan.get("fixtures", {}), plan_path.parent)


def verify_result(step, expected):
    if step.receipt is None:
        return
    result = read_json(step.receipt)
    if step.name == "build":
        actual = result["gates"]
        if not INITIAL_GATES <= actual.keys() or any(actual[gate] != "PASS" for gate in INITIAL_GATES):
            raise ValueError("The verified build must pass F0–F3")
        hashes = result.get("scientific_artifacts")
    elif step.name in {"replay_a", "replay_b"}:
        if result.get("status") != "PASS" or result.get("F4") != "PASS":
            raise ValueError(f"{step.name} did not pass F4")
        hashes = result.get("actual")
    else:
        if result.get("status") != "PASS":
            raise ValueError(f"{step.name} evidence did not pass")
        return
    if not expected or hashes != expected:
        raise ValueError(f"{step.name} science differs from the pinned manifest")


def execute(steps, *, expected=None, timeout=None, fixtures=None):
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    prior = env.get("PYTHONPATH")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT / "src"), str(ROOT), prior)))
    if fixtures:
        env.update(fixtures)
    receipts = []
    start = perf_counter()
    for step in steps:
        started = perf_counter()
        remaining = max(timeout - (started - start), 0.001) if timeout else None
        try:
            before = step.receipt.stat().st_mtime_ns if step.receipt and step.receipt.exists() else None
            subprocess.run(step.argv, cwd=ROOT, env=env, check=True, timeout=remaining)
            if step.receipt and before == step.receipt.stat().st_mtime_ns:
                raise ValueError(f"{step.name} did not refresh its execution receipt")
            if expected is not None:
                verify_result(step, expected)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            receipts.append({"stage": step.name, "status": "FAIL", "wall_seconds": perf_counter() - started,
                             "detail": str(error)})
            break
        else:
            result = {"stage": step.name, "status": "PASS", "wall_seconds": perf_counter() - started}
            if step.receipt:
                result["receipt_sha256"] = sha256(step.receipt.read_bytes()).hexdigest()
            receipts.append(result)
    complete = len(receipts) == len(steps) and all(item["status"] == "PASS" for item in receipts)
    return {"status": "PASS" if complete else "FAIL", "wall_seconds": perf_counter() - start, "stages": receipts}


def quick_steps(base, patterns):
    python = sys.executable
    return (
        Step("diff", ("git", "diff", "--check", base)),
        Step("reasons", (python, "-B", "tools/check_reason_codes.py", "--base", base)),
        *(Step(pattern, (python, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", pattern))
          for pattern in patterns),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    quick = commands.add_parser("quick", help="Verify affected consumer tests and static constraints")
    quick.add_argument("--base", default="origin/main")
    quick.add_argument("--test", action="append", required=True, metavar="GLOB")
    full = commands.add_parser("full", help="Run the pinned build, cold replays, Oracle, test and browser suite")
    full.add_argument("--plan", required=True, type=Path)
    for command in (quick, full):
        command.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.mode == "quick":
        if not all(any((ROOT / "tests").glob(pattern)) for pattern in args.test):
            parser.error("Every quick test pattern must resolve to a test file")
        result = execute(quick_steps(args.base, args.test), timeout=180)
    else:
        steps, expected, fixtures = full_steps(args.plan.resolve())
        result = execute(steps, expected=expected, fixtures=fixtures)
        result["plan_sha256"] = sha256(args.plan.read_bytes()).hexdigest()
    result["schema"] = "research-verification-execution-v1"
    result["mode"] = args.mode
    payload = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.write_text(payload)
    else:
        print(payload, end="")
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
