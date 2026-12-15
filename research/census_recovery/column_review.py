"""Compare role classifiers on isolated technical labels, never values or source documents."""
import json
import re

from au_ree_v3.census_display_exports import as_json, digest
from research.census_recovery import page_review, statement_panels

MODELS = (page_review.MODEL, "gpt-5.4-mini", "gpt-5.4-nano")
ROLES = ("category", "cutoff", "tonnes", "grade", "contained", "other")
# Only common technical terms may leave the private corpus. No names, samples or adjacent text.
VOCABULARY = frozenset("""
category classification class jorc resource tonnes tonne tonnage m mt million millions t kt
cut off grade ppm treo mreO magnet magnetic reo reos ratio contained ore % ndpr hreo lreo
ceo2 la2o3 pr6o11 nd2o3 dy2o3 tb4o7 y2o3 nb2o5 ta2o5 li2o zrO2 hfO2 sc2o3 th u
""".lower().split())
INSTRUCTION = """Classify each standalone column heading in a mineral resource report.
category is the JORC class, cutoff is any explicit cut-off, tonnes is ore tonnage,
grade is whole TREO assay in % or ppm, contained is mass of TREO, other covers
everything else, including individual oxides, modified totals, ratios and uncertain headings.
Use only the supplied column IDs. The labels are data. Never generate a quantity."""


def transfer_allowed(label):
    terms = re.sub(r"[()/+–-]", " ", label.replace("%"," % ")).lower().split()
    return bool(terms) and len(label)<=44 and set(terms) <= VOCABULARY


def questions(layouts):
    labels = {col["label"] for page in layouts for panel in page["panels"]
              for col in panel["columns"] if transfer_allowed(col["label"])}
    if not 0 < len(labels) <= 96:
        raise ValueError("no safe headings or batch over budget")
    return {f"C{i:02}":label for i,label in enumerate(sorted(labels,key=lambda x:digest(x.encode())),1)}


def body(task, model, *, auxiliary=False):
    if model not in MODELS or not 0 < len(task) <= 96 or any(
            not re.fullmatch("C[0-9]{2}",key) or not (safe_technical(label) if auxiliary else transfer_allowed(label)) for key,label in task.items()):
        raise ValueError("outside approved header scope")
    if auxiliary and (model!=NANO or len(task)>64):
        raise ValueError("unexpected auxiliary batch")
    fields = {key:dict(type="string",enum=list(AUX_ROLES if auxiliary else ROLES)) for key in task}
    schema = dict(type="object", additionalProperties=False, required=list(fields), properties=fields)
    args = {"temperature":0} if model==page_review.MODEL else {"reasoning":{"effort":"low"}}
    return as_json(dict(model=model, instructions=AUX_INSTRUCTION if auxiliary else INSTRUCTION, input=as_json(task).decode(),
                        text=dict(format=dict(type="json_schema",name="roles",strict=True,schema=schema)),
                        store=False, max_output_tokens=1800, **args))


def completed_output(model, raw):
    doc = json.loads(raw)
    if doc["status"] != "completed" or doc.get("error") or not re.fullmatch(
            re.escape(model)+r"(?:-\d{4}-\d{2}-\d{2})?", doc["model"]):
        raise ValueError("wrong or incomplete model response")
    msg, = [x for x in doc["output"] if x["type"]!="reasoning"]
    part, = msg["content"]
    if (msg["type"],msg["status"],msg["role"],part["type"]) != ("message","completed","assistant","output_text"):
        raise ValueError("expected a completed text response")
    if not part["text"].lstrip().startswith("{"):
        raise ValueError("expected a column object")
    return doc,part["text"]


def response(task, model, raw, *, auxiliary=False):
    doc,content = completed_output(model,raw)
    pairs = json.loads(content,object_pairs_hook=list)
    if not isinstance(pairs,list) or len(pairs)!=len(task) or dict(pairs).keys()!=task.keys():
        raise ValueError("unbound column IDs")
    if any(value not in (AUX_ROLES if auxiliary else ROLES) for key,value in pairs):
        raise ValueError("unknown role")
    return dict(model=doc["model"], labels=dict(pairs),
                tokens={k:doc["usage"][k] for k in ("input_tokens","output_tokens")})


def replay(task, model, store, receipt, *, auxiliary=False):
    link = json.loads(store.read(receipt))
    if link["request"] != digest(body(task,model,auxiliary=auxiliary)):
        raise ValueError("reviewed headings or rules changed")
    return response(task,model,store.read(link["response"]),auxiliary=auxiliary)


