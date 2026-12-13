import ast
from collections import Counter
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest

from au_ree_v3.census_display import _evidence
from au_ree_v3.census_display_evidence import scoped_clay_facts
from au_ree_v3.contracts import ContractViolation, canonical_json
from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.deposit_classification import (
    ADAPTER, APPROVED_LABELS, CLAY_ROLE, POLICY_SHA, SCOPED_CLAY_VERSION, SPECULATIVE_ROLE, V2_BLOBS, V2_REF,
    deposit_description_reviews, legacy_deposit_match, load_deposit_routes, matches_reported_mineral_sands,
    matches_scoped_clay_host, registered_deposit_description, reported_geological_host,
)
from au_ree_v3.documents import PDFDocument
from au_ree_v3.fresh_research import verify_source_manifest
from au_ree_v3.project_attributes import review_attributes, validate_attribute_cell
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.sources import ContentStore


ROOT = Path(__file__).resolve().parents[1]
ROUTES = ROOT / "config/research_profiles/deposit_classification_v1.json"
READBACK = ROOT / "docs/research/deposit_classification_verification_v1.json"
BASELINE = "results/ree-project-census/coverage-locked-20261125"
EXPECTED_TYPES = {
    "AU-176852ef1348ac10d154": ("HEAVY_MINERAL_SANDS", "CONFIRMED_DEPOSIT_TYPE"),
    "AU-1c907e00c797bf8b3ce1": ("iac", CLAY_ROLE),
    "AU-447261eed0e81eae88bf": ("HEAVY_MINERAL_SANDS", "CONFIRMED_DEPOSIT_TYPE"),
    "AU-cae6c11543b0da5f840d": ("CARBONATITE_HOSTED_REO", "CONFIRMED_DEPOSIT_TYPE"),
    "AU-cc4e217a90b7123dce0a": ("IONIC_ADSORPTION_CLAY_HOSTED_REE", "CONFIRMED_DEPOSIT_TYPE"),
}


