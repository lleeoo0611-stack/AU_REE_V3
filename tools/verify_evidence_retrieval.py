"""Blind cell ranking on the frozen geometry pools. Labels are consulted only by the scorer."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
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
    counts,ranks,queries = Counter(),{},Counter()
    for key,lab in answers.items():
        query = lab["issuer"],lab["unit"],(lab.get("category") or "").casefold()
        queries[query]+=1
        ordered = pool.get(query,[])
        target = tuple(lab[k] for k in ("source","page","line","column"))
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
    return dict(n=n,distinct_queries=len(queries),capacities={k:sum(min(v,k) for v in queries.values())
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


if __name__=="__main__":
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