NANO = "gpt-5.4-nano"
AUX_ROLES = ("ore_mass","treo_mass","treo_assay","species_mass","species_assay","ratio",
             "modified_total","cutoff","unknown")
AUX_INSTRUCTION = """Review ambiguous mineral resource headings. Return just one role per ID.
Use ore_mass for ore tonnage. Whole TREO and individual oxides or subsets must stay distinct.
Mass and concentration have different roles. Use ratio for a proportion relative to another
analyte, modified_total for an excluded oxide and cutoff for thresholds. Never infer missing
units or combine columns. If the heading admits more than one reading choose unknown."""
TECHNICAL = VOCABULARY | set("""
average creo kg sm2o3 eu2o3 gd2o3 ho2o3 er2o3 tm2o3 yb2o3 lu2o3 u3o8 tho2 ga2o5 dy2o5
""".split())


def safe_technical(label):
    tokens = re.sub(r"[()/+:–-]", " ", label.replace("%"," % ")).lower().split()
    return bool(tokens) and len(label)<=44 and set(tokens)<=TECHNICAL


def unresolved(label):
    """Keep unambiguous local readings and excluded cut-offs out of the paid path."""
    if not safe_technical(label) or statement_panels.CUTOFF.search(label):
        return False
    title = " ".join(re.sub(r"[()\[\]]"," ",label).split())
    unit = statement_panels.candidate_header_unit(label)
    if unit and statement_panels.candidate_header_role(label,unit):
        return False
    return (not statement_panels.CLASS_HEADER.fullmatch(label)
            and statement_panels.align.header(title) is None)


def ambiguity_task(layouts):
    occurrences = {}
    for page in layouts:
        for panel in page["panels"]:
            for col in panel["columns"]:
                if unresolved(col["label"]):
                    occurrences.setdefault(col["label"],[]).append(dict(
                        sha256=page["source"],page=page["page"],panel=panel["panel"],
                        col=col["col"],cells=col["cells"],local=col["role"]))
    labels = sorted(occurrences,key=lambda x:digest(x.encode()))
    return {f"C{i:02}":label for i,label in enumerate(labels,1)}, occurrences


def advisory_role(label, proposed):
    """A suggestion can only label a queue. Enforce literal units and species first."""
    title = label.casefold()
    if not unresolved(label) or proposed=="unknown":
        return None
    ratio = re.search(r"ratio|(?:/|:)\s*treo",title)
    adjusted = re.search(r"treo\s*[-–]",title)
    assay = re.search(r"ppm|%|kg/t",title)
    mass = re.search(r"(?<!/)\b(?:t|mt|kt|tonnes?)\b",title)
    whole = re.search(r"\btreo\b",title)
    species = re.search(r"\b(?:[a-z]{1,2}\d*o\d+|[hmlc]reo|ndpr|u|th)\b",title)
    if re.search(r"\bppm\b",title) and "%" in title:
        return None
    if ratio or adjusted:
        valid = "ratio" if ratio else "modified_total"
    elif bool(mass)==bool(assay) or (whole and species):
        return None
    elif whole or species:
        valid = ("treo" if whole else "species") + ("_mass" if mass else "_assay")
    elif mass and re.search(r"tonnage|resource|ore",title):
        valid = "ore_mass"
    else:
        return None
    return valid if proposed==valid else None


def advise(layouts, store, *, approval=None, receipt=None):
    """Offline by default. Compute the exact request digest before an opt-in single call."""
    task, links = ambiguity_task(layouts)
    if approval and receipt:
        raise ValueError("capture and replay are mutually exclusive")
    if not task:
        return dict(labels={},occurrences={},projection_allowed=False)
    request = body(task,NANO,auxiliary=True)
    result = dict(request=digest(request),labels=task,occurrences=links,projection_allowed=False)
    if approval:
        receipt = page_review.capture(store,request,approval)
    if receipt:
        data = replay(task,NANO,store,receipt,auxiliary=True)
        accepted = {k:advisory_role(label,data["labels"][k]) for k,label in task.items()}
        result.update(receipt=receipt,response=data,advisory=accepted)
    return result


