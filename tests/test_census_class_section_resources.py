"""Check the evidence join between a selected estimate and its reported class sections."""

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from au_ree_v3.census_class_section_resources import class_section_resource_facts, read_reported_contained_partition
from au_ree_v3.classified_oxide_mass import HEADER, JUPITER_REVIEW, UNITS
from au_ree_v3.documents import PDFDocument


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "config/research_profiles/census_reported_group_lanes_v1.json"
FIELDS = ("mi_ore_mt", "mi_treo_grade", "inf_ore_mt", "inf_treo_grade")


def layout(*tokens):
    return "    ".join(f"{token:<8}" for token in tokens).rstrip()


class ClassSectionResourceTests(unittest.TestCase):
    def setUp(self):
        self.pin, = json.loads(PROFILE.read_bytes())["class_section_restatements"]
        self.pid = self.pin["project_id"]
        self.spec = [self.pin]
        self.original = self.pin["original"]
        self.study = self.pin["study"]
        self.scoped = {record["sha256"]: {"sha256": record["sha256"], "receipt_sha256": record["capture_sha256"],
                       "final_url": "https://example.org/disclosure.pdf", "project_ids": [self.pid]}
                       for record in (self.original, self.study)}
        self.qualified = {record["capture_sha256"]: SimpleNamespace(status="ELIGIBLE",
                          publication_date=record["publication_date"], decision_id=record["capture_sha256"])
                          for record in (self.original, self.study)}
        scope = JUPITER_REVIEW["scope"]
        original_sha = self.original["sha256"]
        selected = {"scope": scope, "category": "INDICATED_INFERRED_TOTAL", "statement_date": "2026-09",
                    "statement_id": "example-statement", "evidence": {"sha256": original_sha}}
        threshold = deepcopy(selected)
        threshold["evidence"]["metadata"] = {"reported_base_cutoff_evidence": {
            "scope": scope, "source_sha256": original_sha, "amount": "1000", "unit": "ppm", "analyte": "TREO",
        }}
        self.entries = {"mre_scope": [selected], "mre_cutoff": [threshold]}

    def documents(self, *, grade="1,700", header="TREO", scope="Inferred Resources", cutoff="1,000",
                  duplicate=False, citation=None):
        primary = [""] * 35
        primary[17] = JUPITER_REVIEW["scope_witness"]["quote"]
        primary[34] = JUPITER_REVIEW["dry_basis_witness"]["quote"]
        primary[18] = "\n".join((JUPITER_REVIEW["caption"], layout(*HEADER), layout(*UNITS),
            "Indicated Resources", layout("1000", "160", "1,700", *["5"] * (len(HEADER) - 3)),
            "Inferred Resources", layout("1000", "1500", "1,700", *["5"] * (len(HEADER) - 3)),
            JUPITER_REVIEW["precision_quote"]))
        study = [""] * 27
        page = [""] * 41
        page[1] = citation or self.study["citation"]
        page[12] = self.study["caption"]
        page[14] = layout("Cut-off", "Million", header, "MREO")
        page[15] = layout("TREO", "Tonnes", "ppm", "ppm")
        page[21], page[24] = "Indicated Resources", layout("1,000", "160", "1,700", "420")
        page[30], page[33] = scope, layout(cutoff, "1,500", grade, "380")
        page[34] = layout("1,500", "900", "1,900", "430")
        if duplicate:
            page[35] = page[33]
        page[38], page[39] = self.study["precision"], self.study["threshold"]
        study[26] = "\n".join(page)
        return {record["sha256"]: PDFDocument(record["sha256"], tuple(pages), "layout-fixture")
                for record, pages in ((self.original, primary), (self.study, study))}

    def facts(self, **changes):
        survey = SimpleNamespace(document=self.documents(**changes).get)
        return list(class_section_resource_facts(self.entries, self.spec, self.pid, self.scoped, survey,
                                                  self.qualified, "2026-12-01"))

    def test_verified_same_scope_rows_keep_native_values_precision_and_roles(self):
        facts = self.facts()
        self.assertEqual(tuple(field for field, *_ in facts), FIELDS)
        self.assertEqual([value for _, value, *_ in facts], ["160", "1,700", "1500", "1,700"])
        self.assertEqual([fields["category"] for *_, fields in facts],
                         ["INDICATED_ONLY"] * 2 + ["INFERRED_ONLY"] * 2)
        self.assertEqual(facts[2][3]["native_precision"], ("1450", "1550"))
        for _, _, proof, fields in facts:
            self.assertEqual(proof["published_at"], "2026-10-12")
            self.assertEqual(proof["metadata"]["restatement"]["published_at"], "2026-10-20")
            self.assertTrue(proof["metadata"]["display_only"])
            self.assertEqual(fields["statement_id"], "example-statement")

    def test_changed_study_values_classes_cutoff_or_units_do_not_partially_project(self):
        for changes in ({"grade": "1,600"}, {"scope": "Measured Resources"}, {"cutoff": "1,200"},
                        {"header": "THM"}, {"duplicate": True}, {"citation": "A later unrelated estimate."}):
            with self.subTest(changes=changes):
                self.assertEqual(self.facts(**changes), [])

    def test_projection_requires_temporal_qualification_and_the_selected_cutoff(self):
        witness = self.qualified[self.study["capture_sha256"]]
        witness.status = "INELIGIBLE"
        self.assertEqual(self.facts(), [])
        witness.status = "ELIGIBLE"
        self.entries["mre_cutoff"][0]["evidence"]["metadata"]["reported_base_cutoff_evidence"]["amount"] = "1500"
        self.assertEqual(self.facts(), [])

    def test_projection_retains_existing_display_entry(self):
        self.entries["inf_ore_mt"] = [{"value": "existing"}]
        self.assertEqual(tuple(field for field, *_ in self.facts()), tuple(field for field in FIELDS if field != "inf_ore_mt"))


