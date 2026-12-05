"""Replay exact forecast and official location evidence under the display-only contract."""

from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from zipfile import ZipFile

from au_ree_v3.census_display import display_csv, display_document, load_display_columns, verify_display_document
from au_ree_v3.census_display_recovery import planned_production_dates
from au_ree_v3.census_forecast_display import reported_shipment_anchor
from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.documents import PDFDocument
from au_ree_v3.forecast import forecast_display_facts, review_captured_production_scenario, verify_forecast_context
from au_ree_v3.official_geography import official_geography_evidence
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.sources import HttpResult, IntegrityError, SCHEMA as SOURCE_SCHEMA

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "config/research_profiles"
PROFILE = PROFILES / "au_ree_2026-11-28.json"
FIXTURES = ROOT / "tests/fixtures"


@unittest.skipUnless(all(os.environ.get(key) for key in ("AU_REE_CONTEXT_FIXED_MANIFEST", "AU_REE_CONTEXT_FIXED_CAS")),
                     "fixed exact source manifest and CAS required")
class CensusContextDisplayTest(unittest.TestCase):
    def test_issuer_rates_and_government_proofs_join_without_authorizing_site_values(self):
        sources, assets = map(Path, (os.environ["AU_REE_CONTEXT_FIXED_MANIFEST"], os.environ["AU_REE_CONTEXT_FIXED_CAS"]))
        forecasts = forecast_display_facts(PROFILE, sources, assets, PROFILES / "production_forecast_bindings_v1.json",
                                           oracle_path=FIXTURES / "production_forecast_context_oracle_v1.json")
        with tempfile.TemporaryDirectory() as folder, ZipFile(FIXTURES / "government_point_expansion_v1.zip") as package:
            expanded = Path(folder)
            package.extractall(expanded)
            reviews = official_geography_evidence(PROFILES / "official_geography_bindings_v1.json", sources, assets,
                                                  expanded / "source_manifest.json", expanded)
        fields = load_display_columns(PROFILES / "census_display_columns_v2.json")
        projects = tuple(row.project_id for row in load_registry(load_profile(PROFILE).registry_path).projects)
        release_id = "a" * 64
        display = display_document(release_id=release_id, columns=fields, project_ids=projects, facts=forecasts,
                                   review_only=reviews)
        verification = verify_display_document(display, display_csv(display), release_id=release_id, project_ids=projects)
        self.assertEqual(verification, display)
        rates = [fact for fact in forecasts if fact.field_id == "forecast_annual_rate_as_reported"]
        self.assertEqual([(fact.raw_token, fact.raw_unit, fact.data_role) for fact in rates], [
            ("8,300", "tonnes per annum", "FORECAST"), ("9,300", "tonnes per annum", "ENGINEERING_PLAN"),
            ("29,000", "wet tonnes per annum", "FORECAST"),
        ])
        self.assertTrue(all(fact.raw_token in fact.quote for fact in forecasts))
        self.assertEqual(len(forecasts), 9)
        self.assertEqual(len({(fact.project_id, fact.field_id) for fact in forecasts}), 6)
        self.assertNotEqual(rates[0].subject_id, rates[1].subject_id)
        self.assertEqual(len(display["review_only"]), 8)
        self.assertTrue(all(item["publication_date"] == "" and item["state"] == "SHADOW"
                            and item["context"]["feature_effective_date"] == "UNKNOWN_CONTEXT"
                            and item["context"]["capture_date"] == "2026-11-28"
                            and "coordinates" not in item["context"] for item in reviews))
        self.assertEqual({item["context"]["native_role"] for item in reviews
                          if "cross_authority_comparison" in item["context"]}, {"mineral deposit", "Mine"})

    def test_unregistered_period_oracle_cannot_supply_display_context(self):
        sources, assets = map(Path, (os.environ["AU_REE_CONTEXT_FIXED_MANIFEST"], os.environ["AU_REE_CONTEXT_FIXED_CAS"]))
        with tempfile.TemporaryDirectory() as folder:
            oracle = Path(folder) / "wrong.json"
            original = json.loads((FIXTURES / "production_forecast_context_oracle_v1.json").read_bytes())
            original["cases"][0]["period"] = "CURRENT_ANNUAL_PRODUCTION"
            oracle.write_text(json.dumps(original))
            with self.assertRaisesRegex(ValueError, "registered independent native context oracle"):
                forecast_display_facts(PROFILE, sources, assets, PROFILES / "production_forecast_bindings_v1.json",
                                       oracle_path=oracle)

    def test_ndpr_issuer_study_rates_preserve_product_period_and_prior_display(self):
        sources, assets = map(Path, (os.environ["AU_REE_CONTEXT_FIXED_MANIFEST"], os.environ["AU_REE_CONTEXT_FIXED_CAS"]))
        old = forecast_display_facts(PROFILE, sources, assets, PROFILES / "production_forecast_bindings_v1.json",
                                     oracle_path=FIXTURES / "production_forecast_context_oracle_v1.json")
        expanded = forecast_display_facts(PROFILE, sources, assets, PROFILES / "production_forecast_bindings_v2.json",
                                          oracle_path=FIXTURES / "production_forecast_context_oracle_v2.json")
        self.assertEqual(expanded[:len(old)], old)
        new = expanded[len(old):]
        rates = [fact for fact in new if fact.field_id == "forecast_annual_rate_as_reported"]
        self.assertEqual([(fact.raw_token, fact.raw_unit, fact.context["period"]) for fact in rates], [
            ("4,357", "tonnes per annum", "ANNUAL_AVERAGE_AFTER_THREE_YEAR_RAMP_UP_EXCLUDING_PARTIAL_FINAL_YEAR"),
            ("1,157", "tpa", "ANNUAL_TARGET_YEARS_3_15"),
            ("1,037", "tpa", "LIFE_OF_MINE_ANNUAL_TARGET"),
        ])
        self.assertEqual(len({fact.subject_id for fact in rates}), 3)
        self.assertEqual(len({(fact.project_id, fact.field_id) for fact in new}), 6)
        self.assertTrue(all(fact.data_role == "FORECAST" and fact.context["material_basis"] == "NDPR_OXIDE"
                            and fact.raw_token in fact.quote for fact in new))
        dubbo_product = [fact for fact in new if fact.field_id == "forecast_product_and_basis"
                         and fact.project_id == "AU-2cfeb25aefee0c4f95fb"]
        self.assertTrue(all("PDF page 17" in fact.locator and "1,157 1,037" in fact.quote for fact in dubbo_product))

    def test_original_rate_cannot_authorize_a_different_study_title(self):
        sources, assets = map(Path, (os.environ["AU_REE_CONTEXT_FIXED_MANIFEST"], os.environ["AU_REE_CONTEXT_FIXED_CAS"]))
        with tempfile.TemporaryDirectory() as folder:
            bindings = Path(folder) / "wrong.json"
            altered = json.loads((PROFILES / "production_forecast_bindings_v2.json").read_bytes())
            row = next(row for row in altered["cases"] if row["case_id"] == "nolans-dfs-average-ndpr-oxide")
            row["study"] = "Nolans Bankable Feasibility Study (2025)"
            bindings.write_text(json.dumps(altered))
            with self.assertRaisesRegex(ValueError, "Original forecast project, study, scenario or edition disagrees"):
                forecast_display_facts(PROFILE, sources, assets, bindings,
                                       oracle_path=FIXTURES / "production_forecast_context_oracle_v2.json")


