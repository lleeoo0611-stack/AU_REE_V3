import json
import unittest
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.development import bind_native_quote
from au_ree_v3.documents import DocumentError, PDFDocument
from au_ree_v3.exchange_listing import ASX_DIRECTORY, ASXDirectory
from au_ree_v3.issuer_publication import (
    NSW_PUBLIC_ATTACHMENT, PUBLICATION_SCHEMA, completed_months, current_window_start, file_url,
    index_url, is_index_url, parse_index, select_latest,
    verify_publisher_edition,
)
from au_ree_v3.issuer_status import (
    INDEX_POLICY_SHA, OPERATOR_POLICY_SHA, OPERATOR_ROLE, POLICY_SHA, ROLLING_INDEX_POLICY_SHA, ROLLING_SCOPE_SCHEMA,
    _bind_operator_roles, _tenement_scope_claims,
    assertion_matches, bind_index_scope, current_claims, discover_named_project_witnesses, index_assertion_matches,
    issuer_policy_supports, matches_public_index, operator_assertion_matches, public_index_fields, review_issuer_status,
)


SHA = "a" * 64
ZONE = ZoneInfo("Asia/Taipei")


def claim(text):
    doc = PDFDocument(SHA, (text,), "synthetic")
    return current_claims(doc, {"source_key": "issuer-test"}, SimpleNamespace(name="Beacon Project"), "Acacia Metals Ltd", "ACA")


