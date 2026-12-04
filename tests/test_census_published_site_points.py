from copy import deepcopy
from decimal import Decimal
from json import loads
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from au_ree_v3.census_published_site_points import (
    published_mine_site_geography, reconcile_reported_mine_position,
)
from au_ree_v3.documents import PDFDocument
from au_ree_v3.official_geography import validate_government_point_cell


PROFILE = Path(__file__).resolve().parents[1] / "config/research_profiles/census_published_mine_site_points_v1.json"
TRANSFORMED = (Decimal("133.240084608943"), Decimal("-22.5816768608374"))


class PublishedMineSitePointTests(TestCase):
    def setUp(self):
        self.profile = loads(PROFILE.read_bytes())
        self.pin, = self.profile["bindings"]

    def test_reported_pair_preserves_source_precision_and_requires_mine_and_grid(self):
        quote, grid = self.pin["site"]["quote"], self.pin["grid"]["quote"]
        with patch("au_ree_v3.census_published_site_points.transform_site_to_wgs84", return_value=TRANSFORMED) as transform:
            site, crs, metres, degrees, point = reconcile_reported_mine_position(quote, grid)
            transform.assert_called_once_with("319070", "7501720", "EPSG:28353")
            self.assertEqual((site, crs), ("Nolans Bore Mine Site", "EPSG:28353"))
            self.assertEqual(metres, ("319070", "7501720"))
            self.assertEqual(degrees, ["133° 14’ 24”", "22° 34’ 54”"])
            self.assertEqual(point, ["133.2401", "-22.5817"])
            with self.assertRaisesRegex(ValueError, "declared CRS"):
                reconcile_reported_mine_position(quote.replace("Mine Site", "Prospect"), grid)
            with self.assertRaisesRegex(ValueError, "disagree"):
                reconcile_reported_mine_position(quote.replace("133° 14’ 24”", "134° 14’ 24”"), grid)

    def test_display_contract_rejects_later_publication_conflicting_copy_and_existing_points(self):
        pin = self.pin
        pages = [""] * 13
        for name in ("site", "grid", "edition", "dossier_scope", "grid_scope"):
            passages = pin[name]
            pages[passages["page"]-1] += passages["quote"] + "\n"
        document = PDFDocument(pin["pdf"]["sha256"], tuple(pages), "fixture")
        assessment = PDFDocument(pin["assessment"]["sha256"], ("", "timeline"), "fixture")
        cache = SimpleNamespace(pdf=lambda _, digest: document if digest == document.source_sha256 else assessment)
        survey = SimpleNamespace(cache=cache, cas=None)
        project_id = pin["project_id"]
        registry = {project_id: SimpleNamespace(project_id=project_id, name="Nolans Project")}
        witness = SimpleNamespace(to_dict=lambda: {"page": 2, "role": "PUBLICATION_DATE"})
        chronology = ("2016-05-27", "2022-08-03", witness)

        def review(edition=self.profile, cutoff="2026-12-01", projects=None):
            def capture(record, _, mime):
                return {"at": "2026-12-04T00:00:00Z"}, record["sha256"].encode()
            with (
                patch("au_ree_v3.census_published_site_points._capture", side_effect=capture),
                patch("au_ree_v3.census_published_site_points._public_dossier", return_value=chronology),
                patch("au_ree_v3.census_published_site_points.transform_site_to_wgs84", return_value=TRANSFORMED),
            ):
                return published_mine_site_geography(edition, registry, survey, cutoff, projects or {})["cells"]

        latitude = next(row for row in review() if row["column_id"] == "latitude")
        validate_government_point_cell(latitude)
        self.assertEqual(latitude["value"], "-22.5817")
        self.assertEqual(latitude["comparable"], "NO")
        self.assertEqual(latitude["geometry_role"], "OFFICIAL_MINE_POINT")
        site_only = {key: self.profile[key] for key in ("schema", "bindings")}
        self.assertEqual(review(edition=site_only), review())
        self.assertEqual(review(cutoff="2022-08-02"), [])
        self.assertEqual(review(projects={project_id: {"entries": {"coordinates": ["already verified"]}}}), [])
        changed = deepcopy(self.profile)
        changed["bindings"][0]["publisher_copy"]["sha256"] = "0" * 64
        self.assertEqual(review(edition=changed), [])
