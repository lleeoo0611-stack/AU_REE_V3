"""Independent graph use gates on the real Store schema."""
from pathlib import Path
import tempfile
import unittest

from au_ree_v3.knowledge import index_facts
from au_ree_v3.research_graph import (
    anchor, document, edge, evidence_audit, fact, insert, node, supported_edition,
)
from au_ree_v3.sources import ContentStore
from au_ree_v3.store import Store


def panel(db, second_scope, eligible=True):
    node(db, "p", "Project", "Hill Project")
    node(db, "s", "ResourceStatement")
    anchors = []
    for digest, scope in (("a"*64, "east"), ("b"*64, second_scope)):
        document(db, digest, integrity="EXACT_SHA")
        aid = anchor(db, digest, 4, "table 2", "inferred ore")
        anchors.append(aid)
        fact(db, "p", "ore_mt", "10", statement_id="s", status="verified",
             effective_date="2021-04-03", category="Inferred", cutoff="0.1 %",
             scope=scope, material="ore", basis="dry", anchor_id=aid)
    link = edge(db, "a"*64, "RESTATES", "b"*64, status="verified", rule="explicit edition",
                anchor_id=anchors[0], eligible=eligible,
                metadata={"project_id":"p", "statement_id":"s", "purpose":"scientific derivation"})
    insert(db, "edge_evidence", edge_id=link, anchor_id=anchors[1])


class GraphUse(unittest.TestCase):
    def test_edition_is_direct_and_scope_specific(self):
        for scope, permission, expected in (("west", True, False), ("east", False, False), ("east", True, True)):
            with self.subTest(scope=scope, permission=permission), Store(":memory:") as s, s.transaction():
                db = s.connection
                panel(db, scope, permission)
                self.assertEqual(supported_edition(db, "b"*64, "a"*64, "p", "s"), expected)
                self.assertFalse(supported_edition(db, "a"*64, "b"*64, "p", "foreign"))
                self.assertFalse(supported_edition(db, "a"*64, "b"*64, "other", "s"))
                edge(db, "b"*64, "CONFLICTS_WITH", "a"*64, status="conflict", rule="ambiguous scope")
                self.assertFalse(supported_edition(db, "a"*64, "b"*64, "p", "s"))
                self.assertEqual(evidence_audit(db)["roles"]["conflict"], 1)

    def test_point_precision_and_role_are_not_inferred(self):
        with tempfile.TemporaryDirectory() as root, Store(":memory:") as s, s.transaction():
            db = s.connection
            sha = ContentStore(Path(root)).put(b"government data")
            document(db, sha, integrity="unconfirmed")
            node(db, "p", "Project")
            proof = dict(native_id=48, native_role="Mine", project_id="p", source_sha256=sha,
                         geometry_role="OFFICIAL_MINE_POINT", project_link={"anchor":"g"},
                         coordinates=["142", "-34"], precision="6 decimal places", display_only=True)
            aid = anchor(db, sha, locator="feature=48", metadata=proof)
            for role in ("GOVERNMENT_SITE_POINT", "REPRESENTATIVE_POINT_TENEMENT"):
                fact(db, "p", "coordinates", "-34,142", anchor_id=aid,
                     metadata=dict(crs="EPSG:4326", geometry_role=role, coordinates=["-34", "142"]))
            self.assertEqual(evidence_audit(db)["sites"]["exact_original"], 0)
            entry = evidence_audit(db, cas=Path(root))
            self.assertEqual(entry["sites"]["roles"], {"OFFICIAL_MINE_POINT":1, "REPRESENTATIVE_POINT_TENEMENT":1})
            self.assertEqual(entry["sites"]["exact_original"], 2)
            self.assertEqual(entry["sites"]["blockers"]["positional_precision"], 2)
            self.assertEqual(entry["sites"]["site_candidates"], 0)
            self.assertEqual(entry["sites"].pop("offline_replay"), {"original hash checked":2})
            self.assertEqual(len(entry["sites"].pop("replay_digest")), 64)
            self.assertEqual(entry, evidence_audit(db))

    def test_anchored_alias_and_title_avoid_assignment_by_proximity(self):
        with Store(":memory:") as s, s.transaction():
            db = s.connection
            sha = document(db, "c"*64, integrity="EXACT_SHA")
            node(db, "p", "Project", "Hill Rare Earths Project")
            for text in ("Lake Project (formerly Hill)", "Forest Project (formerly River)"):
                aid = anchor(db, sha, 1, "summary", text)
                fact(db, "p", "text", text, anchor_id=aid)
            for title in ("E 70/147", "E 70/14"):
                aid = anchor(db, sha, 2, "table", "Company acquired E70/147")
                fact(db, "p", "tenements", title, anchor_id=aid)
            index_facts(db)
            self.assertEqual(index_facts(db), 0)
            self.assertEqual(db.execute("SELECT alias FROM node_alias").fetchall(), [("Lake Project",)])
            self.assertEqual(db.execute("SELECT count(*) FROM graph_edge WHERE relation='PART_OF'").fetchone(), (1,))
            self.assertIsNone(db.execute("SELECT 1 FROM graph_edge WHERE relation='OWNS' OR eligible").fetchone())

    def test_native_layer_replay_checks_identity_and_axes(self):
        import json
        from unittest.mock import patch
        from au_ree_v3.official_geography import replay_feature_witness

        geom = {"x": 132.75, "y": -22.45}
        raw = json.dumps({"geometryType": "esriGeometryPoint", "spatialReference": {"wkid": 4283},
                          "features": [{"attributes": {"objectid": 123, "projectname": "Hill",
                                                       "status": "Mineral deposit"}, "geometry": geom}]})
        witness = dict(projectname="Hill", role="OFFICIAL_DEPOSIT_POINT", native_crs="EPSG:4283",
                       native_geometry=geom)
        with patch("au_ree_v3.official_geography.transform_site_to_wgs84", return_value=(132, -22)):
            for identifier, args, expected in (("123", witness, "native identity"),
                                                ("124", witness, "feature identity mismatch"),
                                                ("123", dict(witness, role="OFFICIAL_MINE_POINT"), "native role mismatch"),
                                                ("123", dict(witness, projectname="River"), "name mismatch"),
                                                ("123", dict(witness, native_geometry={"x": -22.45, "y": 132.75}),
                                                 "native geometry mismatch")):
                value = replay_feature_witness(raw, "feature=" + identifier, json.dumps(args), "132", "-22")
                self.assertTrue(value.startswith(expected), value)
