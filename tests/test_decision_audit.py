"""Approved supplemental selections, version isolation and fixed/expanded cohort removal."""
from decimal import Decimal, localcontext
import json
from types import SimpleNamespace
import unittest

from au_ree_v3.contracts import ContractViolation
from au_ree_v3.fresh_decision import POLICY_V4, load_policy
from au_ree_v3.research_decision import decision_audit, rebuild_decisions, supplementary_eligible
from au_ree_v3.store import Store
import test_research_decision
from test_fresh_decision import PROJECT_IDS


class DecisionAudit(unittest.TestCase):
    def setUp(self):
        self.policy = load_policy(POLICY_V4)
        self.base = test_research_decision.DecisionProjection()
        self.base.setUp()

    def test_unselected_approximation_and_reserve_are_not_resource_selections(self):
        from au_ree_v3.decision_audit import source_probe

        grade = SimpleNamespace(raw=SimpleNamespace(raw_unit="ppm", raw_value="1,338"),
                                anchor=SimpleNamespace(quote="Grade 1,338 ppm", page=2))
        ore = SimpleNamespace(raw=SimpleNamespace(raw_unit="Mt", raw_value="682"))
        result = source_probe(["Approximately 910 kilo-tonnes of contained TREO", "Grade 1,338 ppm",
                               "Ore reserve. Contained TREO"], ore, grade)
        self.assertEqual(result["page_candidates"]["contained TREO in reserve context"], [3])
        self.assertTrue(result["grade_anchor_found"])
        lead, = result["unselected_prose_leads"]
        self.assertTrue(lead["approximate"])
        self.assertFalse(lead["point_inside"])
        self.assertEqual(lead["interval_kt"], ["911.50625", "913.52625"])
        changed = source_probe(["912,516 tonnes of contained TREO"], ore, grade)
        self.assertFalse(changed["grade_anchor_found"])
        self.assertTrue(changed["unselected_prose_leads"][0]["point_inside"])

    def test_recomputation_checks_rows_and_scenario_weights(self):
        with Store(":memory:", trusted_temporal_evidence_ids=self.base.proofs) as store:
            release_id = self.base.prepare(store)
            db = store.connection
            with store.transaction():
                rebuild_decisions(db, store=store, release_id=release_id)
            audit = decision_audit(db)
            self.assertEqual(audit["reconciliation"], {"rankings": 18, "sensitivities": 24})
            self.assertEqual(set(audit["criteria"]), set(self.policy["criteria"]))
            self.assertFalse(audit["frozen_inventory"])
            for detail in audit["experimental_removals"].values():
                self.assertEqual(detail["fixed"], detail["expanded"])
                self.assertEqual(len(detail["fixed"]), 3)
                self.assertEqual(detail["added"], [])
            for query in ("UPDATE ranking_result SET score=score+1",
                          "DELETE FROM sensitivity_result",
                          "DELETE FROM decision_lineage WHERE code='R1'",
                          "UPDATE decision_matrix SET value='123' WHERE state='COMPARABLE'",
                          "UPDATE decision_criterion SET unit='Mt' WHERE code='R1'",
                          "UPDATE decision_weight SET weight=0",
                          "DELETE FROM decision_matrix WHERE code='T1'"):
                with self.subTest(query=query), self.assertRaises(ContractViolation), store.transaction():
                    db.execute(query)
                    decision_audit(db)
                self.assertEqual(audit, decision_audit(db))

    def test_expansion_never_changes_official_support(self):
        with Store(":memory:", trusted_temporal_evidence_ids=self.base.proofs) as store:
            release_id = self.base.prepare(store, different_cutoff=True)
            db = store.connection
            with store.transaction():
                rebuild_decisions(db, store=store, release_id=release_id)
            audit = decision_audit(db)
            added = audit["experimental_removals"]["S1"]
            self.assertEqual(len(added["added"]), 1)
            self.assertEqual(added["fixed"], {})
            self.assertEqual(len(added["expanded"]), 3)
            self.assertEqual(set(added["complete"]), set(PROJECT_IDS[:2]))
            self.assertEqual(db.execute("SELECT count(*) FROM ranking_result").fetchone()[0], 0)

    def item(self, code, value, payload):
        ns = SimpleNamespace
        definition = self.policy["criteria"][code]
        return ns(
            raw=ns(original_payload=json.dumps(payload), variable=definition["variable"], status="REPORTED",
                   project_id="p", scope_id="s", raw_value=value, raw_unit=definition["unit"], observation_id="o",
                   source_sha="digest", source_key="source", anchor_id="a", event_date="2025-06-12",
                   observation_role="HISTORICAL_EVENT" if code=="D1" else "HISTORICAL_MEASUREMENT"),
            scope=ns(project_id="p", scope_id="s", name="East"), source=ns(sha256="digest", source_key="source"),
            anchor=ns(anchor_id="a", source_sha="digest", quote="The PFS was completed on 12 June 2025."),
            temporal_trace={"status": "ELIGIBLE", "decision_id": "time"},
            candidate=ns(unit=definition["unit"], value=value, observation_id="o", candidate_id="n"),
            validation=ns(comparable=True, outcome="VALIDATED", temporal_decision_id="time",
                          evidence_anchor_ids=("a", "b"), validation_id="v", candidate_id="n"),
            accepted=ns(validation_id="v", reason="approved"),
        )

    def test_project_milestone_must_be_dated_completed_and_currently_admitted(self):
        item = self.item("D1","3",{"event_date_token":"12 June 2025", "scope_label":"East",
                                   "scope_anchor_id":"b","evidence_basis":"DATED_PFS_COMPLETED"})
        self.assertTrue(supplementary_eligible("D1",item,self.policy))
        item.anchor.quote = "The PFS will be completed on 12 June 2025."
        self.assertFalse(supplementary_eligible("D1",item,self.policy))
        item.anchor.quote = "PFS was completed on 12 June 2025."
        for attr,value in (("status","SHADOW"),("event_date","2026-06-12"),
                           ("scope_id","another scope"),("observation_role","FORECAST")):
            saved = getattr(item.raw, attr)
            setattr(item.raw,attr,value)
            self.assertFalse(supplementary_eligible("D1",item,self.policy))
            setattr(item.raw,attr,saved)
        self.assertFalse(supplementary_eligible("C1",self.item("C1","3",{}),self.policy))

    def test_transparency_is_not_recovery_and_unknown_is_not_zero(self):
        reviews = {f"TD{i}":{"anchor":"a","rationale":f"proof {i}", "scope":"s","state":"DISCLOSED"}
                   for i in range(1,8)}
        reviews["TD5"]["state"] = "INSUFFICIENT"
        reviews["TD3"]["state"] = "EXPLICIT_UNKNOWN"
        payload = {"reviewed_items": reviews, "definition_version": self.policy["criteria"]["T1"]["definition_version"]}
        with localcontext() as ctx:
            ctx.prec = 34
            value = str(Decimal(600)/7)
        self.assertTrue(supplementary_eligible("T1", self.item("T1",value,payload),self.policy))
        self.assertFalse(supplementary_eligible("T1", self.item("T1","100",payload),self.policy))
        reviews["TD5"]["state"] = "UNVERIFIABLE"
        self.assertFalse(supplementary_eligible("T1", self.item("T1",value,payload),self.policy))

    def test_supplementary_approved_release_is_read_from_the_same_store(self):
        from dataclasses import replace

        from au_ree_v3.contracts import AcceptedResearchValue, Entity, EvidenceAnchor, ResourceScope
        from test_fresh_decision import _observation

        with Store(":memory:", trusted_temporal_evidence_ids=self.base.proofs) as store:
            release_id = self.base.prepare(store)
            pid = PROJECT_IDS[0]
            source, _, proof = self.base.sources[pid]
            project = store.get(Entity, pid)
            scope = store.get(ResourceScope, pid + ":scope")
            reviews = {}
            with store.transaction():
                for index in range(1, 8):
                    code = f"TD{index}"
                    evidence = EvidenceAnchor(anchor_id=code, source_key=source.source_key, source_sha=source.sha256,
                                              page=2, locator=code, quote=f"Synthetic disclosure for {code}")
                    store.add(evidence)
                    reviews[code] = {"state":"DISCLOSED", "rationale":f"verified {code}",
                                     "scope":scope.scope_id, "anchor":code}
                raw, normalized, validation = _observation(
                    project, scope, source, evidence, proof, "technical_disclosure_pct", "100", "%",
                    None, shift_composition=False,
                )
                payload = dict(reviewed_items=reviews,
                               definition_version=self.policy["criteria"]["T1"]["definition_version"])
                store.add(replace(raw, category="Technical disclosure", original_payload=payload,
                                  statement_id="disclosure study", material_basis=None))
                store.add(replace(normalized, material_basis=None))
                store.add(replace(validation, evidence_anchor_ids=tuple(reviews)))
                store.add(AcceptedResearchValue(acceptance_id="T1 review", validation_id=validation.validation_id,
                                               release_id=release_id, selection_key=normalized.candidate_id,
                                               reason="approved reviewed seven-item technical disclosure"))
                result = rebuild_decisions(store.connection, store=store, release_id=release_id)
            self.assertEqual(result["criteria"], {"R1":2,"S1":2,"T1":1})
            self.assertEqual(decision_audit(store.connection)["criteria"]["T1"]["eligible"], 1)
            self.assertEqual(result["rankings"], 18)
            self.assertEqual(store.connection.execute(
                "SELECT value,utility FROM decision_matrix WHERE code='T1' AND project_id=?", (pid,)
            ).fetchone(), ("100", 1.0))

    def test_registered_geometry_and_site_are_both_required(self):
        for code, layer in zip(("I1","I2","I3","I4"),("ROAD","RAIL","POWER_GRID","PORT"),strict=True):
            payload = dict(geometry_role="OFFICIAL_DEPOSIT_POINT", layer=layer, distance_crs="EPSG:3577",
                           complete_layer=True, measure="STRAIGHT_LINE_SPATIAL_PROXIMITY",
                           site_anchor="a",layer_anchor="b")
            self.assertTrue(supplementary_eligible(code,self.item(code,"15.2",payload),self.policy))
            for invalid in ({"layer":"other"},{"geometry_role":"REPRESENTATIVE_POINT_TENEMENT"},
                            {"complete_layer":False},{"site_anchor":"unknown"},{"distance_crs":"EPSG:4326"}):
                self.assertFalse(supplementary_eligible(code,self.item(code,"15.2",payload|invalid),self.policy))
