"""Keep as-printed primary ore grades separate from neighbouring oxide proportions."""

from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3.census_display_paired_oxides import paired_original_oxide_grades
from au_ree_v3.documents import PDFDocument


def _line(columns):
    line = [" "] * 132
    for start, value in columns:
        line[start:start + len(value)] = value
    return "".join(line).rstrip()


class CensusPairedOxideGrades(TestCase):
    def setUp(self):
        self.project = SimpleNamespace(name="Example Creek Project", project_id="AU-00000000000000000000")
        self.sha, self.receipt = "a" * 64, "b" * 64
        self.primary = "Table 1: Example Creek Project Mineral Resource at 1% cut-off, for full results refer to Appendix 1."
        self.caption = "Table 2: Example Creek Project Magnet Rare Earth assemblage at 1% cut-off; for full results refer to Appendix 1."
        self.appendix = "Appendix 1: Example Creek Project Maiden Mineral Resource Estimate"
        self.cutoff = "Mineralisation reported above a cut-off grade of 1.0% total heavy minerals (HM)."
        self.entries = {
            "mre_scope": [{"origin": "ESTIMATE_CONTEXT", "evidence": {
                "sha256": self.sha, "page": 1, "locator": "PDF page 1, line 1", "quote": self.primary,
            }}],
            "mre_cutoff": [{"scope": self.appendix, "evidence": {
                "sha256": self.sha, "page": 3, "quote": self.cutoff,
                "metadata": {"cutoff": {"unit": "%", "amount": "1.0", "analyte": "total heavy minerals (HM)"}},
            }}],
            "el_nd2o3": [{"value": "0.45", "unit": "%"}],
        }
        self.panel = "\n".join([
            self.caption, "In-Situ Grades – Magnetic Rare Earth Oxides",
            _line([(0, "JORC"), (54, "Pr6O11"), (74, "Nd2O3"), (94, "Tb4O7")]),
            _line([(0, "Category"), (46, "ppm"), (56, "% TREO"), (66, "ppm"), (76, "% TREO"), (86, "ppm"), (96, "% TREO")]),
            _line([(0, "Total"), (46, "28"), (57, "4.3%"), (66, "90"), (76, "14.0%"), (86, "3"), (97, "0.5%")]),
        ])
        self.edition = {"sha256": self.sha, "receipt_sha256": self.receipt, "project_ids": [self.project.project_id],
                        "final_url": "https://issuer.example/report.pdf"}
        self.decision = SimpleNamespace(source_sha256=self.sha, status="ELIGIBLE", publication_date=None, decision_id="checked")

    def replay(self, panel=None, entries=None, eligibility=None):
        doc = PDFDocument(self.sha, (self.primary, panel or self.panel, f"{self.appendix}\n{self.cutoff}"), "native-pdf-layout")
        return list(paired_original_oxide_grades(
            entries or self.entries, self.project, {self.sha: self.edition}, SimpleNamespace(document=lambda _: doc),
            eligibility if eligibility is not None else {self.receipt: self.decision},
        ))

    def test_matching_ore_grades_keep_adjacent_treo_shares_separate(self):
        records = self.replay()
        self.assertEqual([(col, val, fields["unit"]) for col, val, _, fields in records],
                         [("el_pr6o11", "28", "ppm"), ("el_tb4o7", "3", "ppm")])
        self.assertEqual([proof["metadata"]["adjacent_treo_share"]["text"] for _, _, proof, _ in records],
                         ["4.3%", "0.5%"])
        self.assertTrue(all(fields["category"] == "TOTAL" for _, _, _, fields in records))

    def test_panel_requires_original_scope_cutoff_class_denominator_and_time(self):
        for changed in (
            self.panel.replace("Appendix 1", "Appendix 2"), self.panel.replace("1% cut-off", "2% cut-off"),
            self.panel.replace("In-Situ Grades", "Concentrate Grades"), self.panel.replace("Total", "Sample"),
            self.panel.replace("% TREO", "% HM"), self.panel.replace("Tb4O7", "Tb2O3"),
            self.panel.replace("Example Creek Project", "Example Hill Project"),
            self.panel + "\n" + self.panel.splitlines()[-1],
        ):
            self.assertEqual(self.replay(panel=changed), [])
        self.assertEqual(self.replay(eligibility={}), [])
        entries = deepcopy(self.entries)
        entries["mre_cutoff"][0]["evidence"]["metadata"]["cutoff"]["amount"] = "0.1"
        self.assertEqual(self.replay(entries=entries), [])

    def test_bound_layout_scope_replays_before_json_serialization(self):
        self.project.name = "Example Creek Mineral Sands Project — Issuer"
        entries = deepcopy(self.entries)
        proof = entries["mre_scope"][0]["evidence"]
        proof["metadata"] = {"rule": "reviewed-resource-statement-context-v1", "scope_anchors": (
            {"text": self.primary, "physical_page": 1, "locator": "PDF page 1, line 1"},
        )}
        self.assertEqual(len(self.replay(entries=entries)), 2)
        proof["metadata"]["scope_anchors"][0]["physical_page"] = 2
        self.assertEqual(self.replay(entries=entries), [])