class RollingIssuerStatusTest(unittest.TestCase):
    project = SimpleNamespace(name="Beacon Project", project_id="beacon", listing_code="ACA")
    issuer = "Acacia Metals Ltd"
    cutoff = date(2026, 11, 30)
    case = {
        "project_id": "beacon", "code": "ACA", "index_lookup_reason": "NO_VERIFIED_EDITION",
        "operator_lookup_reason": "EXACT_CURRENT_ISSUER_PUBLICATION_UNPROVEN", "targets": {},
    }

    def test_calendar_age_uses_completed_months_and_clamps_short_months(self):
        self.assertEqual(current_window_start(date(2028, 2, 29), 36), date(2025, 3, 1))
        self.assertEqual(current_window_start(self.cutoff), date(2025, 12, 1))
        self.assertEqual(current_window_start(self.cutoff, 36), date(2023, 12, 1))
        self.assertEqual(completed_months(date(2026, 1, 31), date(2026, 2, 28)), 1)
        self.assertEqual(completed_months(date(2026, 1, 31), date(2026, 2, 27)), 0)

    def directory(self, listed_name):
        digest = "c" * 64
        day = self.cutoff.isoformat()
        proof = TemporalEvidence(digest, "PUBLISHER_EDITION_RECORD", day, f"sha256:{digest}#row:1", digest)
        decision = evaluate_temporal(source_sha256=digest, cutoff=day, effective_date=day, evidence=(proof,))
        return ASXDirectory(
            {"exchange": "ASX", "edition_date": day, "source_url": ASX_DIRECTORY, "source_sha256": digest,
             "source_capture_sha256": "e" * 64, "temporal_decision": decision.to_dict()},
            {"ACA": {"legal_name": listed_name, "csv_row": 4, "quote": f"{listed_name},ACA,Materials"}},
        )

    def review(self, directory, months, announcements):
        spec = {
            "schema": ROLLING_SCOPE_SCHEMA, "cutoff": self.cutoff.isoformat(), "policy_sha256": POLICY_SHA,
            "index_policy_sha256": INDEX_POLICY_SHA, "operator_policy_sha256": OPERATOR_POLICY_SHA,
            "rolling_index_policy_sha256": ROLLING_INDEX_POLICY_SHA, "cases": [self.case],
        }
        documents, editions, records = {}, {}, {}
        for number, (day, text) in enumerate(announcements):
            digest = sha256(text.encode()).hexdigest()
            capture, proof_digest = (sha256(f"{name}{number}".encode()).hexdigest() for name in ("capture", "proof"))
            key = f"2924-0310000{number}-3A9999{number}"
            proof = TemporalEvidence(digest, "PUBLISHER_EDITION_RECORD", day, f"{index_url('ACA')}#{key}", proof_digest)
            index_body = json.dumps({"data": {"symbol": "ACA", "displayName": self.issuer, "xid": "x", "items": [
                {"date": day + "T00:00:00Z", "documentKey": key},
            ]}})
            records[proof_digest] = json.dumps({
                "kind": "ASX_OFFICIAL_INDEX", "code": "ACA", "document_key": key, "index": {
                    "body": index_body, "url": index_url("ACA"), "sha256": sha256(index_body.encode()).hexdigest(),
                },
            }).encode()
            records[digest] = text.encode()
            editions[capture] = {
                "kind": "pdf", "sha256": digest, "receipt_sha256": capture, "url": file_url(key),
                "source_key": "issuer-test", "project_ids": [self.project.project_id],
                "acquired_at": "2026-11-30T12:00:00Z", "reacquired_at": "2026-11-30T13:00:00Z",
                "temporal_evidence": [{"kind": "PUBLISHER_EDITION_RECORD"}], "proofs": (proof,),
            }
            documents[digest] = PDFDocument(digest, (text,), "synthetic")
        cache = SimpleNamespace(pdf=lambda _, digest: documents[digest])
        with TemporaryDirectory() as directory_path:
            path = Path(directory_path) / "issuer.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            settings = SimpleNamespace(research_cutoff=self.cutoff, timezone=ZONE, issuer_status_path=path,
                                       project_holders_path=None, issuer_announcement_window_months=months)
            with (patch("au_ree_v3.issuer_status.load_asx_directory", return_value=directory),
                  patch("au_ree_v3.issuer_status.validate_edition_proofs",
                        side_effect=lambda _, edition, __: edition["proofs"])):
                return review_issuer_status(settings, {"beacon": self.project}, editions, set(editions),
                                            SimpleNamespace(read=records.__getitem__), cache)

    def test_newest_verified_project_announcement_uses_filing_day_and_official_listing(self):
        announcements = [
            ("2024-05-12", "Our Beacon Project was named in the exploration update."),
            ("2025-04-14", "Our Beacon Project returned new assays."),
            ("2026-11-29", "The Company announces the AGM results."),
            ("2026-12-01", "Our Beacon Project issued a further update."),
        ]
        directory = self.directory("ACACIA METALS LIMITED")
        rows, found = self.review(directory, 36, announcements)
        self.assertEqual(len(found), 2)
        row, claim, _, temporal = found[0]
        self.assertEqual(row["verified_announcement"]["public_on"], "2025-04-14")
        self.assertEqual(row["verified_announcement"]["announcement_age_months"], 19)
        self.assertEqual(temporal.earliest_proven_public_date, "2025-04-14")
        self.assertEqual(temporal.reacquired_at, "2026-11-30T13:00:00Z")
        self.assertIsNone(temporal.effective_date)
        self.assertEqual(claim.policy_sha256, ROLLING_INDEX_POLICY_SHA)
        metadata = {"policy_sha256": claim.policy_sha256, "publication_date": temporal.publication_date,
                    **public_index_fields(claim.index_evidence)}
        self.assertTrue(matches_public_index(metadata, "ASX_CODE", "ACA"))
        self.assertFalse(matches_public_index({**metadata, "announcement_age_months": 0}, "ASX_CODE", "ACA"))
        self.assertFalse(matches_public_index({**metadata, "issuer_asx_directory_edition_date": "2026-12-01"},
                                              "ASX_CODE", "ACA"))
        assertion = SimpleNamespace(attribute_kind=claim.kind, controlled_term=claim.controlled, scope=claim.scope,
                                    source_term=claim.anchors[0].quote, publication_date=temporal.publication_date)
        self.assertTrue(index_assertion_matches(assertion, claim.anchors, temporal.to_dict(), claim.index_evidence,
                                                policy=claim.policy_sha256))
        self.assertFalse(self.review(directory, 12, announcements)[1])
        mismatch_rows, mismatch_claims = self.review(self.directory("Garnet Metals Ltd"), 36, announcements)
        self.assertFalse(mismatch_claims)
        self.assertEqual(mismatch_rows[0]["reason"], "EXCHANGE_CODE_ENTITY_DIFFERS_FROM_VERIFIED_PROJECT_ISSUER")
        self.assertEqual(mismatch_rows[0]["verified_announcement"], row["verified_announcement"])

    def test_separate_exact_editions_with_tied_publication_are_not_silently_selected(self):
        rows, found = self.review(self.directory(self.issuer), 36, [
            ("2024-05-12", "Our Beacon Project released assay results."),
            ("2024-05-12", "Our Beacon Project confirmed an exploration update."),
        ])
        self.assertFalse(found)
        self.assertEqual(rows[0]["reason"], "CONFLICTING_CURRENT_ANNOUNCEMENT_ORDER")


