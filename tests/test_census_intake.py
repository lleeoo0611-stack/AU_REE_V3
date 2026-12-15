"""Public retrieval and disclosure-only evidence must never confer selection rights."""
import json
import unittest
from pathlib import Path


class CensusIntakeTests(unittest.TestCase):
    def test_directory_needs_whole_tenure_and_original(self):
        from research.census_recovery.disclosure_targets import directory_links
        projects = {"a": {"cells": {"tenements": {"entries": [{"value": "EL 1234"}]}}}}
        row = dict(role="discovery", projects=["a"])
        obj = dict(name="Region", metadata={"dc.identifier.tenure": [{"value": "EL12345"}]},
                   _links={"bundles": {"href": "https://example.org/bundles"}})
        data = {"_embedded": {"searchResult": {"_embedded": {"objects": [{"_embedded": {"indexableObject": obj}}]}}}}
        self.assertFalse(list(directory_links(row, data, projects)))
        obj["metadata"]["dc.identifier.tenure"][0]["value"] = "EL1234"
        self.assertEqual(["a"], next(directory_links(row, data, projects))[2])
        row.update(role="bundles", title="Region")
        self.assertFalse(list(directory_links(row, {"_embedded": {"bundles": [{"name": "THUMBNAIL"}]}}, projects)))

    def test_request_cost_never_changes_project_binding(self):
        from research.census_recovery.disclosure_targets import prioritize
        rows = {i: dict(url=f"https://{i}.example.org/report.pdf", projects=[i]) for i in ("a", "b")}
        groups = {i: dict(affected=["x"], operands={}) for i in rows}
        groups["b"]["operands"] = {"x": ["y", "z"]}
        self.assertEqual(["b"], prioritize(groups, rows, {})[0]["projects"])
        prior = {"p": dict(role="pdf", url=rows["b"]["url"], receipt="x", size=9000000)}
        self.assertEqual(["a"], prioritize(groups, rows, prior)[0]["projects"])

    def test_title_relevance_precedes_download_cost_and_downstream_fanout(self):
        from research.census_recovery.disclosure_targets import label_for, prioritize, topics
        self.assertFalse(topics(label_for("https://example.org/company-resources/", "Mineral Resources Ltd")))
        self.assertIn("estimate", topics(label_for("https://example.org/MaidenResource13Aug25.pdf", "")))
        self.assertIn("ree", topics(label_for("https://example.org/rare%20earth_assays.pdf", None)))
        self.assertIn("ree", topics(label_for("https://example.org/ConfirmsREEsAtSite.pdf", None)))
        self.assertIn("ree", topics(label_for("", "confirms REEs at a new deposit")))
        self.assertIn("estimate", topics(label_for("", "REEResourceEstimate")))
        groups = {"a": dict(resource_window=True, affected=["x"] * 25, operands={}),
                  "b": dict(oxide_panel=True, affected=["x"], operands={"el_tb4o7": ["a", "b"]})}
        rows = {i: dict(url=f"https://{i}.example.org/report.pdf", projects=[i]) for i in groups}
        rows["a"]["title"] = "Annual Report"
        rows["b"]["title"] = "Rare Earth Oxide Distribution"
        prior = {"p": dict(role="pdf", url=rows["b"]["url"], receipt="x", size=100000000)}
        self.assertEqual(["b"], prioritize(groups, rows, prior)[0]["projects"])
        self.assertEqual([1, 2], [rows[i]["demand"] for i in groups])

    def test_publisher_and_media_apply_one_filter_without_company_false_positives(self):
        import re, sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from research.census_recovery import disclosure_targets as dt
        groups = {"a": dict(resource_window=True, operands={}), "b": dict(oxide_panel=True, operands={})}
        env = SimpleNamespace(names=lambda i: re.compile("Hill" if i == "a" else "Creek"))
        page = dict(role="media", projects=["a", "b"], status="FETCHED", sha256="h", code="AA")
        def item(name, title):
            return dict(mime_type="application/pdf", source_url=f"https://example.org/{name}.pdf",
                        title=dict(rendered=title))
        media = [item("policy", "Privacy policy – Hill Resources Ltd"), item("x", "Hill Maiden Resource"),
                 item("y", "Creek rare earth oxide distribution"), item("z", "Hill Resources Ltd")]
        store = SimpleNamespace(read=lambda _: json.dumps(media))
        links = [dict(role="pdf", title="Whistleblower Policy of Hill Resources", code="AA",
                      projects=["a"], instant="", url="https://example.org/w.pdf", parents=["h"])]
        with patch.dict(sys.modules, {"descriptive_evidence": env}), patch.object(dt, "publisher_links", return_value=links):
            result = dt.leads({"m": page}, {}, store, groups, groups, {}, [])
            self.assertEqual([["b"], ["a"]], [r["projects"] for r in result])
            self.assertEqual([], dt.leads({"m": page}, {}, store, groups, groups, {"example.org"}, []))

    def test_same_response_only_parsed_once_per_issuer(self):
        from research.census_recovery.disclosure_targets import metadata_pages
        first = dict(role="index", code="A", status="FETCHED", sha256="hash", projects=["a"])
        routes = {"u": first, "v": dict(first, projects=["b"]), "w": dict(first, code="B")}
        records = list(metadata_pages(routes))
        self.assertEqual([["a", "b"], ["a"]], [r["projects"] for r in records])
        self.assertEqual(["a"], first["projects"])

    def test_navigation_resumes_without_recursion(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from research.census_recovery import disclosure_targets as dt
        links = [dict(role="issuer", url="https://example.org/reports/", title="Company Reports"),
                 dict(role="issuer", url="https://example.org/compliance/", title="Noise monitoring"),
                 dict(role="pdf", url="https://example.org/report.pdf", title="Annual Report")]
        with TemporaryDirectory() as d, patch.object(dt, "publisher_links", return_value=links) as scan:
            pending = dt.request_sections(Path(d), {}, {}, None, {}, {}, {}, [])
            self.assertEqual([links[0]["url"]], list(pending))
            self.assertFalse(dt.request_sections(Path(d), pending, {}, None, {}, {}, {}, []))
            scan.assert_called_once()

    def test_same_day_route_history_retains_failed_requests_across_reconstruction(self):
        from types import SimpleNamespace
        from research.census_recovery.disclosure_targets import prior_intake
        day = "2026-12-14"
        objects = dict(prev=dict(parent="a", cutoff=day, captures={"targeted.json": "t"}),
                       t=dict(cutoff=day, parent="a", sources={"targeting/routes.json": "r",
                                                              "targeting/restrictions.json": "blocked"}),
                       r={"url": {"status": "HTTP_403"}}, blocked={"example.org": "HTTP_403"})
        store = SimpleNamespace(read=lambda x: json.dumps(objects[x]))
        latest = dict(cutoff=day, captures={}, previous_inputs_sha256="prev")
        self.assertEqual((objects["r"], objects["blocked"], {}), prior_intake(latest, store, day))
        self.assertEqual(({}, {}, {}), prior_intake(latest, store, "2026-12-15"))
        objects["t"]["parent"] = "other"
        with self.assertRaises(ValueError):
            prior_intake(latest, store, day)

    def test_new_hash_is_not_new_evidence_or_a_new_target_cell(self):
        from research.census_recovery.disclosure_targets import conversion
        groups = {i: dict(resource_window=i == "a", oxide_panel=i == "b", affected=["mre_scope"], operands={})
                  for i in "abc"}
        captures = [dict(project_ids=["a", "b"], sha256=h) for h in ("old", "n", "n", "rejected")]
        idx = dict(n=dict(aliases={"a": [1], "b": [2]}, roles={"statement": [2], "oxide": [[2, [], ""]]}))
        gains = {("a", "deposit_type"): dict(entry=dict(evidence=dict(sha256="n")))}
        result = conversion(groups, captures, {"old"}, idx, gains)
        self.assertEqual(1, result["new_pdf"])
        self.assertEqual(dict(captured=2, new_pdf=2, named=2, same_page=1, target_additions=0, new_primary=1),
                         result["reach"])
        self.assertEqual({"n": [2]}, result["projects"]["b"]["same_page"])
        self.assertEqual([], result["projects"]["c"]["captured"])

    def test_citations_are_not_project_assignments(self):
        import re, sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from research.census_recovery import disclosure_targets as dt

        uri = "https://example.org/report.pdf"
        self.assertEqual(dt.original_url(uri+"#page=8",{"example.org"}),uri)
        for bad in (uri+"?token=x",uri+":x",uri.replace("https:", "http:"),
                    uri.replace("example", "other"),uri.replace("//","//name@")):
            self.assertFalse(dt.original_url(bad,{"example.org"}))
        parent = {"url": "https://example.org/a.pdf","final_url": "https://example.org/a.pdf"}
        paper = dict(projects=["p"],pages={"1":["p"]},dates=[],
                     links=[dict(page=1,url=uri,quote="Alpha REE mineral resource")]*2)
        registry = SimpleNamespace(PROJECTS={},names=lambda _:re.compile("Alpha"))
        with patch.dict(sys.modules,{"descriptive_evidence":registry}):
            args = ({"h":paper},[parent],{"p":{}})
            a = dt.citation_plan(*args,{}, {},None)
            self.assertEqual(a,dt.citation_plan(*args,{}, {},None))
            self.assertEqual(list(a[0]),[uri])
            self.assertEqual(a[0][uri]["parents"],["h"])
            self.assertEqual(a[0][uri]["refs"],["h#1"])
            self.assertFalse(dt.citation_plan(*args,{},{"example.org":"HTTP_403"},None)[0])
            self.assertFalse(dt.citation_plan(*args,{uri:{"status":"HTTP_404"}},{},None)[0])

    def test_citation_ancestry_across_dates_and_corruption(self):
        from types import SimpleNamespace
        from research.census_recovery.disclosure_targets import citation_history
        a = dict(cutoff="2025-09-01",parent="project",captures={"citations.json":"c"})
        b = dict(cutoff="2025-11-01",captures={},previous_inputs_sha256="a")
        objects = dict(a=a,c=dict(files={"routes.json":"r","restrictions.json":"b"},parent="project"),
                       r={"u":{"status":"HTTP_404"}},b={"host":"HTTP_403"})
        store = SimpleNamespace(read=lambda key:json.dumps(objects[key]))
        self.assertEqual(citation_history(b,store),(objects["r"],objects["b"]))
        a["previous_inputs_sha256"]="a"
        with self.assertRaises(ValueError):
            citation_history(b,store)

    def test_partial_oxide_list_inherits_all_remaining_oxide_targets(self):
        from research.census_recovery.disclosure_targets import targets
        project = {"p":dict(cells=dict(mre_scope=dict(entries=[1]),el_ceo2={},el_y2o3={}))}
        open_cells = {("p","el_y2o3")}
        self.assertEqual({},targets(project,open_cells,[]))
        self.assertEqual(["el_y2o3"],targets(project,open_cells,[],include_partial=True)["p"]["affected"])

    def test_project_cover_cannot_override_intervening_subject_or_negation(self):
        import re, sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from research.census_recovery.reported_context import pilot_product
        names = {"p":re.compile("Alpha"),"q":re.compile("Beta")}
        doc = dict(sha256="h",project_ids=["p"])
        registry = SimpleNamespace(PROJECTS=names,names=names.get)
        quote = "pilot plant study will produce 500 kg of mixed rare earth oxides as an intermediate product"
        def read(heading, text, edition=doc):
            pages = ["Alpha Project Update",heading,text]
            view = SimpleNamespace(pages=lambda _:pages,witness=lambda h,p,s:s in pages[p-1])
            return list(pilot_product("p",edition,view,names["p"]))
        with patch.dict(sys.modules,{"descriptive_evidence":registry}):
            fact, = read("",quote)
            self.assertEqual((fact["field"],fact["role"],fact["page"]),("product","PROPOSED_PRODUCT",3))
            self.assertFalse(read("Beta Project",quote))
            self.assertFalse(read("","It is not expected that the "+quote))
            self.assertFalse(read("",quote,dict(doc,project_ids=["p","q"])))

    def test_assay_only_when_complete_and_rounding_consistent(self):
        import importlib, sys, re
        from types import SimpleNamespace
        from unittest.mock import patch
        from au_ree_v3.comparability import TOTAL_REO_15
        from research.census_recovery import materialize, reported_context
        modules = dict(materialize=materialize,reported_context=reported_context,
                       descriptive_evidence=SimpleNamespace(names=None))
        with patch.dict(sys.modules,modules):
            panels = importlib.import_module("research.census_recovery.window_disclosures").concentrate_panels
        page = ["Table 8: Rare earth oxide grade of the Alpha monazite concentrate.", "Oxide Grade (wt%)",
                *(x+" 1.00" for x in TOTAL_REO_15),"TREO (incl. Y) 15.00"]
        alias = re.compile("Alpha")
        rows, = panels(page,alias)
        self.assertEqual(15,len(rows[0]))
        for wrong in (page[:-1]+["TREO (incl. Y) 16.00"],page[:3]+page[4:],page[:2]+[page[3]]+page[3:],
                      [page[0].replace("concentrate","ore")]+page[1:]):
            self.assertFalse(list(panels(wrong,alias)))

    def test_invalid_index_is_retried_and_never_frozen(self):
        import sys
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch
        from research.census_recovery import prepare
        archive = SimpleNamespace(read=lambda p: json.loads(p.read_bytes()))
        def write(path, data):
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(data))
        archive.save = write
        with patch.dict(sys.modules,{"inputs":archive,"prepare":prepare}), TemporaryDirectory() as tmp:
            from research.census_recovery.resume import Checkpoints
            jobs = Checkpoints(Path(tmp))
            valid = lambda record: record["pages"] > 0
            broken, _ = jobs.run("index",["one"],lambda:dict(pages=0))
            with self.assertRaises(ValueError):
                jobs.run("index",["one"],lambda:broken,valid=valid)
            self.assertEqual(jobs.run("index",["one"],lambda:dict(pages=10),valid=valid)[0],dict(pages=10))
            self.assertEqual(jobs.run("index",["one"],lambda:self.fail(),valid=valid)[0],dict(pages=10))
