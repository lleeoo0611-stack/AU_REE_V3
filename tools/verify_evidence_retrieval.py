"""Blind cell ranking on the frozen geometry pools. Labels are consulted only by the scorer."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import sys
from au_ree_v3.evidence_scoring import EVENT, LEVELS, levels, locate_originals, matches
from math import log2
from pathlib import Path
import json
import sqlite3
from time import perf_counter


def routes(db):
    result = defaultdict(set)
    for h,pid,code in db.execute("""SELECT DISTINCT sha256,p.project_id,f.value
         FROM document_provenance p LEFT JOIN fact f ON p.project_id=f.project_id AND f.quantity='listing'
         WHERE p.temporal_status='ELIGIBLE'"""):
        result[h].add(pid)
        if code:
            result[h].add(code)
    return result


def rank_cells(sources, issuers, structured):
    """A unit and a classification are not a column identifier. Never select values here."""
    by_question = defaultdict(dict)
    for sha,doc in sources.items():
        density = Counter((v["page"],v["line"]) for v in doc["values"] if v.get("category_token"))
        for v in doc["values"]:
            key = sha,v["page"],v["line"],v["column"]
            score = (density[key[1:3]],int(bool(v.get("printed_header")))) if structured else (0,)
            for org in issuers[sha]:
                by_question[org,v["unit"],(v.get("category_token") or "").casefold()][key] = score
    # Leave ties in document/reading order. No column, date, literal or source is supplied as a target.
    return {k: sorted(sorted(v),key=v.get,reverse=True) for k,v in by_question.items()}


def evaluate(answers, pool):
    counts,ranks,targets = Counter(),{},defaultdict(set)
    for key,lab in answers.items():
        query = lab["issuer"],lab["unit"],(lab.get("category") or "").casefold()
        ordered = pool.get(query,[])
        target = tuple(lab[k] for k in ("source","page","line","column"))
        if target in targets[query]:
            raise ValueError("duplicate target for the same ranked list")
        targets[query].add(target)
        rank = ordered.index(target)+1 if target in ordered else None
        ranks[key] = rank
        counts["abstain_if_ambiguous"] += len(ordered)!=1
        counts["wrong_singleton"] += len(ordered)==1 and rank!=1
        for k in (1,3,5,10):
            counts["recall@"+str(k)] += bool(rank and rank<=k)
        for i,level in enumerate(("document","page","row","cell"),1):
            counts[level+"_retrieved"] += any(item[:i]==target[:i] for item in ordered)
            counts[level+"_first"] += bool(ordered and ordered[0][:i]==target[:i])
    n = len(answers)
    sizes = sorted(map(len,targets.values()),reverse=True)
    return dict(n=n,distinct_queries=len(targets),group_sizes=sizes,
                capacities={k:sum(min(v,k) for v in sizes)
                  for k in (1,3,5,10)},hits=counts,ranks=ranks,
                precision_at_one=counts["recall@1"]/n,mrr=sum(1/r for r in ranks.values() if r)/n,
                ndcg=sum(1/log2(1+r) for r in ranks.values() if r)/n)


def run(db, results, questions):
    issuers = routes(db)
    out = {}
    for mode in ("ordered","structured"):
        start = perf_counter()
        pool = rank_cells(results,issuers,mode=="structured")
        elapsed = perf_counter()-start
        out[mode] = evaluate(questions,pool)
        out[mode]["pool_seconds"] = round(elapsed,6)
    return out



def project_groups(db,index):
    """Connected components are assigned as units, before reading reference answers."""
    from au_ree_v3.research_features import issuer_keys
    from au_ree_v3.evidence_learning import grouped_folds
    keys = issuer_keys(db,all_declared=True)
    docs = defaultdict(set)
    for h,pid,report in db.execute("""SELECT DISTINCT sha256,project_id,document_id
                FROM document_provenance JOIN document_version USING(sha256)
                WHERE project_id IS NOT NULL AND media_type='application/pdf'"""):
        docs[h].add(pid)
        if report:
            keys[pid].add("document:"+report)
    for pid,h,prior in db.execute("SELECT project_id,report,original FROM edition_relation"):
        for value in (h,prior):
            if value:
                keys[pid].add("sha:"+value)
    for h,family in db.execute("SELECT sha256,family FROM report_family"):
        for pid in docs[h]:
            keys[pid].add("family:"+family)
    families = {}
    for h,cover in index.execute("SELECT sha,body FROM page_map JOIN passages ON passages.rowid=page_map.id WHERE page=1"):
        text = " ".join(cover.lower().split())[:500]
        if text:
            families[h] = sha256(text.encode()).hexdigest()
    records = [dict(pid=pid,sha=h,family=families.get(h,h)) for h in docs for pid in docs[h]]
    for pid, in db.execute("SELECT id FROM graph_node WHERE kind='Project'"):
        records.append(dict(pid=pid,sha=pid,family=pid))
    roots = grouped_folds(records,keys,components=True)
    components = defaultdict(set)
    for r in records:
        components[roots[r["sha"]]].add(r["pid"])
    result = {}
    for projects in components.values():
        key = sha256("|".join(sorted(projects)).encode()).hexdigest()
        for pid in projects:
            result[pid] = ("validation" if int(key,16)%2==0 else "held_out",key)
    return result


def selections(db,release,assets=None):
    """Use one pinned release, never a mixture of snapshots present in the database."""
    out = {}
    rows = db.execute("""SELECT r.project_id,r.source_sha,r.payload,e.payload
        FROM accepted_values a JOIN validations USING(validation_id) JOIN candidates USING(candidate_id)
        JOIN raw_observations r USING(raw_record_id) JOIN anchors e USING(anchor_id,source_sha)
        WHERE a.release_id=? AND json_extract(validations.payload,'$.outcome')='VALIDATED'""",(release,))
    for pid,h,r,e in rows:
        raw,anchor = json.loads(r),json.loads(e)
        if not anchor.get("page") or not anchor.get("quote"):
            continue
        key = pid,raw["variable"]
        if key in out:
            raise ValueError("ambiguous release reference")
        value,unit = raw["raw_value"],raw["raw_unit"]
        if raw["variable"]=="study_maturity_ord":
            value,unit = raw["event_date"],json.loads(raw["original_payload"])["stage"]
        kind = "event" if raw["variable"]==EVENT else (
            "prose" if anchor.get("table") in {"Narrative","Issuer summary","ASX report Resource Summary"} else "table")
        out[key] = dict(kind=kind,source_locator=anchor["locator"],bbox=anchor.get("bbox"),
                        reported_row=anchor.get("row"),reported_column=anchor.get("column"),
                        table=anchor.get("table"),scope_id=raw["scope_id"],sha=h,page=anchor["page"],quote=anchor["quote"],value=value,unit=unit,
                        observation=raw["observation_id"],role=raw["variable"])
    if not out:
        raise ValueError("empty release reference")
    return locate_originals(out,assets) if assets else out


def score_retrieval(ranks,groups,references,verified):
    details = []
    for (pid,goal),methods in ranks.items():
        split,component = groups[pid]
        ref = references.get((pid,goal))
        current = verified.get((pid,goal))
        for mode,pool in methods.items():
            row = dict(project=pid,component=component,split=split,goal=goal,mode=mode,
                       labelled=bool(ref),no_candidate=not pool["cells"])
            details.append(row)
            if not ref:
                continue
            row["reference"] = ref["observation"]
            row["selected"] = current["observation"] if current else None
            row.update(kind=ref.get("kind","table"),unresolved=ref.get("unresolved"),levels={},
                       recommendation_submitted=False,new_admission=False,unchanged_selection=current==ref)
            if not row["unresolved"]:
                if row["kind"]=="table" and not (ref.get("locator") and ref.get("row_box")):
                    row["unresolved"]="missing physical table anchor"
                if row["kind"]!="table" and ref.get("block") is None:
                    row["unresolved"]="missing unique text block"
            h,p = ref["sha"],ref["page"]
            for k in (1,5):
                hits = set()
                if h in pool["documents"][:k]:
                    hits.add("document")
                if (h,p) in map(tuple,pool["pages"][:k]):
                    hits.add("page")
                for c in pool["cells"][:k]:
                    if (c["sha"],c["page"])==(h,p):
                        hits.update(levels(c,ref))
                if "evidence" in hits and current==ref:
                    hits.add("retained_reference")
                row["levels"][k]=sorted(hits)
            row["selection_changed"]=current!=ref
            row["candidates"]=[sorted(levels(c,ref)) for c in pool["cells"][:5]]
    return details


def summarize(rows):
    result = {}
    for split in ("validation","held_out","all"):
        for mode in ("ordered","structured"):
            group=[r for r in rows if (split=="all" or r["split"]==split) and r["mode"]==mode]
            labels=[r for r in group if r["labelled"]]
            result[split,mode]=dict(questions=len(group),n=len(labels),unlabelled=len(group)-len(labels),
                components=len({r["component"] for r in labels}),projects=len({r["project"] for r in labels}),
                reviewed=sum(bool(r["selected"]) for r in labels),
                unresolved=sum(bool(r["unresolved"]) for r in labels),
                unchanged_selection=sum(r["unchanged_selection"] for r in labels),
                submitted=sum(r["recommendation_submitted"] for r in labels),
                new_admissions=sum(r["new_admission"] for r in labels),
                abstain=sum(r["no_candidate"] for r in labels),selection_changed=sum(r["selection_changed"] for r in labels),
                hits={k:{level:sum(level in r["levels"][k] for r in labels)
                      for level in (*LEVELS,"retained_reference")} for k in (1,5)})
    return {"/".join(k):v for k,v in result.items()}


def blind(args):
    from au_ree_v3.evidence_discovery import question_search
    from au_ree_v3.sources import ContentStore
    def connect(path):
        return closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True))
    start=perf_counter()
    spec=Path("tests/fixtures/issuer_questions_v1.json").read_bytes()
    with connect(args.database) as source, connect(args.index) as index:
        groups=project_groups(source,index)
        start_search=perf_counter()
        ranks=question_search(source,index,ContentStore(args.cas),json.loads(spec)["questions"])
    elapsed=perf_counter()-start_search
    data=json.dumps([[*k,v] for k,v in sorted(ranks.items())],ensure_ascii=False,sort_keys=True).encode()
    args.outputs.mkdir(parents=True,exist_ok=False)
    (args.outputs/"ranks.json").write_bytes(data)
    # Only now access labelled data. Search never receives the target databases.
    with connect(args.reference) as previous, connect(args.current) as new:
        assets=ContentStore(args.cas)
        rows=score_retrieval(ranks,groups,selections(previous,args.previous_release,assets),
                             selections(new,args.release,assets))
    receipt=dict(protocol=sha256(spec).hexdigest(),ranks=sha256(data).hexdigest(),search_seconds=elapsed,
                 seconds=perf_counter()-start,summary=summarize(rows),rows=rows)
    (args.outputs/"scores.json").write_text(json.dumps(receipt,sort_keys=True))
    print(json.dumps(receipt["summary"]))


def run_blind(argv):
    parser=ArgumentParser()
    for name in ("database","index","cas","reference","current","outputs"):
        parser.add_argument(name,type=Path)
    parser.add_argument("previous_release")
    parser.add_argument("release")
    blind(parser.parse_args(argv))


if __name__=="__main__":
    if sys.argv[1:2]==["blind"]:
        sys.exit(run_blind(sys.argv[2:]))
    parser = ArgumentParser()
    parser.add_argument("database",type=Path)
    parser.add_argument("outputs",type=Path)
    parser.add_argument("suites",nargs="+")
    args=parser.parse_args()
    with sqlite3.connect(args.database.resolve().as_uri()+"?mode=ro",uri=True) as connection:
        for name in args.suites:
            data=json.loads((args.outputs/f"{name}-replay.json").read_bytes())["sources"]
            labels=json.loads(Path(f"tests/fixtures/geometry_{name}_v1.json").read_bytes())["expected"]
            report=run(connection,data,labels)
            (args.outputs/f"{name}-rank.json").write_text(json.dumps(report,sort_keys=True))
            print(name, [v["hits"]["recall@1"] for v in report.values()],report["structured"]["hits"])
