"""Independent, offline R364 -> SQLite transfer and native runtime acceptance, one working root per run."""
from argparse import ArgumentParser
import json
from pathlib import Path
import resource
import subprocess
import sys
import time

EXAMPLES = {
    "history": "SELECT project_id FROM project_estimate",
    "deposit": "SELECT id FROM graph_node WHERE kind='Deposit'",
    "evidence": "SELECT id FROM observation_evidence WHERE sha256 IS NOT NULL",
    "upstream": "SELECT subject_id FROM graph_edge WHERE relation='DERIVED_FROM'",
    "projects": "SELECT report FROM edition_relation",
    "versions": "SELECT estimate FROM edition_relation WHERE relation='restatement'",
    "conflicts": "SELECT project_id FROM edition_relation WHERE relation='incompatible classification'",
    "downstream": """SELECT object_id FROM graph_edge WHERE relation='DERIVED_FROM'
                     AND subject_id IN (SELECT fact_id FROM indicator_result)""",
    "eligibility": "SELECT project_id FROM decision_matrix WHERE state='COMPARABLE'",
    "missing": "SELECT project_id FROM research_task WHERE json_array_length(required)>json_array_length(available)",
}


def require(condition, label):
    if not condition:
        raise AssertionError(label)


def protected(event, args):
    if event == "open":
        name = str(args[0]).lower()
        if ("census" in name and (".json" in name or ".csv" in name or ".py" in name)
                or "candidate" in name and ".json" in name):
            raise PermissionError("retired file " + name)


class ExcludeLegacy:
    def find_spec(self, fullname, *_):
        if ("census" in fullname or fullname.startswith(("au_ree_v3.migration", "au_ree_v3.archive_cli"))
                or fullname in ("au_ree_v3.fresh_research", "au_ree_v3.web_release")):
            raise ImportError("retired runtime " + fullname)


def native(cas):
    from au_ree_v3.store import Store
    from au_ree_v3.document_intake import ingest_document
    from au_ree_v3.research_runtime import rebuild, fingerprint
    from au_ree_v3.research_graph import node
    originals = [
        ("5c0fe372d968048482b4c5a1faf80fb8927fa377882ae3b745588d9d5b43bfd9",
         "AU-9b667066e6eb66753005", "Cummins Range Rare Earths-Phosphate Project", 2),
        ("e29ab1305c8edb5bd1074806d5cf31c323c82cfd68c5c5b2e9b545137f09ccb0",
         "AU-9bd8e5ed8408cd84d876", "Browns Range Project — Wolverine scope", 7),
        ("a861c5b1088895ecd45210d6d7d3e3a319deee81dd85853ebdc184fd4c1b8acb",
         "AU-2a3a86a4d971e9f9838d", "Brockman Project", 14)]
    with Store(":memory:") as s:
        db = s.connection
        with s.transaction():
            for digest, pid, name, page in originals:
                node(db, pid, "Project", name)
                ingest_document(db, cas, digest, pid, cutoff="2026-12-15", pages=(page,))
        result = rebuild(s)
        counts = dict(db.execute("SELECT quantity,count(*) FROM fact GROUP BY quantity"))
        require(sum(counts.values()) and not result["decision"]["comparable"], "candidate isolation")
        require(not db.execute("SELECT 1 FROM indicator_result i JOIN read_fact r USING(fact_id) WHERE NOT r.scope_match").fetchone(),
                "scope isolation")
        return {"types": counts, "sha": fingerprint(db)["sha256"],
                "scope": dict(db.execute("SELECT scope_match,count(*) FROM read_fact GROUP BY scope_match"))}


def trace(db):
    from au_ree_v3.knowledge import query
    checks = {}
    for op, example in EXAMPLES.items():
        for value, in db.execute(example + " ORDER BY 1"):
            rows = query(db, op, value)
            if rows:
                checks[op] = {"key": value, "rows": len(rows)}
                break
    require(checks.keys() == EXAMPLES.keys(), checks.keys())
    require(not db.execute("SELECT 1 FROM edition_relation JOIN graph_edge ON id=edge_id WHERE eligible").fetchone(),
            "cross-document eligibility")
    return checks


