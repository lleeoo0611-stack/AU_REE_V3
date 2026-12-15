"""Decision 29 replay and legal-role regressions."""

from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile
from unittest import TestCase
from zoneinfo import ZoneInfo

from au_ree_v3.contracts import canonical_json
from au_ree_v3.documents import PDFDocument
from au_ree_v3.government_title_editions import (
    ceased_nt_title, live_holders, review_title_editions, title_identity, verify_native_title_scope,
)
from au_ree_v3.registry import Project
from au_ree_v3.sources import CAPTURE_SCHEMA, ContentStore
from au_ree_v3.study_freeze import seal_acquisition


QLD = "https://spatial-gis.information.qld.gov.au/arcgis/rest/services/Economy/MinesPermitsCurrent/MapServer/3/query?f=json"
NSW = ("https://public-gs.geoscience.nsw.gov.au/geoserver/ows?request=GetFeature"
       "&typeNames=mining-and-exploration%3Atitles_title_granted")
NT = "https://geoscience.nt.gov.au/contents/prod/Downloads/NT_MineralTitles_kml.zip"
CLOCK = "2026-11-30T13:58:12.582920+00:00"
TITLE = "EL123"
PROJECT = "project"
BINDING = {"project_id": PROJECT, "tenement_id": TITLE}


def legal_scope(binding, title, project):
    return {"title": title, "source_sha256": "1" * 64, "locator": "PDF page 10"}


def _review(tmp_path, jurisdiction, body, url, *, mime="application/json", kind="json", event_changes=None, scope=legal_scope):
    timezone = ZoneInfo("Asia/Taipei")
    assets = ContentStore(tmp_path / "cas")
    raw = canonical_json(body).encode() if isinstance(body, dict) else body
    digest = assets.put(raw)
    receipt = {"requested_url": url, "final_url": url, "acquired_at": CLOCK, "acquired_at_utc": CLOCK,
               "http_status": 200, "schema": CAPTURE_SCHEMA, "status": "PUBLIC_CAPTURED",
               "method": "ANONYMOUS_HTTPS_GET", "kind": kind, "response_mime": mime, "sha256": digest, "bytes": len(raw)}
    receipt_sha = assets.register_capture(receipt)
    event = {"url": url, "sha256": digest, "receipt_sha256": receipt_sha, "completed_at": CLOCK,
             "started_at": CLOCK, "response_mime": mime, "http_status": 200, "bytes": len(raw)}
    freeze = seal_acquisition([event | (event_changes or {})], timezone=timezone, sealed_at=CLOCK)
    freeze_path = tmp_path / "freeze.json"
    freeze_path.write_text(canonical_json(freeze))
    settings = SimpleNamespace(timezone=timezone, research_cutoff=date(2026, 11, 30), acquisition_freeze_path=freeze_path)
    spec = {"schema": "government-title-editions-v1", "sources": {
        jurisdiction: {"source_sha256": digest, "receipt_sha256": receipt_sha}},
        "bindings": [BINDING | {"jurisdiction": jurisdiction}]}
    return review_title_editions(spec, settings, {PROJECT: object()}, scope, assets)[PROJECT][0]


def _qld(status="Granted", **extra):
    return {"features": [{"attributes": {"displayname": TITLE, "permitstatus": status,
                         "approvedate": 1652659200000, "expirydate": 1810339200000,
                         "authorisedholdername": "Native Legal Pty Ltd"}}], **extra}


def _placemark(name, role, interest, number, status="Current"):
    fields = {"TITLEID": TITLE, "STATUS": status, "HLD_TYPE": role, "PTY_NAME": name, "PCT": interest,
              "DT_GRNT": "20210902000000", "DT_EXPIRY": "20270901000000", "DT_EFFECT": "20210902000000",
              "UNIQ_ID": number, "TS_TYPE": "Grant"}
    tags = "".join(f'<SimpleData name="{key}">{value}</SimpleData>' for key, value in fields.items())
    return f'<Placemark><SchemaData schemaUrl="#kml_schema_ft_MIN_TITLE_EXPL_GRNT">{tags}</SchemaData></Placemark>'



