"""Read-only, purpose-specific evidence and decision diagnostics. Never grants eligibility."""
from collections import Counter,defaultdict
from itertools import combinations
import json
from statistics import correlation
from .fresh_decision import POLICY_V4,load_policy
from .geography import INFRASTRUCTURE_LAYERS
from .research_coverage import traceable

ROLES = {
    "D1":{"development_stage","latest_study"},
    "R1":{"ore_mass","treo_grade","contained_treo"},
    "S1":{"magnet_reo","magnet_share","magnet_grade","ndpr","dytb","ndpr_grade","dytb_grade",
          "oxide_mass","oxide_grade","oxide_composition","oxide_share"},
    "T1":{"hm_grade","mineral_fraction","product","disclosure_details","recovery","technical_disclosure"},
    "C1":{"financing","financing_ord"},
    **{c:{"coordinates","infrastructure_distance"} for c in INFRASTRUCTURE_LAYERS}}
TARGET = {"D1":{"development_stage"},"S1":{"magnet_share"},"R1":{"contained_treo"}}
TARGET.update({c:{"infrastructure_distance"} for c in INFRASTRUCTURE_LAYERS})


def records(db,sql,*params):
    cursor = db.execute(sql,params)
    names = [c[0] for c in cursor.description]
    for row in cursor:
        yield dict(zip(names,row,strict=True))


def _disposition(r):
    if r["selected"] or r["status"]=="formal":
        return "A","admitted in selected version" if r["selected"] else "retained formal science"
    if r["status"]=="conflict" or r["validation"]=="SCIENTIFIC_CONFLICT":
        return "G","incompatible alternatives"
    if r["origin"]=="archived-raw" and r["selection_rule"]:
        return ("F","missing publisher evidence") if r["replay_status"]!="PASS" else ("K","frozen selection only")
    if not r["complete"]:
        return "E",r["reason"]
    if r["origin"]=="DISPLAY_DERIVATION":
        return "K","display copy requires original inputs"
    if r["status"]=="experimental":
        return "H","replayed experiment has no approved selection rule"
    if not r["codes"]:
        return "J","auxiliary fact outside approved comparison quantities"
    if not r["trace"]:
        return "F","source edition, locator or upstream chain not verified"
    if r["validation"]=="EVIDENCE_INSUFFICIENT":
        return "F","raw evidence check failed"
    if r["kind"]=="coordinates":
        return "H","point alone cannot establish qualified distance"
    if r["kind"] in ("development_stage","latest_study"):
        return "J","stage description requires separate dated issuer event"
    if r["kind"] in ("ore_mass","treo_grade","contained_treo","oxide_grade","oxide_mass"):
        if not r["statement_id"] or not r["category"]:
            return "E","missing statement or resource classification"
        if not r["validation"]:
            return "C","needs source-bound resource selection contract and bundle"
        return "H","no selection for this scope and research purpose"
    return "J","evidence lead only, no direct criterion mapping"


def statement_evidence(db):
    evidence=defaultdict(list)
    for fid,aid,meta,h,p,where,quote in db.execute("""SELECT g.subject_id,a.id,g.metadata,a.sha256,a.page,a.locator,a.quote
        FROM graph_edge g JOIN evidence_anchor a ON g.anchor_id=a.id JOIN fact f ON f.id=g.subject_id
        JOIN evidence_anchor direct ON direct.id=f.anchor_id
        WHERE rule='same-edition local statement' AND g.status='candidate' AND g.eligible=0
        AND a.sha256=direct.sha256 AND a.page=direct.page AND g.object_id=a.sha256
        AND g.metadata->>'$.statement'=f.statement_id AND g.metadata->>'$.scope'=f.scope
        AND g.metadata->>'$.category'=f.category ORDER BY g.id"""):
        evidence[fid].append(dict(anchor=aid,sha256=h,page=p,locator=where,quote=quote,**json.loads(meta)))
    return evidence


