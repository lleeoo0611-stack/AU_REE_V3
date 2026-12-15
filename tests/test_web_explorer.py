"""Store to browser contract, with no archive fixtures or external services."""

from hashlib import sha256
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from xml.etree import ElementTree
from zipfile import ZipFile

from au_ree_v3 import explorer, spatial
from au_ree_v3.research_graph import anchor, document, fact, node
from au_ree_v3.store import Store


class ResearchBrowserTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.path = self.root / "main.sqlite"
        with Store(self.path) as store, store.transaction():
            db = store.connection
            node(db, "P", "Project", "Example")
            version = document(db, "b" * 64, pages=3, url="https://private.invalid", cas_path="/private")
            self.pin = anchor(db, version, page=2, locator="table 1", quote="private text",
                              metadata={"receipt": "private blob"})
            fact(db, "P", "free-text", "=3+2", anchor_id=self.pin, metadata={"internal": "private note"})

    def test_regenerate_read_only_catalog_and_spreadsheet(self):
        with Store(self.path) as store:
            first = explorer.build_site(store.connection, self.root / "one")
            with self.assertRaises(FileExistsError):
                explorer.build_site(store.connection, self.root / "one")
        with Store(self.path) as store:
            self.assertEqual(first, explorer.build_site(store.connection, self.root / "two"))
            self.assertFalse(store.connection.in_transaction)
        files = first["files"]
        self.assertFalse(any("census" in name or name.endswith(".sqlite") for name in files))
        folder = self.root / "one" / "data" / first["snapshot_sha256"]
        data = (folder / "research.json").read_bytes()
        self.assertEqual(sha256(data).hexdigest(), first["snapshot_sha256"])
        self.assertNotIn(b"private", data)
        f, = loads(data)["facts"]
        self.assertEqual((f["status"], f["value"], f["sha256"], f["page"]), ("candidate", "=3+2", "b"*64, 2))
        with ZipFile(folder / "observations.xlsx") as book:
            for filename in book.namelist():
                ElementTree.fromstring(book.read(filename))
            sheet = book.read("xl/worksheets/sheet1.xml")
            self.assertIn(b">=3+2<", sheet)
            self.assertNotIn(b"<f>", sheet)
            self.assertNotIn(b"private", sheet)

    def test_coordinate_roles_do_not_change_qualification(self):
        with Store(self.path) as store, store.transaction():
            db = store.connection
            roles = ["OFFICIAL_MINE_POINT", "OFFICIAL_DEPOSIT_POINT", "DRILLHOLE", "REPRESENTATIVE_POINT_TENEMENT"]
            for role in roles:
                fact(db, "P", "coordinates", "-32, 125", anchor_id=self.pin,
                     metadata=dict(coordinates=["-32", "125"], datum="WGS84", geometry_role=role))
            fact(db, "P", "coordinates", "-30, 119", anchor_id=self.pin,
                 metadata=dict(latitude="-30", longitude="119", geometry_role="UNKNOWN"))
            for lat in ("not read", "NaN", "91", None):
                fact(db, "P", "coordinates", "unresolved", anchor_id=self.pin,
                     metadata=dict(latitude=lat, longitude="120"))
            self.assertEqual(spatial.rebuild_spatial(db)["excluded"], 4)
        with Store(self.path) as store:
            data = explorer.snapshot(store.connection)
            self.assertEqual({pt["role"] for pt in data["points"]}, {*roles, "UNKNOWN"})
            self.assertEqual(spatial.rebuild_spatial(store.connection)["missing_crs"], 1)
            self.assertEqual({f["status"] for f in data["facts"]}, {"candidate"})
            self.assertFalse(data["matrix"])

    def test_partial_snapshot_is_not_published(self):
        with Store(self.path) as store:
            out = self.root / "missing"
            with self.assertRaises(ValueError):
                explorer.build_site(store.connection, out, frontend=self.root)
            self.assertFalse(out.exists())

    def test_coverage_worksheet_keeps_members_independent_of_cell_limits(self):
        from io import BytesIO
        members = [str(i).zfill(64) for i in range(600)]
        metric = dict(code="observation", denominator=610, numerator=600, members=members)
        table = dict(metrics=[metric], indicators=[], tasks={}, projects=[], paths=[])
        with ZipFile(BytesIO(explorer.workbook([], coverage=table))) as book:
            self.assertIn(b"Members", book.read("xl/workbook.xml"))
            cells = book.read("xl/worksheets/sheet2.xml")
            self.assertIn(b"610", cells)
            self.assertNotIn(members[-1].encode(), cells)
            self.assertIn(members[-1].encode(), book.read("xl/worksheets/sheet4.xml"))

    def test_physical_routes_and_group_denominators_agree_with_cli(self):
        from au_ree_v3 import research_coverage, research_runtime
        with Store(self.path) as store:
            db = store.connection
            with store.transaction():
                node(db, "Q", "Project", "Second")
                for quantity, value in (("deposit_type","laterite"), ("geological_setting","regolith"),
                                        ("occurrence","ion exchange"), ("mre_status","reported")):
                    fact(db, "P", quantity, value, anchor_id=self.pin)
                for mass in ("100", "110"):
                    fact(db, "P", "ore_mt", mass, unit="Mt", anchor_id=self.pin)
            research_runtime.rebuild(store)
            data = explorer.snapshot(db)
            report = data["coverage"]
            dimensions = {r["dimension"] for r in report["groups"]}
            self.assertTrue({"occurrence","geology","deposit type","estimate maturity"} <= dimensions)
            for dim, label in [("deposit type","laterite"), ("deposit type","UNKNOWN")]:
                expected = research_coverage.report(db, dimension=dim, label=label)["indicators"]
                shown = [r for r in report["groups"] if r["dimension"] == dim and r["label"] == label]
                self.assertEqual([dict(dimension=dim,label=label,**r) for r in expected], shown)
                self.assertTrue(all(r["numerator"] <= r["denominator"] == 1 for r in shown))
            self.assertEqual(report["metrics"], research_coverage.report(db)["metrics"])