class ProductionScheduleDisplayTest(unittest.TestCase):
    def test_shipment_requires_matching_material_and_outbound_destination(self):
        product = "Heavy mineral concentrate (HMC)"
        quote = "The HMC is transported by freight to Example Port for further processing"
        annual = {"page": 1, "quote": f"Once operational, the project will produce up to 10 tonnes per year of {product}"}
        shipment = {"page": 1, "quote": quote}
        edition = {"source_key": "issuer-guide"}
        document = PDFDocument("a" * 64, (quote,), "synthetic")
        self.assertEqual(reported_shipment_anchor(document, edition, shipment, annual, product).quote, quote)
        self.assertIsNone(reported_shipment_anchor(document, edition, {**shipment, "page": 2}, annual, product))
        self.assertIsNone(reported_shipment_anchor(document, edition, shipment, annual, "Rare earth carbonate (MREC)"))
        self.assertIsNone(reported_shipment_anchor(document, edition, {
            **shipment, "quote": quote.replace("Example Port", "the on-site pilot plant"),
        }, annual, product))
        self.assertIsNone(reported_shipment_anchor(document, edition, shipment, annual,
                                                   "Magnet rare earth oxides (MREO)"))

    def test_only_one_explicit_start_window_within_a_scoped_study(self):
        source = "a" * 64
        receipt = "b" * 64
        edition = {"sha256": source, "project_ids": ["one"], "receipt_sha256": receipt,
                   "final_url": "https://issuer.example/study.pdf"}
        temporal = SimpleNamespace(status="ELIGIBLE", decision_id="forecast-fixture")
        annual = {"evidence": {"sha256": source}, "scope": "Example DFS (2025)", "statement_date": "2025-02-01"}

        def facts(text, source_edition=edition):
            survey = SimpleNamespace(pages=lambda _: (text,))
            return list(planned_production_dates([annual], {source: source_edition}, survey, {receipt: temporal}))
        self.assertFalse(facts("First production shipped in Q4 2028"))
        self.assertFalse(facts("Processing commencement expected in Q3 2028"))
        self.assertFalse(facts("First production planned for the second half of 2026\nFirst production expected in 2029"))
        self.assertFalse(facts("First production expected in Q4 2028\nFirst production expected in 2029"))
        self.assertFalse(facts("First production expected in Q4 2028", {**edition, "project_ids": ["one", "two"]}))
        token, scope, day, proof = facts("First production expected in Q4 2028")[0]
        self.assertEqual((token, scope, day, proof["metadata"]["role"]),
                         ("Q4 2028", "Example DFS (2025)", "2025-02-01", "ENGINEERING_PLAN"))
        clause = "First production planned for the second half of 2026"
        (token, _, _, proof), = facts(clause)
        self.assertEqual((token, proof["quote"]), ("the second half of 2026", clause))
        deadline = "Permitting under way. Targeting first production by 2029 when\ndemand for Example improves."
        (token, _, _, proof), = facts(deadline)
        self.assertEqual((token, proof["quote"], proof["metadata"]["trigger"]),
                         ("by 2029", deadline.replace("\n", " "), "Targeting first production by 2029"))
        self.assertEqual(proof["locator"], "PDF page 1, lines 1-2")
        self.assertFalse(facts("The company is not targeting first production by 2029."))
        self.assertFalse(facts("Targeting first ore by 2029."))
        self.assertFalse(facts("Targeting first production by 2029 for an unrelated deposit. Example is a different asset."))
        self.assertFalse(facts("Targeting first production by 2029/2030 for Example."))
        self.assertFalse(facts(f"{deadline}\nFirst production expected in 2028"))

        for window in ("2029–2030", "Q4 2028 to Q1 2029", "2029/2030"):
            with self.subTest(window=window):
                (token, _, _, proof), = facts(f"First production expected in {window}")
                self.assertEqual(token, window)
                self.assertTrue(proof["quote"].endswith(window))
                (token, _, _, _), = facts(f"{window} (start of production)")
                self.assertEqual(token, window)

        for incomplete in ("2029–30", "2029–", "2029 or 2030", "2029 to FY30"):
            with self.subTest(incomplete=incomplete):
                self.assertFalse(facts(f"First production expected in {incomplete}"))

        self.assertFalse(facts("Operations begin: 2029–2030"))
        self.assertFalse(facts("Commissioning expected in 2028"))
        self.assertFalse(facts("2029 or 2030 (start of production)"))
        self.assertFalse(facts("FY2029 to 2030 (start of production)"))
        self.assertFalse(facts("2030 (start of production) and beyond."))
        self.assertFalse(facts("Broker forecast consensus from 2030 (start of production)."))

    def test_base_case_requires_the_same_forecast_product_and_first_output_clause(self):
        source, receipt = "a" * 64, "b" * 64
        edition = {"sha256": source, "project_ids": ["one"], "receipt_sha256": receipt,
                   "final_url": "https://issuer.example/study.pdf"}
        temporal = SimpleNamespace(status="ELIGIBLE", decision_id="forecast-fixture")
        model = {"scenario": "BASE_CASE_LIFE_OF_MINE_AVERAGE", "product_basis": "CONTAINED_TREO_IN_MREC"}
        annual = {"evidence": {"sha256": source}, "scope": "Example Scoping Study", "statement_date": "2025-02-01"}
        quote = ("The Base Case financial model assumes construction commencing in 2030 and first MREC production\n"
                 "and sales commencing in 2032. Processing ramps up afterward.")

        def facts(text, context=model):
            survey = SimpleNamespace(pages=lambda _: (text,))
            return list(planned_production_dates([{**annual, "context": context}], {source: edition},
                                                 survey, {receipt: temporal}))

        (token, scope, day, proof), = facts(quote)
        self.assertEqual((token, scope, day), ("2032", annual["scope"], annual["statement_date"]))
        self.assertEqual(proof["quote"], quote.replace("\n", " ").split(". Processing")[0] + ".")
        self.assertEqual(proof["locator"], "PDF page 1, lines 1-2")
        self.assertFalse(facts(quote, {**model, "product_basis": "CONTAINED_TREO_IN_MREO"}))
        self.assertFalse(facts(quote, {**model, "scenario": "NOMINAL_PROCESSING_CAPACITY"}))
        self.assertFalse(facts(quote.replace("production\nand sales", "commissioning")))
        self.assertFalse(facts(quote.replace("in 2032.", "in 2032 or 2033.")))
        self.assertFalse(facts(quote + "\nFirst production expected in 2033"))
        temporal.status = "BLOCKED"
        self.assertFalse(facts(quote))

    def test_archived_heavy_mineral_limit_retains_qualifier_and_cutoff(self):
        sha = "a" * 64
        edition = {"source_key": "issuer-guide", "sha256": sha, "acquired_at": "2026-11-09T01:00:00Z",
                   "reacquired_at": None, "edition_id": "b" * 64, "url": "https://issuer.example/guide.pdf"}
        exact = TemporalEvidence(sha, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-09", "archive", "c" * 64)
        anchor = "Example Project design at the Example deposit"
        claim = "Once operational, the project will produce up to 280,000 tonnes per year of heavy mineral concentrate (HMC)"

        def review(clause, cutoff, proofs=(exact,)):
            binding = {"scenario": "REPORTED_ANNUAL_HMC_LIMIT", "role": "ENGINEERING_PLAN", "study": "Example Guide",
                       "project_id": "example", "project_identity": {"marker": "Example", "page": 1, "quote": anchor},
                       "statement": {"page": 1, "quote": clause, "scope_quote": anchor}}
            document = PDFDocument(sha, (anchor + "\n" + clause,), "synthetic")
            return review_captured_production_scenario(document, edition, binding, proofs, cutoff, "Example Project")

        checked = review(claim, "2026-12-01")
        self.assertEqual((checked["status"], checked["raw_observation"]["raw_value"]), ("VERIFIED_SHADOW", "280,000"))
        self.assertEqual(checked["scenario_context"]["precision_qualifier"], "up to")
        self.assertIsNone(checked["scenario_context"]["study_publication_date"])
        self.assertIsNone(checked["scenario_context"]["chemical_basis"])
        self.assertEqual(review(claim, "2026-11-08")["status"], "CANDIDATE")
        self.assertEqual(review(claim, "2026-12-01", ())["status"], "CANDIDATE")
        self.assertEqual(review(claim.replace("up to", "an average of"), "2026-12-01")["status"], "REJECTED")
        self.assertEqual(review(claim.replace("heavy mineral concentrate (HMC)", "contained TREO"), "2026-12-01")["status"],
                         "REJECTED")


class ForecastAvailabilityTest(unittest.TestCase):
    def test_pinned_unavailable_originals_remain_blocked_and_digest_conflicts_fail(self):
        oracle = FIXTURES / "production_forecast_context_oracle_v4.json"
        spec = json.loads(oracle.read_bytes())
        inputs = (*spec["cases"], spec["negative"])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = root / "sources.json"
            manifest.write_text("{}")
            result = {
                "source_manifest_sha256": sha256(manifest.read_bytes()).hexdigest(),
                "cases": [{**row, "status": "SOURCE_UNAVAILABLE", "reason": "SOURCE_OR_PROOF_BYTES_UNAVAILABLE"}
                          for row in inputs],
            }
            with self.assertRaisesRegex(ValueError, "did not qualify"):
                verify_forecast_context(result, manifest, root, oracle)
            pins = frozenset(row["source_sha256"] for row in inputs)
            partial = verify_forecast_context(result, manifest, root, oracle, deferred_originals=pins)
            self.assertEqual(partial["status"], "BLOCKED")
            self.assertEqual(partial["cases"], [])
            self.assertEqual(partial["deferred_cases"], [row["case_id"] for row in inputs])
            result["cases"][0].update(status="SCIENTIFIC_CONFLICT", reason="SOURCE_OR_PROOF_DIGEST_MISMATCH")
            with self.assertRaisesRegex(ValueError, "did not qualify"):
                verify_forecast_context(result, manifest, root, oracle, deferred_originals=pins)


class EditionRecoveryTest(unittest.TestCase):
    def test_exact_bytes_are_required_and_tampered_capture_cannot_replay(self):
        functions = runpy.run_path(str(ROOT / "tools/recover_source_editions.py"))
        captured = {"exact": b"%PDF-1.4\nexact", "different": b"%PDF-1.4\ndistinct", "late": b"%PDF-1.4\nlate"}
        project = load_registry(load_profile(PROFILE).registry_path).projects[0].project_id
        base_url = "https://example.edu/"
        now = {"exact": "2026-11-28T13:00:00+00:00", "different": "2026-11-28T13:00:00+00:00",
               "late": "2026-11-28T17:00:00+00:00"}

        def fetcher(url, method, timeout, max_bytes):
            key = url.removeprefix(base_url)
            return HttpResult("FETCHED", url, now[key], 200, "application/pdf", captured[key])

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            profile = load_profile(PROFILE)
            fixed = {"schema": SOURCE_SCHEMA, "profile_id": profile.profile_id, "cutoff": "2026-11-28",
                     "timezone": "Asia/Taipei", "projects": [{"project_id": project}],
                     "editions": [{"sha256": f"{index:064x}"} for index in range(144)]}
            fixed_manifest = root / "fixed.json"
            fixed_manifest.write_text(json.dumps(fixed))
            bindings = root / "bindings.json"
            cases = [{"case_id": key, "project_id": project, "kind": "pdf",
                      "expected_sha256": sha256((b"historical" if key == "different" else captured[key])).hexdigest(),
                      "routes": [{"url": base_url + key, "publisher": "Public research document"}]}
                     for key in captured]
            bindings.write_text(json.dumps({"schema": functions["SCHEMA"], "cases": cases,
                                            "fixed_manifest_sha256": sha256(fixed_manifest.read_bytes()).hexdigest()}))
            paths = dict(profile_path=PROFILE, fixed_manifest=fixed_manifest, bindings=bindings,
                         store=root / "cas", out=root / "new")
            result = functions["recover_public_editions"](**paths, fetcher=fetcher)
            self.assertEqual([row["result"] for row in result["cases"]],
                             ["RECOVERED_EXACT", "SOURCE_UNAVAILABLE", "SOURCE_AFTER_CUTOFF"])
            self.assertEqual(result["cases"][1]["attempts"][0]["disposition"], "DISTINCT_EDITION_ONLY")
            self.assertEqual(functions["verify_recovered_editions"](**paths)["exact_requested_editions_recovered"], 1)
            (paths["store"] / "objects" / cases[0]["expected_sha256"]).write_bytes(b"changed")
            with self.assertRaises(IntegrityError):
                functions["verify_recovered_editions"](**paths)

    def test_new_versions_preserve_native_identity_and_never_count_as_historical_recovery(self):
        functions = runpy.run_path(str(ROOT / "tools/recover_source_editions.py"))
        body = b"%PDF-1.4\nnew public statement"
        url = "https://example.edu/statement.pdf"
        profile = load_profile(PROFILE)
        project = load_registry(profile.registry_path).projects[0].project_id
        case = {"case_id": "native-assay", "project_id": project, "kind": "pdf", "native_namespace": "PUBLISHER_REPORT",
                "native_id": "NATIVE-1", "access_basis": "PUBLIC_ANONYMOUS",
                "routes": [{"url": url, "publisher": "Public Scientific Publisher"}]}
        fixed = {"schema": SOURCE_SCHEMA, "profile_id": profile.profile_id, "cutoff": "2026-11-28",
                 "timezone": "Asia/Taipei", "projects": [{"project_id": project}],
                 "editions": [{"sha256": f"{index:064x}"} for index in range(144)]}

        def fetcher(locator, method, timeout, max_bytes):
            self.assertEqual((locator, method), (url, "GET"))
            return HttpResult("FETCHED", url, "2026-11-28T13:00:00+00:00", 200, "application/pdf", body)

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixed_manifest, bindings = root / "fixed.json", root / "bindings.json"
            fixed_manifest.write_text(json.dumps(fixed))
            frozen_sha = sha256(fixed_manifest.read_bytes()).hexdigest()
            bindings.write_text(json.dumps({"schema": functions["VERSION_SCHEMA"], "cases": [case],
                                            "fixed_manifest_sha256": frozen_sha}))
            paths = dict(profile_path=PROFILE, fixed_manifest=fixed_manifest, bindings=bindings,
                         store=root / "cas", out=root / "new")
            acquired = functions["recover_public_editions"](**paths, fetcher=fetcher)
            result = functions["verify_recovered_editions"](**paths)
            self.assertEqual(json.loads(json.dumps(acquired)), result)
            self.assertEqual(result["exact_requested_editions_recovered"], 0)
            self.assertEqual(result["cases"][0]["result"], "NEW_PUBLIC_EDITION")
            self.assertEqual(sha256(fixed_manifest.read_bytes()).hexdigest(), frozen_sha)
            expansion = json.loads((paths["out"] / "source_manifest.json").read_bytes())
            native, = expansion["native_route_bindings"]
            self.assertEqual((native["native_namespace"], native["native_id"], native["scope_status"]),
                             ("PUBLISHER_REPORT", "NATIVE-1", "PROJECT_AND_STATEMENT_REVIEW_REQUIRED"))
            self.assertEqual(native["source_sha256"], sha256(body).hexdigest())

    def test_historical_gap_input_requires_the_exact_prior_diagnostic(self):
        diagnostic = runpy.run_path(str(ROOT / "tools/census_v2_coverage_diagnostic.py"))
        classify = diagnostic["_historical_gap_type"]
        self.assertEqual(classify("總TREO蘊藏量_kt", "SOURCE_REPORTED"), "resource")
        self.assertEqual(classify("總TREO蘊藏量_kt", "ORE_MT_X_GRADE_PERCENT_X_10"), "resource_formula")
        self.assertEqual(classify("Dy2O3_氧化鏑_kt", "SOURCE_REPORTED"), "composition")
        self.assertEqual(classify("經度", "REVIEWED_OFFICIAL_PROJECT_FEATURE"), "location")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            altered = root / "altered.csv"
            altered.write_text("project_id,column\nfiction,經度\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "exact 1,396-slot diagnostic"):
                diagnostic["historical_source_gaps"](root, altered, root / "missing-manifest", root / "out")

    def test_after_cutoff_reacquisition_reuses_verified_proof_only_for_identical_bytes(self):
        tools = runpy.run_path(str(ROOT / "tools/recover_source_editions.py"))
        profile = load_profile(PROFILE)
        project = load_registry(profile.registry_path).projects[0].project_id
        original = b"%PDF-1.4\nknown archival bytes"
        replacement = b"%PDF-1.4\na distinct public edition"
        website = "https://example.edu/"

        def case(label):
            return {"case_id": label, "project_id": project, "kind": "pdf", "native_namespace": "ISSUER_REPORT",
                    "native_id": label, "access_basis": "PUBLIC_ANONYMOUS",
                    "routes": [{"url": website + label, "publisher": "Public issuer"}]}

        def early(url, method, timeout, max_bytes):
            return HttpResult("FETCHED", url, "2026-11-28T15:59:00+00:00", 200, "application/pdf", original)

        def late(url, method, timeout, max_bytes):
            return HttpResult("FETCHED", url, "2026-11-28T16:01:00+00:00", 200, "application/pdf",
                              original if url.endswith("same-edition") else replacement)

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixed = {"schema": SOURCE_SCHEMA, "profile_id": profile.profile_id, "cutoff": "2026-11-28",
                     "timezone": "Asia/Taipei", "projects": [{"project_id": project}],
                     "editions": [{"sha256": f"{index:064x}"} for index in range(144)]}
            fixed_path = root / "fixed.json"
            fixed_path.write_text(json.dumps(fixed))
            spec = {"schema": tools["VERSION_SCHEMA"], "fixed_manifest_sha256": sha256(fixed_path.read_bytes()).hexdigest()}
            early_bindings = root / "early.json"
            early_bindings.write_text(json.dumps(spec | {"cases": [case("old-route")]}))
            old_paths = {"profile_path": PROFILE, "fixed_manifest": fixed_path, "bindings": early_bindings,
                         "store": root / "old-cas", "out": root / "old"}
            old = tools["recover_public_editions"](**old_paths, fetcher=early)
            bindings = root / "late.json"
            bindings.write_text(json.dumps(spec | {"cases": [case("same-edition"), case("distinct-edition")],
                                                   "prior_manifest_sha256": [old["expansion_manifest_sha256"]]}))
            paths = {**old_paths, "bindings": bindings, "store": root / "new-cas", "out": root / "new"}
            acquired = tools["recover_public_editions"](**paths, fetcher=late, prior_inputs=(
                (old_paths["out"] / "source_manifest.json", old_paths["store"]),))
            self.assertEqual([a["result"] for a in acquired["cases"]], ["NEW_PUBLIC_EDITION", "SOURCE_AFTER_CUTOFF"])
            known, = acquired["restored_prior_proofs"]
            self.assertEqual(known["public_on"], "2026-11-28")
            post = acquired["cases"][0]["attempts"][0]["temporal_decision"]
            self.assertEqual(post["reacquired_at"], "2026-11-28T16:01:00+00:00")
            self.assertEqual(post["earliest_proven_public_date"], "2026-11-28")
            self.assertEqual(tools["verify_recovered_editions"](**paths)["restored_prior_proofs"], [known])
            (paths["store"] / "objects" / known["capture_sha256"]).write_bytes(b"changed")
            with self.assertRaises(IntegrityError):
                tools["verify_recovered_editions"](**paths)
