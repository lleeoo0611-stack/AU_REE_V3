"""Public byte-bound evidence chain; no live requests or private CAS required."""

from collections import Counter
from pathlib import Path
import json
import unittest

from research.census_recovery.materialize import load, rebuild, as_json, digest


ROOT = Path(__file__).resolve().parents[1] / "docs/research"


def verified(obj):
    if isinstance(obj, dict):
        if obj.get("formal_key") and "VERIFIED" in obj.get("badges", ()):
            yield tuple(obj["formal_key"]), digest(as_json(obj))
        for item in obj.values():
            yield from verified(item)
    elif isinstance(obj, list):
        for item in obj:
            yield from verified(item)


class CensusIncrementalTest(unittest.TestCase):
    def test_public_display_replay(self):
        board = load(ROOT / "census_candidate_r344.json.gz")
        original = Counter(verified(board))
        self.assertEqual(91, len({key for key, _ in original}))
        for tag in ("r345", "r346", "r347", "r348", "r349", "r350", "r351", "r352", "r353", "r354", "r355", "r356", "r357", "r358", "r359"):
            with self.subTest(tag=tag):
                path = ROOT / f"census_evidence_{tag}.json.gz"
                summary = json.loads((ROOT / f"round_summary_{tag}.json").read_bytes())
                self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
                proof = load(path)
                prior = board
                board = rebuild(board, proof)
                if tag == "r359":
                    self.check_alignment(summary, proof)
                if tag == "r348":
                    self.check_maintenance(prior, board, proof)
                if tag == "r349":
                    self.check_targets(prior, board, summary)
                if tag == "r357":
                    self.check_feedback(prior, board, summary, proof)
                if tag == "r356":
                    self.check_binding_review(prior, board, summary, proof)
                if tag == "r355":
                    self.check_document_readers(prior, board, summary, proof)
                if tag == "r354":
                    self.check_disclosures(prior, board, summary, proof)
                if tag == "r353":
                    self.check_reconstruction(prior, board, summary, proof)
                if tag == "r352":
                    self.check_capture(prior, board, summary, proof)
                if tag == "r351":
                    self.check_context(prior, board, summary, proof)
                if tag == "r350":
                    self.check_oxides(prior, board, summary, proof)
                self.assertEqual(summary["candidate_id"], board["candidate_id"])
                self.assertEqual(original, Counter(verified(board)))
                self.assertEqual(93, len(board["projects"]))
                self.assertTrue(all(len(p["cells"]) == 45 for p in board["projects"]))
        cells = Counter(c["status"] for p in board["projects"] for c in p["cells"].values())
        self.assertEqual((2015, 161), (cells["PRESENT"], cells["NOT_APPLICABLE"]))

    def check_alignment(self, summary, proof):
        path = ROOT / "census_routing_r359.json.gz"
        self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
        data = load(path)
        self.assertEqual(summary["candidate_id"],data["candidate"])
        self.assertEqual(summary["parent_candidate_id"],data["trial"]["baseline"])
        self.assertEqual(2012,len({(v["project_id"],v["column_id"]) for v in data["cells"]}))
        self.assertEqual(2009,sum(not v["added"] for v in data["cells"]))
        pages = data["trial"]["pages"]
        self.assertEqual(420,len({(r["source"],r["page"]) for r in pages}))
        self.assertEqual(712,sum(len(r["routes"].get("control",[])) for r in pages))
        self.assertFalse(any(r["projection_allowed"] for r in pages))
        stats = summary["reader_scores"]
        self.assertEqual(stats["controls"]["tableformer"],sum(len(r["control_aligned"]) for r in pages))
        self.assertEqual(0,stats["model_writes"])
        self.assertEqual(3,len(proof["additions"]))
        witnesses = {(r["project"],r["field"]):r for r in data["trial"]["confirmation"]}
        for item in proof["additions"]:
            e = item["entry"]["evidence"]
            seen = witnesses[item["project_id"],item["column_id"]]
            self.assertEqual((1,e["sha256"],e["page"],digest(e["quote"].encode())),
                             (seen["strict_matches"],seen["sha256"],seen["page"],seen["quote_sha256"]))
            meta = e["metadata"]
            self.assertTrue(meta["display_only"] and not meta["formal"] and not meta["mcda_eligible"])
            self.assertIn(meta["term"],e["quote"])
            if item["column_id"]=="product":
                self.assertTrue(meta["relation"]["conditional"])
            else:
                self.assertTrue(meta["term"].startswith("Regionally,"))

    def check_feedback(self, prior, board, summary, proof):
        path = ROOT / "census_routing_r357.json.gz"
        self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
        data = load(path)
        self.assertEqual((prior["candidate_id"], board["candidate_id"], proof["ledger"]),
                         (data["base"], data["candidate"], data["ledger"]))
        before = {(p["project_id"], k): c for p in prior["projects"] for k, c in p["cells"].items()}
        missing = {k for k, v in before.items() if v["status"] not in ("NOT_APPLICABLE", "PRESENT")}
        cells = {(v["project_id"], v["column_id"]): v for v in data["cells"]}
        self.assertEqual((2019, missing), (len(data["cells"]), set(cells)))
        self.assertEqual(49, sum(bool(v["scope_search"]) for v in cells.values()))
        self.assertEqual(61, len(data["quantities"]))
        self.assertTrue(all(x["id"] and x["role"] for x in data["quantities"]))
        self.assertEqual(13, sum(x["role"] == "local value and unit" for x in data["quantities"]))
        changed = {(p["project_id"], k) for p in board["projects"] for k, c in p["cells"].items()
                   if c != before[p["project_id"], k]}
        self.assertEqual(changed, {k for k, v in cells.items() if v["added"]})
        self.assertEqual({"mre_scope", "mre_status", "mre_date"}, {k for pid, k in changed})
        self.assertEqual(3, len(changed))
        scoped = next(p for p in board["projects"] if (p["project_id"], "mre_scope") in changed)
        details = scoped["mre_details"]
        self.assertEqual([("22.90", "Mt"), ("0.11", "%"), ("25", "kt")],
                         [(v["value"], v["unit"]) for v in details])
        for v in details:
            self.assertIn("TOTAL_ONLY", v["badges"])
            self.assertFalse(v["evidence"]["metadata"]["mcda_eligible"])
            self.assertEqual(data["addition"]["sha256"], v["evidence"]["sha256"])

    def check_binding_review(self, prior, board, summary, proof):
        path = ROOT / "census_routing_r356.json.gz"
        self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
        data = load(path)
        self.assertEqual((prior["candidate_id"], board["candidate_id"]), (data["base"], data["candidate"]))
        self.assertEqual(proof["ledger"], data["ledger"])
        self.assertEqual(1675, len({x["sha256"] for x in data["documents"]}))
        self.assertEqual(61370, sum(x["pages"] for x in data["documents"]))
        before = {(p["project_id"], k): c for p in prior["projects"] for k, c in p["cells"].items()}
        missing = {k for k, v in before.items() if v["status"] not in ("NOT_APPLICABLE", "PRESENT")}
        cells = {(v["project_id"], v["column_id"]): v for v in data["cells"]}
        self.assertEqual(len(data["cells"]), len(cells))
        self.assertEqual(missing, set(cells))
        self.assertEqual(2020, len(cells))
        self.assertTrue(all(c["gate"] and c["decision"] for c in cells.values()))
        self.assertEqual(data["metrics"]["routes"]["transfers"], 0)
        changed = {(p["project_id"], k) for p in board["projects"] for k, c in p["cells"].items()
                   if c != before[(p["project_id"], k)]}
        add, = proof["additions"]
        self.assertEqual(changed, {(add["project_id"], "product")})
        self.assertEqual(changed, {k for k, c in cells.items() if c["added"]})
        evidence = add["entry"]["evidence"]
        self.assertEqual(evidence["sha256"], data["addition"]["sha256"])
        self.assertEqual("PROPOSED_PRODUCT", evidence["metadata"]["role"])
        self.assertFalse(evidence["metadata"]["mcda_eligible"])
        cards = [c for p in board["projects"] for c in p.get("calculation_review", {}).values()]
        self.assertEqual(6, len(cards))
        conflict, = [c for c in cards if not c["overlaps"]]
        self.assertEqual(("55.4", "56.500"), (conflict["reported"], conflict["calculated"]))
        self.assertTrue(all(c["display_only"] and c["inputs"] for c in cards))

    def check_document_readers(self, prior, board, summary, proof):
        from au_ree_v3.census_display_statement_context import single_resource_panel
        path = ROOT / "census_routing_r355.json.gz"
        self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
        data = load(path)
        self.assertEqual((prior["candidate_id"], board["candidate_id"]), (data["base"], data["candidate"]))
        self.assertEqual(summary["engineering"]["delivery"]["ledger"], data["ledger"])
        self.assertEqual(1675, len({d["sha256"] for d in data["documents"]}))
        self.assertEqual(61370, sum(d["pages"] for d in data["documents"]))
        cells = {(x["project_id"], x["column_id"]): x for x in data["cells"]}
        missing = {(p["project_id"], f) for p in prior["projects"] for f, c in p["cells"].items()
                   if c["status"] not in {"PRESENT", "NOT_APPLICABLE"}}
        self.assertEqual(missing, set(cells))
        self.assertEqual(len(missing), len(data["cells"]))
        self.assertEqual(21, sum(x["was"] == "no routed reading" for x in cells.values()))
        self.assertNotIn("no routed reading", {x["gate"] for x in cells.values()})
        self.assertEqual(0, summary["engineering"]["delivery"]["reopened"])
        self.assertEqual(558, len(data["calculations"]))
        self.assertEqual(88, len({r["url_sha"] for r in data["requests"] if r["planned"] and r["sha256"]}))
        captured = {r["sha256"] for r in data["requests"] if r["status"] == "PUBLIC_CAPTURED"}
        projects = data["targets"]["projects"]
        self.assertEqual(67, len(projects))
        window = {i for i, project in projects.items() if project["window"]}
        scoped = Counter(pid for (pid, field), record in cells.items() if record["gate"] == "resource scope")
        self.assertTrue(set(scoped) <= window)
        self.assertEqual((49, 40, {21}), (len(window), len(scoped), set(scoped.values())))
        self.assertEqual(258, sum(pid in window - scoped.keys() and row["gate"] == "access restricted"
                                  for (pid, field), row in cells.items()))
        self.assertEqual(14, len(captured))
        fresh = {d["sha256"] for d in data["documents"] if "registered" in d}
        self.assertEqual(fresh, {h for p in projects.values() for h in p["new_pdf"]})
        self.assertEqual(12, len(fresh))
        self.assertTrue(fresh <= captured)
        self.assertEqual(4, len({h for p in projects.values() for h in p["named"]}))
        reach = {key: sum(bool(p[key]) for p in projects.values()) for key in data["targets"]["reach"]}
        self.assertEqual(summary["all_captures"]["reach"], reach)
        self.assertEqual((3, 1, 0), (reach["named"], reach["same_page"], reach["target_additions"]))
        cue, = data["reviewed_signal_pages"]
        self.assertIn(cue["page"], projects[cue["project_id"]]["same_page"][cue["sha256"]])
        self.assertTrue(any("Nd2O3+Pr6O11" in s.replace(" ", "") for s in cue["matched_lines"]))
        self.assertFalse(cue["same_scope_admission"])
        removed = [v for v in data["trailing"] if not v["preserved"]]
        self.assertEqual(17, len(data["trailing"]))
        self.assertEqual({"20.92", "20.93"}, {r["quote"].split()[1] for r in removed})
        self.assertTrue(all(not r["before_hits"] and "29.93" in r["native_resource"][0] for r in removed))
        recovered = data["restored_leading_rows"]
        def positions(rows):
            return {(v["sha"], v["page"], v["line"]) for v in rows}

        self.assertEqual(51, len(positions(recovered) | positions(data["pilot_withheld"])))
        self.assertFalse(positions(recovered) & positions(data["pilot_withheld"]))
        self.assertEqual(37, len(recovered))
        for row in recovered:
            isolated = not single_resource_panel(row["title"], row["quote"])
            self.assertEqual(isolated, row["held_for_geometry"])
            self.assertTrue(row["exact"] or isolated)
        self.assertEqual(2, sum(r["held_for_geometry"] for r in recovered))
        self.assertEqual(2, len(proof["additions"]))
        self.assertEqual(2, len(data["changes"]))
        for r in proof["additions"]:
            value = r["entry"]
            meta = value["evidence"]["metadata"]
            self.assertFalse(meta["formal"] or meta["mcda_eligible"])
            self.assertEqual("selected", cells[r["project_id"], r["column_id"]]["gate"])
            if r["column_id"] == "development_stage":
                self.assertEqual("NAMED_PROFILE_ONLY", meta["scope_limit"])
                self.assertEqual("STUDY_IN_PROGRESS", meta["role"])
                self.assertIn("is underway", value["evidence"]["quote"])
            else:
                self.assertEqual("REPORTED_GEOLOGY", meta["role"])
                self.assertIn(value["raw_value"], value["evidence"]["quote"])

    def check_disclosures(self, prior, board, summary, proof):
        from copy import deepcopy
        from research.census_recovery.disclosure_targets import targets
        from research.census_recovery.materialize import refresh_reviews

        path = ROOT / "census_targeted_r354.json.gz"
        self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
        audit = load(path)
        parent = {p["project_id"]: p for p in prior["projects"]}
        old = {(i, f): c for i, p in parent.items() for f, c in p["cells"].items()}
        new = {(p["project_id"], f): c for p in board["projects"] for f, c in p["cells"].items()}
        vacant = {k for k, c in old.items() if c["status"] not in {"PRESENT", "NOT_APPLICABLE"}}
        self.assertEqual(2023, len(vacant))
        self.assertEqual(audit["targets"], targets(parent, vacant, load(
            ROOT / "census_reconstruction_r353.json.gz")["calculations"]))
        self.assertEqual([122, 18, 19, 49], [len(audit[k]) for k in
                                             ("priority_a", "priority_b", "dependencies", "priority_c")])
        catalog = json.loads((ROOT.parents[1] / "web/assets/reason_codes_v2.json").read_bytes())["codes"]
        self.assertTrue(all(t["reason"] in catalog for t in audit["priority_c"]))
        self.assertEqual(Counter(t["window_state"] for t in audit["priority_c"]), audit["metrics"]["windows"])
        self.assertEqual(1663, len({d["sha256"] for d in audit["documents"]}))
        self.assertEqual(61034, sum(d["pages"] for d in audit["documents"]))
        self.assertEqual(558, len(audit["calculations"]))
        self.assertEqual({k for k in old if old[k] != new[k]},
                         {(d["project_id"], d["column_id"]) for d in audit["changes"]})
        retired = {k for k in old if old[k]["entries"] and not new[k]["entries"]}
        self.assertEqual(7, len(retired))
        self.assertTrue(all(f == "mre_status" and old[i, f]["entries"][0]["origin"] == "REVIEWED_ORIGINALS"
                            for i, f in retired))
        self.assertEqual(vacant | retired, {(d["project_id"], d["column_id"]) for d in audit["cells"]})
        self.assertEqual(8, len(proof["additions"]))
        self.assertTrue(all(d["alternate"] for d in audit["additions"]))
        self.assertTrue(all(h["verified"] for row in audit["secondary_anchors"] for h in row["secondary"]))
        self.assertEqual(1, summary["net_gain"])
        bad = deepcopy(proof["mre_windows"])
        signal = next(w for w in bad.values() if w["resource_mentions"])
        signal["no_mre_in_reviewed_sources"] = True
        with self.assertRaisesRegex(ValueError, "invalid negative"):
            refresh_reviews(deepcopy(prior), bad)
        panels = []
        for p in board["projects"]:
            w = p.get("mre_window_review", {})
            if p["project_id"] in bad and not w["no_mre_in_reviewed_sources"]:
                self.assertFalse(any(c["status"] == "NO_MRE_IN_REVIEWED_SOURCES" for c in p["cells"].values()))
            for d in p.get("disclosure_details", []):
                meta = d["evidence"]["metadata"]
                self.assertTrue(meta["display_only"] and not meta["formal"] and not meta["mcda_eligible"])
                if meta.get("oxide_rows"):
                    panels.append(meta)
                    self.assertFalse(any(c["entries"] for k, c in p["cells"].items() if k.startswith("el_")))
        self.assertEqual([15], [len(t["oxide_rows"]) for t in panels])
        self.assertEqual(["wt% in MREC", "wt% as % of TREO"], panels[0]["columns"])

    def test_frozen_acquisitions_are_not_all_new_evidence(self):
        before = load(ROOT / "census_reconstruction_r353.json.gz")
        batch = load(ROOT / "census_targeted_r354.json.gz")
        proof = load(ROOT / "census_evidence_r354.json.gz")
        held = {r["sha256"] for r in before["documents"]}
        fresh = {r["sha256"] for r in batch["documents"]} - held
        received = [r for r in batch["requests"] if r["receipt"]]
        new = [r for r in received if r["sha256"] in fresh]
        self.assertEqual(fresh, {r["sha256"] for r in new})
        self.assertEqual((334, 40, 30), (len(batch["requests"]), len(received), len(fresh)))
        self.assertEqual([16, 13], [len({i for r in rows for i in r["projects"]}) for rows in (received, new)])
        self.assertEqual(1, sum(a["entry"]["evidence"]["sha256"] in fresh for a in proof["additions"]))
        self.assertFalse(any(d["statements"] for d in batch["documents"] if d["sha256"] in fresh))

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

    def check_reconstruction(self, prior, board, summary, proof):
        from copy import deepcopy

        path = ROOT / "census_reconstruction_r353.json.gz"
        self.assertEqual(digest(path.read_bytes()), summary["artifacts"][path.name])
        a = load(path)
        self.assertEqual((a["base"], a["candidate"]), (prior["candidate_id"], board["candidate_id"]))
        self.assertEqual((a["inputs"], a["ledger"]), (proof["inputs"], proof["ledger"]))
        self.assertEqual(1633, len({r["sha256"] for r in a["documents"]}))
        self.assertEqual(60016, sum(r["pages"] for r in a["documents"]))
        self.assertEqual(8268, sum(sum(r["positions"].values()) for r in a["documents"]))
        for r in a["documents"]:
            if r["release"] == "COVER":
                self.assertEqual(r["day"], r["cover"]["day"])
                self.assertLessEqual(r["day"], min(board["cutoff"], r["public_by"]))
                self.assertTrue(r["alternate"]["date"] and (r["alternate"]["release"] or r["alternate"]["label"]))
            if r["release"] in ("CONFLICT", "UNRESOLVED", "LEAD_ONLY"):
                self.assertIsNone(r["day"])
        self.assertTrue(all(not row["transfer_allowed"] for row in a["links"]))
        for link in a["links"]:
            self.assertGreater(len({x["sha256"] for x in link["witnesses"]}), 1)
            self.assertEqual({link["signature"]}, {x["signature"] for x in link["witnesses"]})
        def flatten(d):
            return {(p["project_id"], k): v for p in d["projects"] for k, v in p["cells"].items()}
        old, new = flatten(prior), flatten(board)
        self.assertEqual({k for k, c in old.items() if c["status"] not in {"PRESENT", "NOT_APPLICABLE"}},
                         {(r["project_id"], r["column_id"]) for r in a["cells"]})
        self.assertEqual({k for k in old if old[k] != new[k]},
                         {(r["project_id"], r["column_id"]) for r in a["changes"]})
        self.assertEqual(7, len(a["changes"]))
        self.assertEqual(558, len({(r["project_id"], r["column_id"]) for r in a["calculations"]}))
        self.assertEqual(5, len(proof["additions"]))
        self.assertTrue(all(r["alternate"] for r in a["additions"]))
        for r in proof["additions"]:
            meta = r["entry"]["evidence"]["metadata"]
            self.assertTrue(meta["display_only"] and not meta["formal"] and not meta["mcda_eligible"])
        self.assertEqual(["3/15", "5/15"], sorted(t["count"] for t in proof["count_extensions"]))
        for t in a["counts"]:
            self.assertEqual(t["count"], str(len(t["columns"])) + "/15")
            self.assertTrue(all(x["alternate"] for x in t["columns"].values()))
        modified = deepcopy(proof)
        modified["count_extensions"][0]["count"] = "15/15"
        with self.assertRaisesRegex(ValueError, "disclosure count"):
            rebuild(prior, modified)

    def check_capture(self, prior, board, summary, proof):
        from zoneinfo import ZoneInfo
        from au_ree_v3.study_freeze import seal_acquisition

        path = ROOT / "census_intake_r352.json.gz"
        self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
        audit = load(path)
        self.assertEqual(audit["candidate"], board["candidate_id"])
        self.assertEqual(audit["base"], prior["candidate_id"])
        self.assertEqual(audit["ledger"], proof["ledger"])
        self.assertEqual(audit["inputs"], proof["inputs"])
        self.assertEqual(audit["transition"], proof["cutoff_transition"])
        clock = audit["transition"]
        self.assertEqual(clock["intake_sha256"],
                         load(ROOT / "census_context_audit_r351.json.gz")["acquisition"]["intake_sha"])
        rows = audit["captures"]
        self.assertEqual(len(rows), len({r["receipt_sha256"] for r in rows}))
        self.assertEqual(151, len({r["sha256"] for r in rows}))
        self.assertEqual(150, sum(r["new_sha"] for r in rows))
        self.assertEqual(3424, sum(r["pages"] for r in rows if r["new_sha"]))
        self.assertEqual(18, len({i for r in rows for i in r["project_ids"]}))
        self.assertEqual(198, sum(len(r["project_ids"]) for r in rows))
        self.assertEqual(6, sum(bool(r["published"]) for r in rows))
        events, checks = [], []
        for r in rows:
            self.assertTrue(r["qualified_readers"])
            self.assertEqual("ELIGIBLE", r["status"])
            self.assertEqual("CANDIDATE" if r["new_sha"] else "ELIGIBLE", r["previous_status"])
            self.assertLessEqual(r["eligible_by"], board["cutoff"])
            self.assertEqual(bool(r["published"]), bool(r["publisher_record"]))
            events.append(dict(url=r["url"], started_at=r["acquired_at"], completed_at=r["acquired_at"],
                               receipt_sha256=r["receipt_sha256"], source_sha256=r["sha256"]))
            checks.append([r["sha256"], r["receipt_sha256"], r["previous_decision"], r["decision_id"]])
        frozen = seal_acquisition(events, timezone=ZoneInfo("Asia/Taipei"), sealed_at=clock["sealed_at"])
        self.assertEqual(clock["freeze_sha256"], digest(as_json(frozen)))
        self.assertEqual(clock["assessment_sha256"], digest(as_json(checks)))
        self.assertEqual({k: v for k, v in frozen.items() if k != "requests"},
                         {k: clock[k] for k in frozen if k != "requests"})
        self.assertEqual(("2026-12-13", "2026-12-14"), (prior["cutoff"], board["cutoff"]))
        self.assertEqual([p["cells"] for p in prior["projects"]], [p["cells"] for p in board["projects"]])
        self.assertEqual(49, len(proof["mre_windows"]))
        self.assertEqual(6, len(audit["revision_review"]))
        self.assertEqual({"REVIEW_ONLY"}, {r["purpose"] for r in audit["revision_review"]})
        missing = {(p["project_id"], f) for p in prior["projects"] for f, c in p["cells"].items()
                   if c["status"] not in ("PRESENT", "NOT_APPLICABLE")}
        self.assertEqual(len(missing), len(audit["cells"]))
        self.assertEqual(missing, {(r["project_id"], r["column_id"]) for r in audit["cells"]})
        self.assertEqual(Counter(r["category"] for r in audit["cells"]), proof["remaining"])

    def test_transition_needs_bound_forward_taipei_clock(self):
        from research.census_recovery.materialize import study_day

        proof = load(ROOT / "census_evidence_r352.json.gz")
        clock = proof["cutoff_transition"]
        parent = dict(candidate_id=clock["parent_candidate"], cutoff="2026-12-13")
        self.assertEqual("2026-12-14", study_day(parent, proof))
        with self.assertRaises(ValueError):
            study_day(parent, dict(cutoff="2026-12-14"))
        for invalid in (dict(parent_candidate="wrong"), dict(timezone="UTC"), dict(admitted=0),
                        dict(parent_cutoff="2026-12-12"), dict(freeze_sha256=""),
                        dict(last_request_completed_at="2026-12-13T15:59:59+00:00"),
                        dict(last_request_completed_at="2026-12-13T18:00:00"),
                        dict(sealed_at="2026-12-13T16:00:00+00:00")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                study_day(parent, dict(proof, cutoff_transition={**clock, **invalid}))

    def check_context(self, prior, board, summary, proof):
        profile = json.loads((ROOT.parents[1] / "config/research_profiles/census_reported_context_v1.json").read_bytes())
        path = ROOT / "census_context_audit_r351.json.gz"
        self.assertEqual(digest(path.read_bytes()), summary["artifacts"][path.name])
        audit = load(path)
        self.assertEqual((prior["candidate_id"], board["candidate_id"]), (audit["base"], audit["candidate"]))
        empty = {(p["project_id"], f) for p in prior["projects"] for f, c in p["cells"].items()
                 if c["status"] not in {"PRESENT", "NOT_APPLICABLE"}}
        keys = {(c["project_id"], c["column_id"]) for c in audit["cells"]}
        self.assertEqual((len(audit["cells"]), keys), (2054, empty))
        self.assertEqual({i for i, f in keys if f == "mre_scope"}, set(proof["mre_windows"]))
        self.assertEqual(len(proof["mre_windows"]), 49)
        self.assertTrue(all(w["cutoff"] == board["cutoff"] for w in proof["mre_windows"].values()))
        self.assertEqual(len(audit["classes"]), 16)
        self.assertEqual(9, len({c["project_id"] for c in audit["classes"]}))
        self.assertEqual(len(proof["additions"]), 26)
        self.assertEqual(len(audit["audit"]), 26)
        roles = Counter()
        for addition in proof["additions"]:
            pid, field, item = addition["project_id"], addition["column_id"], addition["entry"]
            reference = item["evidence"]
            meta = reference["metadata"]
            roles[meta["role"]] += 1
            self.assertIn(meta["role"], profile["roles"][field])
            self.assertTrue(meta["display_only"])
            self.assertFalse(meta["mcda_eligible"])
            self.assertEqual(pid, meta["subject_project"])
            self.assertNotIn("VERIFIED", item["badges"])
            if field == "coordinates":
                self.assertEqual(item["coordinates"], audit["audit"][pid]["coordinates"])
                self.assertEqual(set(meta["tenements"]), set(meta["issuer_scope"]))
                self.assertEqual(set(meta["tenements"]), {r["licence"] for r in meta["polygons"]})
                self.assertLess(meta["historical_interval"][0], meta["historical_interval"][1])
                for native in meta["polygons"]:
                    edition = meta["editions"][native["sha256"]]
                    prior_hash = edition["edition_witness"]["reference_sha256"]
                    self.assertNotEqual(prior_hash, native["sha256"])
                    self.assertEqual("Dead", native["attributes"]["tenstatus"])
                    self.assertNotIn("holderaddress", native["attributes"])
                    self.assertEqual("ELIGIBLE", edition["temporal_decision"]["status"])
                    self.assertLessEqual(edition["edition_witness"]["public_on"], board["cutoff"])
            else:
                self.assertIn(item["raw_value"], reference["quote"])
                self.assertEqual(meta["temporal_decision"]["source_sha256"], reference["sha256"])
        self.assertEqual(roles, {"HISTORICAL_TENEMENT_CENTROID": 10, "EXPLORATION_MODEL": 9, "REPORTED_GEOLOGY": 7})
        bad = {**proof, "mre_windows": {}}
        with self.assertRaisesRegex(ValueError, "fingerprint differs"):
            rebuild(prior, bad)

    def test_quoted_context_requires_local_statement_and_preserves_modality(self):
        import re
        from research.census_recovery.reported_context import context

        project = re.compile(r"\bGreen Vale\b")
        for phrase in (
            "Green Vale Project contains no carbonatite.",
            "Similar to a nearby carbonatite, Green Vale Project is under evaluation.",
            "Green Vale Project is almost identical to global carbonatite deposits.",
            "The pegmatites differ from typical mineralisation at the Other Project.",
            "Exploration at Green Vale Project is different from the carbonatite occurrence.",
            "A mineral sands company acquired the Green Vale Project.",
            "Green Vale Project. " + "word " * 40 + "carbonatite deposit.",
        ):
            self.assertIsNone(context("deposit_type", phrase, project), phrase)
        self.assertEqual("EXPLORATION_MODEL", context("deposit_type", "Potential carbonatite target at Green Vale.", project)[0])
        self.assertEqual("REPORTED_GEOLOGY", context("deposit_type", "Green Vale Project is a mineral sands deposit.", project)[0])
        self.assertEqual("PROPOSED_PRODUCT", context("product", "Green Vale will produce mixed rare earth carbonate.", project)[0])
        self.assertIsNone(context("product", "Green Vale sells equipment for rare earth concentrate.", project))
        self.assertEqual("STUDY_IN_PROGRESS", context("development_stage", "A PFS is underway at Green Vale.", project)[0])
        self.assertIsNone(context("development_stage", "Green Vale completed a PFS.", project))
        self.assertIsNone(context("latest_study", "Green Vale plans a DFS.", project))

    def check_oxides(self, prior, board, summary, proof):
        from au_ree_v3.census_display_statement_context import oxide_disclosure_counts

        path = ROOT / "census_oxide_review_r350.json.gz"
        self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
        review = load(path)
        self.assertEqual((review["base"], review["candidate"]), (prior["candidate_id"], board["candidate_id"]))
        cohort = load(ROOT / "census_targets_r349.json.gz")
        expected = {(r["project_id"], r["column_id"]) for r in cohort["cells"]
                    if r["column_id"].startswith("el_") and
                    r["reason"].startswith(("同版有化學式", "單項氧化物線索僅見於其他版本"))}
        rows = review["cells"]
        self.assertEqual(expected, {(r["project_id"], r["column_id"]) for r in rows})
        self.assertEqual(len(expected), len(rows))
        self.assertEqual(Counter(r["group"] for r in rows), {"same": 31, "cross": 116})
        pages = {(r["source"], r["page"]) for r in review["pages"]}
        for r in rows:
            self.assertTrue(r["signals"])
            self.assertEqual(r["group"] == "same", any(s["sha256"] == r["selected"]["sha256"] for s in r["signals"]))
            self.assertTrue(all((s["sha256"], s["page"]) in pages for s in r["signals"]))
            for shadow in r["unitless"]:
                self.assertIsNone(shadow["unit"])
                self.assertEqual(shadow["header"]["text"].lower(), r["column_id"][3:])
        diffs = [(x["project_id"], k) for x, y in zip(prior["projects"], board["projects"])
                 for k, v in x["cells"].items() if y["cells"][k] != v]
        addition, = proof["additions"]
        self.assertEqual(diffs, [(addition["project_id"], "el_pr6o11")])
        target, = [r for r in rows if r["outcome"] == "HISTORICAL_DISPLAY"]
        self.assertEqual(diffs[0], (target["project_id"], target["column_id"]))
        value = addition["entry"]
        self.assertEqual(("870", "ppm", "2017-07"), (value["raw_value"], value["unit"], value["statement_date"]))
        self.assertNotIn("VERIFIED", value["badges"])
        self.assertEqual(list(oxide_disclosure_counts({"el_pr6o11": [value]})), [])
        self.assertEqual({pg for _, pg, _ in review["physical_panels"]}, {8, 13})
        self.assertEqual(target["display_evidence"], value["evidence"])
        self.assertNotEqual(target["selected"]["sha256"], value["evidence"]["sha256"])
        meta = value["evidence"]["metadata"]
        self.assertFalse(meta["mcda_eligible"])
        self.assertEqual("1000", meta["cross_check"]["total_minus_classes_tonnes"])

    def test_two_panels_only_bind_matching_components(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from research.census_recovery import oxide_distribution

        with patch.dict(sys.modules, {"oxide_distribution": oxide_distribution}):
            from research.census_recovery import oxide_historical as reader

        def line(*items):
            return "".join(f"{t:<18}" for t in items).rstrip()

        header = line("Category", "Tonnes", "Dy2O3+Tb4O7", "TREO", "Dy2O3", "Tb4O7")
        units = line("", "", "%", "%", "ppm", "ppm")
        table = [header, units] + [
            line(cat, "3,000,000" if cat == "TOTAL" else "1,000,000", "0.05", "1.20", "320", "180")
            for cat in ("Measured", "Indicated", "Inferred", "TOTAL")
        ]
        title = "Green Range Project"
        caption = "Table 2: Green Range Rare Earths Resources at a 0.3%Dy2O3+Tb4O7 cut-off, May 2019"
        jorc = "Green Range Mineral Resource was first reported May 2019 in accordance with the 2012 JORC Code"
        printed = [title, *table, caption, jorc]
        panel = reader.paired_panel(printed, 5)
        scope = reader.paired_scope(printed, 5, SimpleNamespace(name=title), panel["labels"])
        self.assertEqual(scope["month"], "2019-05")
        self.assertIsNone(reader.paired_scope(printed, 5, SimpleNamespace(name="Other Project"), panel["labels"]))
        overview = "\n".join(["JORC Resources at the Green Range Project, following diluted resources:", *table])
        self.assertTrue(reader.corroborate(panel, scope, overview, 2))
        for old, new in (("320", "321"), ("ppm", "ppb"), ("Green Range", "Other"),
                         ("Measured", "Proved"), ("Dy2O3+Tb4O7", "Tb4O7+Dy2O3")):
            with self.subTest(change=new):
                self.assertIsNone(reader.corroborate(panel, scope, overview.replace(old, new), 2))
        report = "contained Dy2O3+Tb4O7 has increased to 1,500 tonnes"
        self.assertTrue(reader.paired_check(panel["rows"], panel["labels"][2], report, 3))
        self.assertIsNone(reader.paired_check(panel["rows"], panel["labels"][2], report.replace("500", "900"), 3))
        self.assertIsNone(reader.paired_check(panel["rows"], "TREO", report, 3))

    def check_targets(self, prior, board, summary):
        path = ROOT / "census_targets_r349.json.gz"
        self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
        audit = load(path)
        self.assertEqual(prior["candidate_id"], audit["base"])
        self.assertEqual(board["candidate_id"], audit["candidate"])
        self.assertEqual(prior["projects"], board["projects"])
        self.assertEqual(summary["engineering"]["delivery"]["ledger"], audit["ledger"])
        cells = audit["cells"]
        self.assertEqual(488, len(cells))
        self.assertEqual(488, len({(r["project_id"], r["column_id"]) for r in cells}))
        self.assertEqual(Counter(cue=445, operand=18, scope=49),
                         Counter(label for r in cells for label in r["targets"]))
        self.assertEqual({r["project_id"] for r in cells if "scope" in r["targets"]},
                         {p["project_id"] for p in prior["projects"]
                          if not p["cells"]["mre_scope"]["entries"]
                          and p["cells"]["mre_scope"]["status"] != "NOT_APPLICABLE"})
        self.assertTrue(all(r["outcome"] == "BLOCKED" and r["reason"] for r in cells))
        operands = [r for r in cells if "operand" in r["targets"]]
        self.assertTrue(all(r["existing_operand"]["page"] > 0 and len(r["missing"]) == 1
                            for r in operands))
        self.assertEqual(Counter(inf_treo_grade=8, mi_treo_grade=8, el_tb4o7=2),
                         Counter(r["missing"][0] for r in operands))
        rechecked = [p for p in audit["projects"] if "second_read" in p]
        self.assertEqual(49, len(rechecked))
        self.assertTrue(all(bool(p["statement_pages"]) == bool(p["second_read"]["cooccurrence"])
                            for p in rechecked))
        self.assertEqual({r["project_id"] for r in cells},
                         {i for r in audit["acquisition"] for i in r["project_ids"]})
        captures = {r["sha256"] for r in audit["acquisition"] if r["receipt"]}
        self.assertTrue(set(audit["new_pdf_pages"]) <= captures)
        self.assertEqual(208, len(audit["new_pdf_pages"]))
        self.assertEqual(5464, sum(audit["new_pdf_pages"].values()))

    def check_maintenance(self, before, after, proof):
        changed = {}
        for a, b in zip(before["projects"], after["projects"], strict=True):
            self.assertEqual(a["project_id"], b["project_id"])
            for field, cell in a["cells"].items():
                new = b["cells"][field]
                if new != cell:
                    self.assertNotIn(cell["status"], {"PRESENT", "NOT_APPLICABLE"})
                    self.assertEqual("PRESENT", new["status"])
                    changed[field] = new["entries"][0]
        self.assertEqual(len(proof["changes"]), 2)
        self.assertEqual(set(changed), {"tenements", "deposit_type"})
        self.assertEqual("Burtons Prospect", changed["deposit_type"]["scope"])
        self.assertEqual("黏土賦存型（離子吸附未確認）", changed["deposit_type"]["value"])
        item = changed["tenements"]
        meta = item["evidence"]["metadata"]
        self.assertEqual("2026-06-30", meta["schedule_date"])
        self.assertEqual("2026-09-24", meta["issuer_index"]["day"])
        self.assertEqual(len(meta["originals"]), 10)
        self.assertEqual(sorted(meta["originals"]), item["value"].split(" · "))
        self.assertTrue(all(rows and all(code in w["quote"] for w in rows)
                            for code, rows in meta["originals"].items()))

    def test_reject_spliced_and_modified_deltas(self):
        base = load(ROOT / "census_candidate_r344.json.gz")
        with self.assertRaisesRegex(ValueError, "wrong predecessor"):
            rebuild(base, load(ROOT / "census_evidence_r347.json.gz"))
        proof = load(ROOT / "census_evidence_r345.json.gz")
        proof["additions"][0]["entry"]["value"] = "unwitnessed"
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            rebuild(base, proof)


class PublisherEvidenceTests(unittest.TestCase):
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

    def test_tenement_rows_require_project_status_and_geometry(self):
        import re
        from au_ree_v3.census_field_binding import named_schedule_rows

        alias = re.compile("Green Range")
        for heading, row in [
            ("Project          Tenement    Status", "Green Range      EL1234      Active"),
            ("Tenement    Project          Status", "EL1234      Green Range      Active"),
        ]:
            with self.subTest(heading=heading):
                lines = [heading, row, row.replace("Green Range", "Other Range").replace("1234", "4567")]
                self.assertEqual(named_schedule_rows(lines, 4, alias, []), [(2, "EL1234", 1)])
                self.assertFalse(named_schedule_rows(lines, 4, alias, [alias]))
                self.assertFalse(named_schedule_rows([heading, row.replace("Active", "Surrendered")], 4, alias, []))
                self.assertFalse(named_schedule_rows([heading, row.replace("Active", "Inactive")], 4, alias, []))
                self.assertFalse(named_schedule_rows([heading, " " * 36 + row], 4, alias, []))
        self.assertFalse(named_schedule_rows(
            ["Project          Tenement    Status", "Green Range      EL1234      Active",
             "                 EL1235      Active"], 1, alias, []))

    def test_prospect_keeps_scope_requires_both_assertions(self):
        from types import SimpleNamespace
        from au_ree_v3.census_field_binding import confirmed_prospect_host

        project = SimpleNamespace(developer="Example Metals", listing_code="EXM",
                                  name="Example Green Range REE–Kaolin Project")
        cover = "Example Metals (ASX: EXM) Prospect Holes East 15 Total 15 Table 2. Green Range Kaolin-REE Prospect summary"
        text = ("Example has identified rare earth element mineralisation in the clay-rich weathering profile "
                "at the East Prospect on the Green Range. Example completed 15 holes at the East Prospect "
                "to test the extent of clay hosted REE mineralisation.")
        hit, = confirmed_prospect_host(project, cover, text)
        self.assertEqual(hit[1:3], ("East Prospect", {"value": "黏土賦存型（離子吸附未確認）", "code": "iac"}))
        for original, change in [("EXM", "ABC"), ("East", "West"), ("Kaolin", "Carbonate")]:
            self.assertFalse(list(confirmed_prospect_host(project, cover.replace(original, change), text)))
        for original, change in [("15 holes at the East", "15 holes at the West"),
                                 ("has identified", "may have identified"), ("to test", "adjacent to")]:
            self.assertFalse(list(confirmed_prospect_host(project, cover, text.replace(original, change))))

    def test_publisher_index_requires_exact_date_url_edition_and_issuer(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from research.census_recovery.public_intake import publication_links, save, ContentStore, verify_snapshot

        pid, domain = "project", "https://issuer.example/"
        url, cutoff = domain + "report.pdf", "2026-12-13"
        projects = {pid: {"cells": {"issuer_website": {"entries": [{"value": domain}]}}}}
        with TemporaryDirectory() as root:
            store = ContentStore(Path(root) / "cas")
            body = store.put(b"index")
            page = dict(role="issuer", status="FETCHED", final=domain, projects=[pid], sha256=body,
                        mime="text/html", at="2026-12-13T10:00:00+08:00")
            record = dict(role="pdf", parents=[body], receipt="receipt", sha256="document", projects=[pid])
            save(Path(root), "routes", {url: record, domain: page})
            receipt = {"files": {"routes.json": digest((Path(root) / "routes.json").read_bytes())}}
            verify_snapshot(Path(root), receipt)
            def lookup(*instants):
                links = [(url, "pdf", "Annual Report", d) for d in instants]
                with patch("au_ree_v3.census_discovery.child_links", return_value=links):
                    return publication_links(Path(root), store, projects, cutoff)
            instant = "2026-09-23T16:30:00+00:00"
            self.assertEqual(lookup(instant)["document", "receipt", url, pid]["day"], "2026-09-24")
            self.assertFalse(lookup("2026-09-23"))
            self.assertFalse(lookup("2026-12-13T11:00:00+08:00"))
            self.assertFalse(lookup(instant, "2026-09-25T08:00:00+08:00"))
            page["final"] = "https://other.example/"
            save(Path(root), "routes", {url: record, domain: page})
            self.assertFalse(lookup(instant))
            with self.assertRaises(ValueError):
                verify_snapshot(Path(root), receipt)

    def test_catalogue_refresh_archives_old_bytes_and_resumes_per_day(self):
        import sys
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch
        from research.census_recovery import public_intake as intake

        fetched = []
        def records(plans, *args, **kwargs):
            for row in plans:
                fetched.append(row["url"])
                body = json.dumps({"data": {"symbol": "EXM", "items": []}, "version": len(fetched)}).encode()
                yield SimpleNamespace(status="FETCHED", payload=body, http_status=200,
                                      at=row["window"] + "T01:00:00+00:00", final_url=row["url"],
                                      response_mime="application/json")

        module = SimpleNamespace(registry={"p": SimpleNamespace(listing_code="EXM")})
        with TemporaryDirectory() as root, patch.dict(sys.modules, {"inputs": module}), \
                patch.object(intake, "public_responses", records):
            path = Path(root)
            def update(day):
                return intake.update_catalogue(path, {"cutoff": day}, {"p": {}}, [], [])
            old = update("2026-12-12")
            self.assertEqual(len(fetched), 2)
            self.assertEqual(old, update("2026-12-12"))
            self.assertEqual(len(fetched), 2)
            new = update("2026-12-13")
            self.assertEqual(len(fetched), 4)
            store = intake.ContentStore(path / "cas")
            history = intake.read(path / "intake/index_windows.json")
            for url, entry in old.items():
                self.assertNotEqual(new[url]["sha256"], entry["sha256"])
                self.assertEqual(entry, json.loads(store.read(history[url][0])))
                self.assertEqual(digest(store.read(entry["sha256"])), entry["sha256"])


class EvidenceReconstructionTest(unittest.TestCase):
    def test_date_formats_require_a_unique_literal_notice(self):
        from research.census_recovery.evidence_links import printed_notice
        for token in ("2 Mar 2026", "March 2nd, 2026", "2026-03-02"):
            self.assertEqual("2026-03-02", printed_notice("ASX Release\n" + token)["day"])
        for text in ("As at 2026-03-02", "ASX release\n2026-02-29",
                     "ASX release\n2026-03-02\nMarch 3, 2026", "ASX release\n3/2/2026"):
            self.assertIsNone(printed_notice(text))

    def test_restore_complete_rows_without_rescanning_or_duplicate_measurements(self):
        from types import SimpleNamespace
        from au_ree_v3.documents import PDFDocument
        from au_ree_v3.native_table_discovery import discover_page_rows
        from research.census_recovery.evidence_links import native_rows, projected_rows, grids
        text = ("Table 3: Example Mineral Resource\nClass       Tonnage      TREO\n"
                "              Mt          ppm\nMeasured      11          410\nTotal         11          410")
        document = PDFDocument("d" * 64, (text,), "synthetic")
        expected = discover_page_rows(document, page=1, include_classified=True)
        self.assertTrue(expected)
        record = dict(rows=list(native_rows(document)), grids=list(grids([text])))
        view = SimpleNamespace(reconstruction={"d": json.loads(json.dumps(record)), "blank": dict(rows=[])},
                               pages=lambda h: (text,))
        self.assertEqual(expected, projected_rows(view, "d"))
        self.assertEqual((), projected_rows(view, "blank"))
        self.assertIsNone(projected_rows(view, "other"))

    def test_previous_page_requires_a_matching_printed_grid_and_typed_header(self):
        from research.census_recovery.evidence_links import grids, supplementary_rows
        first = ("Table 3: Example Mineral Resource\nClass       Tonnage      TREO\n"
                 "              Mt          ppm\nMeasured      11          410")
        next_page = "Table 3 continued\nClass       Tonnage      TREO\nInferred      12          510"

        def read(a, b):
            panels = list(grids([a, b]))
            return [r for r in supplementary_rows([a, b], panels, []) if r.physical_page == 2]

        row, = read(first, next_page)
        self.assertEqual([("12", "Mt"), ("510", "ppm")], [(c.value.text, c.unit) for c in row.cells])
        self.assertTrue(all(c.unit_label.physical_page == 1 and c.value.physical_page == 2 for c in row.cells))
        for a, b in ((first.replace("Mineral Resource", "Ore Reserve"), next_page),
                     (first.replace("410", "41"), next_page), (first, next_page.replace("3", "4")),
                     (first, next_page.replace("Tonnage      TREO", "TREO      Tonnage")),
                     (first, next_page.replace("continued", "continued reserves"))):
            self.assertEqual([], read(a, b))

    def test_reader_fallback_is_per_lane_and_generic_titles_do_not_mark_all_oxides(self):
        from types import SimpleNamespace
        from research.census_recovery.evidence_links import dispatch, field_pages, distinct_reason
        index = {"a": {"roles": {"statement": [7]}}, "b": {"roles": {}}}
        rec = {"rows": [{"page": 8, "cells": [{"species": "Nd2O3"}]}]}
        opts = {"table": {"mre_scope", "el_nd2o3", "el_ceo2"}, "plans": {"planned_start"}}
        signals = field_pages(rec, opts["table"], index["a"])
        self.assertEqual(signals, {"mre_scope": [7, 8], "el_nd2o3": [8], "el_ceo2": []})
        requests = dispatch(dict.fromkeys(index), opts, index, "p", SimpleNamespace(reconstruction={"b": rec}),
                            lambda lane, idx, pid: False)
        self.assertEqual([(h, k) for h, ed, k, cols in requests], [("a", "plans"), ("b", "plans"), ("b", "table")])
        self.assertEqual("缺少文件。缺品位。", distinct_reason("缺少文件。" * 8 + "缺品位。"))

    def test_section_requires_one_named_profile_and_keeps_separate_rates(self):
        from research.census_recovery.evidence_links import study_sections
        import re
        text = "Example Project REE investment summary. DFS is underway. We will produce 20 tpa of MREC."
        rows = [dict(page=3, quote=q, named_on_page=["p"], study=s, annual=r, quantity=r, material=r)
                for q, s, r in (("DFS is underway.", "DFS", None), ("We will produce 20 tpa of MREC.", None, "tpa"))]

        def read(body, records):
            return list(study_sections("p", body, 3, records, re.compile("Example")))

        group, = read(text, rows)
        self.assertEqual(group["rates"], [rows[1]])
        self.assertFalse(group["transfer_allowed"])
        self.assertFalse(read(text, [dict(r, named_on_page=["p", "x"]) for r in rows]))
        self.assertFalse(read(text.replace("summary", "summary near other projects"), rows))
        self.assertFalse(read(text.replace("REE", "gold"), rows))

    def test_interleaved_tables_are_held_out_of_selection(self):
        from au_ree_v3.census_display_statement_context import single_resource_panel

        heading = "Table 3: Mineral resources"
        self.assertTrue(single_resource_panel(heading, "TOTAL 12.3  0.5  61500"))
        for title, row in ((heading, "TOTAL 5.46 1.35 0.36 TOTAL 2.42 0.57 0.30 13,802"),
                           (heading, "Total 2.2 1.1  Table 9: other deposit"),
                           (heading + " Table 10: resources", "TOTAL 3.19 0.52")):
            self.assertFalse(single_resource_panel(title, row))

    def test_portfolio_card_requires_project_state_and_company_together(self):
        from types import SimpleNamespace
        from research.census_recovery.evidence_links import profile_heading
        project = SimpleNamespace(name="Example", state="維多利亞州", developer="Critical Assets Pty Ltd")
        header = "Example VIC Critical Assets Ltd Private"
        self.assertTrue(profile_heading(project, dict(quote=header)))
        for wrong in ("Other VIC Critical Assets Ltd", "Example WA Critical Assets Ltd",
                      "Example VIC Critical Exploration Ltd", "Example VIC Critical Assets Europe Ltd",
                      "An issuer also mentioned " + header):
            self.assertFalse(profile_heading(project, dict(quote=wrong)))

    def test_corroboration_only_attaches_unique_locators(self):
        from research.census_recovery.evidence_links import connect, corroboration
        row = dict(signature="same", page=2, line=4, named_on_page=["p"])
        records = {"a": dict(statements=[row]), "b": dict(statements=[dict(row, page=5)])}
        self.assertEqual(corroboration(connect(records))["p", "a"][0]["other"], ["b", 5, 4])
        records["b"]["statements"][0].update(named_on_page=["p", "other"])
        self.assertFalse(corroboration(connect(records)))

    def test_notice_needs_an_unambiguous_release(self):
        from research.census_recovery.evidence_links import printed_notice

        self.assertEqual(printed_notice("ASX Announcement\n2 March 2026")["day"], "2026-03-02")
        for source in ("Quarter ended 2 March 2026", "See ASX release 2 March 2026",
                       "1 March 2026\nASX release\n2 March 2026", "ASX announcement 31 February 2026",
                       "ASX announcement 20 March 2025 or 2 March 2026"):
            with self.subTest(source=source):
                self.assertIsNone(printed_notice(source))

    def test_unit_continuation_only_for_same_adjacent_table_and_order(self):
        from research.census_recovery.evidence_links import grids

        first = "Table 3 Mineral Resource\n            Tonnage      TREO\n              Mt          ppm"
        second = "Table 3 continued\n            Tonnage      TREO\nInferred      12          510"
        row, = grids([first, second])
        self.assertEqual(1, row["inherited"]["page"])
        self.assertEqual(["Mt", "ppm"], [u[0] for u in row["units"]])
        wrong = second.replace("Tonnage      TREO", "TREO         Tonnage")
        for pages in ([first, "", second], [first, wrong], [first, second.replace("3", "4")],
                      [first, second.replace("continued", "reserves")], [first, second.replace("Inferred", "              kt           %\nInferred")],
                      [first + "\n" + first, second]):
            self.assertFalse(any(g["inherited"] for g in grids(pages)))

    def test_identical_tables_are_not_transfers(self):
        from research.census_recovery.evidence_links import connect

        a = dict(signature="same", named_on_page=["a"])
        b = dict(signature="same", named_on_page=["b"])
        self.assertEqual([], list(connect(dict(x=dict(statements=[a, a])))))
        self.assertEqual([], list(connect(dict(x=dict(statements=[a]), y=dict(statements=[dict(b, signature="new")])))))
        hit, = connect(dict(x=dict(statements=[a]), y=dict(statements=[b])))
        self.assertEqual([], hit["common_names"])
        self.assertFalse(hit["transfer_allowed"])

    def test_calculation_comparison_preserves_basis_and_direct_value(self):
        from research.census_recovery.evidence_links import compare_value

        a = dict(statement_id="s", unit="kt", value="3.0", evidence=dict(sha256="x"))
        self.assertEqual("MATCH", compare_value(a, [dict(a, value="3")])["result"])
        self.assertEqual("DIFFERENT_KEEP_REPORTED", compare_value(a, [dict(a, value="3.1")])["result"])
        for k, new in (("unit", "ppm"), ("statement_id", "t"), ("scope", "adjacent")):
            self.assertEqual("OTHER_STATEMENT_OR_BASIS", compare_value(a, [{**a, k: new}])["result"])

    def test_calculated_cerium_is_not_direct_disclosure(self):
        from research.census_recovery.materialize import direct_oxides

        direct = dict(origin="AS_REPORTED_RESOURCE", evidence={}, badges=[])
        rows = [direct, dict(direct, origin="DISPLAY_DERIVATION"), dict(direct, badges=["CALCULATED"]),
                dict(direct, material="INDICATIVE_MIX"),
                dict(direct, evidence={"metadata": {"disclosure_count_eligible": False}})]
        self.assertEqual({"el_ceo2": [direct]}, direct_oxides({"el_ceo2": rows, "ndpr": rows}))

    def test_exploration_model_stays_qualified(self):
        from research.census_recovery.reported_context import context
        import re

        alias = re.compile("Lakeside")
        caption = "Conceptual model – Clay Hosted REE at Lakeside Project"
        self.assertEqual("EXPLORATION_MODEL", context("deposit_type", caption, alias)[0])
        self.assertIsNone(context("deposit_type", caption + " was rejected", alias))
        self.assertIsNone(context("deposit_type", "No clay mineralisation at Lakeside Project", alias))
        self.assertIsNone(context("development_stage", "Lakeside Project has completed a DFS", alias))
