import copy
from pathlib import Path
import unittest

from au_ree_v3.census_display_standard import (
    RESOURCE, add_formal, audit_formal_values, cell, coverage, entry, migrate_legacy, read_contract,
    review_mre_absence, validate,
)


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/research_profiles"
SHA = "b" * 64
PROJECT = "AU-00000000000000000000"


class Survey:
    def __init__(self, text, readable=(1,)):
        self.text = text
        self.readable = readable

    def pages(self, digest):
        return self.text

    def readable_pages(self, digest):
        return self.readable


class CensusDisplayStandardTests(unittest.TestCase):
    def setUp(self):
        self.spec, self.routes = read_contract(CONFIG)

    def test_all_51_routes_and_exact_group_sizes(self):
        self.assertEqual([c["id"] for c in self.spec["columns"][:2]], ["project_name", "developer"])
        self.assertEqual(len(self.spec["columns"]), 45)
        self.assertEqual(sum(c["expanded"] for c in self.spec["columns"]), 15)
        self.assertEqual(len(self.routes), 51)
        self.assertEqual(self.routes[6]["disposition"], "RETIRED")
        self.assertEqual(self.routes[27]["disposition"], "SOURCE")

    def test_verified_count_and_exact_values_including_mre_details(self):
        items = [entry(str(i), "FORMAL_SELECTION", badges=["VERIFIED"], formal_key=[PROJECT, str(i)],
                       lineage_id=str(i)) for i in range(91)]
        project = {"project_id": PROJECT, "cells": {c["id"]: cell() for c in self.spec["columns"]},
                   "review": items[:30], "mre_details": items[30:]}
        reference = {(PROJECT, str(i)): (str(i), str(i)) for i in range(91)}
        doc = {"schema_version": self.spec["schema_version"], "columns": self.spec["columns"],
               "projects": [project]}
        audit = validate(doc, self.spec, reference, {"EVIDENCE_UNBOUND"})
        self.assertEqual(len(audit), 91)
        self.assertEqual({r["category"] for r in audit}, {"REVIEW"})
        self.assertEqual({r["surface"] for r in audit}, {"MRE_DETAILS", "LEGACY_REVIEW"})
        outcomes = {
            "value": lambda x: x["review"][0].update(value="bad"),
            "lineage": lambda x: x["review"][0].update(lineage_id="bad"),
            "extra": lambda x: x["review"].append(x["review"][0]),
            "missing": lambda x: x["review"].pop(),
            "badge": lambda x: x["review"][0]["badges"].append("MADE_UP"),
            "column": lambda x: x["cells"].pop("state"),
            "status": lambda x: x["cells"]["state"].update(status="UNKNOWN"),
        }
        for label, mutate in outcomes.items():
            with self.subTest(label):
                changed = copy.deepcopy(doc)
                mutate(changed["projects"][0])
                with self.assertRaises(ValueError):
                    validate(changed, self.spec, reference, {"EVIDENCE_UNBOUND"})

    def test_formal_audit_distinguishes_expansion_stacks_and_missing_values(self):
        def formal(key):
            return entry(key, "FORMAL_SELECTION", badges=["VERIFIED"], formal_key=[PROJECT, key], lineage_id=key)

        reference = {(PROJECT, key): (key, key) for key in "abcdefg"}
        levels = {"mi_ore_mt": "CORE", "el_la2o3": "EXPANDED_E", "el_nd2o3": "EXPANDED_E"}
        project = {
            "project_id": PROJECT,
            "cells": {"mi_ore_mt": cell([formal("a")]), "el_la2o3": cell([formal("b")]),
                      "el_nd2o3": cell([formal("c"), formal("d")])},
            "mre_details": [formal("e")],
            "review": [formal("f")],
        }
        rows = audit_formal_values([project], levels, reference)
        self.assertEqual([row["category"] for row in rows], [
            "CORE", "EXPANDED_E", "MERGED_IN_CELL", "MERGED_IN_CELL", "REVIEW", "REVIEW", "NOT_FOUND",
        ])
        self.assertEqual({r["entry_ordinal"] for r in rows[2:4]}, {1, 2})
        self.assertEqual({r["verified_entries_in_cell"] for r in rows[2:4]}, {2})
        self.assertEqual([r["surface"] for r in rows[4:6]], ["MRE_DETAILS", "LEGACY_REVIEW"])
        self.assertEqual(rows[-1]["result"], "NOT_FOUND")

    def test_total_only_does_not_become_a_classified_cell(self):
        project = {"entries": {"mi_ore_mt": []}, "mre_details": [], "review": []}
        route = next(r for r in self.routes if r["legacy_id"] == "ore_mt")
        item = entry("20", "FORMAL_SELECTION", category="MEASURED_INDICATED_INFERRED_TOTAL")
        target = add_formal(project, route["target"], item, route)
        self.assertEqual(target, "mre_status")
        self.assertEqual(project["entries"]["mi_ore_mt"], [])
        self.assertEqual(project["mre_details"][0]["badges"], ["TOTAL_ONLY"])
        mi = entry("5", "FORMAL_SELECTION", category="MEASURED_INDICATED_TOTAL")
        self.assertEqual(add_formal(project, route["target"], mi, route), f"mi_{RESOURCE['ore_mt']}")
        self.assertEqual(project["entries"]["mi_ore_mt"], [mi])

    def test_absence_requires_complete_readable_originals(self):
        cutoff = "2026-12-01"
        source = {"kind": "pdf", "sha256": SHA, "temporal_decision": {"cutoff": cutoff}}
        self.assertEqual(review_mre_absence([source], Survey(("Exploration drilling programme",)), cutoff), [SHA])
        for survey in (Survey(()), Survey(("Annex",), ()), Survey(("Indicated Mineral Resource",))):
            with self.subTest(survey=survey.text):
                self.assertEqual(review_mre_absence([source], survey, cutoff), [])
        self.assertEqual(review_mre_absence([source, {**source, "kind": "html"}], Survey(("Annex",)), cutoff), [])

    def test_no_mre_counts_as_display_determined_only_under_first_method(self):
        sample = {"project_id": PROJECT, "cells": {c["id"]: cell() for c in self.spec["columns"]}}
        sample["cells"]["mre_date"] = cell(status="NO_MRE_IN_REVIEWED_SOURCES", reason="NO_SELECTED_MRE", reviewed=[SHA])
        sample["cells"]["mre_status"] = cell([entry("已查原件未見 MRE", "REVIEWED_ORIGINALS")])
        amounts = coverage([sample], self.spec["columns"])
        excluded, included = amounts["exclude_reviewed_no_mre"], amounts["include_reviewed_no_mre"]
        self.assertEqual(excluded["core_present"], [1, 28])
        self.assertEqual(included["core_present"], [1, 29])
        self.assertEqual(excluded["core_determined"], [2, 29])
        self.assertEqual(included["core_determined"], [1, 29])
        self.assertEqual(excluded["full_grid_present"], included["full_grid_present"])

    def test_crosswalk_keeps_unverified_values_and_retired_columns(self):
        old = dict.fromkeys((r["legacy_id"] for r in self.routes), "")
        old.update(project_id=PROJECT, developer="Issuer", country="Australia", source_name="ASX")
        p = {"cells": {"developer": cell()}, "legacy_review": []}
        rows = migrate_legacy({PROJECT: p}, {"CENSUS": {PROJECT: old}}, self.routes,
                              {(PROJECT, "project_id", PROJECT): "project_name"})
        self.assertEqual({r[2]: r[5] for r in rows}, {
            "project_id": "PRESENT", "developer": "NEEDS_VERIFICATION", "country": "RETIRED", "source_name": "SOURCE",
        })
        self.assertEqual(len(p["legacy_review"]), 2)
