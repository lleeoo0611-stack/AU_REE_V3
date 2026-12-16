"""Immutable SQL feature sets and held-out shadow predictions for evidence review."""
from collections import Counter, defaultdict
from hashlib import sha256
from importlib.metadata import version
import json
from math import exp, fsum
from pathlib import Path
import re

from .documents import DocumentError, pdf_pages
from .evidence_learning import grouped_folds
from .research_graph import insert, key
from .resource_table_binding import (
    candidate_header_role, candidate_header_unit, candidate_numeric_spans, layout_line_spans,
)
from .sources import ContentStore
from .table_role_model import (
    FEATURE_VERSION, MODEL_VERSION, TRAINING_DEPENDENCIES, class_scores, features, fit_coefficients,
)

COVER = "cover-whitespace-first-500-v1"
POLICY = "observation-features-v3"
SCHEMA = (
    """CREATE TABLE report_family(
        sha256 TEXT NOT NULL REFERENCES document_version, version TEXT NOT NULL,
        family TEXT NOT NULL, PRIMARY KEY(sha256, version))""",
    """CREATE TABLE feature_set(
        id TEXT PRIMARY KEY NOT NULL, version TEXT NOT NULL, policy TEXT NOT NULL, grouping_rule TEXT NOT NULL)""",
    """CREATE TABLE feature_row(
        set_id TEXT NOT NULL REFERENCES feature_set, fact_id TEXT NOT NULL REFERENCES fact,
        sha256 TEXT NOT NULL REFERENCES document_version, family TEXT, issuers TEXT NOT NULL CHECK(json_valid(issuers)),
        fold INTEGER CHECK(fold BETWEEN 0 AND 4), split TEXT NOT NULL CHECK(split IN ('train','holdout','quarantine')),
        reason TEXT, vector TEXT NOT NULL CHECK(json_valid(vector)), PRIMARY KEY(set_id,fact_id),
        CHECK((split='quarantine' AND fold IS NULL AND reason IS NOT NULL) OR
              (split!='quarantine' AND fold IS NOT NULL AND family IS NOT NULL AND json_array_length(issuers)>0)))""",
    "CREATE INDEX features_by_split ON feature_row(set_id,split)",
    """CREATE TABLE feature_model(
        id TEXT PRIMARY KEY NOT NULL, set_id TEXT NOT NULL REFERENCES feature_set, version TEXT NOT NULL,
        coefficients TEXT NOT NULL CHECK(json_valid(coefficients)),
        libraries TEXT NOT NULL CHECK(json_valid(libraries)), UNIQUE(id,set_id))""",
    """CREATE TABLE shadow_prediction(
        model_id TEXT NOT NULL, set_id TEXT NOT NULL, fact_id TEXT NOT NULL, label TEXT NOT NULL,
        PRIMARY KEY(model_id,fact_id), FOREIGN KEY(model_id,set_id) REFERENCES feature_model(id,set_id),
        FOREIGN KEY(set_id,fact_id) REFERENCES feature_row(set_id,fact_id))""",
)

_ELIGIBLE = """SELECT f.id, f.project_id, f.sha256, f.quote, f.value, f.metadata, f.status, f.integrity, f.origin, d.document_id, f.statement_id
    FROM observation_evidence f JOIN document_version d ON d.sha256=f.sha256
    WHERE d.media_type='application/pdf' AND f.page IS NOT NULL AND length(trim(f.quote))>0"""


def record_cover(db, sha, text):
    """Use the same family definition as the historical grouped-fold harness."""
    cover = " ".join(text.lower().split())[:500]
    if not cover:
        return False
    return insert(db, "report_family", sha256=sha, version=COVER, family=sha256(cover.encode()).hexdigest())


def register_families(db, cas):
    """One-time cover index for archived editions. No external I/O during feature builds."""
    originals = ContentStore(Path(cas))
    rows = db.execute(f"""SELECT DISTINCT sha256 FROM ({_ELIGIBLE})
        WHERE integrity='EXACT_SHA' AND sha256 NOT IN (SELECT sha256 FROM report_family WHERE version=?)
        ORDER BY sha256""", (COVER,))
    counts = Counter()
    for sha, in rows:
        try:
            pages = pdf_pages(originals.read(sha), 1)
        except (DocumentError, FileNotFoundError):
            counts["unavailable"] += 1
        else:
            counts["indexed" if record_cover(db, sha, pages[0]) else "blank"] += 1
    return dict(counts)


