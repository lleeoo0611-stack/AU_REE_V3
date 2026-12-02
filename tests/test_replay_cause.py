import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3.replay_cause import reclassify, replay_cause


class ReplayCauseTest(unittest.TestCase):
    def _row(self, *, method="SAME_SOURCE_STATEMENT_SCOPE_DATE", column="ore_mt", readback=(),
             result="V2_VALUE_NOT_SUPPORTED"):
        return {"result": result, "v2_method": method, "column_id": column, "readback": json.dumps(readback)}

    def test_locator_and_markers_do_not_establish_raster_or_error(self):
        row = self._row(readback=[{"matching_marker_count": 3}])
        row["v2_locator"] = "physical PDF page 1; ocr_clip=[0, 0, 90, 90]"
        evidence = [{"raw_role": "ore_mt", "position_status": "UNVERIFIED_POSITION"}]
        self.assertEqual(replay_cause(row, evidence),
                         ("ENGINEERING_TABLE_BINDING", "EXACT_ROLE_UNRESOLVED_IN_AVAILABLE_VIEW"))

    def test_exact_role_does_not_inherit_other_column_raster(self):
        wrong_role = {"raw_role": "grade", "position_status": "RASTER_BOUND_POSITION"}
        own_role = {"raw_role": "ore_mt", "position_status": "NATIVE_TOKEN_AT_BOUND_POSITION"}
        self.assertEqual(replay_cause(self._row(), [wrong_role, own_role])[0], "ENGINEERING_TABLE_BINDING")

    def test_image_table_and_exact_raster_operand_support_are_distinct(self):
        row = self._row(method="ORE_MT_X_OXIDE_PPM_X_0_001", column="ceo2_kt")
        table = {"raw_role": "reported_ceo2_ppm", "position_status": "RASTER_TABLE_POSITION"}
        cell = {"raw_role": "reported_ceo2_ppm", "position_status": "RASTER_BOUND_POSITION"}
        self.assertEqual(replay_cause(row, [table]),
                         ("ENGINEERING_OCR", "EXACT_RASTER_TABLE_WITH_HISTORICAL_ROLE_LEAD"))
        self.assertEqual(replay_cause(row, [cell]), ("ENGINEERING_OCR", "EXACT_RASTER_OPERAND_POSITION"))

    def test_scientific_method_difference_does_not_become_formula_gap(self):
        gap = self._row(method="SUM_SAME_CUTOFF_CATEGORY_OXIDE_MASSES", column="nd2o3_kt")
        transformed = self._row(method="SOURCE_TREO_PLUS_Y_MINUS_CE2O3_PLUS_CEO2", column="magnet_pct_of_treo")
        self.assertEqual(replay_cause(gap, [])[0], "ENGINEERING_FORMULA")
        self.assertEqual(replay_cause(transformed, [])[0], "RULE")

    def test_affirmative_contradiction_does_not_relabel_missing_source(self):
        conflict = {"native_definition": "TREO excludes Y2O3"}
        self.assertEqual(replay_cause(self._row(), [], conflict)[0], "V2_VALUE_WRONG")
        self.assertEqual(replay_cause(self._row(result="SOURCE_MISSING"), [], conflict)[0], "SOURCE_MISSING")

    def test_frozen_input_cannot_also_be_output(self):
        with TemporaryDirectory() as directory:
            input_path = Path(directory) / "frozen.csv.gz"
            input_path.write_bytes(b"diagnostic")
            with self.assertRaisesRegex(ValueError, "separate from the frozen inputs"):
                reclassify(input_path, Path(directory) / "cases.json", None, None, input_path)
            self.assertEqual(input_path.read_bytes(), b"diagnostic")
