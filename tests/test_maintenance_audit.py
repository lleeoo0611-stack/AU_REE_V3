"""Exercise maintenance limits and real dependency/reference resolution."""

from hashlib import sha256
import json
from pathlib import Path
from subprocess import check_output
from tempfile import TemporaryDirectory
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
from maintenance_audit import audit, audit_tree, budget_report, file_length_report, maintenance_errors, prohibited_tool_imports
from architecture_audit import source_metrics
from maintenance_profiles import (
    CURRENT_ENTRY_POINT, FROZEN_PROFILE_INPUTS, PROFILE_ROOT, RETIRED_ROOT, RETIREMENT_INDEX,
    historical_input_violations, profile_inventory,
)


class MaintenanceTests(unittest.TestCase):
    def test_file_lengths_use_complete_python_paths(self):
        baseline = {"src/over.py": b"\n" * 1001, "src/fixed.py": b"\n" * 1010}
        candidate = {"src/over.py": b"\n" * 1002, "src/fixed.py": b"\n" * 1008,
                     "tests/new.py": b"\n" * 1001, "tools/exact.py": b"\n" * 1000}
        self.assertEqual(file_length_report(baseline, candidate), [
            {"path": "src/over.py", "baseline": 1001, "candidate": 1002},
            {"path": "tests/new.py", "baseline": 0, "candidate": 1001},
        ])

    def test_code_ratchets_against_the_same_ast_measure(self):
        package = "src/example/"
        baseline = {
            package + "__init__.py": b"",
            package + "reader.py": b"def read(x):\n    return bool(x)\n",
            package + "records.py": b"def _item(x):\n    return bool(x)\n",
        }
        candidate = {**baseline,
            package + "reader.py": b"from .records import _item\ndef read(x):\n    return _item(x) if x else False\n",
            package + "records.py": b"from . import reader\ndef _item(x):\n    return bool(x)\n",
        }
        result = audit(baseline, candidate, "Maintenance: describe the change\n")
        self.assertEqual(result["status"], "FAIL")
        for gate in ("No source dependency cycles", "No static cross-module private references",
                     "Maximum AST branch score does not increase"):
            with self.subTest(gate=gate):
                self.assertEqual(result["checks"][gate], "FAIL")

    def test_static_cross_aggregate_tool_imports(self):
        base = {
            "tools/diagnose.py": b"",
            "src/research/__init__.py": b"",
            "src/research/tools.py": b"",
            "src/research/entry.py": (
                b"from importlib import import_module as resolve\n"
                b"from . import tools\n"
                b"import diagnose as diagnostic\n"
                b"from tools import diagnose\n"
                b"module = resolve(name='tools.other')\n"
            ),
        }
        result = list(prohibited_tool_imports(base))
        self.assertEqual({(r["line"], r["target"]) for r in result},
                         {(3, "diagnose"), (4, "tools"), (4, "tools.diagnose"), (5, "tools.other")})

    def test_static_private_module_reference_importlib_keyword(self):
        files = {"src/research/__init__.py": b"", "src/research/_resource.py": b"",
                 "src/research/core.py": b"import importlib as lib\nx = lib.import_module(name='research._resource')\n"}
        result = source_metrics(files)
        self.assertEqual(result["internal_static_edges"], [("research.core", "research._resource")])
        self.assertEqual(result["private_references_by_kind"], {"PRIVATE_MODULE_IMPORT": 1})

    def test_budget_counts_actual_new_blobs_and_ignores_modified_paths(self):
        baseline = {"docs/research/existing.json": b"{}"}
        candidate = {"docs/research/existing.json": b"a" * 5_000_001,
                     "docs/research/new.json.gz": b"b" * 5_000_000,
                     "docs/development/untracked.txt": b"c" * 5_000_001}
        self.assertEqual(budget_report(baseline, candidate), {
            "limit_bytes": 5_000_000, "added_bytes": 5_000_000,
            "new_files": {"docs/research/new.json.gz": 5_000_000},
        })

    def test_tools_growth_is_a_hard_git_tree_budget_with_deletions(self):
        baseline = {"tools/retired.py": b"\n" * 30}
        body = "Maintenance: Reason: reuse one new audit | Removed or merged: retire one obsolete helper\n"
        for tool_lines in (330, 331):
            with self.subTest(tool_lines=tool_lines):
                candidate = {"tools/nested/current.py": b"\n" * tool_lines,
                             "tools/study.json": b"\n" * 301, "src/study.py": b"\n" * 700}
                result = audit(baseline, candidate, body)
                expected = "PASS" if tool_lines == 330 else "FAIL"
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["checks"]["Tools Python net growth is at most 300 lines"], expected)
                self.assertEqual(result["python_tools_lines"], {
                    "merge_base": 30, "candidate": tool_lines, "net": tool_lines - 30, "limit": 300,
                })
                self.assertEqual(result["python_lines"]["net"], tool_lines - 30 + 700)

    def test_tool_limit_and_round_summary_use_tracked_blobs_not_export_attributes(self):
        with TemporaryDirectory() as temporary:
            repo = Path(temporary)
            files = {
                ".gitattributes": "tools/hidden.py export-ignore\ndocs/research/*_r*.json export-ignore\n",
                "tools/hidden.py": "\n" * 301,
                "docs/research/round_summary_r83.json": "{}",
                "docs/research/blocker_forecast_r84.json": "{}",
                "docs/development/au_ree_development_governance_v3.4.txt": "adopted",
            }
            for name, content in files.items():
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            check_output(["git", "init", "-q", str(repo)])
            check_output(["git", "add", "."], cwd=repo)
            check_output(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                          "-c", "commit.gpgsign=false", "commit", "-qm", "test tree"], cwd=repo)
            result = audit({}, audit_tree(repo, "HEAD"), "Maintenance: enforce the exact Git tree\n")
            self.assertEqual(result["python_tools_lines"]["net"], 301)
            self.assertIn("docs/research/round_summary_r83.json", result["round_summary_violations"])
            self.assertIn("docs/research/round_summary_r84.json", result["round_summary_violations"])
            self.assertIn("docs/research/round_summary_r84a.json", result["round_summary_violations"])
            self.assertEqual(result["status"], "FAIL")

    def test_pr_field_requirements(self):
        self.assertTrue(maintenance_errors("Maintenance:     \n", 15))
        self.assertEqual(maintenance_errors("Maintenance: Add one reused check\n", 1000), [])
        self.assertTrue(maintenance_errors("Maintenance: Add one reused check\n", 1001))
        self.assertTrue(maintenance_errors("Maintenance: Reason:  | Removed or merged: shared parser\n", 1001))
        self.assertTrue(maintenance_errors(None, 1001))
        self.assertEqual(maintenance_errors("Maintenance: Reason: valid task | Removed or merged: shared parser\n", 1001), [])

    def test_profile_citations_must_be_reachable(self):
        files = {
            PROFILE_ROOT + "active.json": b'{"inputs":{"path":"dependent.json"}}',
            PROFILE_ROOT + "dependent.json": b"{}",
            PROFILE_ROOT + "unused.json": b'{"path":"another.json"}',
            PROFILE_ROOT + "another.json": b'{"path":"unused.json"}',
            PROFILE_ROOT + "retained.json": b'{"candidate":true}',
            "src/project.py": b'# unused.json\n"unused.json"\nprofile = "active.json"\n',
            "docs/old.md": b"unused.json",
        }
        files["docs/research/candidate_manifest.json"] = json.dumps({
            "schema": "v3-native-research-release-v1",
            "input_artifacts": {"profile": sha256(files[PROFILE_ROOT + "retained.json"]).hexdigest()},
        }).encode()
        result = profile_inventory(files, {})
        self.assertEqual(result["unreferenced"], ["another.json", "unused.json"])
        self.assertEqual(result["references"]["dependent.json"], [PROFILE_ROOT + "active.json"])
        self.assertEqual(result["references"]["retained.json"], ["docs/research/candidate_manifest.json"])

    def test_retirement_only_allows_unchanged_exact_archival_leaf_references(self):
        name = "profile_v1.json"
        original = PROFILE_ROOT + name
        archived = RETIRED_ROOT + name
        blob = b'{"scope": "archived"}'
        commit = "c" * 40
        manifest = json.dumps({"schema": "research-version-input-manifest-v1", "releases": [{
            "input_tree_commit": commit, "profile_inputs": {"review": {"path": original, "sha256": sha256(blob).hexdigest()}},
        }]}).encode()
        fixture = {FROZEN_PROFILE_INPUTS: manifest,
                   PROFILE_ROOT + "profile_v2.json": b"{}",
                   "tests/test_live.py": b'profile = "profile_v2.json"',
                   RETIREMENT_INDEX: b"| `profile_v1.json` | `profile_v2.json` | Historic display. |\n"}
        baseline = {**fixture, original: blob}
        candidate = {**fixture, archived: blob}
        inventory = profile_inventory(candidate, baseline)
        self.assertEqual(inventory["retired_still_referenced"], [])
        self.assertEqual(inventory["retired_frozen_references"], {name: [FROZEN_PROFILE_INPUTS]})
        immutable_tree = {(commit, original): blob}
        self.assertEqual(historical_input_violations(candidate, lambda ref, path: immutable_tree[ref, path]), [])
        self.assertEqual(len(historical_input_violations(candidate, lambda _, __: b"different")), 1)
        for reference in ("tools/review.py", "config/research_policies/active.json", CURRENT_ENTRY_POINT):
            with self.subTest(reference=reference):
                live = {**candidate, reference: b'profile = "profile_v1.json"'}
                self.assertEqual(profile_inventory(live, baseline)["retired_still_referenced"], [name])
        changed = {**candidate, FROZEN_PROFILE_INPUTS: manifest + b"\n"}
        self.assertEqual(profile_inventory(changed, baseline)["retired_still_referenced"], [name])

    def test_retired_profiles_are_indexed_immutable_and_without_consumers(self):
        original = PROFILE_ROOT + "profile_v1.json"
        destination = RETIRED_ROOT + "profile_v1.json"
        baseline = {original: b"{}"}
        candidate = {
            destination: b"{}",
            PROFILE_ROOT + "profile_v2.json": b'[{"different": true}]',
            RETIREMENT_INDEX: b"| `profile_v1.json` | `profile_v2.json` | New profile continues the workflow. |\n",
            "tests/test_project.py": b'profile = "profile_v2.json"\n',
        }
        result = profile_inventory(candidate, baseline)
        self.assertEqual(result["unreferenced"], [])
        self.assertFalse(any(result["retirement_violations"].values()))
        candidate[destination] = b"changed\n"
        candidate["src/project.py"] = b'profile = "profile_v1.json"\n'
        result = profile_inventory(candidate, baseline)
        self.assertEqual(result["retired_still_referenced"], ["profile_v1.json"])
        self.assertEqual(result["retirement_violations"]["bytes_changed"], ["profile_v1.json"])
        self.assertEqual(result["retirement_violations"]["discarded"], ["profile_v1.json"])
