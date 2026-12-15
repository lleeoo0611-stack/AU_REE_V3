"""Offline shadow diagnostics. No predicted role is a selection or a source."""

from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
from itertools import combinations
import json
import re
import sqlite3

from .documents import DocumentCache
from .table_role_model import features, fit_coefficients, class_scores


def accepted_rows(database):
    query = """SELECT DISTINCT r.payload, a.payload FROM raw_observations r
        JOIN candidates c USING(raw_record_id) JOIN validations v USING(candidate_id)
        JOIN accepted_values x USING(validation_id) JOIN anchors a ON r.anchor_id=a.anchor_id
        AND r.source_sha=a.source_sha ORDER BY r.payload"""
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        for raw, proof in db.execute(query):
            x, a = json.loads(raw), json.loads(proof)
            yield (x["project_id"], x["source_sha"], a["page"], a["quote"], x["raw_value"],
                   x["raw_unit"], x["variable"], x["category"], x["material_basis"], x["statement_id"], "sqlite")


def _reported(board):
    for project in board["projects"]:
        for field, cell in project["cells"].items():
            for x in cell["entries"]:
                if (x["origin"]!="AS_REPORTED_RESOURCE" or "OCR_UNCHECKED" in x["badges"]
                        or x.get("evidence_grade")=="OCR_UNCHECKED"):
                    continue
                a=x["evidence"]
                yield (project["project_id"], a.get("sha256"), a.get("page"), a.get("quote"), x.get("raw_value"),
                       x.get("raw_unit"), field, x.get("category"), x.get("material"), x.get("statement_id"), "display")


def _column(field):
    if field.endswith("ore_mt"):
        return "ore"
    if field.endswith("treo_kt"):
        return "contained"
    if field.endswith("grade"):
        return "grade"
    if field.startswith("el_") or field.endswith("_ppm"):
        return "component"
    return None


def _examples(database, board, store, counts):
    cache, docs, seen = DocumentCache(), {}, set()
    for source in (accepted_rows(database), _reported(board)):
        for pid,h,page,quote,raw,unit,f,category,material,statement,kind in source:
            counts["available_"+kind]+=1
            if not all((page,quote,h,raw,unit,statement,_column(f))) or not store.path(h).exists():
                continue
            if h not in docs:
                docs[h]=cache.pdf(store.read(h), h).pages
            if not 1<=page<=len(docs[h]):
                continue
            lines=docs[h][page-1].splitlines()
            body=" ".join(" ".join(lines).split())
            phrase=" ".join(quote.split())
            token=re.compile(r"(?<![\d.])"+re.escape(str(raw))+r"(?!\d|\.\d)")
            if phrase not in body or len(token.findall(phrase))!=1:
                continue
            key=h,page,phrase,raw
            if key in seen:
                continue
            seen.add(key)
            counts["aligned_"+kind]+=1
            position=body.index(phrase)
            header=body[max(0,position-300):position]
            row=dict(header=header,caption=phrase,geometry={},literal=str(raw),adjacent_rows=[])
            vector=features(row)
            vector["inline_position"]=token.search(phrase).start()/len(phrase)
            labels=dict(column=_column(f),unit=unit,jorc=category,material=material)
            yield dict(pid=pid,sha=h,page=page,identity=sha256(repr(key).encode()).hexdigest(),kind=kind,
                       labels=labels,statement=statement,vector=vector,context=header+" "+phrase,
                       family=sha256(" ".join(docs[h][0].lower().split())[:500].encode()).hexdigest())


def grouped_folds(records, issuers, *, components=False):
    """Co-locate shared documents, cover families and all issuer aliases transitively."""
    parents={}
    def root(x):
        while x!=parents.setdefault(x,x):
            x=parents[x]
        return x
    for r in records:
        group=root("sha:"+r["sha"])
        for key in ["cover:"+r["family"],"project:"+r["pid"],*issuers[r["pid"]]]:
            parents[root(key)]=group
    if components:
        return {r["sha"]:root("sha:"+r["sha"]) for r in records}
    sizes=Counter(root("sha:"+r["sha"]) for r in records)
    loads=[0]*min(5,len(sizes))
    mapping={}
    for group,size in sorted(sizes.items(), key=lambda kv:(-kv[1],kv[0])):
        fold=loads.index(min(loads))
        mapping[group]=fold
        loads[fold]+=size
    return {r["sha"]:mapping[root("sha:"+r["sha"])] for r in records}


def _word_set(value):
    return set(re.findall(r"[a-z0-9]{3,}",value.casefold()))-{"project","rare","earth","ree","resource","deposit"}


