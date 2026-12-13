"""Regression cases for separating absence, pending estimates and competing statements."""

from collections import namedtuple
from types import SimpleNamespace
import unittest

from au_ree_v3.census_binding_loop import validate_terminal
from au_ree_v3.census_resource_review import _page_mentions, measurement_exclusion
from au_ree_v3.census_terminal_review import proposal_queue, review_gap, review_unselected


Project = namedtuple("Project", "project_id name")
TARGET = Project("p", "Valley Project")
REGISTRY = {"p": TARGET, "q": Project("q", "Western Ridge Project")}
SHA = "b" * 64
KEY = ("p", "mre_date")
GATE = "NO_SELECTED_MRE"
OLD = {"open_blocker": GATE}
EMPTY = SimpleNamespace(records={})


def lead(quote):
    return dict(sha256=SHA, page=1, locator="line 1", candidate_value="100", unit="Mt", quote=quote)


def mentions(text, companion=""):
    return list(_page_mentions({"sha256": SHA}, 1, text, "text_layer", TARGET, REGISTRY, companion=companion))


class Interpretations(unittest.TestCase):
    def test_intentions_are_not_estimates(self):
        for quote in (
            "Any Mineral Resource Estimate\nthat may follow will inform the decision.",
            "Progressed maiden Mineral Resource Estimate and test work, maiden MRE expected to be completed.",
        ):
            self.assertEqual(mentions(quote)[0]["role"], "NOT_A_VALUE")
        text = "Valley announced initial Mineral Resource Estimate of 100 Mt at 1% TREO."
        self.assertEqual(mentions(text)[0]["role"], "SCOPED_MRE")

    def test_alternate_view_requires_matching_heading(self):
        title = "Table 4: Mineral Resource Estimate"
        self.assertEqual(mentions(title, title + " Tonnes Au metal")[0]["role"], "OTHER_COMMODITY")
        self.assertEqual(mentions(title, "Table 3 Tonnes Au metal")[0]["role"], "UNRESOLVED")
        self.assertEqual(mentions(title, title + " Tonnes Au metal TREO")[0]["role"], "UNRESOLVED")

    def test_exact_local_evidence_and_ambiguous_repeated_row(self):
        row = "Inferred 100 400"
        peer = "Western Ridge Project\n" + row
        mixed = peer + "\n" + "notes\n" * 9 + "Valley Project\n" + row
        for text in ("different", row, mixed, "Valley Project\n" + peer):
            self.assertIsNone(measurement_exclusion(lead(row), TARGET, REGISTRY,
                                                   SimpleNamespace(pages=lambda _: [text]), EMPTY))
        ocr = SimpleNamespace(records={(SHA, 1): {"text": peer}})
        result = measurement_exclusion(lead(row), TARGET, REGISTRY, SimpleNamespace(pages=lambda _: [""]), ocr)
        self.assertEqual((result["exclusion"], result["context_method"]), ("OTHER_PROJECT", "ocr"))


class Disposition(unittest.TestCase):
    def setUp(self):
        self.quote = "Inferred Mineral Resource of 100 Mt at 1 g/t Au"
        self.project = {"project_id": "p", "cells": {"mre_scope": {
            "status": "NO_MRE_IN_REVIEWED_SOURCES", "entries": [], "reviewed_sha256": [SHA]}}}
        self.mark = {"attempts": [], "binding_attempts": [lead(self.quote)]}
        self.documents = [dict(sha256=SHA, methods=["text_layer", "ocr"], all_pages_read=True,
                               attempt_result="NOT_IN_SOURCE")]
        self.selection = dict(selected=None, tied=[], tables=[])
        self.scan = dict(documents=self.documents, absent=True, missing_sha256=[], excluded=[],
                         ambiguous=[], candidates=[])
        self.survey = SimpleNamespace(pages=lambda _: [self.quote])

    def assess(self, missing=()):
        inventory = dict(selection=self.selection, documents=self.documents, mre_rescan=self.scan)
        review_unselected(self.project, inventory, {KEY: OLD}, {KEY: self.mark}, {}, self.survey, EMPTY,
                          REGISTRY, "c" * 64)
        return review_gap(KEY, self.mark, OLD, self.project, inventory, self.survey, {}, missing)

    def test_complete_current_review_can_supersede_pending_scope(self):
        scope = self.project["cells"]["mre_scope"]
        scope.update(status="NEEDS_VERIFICATION", reviewed_sha256=[])
        state, proof = self.assess()
        self.assertEqual(state, "NOT_IN_SOURCES")
        self.assertEqual(proof["prior_display_status"], "NEEDS_VERIFICATION")
        self.assertEqual(proof["reviewed_display_status"], "NO_MRE_IN_REVIEWED_SOURCES")
        self.documents[0]["unreadable"] = [4]
        self.assertNotEqual(self.assess()[0], "NOT_IN_SOURCES")
        self.documents[0]["unreadable"] = []
        scope["entries"] = [{"scope": "Summit", "evidence": {"page": 1, "sha256": SHA}}]
        inventory = dict(selection=self.selection, documents=self.documents, mre_rescan=self.scan)
        review_unselected(self.project, inventory, {KEY: OLD}, {KEY: self.mark}, {}, self.survey, EMPTY,
                          REGISTRY, "c" * 64)
        self.assertNotIn("unselected_review", inventory)

    def test_reconcile_all_text_and_ocr_occurrences(self):
        row = "Inferred 100 400"
        body = "Western Ridge Project\n" + "background\n"*10 + row
        survey = SimpleNamespace(pages=lambda _: [body])
        result = measurement_exclusion(lead(row), TARGET, REGISTRY, survey, EMPTY)
        self.assertIn("Western Ridge", result["context_quote"])
        ocr = SimpleNamespace(records={(SHA,1): {"text": "Valley Project\n" + row}})
        self.assertIsNone(measurement_exclusion(lead(row), TARGET, REGISTRY, survey, ocr))

    def test_auditable_negative(self):
        state, proof = self.assess()
        self.assertEqual(state, "NOT_IN_SOURCES")
        self.assertTrue(validate_terminal(state, proof))
        self.assertEqual(proof["example"]["exclusion"], "OTHER_COMMODITY")
        self.assertEqual(proof["excluded_measurements"], 1)

    def test_unread_missing_conflict_or_unlocated_lead_prevents_negative(self):
        for target, field, value in (
            (self.documents[0], "all_pages_read", False), (self.scan, "ambiguous", [1]),
            (self.scan, "candidates", [1]), (self.scan, "missing_sha256", ["missing"]),
            (self.selection, "selected", "table"), (self.selection, "tied", ["a", "b"]),
            (self.selection, "tables", [{"blocking_reason": "COLUMN_ROLE"}]),
            (self.mark, "binding_attempts", [lead(self.quote), lead("not in document")]),
        ):
            old = target[field]
            target[field] = value
            self.assertNotEqual(self.assess()[0], "NOT_IN_SOURCES", field)
            target[field] = old
        self.assertNotEqual(self.assess(["missing"])[0], "NOT_IN_SOURCES")

    def test_no_simulated_unlock_from_unselected_number(self):
        self.scan["ambiguous"] = [lead(self.quote)]
        state, proof = self.assess()
        queue = proposal_queue({KEY: {"state": state, "evidence": proof}}, {"p": {"selection": self.selection}})
        self.assertEqual(queue[0]["unlock_count"], 0)


