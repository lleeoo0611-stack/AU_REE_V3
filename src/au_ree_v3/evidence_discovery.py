"""Question routing over a disposable layout index. Only re-read evidence can enter the Store."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlparse

from .candidate_search import layout_at, layout_text, PURPOSE_QUERIES, LAYOUT_REVISION
from .contracts import EvidenceAnchor
from .contracts.milestone import STAGES, TERMS, calendar, milestone
from .observations import digest

VERSION = "layout-discovery-v3"
QUESTIONS = {**PURPOSE_QUERIES,
    "estimate": '"mineral resource" OR MRE OR "resource statement"',
    "date": '"effective date" OR "as at" OR "as of" OR "date of estimate" OR "date of estimation"',
    "cutoff": '"cut off" OR cutoff OR "reported above" OR "reporting threshold"',
    "species": 'TREO AND (oxides OR includes OR "Y2O3" OR excludes OR yttrium)',
    "NdPr": 'NdPr OR "Nd2O3" OR "Pr6O11" OR neodymium OR praseodymium',
    "DyTb": 'DyTb OR "Dy2O3" OR "Tb4O7" OR dysprosium OR terbium',
    "D1": 'MRE OR "mineral resource" OR "scoping study" OR PFS OR DFS OR BFS OR "feasibility study" '
          'OR construction OR production OR "mining operations" OR commissioning OR "first ore" '
          'OR "care and maintenance" OR "investment decision"',
    "scope": 'deposit OR tenement OR prospect OR "project area"',
    "version": 'restates OR "prior estimate" OR "previous estimate" OR supersedes OR "original announcement"'}
STUDIES = [re.compile(rf"\b(?:{term})\b",re.I) for term in TERMS]
OTHER = re.compile(r"\b(?:BFS|bankable feasibility study|feasibility study|investment decision|commissioning|"
                   r"first ore|care and maintenance|Mineral Resources?)\b",re.I)
ACTION = re.compile(r"\b(?:commenc\w*|complet\w*|achiev\w*|start\w*|began|finishe\w*|finali[sz]\w*|"
                    r"first|releas\w*|announc\w*|results|maiden|delay\w*|cancel\w*|suspend\w*|operat\w*|"
                    r"progress\w*|updated?|revised|commission\w*|care and maintenance)\b",re.I)
DAY = re.compile(r"\b\d{1,2} [A-Za-z]+,? 20\d{2}\b")
DATES = re.compile(r"\b(?:(?:[0-3]?\d )?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|"
                   r"Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?),? )?(?:19|20)\d\d\b",re.I)
NOISE = re.compile(r"\b(?:gold|Au|lithium|zinc|oil|graphite|copper|nickel|silver|gas|coal|bauxite)\b",re.I)
MATERIAL = re.compile(r"\b(?:REEs?|TREO|REO|rare[ -]earths?|mineral sands?|monazite|xenotime)\b",re.I)


def terms(name):
    stem,_,scope = name.partition(" — ")
    stem = re.split(r" (?:(?:Heavy )?Rare[ -]Earth|Critical Mineral|Mineral Sand|Niobium|Li–|Kaolin|REE|Copper|"
                    r"Exploration|Project|development study)",stem,flags=re.I)[0]
    limit = re.sub(r"\s+(?:resource )?scope$","",scope,flags=re.I) if scope.endswith("scope") else ""
    nested = re.search(r"\b(WIM\s*\d+)\b",scope,re.I)
    return stem,limit or (nested[1] if nested else "")


def pattern(text):
    if re.fullmatch(r"WIM\s*\d+",text,re.I):
        return re.compile(r"\bWIM\s*"+re.search(r"\d+",text)[0]+r"\b",re.I)
    text = re.escape(text)
    text = re.sub(r"^(?:Mt|Mount)(?=\\ )",r"(?:Mt[.]?|Mount)",text)
    return re.compile(r"(?<!\w)"+text+r"(?!\w)",re.I)


def registry(db):
    """No answer, page or prior event labels are inputs to project routing."""
    people = defaultdict(set)
    for pid,value in db.execute("SELECT project_id,value FROM fact WHERE quantity='developer' ORDER BY id"):
        if value:
            people[pid].add(value)
    aliases = defaultdict(list)
    for pid,label,_ in db.execute("SELECT * FROM node_alias ORDER BY 1,2"):
        aliases[pid].append(label)
    result = {}
    for pid,name in db.execute("SELECT id,name FROM graph_node WHERE kind='Project' ORDER BY id"):
        stem,limit = terms(name)
        identity = [stem]+[terms(a)[0] for a in aliases[pid]]
        result[pid] = dict(name=name,issuer=sorted(people[pid]),stem=stem,limit=limit,
                           match=pattern(stem),names=[pattern(t) for t in identity if t])
    return result


def editions(db):
    docs = {}
    for h,url,day,num,pid,receipt,state in db.execute("""SELECT sha256,url,published_at,pages,project_id,
            receipt_id,temporal_status FROM document_version LEFT JOIN document_provenance USING(sha256)
            WHERE media_type='application/pdf' ORDER BY sha256,project_id,receipt_id"""):
        doc = docs.setdefault(h,dict(url=url,day=day,pages=num,routes=defaultdict(list)))
        if pid and receipt and state=="ELIGIBLE":
            doc["routes"][pid].append(receipt)
    return docs


def _identity(company):
    return re.split(r"\s+(?:plc|ltd|limited|nl|\()",company,flags=re.I)[0].strip()


def company_on_page(identity,text):
    for k in identity["issuer"]:
        for org in k.split(" & "):
            root = _identity(org)
            if len(root)>=3 and pattern(root).search(text):
                return org
            simple = root.removesuffix(" Corporation")
            if len(simple)>=4 and pattern(simple+" Limited").search(text):
                return org


def _cover(doc,blocks):
    dates = []
    match = re.fullmatch(r"https://announcements\.asx\.com\.au/asxpdf/(\d{8})/pdf/[A-Za-z0-9]+\.pdf",doc["url"] or "")
    day = doc["day"]
    if match:
        try:
            path_day = datetime.strptime(match[1],"%Y%m%d").date().isoformat()
        except ValueError:
            return None
        day = path_day
    for j,(box,raw,_) in enumerate(blocks):
        text = layout_text(raw)
        for m in DAY.finditer(text):
            token = m[0]
            date = calendar(token)
            if not date or (day and date!=day):
                continue
            if not day and (box[1]>285 or (len(text)>150 and m.start()>65) or
                            re.search(r"\b(?:ending|as at|previous|year ended|effective|since|refer)\b",text[:m.start()],re.I)):
                continue
            dates.append((date,j,token))
    if dates:
        first = min(dates,key=lambda item:blocks[item[1]][0][1])
        if len({d for d,_,_ in dates})==1 or DAY.fullmatch(layout_text(blocks[first[1]][1])):
            return first
    if match:
        return day,None,datetime.fromisoformat(day).strftime("%d %B %Y").lstrip("0")


def _label(text,found):
    if found:
        return found[2]
    for state,regex in (("cancelled","cancel|abandon"),("suspended","suspend|care and maintenance"),
                        ("delayed","delay|postpone"),("planned","planned|expects?|target|will |scheduled|propos"),
                        ("revised","revis|update"),("released","results|announc|release|publish"),
                        ("undated completion","complet|finalised"),("started","commenc|start"),
                        ("in progress","progress|underway"),("operating","in production|operating")):
        if re.search(regex,text,re.I):
            return state
    return "unknown"


def clauses(text):
    return [t.strip() for t in re.split(r"(?<=[.!?])\s+(?=[A-Z•▪])|[•▪\uf0b7]",text) if t.strip()]


def dated_claims(text):
    for sentence in clauses(text):
        # Parallel phases may have their own studies and operating leases.
        sentence = re.split(r" and a [“‘\"]?(?:pre-feasibility|scoping) study",sentence,flags=re.I)[0]
        sentence = re.split(r"(?<=\d) (?:and a Production Target|,?supporting progression to )",sentence,flags=re.I)[0]
        sentence = re.split(r"(?<=\d) and [A-Z][a-z]+[’']s Board approved ",sentence)[0]
        sentence = re.split(r", supporting progression to ",sentence,flags=re.I)[0]
        if len(sentence)>1800 or not ACTION.search(sentence):
            continue
        stages = [s for s,term in zip(STAGES,STUDIES) if term.search(sentence)]
        if not stages and not OTHER.search(sentence):
            continue
        found = milestone(sentence) if len(stages)==1 else None
        dates = [m[0] for m in DATES.finditer(sentence)]
        if not dates and not re.search(r"maiden|is pleased to announce|completion|completed|care and maintenance",sentence,re.I):
            continue
        yield sentence,found,stages or [OTHER.search(sentence)[0]],dates


def _context(blocks,idx,identity):
    """Nearest earlier subject in the same paragraph/section. Never assume whole-page scope."""
    box,raw,_ = blocks[idx]
    for j in range(idx,max(-1,idx-7),-1):
        b,body,_ = blocks[j]
        if j!=idx and (b[1]>box[1] or abs(b[0]-box[0])>38 or box[1]-b[3]>200):
            continue
        text = layout_text(body)
        if identity["match"].search(text):
            return j
        if re.search(r"\b[A-Z][a-z]+(?: [A-Z][a-z]+)? (?:Project|Mine|Deposit)\b",text):
            break
    return None


def _support(index,h,page,identity,stage):
    limit = identity["limit"]
    if not limit and stage!="Production":
        return None
    key = limit if limit else identity["stem"]
    matches = []
    if re.fullmatch(r"WIM\s*\d+",key,re.I):
        for j,(_,raw,_) in enumerate(layout_at(index,h,page)):
            text=layout_text(raw)
            if (pattern(key).search(text) and identity["match"].search(text) and
                    re.search(r"\b(?:Ore Reserve|Mineral Resource)\b",text,re.I)):
                return page,j
        return
    for number, in index.execute("""SELECT page FROM passages JOIN page_map ON id=passages.rowid
                     WHERE sha=? AND passages MATCH ? ORDER BY page""",(h,'"'+key.replace('"','""')+'"')):
        for j,(_,raw,_) in enumerate(layout_at(index,h,number)):
            text = layout_text(raw)
            if not pattern(key).search(text):
                continue
            if limit and re.search(r"\b(?:development of|based (?:solely )?on|mine plan|extracted from|operation within|ore from)\b",text,re.I):
                score = 3 if re.search(r"based solely on|mine plan is based on|extracted from|operation within",text,re.I) else 1
                if re.search(r"\bmine plan is based on\b",text,re.I):
                    score=4
                if score>1 or re.search(r"\b(?:study|DFS|PFS|MRE)\b",text,re.I):
                    matches.append((-score,number,j))
            if not limit and re.search(r"\bmine and concentrator since\b",text,re.I):
                return number,j
    if matches:
        return min(matches)[1:]


def _approved_route(doc,identity,company,cover):
    url = urlparse(doc["url"] or "")
    if not company or url.scheme!="https":
        return False
    if url.hostname in ("announcements.asx.com.au","wcsecure.weblink.com.au","asx.api.markitdigital.com"):
        return True
    if url.hostname=="hermes-cdn.investorhub.com":
        if url.path.startswith("/announcement-pdfs/lse/"):
            return bool(re.search(r"\bRNS Number\s*:\s*\d+[A-Z]\b",cover) and re.search(r"\bLSE\s*:",cover))
        if url.path.startswith("/announcement-pdfs/asx/"):
            return bool(re.search(r"\bASX\s*(?::|Announcement|Release)",cover,re.I))
    return False


def _local_conditions(event,identity,doc,cover):
    if identity["limit"] and re.fullmatch(r"(?:MIN|EL|RL)\d+",identity["limit"]) and identity["limit"] not in event["quote"]:
        return "different or unproved tenement"
    if not event["registered"]:
        return "no project-specific acquisition proof"
    if not event["scoped"]:
        return "event subject not bound to project"
    if not _approved_route(doc,identity,event["issuer"],cover):
        return "issuer identity or channel unresolved"
    if NOISE.search(event["quote"]) and not MATERIAL.search(event["quote"]):
        return "non-REE subject not established"
    if re.search(r"\b(?:assumes?|would|could|subject to|proposes?|anticipates?)\b",event["quote"],re.I):
        return "conditional scenario"
    if event["stage"] in ("Production","Construction") and not event["explicit"]:
        return "site-specific commencement not established"
    if not event["completion"]:
        return "no dated attainment verb for this subject"
    if not event["publication"]:
        return "publication day not anchored"
    if event["completion"]>event["publication"]:
        return "event later than issuer date"
    return ""


def _event(h,page,j,blocks,claim,pid,identity,doc,intro,day):
    text,found,stages,dates = claim
    stage = found[0] if found else stages[0]
    action = _label(text,found)
    context = _context(blocks,j,identity)
    explicit = bool(identity["match"].search(text))
    proof = doc["routes"].get(pid,[])
    event = dict(project_id=pid,sha256=h,page=page,block=j,bbox=blocks[j][0],blocks=blocks[j][2],
                 quote=text,stage=stage,state=action,dates=dates,issuer=company_on_page(identity,intro),
                 registered=bool(proof),receipts=proof,scope=identity["name"],context=context,
                 scoped=context is not None or explicit,explicit=explicit,publication=day[0] if day else None,
                 published_block=day[1] if day else None,publication_token=day[2] if day else None,
                 completion=calendar(found[1]) if found else None,token=found[1] if found else None,
                 rule=VERSION,source="autonomous",purpose="D1")
    if event["completion"]:
        event["precision"] = {4:"year",7:"month",10:"day"}[len(event["completion"])]
    event["effective"] = [m[1] for m in re.finditer(r"\b(?:effective(?: date(?: of)?)?|as at|as of) (.{0,22}?\b20\d\d)\b",text,re.I)]
    event["reason"] = _local_conditions(event,identity,doc,intro)
    event["id"] = digest([VERSION,pid,h,page,j,text])
    return event


def discover(db,index):
    """Evaluate all registered routes, plus independent document mentions for recall."""
    identities,docs = registry(db),editions(db)
    covers = {}
    found = []
    rows = index.execute("""SELECT sha,page FROM page_map JOIN passages ON id=passages.rowid
                         WHERE passages MATCH ? ORDER BY sha,page""",(QUESTIONS["D1"],))
    for h,page in rows:
        if h not in docs:
            continue
        doc=docs[h]
        blocks=layout_at(index,h,page)
        for j,(_,raw,_) in enumerate(blocks):
            for claim in dated_claims(layout_text(raw)):
                if h not in covers:
                    cover = layout_at(index,h,1)
                    intro = " ".join(layout_text(x[1]) for p in range(1,min(doc["pages"],3)+1) for x in layout_at(index,h,p))
                    covers[h] = intro,_cover(doc,cover)
                intro,day = covers[h]
                related = set(doc["routes"]) & identities.keys()
                if claim[1] or not related:
                    related.update(p for p,v in identities.items() if any(t.search(claim[0]) for t in v["names"]))
                for pid in sorted(related):
                    identity=identities[pid]
                    event=_event(h,page,j,blocks,claim,pid,identity,doc,intro,day)
                    if event["completion"] and event["scoped"]:
                        if not event["explicit"] and any(identities[o]["match"].search(layout_text(blocks[j][1]))
                                                        for o in related if o!=pid):
                            event["reason"]="competing project named in same block"
                        extra = _support(index,h,page,identity,event["stage"])
                        event["support"]=extra
                        if identity["limit"] and not extra:
                            event["reason"]="no binding to registered sub-scope"
                    if event["scoped"] or event["completion"] or event["issuer"] and len(related)==1:
                        found.append(event)
    return found


def _anchor(key,h,page,blocks,j,role,quote=None):
    box,raw,indices = blocks[j]
    text = layout_text(raw)
    if quote is not None and text.count(quote)!=1:
        raise ValueError("not a unique literal in the source block")
    return EvidenceAnchor(anchor_id=digest([VERSION,key,h,page,indices,role,quote or text]),source_key=key,
              source_sha=h,page=page,quote=quote or text,bbox=tuple(box),text_span=tuple(indices),
              locator=f"PDF p{page} blocks {indices}, bbox {box}",role=role)


def _publication(key,h,doc,pages,day):
    if day[1] is not None:
        return _anchor(key,h,1,pages[0],day[1],"DEVELOPMENT_PUBLICATION_DATE")
    return EvidenceAnchor(anchor_id=digest([VERSION,key,h,doc["url"],day]),source_key=key,
           source_sha=h,role="ASX_DATED_EDITION_PATH",locator="official ASX dated edition",quote=doc["url"])


def read_binding(row,identity,doc,content,key,capture,receipt):
    """Never use a cached span, a suggested date or a predicted stage as Store evidence."""
    from .candidate_search import layout_pages
    h,page,j,pid = (row[k] for k in ("sha256","page","block","project_id"))
    if pid not in capture["project_ids"] or capture["requested_url"]!=doc["url"]:
        raise ValueError("receipt route differs from project or edition")
    pages = list(layout_pages(content))
    intro = " ".join(layout_text(b[1]) for blocks in pages[:3] for b in blocks)
    day = _cover(doc,pages[0])
    blocks = pages[page-1]
    claims = [v for v in dated_claims(layout_text(blocks[j][1])) if v[0]==row["quote"] and v[1]]
    if len(claims)!=1:
        raise ValueError("autonomous event missing from original")
    check = _event(h,page,j,blocks,claims[0],pid,identity,doc,intro,day)
    if check["reason"]:
        raise ValueError(check["reason"])
    if any(row.get(k)!=v for k,v in check.items()):
        raise ValueError("search candidate changed on independent re-read")
    if day[1] is None and capture["final_url"]!=doc["url"]:
        raise ValueError("dated publication path not reproduced")
    where = check["context"]
    anchors = [_anchor(key,h,page,blocks,j,"DEVELOPMENT_STAGE_CLAIM",check["quote"]),
               _anchor(key,h,page,blocks,where,"DEVELOPMENT_PROJECT_SCOPE"),
               _publication(key,h,doc,pages,day)]
    if identity["limit"] and not row.get("support"):
        raise ValueError("scope evidence missing")
    if row.get("support"):
        p,k = row["support"]
        extra = _anchor(key,h,p,pages[p-1],k,"scope in same issuer study")
        if not pattern(identity["limit"] or identity["stem"]).search(extra.quote):
            raise ValueError("scope evidence changed")
        anchors.append(extra)
    if check["stage"]=="Production" and "mining operations" in check["quote"].lower() and not any(
            re.search(r"mine and concentrator since "+re.escape(check["token"])+r"\b",a.quote,re.I) for a in anchors[3:]):
        raise ValueError("mining commencement alone is insufficient")
    binding = dict(project_id=pid,scope=identity["name"],publication={"date_token":day[2]},receipt_sha256=receipt)
    return binding,tuple(anchors),claims[0][1]


def event_candidates(db,cache):
    import pymupdf
    with closing(sqlite3.connect(cache.resolve().as_uri()+"?mode=ro",uri=True)) as index:
        indexed=dict(index.execute("""SELECT sha,n FROM decoder WHERE version=?""",(LAYOUT_REVISION+pymupdf.VersionBind,)))
        if indexed!={h:e["pages"] for h,e in editions(db).items()}:
            raise ValueError("missing or stale discovery index, run research index")
        return discover(db,index),registry(db),editions(db)


def _words(text):
    return " ".join(re.findall(r"\w+",layout_text(text).casefold()))


def cited_stage(primary,annual,identity,stage,published):
    """Require an edition-specific cross-reference. Proximity or an annual title alone cannot decide."""
    if not primary or not annual or not published or stage not in STAGES:
        return
    def cover(pages):
        return " ".join(layout_text(t) for blocks in pages[:3] for _,t,_ in blocks)
    first,second=cover(primary),cover(annual)
    company=company_on_page(identity,first)
    if not company or company!=company_on_page(identity,second):
        return
    if not re.search(r"\bannual report\b",cover(annual[:1]),re.I) or re.search(r"\bannual report\b",cover(primary[:1]),re.I):
        return
    titles=[layout_text(t) for _,t,_ in primary[0] if STUDIES[STAGES.index(stage)].search(layout_text(t))
            and 38<=len(t)<=300 and identity["match"].search(layout_text(t))]
    if re.search(r"\b(?:correction|erratum|restated|amended|reissued)\b",cover(annual[:1]),re.I):
        return
    if not titles or re.search(r"\b(?:corrects?|corrected|correction|erratum|supersedes|revised study)\b",first,re.I):
        return
    for p,blocks in enumerate(annual,1):
        if not identity["match"].search(" ".join(layout_text(t) for b,t,j in blocks)):
            continue
        for j,(box,raw,_) in enumerate(blocks):
            ref=re.sub(r"(?<=\d)(?:st|nd|rd|th)\b","",layout_text(raw),flags=re.I)
            if not re.search(r"\b(?:refer|see|announcement|release)\b",ref,re.I):
                continue
            if re.search(r"\b(?:correction|amends?|supersedes|erratum|corrected|reissued)\b",ref,re.I):
                continue
            if {calendar(t) for t in DAY.findall(ref)}!={published}:
                continue
            for title in titles:
                if _words(title) in _words(ref):
                    return dict(page=p,block=j,bbox=box,citation=layout_text(raw),title=title)


def precedence(winner,opponent,identity,assets):
    """Resolve only the date of a single attained milestone. Never infer chemical equivalence."""
    from .candidate_search import layout_pages
    from .sources import validate_capture_proof,IntegrityError
    from zoneinfo import ZoneInfo
    for key in ("project_id","stage","scope","state"):
        if winner.get(key)!=opponent.get(key):
            return
    if re.search(r"\b(?:correction|supersed\w+|revis\w+|updated|amended)\b",opponent["quote"],re.I):
        return
    h=opponent["sha256"]
    for receipt in opponent["receipts"]:
        try:
            validate_capture_proof(assets,receipt,h,ZoneInfo("Asia/Taipei"))
            capture=json.loads(assets.read(receipt))
            if winner["project_id"] in capture["project_ids"] and capture["acquired_at"][:10]>=winner["publication"]:
                break
        except (OSError,IntegrityError,ValueError,KeyError):
            continue
    else:
        return
    primary,annual=[list(layout_pages(assets.read(row["sha256"]))) for row in (winner,opponent)]
    ref=cited_stage(primary,annual,identity,winner["stage"],winner["publication"])
    if not ref:
        return
    block=annual[opponent["page"]-1][opponent["block"]]
    if opponent["quote"] not in layout_text(block[1]) or not identity["match"].search(opponent["quote"]):
        return
    if identity["limit"]:
        for pages in (primary,annual):
            if not any(pattern(identity["limit"]).search(layout_text(t)) and
                       re.search(r"based (?:solely )?on|development of|extracted from",layout_text(t),re.I)
                       for page in pages for _,t,_ in page):
                return
    if re.search(r"\b(?:correction|corrects|amends|supersedes|erratum)\b",ref["citation"],re.I):
        return
    return dict(**ref,secondary_sha=h,receipt=receipt,secondary_event=opponent["id"],
                secondary_token=opponent["token"],rule="D1-stage-report-precedence-v2")


def _topic(question):
    if question in QUESTIONS:
        return question
    for role,phrase in (("D1","DFS|scoping|PFS|feasibility|里程碑|開發|完成|投產"),
                        ("date","生效|日期|effective|as of"),("cutoff","截止|邊界|cut[ -]?off"),
                        ("DyTb","DyTb|鏑|鋱"),("NdPr","NdPr|釹|鐠"),("version","同一|版本|引用|restat|refer"),
                        ("scope","礦區|礦床|deposit|scope"),("species","氧化物|包含|TREO|oxides")):
        if re.search(phrase,question,re.I):
            return role
    return "estimate"


def event_rank(index,sha,blocks,j,identity,doc,claim):
    """Boost verb-bound passages independently of frequency or any selected event."""
    if not claim or not blocks:
        return 0
    cover=layout_at(index,sha,1)
    intro=" ".join(layout_text(raw) for _,raw,_ in cover)
    score=5 if _context(blocks,j,identity) is not None else 0
    if company_on_page(identity,intro):
        score+=2
    end=_cover(doc,cover)
    if end and calendar(claim[1])<=end[0]:
        score+=3
    return score


def search(db,index,project_id,question,limit=10):
    """Return question-specific passages with original offsets. No lookup of adjudicated answers."""
    identity=registry(db)[project_id]
    goal=_topic(question)
    docs=editions(db)
    related={h for h,v in docs.items() if project_id in v["routes"]}
    related.update(h for pair in db.execute("SELECT report,original FROM edition_relation WHERE project_id=?",
                                           (project_id,)) for h in pair if h)
    meta={h:(k,t) for h,k,t in db.execute("SELECT sha256,document_id,title FROM document_version")}
    expression=QUESTIONS[goal]
    if goal=="D1":
        for stage,regex in zip(STAGES,STUDIES):
            if regex.search(question):
                expression={"DFS":'DFS OR "Definitive Feasibility Study"',
                            "PFS":'PFS OR "Pre Feasibility Study"'}.get(stage,expression)
                break
    tokens=re.findall(r'"([^"]+)"|([\w]+)',expression)
    keywords=[k or v for k,v in tokens if v not in ("AND","OR")]
    phrase=re.compile(r"\b(?:"+"|".join(re.escape(t).replace(r"\ ",r"[ -]") for t in keywords)+r")\b",re.I)
    query="""SELECT sha,page,bm25(passages),body FROM passages JOIN page_map ON id=passages.rowid
             WHERE passages MATCH ?"""
    pool=[]
    event_pages=set()
    for h,p,score,text in index.execute(query,(expression,)):
        if h not in docs or (h not in related and not identity["match"].search(text)):
            continue
        local=any(pt.search(text) for pt in identity["names"])
        # Rank documents before examining their individual blocks. This
        # page-level screen never supplies a completion date or an anchor.
        dated_page = goal=="D1" and bool(ACTION.search(text) and DATES.search(text))
        if dated_page and h in related and re.search(
                r"\b(?:completed|completion|finished|commenced|began|achieved|started|finali[sz]ed)\b",text,re.I):
            event_pages.add((h,p))
        pool.append((float(-score)+4*local+3*(h in related)+2*dated_page,h,p,text))
    hits=[]
    for rank,(weight,h,p,text) in enumerate(sorted(pool,reverse=True)):
        if rank>=max(80,limit*4) and (h,p) not in event_pages:
            continue
        blocks=layout_at(index,h,p)
        for j,(box,raw,indices) in enumerate(blocks or [(None,text,[])]):
            t=layout_text(raw)
            if not phrase.search(t):
                continue
            kind="narrative"
            if re.match(r"Table\s+\d+",t,re.I):
                kind="table heading"
            elif re.match(r"Notes?\b|\d+[.)]",t):
                kind="note"
            elif re.search(r"(?:inferred|indicated|measured|total)\s+[\d,.]+",t,re.I):
                kind="classified row"
            claim=next((m for quote,m,_,_ in dated_claims(t) if m and phrase.search(quote)),None) if goal=="D1" else None
            conditioned=bool(goal=="cutoff" and list(table_terms(t)) or
                             goal=="date" and EFFECTIVE.search(t) or
                             goal=="estimate" and re.search(r"\b(?:resource estimate|maiden|updated resource)\b",t,re.I))
            features=dict(project=bool(identity["match"].search(t)),registered=h in related,
                          scoped=bool(identity["limit"] and pattern(identity["limit"]).search(text)),
                          dated=bool(claim),table=kind!="narrative",numeric=bool(re.search(r"\d\s*(%|ppm|Mt|kt)\b",t)))
            value=weight+3*features["project"]+12*features["dated"]+6*conditioned+features["scoped"]+features["table"]+features["numeric"]
            if claim:
                value+=event_rank(index,h,blocks,j,identity,docs[h],claim)
            hits.append(dict(project_id=project_id,question=goal,document=meta[h][0] or h,title=meta[h][1],
                   sha256=h,page=p,block=j,bbox=box,blocks=indices,quote=t,role=kind if blocks else "OCR",
                   score=round(value,7),features=features,completion=calendar(claim[1]) if claim else None,
                   issuer_candidates=identity["issuer"],publication=docs[h]["day"],scope=identity["name"],
                   status="retrieval only",required="independent source, subject and purpose validation"))
    return sorted(hits,key=lambda v:(-v["score"],v["sha256"],v["page"],v["block"]))[:limit]


# An edition-scoped assertion enriches review, never a replacement measurement.
TABLE_RULE = "same-edition local statement"
HEAD = re.compile(r"^(?:Table|Appendix)\s*\d+(?:\.\d+)?\b",re.I)
EFFECTIVE = re.compile(r"\b(?:as at|as of|estimate at|effective(?: date)?(?: of)?)\s+("+DAY.pattern+r")",re.I)
THRESHOLD = re.compile(r"\b(?P<analyte>P2O5|THM|TREO|MREO)\s*(?P<op>≥|>=|>)\s*(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>%|ppm)",re.I)


def table_terms(text,heading=True):
    """Keep chemical bases and lower/upper inequalities. Never infer a zero threshold."""
    from .resource_statement_text import explicit_cutoff_literals, explicitly_unapplied_cutoff
    if heading:
        for token in EFFECTIVE.findall(text):
            if day:=calendar(token):
                yield "effective_date",day
        for item in THRESHOLD.finditer(text):
            yield "cutoff",item.groupdict()
    if explicitly_unapplied_cutoff(text):
        yield "cutoff",{"kind":"explicitly unapplied"}
    for _,item in explicit_cutoff_literals(text):
        yield "cutoff",dict(item.groupdict(),literal=item[0])


def table_clues(blocks,scope):
    """Require a unique matching table caption or named band, with local notes only."""
    texts=[layout_text(t) for _,t,_ in blocks]
    heads=[i for i,t in enumerate(texts) if HEAD.search(t)]
    for first,end in zip(heads,heads[1:]+[len(texts)]):
        title=texts[first]
        if not re.search(r"\b(?:resource|resources|MRE)\b",title,re.I):
            continue
        group=texts[first:end]
        match=[j for j,t in enumerate(group) if _words(t)==_words(scope) or
               _words(t)==_words(scope)+" classification"]
        if len(match)!=1:
            continue
        start=match[0]
        stop=next((j for j in range(start+1,len(group)) if start and
                   (group[j].endswith(" Classification") or
                    re.match(r"^.{2,50} (?:OP|UG|Total)$",group[j]))),len(group))
        fields=defaultdict(list)
        for j,text in enumerate(group):
            if j and not re.match(r"Notes?:|\d+[.)] (?:Mineral|Resource|Mineralisation)",text,re.I):
                continue
            for k,val in table_terms(text,not j):
                fields[k].append((val,first+j))
        yield (first,title," ".join(group[start:stop]),{k:vs[0] for k,vs in fields.items() if len(vs)==1})


def _matches(row,body):
    cat=re.sub(r"_ONLY$","",row["category"],flags=re.I)
    if cat.lower()=="total":
        cat="total|subtotal"
    lines=re.split(r"\b(?=measured|indicated|inferred|total|subtotal)",body,flags=re.I)
    token=re.compile(r"(?<![.\d])"+re.escape(row["literal"])+r"(?![.\d])")
    return any(re.match(rf"(?:{cat})\b",t,re.I) and token.search(t) for t in lines)


def statement_links(db,assets,cutoff):
    """Reopen the original once per edition, bind at statement, scope, category and row grain."""
    from .candidate_search import layout_pages
    from .research_graph import anchor,edge
    from .research_support import ledger
    from .sources import IntegrityError
    groups=defaultdict(list)
    for row in ledger(db,None,augment=False):
        if row["disposition"]=="F" and row["block"].startswith("no bound") and row["sha256"] and row["page"]:
            groups[row["sha256"]].append(row)
    inserted=[]
    for h,rows in sorted(groups.items()):
        try:
            needed={r["page"] for r in rows}
            numbers=sorted(needed)
            pages=dict(zip(numbers,layout_pages(assets.read(h),numbers),strict=True))
        except (OSError,IntegrityError,RuntimeError):
            continue
        clues={}
        for r in rows:
            if not r["scope"] or not r["statement_id"] or not r["category"]:
                continue
            key=r["page"],r["scope"]
            blocks=pages.get(r["page"],[])
            if key not in clues:
                clues[key]=list(table_clues(blocks,r["scope"]))
            if len(clues[key])!=1:
                continue
            first,title,body,fields=clues[key][0]
            if not _matches(r,body):
                continue
            for role,(value,j) in fields.items():
                if r[role] or role=="effective_date" and value>cutoff:
                    continue
                meta=dict(role=role,value=value,caption=title,caption_block=first,statement=r["statement_id"],
                          scope=r["scope"],category=r["category"],purpose="resource context review")
                ident=anchor(db,h,r["page"],f"PDF block {j} bbox {blocks[j][0]}",layout_text(blocks[j][1]),
                             dict(caption=title,block=j))
                inserted.append(edge(db,r["id"],"SUPPORTED_BY",h,anchor_id=ident,metadata=meta,
                                     rule=TABLE_RULE,version=VERSION))
    return sorted(inserted)
