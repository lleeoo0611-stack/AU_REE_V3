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
        for tag in ("r345", "r346", "r347", "r348", "r349"):
            with self.subTest(tag=tag):
                path = ROOT / f"census_evidence_{tag}.json.gz"
                summary = json.loads((ROOT / f"round_summary_{tag}.json").read_bytes())
                self.assertEqual(summary["artifacts"][path.name], digest(path.read_bytes()))
                proof = load(path)
                prior = board
                board = rebuild(board, proof)
                if tag == "r348":
                    self.check_maintenance(prior, board, proof)
                if tag == "r349":
                    self.check_targets(prior, board, summary)
                self.assertEqual(summary["candidate_id"], board["candidate_id"])
                self.assertEqual(original, Counter(verified(board)))
                self.assertEqual(93, len(board["projects"]))
                self.assertTrue(all(len(p["cells"]) == 45 for p in board["projects"]))
        cells = Counter(c["status"] for p in board["projects"] for c in p["cells"].values())
        self.assertEqual((1969, 161), (cells["PRESENT"], cells["NOT_APPLICABLE"]))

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