def ledger(db,source,*,augment=True):
    local=statement_evidence(db) if augment else {}
    proven = traceable(db)
    accepted = {i for i, in db.execute("""SELECT r.observation_id FROM accepted_values a
                JOIN validations v USING(validation_id) JOIN candidates c USING(candidate_id)
                JOIN raw_observations r USING(raw_record_id) WHERE a.release_id=?""",(source,))}
    used = defaultdict(list)
    for fid,c in db.execute("SELECT fact_id,code FROM decision_lineage ORDER BY 1,2"):
        used[fid].append(c)
    statuses = defaultdict(set)
    for sha,p,state in db.execute("SELECT sha256,project_id,temporal_status FROM document_provenance"):
        statuses[sha,p].add(state)
    outcomes = defaultdict(set)
    for oid,outcome in db.execute("""SELECT r.observation_id,v.payload->>'$.outcome' FROM raw_observations r
             JOIN candidates c USING(raw_record_id) JOIN validations v USING(candidate_id)"""):
        outcomes[oid].add(outcome)
    sql = """SELECT f.id,f.project_id,f.status,f.origin,f.quantity,f.value AS literal,f.unit AS original_unit,
        f.statement_id,f.category,f.scope,f.material,f.cutoff,f.effective_date,f.anchor_id,a.sha256,a.page,a.locator,
        s.kind,s.value,s.unit,s.complete,s.reason,b.selection_rule,b.replay_status
        FROM fact f JOIN fact_semantic s ON s.fact_id=f.id LEFT JOIN evidence_anchor a ON a.id=f.anchor_id
        LEFT JOIN decision_binding b ON b.fact_id=f.id ORDER BY f.id"""
    rows = list(records(db,sql))
    bundles = defaultdict(set)
    def context(r):
        return tuple(r[k] for k in ("project_id","sha256","statement_id","category","scope","material","cutoff","effective_date"))
    for row in rows:
        if row["complete"] and row["status"] not in ("conflict","experimental","model"):
            bundles[context(row)].add(row["kind"])
    locators = dict(db.execute("""SELECT e.subject_id,a.locator FROM graph_edge e
                    JOIN evidence_anchor a ON e.anchor_id=a.id WHERE e.rule='exact registry field'"""))
    for row in rows:
        fid = row["id"]
        row["locator"] = row["locator"] or locators.get(fid)
        row.update(trace=fid in proven,selected=fid in accepted,used=used[fid],
                   codes=sorted({code for code,types in ROLES.items() if row["kind"] in types}|set(used[fid])),
                   time=sorted(statuses[row["sha256"],row["project_id"]]),
                   validation=" / ".join(sorted(outcomes[fid])) or None)
        row["disposition"],row["block"] = _disposition(row)
        row["additional"] = []
        roles=set()
        if fid in local:
            row["statement_evidence"]=local[fid]
            roles={k for k,n in Counter(x["role"] for x in local[fid]).items() if n==1}
        if row["disposition"]=="C":
            problems = []
            if row["time"]!=["ELIGIBLE"]:
                problems.append("edition lacks unambiguous eligible project capture")
            if not row["cutoff"] and "cutoff" not in roles:
                problems.append("no bound cutoff")
            if not row["effective_date"] and "effective_date" not in roles:
                problems.append("no bound estimate date or validated upper-bound proof")
            if row["material"]!="WHOLE_ORE":
                problems.append("whole-ore basis or approved conversion required")
            missing = sorted(ROLES["R1"]-bundles[context(row)])
            if missing:
                problems.append("reported R1 bundle lacks "+", ".join(missing))
            if row["kind"].startswith("oxide"):
                problems.append("not in validated same-statement component selection")
            if roles:
                problems.append("statement context recovered, raw bundle requires independent validation")
            row["additional"] = problems
            if problems:
                row["disposition"],row["block"] = "F",problems[0]
        if not row["trace"] and row["disposition"]!="F":
            row["additional"].append("incomplete source path")
        if not row["complete"]:
            row["additional"].append(row["reason"])
        yield row


def _funnel(observations):
    # These are parallel applicable gates, not fractions of the preceding gate.
    def stage(name,check,applies=lambda r:True):
        counts = Counter()
        for r in observations:
            state = check(r) if applies(r) else "outside"
            counts[state]+=1
        return dict(stage=name,total=len(observations),applicable=len(observations)-counts["outside"],
                    **{s:counts[s] for s in ("pass","rejected","unknown","not run","outside")})
    return [
        stage("source lineage",lambda r:"pass" if r["trace"] else "unknown"),
        stage("meaning",lambda r:"pass" if r["complete"] else "unknown"),
        stage("normalization",lambda r:"pass" if r["complete"] and r["value"] is not None else "unknown",
              lambda r:r["original_unit"] or r["unit"]),
        stage("temporal evidence",lambda r:"pass" if r["selected"] or r["time"]==["ELIGIBLE"]
              else "rejected" if "INELIGIBLE" in r["time"] else "unknown",lambda r:r["sha256"]),
        stage("Store validation",lambda r:"pass" if r["validation"]=="VALIDATED" else
              "rejected" if r["validation"] else "not run",lambda r:r["codes"] or r["validation"]),
        stage("release selection",lambda r:"pass" if r["selected"] else "not run",
              lambda r:r["validation"]=="VALIDATED"),
        stage("matrix input",lambda r:"pass" if r["used"] else "outside")]


