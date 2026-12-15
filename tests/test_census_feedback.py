"""Census feedback only. Synthetic tables check admission boundaries independently of the archive."""

from collections import defaultdict
from types import SimpleNamespace
from pathlib import Path
import sys
from unittest.mock import patch
import unittest

from au_ree_v3.census_display_standard import cell
from au_ree_v3.contracts.temporal import TemporalDecision
from research.census_recovery.binding_review import oxide_context, rerouted_readings
from research.census_recovery.materialize import inventory_details
from research.census_recovery.resource_feedback import (
    amount_overlap, corroborate_rows, inventory_options, inventory_statement, linked_options, queue_options,
    refresh_options, statement_feedback,
)


HEADER = """Projects with REE resources ranked by contained Total Rare Earth Oxides (TREO)
Mineral Resource Estimates reported in accordance with JORC (2012) unless otherwise stated

                       Resources  Av. grade  Contained   Resource
Project  Status  Owner
                       (Mt)       (% TREO)   TREO (kt)    date
"""
GOOD = "North  Exploration  Historic Metals     40.00   0.10    40     01/06/2025"
SHA = "a"*64


def fixture(text, **change):
    def witness(sha, pg, quote):
        return sha == SHA and pg == 1 and " ".join(quote.split()) in " ".join(text.split())

    clock = TemporalDecision("proof", "temporal-evidence-v1", "ELIGIBLE", "exact", "2026-12-14", SHA,
                             "DOCUMENT", None, None, "UNCLASSIFIED", "2026-11-28", None, None, None, None,
                             "2026-11-28", ("anchor",), ("anchor",))
    ed = dict(temporal_decision=clock.to_dict(), sha256=SHA, receipt_sha256="b"*64,
              final_url="https://example.gov.au/record.pdf", project_ids=["north"])
    return (SimpleNamespace(name="North", project_id="north"), {**ed, **change},
            SimpleNamespace(pages=lambda h: [text], witness=witness))


def read(text, **kw):
    return inventory_statement(*fixture(text, **kw), [1], "2026-12-14")


def empty():
    return tuple(defaultdict(list) for _ in range(3))


class Jobs:
    def run(self, lane, inputs, fn):
        return fn(), lane