def issuer_keys(db, *, all_declared=False):
    keys = defaultdict(set)
    sql = """SELECT project_id,quantity,value FROM observation_evidence
        WHERE quantity IN ('developer','listing') AND subject_id=project_id
          AND integrity='EXACT_SHA' AND status IN ('formal','verified','candidate')"""
    if all_declared:
        sql = "SELECT project_id,quantity,value FROM fact WHERE quantity IN ('developer','listing') AND value IS NOT NULL"
    for pid, kind, value in db.execute(sql):
        if kind == "listing":
            match = re.fullmatch(r"(?:(ASX|LSE|TSX|AIM)\s*:\s*)?([A-Z][A-Z0-9]{1,5})", value.strip())
            if match and match[2] not in {"NA", "NONE", "NIL", "NULL", "FALSE", "TRUE", "YES", "NO", "OTHER"}:
                keys[pid].add((match[1] or "ASX") + ":" + match[2])
        else:
            name = re.sub(r"\b(?:limited|ltd|plc|pty)\b|\W", "", value.casefold())
            if name not in {"", "na", "none", "unknown", "unbound", "unresolved"}:
                keys[pid].add("issuer:" + name)
    return keys


def _holdout(grouped, folds, labeled):
    """Choose a whole fold by available direct support, before fitting or scoring."""
    if len(set(folds.values())) < 2:
        return None
    support = Counter(folds[r["sha"]] for r in grouped if r["id"] in labeled)
    if len(support) < 2:
        # A lone direct group cannot supply an independent evaluation.
        return min(set(folds.values()) - set(support))
    total = sum(support.values())
    return min(support, key=lambda fold: (abs(5 * support[fold] - total), fold))


def _vector(meta, quote, literal):
    binding = json.loads(meta).get("binding")
    tiers = binding.get("header_tier_anchors", []) if isinstance(binding, dict) else []
    header = " ".join(s["text"] for s in tiers)
    return features(dict(geometry={}, adjacent_rows=[], header=header, caption=quote, literal=literal))


def pinned_folds(records, aliases, reference):
    """Keep original holdouts across expansion, isolate newly discovered bridges."""
    if not reference:
        return {}
    groups = grouped_folds(records, aliases, components=True)
    assignments = defaultdict(set)
    for row in records:
        if row["id"] in reference:
            assignments[groups[row["sha"]]].add(reference[row["id"]])
    overrides = {}
    for sha, component in groups.items():
        members = assignments[component]
        if len({split for _,split in members}) > 1:
            overrides[sha] = None, "quarantine"
        elif members:
            overrides[sha] = min(members)
    return overrides


def _rows(db):
    issuers = issuer_keys(db)
    family = dict(db.execute("SELECT sha256,family FROM report_family WHERE version=?", (COVER,)))
    labeled = {row[0] for row in db.execute(
        "SELECT id FROM fact WHERE status='formal' AND origin='FORMAL_SELECTION'")}
    routed = {row[0] for row in db.execute("SELECT fact_id FROM read_fact WHERE scope_match=0")}
    rows, grouped = [], []
    aliases = defaultdict(set)
    for pid, keys in issuers.items():
        aliases[pid].update(keys)
    linked = defaultdict(set)
    # A retrieval hint is not a document edition or a shared statement.
    for report, original in db.execute("""SELECT report,original FROM edition_relation
            WHERE relation='restatement' AND original IS NOT NULL"""):
        linked[report].add("restatement:" + original)
        linked[original].add("restatement:" + original)
    for fid, pid, sha, quote, literal, meta, status, integrity, origin, doc, statement in db.execute(_ELIGIBLE + " ORDER BY f.id"):
        if statement:
            aliases[pid].add("statement:" + statement)
        aliases[pid].update(linked[sha])
        if doc:
            aliases[pid].add("edition:" + doc)
        reason = next((why for test, why in [
            (integrity != "EXACT_SHA", "unverified source bytes"),
            (status not in {"formal", "candidate", "verified"}, "not a source observation"),
            (origin in {"FORMAL_DERIVED", "DISPLAY_DERIVATION"}, "derived target"),
            (fid in routed, "unresolved source subject"),
            (not issuers[pid], "issuer unknown"),
            (not family.get(sha), "cover unknown"),
        ] if test), None)
        if not reason:
            grouped.append(dict(pid=pid, sha=sha, family=family[sha], id=fid))
        rows.append(dict(fact_id=fid, sha256=sha, family=family.get(sha), issuers=sorted(issuers[pid]),
                         vector=_vector(meta, quote, literal), reason=reason))
    folds = grouped_folds(grouped, aliases)
    holdout = _holdout(grouped, folds, labeled)
    pins = {i:(f,s) for i,f,s in db.execute("SELECT fact_id,fold,split FROM reference_split")}
    overrides = pinned_folds(grouped, aliases, pins)
    for row in rows:
        if not row["reason"] and row["sha256"] in overrides:
            row["fold"], row["split"] = overrides[row["sha256"]]
            if row["split"] == "quarantine":
                row["reason"] = "new evidence connects both reference partitions"
            continue
        fold = None if row["reason"] else folds[row["sha256"]]
        row.update(fold=fold, split="quarantine" if fold is None else "holdout" if fold == holdout else "train")
    return rows


