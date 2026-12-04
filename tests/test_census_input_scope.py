from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import which
import unittest
from decimal import Decimal

from au_ree_v3.attribute_batches import NativeRegion
from au_ree_v3.census import COLUMNS
from au_ree_v3.census_input_diagnosis import disclosure_absence, frozen_data_gap_rows
from au_ree_v3.documents import DocumentCache, DocumentError, PDFDocument
from au_ree_v3.geography import contained_by_title
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.project_scope_evidence import (
    bind_project_section, discover_original_scope_aliases, discover_project_sections, read_scope_register, verify_registered_scope,
)
from au_ree_v3.registry import Project
from au_ree_v3.resource_statement_binding import reviewed_cited_cutoff_resource
from au_ree_v3.resource_statement_qualifiers import discover_cited_estimate_dates
from au_ree_v3.web_resource_evidence import propagate_scoped_estimate_bounds

_CONFIG = Path("config/research_profiles")
_RED = "1417f7495f8101992bd14719c42975d83eaba067b83dda56aa93187e030c9d43"


class SourceScopedInputsTest(unittest.TestCase):
    @unittest.skipUnless(which("ogrinfo"), "GDAL OGR CLI is required for exact title geometry")
    def test_site_containment_keeps_the_native_title_and_excludes_boundary_points(self):
        geometry = {"type": "Polygon", "coordinates": [
            [[120, -30], [121, -30], [121, -29], [120, -29], [120, -30]],
        ]}
        titles = ({"licence": "E 70/1234", "crs": "EPSG:4326", "geometry": geometry},)
        self.assertEqual(contained_by_title(("120.5", "-29.5"), titles), ("E 70/1234",))
        self.assertEqual(contained_by_title(("120", "-29.5"), titles), ())
        self.assertEqual(contained_by_title(("122", "-29.5"), titles), ())

    def test_date_candidates_explicitly_reference_the_resource_table(self):
        text = ("The Mineral Resource Estimate in Table 4 as at 8 October 2022 was prepared in JORC 2012. "
                "The Ore Reserve in Table 8 as at 1 November 2022 includes the pit. "
                "The Mineral Resource was published on 10 October 2022.")
        document = PDFDocument("a" * 64, (text,), "native-pdf-layout")
        result = list(discover_cited_estimate_dates(document))
        self.assertEqual(len(result), 1)
        self.assertIn("Table 4", result[0]["quote"])

    def test_frozen_worklist_is_the_exact_data_gap_population(self):
        rows = frozen_data_gap_rows(Path("docs/research"))
        self.assertEqual(len(rows), 641)
        self.assertEqual(len({(row["project_id"], row["column_id"]) for row in rows}), 641)
        self.assertEqual(sum(row["blocking_reason"] == "SOURCE_NOT_ACQUIRED" for row in rows), 32)
        listing = [row["column_id"] for row in rows
                   if row["blocking_reason"] in {"SOURCE_INDEX_UNBOUND", "NO_ISSUER_ANNOUNCEMENT"}]
        self.assertEqual(listing, ["unlisted_company"] * 26)

    def test_negative_disclosure_needs_every_page_and_a_matching_statement(self):
        pages = ("Example Project Mineral Resource Estimate", "No component breakdown in this appendix")
        original = PDFDocument("a" * 64, pages, "native-pdf-layout")
        scoped = ({"locator": "PDF page 1, line 1"},)
        species = {"ceo2": r"\b(?:CeO2|Ce2O3|cerium)\b"}
        role = ("ceo2_ppm",)
        self.assertEqual(disclosure_absence(original, scoped, role, species, readable_pages=(1,)), ())
        self.assertEqual(disclosure_absence(original, (), role, species, readable_pages=(1, 2)), ())
        self.assertEqual(disclosure_absence(original, scoped, role, species, readable_pages=(1, 2)), role)
        second = PDFDocument("b" * 64, (pages[0], "Concentrate has CeO2"), "native-pdf-layout")
        self.assertEqual(disclosure_absence(second, scoped, role, species, readable_pages=(1, 2)), ())

    def test_native_alias_discovery_requires_a_literal_renaming_and_unique_quote(self):
        source = "b" * 64
        project = Project("AU-" + "1" * 20, "North Hill Project", "WA", None, None, ())
        edition = {"project_ids": [project.project_id], "sha256": source, "source_key": "s"}
        names = [project.name]
        def aliases(text):
            document = PDFDocument(source, (text,), "native-pdf-layout")
            return list(discover_original_scope_aliases(document, edition, project, names))

        quote = "North Hill Project (formerly known as West Hill)"
        self.assertEqual([row["name"] for row in aliases(quote + ".")], ["West Hill"])
        self.assertEqual([row["name"] for row in aliases("The " + quote + ".")], ["West Hill"])
        self.assertEqual(aliases("East " + quote + "."), [])
        self.assertEqual(aliases("South Hill Project (formerly known as West Hill)."), [])
        self.assertEqual(aliases("North Hill Project (formerly proposed as West Hill)."), [])
        self.assertEqual(aliases(quote + ". " + quote), [])

    def test_section_does_not_assign_the_neighboring_deposit(self):
        text = "North Hill Project\nDeposits remain at exploration stage.\nSouth Hill Project\nScoping results were published."
        document = PDFDocument("a" * 64, (text,), "native-pdf-layout")
        kwargs = {"start": "North Hill Project", "end": "South Hill Project", "subject": "North Hill",
                  "neighboring_subjects": ("South Hill",)}
        start, claim, end = bind_project_section(document, "s", 1, quote="Deposits remain at exploration stage.", **kwargs)
        self.assertLess(start.text_span["end"], end.text_span["start"])
        self.assertEqual(claim.quote, "Deposits remain at exploration stage.")
        with self.assertRaises(DocumentError):
            bind_project_section(document, "s", 1, quote="Scoping results were published.", **kwargs)
        sections = list(discover_project_sections(document, "s", ("North Hill Project",), ("South Hill Project",)))
        self.assertEqual(len(sections), 1)
        self.assertEqual(sections[0][1]["quote"], claim.quote)

    def test_layout_section_requires_the_same_column_and_keeps_the_boundary(self):
        text = ("                         North Hill Project\n"
                "                         This drilling confirmed\n"
                "For personal use only\n"
                "                         clay-hosted mineralisation.\n"
                "                         South Hill Project\n"
                "                         Mineralisation is hosted in carbonate.\n")
        doc = PDFDocument("a" * 64, (text,), "native-pdf-layout")
        scope = {"start": "North Hill Project", "end": "South Hill Project", "subject": "North Hill",
                 "region": NativeRegion(1, 1, 6, 26)}
        quote = "This drilling confirmed clay-hosted mineralisation."
        self.assertEqual(bind_project_section(doc, "s", 1, quote=quote, **scope)[1].quote, quote)
        with self.assertRaises(DocumentError):
            bind_project_section(doc, "s", 1, quote="Mineralisation is hosted in carbonate.", **scope)

    def test_alias_requires_the_same_edition_and_original_relation(self):
        source = "b" * 64
        project = Project("AU-" + "1" * 20, "North Hill Project", "WA", None, None, ())
        document = PDFDocument(source, ("North Hill Project (formerly called West Hill).",), "native-pdf-layout")
        entry = {"source_sha256": source, "project_id": project.project_id, "physical_page": 1, "name": "West Hill",
                 "original_project_name": "North Hill Project", "quote": document.pages[0], "role": "FORMER_PROJECT_NAME"}
        edition = {"project_ids": [project.project_id], "sha256": source, "source_key": "s"}
        proof = verify_registered_scope(document, edition, project, entry, "aliases")
        self.assertEqual(proof.source_sha, source)
        self.assertNotIn("West Hill", index_scope_aliases(project))
        with self.assertRaises(DocumentError):
            verify_registered_scope(document, {**edition, "sha256": "c" * 64}, project, entry, "aliases")

    def test_registers_pin_exact_literals_and_dates(self):
        aliases = read_scope_register(_CONFIG / "project_scope_aliases_v1.json", "aliases")
        tenements = read_scope_register(_CONFIG / "project_tenement_anchors_v1.json", "tenements")
        self.assertIn("Jungle Well", {item["name"] for item in aliases})
        self.assertIn("EPM 28644", {item["name"] for item in tenements})

    def test_first_publication_proof_only_propagates_inside_the_exact_statement(self):
        identity = {"project_id": "p", "source_sha256": "s", "scope_id": "sc", "statement_id": "st",
                    "category": "inferred", "temporal_decision_id": "d"}
        proof = {"estimate_date_evidence": {"date": "2025-01-22"}, "effective_date_upper_bound": "2025-01-22",
                 "research_flags": ["ESTIMATE_DATE_UPPER_BOUND_PUBLICATION"]}
        direct = {**identity, "evidence_state": "FORMAL_DIRECT", "column_id": COLUMNS["grade"], "metadata": proof}
        same = {**identity, "evidence_state": "FORMAL_DERIVED"}
        outside = {**identity, "scope_id": "other", "evidence_state": "FORMAL_DERIVED"}
        propagate_scoped_estimate_bounds({"base": direct, "same": same, "outside": outside})
        self.assertEqual(same["metadata"], proof)
        self.assertNotIn("metadata", outside)

    def test_redlings_components_follow_the_existing_selected_800_ppm_row(self):
        if not (root := os.environ.get("AU_REE_POSITIONED_REVIEW_ASSETS")):
            self.skipTest("Pinned Redlings PDF not supplied")
        root = Path(root)
        pdf = next((path for path in (root / _RED, root / "objects" / _RED) if path.is_file()), None)
        self.assertIsNotNone(pdf, "Exact Redlings fixture is required when real fixtures are enabled")
        body = pdf.read_bytes()
        self.assertEqual(sha256(body).hexdigest(), _RED)
        pages = DocumentCache().pdf(body, _RED).pages
        statements = []
        for version in ("v14", "v15"):
            bindings = json.loads((_CONFIG / f"resource_bindings_{version}.json").read_bytes())
            binding = next(row for row in bindings["bindings"] if row.get("source_sha256") == _RED)
            statements.extend(reviewed_cited_cutoff_resource(pages, binding, binding["publication_date"]))
        before, after = statements
        self.assertEqual(after.measurements[:3], before.measurements)
        self.assertEqual(after.cutoff, "800")
        components = after.measurements[3:]
        self.assertEqual(len(components), 15)
        grade = before.measurements[1]
        self.assertEqual({(m.page, m.table, m.row, m.quote) for m in components},
                         {(grade.page, grade.table, grade.row, grade.quote)})
        tokens = {cell.chemical_basis: Decimal(cell.token) for cell in components}
        self.assertEqual(tokens["CeO2"], Decimal("580"))
        self.assertEqual(tokens["Pr6O11"] + tokens["Nd2O3"], Decimal("201"))


if __name__ == "__main__":
    unittest.main()
