from types import SimpleNamespace
import unittest

from au_ree_v3.census_display_development import positioned_exploration_entry, positioned_exploration_quote
from au_ree_v3.documents import PDFDocument


class PositionedExplorationTests(unittest.TestCase):
    def setUp(self):
        self.project = SimpleNamespace(name="Example Rare Earth Project", project_id="example")
        self.binding = {
            "scope": "Example", "physical_page": 1, "statement_lines": [2, 4],
            "column_start": 26, "caption_line": 6,
        }

    def read_quote(self, activity="was completed", figure=31,
                   caption="Example Project with completed drilling in June 2024", shift=0, duplicate=False):
        lines = (
            "EXAMPLE PROJECT",
            " " * 25 + f"An aircore drilling programme {activity}",
            "Unrelated geology",
            " " * (25 + shift) + f"in June 2024, as shown in Figure {figure}.",
            "",
            f"Figure 31: {caption}",
            f"Figure 31: {caption}" if duplicate else "",
        )
        document = PDFDocument("9" * 64, ("\n".join(lines),), "native")
        return positioned_exploration_quote(document, self.binding, self.project)

    def test_once_scoped_text_from_one_column_keeps_date_and_figure(self):
        quote, token, anchors = self.read_quote()
        self.assertEqual(token, "June 2024")
        self.assertEqual(quote, "An aircore drilling programme was completed in June 2024, as shown in Figure 31.")
        self.assertEqual([item["line"] for item in anchors["native_fragments"]], [2, 4])
        self.assertEqual(anchors["project_figure"]["locator"], "PDF page 1, line 6")

    def test_future_work_and_detached_column_or_figure_fail(self):
        self.assertIsNone(self.read_quote(activity="will be completed"))
        self.assertIsNone(self.read_quote(figure=32))
        self.assertIsNone(self.read_quote(caption="Other Example Project"))
        self.assertIsNone(self.read_quote(caption="Example Project with completed drilling in May 2024"))
        self.assertIsNone(self.read_quote(shift=3))
        self.assertIsNone(self.read_quote(duplicate=True))

    def test_historical_exploration_preserves_an_existing_stage(self):
        current = {"value": "PFS"}
        display = {"entries": {"development_stage": [current]}}
        positioned_exploration_entry(display, self.project, None, None, None, None, None, None)
        self.assertEqual(display["entries"]["development_stage"], [current])
