"""Replay internal issuance on a private working copy. Never publish or edit the input."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import resource
import sqlite3
import sys
from time import monotonic
from verify_sqlite_study import ExcludeLegacy, protected, require


def save(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n")


def immutable(db):
    return {row[0]: hashlib.sha256(json.dumps(row).encode()).hexdigest()
            for row in db.execute("SELECT * FROM fact ORDER BY id")}


def replay(path,receipt):
    from au_ree_v3.research_runtime import fingerprint,integrity,rebuild
    from au_ree_v3.store import Store
    from au_ree_v3.research_support import diagnose
    results = []
    with Store(path,trusted_temporal_evidence_ids=receipt['evidence_ids']) as store:
        db = store.connection
        first = fingerprint(db)
        for _ in range(3):
            start = monotonic()
            built = rebuild(store,release_id=receipt["release"])
            results.append(round(monotonic()-start,4))
            after = fingerprint(db)
            require(first==after,[key for key,v in first["tables"].items() if after["tables"][key]!=v])
            require(built["decision"]==receipt["decision"],"reopen matrix drift")
        report = diagnose(db)
        require(len(report["ledger"])==first["tables"]["fact"]["rows"],"unclassified observation")
        require(len(report["cells"])==9*len(set(r["project_id"] for r in report["cells"])),"incomplete matrix")
        require(len(report["combinations"])==511,"subset enumeration")
        require(not db.execute("""SELECT 1 FROM flow_applicability
                    WHERE eligible>json_array_length(outputs)""").fetchone(),"pending applicable route")
        require(not db.execute("""SELECT 1 FROM decision_lineage l
                  WHERE NOT EXISTS(SELECT 1 FROM accepted_values a JOIN validations v USING(validation_id)
                  JOIN candidates c USING(candidate_id) JOIN raw_observations r USING(raw_record_id)
                  WHERE a.release_id=? AND r.observation_id=l.fact_id)""",(receipt["release"],)).fetchone(),
                "decision not backed by a live selection")
        return first,report,results,built,integrity(db)


def withdraw(path,params,receipt,options):
    from au_ree_v3.study_admission import admit
    from au_ree_v3.research_runtime import rebuild
    from au_ree_v3.store import Store
    control = path.with_name("withdraw.sqlite")
    with Store(path) as s, Store(control) as t:
        s.connection.backup(t.connection)
    event = next(e for e in receipt["events"] if e["outcome"]=="selected")
    dropped = admit(control,*params,withdraw=(event["detail"]["oid"],),**options)
    require(dropped["release"]!=receipt["release"],"immutable version")
    require(dropped["decision"]["criteria"].get("D1",0)+1==receipt["decision"]["criteria"]["D1"],"withdrawal")
    with Store(control,trusted_temporal_evidence_ids=receipt['evidence_ids']) as s:
        original = rebuild(s,release_id=receipt["release"])
        require(original["decision"]==receipt["decision"],"previous version changed")
        historical = rebuild(s)
        require(historical["decision"]["source"]!=receipt["release"],"frozen path")
    control.unlink()
    return dict(withdrawn=dropped["withdrawn"],release=dropped["release"],decision=dropped["decision"],
                restored=original["decision"],frozen=historical["decision"])


def run(args):
    sys.meta_path.insert(0,ExcludeLegacy())
    sys.addaudithook(protected)
    from au_ree_v3.study_admission import admit
    from au_ree_v3.store import Store
    from au_ree_v3.explorer import build_site
    from au_ree_v3.research_runtime import fingerprint
    from au_ree_v3.research_support import diagnose
    args.out.mkdir(parents=True,exist_ok=False)
    dbfile = args.out/"research.sqlite"
    with sqlite3.connect(args.database.resolve().as_uri()+"?mode=ro",uri=True) as src, sqlite3.connect(dbfile) as dst:
        src.backup(dst)
        keys = immutable(src)
        before = fingerprint(src)
    with Store(dbfile) as store:
        save(args.out/"initial.json",diagnose(store.connection))
        if args.train:
            from au_ree_v3 import research_features
            with store.transaction():
                db = store.connection
                set_id = research_features.rebuild_features(db)["set_id"]
                research_features.fit_shadow(db,set_id)
                research_features.evaluate(db,set_id,cas=args.cas)
    params = args.cas,args.manifest,args.code_commit
    options = dict(index=args.index,mode=args.mode)
    start = monotonic()
    receipt = admit(dbfile,*params,**options)
    elapsed = round(monotonic()-start,4)
    save(args.out/"admission.json",receipt)
    first,report,times,built,checks = replay(dbfile,receipt)
    save(args.out/"diagnosis.json",report)
    removed = None
    if args.repeat:
        require(admit(dbfile,*params,**options)==receipt,"re-issuance mismatch")
        removed = withdraw(dbfile,params,receipt,options)
    with Store(dbfile) as store:
        db = store.connection
        require(fingerprint(db)==first,"duplicate issue")
        require(keys.items()<=immutable(db).items(),"changed evidence")
        site = build_site(db,args.out/"site",cutoff=db.execute("SELECT max(cutoff) FROM study_context").fetchone()[0])
        graph = dict(db.execute("SELECT status,count(*) FROM graph_edge GROUP BY status"))
        distributions = dict(Counter(x["disposition"] for x in report["ledger"] if x["id"] in keys))
    save(args.out/"verified.json",dict(before=before["sha256"],result=first,**checks,old_dispositions=distributions,
         graph=graph,qualification=report["support"],site=site,incremental=times,admit=elapsed,withdrawal=removed,
         features=built["features"],semantic=built["semantics"],measurement=built["measurement"],
         peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
    print(first["sha256"],receipt["decision"],times,flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("database","cas","manifest","out"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--code-commit",required=True)
    parser.add_argument("--index",type=Path)
    parser.add_argument("--mode",choices=["fixed","combined","auto"],default="fixed")
    parser.add_argument("--train",action="store_true")
    parser.add_argument("--repeat",action="store_true")
    run(parser.parse_args())
