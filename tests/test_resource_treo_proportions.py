"""Guard the origin, denominator and aggregate column of a transposed TREO table."""

from types import SimpleNamespace
from unittest import TestCase

from au_ree_v3.documents import PDFDocument
from au_ree_v3.resource_treo_proportions import linked_treo_proportions


def _line(*columns):
    return "".join(f"{value:16}" for value in columns).rstrip()


class LinkedTreoProportionsTests(TestCase):
    def setUp(self):
        self.edition = {"sha256": "a" * 64, "receipt_sha256": "b" * 64, "source_key": "synthetic",
                        "final_url": "https://example.com/resource.pdf"}
        self.temporal = SimpleNamespace(publication_date="2019-02-07", decision_id="fixed-temporal-proof")
        self.project = SimpleNamespace(name="Example Rare Earth Project")
        self.previous = "\n".join((
            "Table 9", "Statement of Mineral Resources for the Example Deposit",
            "Announced 7 June 2017 – 1% TREO lower cut-off grade",
            "The proportion of each rare earth oxide is presented in Table 10.",
        ))
        self.panel = (
            "Table 10", "Percentage Proportion of TREO in the Mineral Resources", "For personal use only",
            _line("", "Measured", "Indicated", "Inferred", "Total"),
            _line("La2O3", "9.7", "9.6", "9.5", "9.4"),
            _line("CeO2", "57.7", "57.6", "57.5", "57.4"),
            "The major oxides estimate has a best confidence level",
            "equivalent to the Inferred Resources category.",
        )

    def _read(self, previous=None, panel=None):
        first = self.previous if previous is None else previous
        second = self.panel if panel is None else panel
        document = PDFDocument(self.edition["sha256"], (first, "\n".join(second)), "native-pdf-layout")
        return list(linked_treo_proportions(self.project, self.edition, self.temporal, document, {"el_la2o3", "el_ceo2"}))

    def test_links_literal_total_proportions_and_the_prior_resource_statement(self):
        rows = self._read()
        self.assertEqual([(key, value) for key, value, *_ in rows], [("el_la2o3", "9.4"), ("el_ceo2", "57.4")])
        _, _, proof, value = rows[0]
        context = proof["metadata"]
        self.assertEqual(context["resource_statement_anchor"]["page"], 1)
        self.assertTrue(context["interpretation_anchor"]["text"].endswith("Table 10."))
        self.assertEqual(context["category_header"]["text"], "Total")
        self.assertEqual(context["cutoff"]["amount"], "1")
        self.assertEqual(context["oxide_estimate_confidence"]["page"], 2)
        self.assertEqual((value["category"], value["unit"], value["native_precision"]),
                         ("TOTAL", "% of TREO", ("9.35", "9.45")))
        self.assertNotIn("statement_date", value)

    def test_rejects_unlinked_and_other_measurement_tables(self):
        for previous in (
            self.previous.replace("Table 10.", "Table 11."),
            self.previous.replace("Example Deposit", "Other Deposit"),
            self.previous.replace("Mineral Resources", "Ore Reserves"),
            self.previous.replace("Statement of Mineral Resources for the Example Deposit", ""),
            self.previous.replace("Announced 7 June 2017 – 1% TREO lower cut-off grade", ""),
            self.previous + "\nThe proportion of each rare earth oxide is presented in Table 10.",
        ):
            self.assertFalse(self._read(previous=previous), previous)
        self.assertFalse(self._read(panel=(self.panel[0], "Percentage of TREO in the concentrate", *self.panel[2:])))
        self.assertFalse(self._read(panel=(*self.panel[:3], _line("", "Measured", "Indicated", "Inferred", "Recovery"), *self.panel[4:])))

    def test_does_not_shift_or_select_ambiguous_totals(self):
        missed = _line("La2O3", "9.7", "9.6", "9.5", "")
        self.assertEqual([row[0] for row in self._read(panel=(*self.panel[:4], missed, *self.panel[5:]))], ["el_ceo2"])
        self.assertFalse(self._read(panel=(*self.panel[:4], missed, *self.panel[4:])))