def independent(args):
    sys.meta_path.insert(0, ExcludeLegacy())
    sys.addaudithook(protected)
    from au_ree_v3 import research_runtime as runtime, material_flow, research_features
    from au_ree_v3.store import Store
    from au_ree_v3.research_cli import dispatch
    t = time.monotonic()
    new = native(args.cas)
    path = args.out / "research.sqlite"
    with Store(path) as store:
        before = runtime.fingerprint(store.connection)
        try:
            with store.transaction():
                store.connection.execute("DELETE FROM decision_reference")
                raise InterruptedError()
        except InterruptedError:
            require(before == runtime.fingerprint(store.connection), "rollback")
        result = runtime.rebuild(store, cas=args.cas, reference=args.reference, reference_sha256=args.reference_sha256)
        scores = material_flow.masked_replay(store.connection, cas=args.cas)
        if args.train:
            with store.transaction():
                result["training"] = research_features.fit_shadow(store.connection, result["features"]["set_id"])
                result["comparison_ml"] = research_features.evaluate(store.connection, result["features"]["set_id"], cas=args.cas)
        first = runtime.fingerprint(store.connection)
    with Store(path) as store:
        db = store.connection
        runtime.rebuild(store)
        second = runtime.fingerprint(db)
        require(first == second, [k for k,v in second["tables"].items() if first["tables"][k]!=v])
        checks = trace(db)
        pairs = db.execute("SELECT panel,scenario,method,project_id,rank,score FROM ranking_result ORDER BY 1,2,3,5").fetchall()
        require(len(pairs)==18 and len(set(r[1] for r in pairs))==len(set(r[2] for r in pairs))==3, "panels")
        decision = result["decision"]
        require((decision["inventory"],decision["criteria"],decision["joint"])==(12,{"R1":7,"S1":2},2), "MCDA")
        require(scores["scores"]=={"matched":91}, "masked evidence controls")
        require(len(result["flows"]) == 6 and all(f["status"]=="checked" for f in result["flows"]), "six originals")
        site = dispatch(store, "site", dict(out=args.out/"site", frontend=Path("web")))
        edition_counts = dict(db.execute("SELECT relation,count(*) FROM edition_relation GROUP BY relation"))
        report = dict(build=result, reopen=checks, masked=scores, native=new, fingerprint=first, site=site,
                      rankings=pairs, editions=edition_counts, offline_guard=True, resume=second["sha256"],
                      elapsed=time.monotonic()-t, peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        (args.out/"native.json").write_text(json.dumps(report,sort_keys=True))


def cold(args):
    args.out.mkdir(parents=True,exist_ok=False)
    command = [sys.executable,"-B","-m","au_ree_v3","research","migrate","--database",str(args.out/"research.sqlite")]
    for flag in ("board","formal","sources","links","observations","manifest"):
        command.extend(["--"+flag,str(getattr(args,flag))])
    start = time.monotonic()
    first = json.loads(subprocess.check_output(command))
    seconds = time.monotonic()-start
    data = first["archive"]
    require([data[k] for k in ("projects","pdfs","pages","present","entries","details","formal")]
            ==[93,1797,64790,2034,2448,222,91], "migration inventory")
    require(data["original_sha256"]==data["reconstructed_sha256"] and first["relations"]==153, "migration integrity")
    if args.repeat:
        second = json.loads(subprocess.check_output(command))
        for k in ("archive","raw","relations","operands"):
            require(first[k]==second[k], "duplicate import "+k)
    (args.out/"transfer.json").write_text(json.dumps(dict(first,elapsed=seconds,repeat=args.repeat),sort_keys=True))
    subprocess.run([sys.executable,"-B",__file__,"--independent","--out",str(args.out),"--cas",str(args.sources/"cas")]
                   + (["--train"] if args.train else [])
                   + (["--reference",str(args.reference),"--reference-sha256",args.reference_sha256]
                      if args.reference else []), check=True)
    print(json.loads((args.out/"native.json").read_bytes())["fingerprint"]["sha256"])


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--independent", action="store_true")
    parser.add_argument("--train",action="store_true")
    parser.add_argument("--reference",type=Path)
    parser.add_argument("--reference-sha256")
    parser.add_argument("--repeat",action="store_true")
    for flag in ("out","cas","board","formal","sources","links","observations","manifest"):
        parser.add_argument("--"+flag, type=Path, required=flag=="out")
    args = parser.parse_args()
    (independent if args.independent else cold)(args)