def _reason(code,cell,leads,checks,issues):
    if cell["state"]=="COMPARABLE":
        return cell["reason"]
    if code=="D1":
        return " / ".join(sorted({x["outcome"] for x in checks})) or (
            "stage label without scoped dated completion" if leads else "no dated issuer event located")
    if code in INFRASTRUCTURE_LAYERS:
        site = " / ".join(sorted(set(issues))) or "no qualified site"
        return site+" · need complete official "+INFRASTRUCTURE_LAYERS[code]+" layer"
    if code=="C1":
        return "exploratory financing policy"
    if code=="T1":
        return ("technical clues only" if leads else "no located disclosure")+" · scoped TD1–TD7 review required"
    if not leads:
        return "no relevant quantity in this study"
    if not any(r["trace"] for r in leads):
        return "missing exact original or upstream evidence"
    if not any(r["complete"] for r in leads):
        return "unresolved material, statement or unit"
    return cell["reason"]


def _matrix(db,observations,events):
    index,sites = defaultdict(list),defaultdict(list)
    for r in observations:
        for code in r["codes"]:
            index[r["project_id"],code].append(r)
    for pid,reason in db.execute("""SELECT f.project_id,v.reason FROM fact_validation v
                  JOIN fact f ON f.id=v.fact_id WHERE purpose='infrastructure origin'"""):
        sites[pid].append(reason)
    for cell in records(db,"SELECT project_id,code,state,value,unit,utility,reason FROM decision_matrix ORDER BY 1,2"):
        pid,code = cell["project_id"],cell["code"]
        leads = index[pid,code]
        formal = cell["state"]=="COMPARABLE"
        candidates = [r for r in leads if r["complete"] and r["trace"] and r["status"]!="conflict"]
        direct = [r for r in candidates if r["kind"] in TARGET.get(code,()) and r["value"] is not None]
        yield dict(**cell,raw=bool(leads or (code=="D1" and events.get(pid))),
                   evidence=any(r["trace"] for r in leads),meaning=any(r["complete"] for r in leads),
                   normalized=bool(direct or formal),computable=bool(formal or (direct and code in ("R1","S1"))),
                   admitted=any(r["selected"] and code in r["used"] for r in leads),comparable=formal,
                   facts=[r["id"] for r in leads],inputs=[r["id"] for r in leads if code in r["used"]],
                   diagnosis=_reason(code,cell,leads,events.get(pid,[]),sites[pid]))


def dependencies(db):
    """Separate shared search needs from a single input sufficient to unblock a formula check."""
    facts = {f:(s,b,c) for f,s,b,c in db.execute("SELECT id,statement_id,scope,category FROM fact")}
    goals,needs = [],{}
    for t in records(db,"""SELECT id,project_id,indicator,state,required,available,evidence,transformation
                            FROM research_task WHERE active=1 ORDER BY id"""):
        pid = t["project_id"]
        for name in ("evidence","required","available"):
            t[name] = json.loads(t[name])
        contexts = sorted({json.dumps(facts[f]) for f in t["evidence"] if f in facts and facts[f][0]})
        missing = sorted(set(t["required"])-set(t["available"]))
        t["missing"] = missing
        goals.append(t)
        for role in missing or [t["indicator"]+" · "+t["state"]]:
            ident = pid,role,tuple(contexts)
            rec = needs.setdefault(ident,dict(project_id=pid,role=role,contexts=contexts,tasks=[],indicators=[],
                                             next_checks=[],formulas=[]))
            rec["tasks"].append(t["id"])
            rec["indicators"].append(t["indicator"])
            if t["transformation"] and t["transformation"] not in rec["formulas"]:
                rec["formulas"].append(t["transformation"])
            if len(missing)==1:
                rec["next_checks"].append(t["indicator"])
    for rec in needs.values():
        # Missing quantities can start a verification, never bypass a selection.
        rec["candidate_criteria"] = sorted({c for i in rec["indicators"] for c in
             {"contained_treo":["R1"],"magnet_share":["S1"],"development_stage":["D1"],
              "infrastructure_distance":list(INFRASTRUCTURE_LAYERS)}.get(i,[])})
        rec["guaranteed_new_cohort"] = 0
    return goals,sorted(needs.values(),key=lambda r:(-len(set(r["next_checks"])&{"contained_treo","magnet_share","development_stage"}),-len(r["next_checks"]),-len(r["tasks"]),r["project_id"],r["role"]))