def check_originals(cas, parent, candidate):
    """Check attribution receipts against an independent page reader and both frozen ledgers."""
    from collections import Counter
    import gzip
    from hashlib import sha256
    import json
    from pathlib import Path
    import unicodedata

    import pymupdf

    def flat(text):
        return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())

    def read(root):
        with gzip.open(Path(root) / "census_field_binding_loop.json.gz") as handle:
            report = json.load(handle)
        ledger = {(row["project_id"], row["column_id"]): row for row in report["terminal_ledger"]}
        board = json.loads((Path(root) / "census.json").read_bytes())
        return ledger, report["project_reviews"], {p["project_id"]: p["cells"] for p in board["projects"]}

    old, previous, baseline = read(parent)
    new, reviews, projects = read(candidate)
    assert old.keys() == new.keys() and len(old) == 4185
    affected = {k for k, v in old.items() if v["evidence"].get("failed_condition") == GATE}
    assert len(affected) == 139 and len({p for p, _ in affected}) == 21
    assert not any(x["evidence"].get("failed_condition") == GATE for x in new.values())
    pages, outcomes = {}, Counter()
    for pid, field in sorted(new):
        key = pid, field
        cell, prior = projects[pid][field], baseline[pid][field]
        assert prior["entries"] == cell["entries"] and prior["status"] == cell["status"]
        if key not in affected:
            assert new[key]["state"] == old[key]["state"]
            continue
        proof = new[key]["evidence"]
        review = reviews[pid]
        scan = review["mre_rescan"]
        assert not any((scan["ambiguous"], scan["candidates"], scan["missing_sha256"],
                        review["selection"]["selected"], review["selection"]["tied"]))
        assert new[key]["state"] == "NOT_IN_SOURCES" and not cell["entries"]
        assert old[key]["evidence"]["candidate_count"] == proof["excluded_measurements"]
        assert set(cell["reviewed_sha256"]) == {d["sha256"] for d in scan["documents"]}
        for doc in scan["documents"]:
            h = doc["sha256"]
            if h not in pages:
                data = (Path(cas) / "objects" / h).read_bytes()
                assert sha256(data).hexdigest() == h
                with pymupdf.open(stream=data, filetype="pdf") as pdf:
                    pages[h] = [flat(page.get_text(sort=True)) for page in pdf]
            assert doc["all_pages_read"] and len(pages[h]) == doc["pages"] and not doc["unreadable"]
        hits = review["unselected_review"]["measurements"][field]
        assert len(hits) == proof["excluded_measurements"]
        for hit in hits:
            page = pages[hit["sha256"]][hit["page"] - 1]
            quote = flat(hit["quote"])
            assert quote and quote in flat(hit["context_quote"])
            if quote in page:
                outcomes["full_line"] += 1
            else:
                # OCR can add margin characters. Require the entire interior with units.
                assert hit["context_method"] == "ocr" and len(quote) >= 50 and quote[3:-3] in page
                outcomes["ocr_interior"] += 1
            outcomes[hit["exclusion"]] += 1
    print(json.dumps(dict(cells=len(affected), sources=len(pages), pages=sum(map(len, pages.values())),
                          checks=outcomes), sort_keys=True))


if __name__ == "__main__":
    import sys

    if not __debug__:
        raise RuntimeError("Oracle requires assertions")
    check_originals(*sys.argv[1:])
