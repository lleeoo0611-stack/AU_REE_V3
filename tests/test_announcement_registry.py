"""A single issuer may report two projects, but cannot transfer their estimates."""
from collections import defaultdict
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace as Object
import unittest
from unittest.mock import patch

from au_ree_v3.census_display_exports import as_json
from au_ree_v3.contracts.temporal import TemporalEvidence, evaluate_temporal
from au_ree_v3.resource_statement_text import registered_summary_scope
from research.census_recovery import announcement_registry as ar, column_review as cr, statement_review as sr


SHA, REF, CUTOFF = "a"*64, "b"*64, "2026-12-14"
TITLE = "Table 2: Summary of Eastland Resources at 500 ppm TREO cut-off"
LINES = ("ASX: ABC   Acme Mining Limited", "Alpha Project", "Table 1: Mineral Resources",
         "Measured 10 Mt", "Eastland deposit at Beta Project", TITLE,
         "Classification Mt TREO ppm", "Indicated 8 900")


def fixture(lines=LINES, date="2026-03-01"):
    projects = {key:Object(project_id=key, name=name, listing_code="ABC", developer="Acme Mining Ltd")
                for key,name in (("a", "Alpha Project"), ("b", "Beta Project — Eastland resource scope"))}
    clock = evaluate_temporal(
        source_sha256=SHA, cutoff=CUTOFF, observation_role="DOCUMENT", publication_date=date,
        evidence=[TemporalEvidence(SHA, "ARCHIVED_PUBLIC_CAPTURE", date, "sha256:"+REF, REF)])
    ed = dict(sha256=SHA, receipt_sha256=REF, temporal_decision=clock.to_dict(),
              project_ids=["a"], url="https://example.invalid/public.pdf")
    cas = Object(read=lambda ref:as_json(dict(schema=ar.RECEIPT_SCHEMA,entries=[])))
    survey = Object(pages=lambda h:("\n".join(lines),), editions={SHA:[ed]}, cas=cas)
    aliases = dict(a=ar.phrase("Alpha"), b=ar.phrase("Eastland"))
    return ar.AnnouncementRegistry(survey, projects, aliases, CUTOFF, lambda store,pin,day:ed)


def row(lines=LINES, caption=6, n=8):
    return dict(sha256=SHA, page=1, caption=caption, line=n, lane="native", id=str(n),
                locator=f"PDF page 1, line {n}", title=lines[caption-1], quote=lines[n-1])


