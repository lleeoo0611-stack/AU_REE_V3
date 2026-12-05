from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import shutil
import tempfile
import unittest
from zipfile import ZipFile

from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.documents import DocumentCache, DocumentError, PDFDocument
from au_ree_v3.geography import TENEMENT_POINT_ROLE, infrastructure_site_compatibility
from au_ree_v3.native_geography import (
    _nt_modat, _sarig_mindep, read_deposit_table_coordinate_candidates, read_state_wfs_location, review_native_locations,
)
from au_ree_v3.official_geography import (
    _unique_government_point, _wgs84_point, government_edition_decision, government_point_cells,
    replay_historical_points, review_government_dataset_points, validate_government_point_cell,
)
from au_ree_v3.registry import load_registry
from au_ree_v3.sources import ContentStore, HttpResult, IntegrityError


def _sarig_page(*, longitude="140.1", latitude="-36.5", role="Deposit"):
    raw = ("Deposit Number:", "123", "Deposit Name:", "Example", "Deposit Type:", role, "Status:", "Exploration",
           "Datum", "GDA2020", "Coordinate Source", "Imagery", "MGA Zone", "54", "MGA Easting", "410000",
           "MGA Northing", "5950000", "Long Degrees Decimal", longitude, "Lat Degrees Decimal", latitude,
           "Horizontal Accuracy", "20")
    return "".join(f"<div>{part}</div>" for part in raw).encode()


def _read_sarig(raw, identity="123"):
    return _sarig_mindep(raw, DocumentCache(), {"sha256": sha256(raw).hexdigest()}, identity)


class DepositCoordinateTableTest(unittest.TestCase):
    def test_readback_requires_native_header_and_preserves_raw_role_and_precision(self):
        header = "Name  State  Operating  Longitude  Latitude  Commodities"
        deposit = "Toongi  NSW  Mineral deposit  148.6181783  -32.445319  Rare-earth oxides"
        prospect = "Other site  WA  Prospect  116.230  -26.500"
        document = PDFDocument("f" * 64, (f"{deposit}\n{header}\n{deposit}\n{prospect}", deposit), "fixture")
        native, other = read_deposit_table_coordinate_candidates(document, (1, 2))
        self.assertEqual((native["locator"], native["longitude"], native["latitude"]),
                         ("PDF page 1, line 3", "148.6181783", "-32.445319"))
        self.assertEqual(native["quote"], deposit)
        self.assertEqual(native["location_role"], "OFFICIAL_DEPOSIT_POINT")
        self.assertEqual(other["location_role"], "PROSPECT")
        self.assertIsNone(native["crs"])
        self.assertIsNone(native["geometry"])

    def test_rejects_axis_swaps_and_accounts_with_no_coordinate_semantics(self):
        text = ("Name  State  Operating status  Longitude  Latitude\n"
                "Invalid  WA  Mineral deposit  117.55  -75.49\n"
                "Invalid  WA  Mineral deposit  -32.14  121.44\n"
                "Balance  WA  Mineral deposit  135,108  30,512\n"
                "Collar  WA  Drill sample  135.108  -30.512")
        document = PDFDocument("a" * 64, (text,), "fixture")
        self.assertEqual(list(read_deposit_table_coordinate_candidates(document, (1,))), [])


class StatePointReadbackTest(unittest.TestCase):
    def test_preserves_native_and_publish_crs_with_separate_roles(self):
        records = [
            ("VIC_MINSITE", "7844", "minsite.17", {"siteid": 11, "mine_name": "Example Resource",
             "feat_type": "Centre of resource", "datum": "GDA94", "longitude": 142.309183607075,
             "latitude": -36.6369241741115, "locn_meth": "Digitised metric", "locn_acc": 100},
             "OFFICIAL_DEPOSIT_POINT"),
            ("NSW_METINDEX", "4326", "mineral_occurrence.11", {"occurrence_id": 11, "deposit_name": "Example Mine",
             "grid_loc": "Drill hole near centre of deposit.", "ll_coordsys": "GDA94", "longda94": 142.309183607075,
             "latgda94": -36.6369241741115, "loc_method": "GPSA66", "accuracy": 50},
             "OTHER_OFFICIAL_LOCATION"),
        ]
        for dataset, epsg, feature_id, fields, role in records:
            with self.subTest(dataset=dataset):
                source = {"type": "FeatureCollection", "numberMatched": 1, "numberReturned": 1,
                          "crs": {"type": "name", "properties": {"name": f"urn:ogc:def:crs:EPSG::{epsg}"}},
                          "features": [{"type": "Feature", "id": feature_id, "properties": fields,
                                        "geometry": {"type": "Point", "coordinates": [142.30919, -36.636911]}}]}
                row = read_state_wfs_location(json.dumps(source), dataset, "11")
                self.assertEqual(row["axes"][0]["coordinates"], ["142.309183607075", "-36.6369241741115"])
                self.assertEqual(row["axes"][0]["crs"], "EPSG:4283")
                self.assertEqual(row["axes"][1]["crs"], f"EPSG:{epsg}")
                self.assertEqual(row["location_role"], role)
                self.assertEqual(row["native_locator"]["pointer"], "/features/0")
                self.assertIsNone(row["positional_accuracy"]["unit"])
                self.assertNotIn("temporal_decision", row)
                incomplete = {**source, "numberMatched": 2}
                with self.assertRaises(IntegrityError):
                    read_state_wfs_location(json.dumps(incomplete), dataset, "11")
                source["features"][0]["geometry"]["coordinates"].reverse()
                with self.assertRaises(IntegrityError):
                    read_state_wfs_location(json.dumps(source), dataset, "11")


