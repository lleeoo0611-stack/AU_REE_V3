"""Replay the frozen public passage benchmark offline. No answer or page sent to a model."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from au_ree_v3.semantic_review import passages, review
from au_ree_v3.sources import ContentStore

FIXTURES = Path(__file__).resolve().parents[1]/"tests"/"fixtures"


def restore(groups, store):
    docs = {r["sha256"] for g in groups.values() for r in g["samples"] if "sha256" in r}
    lookup = {}
    for source in sorted(docs):
        for item in passages(store.read(source),source):
            lookup[source,item["page"],item["block"],item["sentence"]] = item["text"]
    for case in groups.values():
        for r in case["samples"]:
            if "sha256" in r:
                text = lookup[r["sha256"],r["page"],r["block"],r["sentence"]]
                if sha256(text.encode()).hexdigest()!=r["text_sha256"]:
                    raise ValueError("reader or source drift")
                r["text"] = text


def evaluate(store):
    groups = json.loads((FIXTURES/"semantic_review_v1.json").read_text())
    groups["synthetic"]["samples"] = json.loads((FIXTURES/"semantic_events.json").read_text())
    restore(groups,store)
    results = {}
    for name,case in groups.items():
        samples = case["samples"]
        items = [dict(text=r["text"]) for r in samples]
        focus = "quantities" if name=="quantities" else "events"
        result = review(items,store,receipt=case["receipt"],focus=focus)
        if result["request"]!=case["request"]:
            raise ValueError("request mismatch")
        scores = {}
        for sample,row in zip(samples,result["rows"],strict=True):
            n = row["advice"]
            if focus=="quantities":
                answers = {"nano":n["quantity"]}
            else:
                answers = {"nano":[n["stage"],n["date"]] if n["stage"] or n["date"] else None}
                for rule in ("local","candidate"):
                    answers[rule] = list(row[rule][:2]) if row[rule] else None
            for mode,value in answers.items():
                score = scores.setdefault(mode,dict(correct=0,incorrect_claim=0,missed=0,total=0))
                score["total"] += 1
                if value==sample["expected"]:
                    score["correct"] += 1
                else:
                    score["incorrect_claim" if value else "missed"] += 1
        results[name] = scores
    return results


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cas",required=True,type=Path)
    print(json.dumps(evaluate(ContentStore(parser.parse_args().cas)),indent=2))