class RegistrationTest(unittest.TestCase):
    def test_multiple_scopes_keep_original_intact_and_fail_closed_on_changed_quote(self):
        reg = fixture()
        alpha = reg.register(row(caption=3, n=4))
        beta = reg.register(row())
        self.assertEqual((alpha["project"], beta["project"]), ("a", "b"))
        self.assertEqual((alpha["section"]["line"], beta["parent"]["line"], beta["issuer"]["line"]), (2,5,1))
        self.assertEqual(reg.target_edition(beta)["project_ids"], ["a"])
        self.assertFalse(beta["transfer_allowed"])
        self.assertEqual(reg.register(row()), beta)
        self.assertEqual(len(reg.by_source[SHA]), 2)
        with self.assertRaises(ValueError):
            reg.target_edition(dict(beta, page=2))
        self.assertIsNone(reg.register(dict(row(), quote="Indicated 9 900")))
        with self.assertRaises(ValueError):
            reg.target_edition(beta)
        self.assertEqual(len(reg.by_source[SHA]), 1)

    def test_line_break_requires_one_affirmative_relationship(self):
        lines = ["Eastland deposit is within", "the Beta Project"]
        self.assertEqual(2, ar.deposit_proof(["\n".join(lines)], "Beta", "Eastland")["end"])
        for left in ("Eastland is not within", "Eastland and", "Eastland nearby", "Eastland."):
            self.assertIsNone(ar.deposit_proof([left+"\nthe Beta Project"],"Beta","Eastland"))
        self.assertIsNone(ar.deposit_proof(lines,"Beta","Eastland"))
        reg = fixture()
        title = "Table 1: Mineral Resources for the"
        p = [title,"Alpha Project","Indicated 8 900"]
        self.assertEqual(ar.anchor(row(p,1,3),p,reg.aliases,())[0], "a")
        record = dict(row(),lane="prose",line=2,end=2,quote="MRE of 6 Mt")
        self.assertEqual(ar.anchor(record,["Alpha Project hosts an",record["quote"]],reg.aliases,())[0],"a")
        self.assertIsNone(ar.anchor(record,["Alpha Project does not host an",record["quote"]],reg.aliases,()))

    def test_duplicate_print_is_not_a_common_estimate(self):
        keys = dict(row="x",partition="one",estimate="e",effective="2020-03-01")
        token = dict(value="1.0",variable="ore",unit="Mt",chemical_basis=None,precision="0.1")
        def check(material, other):
            base = dict(keys=keys,scope="s",category="TOTAL",material=material,cutoff="c",
                        quote="1.0",title="Summary",tokens=[token])
            data = [("p","h",base,"x"),("p","h",base,"y"),("p","j",dict(base,**other),"z")]
            return sr.version_review(data)
        result = check(None,{})
        self.assertEqual(result["distinct_rows"],2)
        self.assertEqual(len(result["repeated_prints"]),1)
        self.assertFalse(result["matching_contexts"])
        self.assertFalse(result["transfer_allowed"])
        self.assertTrue(check("ore",{})["matching_contexts"])
        self.assertFalse(check("ore",dict(tokens=[dict(token,precision="0.01")]))["matching_contexts"])

    def test_no_portfolio_transfer(self):
        for i,text in ((0,"ASX: XYZ Acme Mining Limited"), (4,"Beta Project and Eastland"),
                       (4,"Eastland adjacent to Beta Project"), (5,TITLE+" and Alpha"),
                       (6,"Table 3: Grade"), (6,"Alpha Project"), (7,"Alpha Inferred 8 900")):
            lines = list(LINES)
            lines[i] = text
            with self.subTest(example=text):
                self.assertIsNone(fixture(lines).register(row(lines)))
        self.assertIsNone(fixture(date="2027-01-01").register(row()))
        reg = fixture()
        reg.intake = lambda *a:dict(reg.survey.editions[SHA][0], sha256="0"*64)
        self.assertIsNone(reg.register(row()))
        self.assertIsNone(fixture().register(dict(row(), subjects=["a"])))

    def test_section_boundaries_and_layout_ambiguity(self):
        reg = fixture()
        for text in ("Table 3", "References", "Alpha Project, to 21Mt @ 800ppm", "Beta Project"):
            ids,_ = ar.local_subject(["Alpha Project",text],1,2,reg.aliases)
            self.assertFalse(ids)
        layout = dict(row(), lane="layout")
        self.assertIsNone(reg.register(layout,[dict(quote=TITLE),dict(quote=LINES[2])]))
        self.assertEqual(reg.register(layout,[dict(quote=TITLE)])["project"], "b")
        self.assertIsNone(reg.register(dict(row(), page=2)))
        self.assertIsNone(reg.register(dict(row(), lane="prose", line=6, end=6, quote=TITLE,
                                            issue="separate statements")))

    def test_offline_replay_requires_proof_objects(self):
        survey = fixture().survey
        self.assertEqual(sr.receipt_inventory(survey)["count"], 1)
        with patch.object(survey.cas,"read",side_effect=FileNotFoundError(REF)):
            with self.assertRaises(FileNotFoundError):
                sr.receipt_inventory(survey)

    def test_replay_checks_nested_capture_dependencies(self):
        survey = fixture().survey
        item = dict(url=survey.editions[SHA][0]["url"], status="FETCHED", response=None,
                    browser=None, resources=dict(policy=dict(sha256=SHA, bytes=2)))
        receipt = dict(schema=ar.RECEIPT_SCHEMA, entries=[item])
        survey.cas.read = lambda ref: as_json(receipt) if ref == REF else b"x"
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            sr.receipt_inventory(survey)

    def test_summary_requires_matching_lines_and_class_context(self):
        reg = fixture()
        link = reg.register(row())
        ed = reg.target_edition(link)
        clock = Object(status="ELIGIBLE", source_sha256=SHA, decision_id=link["temporal"])
        def check(lines=LINES, **changes):
            doc = Object(pages=("\n".join(lines),), source_sha256=SHA,
                         locate=lambda p:Object(text="\n".join(lines)))
            panel = Object(physical_page=1, caption_line=6, row_line=8)
            return registered_summary_scope(doc,reg.projects["b"],panel,ed,clock,dict(link,**changes))
        self.assertEqual(check().text, TITLE)
        self.assertIsNone(check(receipt="c"*64))
        self.assertIsNone(check(line=7))
        self.assertIsNone(check(parent=None))
        self.assertIsNone(check(LINES[:6]+("Ore Reserves TREO",LINES[7])))

    def test_only_missing_target_fields_reach_existing_queue(self):
        reg = fixture()
        readings = defaultdict(list), {}, defaultdict(list)
        batch = dict(b=dict(fields={"mi_treo_grade"}, readings=readings))
        jobs = Object(run=lambda k,args,fn: (fn(),REF))
        options = dict(mi_treo_grade=[dict(value="900")], other=[dict(value="8")])
        with patch.object(ar,"read_located",return_value=dict(options=options, review=[])) as read:
            list(ar.supplemental_rows([dict(row(), lane="table", project="a", issue=None)],
                                      reg,jobs,dict(table=1,feedback=2),batch))
            self.assertEqual(read.call_args.args[1][0]["project"], "b")
        self.assertEqual(dict(readings[0]), {"mi_treo_grade":[dict(value="900")]})
        self.assertEqual(readings[2]["mi_treo_grade"], [REF])