class ReportedContainedPartitionTests(unittest.TestCase):
    def setUp(self):
        self.pin, = json.loads(PROFILE.read_bytes())["reported_contained_partitions"]
        self.parent = {"page": 2, "quote": "The resource is summarised in Table 1."}

    def reading(self, *, indicated="660", total="4,389", header="TREO* (‘000 tonnes)", label="Indicated",
                cut=("2.5", "%", "TREO")):
        pages = [""] * 45
        page = [""] * 47
        page[30] = self.parent["quote"]
        page[37] = self.pin["caption"]["quote"]
        page[39] = f" JORC Classification                Million Tonnes            TREO* (%)           {header}"
        rows = (("Measured", "20.0", "7.2", "1,435"), (label, "15.5", "4.3", indicated),
                ("Inferred", "71.1", "3.2", "2,295"), ("Total", "106.6", "4.1", total))
        for line, (name, ore, grade, mass) in enumerate(rows, 40):
            page[line] = " " * 10 + f"{name:<32}{ore:<24}{grade:<25}{mass}"
        first, second = self.pin["chemistry"]["quote"].split("Ho2O3", 1)
        page[45:47] = [first.strip(), f"Ho2O3{second}"]
        pages[1] = "\n".join(page)
        pages[44] = "\n" * 13 + "Therefore, tonnages have been estimated on a\ndry, in situ basis."
        document = PDFDocument(self.pin["source_sha256"], tuple(pages), "layout-fixture")
        return read_reported_contained_partition(document, self.pin, self.parent, cut)

    def test_uses_only_measured_and_indicated_with_reported_precision(self):
        subtotal, precision, _, evidence = self.reading()
        self.assertEqual((subtotal, precision), ("2095", ("2089.5", "2100.5")))
        self.assertEqual(evidence["class_rows"]["Measured"]["quantities"]["contained_treo_kt"]["value"]["text"], "1,435")

    def test_rejects_unbalanced_partitions_and_mismatched_scope(self):
        for changes in ({"indicated": "450"}, {"total": "4,350"}, {"header": "NdPr (kt)"},
                        {"label": "Inferred"}, {"cut": ("2.0", "%", "TREO")}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.reading(**changes)