class ScopedClayHostTests(unittest.TestCase):
    def test_drill_result_can_have_a_flattened_footnote_without_claiming_adsorption(self):
        quote = "The drilling highlighted broad zones of shallow, flat-laying clay-hosted REE mineralisation1 during a prior programme."
        self.assertEqual(registered_deposit_description(quote), ("iac", APPROVED_LABELS["iac"]))
        for negative in ("No " + quote, "In a nearby district " + quote, "If " + quote,
                         quote.replace("highlighted", "will test"), quote.replace("1 during", "1234 during"),
                         quote.replace("clay-hosted", "clay-bearing")):
            self.assertIsNone(registered_deposit_description(negative))

    RESOURCE_QUOTE = (
        "The Mineral Resource estimate JORC (2012) of the Example Project comprises 10 Mt of "
        "Inferred Resources at the clay hosted Rare Earth Element (REE) deposits (Table 1)."
    )

    def test_reported_host_preserves_clay_and_geology_row_roles(self):
        clay = "The mineralisation is hosted in weathered residual saprolitic clays derived from the rocks of the Example Zone."
        self.assertEqual(reported_geological_host(clay), "iac")
        self.assertIsNone(reported_geological_host(clay.replace("is hosted", "could be hosted")))
        self.assertIsNone(reported_geological_host(clay.replace("The mineralisation", "Comparable mineralisation")))
        sand = "• WIM style, fine-grained heavy mineral sand deposit within the Loxton Sand."
        self.assertIsNone(reported_geological_host(sand))
        self.assertEqual(reported_geological_host(sand, jorc_commentary=True), "HEAVY_MINERAL_SANDS")

    def test_mineral_sand_classification_requires_a_direct_claim(self):
        host = "The zircon and rare earth minerals (REM) of the Example deposit are hosted in HMS deposits."
        expansion = "heavy mineral sands (HMS)"
        self.assertTrue(matches_reported_mineral_sands(host, "HEAVY_MINERAL_SANDS", expansion))
        self.assertFalse(matches_reported_mineral_sands(host, "HEAVY_MINERAL_SANDS"))
        self.assertFalse(matches_reported_mineral_sands(host, "HEAVY_MINERAL_SANDS", "unknown host (HMS)"))
        statement = "The deposit is a continuous, strandline-type mineral sands placer deposit."
        self.assertTrue(matches_reported_mineral_sands(statement, "placer"))
        self.assertFalse(matches_reported_mineral_sands("Another project: " + statement, "placer"))
        self.assertFalse(matches_reported_mineral_sands(statement.replace("is a", "might be a"), "placer"))
        self.assertFalse(matches_reported_mineral_sands(
            "Heavy mineral sand deposits occur regionally.", "HEAVY_MINERAL_SANDS", expansion))

    def test_mineral_sand_style_in_issuer_prose_needs_named_assemblage(self):
        source = ("The Example deposit is a traditional mineral sands deposit. Located in western Example State, "
                  "the deposit has significant zircon and rutile assemblages.")
        self.assertTrue(matches_reported_mineral_sands(source, "HEAVY_MINERAL_SANDS"))
        self.assertFalse(matches_reported_mineral_sands(source.split(".")[0] + ".", "HEAVY_MINERAL_SANDS"))
        self.assertFalse(matches_reported_mineral_sands(source.replace("zircon and rutile", "other"), "HEAVY_MINERAL_SANDS"))
        self.assertFalse(matches_reported_mineral_sands(source, "placer"))

    def test_scope_relation_requires_affirmation(self):
        bullet = ("• Latest assays from the Example Rare Earths Project reveal new intersections including: "
                  "o 5m @ 500ppm TREO from 1m • Mineralisation is hosted in a well-developed clay profile over a "
                  "rare earth element (REE) enriched granite.")
        self.assertTrue(matches_scoped_clay_host(bullet, "Example"))
        self.assertTrue(matches_scoped_clay_host(self.RESOURCE_QUOTE, "Example"))
        for claim, scope in (
            (self.RESOURCE_QUOTE, "Other"),
            (self.RESOURCE_QUOTE.replace("clay hosted", "potential clay hosted"), "Example"),
            (self.RESOURCE_QUOTE.replace("comprises", "does not comprise"), "Example"),
            (bullet.replace("• Mineralisation", "• Neighbour project assays • Mineralisation"), "Example"),
            ("The Example Project is represented by a discovery of clay hosted rare-earths.", "Example"),
        ):
            with self.subTest(claim=claim, scope=scope):
                self.assertFalse(matches_scoped_clay_host(claim, scope))

    def test_display_requires_exact_edition_date_scope_and_issuer(self):
        sha, cutoff, pid = "1"*64, "2026-12-01", "AU-00000000000000000000"
        project = SimpleNamespace(name="Example Project", developer="Example Metals", listing_code="EXM")
        pin = {"project_id": pid, "source_sha256": sha, "scope": "Example", "page": 2,
               "quote": self.RESOURCE_QUOTE, "issuer_page": 1, "issuer_quote": "Example Metals Limited (ASX: EXM)",
               "date_token": "3 May 2024"}
        edition = {"sha256": sha, "kind": "pdf", "project_ids": [pid], "receipt_sha256": "receipt",
                   "source_key": "original", "final_url": "https://example.org/file.pdf"}
        temporal = evaluate_temporal(source_sha256=sha, cutoff=cutoff, observation_role="DOCUMENT",
                                     acquired_at="2024-05-04T00:00:00Z", publication_date="2024-05-03",
                                     evidence=(TemporalEvidence(sha, "ARCHIVED_PUBLIC_CAPTURE", "2024-05-04",
                                                                "fixed capture", "3"*64),))

        def facts(*, altered=None, source=edition, decision=temporal):
            row = {**pin, **(altered or {})}
            document = PDFDocument(sha, ("3 May 2024\n" + pin["issuer_quote"], self.RESOURCE_QUOTE), "fixture")
            cas = SimpleNamespace(read=lambda _: canonical_json({"schema": SCOPED_CLAY_VERSION, "records": [row]}))
            survey = SimpleNamespace(cas=cas, document=lambda _: document)
            return list(scoped_clay_facts({"scoped_clay_plan_sha256": "plan"}, {pid: [source]}, {pid: project},
                                         survey, {"receipt": decision}, cutoff))

        _, value, proof, _ = facts()[0]
        self.assertEqual(value, APPROVED_LABELS["iac"])
        self.assertEqual((proof["sha256"], proof["page"], proof["quote"]), (sha, 2, self.RESOURCE_QUOTE))
        self.assertTrue(proof["metadata"]["display_only"])
        self.assertFalse(facts(altered={"scope": "Other"}))
        self.assertFalse(facts(altered={"date_token": "4 May 2024"}))
        self.assertFalse(facts(altered={"issuer_quote": "Other Metals Limited (ASX: EXM)"}))
        self.assertFalse(facts(source={**edition, "publication_date": "2024-05-02"}))
        self.assertFalse(facts(source={**edition, "sha256": "2"*64}))
        self.assertFalse(facts(decision=None))