class GovernmentTitleEditionTests(TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.temp = Path(temporary)

    def test_title_capture_is_edition_with_separate_http_roles(self):
        outcome = _review(self.temp, "QLD", _qld(), QLD, event_changes={"last_modified": "Sat, 28 Nov 2026 20:41:41 GMT"})
        holder, = outcome["holders"]
        assert holder["legal_name"] == "Native Legal Pty Ltd"
        evidence = holder["evidence"]
        assert evidence["edition_basis"] == "CAPTURE_AS_EDITION"
        assert evidence["effective_on"] == "2026-11-30"
        assert evidence["acquired_at_local"] == "2026-11-30T21:58:12.582920+08:00"
        assert evidence["response_headers"] == [
            ["Content-Type", "application/json"], ["Last-Modified", "Sat, 28 Nov 2026 20:41:41 GMT"],
        ]
        assert evidence["title_granted_on"] == "2022-05-16"
        assert holder["holder_role"] == "REGISTERED_TITLE_HOLDER"
        assert title_identity("EL 00123") == TITLE


    def test_ceased_title_is_only_valid_for_historical_geometry(self):
        schema = "#kml_schema_ft_TITLES_MIN_HISTORICAL"
        day = date(2026, 11, 30)
        fields = dict(TITLEID=TITLE, STATUS="Historical", HLD_TYPE="Holder", PTY_NAME="Copper Ltd",
                      UNIQ_ID="45", TS_TYPE_CD="CESS", TS_TYPE="Ceased", ACTIVE="N", PCT="100",
                      DT_GRNT="20190101000000", DT_CEASED="20241021000000")
        prior = ceased_nt_title(fields, schema, 4, day)
        self.assertEqual((prior.grant, prior.expiry), (date(2019, 1, 1), date(2024, 10, 21)))
        self.assertEqual(live_holders([prior], date(2020, 1, 1))[0], [])
        self.assertIsNone(ceased_nt_title(fields, "#kml_schema_ft_MIN_TITLE_EXPL_GRNT", 4, day))
        for patch in (dict(ACTIVE="Y"), dict(PCT="50"), dict(STATUS="Current"), dict(TS_TYPE="Pending"),
                      dict(DT_CEASED="20301201000000"), dict(DT_GRNT=fields["DT_CEASED"]),
                      dict(HLD_TYPE="Operator"), dict(DT_GRNT=None), dict(UNIQ_ID="")):
            self.assertIsNone(ceased_nt_title(fields | patch, schema, 4, day))


    def test_native_publisher_dataset_edition_has_precedence(self):
        row = _review(self.temp, "QLD", _qld(datasetEditionDate="2026-11-25"), QLD)["holders"][0]["evidence"]
        assert row["effective_on"] == "2026-11-25"
        assert row["edition_basis"] == "PUBLISHER_DATASET_EDITION"
        assert row["acquired_at"] == CLOCK


    def test_exact_complete_request_must_join_frozen_ledger(self):
        rejected = [
            {"sha256": "0" * 64},
            {"http_status": 206},
            {"response_headers": [["Content-Type", "application/json"], ["Content-Range", "bytes 0-20/50"]]},
        ]
        for ordinal, changes in enumerate(rejected):
            with self.subTest(changes=changes):
                review = _review(self.temp / str(ordinal), "QLD", _qld(), QLD, event_changes=changes)
                self.assertEqual(review["holders"], [])
                self.assertEqual(review["reason"], "GOVERNMENT_TITLE_HOLDER_EDITION_UNAVAILABLE")


    def test_grant_and_project_scope_are_separate_requirements(self):
        assert _review(self.temp / "application", "QLD", _qld("Application"), QLD)["reason"] == (
            "NATIVE_TITLE_IS_NOT_LIVE_AT_ATTESTED_EDITION"
        )
        assert _review(self.temp / "unbound", "QLD", _qld(), QLD, scope=lambda *_: None)["reason"] == (
            "PROJECT_TITLE_SCOPE_MISSING_OR_UNVERIFIED"
        )
        assert _review(self.temp / "lookalike", "QLD", _qld(), QLD.replace(".gov.au", ".example.au"))["holders"] == []


    def test_wfs_rejects_partial_feature_response(self):
        row = {"id": "titles_title_granted.1", "properties": {"title": TITLE, "title_code": "EL", "title_no": "123",
               "holder": "Native Legal Pty Ltd", "grant_date": "2021-01-01", "expiry_date": "2029-01-01"}}
        data = {"type": "FeatureCollection", "numberMatched": 2, "numberReturned": 1, "features": [row],
                "timeStamp": "2026-11-29T23:00:00Z"}
        assert _review(self.temp / "partial", "NSW", data, NSW)["holders"] == []
        accepted = _review(self.temp / "complete", "NSW", data | {"numberMatched": 1}, NSW)["holders"][0]
        assert accepted["evidence"]["effective_on"] == "2026-11-30"


    def test_nt_retains_exact_joint_registered_shares_and_filters_other_roles(self):
        raw = ('<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
               + _placemark("Holder One Pty Ltd", "Holder", "43.72", "1")
               + _placemark("Holder Two Pty Ltd", "Holder", "56.28", "2")
               + _placemark("Local Agent Pty Ltd", "Agent", "0", "3")
               + _placemark("Former Holder Pty Ltd", "Holder", "100", "4", "Historical")
               + "</Document></kml>").encode()
        with BytesIO() as output:
            with ZipFile(output, "w") as archive:
                archive.writestr("NT_MineralTitles_kml.kml", raw)
            review = _review(self.temp, "NT", output.getvalue(), NT, mime="application/zip", kind="zip")
        assert [(item["legal_name"], item["interest_pct"]) for item in review["holders"]] == [
            ("Holder One Pty Ltd", "43.72"), ("Holder Two Pty Ltd", "56.28"),
        ]

    def test_exact_pdf_scope_can_use_native_project_name_but_not_company_or_parent_area(self):
        project = Project("AU-" + "1" * 20, "Duke Rare Earth Project", "NT", None, None, ())
        narrower = Project(project.project_id, "Duke Project — Total Indicated Resources resource scope",
                           "NT", None, None, ())
        source = "2" * 64
        capture = "3" * 64
        url = "https://announcements.asx.com.au/example.pdf"
        edition = {"receipt_sha256": capture, "sha256": source, "url": url, "source_key": "source-duke",
                   "project_ids": [project.project_id], "temporal_decision": {"status": "ELIGIBLE"}, "kind": "pdf"}
        content = SimpleNamespace(read=lambda digest: b"pinned bytes")
        def check(quote, project):
            document = PDFDocument(source, (quote,), "synthetic")
            cache = SimpleNamespace(pdf=lambda raw, digest: document)
            binding = {"tenement_id": "EL123", "scope": {"source_capture_sha256": capture, "source_sha256": source,
                       "source_url": url, "page": 1, "quote": quote}}
            return verify_native_title_scope(binding, project, {capture: edition}, {capture}, content, cache)
        self.assertEqual(check("EL 00123 – Duke NT, Australia 100%", project)["page"], 1)
        self.assertIsNone(check("EL123 is held by Duke Resources Pty Ltd", project))
        self.assertIsNone(check("EL123 is in the Duke region", project))
        self.assertIsNone(check("EL123 — Duke Project", narrower))
