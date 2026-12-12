from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.census_recalculation import calculate
from au_ree_v3.source_refresh import refresh_inventory, refresh_sources
from au_ree_v3.sources import ContentStore, HttpResult, IntegrityError


class RefreshTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "manifest.json"
        self.store = ContentStore(self.root / "cas")
        self.retained = self.store.put(b"already here")
        self.url = "https://example.org/new.html"
        self.old = "1" * 64
        row = dict(source_key="issuer", url=self.url, project_ids=["P"], kind="html",
                   receipt_sha256="a"*64, sha256=self.old)
        self.manifest = dict(cutoff="2026-12-01", timezone="Asia/Taipei",
                             editions=[row,dict(row,project_ids=["Q"]),dict(row,sha256=self.retained)])
        self.source.write_text(json.dumps(self.manifest))
        self.parent = sha256(self.source.read_bytes()).hexdigest()

    def run_capture(self, result):
        calls = []

        def fetch(url, *args):
            calls.append(url)
            return result

        receipt = refresh_sources(self.source, self.store.root, self.root/"result", fetcher=fetch)
        self.assertEqual(calls, [self.url])
        self.assertEqual(sha256(self.source.read_bytes()).hexdigest(), self.parent)
        self.pin = receipt["refresh_sha256"]
        return json.loads(self.store.read(self.pin))

    def replay(self, pin):
        survey = CensusSourceSurvey([], self.store.root, research_timezone=ZoneInfo("Asia/Taipei"))
        views = {"P": [self.manifest["editions"][0]], "Q": []}
        inventory = refresh_inventory(pin, deepcopy(self.manifest), self.parent, survey, views, {}, ())
        return inventory, views

    def test_new_bytes_after_cutoff_have_no_inherited_eligibility(self):
        data = self.run_capture(HttpResult("FETCHED", self.url, "2026-12-11T12:00:00Z", 200,
                                           "text/html", b"<html><body>Mineral resource report</body></html>"))
        self.assertEqual([self.old], data["removed_sha256"])
        edition, = data["editions"]
        self.assertEqual(edition["project_ids"], ["P","Q"])
        self.assertEqual({self.retained,edition["sha256"]},set(data["active_sha256"]))
        inventory, views = self.replay(self.pin)
        self.assertFalse(any(views.values()))
        self.assertEqual(len(inventory),2)
        data["editions"][0]["project_ids"] = ["Q"]
        with self.assertRaises(IntegrityError):
            self.replay(self.store.put(json.dumps(data).encode()))

    def test_matching_capture_within_window_enters_project_views(self):
        data = self.run_capture(HttpResult("FETCHED", self.url, "2026-11-28T12:00:00Z", 200,
                                           "text/html", b"<html><body>Mineral resource report</body></html>"))
        _, views = self.replay(self.pin)
        self.assertEqual(views["P"], data["editions"])
        self.assertEqual(views["Q"], data["editions"])

    def test_removed_route_keeps_receipts_and_retained_bytes(self):
        data = self.run_capture(HttpResult("HTTP_ERROR", self.url, "2026-12-11T12:00:00Z", 404))
        self.assertEqual(data["active_sha256"], [self.retained])
        self.assertEqual(data["events"][0]["http_status"], 404)
        self.assertEqual(self.store.read(self.retained), b"already here")
        self.assertFalse(any(self.replay(self.pin)[1].values()))
        data["removed_sha256"] = []
        with self.assertRaises(IntegrityError):
            self.replay(self.store.put(json.dumps(data).encode()))


class ArithmeticTests(unittest.TestCase):
    def setUp(self):
        self.text = "Inferred 5.0 Mt @ 1.13% TREO"
        self.context = ("P", {"h": {"project_ids": ["P"], "receipt_sha256": "r"}},
                        SimpleNamespace(pages=lambda _: [self.text]), {}, "2026-12-01")
        clock = patch("au_ree_v3.census_recalculation.publication_bound", return_value={"temporal_decision_id":"verified"})
        self.addCleanup(clock.stop)
        self.clock = clock.start()

    def item(self, raw, unit, basis="TREO"):
        return dict(origin="AS_REPORTED_RESOURCE",statement_id="one", statement_date="", scope="ore", category="INFERRED_ONLY",
                    material="WHOLE_ORE",basis=basis,unit=unit,raw_unit=unit,value=raw,raw_value=raw,badges=[],
                    evidence=dict(sha256="h",page=1,quote=self.text,locator="line 1",metadata={}))

    def test_interval_and_explicit_content(self):
        items = [self.item("5.0","Mt",""),self.item("1.13","%")]
        value,proof,_ = calculate("inf_treo_kt",items,self.context)
        self.assertEqual(value,"56.500")
        self.assertEqual(proof["metadata"]["rounding_interval"],["55.68750","57.31750"])
        self.text += " for 55,400 t of TREO"
        value,proof,params = calculate("inf_treo_kt",items,self.context)
        self.assertEqual((value,params["raw_unit"]),("55.4","t"))
        self.assertFalse(proof["metadata"]["within_interval"])

    def test_class_edition_material_scope_and_time(self):
        ore,grade = self.item("5.0","Mt",""),self.item("1.13","%")
        for field,value in (("category","TOTAL"),("statement_id","other"),("material","CONCENTRATE"),
                            ("scope","other"),("basis","TREO-Ce"),("badges",["OCR_UNCHECKED"]),("value","13"),
                            ("evidence",{**grade["evidence"],"sha256":"other"})):
            with self.subTest(field=field),self.assertRaises(ValueError):
                calculate("inf_treo_kt",[ore,{**grade,field:value}],self.context)
        self.clock.return_value = {}
        with self.assertRaises(ValueError):
            calculate("inf_treo_kt",[ore,grade],self.context)

    def test_fraction_must_match_and_all_components_are_named(self):
        self.text = "Dy 10.1 Tb 1.4"
        parts = [self.item("10.1","ppm","Dy2O3"),self.item("1.4","ppm","Tb4O7")]
        self.assertEqual(calculate("hree_dytb",parts,self.context)[0],"11.5")
        parts[1]["basis"] = "Tb2O3"
        with self.assertRaises(ValueError):
            calculate("hree_dytb",parts,self.context)
