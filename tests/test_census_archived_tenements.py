"""An exact official archive can support a new display-only title link."""

from copy import deepcopy
from datetime import UTC
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_published_site_points import recovered_tenement_geography
from au_ree_v3.documents import DocumentError
from au_ree_v3.geography import _tenement_layer_edition, review_tenement_representatives

SOURCE = "a" * 64
CAPTURE = "b" * 64
INTAKE = "c" * 64
PLAN = "d" * 64
ISSUER = "e" * 64
PROJECT = "AU-00000000000000000001"
OFFICIAL = ("https://warsydprdstadasc.blob.core.windows.net/downloads/dasc/Dynamic/Tenements/"
            "CurrentTenements_shp.zip")
ARCHIVE = "https://web.archive.org/web/20250727065548id_/" + OFFICIAL
MANIFEST = {"cutoff": "2026-12-01", "timezone": "Asia/Taipei", "editions": []}
BINDING = {"project_id": PROJECT, "licences": ["E 45/4266"], "layer_sha256": SOURCE,
           "statewide_archive_capture_sha256": CAPTURE, "issuer_sha256": ISSUER}


def archive_spec():
    return {"schema": "wa-tenement-evidence-v1", "bindings": [BINDING], "cutoff": MANIFEST["cutoff"],
            "timezone": MANIFEST["timezone"], "layers": {SOURCE: "EPSG:4283"}, "unbound_projects": {}}


class ArchivedTenementTests(unittest.TestCase):
    def test_statewide_lookup_requires_the_pinned_archive_and_literal_capture(self):
        edition = {"kind": "zip", "receipt_sha256": CAPTURE, "url": ARCHIVE, "final_url": ARCHIVE,
                   "project_ids": ["different scope"]}
        self.assertIs(_tenement_layer_edition(BINDING, {SOURCE: [edition]}, UTC), edition)
        for candidate in ({**edition, "receipt_sha256": INTAKE}, {**edition, "final_url": OFFICIAL},
                          {**edition, "url": OFFICIAL, "final_url": OFFICIAL}, {**edition, "kind": "pdf"}):
            with self.subTest(candidate=candidate), self.assertRaises(DocumentError):
                _tenement_layer_edition(BINDING, {SOURCE: [candidate]}, UTC)
        with self.assertRaises(DocumentError):
            _tenement_layer_edition(BINDING, {SOURCE: [edition, edition]}, UTC)

    def test_preview_keeps_an_existing_point_before_adding_an_archive_point(self):
        plan = {"schema": "census-archived-tenement-plan-v1", "bindings": archive_spec(),
                "intake_sha256s": [INTAKE]}
        receipt = {"schema": "public-source-intake-receipt-v1", "entries": [
            {"status": "FETCHED", "url": ARCHIVE,
             "response": {"http_status": 200, "final_url": ARCHIVE, "sha256": SOURCE}}]}
        data = {PLAN: json.dumps(plan), INTAKE: json.dumps(receipt)}
        store = SimpleNamespace(read=data.__getitem__)
        bundle = {"archived_tenement_plan_sha256": PLAN}
        projects = {PROJECT: {"entries": {"coordinates": [{"value": "existing point"}]}}}
        with (patch("au_ree_v3.census_published_site_points.verify_intake_objects"),
              patch("au_ree_v3.census_published_site_points.review_tenement_representatives", return_value=({}, {})) as review):
            self.assertEqual(recovered_tenement_geography(bundle, MANIFEST, store, None, projects), {"cells": []})
            self.assertEqual(review.call_args.args[-2], {PROJECT})

    def test_additional_bindings_keep_previous_archive_selection_identity(self):
        plan = {"schema": "census-archived-tenement-plan-v1", "bindings": archive_spec(), "intake_sha256s": []}
        extra = {**BINDING, "project_id": "AU-00000000000000000002"}
        store = SimpleNamespace(read=lambda _: json.dumps(plan))
        calls = []

        def review(spec, manifest, editions, content, registry, occupied, release_id):
            calls.append((spec["bindings"], set(occupied), release_id))
            return ({PROJECT: "old point"} if release_id == PLAN else {extra["project_id"]: "new point"}), {}

        with (patch("au_ree_v3.census_published_site_points._recovered_tenement_intakes", return_value={SOURCE}),
              patch("au_ree_v3.census_published_site_points.review_tenement_representatives", side_effect=review),
              patch("au_ree_v3.census_published_site_points.government_point_cells", return_value={}) as cells):
            recovered_tenement_geography({"archived_tenement_plan_sha256": PLAN}, MANIFEST, store, None, {},
                                         additional=[extra])
        self.assertEqual(calls[0], ([BINDING], set(), PLAN))
        self.assertEqual(calls[1][:2], ([extra], {PROJECT}))
        self.assertNotEqual(calls[1][2], PLAN)
        self.assertEqual(cells.call_args.args[0]["selected"], {PROJECT: "old point", extra["project_id"]: "new point"})

    def test_statewide_archive_binding_cannot_expand_to_an_interstate_project(self):
        registry = SimpleNamespace(projects=[SimpleNamespace(project_id=PROJECT, state="Queensland")])
        dummy = SimpleNamespace(read=lambda _: b"archive")
        with (patch("au_ree_v3.geography._read_layer"),
              patch("au_ree_v3.geography._tenement_version_dictionary"),
              patch("au_ree_v3.geography._tenement_group") as verify):
            selected, receipt = review_tenement_representatives(
                deepcopy(archive_spec()), MANIFEST, {}, dummy, registry, set(), "preview",
            )
        verify.assert_not_called()
        self.assertFalse(selected)
        self.assertEqual(receipt["cases"][0]["state"], "BLOCKED")