def _relationship_rows(records, projects, folds):
    grouped=defaultdict(list)
    for row in records:
        grouped[row["sha"]].append(row)
        context=_word_set(row["context"])
        pid=row["pid"]
        names=_word_set(projects[pid]["name"])
        if not names:
            continue
        # Hard distractors are other registry projects in the same fold only.
        peers={r["pid"] for r in records if folds[r["sha"]]==folds[row["sha"]]}-{pid}
        options={p:_word_set(projects[p]["name"]) for p in peers}
        peers=sorted(p for p,other in options.items() if other and not names.intersection(other))
        if not peers:
            continue
        peer=max(peers,key=lambda p:len(context & options[p]))
        for label,tokens in (("linked",names),("distractor",options[peer])):
            vector={"overlap":len(tokens&context)/len(tokens),"matches":len(tokens&context)}
            yield "scope",row,vector,label
    for rows in grouped.values():
        for a,b in combinations(rows,2):
            if a["page"]==b["page"] or a["pid"]!=b["pid"]:
                continue
            if not a["labels"]["jorc"] or not b["labels"]["jorc"]:
                continue
            if a["statement"]!=b["statement"] and a["labels"]["jorc"]==b["labels"]["jorc"]:
                continue
            overlap=_word_set(a["context"]) & _word_set(b["context"])
            vector={"distance":abs(a["page"]-b["page"]), "common_words":len(overlap)}
            same=a["labels"]["jorc"]==b["labels"]["jorc"]
            pair=dict(a,identity=a["identity"]+"+"+b["identity"])
            yield "cross_page",pair,vector,"same_class_statement" if same else "other_class"


def _evaluate(rows, weak=()):
    predictions, models = [], {}
    for fold in sorted({r[0] for r in rows}):
        model=fit_coefficients([(x,label) for k,_,x,label in (*rows,*weak) if k!=fold])
        if model is None:
            continue
        models[fold]=model
        for k,identity,vector,label in rows:
            if k==fold:
                scores=class_scores(model,vector)
                predictions.append((k,identity,label,model["classes"][scores.index(max(scores))]))
    metrics=dict(rows=len(rows),tested=len(predictions),folds=len(models),labels=Counter(x[-1] for x in rows))
    if predictions:
        from sklearn.metrics import f1_score, precision_score, recall_score
        actual=[p[2] for p in predictions]
        predicted=[p[3] for p in predictions]
        metrics.update(macro_precision=float(precision_score(actual,predicted,average="macro",zero_division=0)),
                       macro_recall=float(recall_score(actual,predicted,average="macro",zero_division=0)),
                       training_sizes=[sum(k!=fold for k,*_ in (*rows,*weak)) for fold in sorted(models)],
                       accuracy=sum(x==y for x,y in zip(actual,predicted,strict=True))/len(actual),
                       macro_f1=float(f1_score(actual,predicted,average="macro",zero_division=0)))
    return metrics,dict(models=models,predictions=predictions,examples=rows)


def shadow_experiment(database, board, store, claims=None):
    """Measure grouped out-of-fold predictions and archive weights without a model loader."""
    projects={p["project_id"]:p for p in board["projects"]}
    issuers={pid:{re.sub(r"\b(limited|ltd|plc)\b|\W","",x["value"].casefold())
                  for x in p["cells"]["developer"]["entries"]} for pid,p in projects.items()}
    counts=Counter()
    records=[r for r in _examples(database,board,store,counts) if issuers[r["pid"]]-{""}]
    folds=grouped_folds(records,issuers)
    tasks=defaultdict(list)
    for row in records:
        for task,label in row["labels"].items():
            if label and not label.startswith("材料未另註"):
                tasks[task].append((folds[row["sha"]],row["identity"],row["vector"],label))
    for task,row,vector,label in _relationship_rows(records,projects,folds):
        tasks[task].append((folds[row["sha"]],row["identity"],vector,label))
    output=dict(schema="evidence-shadow-v1",counts=counts,candidate=board["candidate_id"],tasks={},
                sqlite_sha256=sha256(database.read_bytes()).hexdigest(),documents=len(folds),folds=folds)
    if claims:
        weak=[(folds[h],ident,v,role) for h,ident,v,role in _weak_examples(claims,records,store,counts)]
        metrics,bundle=_evaluate(tasks["column"],weak)
        bundle["weak_training_only"]=weak
        metrics["archive"]=store.put(json.dumps(bundle,sort_keys=True,separators=(",",":")).encode())
        output["tasks"]["column_augmented"]=metrics
    for task in ("column","unit","jorc","material","scope","cross_page"):
        metrics,bundle=_evaluate(tasks[task])
        metrics["archive"]=store.put(json.dumps(bundle,sort_keys=True,separators=(",",":")).encode())
        output["tasks"][task]=metrics
    return output