class GovernmentDatasetEditionTest(unittest.TestCase):
    def decision(self, dataset, properties, metadata):
        captured = TemporalEvidence("a" * 64, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-29", "catalog-capture", "c" * 64)
        return government_edition_decision(dataset, properties, metadata, source_sha256="a" * 64,
                                           version_reference_sha256="b" * 64, cutoff="2026-11-28",
                                           capture_proof=captured, acquired_at="2026-11-28T17:00:00+00:00")

    def test_ga_matches_per_feature_edition_and_agency_layer_date(self):
        metadata = {"name": "MineralDeposit", "geometryType": "esriGeometryPoint",
                    "description": "Locations, as at December 2025. https://pid.geoscience.gov.au/dataset/ga/150802"}
        properties = {"source": "Australian Critical Minerals Map 2025, https://doi.org/10.26186/150802"}
        row = self.decision("GA_CRITICAL_DEPOSITS", properties, metadata)
        self.assertEqual((row["status"], row["dataset_version_date"]), ("PASS", "2025-12"))
        self.assertEqual(row["temporal_decision"]["acquired_at"], "2026-11-28T17:00:00+00:00")
        self.assertIn(row["publisher_evidence_id"], row["temporal_decision"]["matching_evidence_ids"])
        properties["source"] = "Australian Critical Minerals Map, https://doi.org/10.26186/other-edition"
        self.assertEqual(self.decision("GA_CRITICAL_DEPOSITS", properties, metadata)["reason"],
                         "DATASET_VERSION_DATE_UNPROVEN")

    def test_minedex_native_extract_uses_cutoff_and_verified_field_type(self):
        metadata = {"name": "Minedex (DMIRS-001)", "geometryType": "esriGeometryPoint",
                    "description": "a spatial extract from MINEDEX database",
                    "fields": [{"name": "extract_da", "type": "esriFieldTypeDate"}]}
        milliseconds = int(datetime(2026, 11, 28, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(self.decision("WA_MINEDEX", {"extract_da": milliseconds}, metadata)["status"], "PASS")
        self.assertEqual(self.decision("WA_MINEDEX", {"extract_da": milliseconds + 86_400_000}, metadata)["reason"],
                         "DATASET_VERSION_AFTER_CUTOFF")
        self.assertEqual(self.decision("WA_MINEDEX", {"extract_da": milliseconds}, {**metadata, "fields": []})["reason"],
                         "DATASET_VERSION_DATE_UNPROVEN")

    def test_multiple_eligible_sites_remain_unselected(self):
        first = {"eligible": True, "native_id": 1}
        second = {"eligible": True, "native_id": 2}
        self.assertEqual(_unique_government_point([first, second]), (None, "MULTIPLE_SITES"))
        self.assertEqual(_unique_government_point([first]), (first, None))

    def test_scoped_government_review_requires_exact_project_and_source_pins(self):
        config = Path("config/research_profiles/government_point_scope_v1.json")
        scope = json.loads(config.read_bytes())
        manifest = {"cutoff": scope["cutoff"], "timezone": scope["timezone"], "editions": []}
        source_sha = scope["source_manifest_sha256"]
        registry = load_registry("config/research_profiles/project_registry_2026-11-28.json")
        with tempfile.TemporaryDirectory() as assets:
            with self.assertRaisesRegex(IntegrityError, "declared projects and source manifest"):
                review_government_dataset_points(config, manifest, "0" * 64, assets, registry, "reference-release")
            report = review_government_dataset_points(config, manifest, source_sha, assets, registry, "reference-release")
            self.assertEqual(len(report["cells"]), 4)
            self.assertFalse(report["selected"])
            self.assertTrue(all(cell["status"] == "BLOCKED" for cell in report["cells"]))
            altered = Path(assets) / "scope.json"
            altered.write_text(json.dumps({**scope, "fixed_project_ids": scope["fixed_project_ids"][:1]}))
            with self.assertRaisesRegex(IntegrityError, "declared projects and source manifest"):
                review_government_dataset_points(altered, manifest, source_sha, assets, registry, "reference-release")

    @unittest.skipUnless(os.getenv("AU_REE_GOVERNMENT_DATASET_ASSETS") and os.getenv("AU_REE_GOVERNMENT_DATASET_MANIFEST"),
                         "requires the frozen government sources, issuer anchors and tenement edition ZIPs")
    def test_representative_points_use_exact_edition_group_and_stay_out_of_mcda(self):
        from au_ree_v3.web_publication import _allowed_public_evidence, _check_geography_evidence, _evidence

        raw = Path(os.environ["AU_REE_GOVERNMENT_DATASET_MANIFEST"]).read_bytes()
        registry = load_registry("config/research_profiles/project_registry_2026-11-28.json")
        report = review_government_dataset_points(
            Path("config/research_profiles/government_point_dataset_bindings_v2.json"), json.loads(raw), sha256(raw).hexdigest(),
            os.environ["AU_REE_GOVERNMENT_DATASET_ASSETS"], registry, "reference-release",
        )
        representatives = report["representative_tenements"]
        cases = {row["project_id"]: row for row in representatives["cases"]}
        self.assertEqual((len(cases), representatives["display_cells_added"], representatives["formal_mcda_added"]), (93, 6, 0))
        self.assertEqual(sum(row["state"] == "NOT_NEEDED" for row in cases.values()), 9)
        peak = cases["AU-b31d00e2272ffa6ccbd3"]
        self.assertEqual(peak["reason"], "PROJECT_TENEMENT_LIST_ABSENT_OR_AMBIGUOUS_IN_EDITION")
        self.assertEqual(sum(row["state"] == "CANDIDATE" for row in peak["titles"]), 5)
        expected = {
            "AU-794821a2df9b7a244f96": (["116.472454", "-29.346466"], "2025-07-25", 3),
            "AU-cefbde90dc34312547d3": (["121.418084", "-31.281521"], "2026-09-10", 1),
            "AU-d0827cf51def7e0014fc": (["117.158333", "-34.549999"], "2026-09-10", 2),
        }
        chosen = {project: evidence for project, evidence in report["selected"].items()
                  if evidence["geometry_role"] == TENEMENT_POINT_ROLE}
        self.assertEqual(set(chosen), set(expected))
        for project, row in chosen.items():
            self.assertEqual((row["coordinates"], row["dataset_version_date"], len(row["tenements"])), expected[project])
            self.assertIn(row["publisher_evidence_id"], row["temporal_decision"]["matching_evidence_ids"])
            self.assertEqual(infrastructure_site_compatibility({"location_role": row["geometry_role"]})["status"],
                             "NOT_COMPARABLE")
        for (project, column), row in government_point_cells(report).items():
            if project not in chosen:
                continue
            validate_government_point_cell({**row, "project_id": project, "column_id": column})
            evidence = _evidence(row)
            _allowed_public_evidence({**evidence, "project_id": project, "column_id": column})
            title = {"longitude": "經度", "latitude": "緯度"}[column]
            _check_geography_evidence(evidence, title, {"cutoff": "2026-11-28"}, TENEMENT_POINT_ROLE)
            with self.assertRaises(ValueError):
                _check_geography_evidence(evidence, title, {"cutoff": "2025-07-24"}, TENEMENT_POINT_ROLE)
            with self.assertRaises(ValueError):
                validate_government_point_cell({**row, "project_id": project, "column_id": column,
                                                "geometry_role": "OFFICIAL_MINE_POINT"})

    @unittest.skipUnless(shutil.which("gdaltransform"), "GDAL is required for native coordinates")
    def test_coordinate_precision_keeps_original_decimal_tokens_and_rejects_wrong_axes(self):
        values = {"longitude": Decimal("143.356710"), "latitude": Decimal("-35.878700")}
        same = {"coordinates": [143.35671, -35.8787]}
        self.assertEqual(_wgs84_point(values, same, "EPSG:4283"), (list(map(str, values.values())), list(map(str, values.values()))))
        with self.assertRaisesRegex(IntegrityError, "disagree"):
            _wgs84_point(values, {"coordinates": [-35.8787, 143.35671]}, "EPSG:4283")

    @unittest.skipUnless(os.getenv("AU_REE_GOVERNMENT_DATASET_ASSETS") and os.getenv("AU_REE_GOVERNMENT_DATASET_MANIFEST"),
                         "requires frozen government point and issuer proof objects")
    def test_real_fixed_project_coordinates_and_candidate_isolation(self):
        config = Path("config/research_profiles/government_point_dataset_bindings_v1.json")
        frozen = Path("docs/research/cohort_admission_replay_receipt_v1.json").read_bytes()
        source = Path(os.environ["AU_REE_GOVERNMENT_DATASET_MANIFEST"]).read_bytes()
        report = review_government_dataset_points(config, json.loads(source), sha256(source).hexdigest(),
                                                  os.environ["AU_REE_GOVERNMENT_DATASET_ASSETS"],
                                                  load_registry("config/research_profiles/project_registry_2026-11-28.json"),
                                                  "reference-release")
        expected = {(row["project_id"], row["column_id"]) for row in json.loads(frozen)["cells"]
                    if row["column_id"] in {"latitude", "longitude"}}
        self.assertEqual({(row["project_id"], row["column_id"]) for row in report["cells"]}, expected)
        self.assertEqual(report["fixed_cohort_sha256"], sha256(frozen).hexdigest())
        self.assertEqual((report["formal_census_cells"], report["formal_mcda_added"]), (18, 0))
        self.assertTrue(all(row["checks"]["CUTOFF"]["status"] == "PASS" for rows in report["candidates"].values() for row in rows))
        self.assertTrue(all(row["infrastructure_compatibility"]["status"] != "SITE_CANDIDATE"
                            for rows in report["candidates"].values() for row in rows))
        ga = report["selected"]["AU-447261eed0e81eae88bf"]
        self.assertEqual(ga["dataset_version_date"], "2025-12")
        self.assertEqual(ga["temporal_decision"]["earliest_proven_public_date"], "2026-03-02")
        cells = government_point_cells(report)
        for (project, column), row in cells.items():
            validate_government_point_cell({**row, "project_id": project, "column_id": column})
        row = cells["AU-d0ce731e1d8198ffaf58", "longitude"]
        with self.assertRaisesRegex(ValueError, "governed government point"):
            validate_government_point_cell({**row, "value": "120.0", "project_id": "AU-d0ce731e1d8198ffaf58", "column_id": "longitude"})
        missing_metadata = json.loads(config.read_bytes())
        missing_metadata["publisher_metadata"]["WA_MINEDEX"]["source_sha256"] = "0" * 64
        with tempfile.TemporaryDirectory() as directory:
            modified = Path(directory) / "scope.json"
            modified.write_text(json.dumps(missing_metadata))
            recheck = review_government_dataset_points(modified, json.loads(source), sha256(source).hexdigest(),
                                                       os.environ["AU_REE_GOVERNMENT_DATASET_ASSETS"],
                                                       load_registry("config/research_profiles/project_registry_2026-11-28.json"),
                                                       "reference-release")
        self.assertEqual(recheck["formal_census_cells"], 16)
        checks = recheck["candidates"]["AU-d0ce731e1d8198ffaf58"][0]["checks"]
        self.assertEqual(checks["CUTOFF"]["reason"], "DATASET_VERSION_DATE_UNPROVEN")
        self.assertEqual(checks["ORIGINAL"]["status"], "PASS")
        self.assertEqual(checks["SCOPE"]["status"], "PASS")
        self.assertEqual(checks["CRS_PRECISION"]["status"], "PASS")


class NativePointAdaptersTest(unittest.TestCase):
    def test_read_sarig_native_axes_and_distinct_raw_accuracy(self):
        point = _read_sarig(_sarig_page(role="Prospect"))
        self.assertEqual(point["location_role"], "PROSPECT")
        self.assertEqual(point["geometry"]["coordinates"], [140.1, -36.5])
        self.assertEqual([axis["crs"] for axis in point["axes"]], ["EPSG:7844", "EPSG:7854"])
        self.assertEqual(point["positional_accuracy"], {"raw": "20", "unit": None, "method": "Imagery"})
        self.assertIn("HTML fragment", point["native_fields"]["accuracy"]["locator"])

    def test_sarig_rejects_wrong_native_identity_and_swapped_axes(self):
        with self.assertRaisesRegex(IntegrityError, "different native deposit"):
            _read_sarig(_sarig_page(), identity="124")
        with self.assertRaisesRegex(IntegrityError, "axes"):
            _read_sarig(_sarig_page(longitude="-36.5", latitude="140.1"))

    def test_sarig_rejects_ambiguous_labels(self):
        with self.assertRaisesRegex(DocumentError, "accuracy_ABSENT_OR_AMBIGUOUS"):
            _read_sarig(_sarig_page() + b"<div>Horizontal Accuracy</div><div>88</div>")

    def test_modat_retains_projected_axes_without_inventing_datum_or_accuracy(self):
        payload = (b"MODAT_ID,NAME,STATUS,COM_MAJOR,EASTING,NORTHING,ZONE_MGA,LOC_METHOD,LOC_ACCURY\n"
                   b"2641,Nolans,Deposit,REE,319048,7501671,53,Unknown,100 to 200\n")
        package = BytesIO()
        with ZipFile(package, "w") as archive:
            archive.writestr("MINERALOCCURRENCES.csv", payload)
        point = _nt_modat(package.getvalue(), DocumentCache(), {}, "2641")
        self.assertEqual(point["native_locator"]["member_sha256"], sha256(payload).hexdigest())
        self.assertEqual(point["location_role"], "OFFICIAL_DEPOSIT_POINT")
        self.assertEqual(point["native_fields"]["zone"]["text"], "53")
        self.assertEqual(point["positional_accuracy"]["raw"], "100 to 200")
        self.assertIsNone(point["crs"])
        self.assertIsNone(point["geometry"])


class HistoricalPointRecoveryTest(unittest.TestCase):
    def test_native_layer_and_printed_precision_replay_with_verified_raw_capture(self):
        url = ("https://services.ga.gov.au/gis/rest/services/"
               "AustralianCriticalMineralsOperatingMinesAndDeposits/MapServer/5/query")
        digest = "a" * 64
        rows = ("project_id,dataset,native_feature_id,source_sha256,locator,export_crs,longitude,latitude\n"
                f"project-a,GA2025,2275,{digest},objectid=2275,GDA94,142.7815,-36.4994\n").encode()
        legacy_assets = json.dumps([{"sha256": digest, "url": url + "?where=legacy", "role": "snapshot"}]).encode()
        pins = {"asset_manifest.json": ("", sha256(legacy_assets).hexdigest())}
        response = json.dumps({
            "spatialReference": {"wkid": 4283}, "geometryType": "esriGeometryPoint",
            "features": [{"attributes": {"objectid": 2275, "status": "Prospect"},
                          "geometry": {"x": 142.78151, "y": -36.49942}}],
        }).encode()

        def fetch(request, method, *_):
            self.assertEqual(urlsplit(request).path, urlsplit(url).path)
            self.assertEqual(method, "GET")
            params = parse_qs(urlsplit(request).query)
            self.assertEqual(params["where"], ["objectid IN (2275)"])
            self.assertEqual(params["outSR"], ["4283"])
            return HttpResult("FETCHED", request, "2026-11-29T00:10:00+00:00", 200, "application/json", response)

        with tempfile.TemporaryDirectory() as directory:
            store = Path(directory) / "store"
            v2 = Path(directory) / "readonly"
            with (
                patch("au_ree_v3.migration.baseline.PinnedRepository.read", side_effect=lambda _, name:
                      rows if name.endswith("spatial_point_quality.csv") else legacy_assets),
                patch("au_ree_v3.migration.project_registry.V2_ARCHIVE_FILES", pins),
                patch("au_ree_v3.official_geography._HISTORICAL_POINTS_SHA", sha256(rows).hexdigest()),
            ):
                live = replay_historical_points(v2, store, fetcher=fetch)
                point, = live["points"]
                capture, = live["captures"]
                self.assertEqual(live["status"], "PASS")
                self.assertEqual(live["counts"]["formal_coordinates"], 0)
                self.assertEqual(point["location_role"], "PROSPECT")
                self.assertEqual(point["state"], "CANDIDATE")
                self.assertEqual(capture["dataset"], "GA_CRITICAL_LAYER_5")
                self.assertEqual(capture["historical_sha256"], digest)
                self.assertEqual(capture["source_sha256"], sha256(response).hexdigest())
                self.assertEqual(capture["temporal_decision"]["status"], "CANDIDATE")
                self.assertEqual(capture["temporal_decision"]["reason"], "PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING")

                def no_network(*_):
                    self.fail("Offline capture replay attempted network access")

                self.assertEqual(live, replay_historical_points(v2, store, prior=live, fetcher=no_network))
                changed = deepcopy(live)
                changed["captures"][0]["acquired_at"] = "2026-10-01T00:10:00+00:00"
                with self.assertRaisesRegex(IntegrityError, "verified query receipt"):
                    replay_historical_points(v2, store, prior=changed, fetcher=no_network)
                different_query = replay_historical_points(v2, store, fetcher=lambda request, *_: HttpResult(
                    "FETCHED", url + "?where=1%3D1", "2026-11-29T00:10:00+00:00", 200, "application/json", response,
                ))
                self.assertEqual(different_query["captures"][0]["status"], "GOVERNMENT_QUERY_REDIRECTED")
                self.assertEqual(different_query["points"][0]["comparison"], "SOURCE_UNAVAILABLE")
                ContentStore(store).path(capture["source_sha256"]).write_bytes(b"a different source edition")
                with self.assertRaisesRegex(IntegrityError, "SHA-256 mismatch"):
                    replay_historical_points(v2, store, prior=live, fetcher=no_network)


_VARS = ("AU_REE_GEO_BASE_MANIFEST", "AU_REE_GEO_BASE_ASSETS", "AU_REE_GEO_PROBE_MANIFEST", "AU_REE_GEO_PROBE_ASSETS")


@unittest.skipUnless(all(os.environ.get(key) for key in _VARS), "Exact state government source editions unavailable")
class ExactNativeGeographyTest(unittest.TestCase):
    def test_originals_scope_date_and_cutoff_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            binding = Path("config/research_profiles/native_geography_bindings_v1.json")
            paths = [Path(os.environ[key]) for key in _VARS]
            receipt = review_native_locations(binding, *paths, target / "first.json")
            review_native_locations(binding, *paths, target / "second.json")
            self.assertEqual((target / "first.json").read_bytes(), (target / "second.json").read_bytes())
            rows = {r["case_id"]: r for r in receipt["cases"]}
            self.assertEqual(receipt["status"], "PASS")
            self.assertEqual(receipt["project_count"], 93)
            self.assertEqual(receipt["formal_coordinates_added"], 0)
            self.assertEqual(receipt["formal_infrastructure_indicators_added"], 0)
            self.assertTrue(all(r["issuer_context"]["temporal_decision"]["status"] == "ELIGIBLE" for r in rows.values()))
            self.assertTrue(all(r["document_temporality"]["reason"] == "PRE_CUTOFF_PUBLIC_EVIDENCE_MISSING" for r in rows.values()))
            self.assertTrue(all(r["feature_effective_date"] is None for r in rows.values()))
            self.assertEqual(rows["koppamurra-mindep-11871"]["geometry"]["coordinates"], [140.9244556, -37.1999813])
            self.assertEqual(rows["franklyn-mindep-10098"]["compatibility"]["status"], "NOT_COMPARABLE")
            self.assertIsNone(rows["nolans-modat-2641"]["datum"])
            self.assertIsNone(rows["dubbo-toongi-locality"]["geometry"])
            changed = json.loads(paths[2].read_bytes())
            changed["cutoff"] = "2026-11-29"
            different = target / "modified.json"
            different.write_text(json.dumps(changed))
            with self.assertRaisesRegex(IntegrityError, "exact separate"):
                review_native_locations(binding, *paths[:2], different, paths[3], target / "should-not-exist.json")

    def test_wrong_original_hash_isolated_from_other_government_sources(self):
        binding = Path("config/research_profiles/native_geography_bindings_v1.json")
        paths = [Path(os.environ[key]) for key in _VARS]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            copied = target / "sources"
            shutil.copytree(paths[3], copied)
            corrupt = copied / "objects" / "e4dab91a51b9e97c8a0d7b51c4268f04c86934f159f97be536472b91c936ceca"
            corrupt.write_bytes(corrupt.read_bytes() + b"\n")
            receipt = review_native_locations(binding, *paths[:3], copied, target / "result.json")
            self.assertEqual(receipt["status"], "FAIL")
            rows = {r["case_id"]: r["status"] for r in receipt["cases"]}
            self.assertEqual(rows.pop("koppamurra-mindep-11871"), "FAIL")
            self.assertEqual(set(rows.values()), {"REVIEWED_CANDIDATE"})
