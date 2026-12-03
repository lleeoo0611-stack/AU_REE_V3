"""Replay an existing table layout across two captures of the exact Source edition."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from au_ree_v3.census_display_evidence import reviewed_resource_layouts, source_anchor


class CensusLayoutEditionReceipts(TestCase):
    def test_original_receipt_is_revalidated_before_using_the_same_edition(self):
        project = SimpleNamespace(project_id="AU-00000000000000000000")
        original_capture, current_capture, digest = "a" * 64, "b" * 64, "c" * 64
        original = {"sha256": digest, "receipt_sha256": original_capture,
                    "final_url": "https://example.org/edition.pdf", "project_ids": [project.project_id],
                    "temporal_decision": {"status": "ELIGIBLE"}}
        current = {**original, "receipt_sha256": current_capture}
        case = {"capture_sha256": original_capture, "project_id": project.project_id}
        config = {"resource_table_geometry_review_v13": {"layout_cases": [case]}}
        cas = SimpleNamespace(path=lambda _: SimpleNamespace(is_file=lambda: True))
        survey = SimpleNamespace(editions_by_capture={original_capture: original},
                                 research_timezone="Asia/Taipei", cas=cas, cache=object())
        row = {"caption_anchors": []}

        def replay(edition, proof=(object(),)):
            with patch("au_ree_v3.census_display_evidence.validate_edition_proofs", return_value=proof) as validate, \
                    patch("au_ree_v3.census_display_evidence.reviewed_layout_records", return_value=[row]) as read:
                result = list(reviewed_resource_layouts(config, project, {digest: edition}, survey))
                if result:
                    validate.assert_called_once_with(cas, original, survey.research_timezone)
                    self.assertEqual(read.call_args.kwargs["editions"], {original_capture: original})
                return result

        (edition, actual), = replay(current)
        self.assertEqual(actual, row)
        self.assertEqual(source_anchor(edition)["metadata"], {
            "layout_capture_sha256": original_capture, "display_capture_sha256": current_capture,
        })
        self.assertEqual(replay(current, proof=()), [])
        self.assertEqual(replay({**current, "sha256": "d" * 64}), [])
        self.assertEqual(replay({**current, "final_url": "https://example.org/other.pdf"}), [])
        self.assertEqual(replay({**current, "project_ids": []}), [])
        self.assertEqual(replay({**current, "temporal_decision": {"status": "CANDIDATE"}}), [])
