from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.documents import PDFDocument
from research.census_recovery.mre_reaffirmation import grade_conflict, material_checks, read_jorc_panel, review

COVER = """Annual Report
ABN 12 222 333 444"""
NOTICE = """ASX Announcement: 5 May 2023
ABN 12 222 333 444

Company announces its maiden JORC Mineral Resource for the Copperfield deposit."""
TABLE = """Copperfield Mineral Resource Estimate in accordance with the JORC (2012) Code
JORC             Tonnes    TREO      Nd2O3
Classification     Mt       ppm      ppm
Indicated          8.0      300          40
Inferred           7.0      330          42
Total             15.0      314          41
Rare Earth Mineral Resources reported above a cut-off grade of 150 ppm TREO
Total Rare Earth Oxides (TREO) defined as La, Ce plus Y"""
NOTE = """Information on the REE JORC Mineral Resources presented is contained in the ASX
announcement released on 5 May 2023. The Company confirms that it is not aware of any new
information or data that materially affects the estimates and that the findings
have not been materially modified from the original announcement."""


def capture(survey, edition):
    sha = edition["sha256"]
    return (TemporalEvidence(sha, "ARCHIVED_PUBLIC_CAPTURE", "2024-06-01", "capture", sha),)


def replay(*, table=TABLE, source=NOTICE, note=NOTE, cutoff="2024-06-01"):
    report, first = "a" * 64, "b" * 64
    editions = {}
    for sha in (report, first):
        e = dict(sha256=sha, receipt_sha256=sha, url="https://example.org/issuer.pdf",
                 final_url="https://example.org/issuer.pdf", project_ids=["project"])
        td = evaluate_temporal(source_sha256=sha, cutoff="2024-06-01", observation_role="DOCUMENT",
                               evidence=capture(None, e), acquired_at="2024-06-01T02:00:00+00:00")
        editions[sha] = [dict(e, temporal_decision=td.to_dict())]
    docs = {report: PDFDocument(report, (COVER, TABLE + "\n\n" + note), "fixture"),
            first: PDFDocument(first, (source, table), "fixture")}
    survey = SimpleNamespace(document=docs.get, editions=editions)
    ev = dict(page=2, sha256=report, locator="PDF page 2, line 1", quote=TABLE.splitlines()[0],
              metadata=dict(temporal_decision_id=editions[report][0]["temporal_decision"]["decision_id"]))
    cells = {"mre_date": dict(status="NO_SOURCE", entries=[])}
    for key, value, unit in (("mre_scope", ev["quote"], ""), ("mre_cutoff", "150 ppm TREO", ""),
                             ("mi_ore_mt", "8.0", "Mt"), ("inf_ore_mt", "7.0", "Mt"),
                             ("mi_treo_grade", "300", "ppm"), ("inf_treo_grade", "330", "ppm")):
        cells[key] = dict(entries=[dict(value=value, unit=unit, statement_id="one", evidence=ev)])
    project = dict(name="Copperfield", project_id="project", cells=cells)
    with patch("research.census_recovery.mre_reaffirmation.capture_evidence", capture):
        return review(dict(projects=[project], cutoff=cutoff), survey)


class ReaffirmedDateTests(unittest.TestCase):
    def test_material_diagnosis_requires_a_unique_physical_ore_row(self):
        sha = "b" * 64
        quote = "Inferred 45 20 3"
        src = dict(sha256=sha, page=1, quote=quote, metadata={})
        ore = dict(entries=[dict(statement_id="s", evidence=src)])
        cells = dict(mre_scope=ore, inf_ore_mt=ore, inf_treo_grade=dict(entries=[]))
        board = dict(projects=[dict(project_id="p", cells=cells)])
        routing = dict(cells=[dict(project_id="p", column_id="inf_treo_grade")])

        def review_row(page):
            doc = PDFDocument(sha, (page,), "fixture")
            return material_checks(board, routing, SimpleNamespace(document={sha:doc}.get))

        data = "Category Tonnes HM Zircon\n" + quote
        issue, = review_row(data)
        self.assertEqual((issue["primary"], issue["line"]), ("I", 2))
        self.assertFalse(review_row(data + "\n" + quote))
        self.assertFalse(review_row(data.replace("HM", "TREO")))
        self.assertFalse(review_row(data.replace("45", "46")))

    def test_class_conflict_is_scoped_to_the_printed_unit_and_rounding_interval(self):
        def problem(total, unit="ppm"):
            lines = ["Measured 10.0 100", "Indicated 10.0 200", "Inferred 10.0 300", f"Total 30.0 {total}"]
            rows = []
            for n, line in enumerate(lines, 1):
                role, ore, grade = line.split()
                rows.append(dict(line=n, role=role, ore=dict(text=ore), grade=dict(text=grade), quote=line))
            panel = dict(rows=rows, ore=dict(unit="Mt"), assay=dict(unit=unit))
            return grade_conflict(panel, lines)
        self.assertIsNone(problem(200))
        self.assertIsNone(problem(201))
        self.assertIsNone(problem(300, "%"))
        self.assertEqual(problem(300)["primary"], "I")

    def test_displaced_unit_and_number_align_with_the_same_heading(self):
        doc = PDFDocument("a"*64, (TABLE,), "fixture")
        panel = read_jorc_panel(doc, 1, 1)
        self.assertEqual(panel.rows[1], (("inferred",), ("7.0", "330", "42")))
        self.assertEqual(panel.columns[-1], "nd2o3 (ppm)")
        for caption, allowed in (("Copperfield REE MRE", True), ("Copperfield North MRE", False)):
            other = TABLE.replace("Rare Earth Mineral", f"Table 1: {caption}\nRare Earth Mineral")
            changed = PDFDocument("a"*64, (other,), "fixture")
            self.assertEqual(bool(read_jorc_panel(changed, 1, 1)), allowed)
        for before, after in (("150 ppm", "grade missing"), ("Inferred", "Probable"),
                              ("330          42", "330                 42"), ("ppm", "kt")):
            other = PDFDocument("a"*64, (TABLE.replace(before, after),), "fixture")
            self.assertIsNone(read_jorc_panel(other, 1, 1))

    def test_agreeing_issuer_date_is_an_audit_witness_only(self):
        result, = replay()
        self.assertEqual(result["issuer_release_date"], "2023-05-05")
        self.assertNotIn("entry", result)
        decision = result["primary_copies"][0]["decision"]
        self.assertEqual(decision["reason"], "FIRST_PUBLICATION_DAY_NOT_VERIFIED_FOR_EDITION")
        self.assertEqual(decision["status"], "CANDIDATE")

    def test_changed_statements_do_not_inherit_a_release(self):
        for change in (dict(source=NOTICE.replace("222", "333")), dict(source=NOTICE.replace("maiden", "new")),
                       dict(table=TABLE.replace("330", "320")), dict(table=TABLE.replace("150", "151")),
                       dict(table=TABLE.replace("plus Y", "without Y")), dict(note=NOTE.replace("5 May", "6 May")),
                       dict(note=NOTE.replace("not been", "been")), dict(cutoff="2024-05-31")):
            with self.subTest(change=change):
                self.assertFalse(replay(**change))