class FeedbackTest(unittest.TestCase):
    def test_missing_keys_receive_totals_before_selection(self):
        project, edition, view = fixture(HEADER + GOOD)
        index = {SHA: {"aliases": {"north": [1]}, "roles": {"statement": [1]}}}
        inputs = empty()
        audit = statement_feedback(project, {SHA:edition}, index, view, Jobs(), {"feedback":"v"},
                                   "2026-12-14", {"mre_scope","mre_date","mi_ore_mt"}, inputs)
        self.assertEqual(1, audit["candidates"])
        self.assertEqual({"mre_scope","mre_date"}, set(inputs[0]))
        self.assertEqual(["project_statement"], inputs[2]["mre_scope"])
        scope, = inputs[0]["mre_scope"]
        dates = inputs[0]["mre_date"]
        self.assertFalse(linked_options(dates, []))
        self.assertFalse(linked_options(dates, [dict(scope, statement_id="other")]))
        self.assertEqual("2025-06-01", linked_options(dates, [scope])[0]["value"])
        proof = scope["evidence"]["metadata"]
        self.assertFalse(proof["mcda_eligible"] or proof["formal"])
        self.assertEqual("Historic Metals", proof["printed_owner"])
        self.assertEqual("2026-11-28", proof["published_at_upper_bound"])
        self.assertFalse(scope["evidence"]["published_at"])
        data = dict(project_id="north", cells={"mre_scope":cell([scope])}, mre_details=[])
        doc = dict(projects=[data], total_only_projects=0)
        inventory_details(doc, [dict(project_id="north", column_id="mre_scope", entry=scope)])
        self.assertEqual(1, doc["total_only_projects"])
        self.assertEqual([("40.00","Mt"),("0.10","%"),("40","kt")],
                         [(t["value"], t["unit"]) for t in data["mre_details"]])
        self.assertTrue(all(t["badges"] == ["TOTAL_ONLY"] for t in data["mre_details"]))

    def test_inventory_links_only_the_unique_registered_name_owner_and_timed_row(self):
        project, edition, view = fixture(HEADER + GOOD, project_ids=["other"], kind="pdf", integrity="EXACT_SHA")
        project.developer = "Historic Metals"
        registry = {"north": project}
        fields = ("mre_scope", "mre_status", "mre_date")
        cells = {f: dict(status="NEEDS_VERIFICATION", entries=[]) for f in fields}
        board = dict(projects=[dict(project_id="north", name="North", cells=cells)], cutoff="2026-12-14")
        view.editions = {SHA: [edition]}
        view.cas = SimpleNamespace(read=lambda h: b'{"final_url":"https://example.gov.au/record.pdf"}')
        run = lambda: inventory_options(board, view, registry=registry)
        with patch("au_ree_v3.sources.validate_capture_proof") as verify:
            verify.return_value.evidence_id = "anchor"
            entries = run()
            self.assertEqual(sorted(item["column_id"] for item in entries), sorted(fields))
            for item in entries:
                meta = item["entry"]["evidence"]["metadata"]
                self.assertEqual(meta["inventory_link"]["row_line"], 7)
                self.assertTrue(meta["inventory_link"]["row_only"])
                self.assertFalse(meta["formal"] or meta["mcda_eligible"])
            self.assertEqual(edition["project_ids"], ["other"])
            self.assertFalse(cells["mre_scope"]["entries"])
            cells["tenements"] = {"entries":[{"value":"E10/11"}]}
            registry["peer"] = SimpleNamespace(name="Partial", developer="Historic Metals Limited", project_id="peer")
            active = dict(tenements=cells["tenements"], mre_scope=dict(entries=[dict(evidence={"sha256":SHA})]))
            board["projects"].append(dict(project_id="peer", name="Partial", cells=active))
            conflicts = []
            self.assertFalse(inventory_options(board, view, registry=registry, conflicts=conflicts))
            self.assertEqual(conflicts[0]["shared_titles"], ["E10/11"])
            self.assertFalse(conflicts[0]["issuer_comparisons"])
            board["projects"].pop()
            del registry["peer"]
            project.developer = "Historic Metals South"
            self.assertFalse(run())
            project.developer = "Historic Metals"
            registry["second"] = project
            self.assertFalse(run())
            del registry["second"]
            verify.return_value.evidence_id = "changed capture"
            self.assertFalse(run())
            verify.return_value.evidence_id = "anchor"
            edition["final_url"] = "https://different.gov.au/record.pdf"
            self.assertFalse(run())
            edition["final_url"] = "https://example.gov.au/record.pdf"
            cells["mre_date"]["status"] = "NOT_APPLICABLE"
            self.assertFalse(run())
            cells["mre_date"]["status"] = "NO_SOURCE"
            board["cutoff"] = "2026-11-27"
            self.assertFalse(run())

    def test_subordinate_scope_requires_all_three_published_intervals(self):
        lines = ["Table 9 | Example Inferred Mineral Resource Estimate – 2024", "Cut-off Tonnage TREO MREO",
                 "TREO (ppm) (Bt) (ppm) (ppm)", "1,000 2.00 1,500 320"]
        totals = dict(ore="2 000.00", grade="0.15", mass="3 000")
        finding, = amount_overlap(lines, "Example", totals)
        self.assertEqual(finding["inputs"], dict(ore="2.00", unit="Bt", grade_ppm="1500"))
        for change in (dict(mass="2 600"), dict(ore="1 999.98"), dict(grade="0.18")):
            self.assertFalse(list(amount_overlap(lines, "Example", {**totals, **change})))
        self.assertFalse(list(amount_overlap(lines, "Other", totals)))
        self.assertFalse(list(amount_overlap([s.replace("(Bt)", "(Mt)") for s in lines], "Example", totals)))

    def test_ambiguous_rows_dates_wrong_units_and_bad_balance_do_not_pass(self):
        for page in (HEADER + GOOD + "\n" + GOOD, HEADER + GOOD.replace("North", "North Ridge"),
                     HEADER + GOOD.replace("2025", "2027"), HEADER + GOOD.replace("0.10", "0.20"),
                     HEADER.replace("TREO (kt)", "REO (t)") + GOOD, HEADER.replace("JORC","unknown") + GOOD,
                     HEADER + GOOD.replace("01/06", "31/02"), HEADER + "Table 2\n" + GOOD):
            with self.subTest(page=page):
                self.assertFalse(read(page))
        self.assertTrue(read(HEADER + GOOD.replace("North", "North Ridge") + "\n" + GOOD))
        self.assertFalse(read(HEADER + GOOD, project_ids=["another"]))
        self.assertFalse(read(HEADER + GOOD, final_url="https://example.gov.au.other.com/file"))
        self.assertFalse(read(HEADER + GOOD, sha256="c"*64))
        clock = fixture(HEADER + GOOD)[1]["temporal_decision"]
        self.assertFalse(read(HEADER + GOOD, temporal_decision=dict(clock, status="CANDIDATE")))

    # Run the standalone reader with the same import root as resume.py.
    @patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "research/census_recovery"), *sys.path])
    def test_caption_route_queues_only_target_reading_in_open_keys(self):
        before = dict(lane="table", project="other", subjects=["north"], sha256=SHA, keys={"row":"loc"})
        data = fixture(HEADER + GOOD)
        cell_item = dict(statement_id="statement", value="40", evidence=dict(
            sha256=SHA, page=1, quote=GOOD, locator="p1r7", metadata={"temporal_decision_id":"proof"}))
        native = dict(page=1, line=7, issue=None, subjects=["north"], statement_id="statement",
                      keys={"row":"loc"}, quote=GOOD, tokens=[dict(role="inf_ore_mt", locator="p1r7")])
        def reader(pid, edition, view, fields, index, cache):
            self.assertEqual("north", pid)
            self.assertEqual({"inf_ore_mt"}, fields)
            return {"review":[native], "options":{"inf_ore_mt":[cell_item, dict(cell_item, statement_id="wrong")]}}
        inputs = empty()
        project, edition, view = data
        view.evidence_refs = {SHA:"raw"}
        args = (view, Jobs(), {"table":"t","feedback":"f"}, {SHA:{"aliases":{}}}, reader,
                {"north":{"fields":{"inf_ore_mt","product"}, "readings":inputs}})
        self.assertFalse(list(rerouted_readings([before], {"north":{}}, *args)))
        self.assertEqual(1, len(list(rerouted_readings([before], {"north":{SHA:edition}}, *args))))
        queue_options({"inf_ore_mt"}, inputs, {"inf_ore_mt":[cell_item]}, "repeat")
        self.assertEqual([cell_item], inputs[0]["inf_ore_mt"])
        self.assertEqual(["caption_review"], inputs[2]["inf_ore_mt"])

    def test_new_parent_refreshes_once_without_discarding_other_options(self):
        inputs = empty()
        field = "el_y2o3"
        inputs[0][field].append({"value": "first"})
        calls = []
        def reread():
            calls.append(field)
            return {field:[{"value":"second"}]}, {field:[]}, {field:["r"]}
        for changed in (False, True, False):
            refresh_options(field, changed, inputs, {}, set(), reread)
        self.assertEqual([field], calls)
        self.assertEqual(["first","second"], [x["value"] for x in inputs[0][field]])

    def test_no_cross_page_borrowing_through_a_new_table_or_changed_unit(self):
        previous = "Top cuts applied\nREO  East  West\nLa2O3  10 ppm 20 ppm\nCeO2  20 ppm 40 ppm"
        now = ["Ho2O3  10 ppm 30 ppm", "Lu2O3  20 ppm 40 ppm"]
        proof = oxide_context(now, 1, previous, 9)
        self.assertEqual(("threshold",8,1), (proof["role"],proof["page"],proof["line"]))
        self.assertIsNone(oxide_context(["Table 4: Resource",*now],2,previous,9))
        self.assertIsNone(oxide_context(["Ho2O3  1%  2%"],0,previous,9))
        self.assertEqual("price", oxide_context(["Oxide prices","Pr6O11 25%"],1,"",1)["role"])
        self.assertEqual("sample or process", oxide_context(["MREC Recovery (%)",*now],2,"",1)["role"])

    def test_corroboration_needs_full_partition_repeated_table_and_identical_values(self):
        token = dict(role="ore_mt", value="10", unit="Mt", chemical_basis=None)
        row = dict(lane="table", id="r", project="p", sha256="a", page=1, caption=4,
                   keys=dict(estimate="e",partition="ctx"), tokens=[token])
        other = dict(row, sha256="b",id="s")
        links = {("p","a"):[dict(page=1,caption=4,signature="table",other=["b",1,4])]}
        self.assertEqual("s", corroborate_rows([row,other],links)["r"][0]["witness"])
        for variant in (dict(project="different"), dict(keys=dict(estimate=None,partition="ctx")),
                        dict(tokens=[dict(token,unit="kt")]), dict(page=2), dict(issue="FIELD_BINDING_UNBOUND")):
            self.assertFalse(corroborate_rows([row,dict(other,**variant)],links))
