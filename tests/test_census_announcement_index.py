"""An archived publisher index supports a scoped announcement date for display."""

from hashlib import sha256
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from au_ree_v3.census_display_evidence import latest_announcement_evidence
from au_ree_v3.census_public_disclosures import official_announcement_index_facts
from au_ree_v3.issuer_publication import archive_index_url
from au_ree_v3.public_source_intake import RECEIPT_SCHEMA

ARCHIVE = b"""<span class="searchperiod">Released between 01/01/2026 and 31/12/2026</span>
<table summary="Most recent company announcements"><caption>Announcements released as EXM</caption>
<tr><td>22/10/2026<br></td><td></td><td>
<a href="/asx/v2/statistics/displayAnnouncement.do?display=pdf&amp;idsId=03156076">Example Basin Project Quarterly Report</a></td></tr>
<tr><td>02/12/2026<br></td><td></td><td>
<a href="/asx/v2/statistics/displayAnnouncement.do?display=pdf&amp;idsId=03156077">Example Basin Project Update</a></td></tr>
</table>"""


class CensusAnnouncementIndexTests(unittest.TestCase):
    def setUp(self):
        self.source = sha256(ARCHIVE).hexdigest()
        self.receipt = "a" * 64
        self.url = archive_index_url("EXM", 2026)
        self.response = {"sha256": self.source, "final_url": self.url, "http_status": 200, "at": "2026-12-03T12:00:00+00:00",
                         "response_mime": "text/html"}
        self.record = {"url": self.url, "status": "FETCHED", "response": self.response}
        self.project = SimpleNamespace(project_id="project", listing_code="EXM", name="Example Basin REE Project")
        self.bundle = {"annual_asx_archive_intakes": [self.receipt]}

    def facts(self, projects):
        data = {self.source: ARCHIVE, self.receipt: json.dumps({"schema": RECEIPT_SCHEMA, "entries": [self.record]}).encode()}
        with patch("au_ree_v3.census_public_disclosures.verify_intake_objects"):
            return official_announcement_index_facts(self.bundle, projects, SimpleNamespace(read=data.__getitem__), "2026-12-01")

    def test_original_row_after_cutoff_is_excluded_and_earlier_row_preserves_capture_role(self):
        facts = self.facts({"project": self.project})
        proof = facts["project"]
        self.assertEqual(proof["published_at"], "2026-10-22")
        self.assertEqual(proof["sha256"], self.source)
        self.assertEqual(proof["metadata"]["captured_at"], "2026-12-03T12:00:00+00:00")
        self.assertNotEqual(proof["metadata"]["subject_sha256"], self.source)
        self.assertEqual(latest_announcement_evidence("project", [], {}, proof)[0], "2026-10-22")

    def test_ambiguity_and_unverified_final_url_leave_no_metadata_value(self):
        second = SimpleNamespace(project_id="other", listing_code="EXM", name="Example Basin Project")
        self.assertEqual(self.facts({"project": self.project, "other": second}), {})
        self.response["final_url"] = "https://example.org/"
        self.assertEqual(self.facts({"project": self.project}), {})

    def test_parent_title_does_not_identify_a_registered_area(self):
        self.project.name += " — North Ridge area"
        self.assertEqual(self.facts({"project": self.project}), {})