class SelfDescribedOperatorTest(unittest.TestCase):
    issuer = "Acacia Metals Limited"
    project = SimpleNamespace(name="Beacon Project")
    interest = "We hold 60% of the exploration tenements for the Beacon Project."
    operation = "The Company is manager and operator of the Beacon Project."

    def test_scope_discovery_preserves_original_position_and_rejects_neighbour(self):
        neighbouring = "Our Dune Project is adjacent to the Beacon Project."
        owned = "Our Beacon Project returned higher assay values."
        document = PDFDocument(SHA, (f"{neighbouring}\n\n{owned}",), "fixture")
        witnesses = tuple(discover_named_project_witnesses(document, "edition", self.project))
        self.assertEqual(len(witnesses), 1)
        self.assertEqual(witnesses[0]["quote"], owned)
        anchor = bind_index_scope(document, "edition", self.project, witnesses[0])
        self.assertEqual(anchor.quote, owned)
        self.assertEqual(anchor.text_span["start"], len(neighbouring) + 1)
        regional = PDFDocument(SHA, ("Our tenements cover the Beacon Craton Province in central Australia.",), "fixture")
        self.assertEqual(tuple(discover_named_project_witnesses(regional, "edition", self.project)), ())
        legal_name = PDFDocument(SHA, ("Beacon Rare Earths Limited (ASX: BEA) announced its AGM votes.",), "fixture")
        self.assertEqual(tuple(discover_named_project_witnesses(legal_name, "edition", self.project)), ())

    def bind(self, interest=None, operation=None, *, issuer=None, scope="Beacon"):
        tenure, activity = interest or self.interest, operation or self.operation
        document = PDFDocument(SHA, (self.issuer, tenure, activity), "synthetic")
        witness = {"scope": scope, **{field: {"page": page, "quote": quote} for field, page, quote in (
            ("issuer", 1, self.issuer), ("tenement_interest", 2, tenure), ("operation", 3, activity),
        )}}
        return _bind_operator_roles(document, {"source_key": "issuer-test"}, self.project, witness, issuer or self.issuer)

    def test_independent_exact_witnesses_are_display_only_typed_developer(self):
        result = self.bind()
        self.assertEqual((result.kind, result.controlled, result.role), ("DEVELOPER", self.issuer, OPERATOR_ROLE))
        self.assertEqual(result.policy_sha256, OPERATOR_POLICY_SHA)
        self.assertEqual([anchor.page for anchor in result.anchors], [1, 2, 3])
        self.assertTrue(issuer_policy_supports(OPERATOR_POLICY_SHA, "DEVELOPER", OPERATOR_ROLE))
        self.assertFalse(issuer_policy_supports(OPERATOR_POLICY_SHA, "ASX_CODE", OPERATOR_ROLE))
        self.assertFalse(issuer_policy_supports(OPERATOR_POLICY_SHA, "DEVELOPER", "CURRENT_PROJECT_HOLDER"))

    def test_interest_alone_future_and_third_party_are_blocked(self):
        for activity in (
            "We hold an interest in the Beacon Project.",
            "The Company will operate the Beacon Project.",
            "The Company is not the operator of the Beacon Project.",
            "The Beacon Project is operated by Garnet Limited.",
            "We operate Quartz Project.",
            "We manage marketing for the Beacon Project.",
            "The Beacon Project crushing facility is operated by Acacia Metals Limited.",
        ):
            with self.subTest(activity=activity), self.assertRaisesRegex(DocumentError, "OPERATOR_RELATIONSHIP_UNBOUND"):
                self.bind(operation=activity)
        for tenure in ("We own 60% of the Beacon Project.", "We hold the pollution licence at the Beacon Project.",
                       "We hold 0% of the mining leases for Beacon Project."):
            with self.subTest(tenure=tenure), self.assertRaisesRegex(DocumentError, "TENEMENT_INTEREST_UNBOUND"):
                self.bind(interest=tenure)
        with self.assertRaisesRegex(DocumentError, "IDENTITY_UNBOUND"):
            self.bind(issuer="Garnet Limited")

    def test_replay_enforces_both_quotes_and_the_local_twelve_month_window(self):
        result = self.bind()
        specification = {"role": result.role, "scope": result.scope, "attribute_kind": result.kind,
                         "controlled_term": result.controlled}
        for publication, expected in (("2025-11-28", False), ("2025-11-29", True),
                                      ("2026-11-28", True), ("2026-11-29", False)):
            with self.subTest(publication=publication):
                assertion = SimpleNamespace(**specification, publication_date=publication)
                temporal = {"earliest_proven_public_date": publication, "cutoff": "2026-11-28", "observation_role": "DOCUMENT"}
                self.assertEqual(operator_assertion_matches(assertion, result.anchors, temporal), expected)
                self.assertFalse(operator_assertion_matches(assertion, result.anchors[:2], temporal))

    def test_signed_lease_schedule_preserves_scope_and_distinct_roles(self):
        fields = {
            "project": "Name Of Operation Beacon Rare Earth Mine",
            "operation": "Name Of Operator Acacia Metals Limited",
            "leases": "Mining Leases # ML 1234 & ML 5678",
            "tenement_interest": "Name Of Holder Of Mining Lease Acacia Metals Limited",
            "issuer": ("I certify that this report is an accurate record for Beacon Project "
                       "and I am authorised to make this statement on behalf of Acacia Metals Limited."),
        }
        for title, edits, expected in (
            ("signed", {}, self.issuer),
            ("different operator", {"operation": "Name Of Operator Garnet Limited"}, None),
            ("only water licences", {"leases": "Water Licence # WAL1234"}, None),
            ("different project", {"project": "Name Of Operation Quartz Rare Earth Mine"}, None),
        ):
            with self.subTest(title=title):
                rows = {**fields, **edits}
                document = PDFDocument(SHA, ("Summary", "\n".join(rows.values())), "synthetic")
                witness = {"scope": "Beacon", **{field: {"page": 2, "quote": quote} for field, quote in rows.items()}}
                if expected is None:
                    with self.assertRaisesRegex(DocumentError, "LEASE_SCHEDULE_UNBOUND"):
                        _bind_operator_roles(document, {"source_key": "issuer-test"}, self.project, witness, None)
                else:
                    result = _bind_operator_roles(document, {"source_key": "issuer-test"}, self.project, witness, None)
                    self.assertEqual(result.controlled, expected)
                    self.assertEqual(len(result.anchors), 5)

    def test_official_nsw_index_binds_dated_public_attachment_version(self):
        locator = ("https://majorprojects.planningportal.nsw.gov.au/prweb/PRRestService/mp/01/getContent"
                   "?AttachRef=SSD-5285-PA-53%2120260327T043132.992+GMT")
        url = "https://www.planningportal.nsw.gov.au/issuer-annual-review"
        raw = (f'<article><footer><time datetime="2026-11-26T08:01:19+11:00">26 November</time></footer>'
               f'<div><h3>Content Url</h3><a href="{locator}">Annual Review</a></div>'
               '<div><h3>Is Public</h3>On</div></article>')
        receipt = {"requested_url": locator, "final_url": locator}
        edition = {"sha256": SHA, "receipt_sha256": "b" * 64, "url": locator, "final_url": locator}
        for body, expected in ((raw, True), (raw.replace("On</div>", "Off</div>"), False),
                               (raw.replace("SSD-5285-PA-53", "SSD-5285-PA-54"), False),
                               (raw.replace("2026-11-26", "2026-01-26"), False)):
            index = {"url": url, "final_url": url, "sha256": sha256(body.encode()).hexdigest(),
                     "body": body, "http_status": 200}
            record = {"schema": PUBLICATION_SCHEMA, "source_sha256": SHA, "capture_sha256": "b" * 64,
                      "kind": NSW_PUBLIC_ATTACHMENT, "index": index}
            if expected:
                proof = verify_publisher_edition(record, receipt=receipt, edition=edition,
                                                 timezone=ZONE, reference_sha="c" * 64)
                self.assertEqual(proof.public_on, "2026-11-26")
            else:
                with self.assertRaises(ValueError):
                    verify_publisher_edition(record, receipt=receipt, edition=edition,
                                             timezone=ZONE, reference_sha="c" * 64)


