"""Verify separate official point data and the fixed issuer production oracle."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile
import unittest
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from au_ree_v3.census_metadata import prepare_census_metadata
from au_ree_v3.forecast import forecast_display_facts, review_production_forecasts
from au_ree_v3.official_geography import (_point_index, government_point_cells, review_government_dataset_points,
                                         review_official_point_candidates)
from au_ree_v3.registry import load_registry
from au_ree_v3.sources import ContentStore, IntegrityError, validate_edition_proofs


ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "config/research_profiles"
ORACLE = ROOT / "tests/fixtures/production_forecast_context_oracle_v1.json"
GOVERNMENT_FIXTURE = ROOT / "tests/fixtures/government_point_expansion_v1.zip"


@unittest.skipUnless(all(os.environ.get(key) for key in ("AU_REE_R78_OTHER_MANIFEST", "AU_REE_R78_OTHER_CAS")),
                     "exact Census original context source attachments required")
class ExactCensusSourceContextTest(unittest.TestCase):
    def test_attribution_keeps_capture_locator_and_annual_material_isolation(self):
        manifest_path, assets = map(Path, (os.environ["AU_REE_R78_OTHER_MANIFEST"], os.environ["AU_REE_R78_OTHER_CAS"]))
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes)
        receipt = {"verified_capture_sha256": [row["receipt_sha256"] for row in manifest["editions"]]}
        base = PROFILES / "au_ree_2026-11-28.json"
        with tempfile.TemporaryDirectory() as folder:
            profile = Path(folder) / "profile.json"
            definition = json.loads(base.read_bytes())
            for pin in definition["inputs"].values():
                shutil.copyfile(PROFILES / pin["path"], Path(folder) / pin["path"])
            names = PROFILES / "census_source_attributions_v1.json"
            shutil.copyfile(names, Path(folder) / names.name)
            definition["inputs"]["census_source_attributions"] = {
                "path": names.name, "sha256": sha256(names.read_bytes()).hexdigest(),
            }
            profile.write_text(json.dumps(definition), encoding="utf-8")
            arguments = {"source_manifest_sha256": sha256(manifest_bytes).hexdigest(), "attribute_assets": assets}
            legacy = prepare_census_metadata(base, manifest, receipt, **arguments)
            augmented = prepare_census_metadata(profile, manifest, receipt, **arguments)
            source_heading, = (row["display_name"] for row in legacy.policy.rows if row["column_id"] == "source_name")
            names = {key: evidence for key, evidence in augmented.cells.items()
                     if key[1] == source_heading and key not in legacy.cells}
            self.assertEqual(len(names), 16)
            self.assertEqual({key: value for key, value in augmented.cells.items() if key not in names}, legacy.cells)
            for row in names.values():
                anchor = json.loads(row["metadata_evidence"])["source_attribution"]
                self.assertEqual((row["source_sha256"], row["physical_page"]), (anchor["source_sha"], anchor["page"]))
                self.assertEqual((row["anchor_id"], anchor["role"]), (anchor["anchor_id"], "DOCUMENT_SOURCE_ATTRIBUTION"))
                self.assertIn(row["value"], anchor["quote"])

            forecasts = json.loads((PROFILES / "production_forecast_bindings_v7.json").read_bytes())
            forecasts["source_manifest_sha256"] = arguments["source_manifest_sha256"]
            forecast_path = Path(folder) / "forecasts.json"
            forecast_path.write_text(json.dumps(forecasts), encoding="utf-8")
            facts = forecast_display_facts(base, manifest_path, assets, forecast_path,
                                           oracle_path=ROOT / "tests/fixtures/production_forecast_context_oracle_v4.json")
            rates = {fact.value: fact for fact in facts if fact.field_id == "forecast_annual_rate_as_reported"}
            self.assertEqual((len(facts), len(rates)), (51, 17))
            self.assertEqual(rates["4 ktpa"].context["material_basis"], "RARE_EARTH_CONCENTRATE")
            self.assertEqual(rates["990 t pa"].context["chemical_basis"], "NDPR_AS_REPORTED")
            self.assertEqual(rates["3,041 tpa"].context["chemical_basis"], "UNKNOWN_CONTEXT")
            self.assertEqual(rates["8,524 tpa"].context["chemical_basis"], "TREO")
            self.assertEqual((rates["3,645 tpa"].context["material_basis"], rates["3,645 tpa"].context["chemical_basis"]),
                             ("MREC", "TREO"))
            self.assertEqual(rates["about 7,100 tonnes per annum"].context["material_basis"],
                             "RARE_EARTH_ELEMENT_CONCENTRATE")

    @unittest.skipUnless(all(os.environ.get(key) for key in (
        "AU_REE_R78_OTHER_GEO_MANIFEST", "AU_REE_R78_OTHER_GEO_CAS",
    )), "exact Department of Mines and issuer title attachments required")
    def test_government_title_group_projection_preserves_existing_coordinates(self):
        originals = ("AU_REE_R78_OTHER_MANIFEST", "AU_REE_R78_OTHER_CAS", "government_point_dataset_bindings_v2.json")
        expanded = ("AU_REE_R78_OTHER_GEO_MANIFEST", "AU_REE_R78_OTHER_GEO_CAS", "government_point_dataset_bindings_v3.json")
        registry = load_registry(PROFILES / "project_registry_2026-11-28.json")
        projections = []
        for manifest_key, cas_key, bindings in (originals, expanded):
            source = Path(os.environ[manifest_key]).read_bytes()
            geography = review_government_dataset_points(
                PROFILES / bindings, json.loads(source), sha256(source).hexdigest(),
                Path(os.environ[cas_key]), registry, "0" * 64,
            )
            projections.append(government_point_cells(geography))
        before, after = projections
        expected = {
            "AU-3eaa906d8230334ef698": ("-30.720061", "118.055329"),
            "AU-e50ba6a268ea89226495": ("-26.780201", "122.179158"),
            "AU-e6d859a831ed5954b440": ("-31.952753", "122.277355"),
        }
        self.assertEqual((len(before), len(after)), (24, 30))
        self.assertEqual({key: after[key] for key in before}, before)
        for project, pair in expected.items():
            for column, value in zip(("latitude", "longitude"), pair, strict=True):
                row = after[project, column]
                self.assertEqual((row["value"], row["value_origin"], row["comparable"]),
                                 (value, "REPRESENTATIVE_POINT_TENEMENT", "NO"))


class NativePointSchemaTest(unittest.TestCase):
    def test_comparison_ignores_release_ids_only_with_exact_scientific_content(self):
        rebound = runpy.run_path(str(ROOT / "tools/verify_context_expansion.py"))["_rebound_record"]
        before = {"release_id": "a" * 64, "selection_id": "b" * 64, "observation_id": "c" * 64,
                  "scope_id": "d" * 64, "source_sha256": "e" * 64, "value": "279.3"}
        after = {**before, "release_id": "f" * 64, "selection_id": "0" * 64}
        expected = rebound(before, before["release_id"])
        self.assertEqual(expected, rebound(after, after["release_id"]))
        for field, value in (("value", "279.4"), ("scope_id", "1" * 64), ("observation_id", "2" * 64),
                             ("source_sha256", "3" * 64), ("release_id", "4" * 64)):
            with self.subTest(field=field):
                self.assertNotEqual(expected, rebound({**after, field: value}, after["release_id"]))

    def test_point_role_is_never_inferred_from_an_invalid_crs_or_geometry(self):
        fixture = {"type": "FeatureCollection", "crs": {"properties": {"name": "urn:ogc:def:crs:EPSG::4283"}},
                   "numberMatched": 1, "features": [{"properties": {"ENO": 99},
                                                    "geometry": {"type": "Point", "coordinates": [122, -29]}}]}
        self.assertEqual(set(_point_index(fixture, "GA_OZMIN")), {99})
        for kind in ("projection", "geometry type", "coverage"):
            modified = deepcopy(fixture)
            if kind == "projection":
                modified["crs"]["properties"]["name"] = "arbitrary:4283"
            elif kind == "geometry type":
                modified["features"][0]["geometry"]["type"] = "MultiPoint"
            else:
                modified["numberMatched"] = 2
            with self.subTest(kind=kind), self.assertRaises(IntegrityError):
                _point_index(modified, "GA_OZMIN")


    def test_actual_government_responses_and_captures_replay_offline(self):
        with tempfile.TemporaryDirectory() as folder, ZipFile(GOVERNMENT_FIXTURE) as archive:
            root = Path(folder)
            archive.extractall(root)
            manifest_bytes = (root / "source_manifest.json").read_bytes()
            expected = json.loads((PROFILES / "official_geography_bindings_v1.json").read_bytes())
            self.assertEqual(sha256(manifest_bytes).hexdigest(), expected["expanded_manifest_sha256"])
            manifest = json.loads(manifest_bytes)
            store = ContentStore(root)
            for edition in manifest["editions"]:
                self.assertTrue(validate_edition_proofs(store, edition, ZoneInfo(manifest["timezone"])))
            ozmin, = (edition for edition in manifest["editions"] if edition["source_key"] == "ga-ozmin-mt-weld")
            points = _point_index(json.loads(store.read(ozmin["sha256"])), "GA_OZMIN")
        attributes, geometry = points[763335]
        self.assertEqual((attributes["OTHER_ID"], attributes["ACCURACY_M"], attributes["CLASS"], geometry["type"]),
                         ("S0237005", 5, "mineral deposit", "Point"))


@unittest.skipUnless(all(os.environ.get(key) for key in (
    "AU_REE_CONTEXT_FIXED_MANIFEST", "AU_REE_CONTEXT_FIXED_CAS", "AU_REE_CONTEXT_EXPANDED_MANIFEST",
    "AU_REE_CONTEXT_EXPANDED_CAS",
)), "fixed and separately expanded exact source assets required")
class ExactContextExpansionTest(unittest.TestCase):
    def test_independent_origin_readback_refuses_accuracy_date_crs_and_role_leakage(self):
        verify = runpy.run_path(str(ROOT / "tools/verify_context_expansion.py"))["verify_government_origins"]
        fixed = tuple(Path(os.environ[key]) for key in ("AU_REE_CONTEXT_FIXED_MANIFEST", "AU_REE_CONTEXT_FIXED_CAS"))
        expanded = tuple(Path(os.environ[key]) for key in ("AU_REE_CONTEXT_EXPANDED_MANIFEST", "AU_REE_CONTEXT_EXPANDED_CAS"))
        report = review_official_point_candidates(PROFILES / "official_geography_bindings_v1.json", *fixed, *expanded)
        review = verify(report, *expanded, *fixed)
        self.assertEqual((review["review_candidates"], review["rejected_controls"], review["native_rows"]), (8, 3, 91))
        self.assertEqual(review["representative_origins"], 0)
        self.assertEqual(review["cases"]["mt-weld-cld-mine"]["known_temporal_metadata_fields"], ["extract_da"])
        self.assertTrue(all(value["distance_km"] is None and value["status"] == "NOT_RUN"
                            for value in review["distance_computation"].values()))
        for field, value in (("crs", "EPSG:4283"), ("feature_effective_date", "2026-11-26"),
                             ("raw_role", "Deposit"), ("precision", {"positional_accuracy_m": 5})):
            with self.subTest(field=field):
                corrupted = deepcopy(report)
                target, = (row for row in corrupted["cases"] if row["case_id"] == "mt-weld-cld-mine")
                target[field] = value
                with self.assertRaisesRegex(ValueError, "Independent original government"):
                    verify(corrupted, *expanded, *fixed)

    def test_government_shape_role_and_precision_remain_shadow(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = review_official_point_candidates(
                PROFILES / "official_geography_bindings_v1.json",
                Path(os.environ["AU_REE_CONTEXT_FIXED_MANIFEST"]), Path(os.environ["AU_REE_CONTEXT_FIXED_CAS"]),
                Path(os.environ["AU_REE_CONTEXT_EXPANDED_MANIFEST"]), Path(os.environ["AU_REE_CONTEXT_EXPANDED_CAS"]),
                Path(tmp) / "geo.json",
            )
        self.assertEqual(report["status"], "PASS")
        self.assertEqual((report["expanded_unique_sha256"], report["decoded_point_rows"], len(report["cases"])), (7, 91, 11))
        self.assertEqual((report["formal_census"], report["formal_infrastructure"]), (0, 0))
        results = {row["case_id"]: row for row in report["cases"]}
        mine = results["mt-weld-cld-mine"]
        self.assertEqual(mine["location_role"], "OFFICIAL_MINE_POINT")
        self.assertEqual(mine["crs"], "EPSG:7844")
        self.assertEqual(mine["project_link"]["role"], "ISSUER_PROJECT_AND_DISTINCTIVE_SUBSITE_LINK")
        self.assertIsNone(mine["precision"]["positional_accuracy_m"])
        self.assertIsNone(mine["feature_effective_date"])
        self.assertEqual(mine["infrastructure_compatibility"]["status"], "INSUFFICIENT_CONTEXT")
        point = results["mt-weld-resource-group-ga"]
        self.assertEqual((point["location_role"], point["precision"]["positional_accuracy_m"]),
                         ("OFFICIAL_DEPOSIT_POINT", 5))
        self.assertEqual(report["cross_authority_relations"][0]["verdict"], "CROSS_AUTHORITY_ROLE_MISMATCH")
        for name in ("mt-weld-gold-homonym-wa", "mt-weld-road-wa", "jupiter-prospect-wa"):
            with self.subTest(control=name):
                self.assertEqual(results[name]["proposed_site_use"], "REJECTED")
        for name in ("mt-weld-road-wa", "jupiter-prospect-wa"):
            self.assertEqual(results[name]["infrastructure_compatibility"]["status"], "NOT_COMPARABLE")

    def test_tampered_government_body_cannot_supply_a_point(self):
        manifest_path = Path(os.environ["AU_REE_CONTEXT_EXPANDED_MANIFEST"])
        manifest = json.loads(manifest_path.read_bytes())
        point, = [row for row in manifest["editions"] if row["source_key"] == "ga-ozmin-mt-weld"]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            replica = folder / "expanded-store"
            shutil.copytree(os.environ["AU_REE_CONTEXT_EXPANDED_CAS"], replica)
            (replica / "objects" / point["sha256"]).write_bytes(b"changed response")
            report = review_official_point_candidates(
                PROFILES / "official_geography_bindings_v1.json",
                Path(os.environ["AU_REE_CONTEXT_FIXED_MANIFEST"]), Path(os.environ["AU_REE_CONTEXT_FIXED_CAS"]),
                manifest_path, replica, folder / "geo.json",
            )
        self.assertEqual(report["status"], "FAIL")
        results = {row["case_id"]: row for row in report["cases"]}
        corrupt = results["mt-weld-resource-group-ga"]
        self.assertEqual(corrupt["state"], "SCIENTIFIC_CONFLICT")
        self.assertNotIn("geometry", corrupt)
        self.assertEqual(results["mt-weld-cld-mine"]["state"], "SHADOW")
        self.assertEqual(report["formal_census"], 0)

    def test_independent_actual_forecast_oracle_checks_annual_material_basis_and_dates(self):
        verify = runpy.run_path(str(ROOT / "tools/verify_context_expansion.py"))["verify_forecast_context"]
        sources, assets = map(Path, (os.environ["AU_REE_CONTEXT_FIXED_MANIFEST"], os.environ["AU_REE_CONTEXT_FIXED_CAS"]))
        with tempfile.TemporaryDirectory() as tmp:
            production = review_production_forecasts(
                PROFILES / "au_ree_2026-11-28.json", sources, assets, PROFILES / "production_forecast_bindings_v1.json",
                Path(tmp) / "production.json",
            )
        receipt = verify(production, sources, assets, ORACLE)
        self.assertEqual(receipt["status"], "PASS")
        self.assertEqual([(item["amount"], item["role"], item["material"]) for item in receipt["cases"]], [
            ("8,300", "FORECAST", "MREC"), ("9,300", "ENGINEERING_PLAN", "MREC"),
            ("29,000", "FORECAST", "FLOTATION_CONCENTRATE"),
        ])
        production["cases"][0]["raw_observation"]["raw_value"] = "9,300"
        with self.assertRaisesRegex(ValueError, "forecast quantity"):
            verify(production, sources, assets, ORACLE)