def historical_comparison(repository):
    """Execute the pinned V2 function against the exact archived cells and decisions."""
    def blob(path):
        return subprocess.check_output(
            ["git", "--no-lazy-fetch", "-C", str(repository), "show", f"{V2_REF}:{path}"],
        )

    def rows(path):
        return csv.DictReader(io.StringIO(blob(path).decode("utf-8-sig")))

    verified = {path: blob(path) for path in V2_BLOBS}
    if any(sha256(data).hexdigest() != V2_BLOBS[path] for path, data in verified.items()):
        raise AssertionError("V2 compatibility oracle source digest mismatch")
    module = ast.Module([], [])
    for path, name in (("src/au_ree_v2/census.py", "summary_deposit_fields"),
                       ("src/au_ree_v2/census_policy.py", "summary_decision")):
        module.body.append(next(node for node in ast.parse(verified[path]).body if getattr(node, "name", None) == name))
    namespace = {"canonical": canonical_json}
    exec(compile(module, "<verified V2 deposit functions>", "exec"), namespace)
    oracle = namespace["summary_deposit_fields"]
    decision = namespace["summary_decision"]
    rules = {key: row["value"] for key, row in json.loads(verified["config/summary_rules.json"])["parameters"].items()}
    decisions = json.loads(verified["config/researcher_rule_decisions.json"])["decisions"]
    config = json.loads(ROUTES.read_bytes())
    native_rules = {key: value["value"] for key, value in config["v2_parameters"].items()}
    if any(native_rules[key] != rules[key] for key in native_rules):
        raise AssertionError("Versioned V3 vocabulary differs from the pinned V2 values")
    projects = {
        "AU-" + sha256(canonical_json([p.get("entity_namespace", "project_registry_v1"), str(p["id"])]).encode())
        .hexdigest()[:20]: p for p in json.loads(blob("data/claims.json"))["projects"]
    }
    scope = {row["project_id"] for row in config["cases"]}
    traces = {(r["project_id"], r["column"]): r for r in rows(f"{BASELINE}/field_provenance.csv")
              if r["project_id"] in scope and r["column"] in {"礦床型態", "礦床型態代碼", "礦石蘊藏量_Mt"}}
    cells = {r["專案ID"]: r for r in rows(f"{BASELINE}/REE project census.csv") if r["專案ID"] in scope}
    if set(cells) != scope:
        raise AssertionError("Archived 27 D6 Census cell inventory differs")
    result = []
    for project in sorted(scope):
        row = cells[project]
        attributes = [{**a, "obs_id": a.get("attribute_id", "historical-oracle")}
                      for a in projects[project].get("attributes", ())]
        host = next((a for a in attributes if a.get("deposit_host_review")), None)
        trace = {key: value for key, value in traces.items() if key[0] == project and value["source_sha256"]}
        ore = trace.get((project, "礦石蘊藏量_Mt"), {})
        native = trace.get((project, "礦床型態"))
        match = legacy_deposit_match(
            row["礦床型態"], project, native_rules,
            host_review={**host["deposit_host_review"], "scope": host.get("scope"),
                         "source_sha256": host["source_sha256"]} if host else None,
            selected_ore_sha=ore.get("source_sha256"),
        )
        if match and (native or host) and decision(decisions, match["rule"]) and (
                not match["potential_decision_required"] or decision(decisions, rules["deposit_rules"]["potential"])):
            port = (match["code"], match["rule"], match["qualifier"] or "")
        else:
            port = None
        replayed = []
        oracle({**row, "礦床型態代碼": ""}, trace, attributes, rules, decisions, lambda *item: replayed.append(item))
        old = replayed[0] if replayed else None
        expected = (old[1], old[4], json.loads(old[5])["qualifier"]) if old else None
        result.append({"project_id": project, "historical_code": row["礦床型態代碼"],
                       "historical_cell_method": trace.get((project, "礦床型態代碼"), {}).get("method"),
                       "replayed": expected, "ported": port})
    return result