def feedback_experiment(database, board, store, output):
    """Keep exactly the original test rows and partitions. New labels can only enter training."""
    original=json.loads(store.read(output["tasks"]["column"]["archive"]))["examples"]
    seen={ex[1] for ex in original}
    folds=output["folds"]
    changes=Counter()
    addition=[]
    for r in _examples(database,board,store,changes):
        if r["identity"] in seen or r["kind"]!="display":
            continue
        if r["sha"] not in folds:
            changes["without_fixed_group"]+=1
            continue
        addition.append((folds[r["sha"]],r["identity"],r["vector"],r["labels"]["column"]))
    weak=json.loads(store.read(output["tasks"]["column_augmented"]["archive"]))["weak_training_only"]
    metrics,bundle=_evaluate(original,[*weak,*addition])
    bundle.update(weak_training_only=weak,new_training_only=addition)
    metrics.update(added=len(addition),unassigned=changes["without_fixed_group"],
                   archive=store.put(json.dumps(bundle,sort_keys=True,separators=(",",":")).encode()))
    output["tasks"]["column_feedback"]=metrics


def _weak_examples(claims, records, store, counts):
    """Training-only positions. Never distribute one claim label to its neighbouring markers."""
    import gzip
    from decimal import Decimal
    raw=store.read(claims)
    data=json.loads(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw)
    anchors={r["sha"]:r for r in records}
    pages={}
    cache=DocumentCache()
    seen=set()
    for project in data["projects"]:
        for item in project["observations"]:
            counts["claims"]+=1
            h=item.get("source_sha256")
            page=item.get("pdf_page")
            role=_column(item["variable"])
            if not role or h not in anchors or not page:
                counts["weak_no_group_or_role"]+=1
                continue
            if h not in pages:
                pages[h]=cache.pdf(store.read(h),h).pages
            if not 1<=page<=len(pages[h]):
                counts["weak_page"]+=1
                continue
            source=pages[h][page-1].replace(",","")
            markers=[str(x).replace(",","") for x in item.get("page_markers",[])]
            token=re.compile(r"(?<![\d.])"+re.escape(format(Decimal(str(item["value"])).normalize(),"f"))+
                             (r"0*" if "." in format(Decimal(str(item["value"])).normalize(),"f") else r"(?:\.0+)?")+
                             r"(?!\d|\.\d)")
            lines=[s for s in source.splitlines() if len(token.findall(s))==1 and matching_markers(s,markers)]
            if len(lines)!=1:
                counts["weak_row_absent_or_ambiguous"]+=1
                continue
            offset=source.index(lines[0])
            context=source[max(0,offset-420):offset]+lines[0]
            if not column_context(context,role,item):
                counts["weak_header_unit"]+=1
                continue
            line=lines[0]
            key=h,page,line,str(item["value"])
            if key in seen:
                counts["weak_duplicate"]+=1
                continue
            seen.add(key)
            counts["weak_aligned"]+=1
            offset=source.index(line)
            vector=features(dict(header=source[max(0,offset-300):offset],caption=line,geometry={},
                                 literal=str(item["value"]),adjacent_rows=[]))
            vector["inline_position"]=token.search(line).start()/len(line)
            yield h,sha256(repr(key).encode()).hexdigest(),vector,role


def matching_markers(line,markers):
    """Require at least two different corroborating tokens on this physical row."""
    numeric={m for m in markers if re.fullmatch(r"\d+(?:\.\d+)?",m)}
    tokens=set(re.findall(r"(?<![\d.])\d+(?:\.\d+)?(?!\d|\.\d)",line))
    return len(numeric)>=2 and numeric.issubset(tokens)


def column_context(text,role,item):
    """Require a physical quantity and its stated unit. Never append the claim label to the features."""
    unit=str(item.get("unit","")).split()
    if not unit or not re.search(r"(?<!\w)"+re.escape(unit[0])+r"(?!\w)",text,re.I):
        return False
    if role=="component":
        species=re.search(r"_([a-z]{1,2})(?:\d*o\d+)?_ppm$",item["variable"],re.I)
        return bool(species and re.search(r"\b"+species[1]+r"(?:\d*O\d+)?\b",text,re.I))
    terms={"ore":r"\b(?:tonnes?|tonnage|ore|mt)\b","grade":r"\b(?:grade|TREO)\b",
           "contained":r"\b(?:contained|TREO)\b"}
    return bool(re.search(terms[role],text,re.I))