def overlap(db, set_id):
    """Audit disjointness from persisted memberships, including transitive aliases."""
    sql = """WITH members AS (
        SELECT r.*, f.project_id,d.document_id, f.statement_id FROM feature_row r JOIN fact f ON f.id=r.fact_id
        JOIN document_version d USING(sha256) WHERE set_id=? AND r.split!='quarantine'
    ), keys AS (
        SELECT split,'source' AS kind,sha256 AS token FROM members
        UNION SELECT split,'project',project_id FROM members
        UNION SELECT split,'cover',family FROM members
        UNION SELECT split,'edition',document_id FROM members WHERE length(document_id)>0
        UNION SELECT split,'statement',statement_id FROM members WHERE length(statement_id)>0
        UNION SELECT split,'restatement',e.original FROM members m JOIN edition_relation e
          ON m.sha256 IN (e.original,e.report) WHERE e.relation='restatement' AND e.original IS NOT NULL
        UNION SELECT split,'issuer',i.value FROM members,json_each(issuers) i
    ) SELECT kind,token FROM keys GROUP BY kind,token HAVING count(DISTINCT split)>1"""
    return db.execute(sql, (set_id,)).fetchall()


def rebuild_features(db):
    """Snapshot deterministic features computed only from SQLite, never from labels or predictions."""
    rows = _rows(db)
    set_id = key(POLICY, FEATURE_VERSION, COVER, rows)
    insert(db, "feature_set", id=set_id, version=FEATURE_VERSION, policy=POLICY, grouping_rule=COVER)
    for row in rows:
        insert(db, "feature_row", set_id=set_id, **row)
    if overlap(db, set_id):
        raise ValueError("overlapping train and holdout membership")
    counts = Counter(row["split"] for row in rows)
    return {"set_id": set_id, "rows": len(rows), "overlaps": 0, **{k: counts[k] for k in ("train", "holdout", "quarantine")}}


def fit_shadow(db, set_id):
    """Optional training. Only formal direct facts supply labels. No promotion path."""
    if overlap(db, set_id):
        raise ValueError("overlapping train and holdout membership")
    query = """SELECT r.fact_id, r.vector, r.split, f.quantity, f.status, f.origin FROM feature_row r
        JOIN fact f ON f.id=r.fact_id WHERE r.set_id=? AND r.split!='quarantine' ORDER BY r.fact_id"""
    training, held, actual = [], [], {}
    for fid, vector, split, label, status, origin in db.execute(query, (set_id,)):
        if split == "holdout":
            held.append((fid, json.loads(vector)))
            if status == "formal" and origin == "FORMAL_SELECTION":
                actual[fid] = label
        elif status == "formal" and origin == "FORMAL_SELECTION":
            training.append((json.loads(vector), label))
    if not held or len({label for _, label in training}) < 2:
        raise ValueError("insufficient direct training labels or independent documents")
    coefficients = fit_coefficients(training)
    libraries = {name: version(name) for name in TRAINING_DEPENDENCIES}
    model_id = key(set_id, MODEL_VERSION, coefficients, libraries)
    insert(db, "feature_model", id=model_id, set_id=set_id, version=MODEL_VERSION,
           coefficients=coefficients, libraries=libraries)
    correct = 0
    for fid, vector in held:
        scores = class_scores(coefficients, vector)
        label = coefficients["classes"][max(range(len(scores)), key=scores.__getitem__)]
        correct += int(actual.get(fid) == label)
        insert(db, "shadow_prediction", model_id=model_id, set_id=set_id, fact_id=fid, label=label)
    return dict(model_id=model_id, labels=len(training), predictions=len(held),
                direct_support=len(actual), direct_correct=correct)