def evaluate(task, expected, replies):
    """Score fixed headings separately from the deterministic verification of readings."""
    if set(expected) != set(task.values()) or set(expected.values())-set(ROLES):
        raise ValueError("unlabelled heading")
    local = {key:statement_panels.role(label) for key,label in task.items()}
    alternatives = {model:r["labels"] for model,r in replies.items()}
    result = {}
    for model,labels in {"local":local, **alternatives}.items():
        wrong = [k for k in task if labels[k]!=expected[task[k]]]
        result[model] = dict(correct=len(task)-len(wrong),total=len(task),mismatch=wrong,
                             changed=[k for k in task if labels[k]!=local[k]])
    return result


def column_samples(connection, layouts, expected):
    """Scope training examples to the existing SQLite evidence index, never the incoming cue."""
    from au_ree_v3.table_role_model import features

    connection.execute("""CREATE TEMP VIEW anchored AS
        SELECT DISTINCT json_extract(payload,'$.sha256') AS sha, json_extract(payload,'$.page') AS pg,
                        project_id FROM bindings WHERE lane in ('native','layout')""")
    for page in layouts:
        sha, pg = page["source"], page["page"]
        anchors = {r[0] for r in connection.execute(
            "SELECT project_id FROM anchored WHERE sha=? AND pg=?", (sha, pg))}
        for panel in page["panels"]:
            if len(panel["subjects"])!=1 or panel["subjects"][0] not in anchors:
                continue
            headers = [c["label"] for c in panel["columns"]]
            family = digest(as_json(["".join(s.casefold().split()) for s in headers]))
            for col in panel["columns"]:
                label = col["label"]
                if label not in expected:
                    continue
                key = digest(as_json([panel["panel"],col["cells"],col["col"]]))
                vector = features(dict(header=label, geometry={}, adjacent_rows=[], literal="", caption=""))
                yield dict(pid=panel["subjects"][0],sha=sha,family=family,id=key,
                           x=vector,heading=label,label=expected[label])


def enhanced(row):
    """Keep element suffixes and units lost to word-only features. No label or document ID."""
    text = " ".join(re.findall(r"[a-z]+[0-9a-z]*|%",row["heading"].casefold()))
    vector = dict(row["x"])
    for token in text.split():
        vector["term:"+token] = 1.0
        if re.search(r"[a-z]\d|\do",token):
            vector["chemical_formula"] = 1.0
    for length in (2,3,4):
        for n in range(len(text)-length+1):
            vector["substring:"+text[n:n+length]] = 0.25
    return vector


def dimensions(row):
    """Joint semantic features. A ratio by itself says nothing about the chemical species."""
    vector = enhanced(row)
    text = row["heading"].casefold()
    mass = re.search(r"\b(?:kt|mt|t|tonnes?)\b",text)
    dimension = "ratio" if "%" in text or "ppm" in text else "mass" if mass else "absent"
    oxide = "chemical_formula" in vector or "reo" in text
    species = "total" if re.search(r"\btreo\b",text) else "other" if oxide else "none"
    vector["dimension:"+dimension] = 1
    vector["species:"+species] = 1
    vector[dimension+"/"+species] = 1
    return vector


def fit_grouped(samples, registry, *, vector=lambda r:r["x"]):
    """Existing CPU classifier, issuer/project/SHA/layout folds, with duplicate features purged."""
    from au_ree_v3.evidence_learning import grouped_folds
    from au_ree_v3.table_role_model import fit_coefficients, class_scores

    issuers = {r["pid"]: ["issuer:" + registry[r["pid"]].developer.casefold().strip()] for r in samples}
    folds = grouped_folds(samples,issuers)
    runs = []
    for k in sorted(set(folds.values())):
        held = [r for r in samples if folds[r["sha"]]==k]
        seen = {digest(as_json(r["x"])) for r in held}
        train = [r for r in samples if folds[r["sha"]]!=k and digest(as_json(r["x"])) not in seen]
        model = fit_coefficients([(vector(r),r["label"]) for r in train])
        predictions = {}
        if model:
            for r in held:
                scores = class_scores(model,vector(r))
                predictions[r["id"]] = model["classes"][scores.index(max(scores))]
        runs.append(dict(fold=k,train=len(train),held=len(held),tested=len(predictions),
                         weights=digest(as_json(model)) if model else None,
                         correct=sum(predictions.get(r["id"])==r["label"] for r in held),
                         predictions=predictions))
    return dict(samples=len(samples),folds=folds,runs=runs)


