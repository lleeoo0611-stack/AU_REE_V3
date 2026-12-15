import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from au_ree_v3.geography import (
    ROLE, _complete_licence_list_quote, _read_layer, _tenement_centroid, historical_grants,
    inventory_tenements, quarterly_interests, quoted_application, tenement_publication_url,
)
from au_ree_v3.sources import IntegrityError


class TenementScopeTest(unittest.TestCase):
    def test_quarter_requires_a_complete_named_table_and_stable_interest(self):
        page = ("Table 2: Plains\nTenement ID Ownership at start of Quarter Ownership at end of Quarter "
                "Change during the Quarter\nEL1200 85% 85% 0%\nEL1201 0% 0% 0%\nTable 3: Others\nEL2000 100% 100% 0%")
        self.assertEqual(quarterly_interests(page, "Plains")[0], {"EL1200": 85, "EL1201": 0})
        self.assertIsNone(quarterly_interests(page, "Plain"))
        self.assertIsNone(quarterly_interests(page.replace("85% 85%", "85% 90%"), "Plains"))
        self.assertIsNone(quarterly_interests(page.split("Table 3")[0], "Plains"))

    def test_withdrawal_needs_native_status_reason_and_never_granted_date(self):
        fields = dict(tenstatus="Dead", deathreason="Withdrawn", grantdate=32503593600000,
                      startdate=1609459200000, enddate=1640995200000)
        application = {"attributes": fields}
        other = [{"attributes": dict(fields, **change)} for change in (
            dict(tenstatus="Live"), dict(deathreason="Surrendered"), dict(grantdate=1612137600000),
            dict(grantdate=32503593600001), dict(startdate=None), dict(startdate=fields["enddate"]),
        )]
        self.assertEqual(historical_grants([application, *other]), (other, [application]))

    def test_pending_list_must_name_the_same_title(self):
        quote = ("Range Project comprises granted licences (E70/501, E70/502) "
                 "and pending exploration licence applications (E70/505 and E70/506).")
        self.assertTrue(quoted_application("E 70/505", quote))
        self.assertFalse(quoted_application("E 70/502", quote))
        self.assertTrue(quoted_application("E 70/505", "Range E70/505 Dead - - Withdrawn"))
        self.assertTrue(quoted_application("E 70/505", "E70/505 Range Application – 100%"))
        for row in ("Range E70/505", "Range E70/505 application granted", "Range E70/505 not withdrawn",
                    "E70/505 Range and E70/500 Other Project Application"):
            self.assertFalse(quoted_application("E 70/505", row))

    def test_narrative_title_list_must_include_the_following_line(self):
        continuations = (
            ("Quartz project comprises exploration licences E37/100,", "E37/101 and E37/103."),
            ("Quartz project comprises two granted exploration licences E63/100", "and E63/101."),
        )
        for first, following in continuations:
            with self.subTest(first=first):
                lines = [first, "", following, "The project is north of town."]
                self.assertEqual(_complete_licence_list_quote(lines, 1, 1), "")
                self.assertEqual(_complete_licence_list_quote(lines, 1, 3), f"{first} {following}")

    def test_independent_title_schedule_rows_remain_separate(self):
        lines = ["Quartz Ridge  E37/100", "E37/101  Other Project"]
        self.assertEqual(_complete_licence_list_quote(lines, 1, 1), "Quartz Ridge E37/100")