REVIEW_VERSION = "raw-anchor-role-review-v2"


def _anchor_features(quote, literal):
    """Read text and position only. Never encode assigned units, parsed headings or source identities."""
    token = re.compile(r"(?<![\d.])" + re.escape(literal) + r"(?!\d|\.\d)")
    hits = list(token.finditer(quote))
    x = features(dict(geometry={}, adjacent_rows=[], header="", caption=quote, literal=literal))
    if len(hits) != 1:
        return x, {}
    start, end = hits[0].span()
    left, right = quote[:start], quote[end:].lstrip()
    column = len(re.findall(r"(?<!\w)\d[\d,.]*", left))
    x["fraction"] = start/max(len(quote), 1)
    x["column:" + str(min(8, column))] = 1.0
    cue = re.match(r"(%|ppm\b|million tonnes\b|tonnes\b|[kMB]?t\b)", right)
    hints = {}
    if cue:
        raw = cue[0]
        x["inline:" + raw] = 1.0
        hints["unit"] = "t" if raw == "tonnes" else raw
        if re.search("contained", left[-25:] + " " + right[:40], re.I):
            hints["role"] = "contained"
        elif raw in {"ppm", "%"} and re.search(r"\bTREO\b", left[-16:] + " " + right[:25], re.I):
            hints["role"] = "grade"
        elif raw in {"Mt", "Bt", "million tonnes"}:
            hints["role"] = "ore"
    if re.search(r"\b(?:all )?inferred\b", quote, re.I) and not re.search("indicated|measured", quote, re.I):
        hints["classification"] = "INFERRED_ONLY"
    if re.search(r"\bwhole ore\b", quote, re.I):
        hints["material"] = "WHOLE_ORE"
    return x, hints


def _role(quantity):
    if quantity.endswith("_ppm"):
        return "component"
    return {"ore_mt": "ore", "grade": "grade", "contained_treo_kt": "contained"}.get(quantity)


def _aligned_heading(lines, quote, literal, page):
    """Only accept unique physical rows. No target label or curated locator text is read."""
    indices = [i for i, text in enumerate(lines) if text.strip() == quote.strip()]
    if len(indices) != 1:
        return ""
    i = indices[0]
    matches = [span for span in candidate_numeric_spans(lines[i], page, i+1) if span.text == literal]
    if len(matches) != 1:
        return ""
    cell = matches[0]
    words = []
    for j in range(i-1, max(-1, i-16), -1):
        if re.match(r"^\s*(table|figure)\b", lines[j], re.I):
            break
        if len(candidate_numeric_spans(lines[j], page, j+1)) > 1:
            continue
        aligned = [c.text for c in layout_line_spans(lines[j], page, j+1)
                   if c.end_column >= cell.start_column-1 and c.start_column <= cell.end_column+1]
        if len(aligned) == 1 and len(aligned[0]) < 48:
            words.append(aligned[0])
    return " ".join(reversed(words))


def _add_headers(samples, cas):
    groups = defaultdict(list)
    for row in samples:
        groups[row["sha"]].append(row)
    counts = Counter(documents=len(groups), matched=0)
    store = ContentStore(Path(cas))
    for digest, cases in sorted(groups.items()):
        try:
            pages = pdf_pages(store.read(digest), max(r["page"] for r in cases))
        except (DocumentError, FileNotFoundError):
            counts["unavailable"] += 1
            continue
        for row in cases:
            page = row["page"]
            header = _aligned_heading(pages[page-1].splitlines(), row["quote"], row["literal"], page)
            if not header:
                continue
            counts["matched"] += 1
            vector = features(dict(geometry={}, adjacent_rows=[], header=header, caption="", literal=""))
            row["vector"].update({k:v for k,v in vector.items() if k.startswith("heading:")})
            unit = candidate_header_unit(header)
            role = candidate_header_role(header, unit) if unit else None
            if unit:
                row["hints"].setdefault("unit", unit)
            if role:
                row["hints"].setdefault("role", _role(role[0]))
    return dict(counts)