def _combinations(db,cells):
    policy = load_policy(POLICY_V4)
    names = {frozenset(v):k for k,v in policy["panels"].items()}
    sets = {c:{r["project_id"] for r in cells if r["code"]==c and r["comparable"]} for c in policy["criteria"]}
    matrix = {(r["project_id"],r["code"]):r for r in cells}
    groups = defaultdict(set)
    for pid,d,label in db.execute("SELECT project_id,dimension,label FROM project_group WHERE dimension IN ('deposit type','maturity')"):
        groups[pid].add(d+" · "+label)
    ranks = defaultdict(list)
    for panel,pid,rank in db.execute("SELECT panel,project_id,rank FROM ranking_result"):
        ranks[panel,pid].append(rank)
    population = len({p for p,_ in matrix})
    for length in range(1,len(sets)+1):
        for codes in combinations(sorted(sets),length):
            cohort = sorted(set.intersection(*(sets[c] for c in codes)))
            name = names.get(frozenset(codes))
            shared,complete = [],[]
            for pid in cohort:
                items = [matrix[pid,c] for c in codes]
                if any(set(a["inputs"]) & set(b["inputs"]) for a,b in combinations(items,2)):
                    shared.append(pid)
                if all(x["evidence"] for x in items):
                    complete.append(pid)
            spread = [max(rr)-min(rr) for p in cohort if (rr:=ranks[name,p])]
            yield dict(codes="+".join(codes),panel=name,dimensions=len({policy["criteria"][c]["domain"] for c in codes}),
                       members=cohort,n=len(cohort),population=population,missing=population-len(cohort),
                       represented=dict(Counter(g for p in cohort for g in sorted(groups[p]))),
                       shared=shared,complete=complete,rank_range=max(spread) if spread else None,
                       correlations=_correlations(codes,cohort,matrix) if len(cohort)>=3 and length>1 else None)


def _correlations(codes,cohort,matrix):
    pairs = {}
    for a,b in combinations(codes,2):
        x,y = ([float(matrix[p,c]["utility"]) for p in cohort] for c in (a,b))
        pairs[a+"+"+b] = correlation(x,y) if len(set(x))>1 and len(set(y))>1 else None
    return pairs


def frontier(rows):
    """Exclude unranked and single-indicator screens. Rank range is descriptive only."""
    def scores(r):
        return r["n"],r["dimensions"],len(r["complete"]),-len(r["shared"]),-r["rank_range"]
    points = [(r["codes"],scores(r)) for r in rows if r["rank_range"] is not None]
    return [k for k,p in points if not any(p!=q and all(a<=b for a,b in zip(p,q)) for _,q in points)]


def diagnose(db):
    source = db.execute("SELECT context->>'$.source' FROM decision_matrix LIMIT 1").fetchone()
    source = source[0] if source else None
    events = defaultdict(list)
    for e in records(db,"SELECT * FROM event_review WHERE release_id=? ORDER BY project_id,claim",source):
        e["detail"] = json.loads(e["detail"])
        events[e["project_id"]].append(e)
    facts = list(ledger(db,source))
    uses = list(records(db,"""SELECT e.id,v.status AS role,e.status,v.reason,e.eligible,e.anchor_id,
             (e.status!='conflict') AS searchable,(a.sha256 IS NOT NULL AND (a.page IS NOT NULL OR length(a.locator)>0))
              AS located, e.relation FROM graph_edge e JOIN edge_validation v ON e.id=v.edge_id
             LEFT JOIN evidence_anchor a ON a.id=e.anchor_id WHERE v.purpose='evidence review' ORDER BY e.id"""))
    for edge in uses:
        edge["semantic_review"] = bool(edge["searchable"] and edge["located"])
        edge["calculation_lineage"] = edge["relation"]=="DERIVED_FROM" and edge["status"]!="conflict"
        edge["authority"] = "no graph-only admission, substitution or comparison"
    cells = list(_matrix(db,facts,events))
    support = [dict(code=c,**{k:sum(r[k] for r in cells if r["code"]==c) for k in (
               "raw","evidence","meaning","normalized","computable","admitted","comparable")})
               for c in sorted({r["code"] for r in cells})]
    combinations_ = list(_combinations(db,cells))
    tasks,needs = dependencies(db)
    return dict(source=source,relations=uses,version="admission-review-v1",ledger=facts,
                classes=dict(Counter(r["disposition"] for r in facts)),funnel=_funnel(facts),events=dict(events),
                support=support,cells=cells,combinations=combinations_,pareto=frontier(combinations_),
                tasks=tasks,needs=needs)
