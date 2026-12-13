"""Audit coded output contracts without treating prose or source labels as codes."""

import csv
import gzip
from io import BytesIO
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest

from au_ree_v3.reason_catalog import identity_matches, load_legacy_crosswalk, registered_identities
from tools.check_reason_codes import (
    CATALOG, REFERENCE, UseRegistry, audit_uses, catalog_markdown, load_catalog, native_alias_locations, scan_code, scan_receipts,
)


class TestReasonCodes(unittest.TestCase):
    def test_static_reasons_codes_and_checks(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "src").mkdir()
            (root / "src" / "diagnostics.py").write_text(
                """
FINAL_REASON = "EXACT_SOURCE_NOT_FOUND"
ARCHIVED_SHA = "UNCHANGED_SHA"
def check(status, reason):
    return {"status": status, "reason": reason}
def result(eligible):
    reason = FINAL_REASON
    checks = {"PROJECT_SCOPE": check("BLOCKED", "PROJECT_BINDING_UNAVAILABLE")}
    checks["PROJECT_SCOPE"]["reason"] = "PROJECT_UNVERIFIED"
    return {"reason": reason, "first_open_gate": "PROJECT_SCOPE", "checks": checks,
            "selection_reason": "DIRECT_EVIDENCE" if eligible else "SOURCE_NOT_REVIEWED",
            "quote": "SOURCE_LITERAL_DO_NOT_TREAT_AS_A_CODE"}
def secondary():
    return "BLOCKED", "EXACT_TIME_MISSING"
""",
                encoding="utf-8",
            )
            uses = {}
            scan_code(root, uses)
            self.assertEqual(set(uses), {
                "DIRECT_EVIDENCE", "EXACT_SOURCE_NOT_FOUND", "EXACT_TIME_MISSING",
                "PROJECT_BINDING_UNAVAILABLE", "PROJECT_SCOPE", "PROJECT_UNVERIFIED", "SOURCE_NOT_REVIEWED",
            })
            self.assertTrue(uses["PROJECT_SCOPE"].startswith("src/diagnostics.py:"))

    def test_receipts_preserve_member_locations_and_ignore_prose(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            plain = root / "receipt.json.gz"
            plain.write_bytes(gzip.compress(json.dumps({
                "first_open_gate": "DATE_CHECK",
                "reason": "PUBLICATION_DATE_MISSING",
                "reason_counts": {"NO_ELIGIBLE_HOLDER": 2},
                "source_label": "UPPERCASE_SOURCE_TITLE",
                "checks": {"DATE_CHECK": {"status": "BLOCKED", "reason": "Missing date in old archive."}},
            }).encode()))
            archive = root / "receipts.tar.gz"
            with tarfile.open(archive, mode="w:gz") as members:
                data = gzip.compress(b"project,reason,quote\n1,LEGAL_HOLDER_UNATTESTED,NOT_A_CODE\n")
                member = tarfile.TarInfo("nested/output.csv.gz")
                member.size = len(data)
                members.addfile(member, BytesIO(data))
            uses = {}
            scan_receipts(root, uses, (plain, archive))
            self.assertEqual(set(uses), {
                "DATE_CHECK", "LEGAL_HOLDER_UNATTESTED", "NO_ELIGIBLE_HOLDER", "PUBLICATION_DATE_MISSING",
            })
            self.assertEqual(uses["LEGAL_HOLDER_UNATTESTED"], "receipts.tar.gz!nested/output.csv.gz:2:reason")

    def test_census_delta_scans_a_formal_formula_purpose_without_changing_its_native_value(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            receipt = root / "delta.csv"
            value = "CENSUS_COMPOSITION_DERIVATION"
            cell = {"value_state": "PRESENT", "value_origin": "FORMAL_DERIVED",
                    "evidence_state": "FORMAL_DERIVED", "reason": value, "formula_id": "verified-formula",
                    "formula_sha256": "f" * 64, "input_observation_ids": json.dumps(["a" * 64, "b" * 64]),
                    "temporal_status": "ELIGIBLE"}
            with receipt.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(("after_reason", "after_state", "after_cell", "blocking_reason"))
                writer.writerow((value, "PRESENT", json.dumps(cell), ""))
                writer.writerow((value, "UNKNOWN", json.dumps(cell), ""))
            uses = UseRegistry()
            scan_receipts(root, uses, (receipt,))
            self.assertEqual(uses.locations["FORMAL_VALUE_DERIVED"], {"delta.csv:2:after_reason"})
            self.assertEqual(uses.locations[value], {"delta.csv:3:after_reason"})

    def test_index_matches_canonical_bilingual_catalog(self):
        root = Path(__file__).resolve().parents[1]
        catalog = load_catalog(root)
        self.assertEqual((root / REFERENCE).read_text(encoding="utf-8"), catalog_markdown(catalog))
        self.assertIn("Cutoff".lower(), catalog["CUTOFF"]["en"])
        self.assertIn("研究截日", catalog["CUTOFF"]["zh-Hant"])
        self.assertIn("reason_codes_v2.json", CATALOG.parts)
        self.assertLessEqual(len(catalog), 100)
        aliases = load_legacy_crosswalk(root, catalog)
        self.assertEqual(aliases["YIN_MULTIPLE_CUTOFFS_WITH_TYPED_AMOUNT_CONFLICT"], "CUTOFF_CONFLICT")
        self.assertIn("MATERIAL_BASIS_UNBOUND", catalog)

    def test_current_outputs_cannot_reuse_specific_historic_identifiers(self):
        uses = UseRegistry()
        uses.setdefault("OLD_CASE", "src/pipeline.py:40")
        uses.setdefault("OLD_CASE", "src/pipeline.py:62")
        uses.setdefault("UNCATALOGUED", "src/pipeline.py:63")
        uses.canonical["OLD_CASE"] = "current-ledger.csv:100:final_reason"
        uses.canonical["Uncatalogued prose"] = "current-ledger.csv:101:blocking_reason"
        uses.blocking_gates["EVIDENCE_UNBOUND"] = "current-ledger.csv:101:blocking_gate"
        findings = audit_uses(uses, {"EVIDENCE_UNBOUND"}, {"OLD_CASE": "EVIDENCE_UNBOUND"}, {"src/pipeline.py": {62}})
        self.assertEqual(findings, {
            "uncatalogued": {"UNCATALOGUED": "src/pipeline.py:63"},
            "new_legacy_emissions": {"OLD_CASE": "src/pipeline.py:62"},
            "noncanonical_active_output": {"OLD_CASE": "current-ledger.csv:100:final_reason",
                                            "Uncatalogued prose": "current-ledger.csv:101:blocking_reason"},
            "invalid_blocking_gate": {"EVIDENCE_UNBOUND": "current-ledger.csv:101:blocking_gate"},
        })

    def test_native_archive_aliases_are_usable_only_at_frozen_locations(self):
        root = Path(__file__).resolve().parents[1]
        catalog = load_catalog(root)
        aliases = native_alias_locations(root, catalog)
        self.assertEqual((len(aliases), sum(map(len, aliases.values()))), (10, 14))
        code = "REQUIRED_CONTEXT_MISSING"
        uses = UseRegistry()
        for location in sorted(aliases[code]):
            uses.setdefault(code, location)
        self.assertFalse(any(audit_uses(uses, catalog, {}, {}, aliases).values()))
        uses.setdefault(code, "src/producer.py:18")
        self.assertEqual(audit_uses(uses, catalog, {}, {}, aliases)["uncatalogued"], {code: "src/producer.py:18"})

    def test_project_and_issuer_blacklist_uses_registered_names(self):
        root = Path(__file__).resolve().parents[1]
        identities = registered_identities(root)
        for text, name in (("NOLANS_RESOURCE_SCOPE", "NOLANS"), ("LYNAS_RESOURCE_SCOPE", "LYNAS"),
                           ("原件涉及北領地採礦。", "北領地"), ("QUEENSLAND_RESOURCE", "QUEENSLAND")):
            self.assertIn(name, identity_matches(text, identities))
        self.assertEqual(identity_matches("APPROVED_RESOURCE_SCOPE", identities), [])


if __name__ == "__main__":
    unittest.main()


class ArchiveAnnotationsTest(unittest.TestCase):
    def test_older_annotation_never_valid_in_new_output(self):
        from tools.check_reason_codes import archived_annotations

        root = Path(__file__).resolve().parents[1]
        codes = load_catalog(root)
        bound = archived_annotations(root, codes)
        uses = UseRegistry()
        uses.setdefault("BLANK_PAGE", next(iter(bound["BLANK_PAGE"])))
        self.assertFalse(audit_uses(uses, codes, {}, {}, bound)["uncatalogued"])
        uses.setdefault("BLANK_PAGE", "new.json.reason")
        self.assertEqual({"BLANK_PAGE": "new.json.reason"},
                         audit_uses(uses, codes, {}, {}, bound)["uncatalogued"])
