import unittest

from au_ree_v3.table_role_corpus import restricted_training


class TableRoleCorpusTests(unittest.TestCase):
    def instance(self, **fields):
        result = {"task": "ROW", "source_sha256": "b" * 64, "project_id": "AU-other",
                  "issuer": "other issuer", "family": "other family", "literal": "Total 2 100",
                  "caption": "Rare earth results", "header": "Tonnes TREO"}
        result.update(fields)
        return result

    def test_source_project_family_and_issuer_each_block_training(self):
        held = self.instance(source_sha256="a" * 64, project_id="AU-held", issuer="held issuer",
                             family="held family", literal="Assay 3 555")
        rows = [self.instance(source_sha256=held["source_sha256"]),
                self.instance(project_id=held["project_id"]), self.instance(issuer=held["issuer"]),
                self.instance(family=held["family"]), self.instance(issuer=""), self.instance()]
        keys = tuple(held[field] for field in ("source_sha256", "project_id", "issuer", "family"))
        accepted, rejected = restricted_training(rows, [held], [keys])
        self.assertEqual(accepted, rows[-1:])
        self.assertEqual(rejected, {"FROZEN_HOLDOUT_GROUP_OVERLAP": 4, "UNBOUND_ISSUER_OR_FAMILY": 1})

    def test_identical_template_with_changed_numbers_is_removed(self):
        held = self.instance(source_sha256="a" * 64, project_id="AU-held", issuer="held issuer",
                             family="held family", literal="TOTAL 4 12.0")
        keys = tuple(held[field] for field in ("source_sha256", "project_id", "issuer", "family"))
        accepted, rejected = restricted_training([self.instance()], [held], [keys])
        self.assertEqual(accepted, [])
        self.assertEqual(rejected, {"FROZEN_HOLDOUT_TEXT_OVERLAP": 1})

    def test_reserved_document_remains_segregated_without_available_label_instances(self):
        blocked, passed = self.instance(issuer="frozen issuer"), self.instance()
        reserved = [("a" * 64, "AU-held", "frozen issuer", "frozen family")]
        accepted, rejected = restricted_training([blocked, passed], [], reserved)
        self.assertEqual(accepted, [passed])
        self.assertEqual(rejected, {"FROZEN_HOLDOUT_GROUP_OVERLAP": 1})
