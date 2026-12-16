"""Private, read-only comparison of two verify_study_admission output directories."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


def observations(db,release):
    rows = db.execute("""SELECT r.observation_id,r.project_id,r.source_sha,r.payload,e.payload,c.payload
        FROM accepted_values a JOIN validations USING(validation_id) JOIN candidates c USING(candidate_id)
        JOIN raw_observations r USING(raw_record_id) JOIN anchors e USING(anchor_id,source_sha)
        WHERE release_id=? ORDER BY r.observation_id""",(release,))
    values = {}
    for oid,pid,h,r,e,c in rows:
        raw,anchor,candidate = map(json.loads,(r,e,c))
        field = raw["variable"]
        values[oid]=dict(project=pid,field=field,sha=h,page=anchor["page"],quote=anchor["quote"],
                         value=candidate["value"],unit=candidate["unit"],original=raw["raw_value"],
                         issued=raw.get("reported_publication_date"),date=raw.get("event_date"),
                         scope=raw.get("scope_id"),anchor=raw["anchor_id"])
    return values


def read(path):
    receipt = json.loads((path/"admission.json").read_bytes())
    release = receipt["release"]
    with closing(sqlite3.connect((path/"research.sqlite").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        inputs = observations(db,release)
        if len(inputs)!=receipt["selections"]:
            raise ValueError("incomplete or mismatched release")
        names = dict(db.execute("SELECT id,name FROM graph_node WHERE kind='Project'"))
        outcomes = defaultdict(dict)
        occurrences = Counter()
        for event in receipt["events"]:
            pid,claim,details = event["project_id"],event["claim"],event["detail"]
            occurrences[pid,claim] += 1
            number = occurrences[pid,claim]
            if number>1:
                first = outcomes[pid][claim]
                if any(first[k]!=v for k,v in event.items()) or event["outcome"]=="selected":
                    raise ValueError("inconsistent or selected duplicate claim")
                claim += f"#{number}"
            selected = event["outcome"]=="selected"
            witness = inputs[details["oid"]] if selected else {}
            if selected and (witness["project"]!=pid or witness["date"]!=details["date"]):
                raise ValueError("event selection and receipt disagree")
            outcomes[pid][claim] = dict(**event,observation=witness)
        results = {}
        for table in ("ranking_result","sensitivity_result"):
            results[table] = sorted(db.execute("SELECT * FROM "+table),key=str)
    return dict(names=names,release=release,inputs=inputs,outcomes=outcomes,**results)


def compare(old,new):
    if old["names"]!=new["names"]:
        raise ValueError("project registry changed")
    projects = []
    for pid,name in sorted(old["names"].items()):
        a,b = [data["outcomes"].get(pid,{}) for data in (old,new)]
        changes = [dict(claim=k,before=a.get(k),after=b.get(k)) for k in sorted(a.keys()|b.keys())
                   if a.get(k)!=b.get(k)]
        winners = [[c for c in group.values() if c["outcome"]=="selected"] for group in (a,b)]
        if any(len(group)>1 for group in winners):
            raise ValueError("multiple selected events")
        changed = [c["observation"] for c in winners[0]]!=[c["observation"] for c in winners[1]]
        projects.append(dict(project_id=pid,name=name,before=winners[0],after=winners[1],
                             changed=changed,differences=changes,counts=[len(a),len(b)]))
    report = dict(projects=projects,selection_changes=sum(p["changed"] for p in projects),
                  releases=[data["release"] for data in (old,new)])
    for key in ("inputs","ranking_result","sensitivity_result"):
        before,after = old[key],new[key]
        report[key] = dict(equal=before==after,before=before,after=after)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for flag in ("baseline","candidate","output"):
        parser.add_argument(flag,type=Path)
    args=parser.parse_args()
    report=compare(read(args.baseline),read(args.candidate))
    data=json.dumps(report,ensure_ascii=False,sort_keys=True).encode()
    with args.output.open("xb") as f:
        f.write(data)
    print(sha256(data).hexdigest(),report["selection_changes"])