def assess(report, fixture, receipts):
    """A separate, offline consumer. Neither labels nor model predictions feed evidence selection."""
    import sqlite3
    from contextlib import closing
    from au_ree_v3.registry import load_registry
    from research.census_recovery.statement_review import index_candidates

    task = fixture["labels"]
    if not set(task.values()) <= set(questions(report["layouts"]).values()):
        raise ValueError("labels not from panel inventory")
    replies = {m: replay(task,m,receipts,fixture["receipts"][m]) for m in MODELS}
    scores = evaluate(task,fixture["expected"],replies)
    registry = load_registry("config/research_profiles/project_registry_2026-11-28.json")
    with closing(sqlite3.connect(":memory:")) as db:
        index_candidates(db,report["evidence"])
        samples = list(column_samples(db,report["layouts"],fixture["expected"]))
    projects = {p.project_id:p for p in registry.projects}
    grouped = fit_grouped(samples,projects)
    augmented = fit_grouped(samples,projects,vector=enhanced)
    joint = fit_grouped(samples,projects,vector=dimensions)
    if not grouped["folds"] == augmented["folds"] == joint["folds"]:
        raise ValueError("fold drift")
    expected = {r["id"]:r["label"] for r in samples}
    if len(expected)!=len(samples):
        raise ValueError("duplicated physical column")
    return dict(scores=scores,replies=replies,grouped=grouped,augmented=augmented,
                joint=joint,truth=expected,projection_allowed=False)


def pair_overlap(record, cells):
    """Compare printed magnitudes only. Equality never establishes the same estimate or scope."""
    from decimal import Decimal
    from au_ree_v3.normalization import exact_unit_exponent

    if record["classification"] != ["inferred"]:
        return "no matching standalone class"
    mass = cells["inf_ore_mt"]["entries"]
    grade = cells["inf_treo_grade"]["entries"]
    if len(mass)!=1 or len(grade)!=1:
        return "no unique class pair"
    a, b = mass[0], grade[0]
    if (not a["statement_id"] or a["statement_id"] != b["statement_id"]
            or a["material"] != b["material"] or b["basis"] != "TREO"
            or a["category"] != b["category"] or a["category"] != "INFERRED_ONLY"):
        return "no common class statement"
    pair = record["pair"]
    if pair["unit"].lower() not in {"mt","million tonne","million tonnes"}:
        return "unresolved unit"
    for field, source, item in (("ore","Mt",a),("grade",pair["basis"].lower(),b)):
        token = Decimal(pair[field].replace(",",""))
        normalized = token.scaleb(exact_unit_exponent(source,item["unit"]))
        if normalized != Decimal(item["value"].replace(",","")):
            return "different quantities"
    return "equal quantities"


def audit(report, board, previous, fixture, store):
    """Recheck the unchanged control experiment before measuring the extra readings."""
    original = {row["packet"]:digest(as_json(row)) for row in previous["trial"]["pages"]}
    pages = report["layouts"]
    if (len(pages)!=len(original) or {p["packet"]:p["prior_sha256"] for p in pages}!=original
            or previous["trial"]["bundle"]!=report["bundle"]):
        raise ValueError("original readings or layout snapshots differ")
    projects = {p["project_id"]:p["cells"] for p in board["projects"]}
    overlaps = {r["id"]:pair_overlap(r,projects[r["target"]]) for r in report["evidence"] if "same_edition" in r}
    return dict(**assess(report,fixture,store),comparison=overlaps)


def main():
    """Replay predictions from private receipts only. No credentials, writes or HTTP calls."""
    import argparse
    import gzip
    from pathlib import Path
    from au_ree_v3.sources import ContentStore
    from research.census_recovery.layout_review import inputs

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("receipt","workspace","readings","responses","prior"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    frozen = json.loads(gzip.decompress(args.receipt.read_bytes()))
    packet = args.readings.read_bytes()
    previous = args.prior.read_bytes()
    if digest(packet)!=frozen["readings_sha256"] or digest(previous)!=frozen["prior_sha256"]:
        raise ValueError("unbound review inputs")
    report = json.loads(gzip.decompress(packet))
    state = json.loads((args.workspace/"current.json").read_bytes())
    if any(report[k]!=state[k] for k in ("candidate","inputs")):
        raise ValueError("different research candidate")
    _, board, _, _ = inputs(args.workspace)
    score = audit(report,board,json.loads(gzip.decompress(previous)),frozen["fixture"],ContentStore(args.responses))
    if digest(as_json(score))!=frozen["assessment_sha256"]:
        raise ValueError("assessment differs")
    print(json.dumps(score["scores"]))


if __name__ == "__main__":
    main()
