"""Verify milestone language and fixed issuer statements without formal D1 writes."""

import ast
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3.contracts import Entity
from au_ree_v3.contracts.temporal import TemporalEvidence
from au_ree_v3.development import (
    DATED_STUDY_POLICY_V2, DATED_STUDY_POLICY_V3, DATED_STUDY_POLICY_V4, DATED_STUDY_POLICY_VERSION,
    EXPLORATION_LABELS, EXPLORATION_POLICY_VERSION, EXPLORATION_ROLE, EXPLORATION_RULES,
    _classification, _review, bind_native_quote, exploration_code, read_exploration_evidence, read_milestone_evidence,
    reported_calendar_date, review_milestones,
)
from au_ree_v3.documents import DocumentCache, DocumentError, PDFDocument
from au_ree_v3.project_attributes import _attribute_evidence, _dated_attribute_matches
from au_ree_v3.registry import load_profile
from au_ree_v3.sources import ContentStore, validate_edition_proofs

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "config/research_profiles/au_ree_2026-11-28.json"
BINDINGS = ROOT / "config/research_profiles/development_milestone_bindings_v1.json"


class DevelopmentMilestoneTests(unittest.TestCase):
    def test_scoped_issuer_release_reads_a_named_study_from_the_same_notice(self):
        digest = "a" * 64
        edition = {"sha256": digest, "source_key": "fixture", "acquired_at": "2026-11-28T01:01:00+00:00",
                   "reacquired_at": None}
        proof = TemporalEvidence(digest, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28", "fixture", "b" * 64)
        notice = "ASX Announcement: 12 June 2025"
        scope = "Central Quartz"
        quote = f'Issuer Limited is pleased to announce the results of the “{scope} Scoping Study”.'
        binding = {"stage": "Scoping", "page": 1, "quote": quote, "scope_quote": scope,
                   "event_policy": DATED_STUDY_POLICY_V2, "event_date_role": "STUDY_RESULTS_RELEASED",
                   "event_date_source": "SAME_ISSUER_NOTICE",
                   "publication": {"page": 1, "quote": notice, "date_token": "12 June 2025"}}
        document = PDFDocument(digest, (f"{notice}\n{quote}",), "fixture")
        result = read_milestone_evidence(binding, edition, document, (proof,), "2026-12-01", named_study=True)
        self.assertEqual((result[0], result[3], result[-1].status), ("STUDY_RESULTS_RELEASED", "2025-06-12", "ELIGIBLE"))
        self.assertEqual(result[6][1].quote, scope)
        with self.assertRaisesRegex(DocumentError, "ISSUER_STUDY_RESULTS_RELEASE_UNBOUND"):
            read_milestone_evidence(binding, edition, document, (proof,), "2026-12-01")
        for invalid in (
            quote + " It has not been released.",
            quote.replace("is pleased to announce", "expects to announce"),
            quote.replace(f"{scope} Scoping", f"North {scope} Scoping"),
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(DocumentError, "ISSUER_STUDY_RESULTS_RELEASE_UNBOUND"):
                read_milestone_evidence({**binding, "quote": invalid}, edition,
                                        PDFDocument(digest, (f"{notice}\n{invalid}",), "fixture"),
                                        (proof,), "2026-12-01", named_study=True)
        with self.assertRaisesRegex(DocumentError, "STUDY_RESULTS_RELEASE_DATE_UNBOUND"):
            read_milestone_evidence({**binding, "page": 2}, edition, PDFDocument(digest, (notice, quote), "fixture"),
                                    (proof,), "2026-12-01", named_study=True)

    def test_native_repeat_can_be_located_in_a_unique_enclosing_statement(self):
        first = "Mica Project had drilling results in August 2025."
        second = "Quartz Project had drilling results in August 2025."
        repeated = "drilling results in August 2025"
        document = PDFDocument("a" * 64, (f"{first}\n\n{second}",), "fixture")
        with self.assertRaisesRegex(DocumentError, "REVIEW_QUOTE_NOT_UNIQUE_ON_PAGE"):
            bind_native_quote(document, "fixture", 1, repeated, "DRILL_RESULT")
        anchor = bind_native_quote(document, "fixture", 1, repeated, "DRILL_RESULT", context=second)
        self.assertEqual(anchor.text_span["start"], len(first) + 1 + second.index(repeated))
        self.assertEqual(anchor.quote, repeated)
        self.assertNotEqual(anchor.anchor_id, bind_native_quote(
            document, "fixture", 1, repeated, "DRILL_RESULT", context=first,
        ).anchor_id)
        for invalid in (repeated, "Quartz had no results", f"{first} {second}"):
            with self.subTest(context=invalid), self.assertRaisesRegex(DocumentError, "CONTEXT_NOT_UNIQUE"):
                bind_native_quote(document, "fixture", 1, repeated, "DRILL_RESULT", context=invalid)

    def test_dated_exploration_reuses_selected_mre_split_without_a_d1_milestone(self):
        digest = "a" * 64
        proof = TemporalEvidence(digest, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28", "fixture", "b" * 64)
        edition = {
            "sha256": digest, "source_key": "fixture", "edition_id": "c" * 64, "source_version": "fixture",
            "url": "https://issuer.example/release.pdf", "acquired_at": "2026-11-28T01:01:00+00:00",
            "reacquired_at": None, "kind": "pdf",
        }
        entity = Entity(entity_id="fixture", kind="PROJECT", native_namespace="test", native_id="fixture", name="Named Project")
        scope = "Named Project"
        quote = f"In August 2026, the issuer completed aircore drilling at {scope}."
        current = {"event_policy": EXPLORATION_POLICY_VERSION, "scope": scope, "scope_kind": "PROJECT",
                   "scope_quote": scope, "page": 1, "project_id": "fixture",
                   "event_date_token": "August 2026", "quote": quote}
        document = PDFDocument(digest, (quote,), "fixture")
        for by_project, expected in (({}, "A1"),
                                     ({"fixture": {"selection_id": "d" * 64, "observation_id": "e" * 64,
                                                   "source_sha256": "f" * 64}}, "A2")):
            with self.subTest(code=expected):
                evidence = _attribute_evidence(current, "DEVELOPMENT_STAGE", entity, edition, document, (proof,),
                                               "2026-11-28", by_project)
                self.assertEqual(evidence.assessment.verdict, "VALIDATED")
                self.assertEqual((evidence.assertion.role, evidence.assertion.controlled_term), (EXPLORATION_ROLE, expected))
                self.assertEqual(evidence.assertion.event_date, "2026-08")
                self.assertEqual(EXPLORATION_LABELS[expected], "探勘")
                self.assertEqual(evidence.exploration_mre, by_project.get("fixture", {}))
        with self.assertRaisesRegex(DocumentError, "SELECTED_MRE_STATUS_UNVERIFIED"):
            _attribute_evidence(current, "DEVELOPMENT_STAGE", entity, edition, document, (proof,),
                                "2026-11-28", {"fixture": None})
        for rejected in (
            f"The issuer completed aircore drilling at {scope}.",
            f"In August 2026, the issuer planned to complete aircore drilling at {scope}.",
            f"In August 2026, the issuer did not complete aircore drilling at {scope}.",
        ):
            with self.subTest(quote=rejected), self.assertRaisesRegex(DocumentError, "EXPLORATION_ACTIVITY_DATE_OR_SCOPE"):
                read_exploration_evidence({**current, "quote": rejected}, edition,
                                          PDFDocument(digest, (rejected,), "fixture"), (proof,), "2026-11-28")
        d1 = _review({**current, "stage": "PFS", "event_policy": DATED_STUDY_POLICY_VERSION, "event_date_token": None},
                     edition, document, (proof,), "2026-11-28", 3)
        self.assertIsNone(d1["raw_observation"])
        self.assertIsNone(d1["shadow_ordinal"])

    @unittest.skipUnless(os.getenv("AU_REE_D11_V2_STAGE_RULES") and os.getenv("AU_REE_D11_V2_STAGE_PROPOSALS"),
                         "requires exact V2 exploration stage rules and proposals")
    def test_all_frozen_v2_exploration_proposals_have_identical_codes_and_labels(self):
        code = Path(os.environ["AU_REE_D11_V2_STAGE_RULES"]).read_bytes()
        proposals = Path(os.environ["AU_REE_D11_V2_STAGE_PROPOSALS"]).read_bytes()
        self.assertEqual(sha256(code).hexdigest(), "aa20003b05d5a791d33dea75ca61b87cf12a5926e02081a220779fd0bf7828a4")
        self.assertEqual(sha256(proposals).hexdigest(), "362488289010cedf07c755f7b687883f76e41afff58b1e1668058fffd1e00c88")
        nodes = [node for node in ast.parse(code).body
                 if isinstance(node, ast.FunctionDef) and node.name == "classify_stage"
                 or isinstance(node, ast.Assign) and node.targets[0].id in {"CATEGORIES", "RULES"}]
        oracle = {"re": re}
        exec(compile(ast.Module(nodes, []), "<pinned V2 exploration>", "exec"), oracle)
        count = 0
        for old in csv.DictReader(io.StringIO(proposals.decode("utf-8-sig"))):
            if old["code"] not in EXPLORATION_LABELS:
                continue
            with self.subTest(project=old["project_id"]):
                selected = old["selected_mre"] == "True"
                prior = oracle["classify_stage"](old["source_text"], selected)
                current = exploration_code(selected)
                self.assertEqual((current, EXPLORATION_LABELS[current], EXPLORATION_RULES[current]),
                                 (prior["code"], prior["category"], prior["rule"]))
                self.assertEqual((prior["code"], prior["category"], prior["rule"]),
                                 (old["code"], old["category"], old["rule"]))
                count += 1
        self.assertEqual(count, 26)

    def test_completion_planning_mention_and_trial_are_separate(self):
        pairs = (
            ("DFS", "The Definitive Feasibility Study was completed in April 2023.", "COMPLETED"),
            ("DFS", "The Definitive Feasibility Study is expected to be completed in April 2027.", "PLANNED"),
            ("DFS", "The company will have completed the DFS by November 2027.", "PLANNED"),
            ("DFS", "The DFS was not yet completed.", "NOT_COMPLETED"),
            ("DFS", "The development update includes an estimate for the DFS.", "MENTIONED"),
            ("DFS", "The issuer completed the PFS and discussed a DFS.", "INSUFFICIENT_CONTEXT"),
            ("Construction", "The construction plans were completed in May 2023.", "MENTIONED"),
            ("Construction", "Construction commenced with early site access works.", "EARLY_WORKS"),
            ("PFS", "The issuer commenced a Pre-Feasibility Study in September 2025.", "ONGOING"),
            ("Production", "The demonstration plant commenced production in May 2023.", "INSUFFICIENT_CONTEXT"),
            ("Production", "The mine commenced commercial production in May 2023.", "ATTAINED"),
        )
        for stage, quote, expected in pairs:
            with self.subTest(quote=quote):
                self.assertEqual(_classification(stage, quote)[0], expected)

    def test_scoped_review_rejects_date_and_source_span_without_evidence(self):
        digest = "a" * 64
        proof = TemporalEvidence(digest, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28",
                                 "synthetic-fixture", "b" * 64)
        edition = {"sha256": digest, "source_key": "synthetic", "acquired_at": "2026-11-28T01:01:00+00:00",
                   "reacquired_at": None}
        binding = {
            "page": 1, "quote": "The DFS was completed in April 2023.", "event_date_token": "April 2023",
            "scope_quote": "Synthetic Project", "scope": "Synthetic Project", "stage": "DFS", "project_id": "synthetic",
        }
        pdf = PDFDocument(digest, ("Synthetic Project\nThe DFS was completed in April 2023.",), "synthetic")
        observed = _review(binding, edition, pdf, (proof,), "2026-11-28", 4)
        self.assertEqual(observed["shadow_ordinal"], 4)
        self.assertEqual(observed["event_date"], "2023-04")
        self.assertEqual(observed["raw_observation"]["observation_role"], "HISTORICAL_EVENT")
        with self.assertRaisesRegex(DocumentError, "EVENT_DATE_NOT_BOUND"):
            _review({**binding, "event_date_token": "April 2024"}, edition, pdf, (proof,), "2026-11-28", 4)
        with self.assertRaisesRegex(DocumentError, "REVIEW_QUOTE_NOT_UNIQUE"):
            _review({**binding, "scope_quote": "Different Project"}, edition, pdf, (proof,), "2026-11-28", 4)
        distant = PDFDocument(
            digest, ("Synthetic Project\n" + "Unrelated content. " * 20 + "\nThe DFS was completed in April 2023.",),
            "synthetic",
        )
        with self.assertRaisesRegex(DocumentError, "PROJECT_SCOPE_NOT_LOCAL"):
            _review(binding, edition, distant, (proof,), "2026-11-28", 4)

    def test_dated_study_result_event_requires_original_event_or_same_notice(self):
        digest = "a" * 64
        proof = TemporalEvidence(digest, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28", "fixture", "b" * 64)
        edition = {"sha256": digest, "source_key": "test", "acquired_at": "2026-11-28T01:01:00+00:00",
                   "reacquired_at": None}
        publication = {"page": 1, "quote": "ASX Announcement 30 October 2026", "date_token": "30 October 2026"}
        stated = {"page": 1, "stage": "PFS", "scope": "Example Project", "scope_quote": "Example Project",
                  "project_id": "fixture", "event_policy": DATED_STUDY_POLICY_VERSION, "publication": publication}

        def read(quote, **binding):
            pdf = PDFDocument(digest, (f"ASX Announcement 30 October 2026\nExample Project\n{quote}",), "fixture")
            return _review({**stated, "quote": quote, **binding}, edition, pdf, (proof,), "2026-11-28", 3)

        native_date = {"event_date_role": "STUDY_RESULTS_RELEASED", "event_date_token": "August 2026"}
        item = read("In August 2026, The Company released a Pre-Feasibility Study", **native_date)
        self.assertEqual((item["claim_state"], item["event_date"], item["shadow_ordinal"]),
                         ("STUDY_RESULTS_RELEASED", "2026-08", None))
        self.assertEqual(item["temporal_decision"]["observation_role"], "HISTORICAL_EVENT")
        own_notice = {"event_date_role": "STUDY_RESULTS_RELEASED", "event_date_source": "SAME_ISSUER_NOTICE"}
        item = read("The Company is pleased to announce the results of the Pre-Feasibility Study", **own_notice)
        self.assertEqual(item["event_date"], "2026-10-30")
        outcomes = "The Company is pleased to announce the outcomes of the Scoping Study"
        with self.assertRaisesRegex(DocumentError, "ISSUER_STUDY_RESULTS_RELEASE_UNBOUND"):
            read(outcomes, **own_notice, stage="Scoping")
        item = read(outcomes, **own_notice, stage="Scoping", event_policy=DATED_STUDY_POLICY_V2)
        self.assertEqual((item["claim_state"], item["event_date"], item["shadow_ordinal"]),
                         ("STUDY_RESULTS_RELEASED", "2026-10-30", None))
        with self.assertRaisesRegex(DocumentError, "ISSUER_STUDY_RESULTS_RELEASE_UNBOUND"):
            read("The Company expects to announce the outcomes of the Scoping Study", **own_notice,
                 stage="Scoping", event_policy=DATED_STUDY_POLICY_V2)
        negative = (
            ("The company was founded in August 2026 and released a Pre-Feasibility Study", native_date),
            ("The company mentioned the Pre-Feasibility Study in August 2026", native_date),
            ("In August 2026, the company will release a Pre-Feasibility Study", native_date),
            ("The Company plans to announce the results of the Pre-Feasibility Study", own_notice),
            ("In August 2026, the company possibly released a Pre-Feasibility Study", native_date),
            ("The Pre-Feasibility Study found testing was completed in August 2026", {
                "event_date_token": "August 2026",
            }),
        )
        for quote, binding in negative:
            with self.subTest(quote=quote), self.assertRaises(DocumentError):
                read(quote, **binding)
        with self.assertRaisesRegex(DocumentError, "HISTORICAL_STUDY_EVENT_AFTER_ISSUER_PUBLICATION"):
            read("The Pre-Feasibility Study was completed in November 2026", event_date_token="November 2026")

    def test_a_scope_section_cannot_bind_a_claim_outside_its_boundaries(self):
        digest = "a" * 64
        record = {"sha256": digest, "source_key": "test", "acquired_at": None, "reacquired_at": None}
        scope = "Named Project Evidence"
        section = f"{scope}\nSection body."
        quote = "The Scoping Study was completed in September, 2022"
        pdf = PDFDocument(digest, (f"{section}\nDifferent Project Evidence\n{quote}",), "fixture")
        with self.assertRaisesRegex(DocumentError, "MILESTONE_OUTSIDE_PROJECT_SCOPE_SECTION"):
            _review({"page": 1, "stage": "Scoping", "scope_quote": scope, "scope_section_quote": section,
                     "quote": quote, "event_date_token": "September, 2022"}, record, pdf, (), "2026-11-28", 2)

    def test_exchange_cover_binds_results_release_and_preserves_completion_date_unknown(self):
        digest = "a" * 64
        edition = {"sha256": digest, "source_key": "fixture", "acquired_at": "2026-11-28T01:01:00+00:00",
                   "reacquired_at": None}
        proof = TemporalEvidence(digest, "ARCHIVED_PUBLIC_CAPTURE", "2026-11-28", "fixture", "b" * 64)
        date_token = "15 April 2026"
        cover = ("15th April 2026 Company Announcements Office Australian Securities Exchange Limited "
                 "Please find attached a Market Release titled – Exemplar Rare Earths Project Scoping Study Results")
        heading = "Scoping Study Results"
        scope = "Exemplar Rare Earth Project"
        statement = "The company is pleased to announce the completion of the Exemplar Rare Earth Project Scoping Study."
        binding = {
            "page": 2, "scope": scope, "scope_quote": scope, "stage": "Scoping", "project_id": "fixture",
            "event_policy": DATED_STUDY_POLICY_V3, "event_date_role": "STUDY_RESULTS_RELEASED",
            "event_date_source": "ATTACHED_EXCHANGE_NOTICE",
            "publication": {"page": 2, "quote": date_token, "date_token": date_token},
        }

        def review(cover_quote, claim, **override):
            pages = (cover_quote, f"{date_token}\n{heading}\n{claim}")
            witness = {"cover": {"page": 1, "quote": cover_quote}, "heading": {"page": 2, "quote": heading}}
            return _review({**binding, "attached_release": witness, "quote": claim, **override}, edition,
                           PDFDocument(digest, pages, "fixture"), (proof,), "2026-11-28", 2)

        result = review(cover, statement)
        self.assertEqual((result["claim_state"], result["event_date"], result["shadow_ordinal"]),
                         ("STUDY_RESULTS_RELEASED", "2026-04-15", None))
        for wrong_cover, wrong_claim in (
            (cover.replace("15th", "16th"), statement),
            (cover.replace("Exemplar", "Other"), statement),
            (cover, statement.replace("is pleased to announce", "plans to announce")),
            (cover, statement.replace("the completion", "the proposed completion")),
        ):
            with self.subTest(cover=wrong_cover, claim=wrong_claim), self.assertRaises(DocumentError):
                review(wrong_cover, wrong_claim)
        with self.assertRaisesRegex(DocumentError, "ATTACHED_EXCHANGE_NOTICE_POLICY_UNBOUND"):
            review(cover, statement, event_policy=DATED_STUDY_POLICY_V2)

    def test_filed_study_requires_scoped_release_and_original_results(self):
        digest = "a" * 64
        edition = {"sha256": digest, "source_key": "fixture", "acquired_at": "2026-11-30T01:01:00+00:00",
                   "reacquired_at": None}
        scope = "Example Rare Earth Project"
        statement = f"The company is pleased to release a Pre-Feasibility Study for the {scope}."
        title = f"{scope} Pre-Feasibility Study"
        heading, result = "01. Key Study Outcomes and Metrics", "20.3 Mt of probable ore reserves"

        def read(*, notice=statement, report=title, outcomes=result, date="18 November 2026", **override):
            publication = f"ASX RELEASE {date}"
            binding = {
                "page": 1, "quote": notice, "scope": scope, "scope_quote": scope, "stage": "PFS",
                "project_id": "fixture", "event_policy": DATED_STUDY_POLICY_V4,
                "event_date_role": "STUDY_RESULTS_RELEASED", "event_date_source": "FILED_ISSUER_STUDY_RESULTS",
                "publication": {"page": 1, "quote": publication, "date_token": date},
                "filed_study_results": {"title": {"page": 2, "quote": report},
                                        "heading": {"page": 3, "quote": heading},
                                        "result": {"page": 3, "quote": outcomes}},
                **override,
            }
            pages = (f"{publication}\n{notice}", report, f"{heading}\n{outcomes}")
            proof = TemporalEvidence(digest, "ARCHIVED_PUBLIC_CAPTURE", reported_calendar_date(date), "fixture", "b" * 64)
            return read_milestone_evidence(binding, edition, PDFDocument(digest, pages, "fixture"),
                                           (proof,), "2026-11-28")

        positive = read()
        self.assertEqual((positive[0], positive[3], positive[-1].status),
                         ("STUDY_RESULTS_RELEASED", "2026-11-18", "ELIGIBLE"))
        self.assertEqual(read(date="29 November 2026")[-1].status, "INELIGIBLE")
        for overrides in (
            {"notice": statement.replace("is pleased to release", "plans to release")},
            {"report": title.replace("Example", "Different")},
            {"outcomes": "The results will be provided separately."},
            {"filed_study_results": {"title": {"page": 2, "quote": title}}},
            {"event_policy": DATED_STUDY_POLICY_V3},
            {"publication": {"page": 1, "quote": "ASX RELEASE 18 November 2026", "date_token": "19 November 2026"}},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(DocumentError):
                read(**overrides)

    @unittest.skipUnless(
        os.getenv("AU_REE_R75_MILESTONE_ASSETS") and os.getenv("AU_REE_R75_MILESTONE_MANIFEST"),
        "fixed expanded manifest and exact Luni ASX original are required",
    )
    def test_luni_filed_results_rebuild_validated_attribute_from_exact_original(self):
        settings = load_profile(ROOT / "config/research_profiles/au_ree_census_evidence_fill_v5.json")
        spec = json.loads(settings.attribute_milestones_path.read_bytes())
        manifest = json.loads(Path(os.environ["AU_REE_R75_MILESTONE_MANIFEST"]).read_bytes())
        binding, = [row for row in spec["bindings"] if row["case_id"] == "luni-issuer-filed-pfs-results"]
        edition, = [row for row in manifest["editions"] if row["receipt_sha256"] == binding["receipt_sha256"]]
        self.assertEqual(edition["sha256"], "4ff41a689a2b5fea5d430214da4fa3c1952c2927957ce57086a182b07daf0f34")
        project, = edition["project_ids"]
        self.assertEqual(project, "AU-cae6c11543b0da5f840d")
        cas = ContentStore(Path(os.environ["AU_REE_R75_MILESTONE_ASSETS"]))
        document = DocumentCache().pdf(cas.read(edition["sha256"]), edition["sha256"])
        entity = Entity(entity_id=project, kind="PROJECT", native_namespace="project_registry_v1",
                        native_id=project, name="West Arunta – Luni")
        item = _attribute_evidence({**binding, "scope_kind": "PROJECT"}, "DEVELOPMENT_STAGE", entity, edition,
                                   document, validate_edition_proofs(cas, edition, settings.timezone), "2026-11-28")
        self.assertEqual((item.assertion.role, item.assertion.controlled_term, item.assertion.event_date,
                          item.assessment.verdict, item.temporal.status),
                         ("STUDY_RESULTS_RELEASED", "PFS", "2026-11-18", "VALIDATED", "ELIGIBLE"))
        self.assertEqual([(anchor.role, anchor.page) for anchor in item.anchors[-3:]], [
            ("DEVELOPMENT_FILED_STUDY_TITLE", 30), ("DEVELOPMENT_FILED_STUDY_RESULTS_HEADING", 31),
            ("DEVELOPMENT_FILED_STUDY_RESULT", 31),
        ])
        self.assertTrue(_dated_attribute_matches(item.assertion, item.anchors, item.temporal.to_dict(),
                                                 DATED_STUDY_POLICY_V4))
        self.assertFalse(_dated_attribute_matches(item.assertion, item.anchors[:-1], item.temporal.to_dict(),
                                                  DATED_STUDY_POLICY_V4))

    @unittest.skipUnless(
        os.getenv("AU_REE_COHORT_ATTRIBUTE_ASSETS") and os.getenv("AU_REE_COHORT_ATTRIBUTE_MANIFEST"),
        "fixed expanded manifest and exact Charley Creek source are required",
    )
    def test_charley_exchange_release_on_exact_original(self):
        settings = load_profile(ROOT / "config/research_profiles/au_ree_census_evidence_fill_v2.json")
        spec = json.loads(settings.attribute_milestones_path.read_bytes())
        manifest = json.loads(Path(os.environ["AU_REE_COHORT_ATTRIBUTE_MANIFEST"]).read_bytes())
        binding, = [row for row in spec["bindings"] if row["case_id"] == "charley-creek-scoping-results-exchange-release"]
        edition, = [row for row in manifest["editions"] if row["receipt_sha256"] == binding["receipt_sha256"]]
        self.assertEqual(edition["sha256"], "40b378004d36b7b852cb7990438a126a84b0827a0ec4042ad3f7524923622f70")
        self.assertEqual(edition["project_ids"], ["AU-d9fb1b1e3e2ec9fa0851"])
        cas = ContentStore(Path(os.environ["AU_REE_COHORT_ATTRIBUTE_ASSETS"]))
        document = DocumentCache().pdf(cas.read(edition["sha256"]), edition["sha256"], 2)
        actual = read_milestone_evidence(binding, edition, document,
                                         validate_edition_proofs(cas, edition, settings.timezone),
                                         settings.research_cutoff.isoformat())
        self.assertEqual((actual[0], actual[2], actual[3], actual[5], actual[-1].status),
                         ("STUDY_RESULTS_RELEASED", "HISTORICAL_EVENT", "2013-04-15", "2013-04-15", "ELIGIBLE"))
        self.assertEqual({(anchor.role, anchor.page) for anchor in actual[-2]}, {
            ("DEVELOPMENT_EXCHANGE_COVER", 1), ("DEVELOPMENT_STUDY_RESULTS_HEADING", 2),
            ("DEVELOPMENT_PUBLICATION_DATE", 2), ("DEVELOPMENT_PROJECT_SCOPE", 2),
            ("DEVELOPMENT_STAGE_CLAIM", 2),
        })

    @unittest.skipUnless(os.getenv("AU_REE_CHARLEY_CREEK_PDF"), "exact Charley Creek source required")
    def test_charley_exchange_notice_readback_from_public_bytes(self):
        settings = load_profile(ROOT / "config/research_profiles/au_ree_census_evidence_fill_v2.json")
        spec = json.loads(settings.attribute_milestones_path.read_bytes())
        binding, = [row for row in spec["bindings"] if row["case_id"] == "charley-creek-scoping-results-exchange-release"]
        digest = "40b378004d36b7b852cb7990438a126a84b0827a0ec4042ad3f7524923622f70"
        self.assertEqual(binding["source_sha256"], digest)
        content = Path(os.environ["AU_REE_CHARLEY_CREEK_PDF"]).read_bytes()
        document = DocumentCache().pdf(content, digest, 2)
        native = {"sha256": digest, "source_key": "exact-issuer-bytes", "acquired_at": None, "reacquired_at": None}
        actual = read_milestone_evidence(binding, native, document, (), settings.research_cutoff.isoformat())
        self.assertEqual((actual[0], actual[2], actual[3], actual[5], actual[-1].status),
                         ("STUDY_RESULTS_RELEASED", "HISTORICAL_EVENT", "2013-04-15", "2013-04-15", "CANDIDATE"))

    @unittest.skipUnless(
        os.getenv("AU_REE_MILESTONE_ASSETS") and os.getenv("AU_REE_MILESTONE_MANIFEST"),
        "fixed 144-SHA manifest and source CAS are required",
    )
    def test_frozen_issuer_evidence_cross_checks_completed_and_future_claims(self):
        # Source document statements checked independently at the bound physical pages.
        expected = {
            "koppamurra-pfs-asserted-date-unreported": ("COMPLETED", "CANDIDATE", None, None),
            "koppamurra-dfs-engineering-plan": ("PLANNED", "ELIGIBLE", None, None),
            "donald-phase-one-dfs-completed": ("COMPLETED", "ELIGIBLE", "2023-04", 4),
            "donald-phase-two-pfs-completed": ("COMPLETED", "ELIGIBLE", "2023-06", 3),
            "balranald-dfs-completed": ("COMPLETED", "ELIGIBLE", "2022", 4),
        }
        with TemporaryDirectory() as directory:
            receipt = review_milestones(
                PROFILE, Path(os.environ["AU_REE_MILESTONE_MANIFEST"]), Path(os.environ["AU_REE_MILESTONE_ASSETS"]),
                BINDINGS, Path(directory),
            )
        self.assertEqual(receipt["status"], "PASS")
        actual = {
            row["case_id"]: (row["claim_state"], row["temporal_decision"]["status"], row["event_date"],
                             row["shadow_ordinal"])
            for row in receipt["cases"]
        }
        self.assertEqual(actual, expected)
        self.assertEqual(receipt["source_manifest_unique_sha256"], 144)
        self.assertEqual(receipt["formal_project_criterion_delta"], 0)
        phases = [row["raw_observation"]["scope_id"] for row in receipt["cases"] if row["case_id"].startswith("donald")]
        self.assertEqual(len(set(phases)), 2)