class DepositClassificationTests(unittest.TestCase):
    def test_supplemental_cases_preserve_fixed_deposit_authority(self):
        config = json.loads(ROUTES.read_bytes())
        pin = config["source_manifest_sha256"]
        original = load_deposit_routes(json.dumps(config), pin)
        new = {**config["cases"][0], "case_id": "additional-scoped-original"}
        config["supplemental_cases"] = [new]
        extra = load_deposit_routes(json.dumps(config), pin)
        self.assertEqual(extra[:-1], original)
        self.assertEqual(extra[-1][1]["case_id"], new["case_id"])
        config["supplemental_cases"].append(config["cases"][0])
        with self.assertRaisesRegex(ContractViolation, "repeat a bound case identity"):
            load_deposit_routes(json.dumps(config), pin)

    def test_parameter_pins_and_fixed_original_diagnostic_scope(self):
        data = ROUTES.read_bytes()
        config = json.loads(data)
        cases = load_deposit_routes(data, config["source_manifest_sha256"])
        self.assertEqual(Counter(binding["baseline_reason"] for _, binding in cases), {
            "HOST_DESCRIPTION_REQUIRES_APPROVED_NAMED_DEPOSIT_CLASSIFICATION": 11,
            "EXPLORATION_MODEL_OR_TARGET_NOT_CONFIRMED_DEPOSIT_TYPE": 9,
            "ORIGINAL_WORDING_DOES_NOT_ASSERT_APPROVED_DEPOSIT_TYPE": 7,
        })
        config["v2_parameters"]["deposit_clays"]["value"].append("may be clay")
        with self.assertRaises(ContractViolation):
            load_deposit_routes(json.dumps(config), config["source_manifest_sha256"])
        with self.assertRaises(ContractViolation):
            load_deposit_routes(data, "0" * 64)

    def test_confirmed_clay_rule_order_and_exploration_potential_gate(self):
        config = json.loads(ROUTES.read_bytes())
        rules = {key: row["value"] for key, row in config["v2_parameters"].items()}
        host = {"selected_mre_required": True, "evidence_level": "EXPLORATION_MODEL_ONLY",
                "code": "iac", "host_style": "CLAY_HOSTED_REE", "scope": "drill area", "source_sha256": "a" * 64}
        direct = legacy_deposit_match("CLAY HOSTED", "ordinary", rules, host_review=host)
        self.assertEqual((direct["code"], direct["qualifier"], direct["potential_decision_required"]),
                         ("iac", "IONIC_NOT_CONFIRMED", False))
        self.assertIsNone(legacy_deposit_match("unaligned qualifier", "ordinary", rules, host_review=host))
        reviewed = legacy_deposit_match("unaligned qualifier", "ordinary", rules, host_review=host,
                                        selected_ore_sha=host["source_sha256"])
        self.assertTrue(reviewed["potential_decision_required"])

    @unittest.skipUnless(os.getenv("AU_REE_D6_V2_ROOT"), "requires exact read-only V2 Git objects")
    def test_equivalent_to_pinned_v2_vocabulary_decisions_and_order(self):
        result = historical_comparison(Path(os.environ["AU_REE_D6_V2_ROOT"]))
        self.assertEqual(len(result), 27)
        self.assertTrue(any(row["replayed"] for row in result))
        self.assertTrue(all(row["replayed"] == row["ported"] for row in result), result)

    @unittest.skipUnless(all(os.getenv(name) for name in ("AU_REE_D6_PROFILE", "AU_REE_D6_SOURCE_MANIFEST", "AU_REE_D6_CAS")),
                         "requires original bound source manifest and content store")
    def test_exact_project_sources_validate_five_and_keep_models_in_review(self):
        settings = load_profile(Path(os.environ["AU_REE_D6_PROFILE"]))
        registry = load_registry(settings.registry_path)
        raw = Path(os.environ["AU_REE_D6_SOURCE_MANIFEST"]).read_bytes()
        manifest, assets = json.loads(raw), Path(os.environ["AU_REE_D6_CAS"])
        source = verify_source_manifest(settings, manifest, registry, ContentStore(assets))
        self.assertEqual(source["status"], "PASS")
        cells, receipt = review_attributes(settings, registry, manifest, sha256(raw).hexdigest(), source, assets, "1" * 64)
        rows = [row for row in receipt["cases"] if row.get("adapter") == ADAPTER]
        self.assertEqual(len(rows), 27)
        self.assertEqual(receipt["deposit_classification_policy_sha256"], POLICY_SHA)
        actual = {row["project_id"]: (row["assertion"]["controlled_term"], row["assertion"]["role"])
                  for row in rows if row["selection"]}
        self.assertEqual(actual, EXPECTED_TYPES)
        projections = {(project, field): cell for (project, field), cell in cells.items()
                       if cell["rules_sha256"] == POLICY_SHA}
        self.assertEqual(set(projections), {(project, field) for project in actual
                                            for field in ("deposit_type", "deposit_type_code")})
        for (project, field), cell in projections.items():
            validate_attribute_cell({**cell, "project_id": project, "column_id": field})
            code = EXPECTED_TYPES[project][0]
            self.assertEqual(cell["value"], code if field == "deposit_type_code" else APPROVED_LABELS[code])
        captures = set(source["verified_capture_sha256"])
        editions = {e["receipt_sha256"]: e for e in manifest["editions"] if e["receipt_sha256"] in captures}
        descriptions = deposit_description_reviews({"attribute_assessments": receipt}, editions)
        self.assertEqual(len(descriptions), 22)
        self.assertTrue(all(_evidence(row, review=True) for row in descriptions))
        self.assertEqual(sum(row["data_role"] == SPECULATIVE_ROLE for row in descriptions), 12)
        self.assertTrue(all(row["project_id"] not in actual for row in descriptions))
        yangibana = next(row for row in descriptions if row["source_sha256"] ==
                        "99233befa81a1e193848122f00dfaa25079d0b2adbc2f19ef96326ca63c38f2a")
        self.assertEqual(yangibana["reason"], "NARROWER_REPORT_SCOPE_THAN_CENSUS_PROJECT")
        self.assertEqual(receipt["mcda_inputs_added"], 0)
        locked = json.loads(READBACK.read_bytes())
        self.assertEqual(locked["source_manifest_sha256"], sha256(raw).hexdigest())
        self.assertEqual(locked["input_sha256"], sha256(ROUTES.read_bytes()).hexdigest())
        self.assertEqual(locked["method_sha256"], POLICY_SHA)
        self.assertEqual({row["project_id"]: (row["reason"], [a["anchor_id"] for a in
                          row.get("evidence", row.get("review_evidence", ()))]) for row in rows},
                         {row["project_id"]: (row["difference_or_adoption_reason"],
                          [a["anchor_id"] for a in row["original_anchors"]]) for row in locked["cases"]})