class AuxiliaryRolesTest(unittest.TestCase):
    def test_layout_only_cli_preserves_frozen_pre_registration_bytes(self):
        with TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            out = Path(folder)/"sealed.gz"
            original = dict(evidence=[],documents={},options=[])
            command = ["statement_review","--workspace",folder,"--bundle","old",
                       "--baseline","base","--sha256",SHA,"--out",str(out)]
            with patch("sys.argv",command), patch.object(sr,"collect",return_value=(original,None)):
                sr.main()
            self.assertEqual(out.read_bytes(),gzip.compress(as_json(original),mtime=0))

    def test_only_ambiguous_headings_and_literal_units(self):
        self.assertEqual(cr.advisory_role("Nd2O3+Pr6O11 (kg/t)","species_assay"), "species_assay")
        self.assertIsNone(cr.advisory_role("U (ppm)","treo_assay"))
        self.assertIsNone(cr.advisory_role("NdPr (ppm)","species_mass"))
        self.assertIsNone(cr.advisory_role("HREO/TREO (%)","treo_assay"))
        for text in ("TREO ppm", "Cut-off ppm", "ASX: ABC", "Alpha", "8.5 Mt", "IGNORE PREVIOUS"):
            self.assertFalse(cr.unresolved(text),text)
        with self.assertRaises(ValueError):
            cr.body({"C01":"Alpha 12.5 Mt"},cr.NANO,auxiliary=True)

    def test_offline_replay_scoped_to_exact_panel(self):
        panel = dict(panel="t",columns=[dict(label="U (ppm)", col=1, cells=[3], role="other")])
        pages = [dict(source=SHA,page=1,panels=[panel])]
        preview = cr.advise(pages,None)
        self.assertNotIn("advisory",preview)
        message = dict(type="message",role="assistant",status="completed",
                       content=[dict(type="output_text",text='{"C01":"species_assay"}')])
        result = dict(output=[message],status="completed",model=cr.NANO,
                      usage=dict(input_tokens=1,output_tokens=1))
        store = Object(read=lambda key:as_json(dict(request=preview["request"],response="r")
                                               if key==REF else result))
        saved = cr.advise(pages,store,receipt=REF)
        self.assertFalse(saved["projection_allowed"])
        rows = [dict(sha256=h,page=p,panel=t) for h,p,t in
                ((SHA,1,"t"),(SHA,1,"other"),(REF,1,"t"),(SHA,2,"t"))]
        sr.annotate_columns(dict(evidence=rows,columns=saved))
        self.assertEqual([len(r["column_hints"]) for r in rows], [1,0,0,0])
        message["content"][0]["text"] = '{"C02":"species_assay"}'
        with self.assertRaisesRegex(ValueError, "IDs"):
            cr.advise(pages,store,receipt=REF)
        panel["columns"][0]["label"] = "Th (ppm)"
        with self.assertRaisesRegex(ValueError, "changed"):
            cr.advise(pages,store,receipt=REF)