def _review_samples(db, set_id):
    """Use only exact, independently replayed raw source labels. Never use a display field as an answer."""
    sql = """SELECT r.fact_id,r.split,r.sha256,f.project_id,f.quote,f.value,
        f.quantity,f.unit,f.category,f.material,f.page
        FROM feature_row r JOIN observation_evidence f ON f.id=r.fact_id
        JOIN decision_binding b USING(fact_id)
        WHERE r.set_id=? AND r.split!='quarantine' AND b.replay_status='PASS'
        AND f.origin='archived-raw' AND f.integrity='EXACT_SHA' AND f.status='verified'
        ORDER BY r.fact_id"""
    for fid, split, sha, pid, quote, literal, quantity, unit, classification, material, page in db.execute(sql, (set_id,)):
        vector, hints = _anchor_features(quote, literal)
        role = _role(quantity)
        yield dict(id=fid, split=split, sha=sha, pid=pid, page=page, quote=quote, literal=literal, vector=vector, hints=hints,
                   truth=dict(role=role, unit=unit, classification=classification, material=material))


def review_metrics(pairs):
    """Micro classification rates, counting abstentions as misses and never as false positives."""
    n = len(pairs)
    labels = sorted({x for pair in pairs for x in pair if x is not None})
    support = Counter(y for y, _ in pairs)
    tp = sum(y == p for y, p in pairs)
    called = sum(p is not None for _, p in pairs)
    fp = called - tp
    def rate(a, b):
        return round(a/b, 6) if b else None
    per_class = {}
    for label in labels:
        actual = support[label]
        predicted = sum(p==label for y,p in pairs)
        hit = sum(y==p==label for y,p in pairs)
        per_class[label] = dict(support=actual,precision=rate(hit,predicted),recall=rate(hit,actual),
                                f1=rate(2*hit,predicted+actual),false_accept=predicted-hit)
    return dict(per_class=per_class,support=n, correct=tp, false_positive=fp, abstain=n-called, classes=dict(support),
                precision=rate(tp, called), recall=rate(tp, n), f1=rate(2*tp, n+called),
                coverage=rate(called, n), abstention_rate=rate(n-called, n),
                false_positive_rate=rate(fp, n * (len(labels)-1)))


def _predict(coefs, sample):
    scores = class_scores(coefs,sample["vector"])
    best = max(scores)
    return coefs["classes"][scores.index(best)], 1/fsum(exp(s-best) for s in scores)


def _validate_threshold(db,set_id,rows,task):
    """Cross-fit exclusively inside training folds. Reject unsupported thresholds."""
    folds = dict(db.execute("SELECT fact_id,fold FROM feature_row WHERE set_id=? AND split='train'",(set_id,)))
    training = [r for r in rows if r["split"]=="train"]
    guesses = []
    for fold in sorted({folds[r["id"]] for r in training}):
        subset = [(r["vector"],r["truth"][task]) for r in training if folds[r["id"]]!=fold]
        if len({y for _,y in subset})<2:
            continue
        coefs = fit_coefficients(subset)
        for row in training:
            if folds[row["id"]]==fold:
                guess,score = _predict(coefs,row)
                guesses.append((guess==row["truth"][task],score))
    for threshold in (.25,.4,.6,.8,.9):
        held = [ok for ok,p in guesses if p>=threshold]
        if len(held)>=5 and sum(held)/len(held)>=.9:
            return threshold,len(guesses)
    return None,len(guesses)


def _compare(db, set_id, samples, task):
    rows = [r for r in samples if r["truth"][task]]
    train = [(r["vector"], r["truth"][task]) for r in rows if r["split"]=="train"]
    test = [r for r in rows if r["split"]=="holdout"]
    record = dict(train=len(train), holdout=len(test), classes=dict(Counter(y for _, y in train)),
                  holdout_projects=len({r["pid"] for r in test}),
                  holdout_documents=len({r["sha"] for r in test}))
    if not test or len(record["classes"]) < 2:
        return dict(record, status="BLOCKED", reason="need independent examples and two training classes")
    coefs = fit_coefficients(train)
    libraries = {k:version(k) for k in TRAINING_DEPENDENCIES}
    policy = REVIEW_VERSION + "/" + task
    coefs["anchors"] = {r["id"]:{"hints":r["hints"], "vector":r["vector"]} for r in rows}
    model = key(set_id, policy, coefs, libraries, rows)
    insert(db, "feature_model", id=model, set_id=set_id, version=policy, coefficients=coefs, libraries=libraries)
    threshold, validation_n = _validate_threshold(db,set_id,rows,task)
    outputs = defaultdict(list)
    calibration = []
    for sample in test:
        rule = sample["hints"].get(task)
        guess,probability = _predict(coefs,sample)
        calibration.append((probability-int(guess==sample["truth"][task]))**2)
        confident = threshold is not None and probability>=threshold
        choices = dict(rules=rule,logistic=guess,hybrid=rule or (guess if probability>=.60 else None),
                       rule_first=rule or guess,model_first=guess if confident else rule,
                       low_confidence=guess if not rule and confident else rule,
                       corroborated=guess if confident and rule==guess else None,
                       conflict_abstain=None if rule and rule!=guess else guess)
        for method,label in choices.items():
            outputs[method].append((sample["truth"][task], label))
        insert(db, "shadow_prediction", model_id=model, set_id=set_id, fact_id=sample["id"],
               label=guess)
    methods = {k:review_metrics(v) for k,v in outputs.items()}
    gain = {k:v["correct"]-methods["rules"]["correct"] for k,v in methods.items()}
    return dict(record, status="PASS", model_id=model, metrics=methods, correct_delta_vs_rule=gain,
                prediction_digest=key(outputs),training_threshold=threshold,validation_n=validation_n,
                confidence_brier=round(fsum(calibration)/len(test),6))