@unittest.skipUnless(shutil.which("ogrinfo") and shutil.which("ogr2ogr"), "GDAL tools unavailable")
class TenementLayerTest(unittest.TestCase):
    def test_equal_area_union_does_not_count_the_same_area_twice(self):
        def rectangle(west, east):
            boundary = [[west, -29], [east, -29], [east, -30], [west, -30], [west, -29]]
            return {"crs": "EPSG:4283", "geometry": {"type": "Polygon", "coordinates": [boundary]}}

        first, second = rectangle(116, 117), rectangle(117, 119)
        point = _tenement_centroid([first, second])
        self.assertEqual(point, _tenement_centroid([second, first, first]))
        self.assertAlmostEqual(float(point["wgs84"][0]), 117.5, delta=0.01)
        self.assertAlmostEqual(float(point["wgs84"][1]), -29.5, delta=0.01)

    def test_tenement_edition_url_requires_the_exact_public_wa_download(self):
        endpoint = "https://warsydprdstadasc.blob.core.windows.net/downloads/dasc/Dynamic/Tenements/CurrentTenements_GDA2020_shp.zip"
        archive = "https://web.archive.org/web/20260911005540id_/"
        self.assertEqual(tenement_publication_url(f"{archive}{endpoint}?ts=20260911085537"), "2026-09-11")
        late = archive.replace("20260911005540", "20261128165540")
        self.assertEqual(tenement_publication_url(late + endpoint, ZoneInfo("Asia/Taipei")), "2026-11-29")
        self.assertEqual(tenement_publication_url(endpoint), "DIRECT")
        self.assertIsNone(tenement_publication_url(f"{archive}{endpoint}?credential=hidden"))
        self.assertIsNone(tenement_publication_url(archive + endpoint.replace("windows.net", "windows.net.example.org")))
        self.assertIsNone(tenement_publication_url(archive.replace("20260911", "20261131") + endpoint))

    def test_exact_native_id_and_crs_preserve_polygon(self):
        geojson = {
            "type": "FeatureCollection", "features": [{
                "type": "Feature", "properties": {
                    "TENID": "E  7005037", "FMT_TENID": "E 70/5037", "TYPE": "EXPLORATION LICENCE",
                    "SURVSTATUS": "UNSURVEYED", "TENSTATUS": "LIVE", "EXTRACT_DA": "2026/09/10",
                    "HOLDER1": "Irrelevant to spatial evidence",
                },
                "geometry": {"type": "Polygon", "coordinates": [[[116, -34], [117, -34],
                                                                  [117, -35], [116, -34]]]},
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            geojson_file, zip_file = root / "fixture.geojson", root / "parcel.zip"
            geojson_file.write_text(json.dumps(geojson), encoding="utf-8")
            subprocess.run(["ogr2ogr", "-a_srs", "EPSG:7844", "-f", "ESRI Shapefile",
                            str(root / "CurrentTenements.shp"), str(geojson_file)], check=True)
            (root / "CurrentTenements.prj").write_text(
                'GEOGCS["GDA2020",DATUM["GDA2020",SPHEROID["GRS_1980",6378137.0,298.257222101]],'
                'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433],AUTHORITY["EPSG",7844]]',
                encoding="utf-8",
            )
            with ZipFile(zip_file, "w") as output:
                for path in sorted(root.glob("CurrentTenements.*")):
                    output.write(path, path.name)
            payload = zip_file.read_bytes()
        crs, features = _read_layer(payload, {"E 70/5037", "E 70/503"}, "EPSG:7844")
        self.assertEqual(crs, "EPSG:7844")
        self.assertEqual(set(features), {"E 70/5037"})
        feature, = features["E 70/5037"]
        self.assertEqual(feature["properties"]["TENID"], "E  7005037")
        self.assertNotIn("HOLDER1", feature["properties"])
        self.assertEqual(feature["geometry"]["type"], "Polygon")
        with self.assertRaises(IntegrityError):
            _read_layer(payload, {"E 70/5037"}, "EPSG:4283")


@unittest.skipUnless(os.environ.get("AU_REE_FULL_SOURCE_MANIFEST") and os.environ.get("AU_REE_FRESH_ASSETS")
                     and shutil.which("ogrinfo") and shutil.which("pdftotext"), "locked GIS sources unavailable")
class ExactGovernmentSourceTest(unittest.TestCase):
    def test_boundaries_only_with_issuer_and_cutoff_fingerprints(self):
        assets = Path(os.environ["AU_REE_FRESH_ASSETS"])
        store = assets.parent if assets.name == "objects" else assets
        with tempfile.TemporaryDirectory() as directory:
            receipt = inventory_tenements(
                Path("config/research_profiles/wa_tenement_bindings_v1.json"),
                Path(os.environ["AU_REE_FULL_SOURCE_MANIFEST"]), store,
                Path(directory) / "geography.json",
            )
        self.assertEqual(receipt["status"], "PASS")
        self.assertEqual(receipt["counts"], {"verified_boundaries": 7, "candidates": 5, "formal_indicators": 0})
        self.assertEqual(len(receipt["unbound_projects"]), 2)
        self.assertEqual({row["crs"] for row in receipt["locations"]}, {"EPSG:4283", "EPSG:7844"})
        for row in receipt["locations"]:
            self.assertEqual(row["location_role"], ROLE)
            self.assertIsNone(row["formal_indicator"])
            self.assertEqual(row["project_link"]["temporal_decision"]["status"], "ELIGIBLE")
            if row["status"] == "VERIFIED_BOUNDARY":
                self.assertEqual(row["temporal_decision"]["status"], "ELIGIBLE")
                self.assertEqual(len(row["geometry_sha256"]), 64)
                self.assertIsNone(row["precision"]["positional_accuracy_m"])