class IssuerStatusTest(unittest.TestCase):
    def test_three_explicit_issuer_operator_or_holder_witnesses_each_yield_typed_fields(self):
        for link, expected in (
            ("The company is the operator of Beacon Project.", "CURRENT_PROJECT_OPERATOR"),
            ("Acacia Metals operates the Beacon Project.", "CURRENT_PROJECT_OPERATOR"),
            ("The company holds 100% of Beacon Project.", "CURRENT_PROJECT_HOLDER"),
        ):
            with self.subTest(link=link):
                rows, reason = claim("Acacia Metals Ltd (ASX: ACA)\n\n" + link)
                self.assertIsNone(reason)
                self.assertEqual(rows["ASX_CODE"].controlled, "ACA")
                self.assertEqual(rows["UNLISTED_COMPANY"].controlled, "ASX_LISTED")
                self.assertEqual(rows["DEVELOPER"].role, expected)

    def test_listing_proof_does_not_imply_the_ticker_or_operator(self):
        rows, reason = claim("Acacia Metals Ltd (ASX: DEF)\n\nOur Beacon Project covers two deposits.")
        self.assertIsNone(reason)
        self.assertEqual(set(rows), {"UNLISTED_COMPANY"})
        self.assertEqual(claim("Acacia Metals Ltd\n\nAurora Metals operates the Beacon Project.")[1], "SUBJECT_AMBIGUOUS")

    def test_future_transfer_and_unbound_corporate_notice_leave_all_fields_open(self):
        for text in ("Acacia Metals Ltd - ASX Code: ACA\n\nThe company will own Beacon Project.",
                     "Acacia Metals Ltd - ASX Code: ACA\n\nThe company announces the AGM votes."):
            self.assertEqual(claim(text), ({}, "SUBJECT_AMBIGUOUS"))

    def test_two_operator_names_conflict_without_erasing_issuer_evidence(self):
        heading = "Acacia Metals Ltd (Acacia or the Company) (ASX: ACA)\n\n"
        scope = "Acacia is assessing opportunities for its Beacon and Quartz projects.\n\n"
        operated = "The Beacon Project is operated by Garnet Limited."
        rows, reason = claim(heading + scope + operated)
        self.assertIsNone(reason)
        self.assertEqual(rows["DEVELOPER"].controlled, "Garnet Limited")
        rows, reason = claim(heading + scope + operated + "\n\nThe Beacon Project is operated by Zircon Limited.")
        self.assertNotIn("DEVELOPER", rows)
        self.assertEqual(reason["DEVELOPER"], "CONFLICTING_CURRENT_OPERATOR_EVIDENCE")
        self.assertIn("ASX_CODE", rows)

    def test_latest_uses_public_timestamp_in_research_timezone(self):
        dates = ["2025-11-28T16:00:00Z", "2026-11-28T15:59:59Z", "2026-11-28T16:00:00Z"]
        raw = {"data": {"displayName": "Acacia Metals", "symbol": "ACA", "xid": "x", "items": [
            {"date": instant, "documentKey": f"2924-0310000{index}-3A9999{index}"} for index, instant in enumerate(dates)
        ]}}
        source = parse_index(json.dumps(raw), "ACA")
        selected, error = select_latest(source, date(2026, 11, 28), ZONE)
        self.assertIsNone(error)
        self.assertEqual(selected["date"], dates[1])
        subset = {"items": [{"date": "2024-09-20T08:00:00Z", "documentKey": "2924-03100009-3A99999"}]}
        self.assertEqual(select_latest(subset, date(2026, 11, 28), ZONE), (None, "NO_ANNOUNCEMENT_IN_WINDOW"))
        tied = {"items": [selected, {**selected, "documentKey": "2924-03100009-3A99999"}]}
        self.assertEqual(select_latest(tied, date(2026, 11, 28), ZONE), (None, "ANNOUNCEMENT_ORDER_AMBIGUOUS"))

    def test_official_index_proof_binds_exact_sha_after_cutoff_capture(self):
        key = "2924-03100001-3A99991"
        url = file_url(key)
        raw = json.dumps({"data": {"displayName": "Acacia Metals", "symbol": "ACA", "xid": "x", "items": [
            {"date": "2026-11-25T00:00:00Z", "documentKey": key}]}})
        receipt = {"requested_url": url, "final_url": url}
        edition = {"sha256": SHA, "receipt_sha256": "b" * 64, "url": url, "final_url": url}
        record = {"schema": PUBLICATION_SCHEMA, "source_sha256": SHA, "capture_sha256": "b" * 64,
                  "kind": "ASX_OFFICIAL_INDEX", "code": "ACA", "document_key": key, "index": {
                      "body": raw, "sha256": sha256(raw.encode()).hexdigest(), "http_status": 200,
                      "url": index_url("ACA"), "final_url": index_url("ACA")}}
        proof = verify_publisher_edition(record, receipt=receipt, edition=edition, timezone=ZONE, reference_sha="c" * 64)
        result = evaluate_temporal(source_sha256=SHA, cutoff="2026-11-28", observation_role="DOCUMENT",
                                   acquired_at="2026-11-29T00:00:00+00:00", evidence=(proof,))
        self.assertEqual(result.reason, "EXACT_EDITION_PUBLIC_BY_CUTOFF")
        with self.assertRaises(ValueError):
            verify_publisher_edition(record, receipt=receipt, edition={**edition, "same_url_predecessor_sha256": ["d" * 64]},
                                     timezone=ZONE, reference_sha="c" * 64)

    def test_same_tenement_links_current_issuer_listing_without_inheriting_operator(self):
        header = "Tenement table Tenement Number Project Area % Interest Held at end of quarter"
        row = "EL 1234 Aurora Belt 100%"
        issuer, listed = "Acacia Metals Ltd", "Acacia Metals Ltd (ASX: ACA, Acacia or Company)"
        earlier = ("The Beacon Prospect is within EL 1234 and is 100% held by Marsh Exploration Pty Ltd, "
                   "a wholly-owned subsidiary of Acacia Metals Ltd (ASX: ACA or Company).")
        original_sha = "d" * 64
        reference = PDFDocument(original_sha, (earlier,), "synthetic")
        witness = bind_native_quote(reference, "archive", 1, earlier, "CURRENT_PROJECT_TENEMENT_IDENTITY")
        cutoff = "2026-11-28"

        def eligible(digest, on):
            return evaluate_temporal(source_sha256=digest, cutoff=cutoff, observation_role="DOCUMENT", evidence=(
                TemporalEvidence(digest, "PUBLISHER_EDITION_RECORD", on, "test-edition", "b" * 64),
            ))

        source = {"receipt_sha256": "e" * 64, "url": "https://example.org/original.pdf"}
        bridge = (witness, eligible(original_sha, "2025-09-01"), source)
        document = PDFDocument(SHA, (header + "\n" + row, listed), "synthetic")
        route = {field: {"page": page, "quote": quote} for field, page, quote in (
            ("issuer_name", 2, issuer), ("ticker", 2, listed), ("schedule_header", 1, header), ("schedule_row", 1, row),
        )}
        project = SimpleNamespace(name="Beacon Kaolin Project", project_id="test-project")
        claims, reasons = _tenement_scope_claims(document, {"source_key": "latest"}, project, issuer, "ACA", route, bridge)
        self.assertEqual(set(claims), {"ASX_CODE", "UNLISTED_COMPANY"})
        self.assertEqual(reasons, {"DEVELOPER": "TENEMENT_INTEREST_DOES_NOT_ATTEST_CURRENT_PROJECT_OPERATOR"})
        claim = claims["ASX_CODE"]
        self.assertTrue(all(anchor.source_sha == SHA for anchor in claim.anchors))
        temporal = eligible(SHA, "2026-10-29").to_dict()
        assertion = SimpleNamespace(project_id=project.project_id, attribute_kind=claim.kind, source_sha256=SHA,
                                    controlled_term=claim.controlled, scope=claim.scope, publication_date="2026-10-29")
        self.assertTrue(assertion_matches(assertion, claim.anchors, temporal, claim.scope_evidence))
        self.assertFalse(assertion_matches(assertion, claim.anchors, temporal))
        self.assertFalse(assertion_matches(assertion, claim.anchors, temporal, {**claim.scope_evidence, "tenement": "EL 9876"}))
        late = eligible(original_sha, "2026-11-29").to_dict()
        self.assertFalse(assertion_matches(assertion, claim.anchors, temporal, {**claim.scope_evidence, "temporal_decision": late}))
        mismatch = "EL 2468 Aurora Belt 100%"
        alternate = PDFDocument(SHA, (header+"\n"+mismatch, listed), "synthetic")
        route["schedule_row"] = {"page": 1, "quote": mismatch}
        self.assertEqual(_tenement_scope_claims(alternate, {"source_key": "latest"}, project, issuer, "ACA", route, bridge),
                         ({}, "EXACT_CURRENT_TENEMENT_AND_PROJECT_SCOPE_UNPROVEN"))

    def test_native_scope_and_independent_index_bind_listing_without_a_pdf_ticker(self):
        quote = "The company's Beacon Project includes the Dune deposit."
        document = PDFDocument(SHA, (quote,), "synthetic")
        scope = bind_index_scope(document, "captured-edition", SimpleNamespace(name="Beacon Project"),
                                 {"scope": "Beacon", "page": 1, "quote": quote})
        key, code = "2924-03100001-3A99991", "ACA"
        index = {"code": code, "document_key": key, "index_url": index_url(code), "index_sha256": "b" * 64,
                 "record_sha256": "c" * 64, "issuer": "Acacia Metals Limited"}
        assertion = dict(attribute_kind="ASX_CODE", controlled_term=code, source_term=quote, scope="Beacon")

        def matches(publication, proof=None, **changes):
            source_proof = TemporalEvidence(SHA, "PUBLISHER_EDITION_RECORD", publication,
                                           f"{index_url(code)}#{key}", index["record_sha256"])
            temporal = evaluate_temporal(source_sha256=SHA, cutoff="2026-11-28", observation_role="DOCUMENT",
                                         evidence=(source_proof,)).to_dict()
            return index_assertion_matches(SimpleNamespace(**{**assertion, **changes, "publication_date": publication}),
                                           (scope,), temporal, {**(proof or index), "public_on": publication})

        self.assertTrue(matches("2026-11-19"))
        self.assertFalse(matches("2025-11-28"))
        self.assertFalse(matches("2026-11-29"))
        self.assertFalse(matches("2026-11-19", {**index, "record_sha256": "d" * 64}))
        self.assertFalse(matches("2026-11-19", controlled_term="OLD"))
        self.assertFalse(matches("2026-11-19", attribute_kind="DEVELOPER"))
        self.assertFalse(issuer_policy_supports(INDEX_POLICY_SHA, "DEVELOPER"))
        self.assertTrue(is_index_url(index_url(code)))
        self.assertFalse(is_index_url(index_url(code) + "&token=ignored"))

    def test_generic_scope_requires_its_named_parent_and_avoids_neighbor_misassignment(self):
        project = SimpleNamespace(name="Beacon Project — Area 1 resource scope")
        wrong = "Area 1 drilling reached bedrock at a nearby project."
        right = "At Beacon, the drill results for Area 1 followed an infill campaign."
        neighbor = "Targets are located adjacent to Beacon at Area 1."
        for quote in (wrong, neighbor):
            with self.subTest(quote=quote), self.assertRaises(DocumentError):
                bind_index_scope(PDFDocument(SHA, (quote,), "synthetic"), "scope", project,
                                 {"scope": "Area 1", "page": 1, "quote": quote})
        anchor = bind_index_scope(PDFDocument(SHA, (right,), "synthetic"), "scope", project,
                                  {"scope": "Area 1", "page": 1, "quote": right})
        self.assertEqual(anchor.quote, right)


if __name__ == "__main__":
    unittest.main()