def evaluate(db, set_id=None, *, cas=None):
    """Compare independent raw anchor roles at a fixed membership. PASS means executed only."""
    if set_id is None:
        set_id = rebuild_features(db)["set_id"]
    if overlap(db, set_id):
        raise ValueError("overlapping train and holdout membership")
    samples = list(_review_samples(db, set_id))
    headings = _add_headers(samples, cas) if cas else None
    blocked = {
        "document_type": "no independently labelled contrasting document types",
        "table_type": "no independent table-level labels attached to reviewed anchors",
        "deposit": "deposit descriptions lack independently replayed source labels",
        "entity": "no validated hard negative pairs",
        "edition": "retrieval links are not labeled statement equivalence",
        "conflict": "no resolved competing value outcomes",
        "retrieval": "no randomized source success observations",
        "formula_ranking": "no audited candidate rankings beyond selected inputs",
    }
    return dict(version=REVIEW_VERSION, headings=headings, feature_set=set_id, overlaps=0, trusted=len(samples),
                eligible_labels="replayed raw anchors", models="shadow only", official_gain=0,
                support_limits=blocked, sample_digest=key(samples),
                tasks={t:_compare(db, set_id, samples, t) for t in ("role","unit","classification","material")})


def blocked_review(db, set_id, cas):
    """Cross-fit on the training side only. Explicitly exclude every overlapping party and family."""
    cases=[r for r in _review_samples(db,set_id) if r["split"]=="train"]
    headers=_add_headers(cases,cas)
    meta={k:(n,group,set(json.loads(companies))) for k,n,group,companies in db.execute(
        "SELECT fact_id,fold,family,issuers FROM feature_row WHERE set_id=? AND split='train'",(set_id,))}
    predictions=defaultdict(list)
    excluded=Counter()
    splits=[]
    for fold in sorted({meta[r["id"]][0] for r in cases}):
        test=[r for r in cases if meta[r["id"]][0]==fold]
        pids={r["pid"] for r in test}
        shas={r["sha"] for r in test}
        groups={meta[r["id"]][1] for r in test}
        companies=set().union(*(meta[r["id"]][2] for r in test))
        train=[r for r in cases if r["pid"] not in pids and r["sha"] not in shas and
               meta[r["id"]][1] not in groups and not meta[r["id"]][2]&companies]
        splits.append(dict(fold=fold,train=len(train),test=len(test),projects=sorted(pids),documents=sorted(shas)))
        for task in ("role","unit","classification","material"):
            labels=[(r["vector"],r["truth"][task]) for r in train if r["truth"][task]]
            if len({y for _,y in labels})<2:
                excluded[task]+=len(test)
                continue
            model=fit_coefficients(labels)
            for row in test:
                if truth:=row["truth"][task]:
                    pred,_=_predict(model,row)
                    hint=row["hints"].get(task)
                    for method,label in (("rules",hint),("logistic",pred),("fill",hint or pred)):
                        predictions[task+"/"+method].append((truth,label))
    return dict(split="grouped training cross-validation, not a fresh external test",headers=headers,folds=splits,
                omitted_for_class_support=dict(excluded),projects=len({r["pid"] for r in cases}),n=len(cases),
                metrics={k:review_metrics(p) for k,p in predictions.items()},digest=key(predictions))
