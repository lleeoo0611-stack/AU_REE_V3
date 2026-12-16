"""Question routing over a disposable layout index. Only re-read evidence can enter the Store."""
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlparse

from .candidate_search import layout_at, layout_pages, layout_text, PURPOSE_QUERIES, LAYOUT_REVISION
from .contracts import EvidenceAnchor
from .contracts.milestone import (ACTION, DATES, DAY, STAGES, STUDIES, calendar, dated_claims,
                                  event_state, publication, milestone, separate_study, correction_notice)
from .observations import digest
from .resource_table_binding import incompatible_total_header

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


def cover_date(doc,blocks):
    positions = [(box[1],layout_text(raw)) for box,raw,_ in blocks]
    result = publication(positions,url=doc["url"],known=doc["day"])
    return result[:3] if result else None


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


def locate_event(h,page,j,blocks,claim,pid,identity,doc,intro,day):
    text,found,stages,dates = claim
    stage = found[0] if found else stages[0]
    action = event_state(text,found)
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
                    covers[h] = intro,cover_date(doc,cover)
                intro,day = covers[h]
                related = set(doc["routes"]) & identities.keys()
                if claim[1] or not related:
                    related.update(p for p,v in identities.items() if any(t.search(claim[0]) for t in v["names"]))
                for pid in sorted(related):
                    identity=identities[pid]
                    event=locate_event(h,page,j,blocks,claim,pid,identity,doc,intro,day)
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


def anchor(key,h,page,blocks,j,role,quote=None):
    box,raw,indices = blocks[j]
    text = layout_text(raw)
    if quote is not None and text.count(quote)!=1:
        raise ValueError("not a unique literal in the source block")
    return EvidenceAnchor(anchor_id=digest([VERSION,key,h,page,indices,role,quote or text]),source_key=key,
              source_sha=h,page=page,quote=quote or text,bbox=tuple(box),text_span=tuple(indices),
              locator=f"PDF p{page} blocks {indices}, bbox {box}",role=role)


def publication_anchor(key,h,doc,pages,day):
    if day[1] is not None:
        return anchor(key,h,1,pages[0],day[1],"DEVELOPMENT_PUBLICATION_DATE")
    return EvidenceAnchor(anchor_id=digest([VERSION,key,h,doc["url"],day]),source_key=key,
           source_sha=h,role="ASX_DATED_EDITION_PATH",locator="official ASX dated edition",quote=doc["url"])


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
    if not titles or correction_notice(first) or correction_notice(cover(annual[:1])):
        return
    citation = None
    for p,blocks in enumerate(annual,1):
        if not identity["match"].search(" ".join(layout_text(t) for b,t,j in blocks)):
            continue
        for j,(box,raw,_) in enumerate(blocks):
            ref=re.sub(r"(?<=\d)(?:st|nd|rd|th)\b","",layout_text(raw),flags=re.I)
            if not re.search(r"\b(?:refer|see|announcement|release)\b",ref,re.I):
                continue
            cited = [title for title in titles if _words(title) in _words(ref)]
            if not cited:
                continue
            if correction_notice(ref) or {calendar(t) for t in DAY.findall(ref)}!={published}:
                return
            if len(set(cited))!=1 or (citation and citation["title"]!=cited[0]):
                return
            citation = citation or dict(page=p,block=j,bbox=box,citation=layout_text(raw),title=cited[0])
    return citation


def confirm_annual_claim(pages,row,identity):
    text = row["quote"]
    if not identity["match"].search(text) or milestone(text)!=(row["stage"],row["token"],row["state"]):
        return False
    hits = [j for j,(_,raw,_) in enumerate(pages[row["page"]-1]) if text in layout_text(raw)]
    return len(hits)==1 and hits[0]==row.get("block",hits[0])


def study_scope(pages,identity):
    limit = pattern(identity["limit"])
    return any(limit.search(layout_text(t)) and
               re.search(r"based (?:solely )?on|development of|extracted from",layout_text(t),re.I)
               for page in pages for _,t,_ in page)


def release_citation(content,row,identity):
    """Locate a direct release citation attached to this completion, on this page."""
    cover,page = layout_pages(content,[1,row["page"]])
    issuer = company_on_page(identity," ".join(layout_text(t) for _,t,_ in cover))
    if not issuer:
        return
    hits = []
    for j,(_,raw,_) in enumerate(page):
        block = layout_text(raw)
        if row["quote"] not in block or j!=row.get("block",j):
            continue
        text = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b","",block,flags=re.I)
        ref = re.escape(row["token"])+rf"\s*\(ASX release[:,]?\s*({DAY.pattern})\)"
        dates = re.findall(ref,text,re.I)
        if len(dates)==1 and (day:=calendar(dates[0])) and day.startswith(row["completion"]) and day<=row["publication"]:
            hits.append(dict(issuer=issuer,date=day,quote=block,completion=row["completion"],
                             sha256=row["sha256"],page=row["page"],block=j))
    if len(hits)==1:
        return hits[0]


def study_history(content,identity,stage,later,earlier):
    """Locate current announcement, study history and dated original in the issuer release."""
    first, = layout_pages(content,[1])
    blocks = [layout_text(raw) for _,raw,_ in first]
    cover = " ".join(blocks)
    if company_on_page(identity,cover)!=later["issuer"] or re.search(
            r"\b(?:correction|erratum|supersedes|corrected|amended|reissued)\b",cover,re.I):
        return
    if not any(re.search(r"\bASX (?:Release|Announcement)[: ]+"+DAY.pattern,b,re.I)
               and {calendar(t) for t in DAY.findall(b)}=={later["date"]} for b in blocks):
        return
    link = separate_study(blocks,stage,earlier["completion"],earlier["date"])
    if link:
        notice,relation,footnote = [blocks[i] for i in link]
        title = re.split(r"\s+\d+\s+ASX ",footnote,flags=re.I)[0]
        if identity["match"].search(notice) and identity["match"].search(title):
            return dict(page=1,blocks=link,declaration=notice,lineage=relation,citation=title)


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
    end=cover_date(doc,cover)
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


# Read-only research retrieval. The protocol supplies no coordinates or answer labels.
def research_intent(question,identity):
    """Decode a scoped research question before obtaining any observation or reference."""
    what,separator,scope = question.removesuffix("?").rpartition(" for ")
    if not separator or scope!=identity["name"]:
        raise ValueError("question requires the registered project scope")
    if "dated development milestone" in what:
        return "study_maturity_ord"
    if "whole ore" not in what or "mineral resource total" not in what:
        raise ValueError("unsupported material or resource scope")
    if match:=re.fullmatch(r"What is the (TREO|Nd2O3|Pr6O11|Dy2O3|Tb4O7) grade of whole ore in the reported mineral resource total",what):
        return "grade" if match[1]=="TREO" else match[1].lower()+"_ppm"
    if what=="What is the whole ore mass in the reported mineral resource total":
        return "ore_mt"
    if what=="What mass of TREO is contained in the whole ore mineral resource total":
        return "contained_treo_kt"
    raise ValueError("unknown physical question")


def _resource_hits(index,identities,docs):
    """Search the entire index once. A registry route or a local project mention permits recall."""
    query = """SELECT sha,page,bm25(passages),body FROM passages JOIN page_map ON id=passages.rowid
               WHERE passages MATCH ?"""
    expression = 'TREO OR "rare earth" OR "rare earths" OR Nd2O3 OR Dy2O3 OR Pr6O11 OR Tb4O7 OR "mineral resource"'
    stems = defaultdict(set)
    for pid,entry in identities.items():
        for alias in entry["names"]:
            stems[alias.pattern].add(pid)
    mention = re.compile(r"(?<!\w)(?=\w)(?:"+"|".join(f"(?P<p{i}>{t})" for i,t in enumerate(stems))+")",re.I)
    lookup = list(stems.values())
    for h,p,score,text in index.execute(query,(expression,)):
        if h not in docs:
            continue
        local = set()
        for hit in mention.finditer(text):
            local.update(lookup[int(hit.lastgroup[1:])])
        routes = docs[h]["routes"]
        for pid in (local|routes.keys()) & identities.keys():
            value = -score+4*(pid in local)+3*(pid in routes)
            yield pid,h,p,value,text


def _question_pages(index,identities,docs,requests):
    pools = defaultdict(list)
    for pid,h,page,score,text in _resource_hits(index,identities,docs):
        if pid not in requests:
            continue
        scope = identities[pid]["limit"]
        total = bool(re.search(r"\b(?:total|overall|combined|inferred)\s+[\d,]",text,re.I))
        unit = bool(re.search(r"\d\s*(?:%|ppm\b|Mt\b|kt\b|million tonnes)",text,re.I))
        context = bool(re.search(r"\b(?:mineral resources?|MRE|JORC)\b",text,re.I))
        base = score+5*total+3*unit+3*context+4*bool(scope and pattern(scope).search(text))
        compact = re.sub(r"\s+","",text.lower())
        for goal in requests[pid]-{"study_maturity_ord"}:
            analyte = goal.split("_")[0] if goal.endswith("_ppm") else "treo"
            pools[pid,goal].append((score,base+6*(analyte in compact),h,page))
    return pools


def _cells(reader,page,blocks,rows=None):
    from .table_geometry import query_geometry
    for row,cells,threshold,metadata in query_geometry(reader,page,rows):
        for cell in cells:
            if not cell.role:
                continue
            yield dict(kind="table",role=cell.role,value=cell.text,unit=cell.unit,quote=row.text,
                       locator=cell.locator,header=cell.header,header_box=cell.header_bbox,**metadata,
                       unit_box=cell.unit_bbox,unit_text=cell.unit_text,basis=cell.chemical_basis,
                       caption=row.caption,table_kind=row.table_kind,
                       row_label=row.row_label,category=row.category,row_box=row.bbox,
                       threshold=row.cells[0].text if threshold else None)
    yield from _sentences(blocks)


def _sentences(blocks):
    number = r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*"
    mass = r"(Mt|million tonnes|kt|tonnes|t)\b"
    grades = r"(ppm|%|kg/t)\s*(TREO|total rare earth oxides?|Nd2O3|Pr6O11|Dy2O3|Tb4O7)\b"
    for j,(box,text,_) in enumerate(blocks):
        raw=layout_text(text)
        if j+1<len(blocks):
            b,continuation,_=blocks[j+1]
            if abs(box[0]-b[0])<4 and -2<=b[1]-box[3]<=6 and not raw.endswith((".","!","?")):
                raw+=" "+layout_text(continuation)
        sentences=re.split(r"(?<=[.?!])\s+",raw)
        for i,sentence in enumerate(sentences):
            if not re.search(r"\b(?:mineral resources?|MRE|resource estimate|total contained rare earths)\b",sentence,re.I):
                continue
            quote=sentence
            for extra in sentences[i+1:i+3]:
                if not re.match(r"(?:A (?:mineral )?resource cut|The resource (?:has been|was) estimated)",extra,re.I):
                    break
                quote+=" "+extra
            for match in re.finditer(number+grades,sentence,re.I):
                if re.search(r"(?:cut[ -]?off|above|threshold)(?: grade)?(?: of| at| is| was|:)?\s*$",sentence[:match.start()],re.I):
                    continue
                species=match[3].lower()
                role="grade" if species.startswith(("treo","total")) else species+"_ppm"
                yield dict(kind="prose",role=role,value=match[1],unit=match[2],quote=quote,locator=(j,match.start()))
            for match in re.finditer(number+mass,sentence,re.I):
                tail=sentence[match.end():]
                if (re.match(r"\s+(?:of )?(?:contained )?(?:TREO|total rare earth oxide)",tail,re.I)
                    or (re.search(r"total contained rare earths of\s*$",sentence[:match.start()],re.I)
                        and re.match(r"\s*\(on a TREO basis\)",tail,re.I))):
                    role="contained_treo_kt"
                elif re.match(r"\s*(?:at|@|grading|of ore)\s",tail,re.I):
                    role="ore_mt"
                else:
                    continue
                yield dict(kind="prose",role=role,value=match[1],unit=match[2],quote=quote,locator=(j,match.start()))


def _reports(blocks):
    for j,(_,text,_) in enumerate(blocks):
        for sentence in re.split(r"(?<=[.!?])\s+",layout_text(text)):
            if not re.search(r"\bmineral resources?\b.{0,50}\breported at\b",sentence,re.I):
                continue
            values=[v for role,v in table_terms(sentence) if role=="cutoff"]
            if len(values)!=1:
                continue
            for number in re.findall(r"\bTable\s+(\d+)\b",sentence,re.I):
                yield dict(table=number,quote=sentence,block=j,**values[0])


def _report_match(candidate,proofs,identity):
    heading=candidate["caption"] or ""
    title=re.match(r"Table\s+(\d+)\b",heading,re.I)
    if not title or not re.search(r"cut[ -]?off.*TREO\s+ppm", " ".join(t[0] for t in candidate["tiers"]),re.I):
        return None
    matches=[w for w in proofs if w["table"]==title[1] and any(p.search(w["quote"]) for p in identity["names"])]
    if len(matches)!=1:
        return None
    proof=matches[0]
    if (proof.get("unit"),proof.get("analyte"),proof.get("amount"))==("ppm","TREO",candidate["threshold"]):
        return proof


def _compatibility(cell,identity,proofs):
    """Evaluate the physical question, without using a selected value, date or document."""
    table=cell["kind"]=="table"
    text=" ".join((cell.get("enclosing") or "",cell.get("caption") or "",cell["quote"]))
    if re.search(r"\b(?:ore reserves?|exploration targets?|concentrate|stockpile|sub[ -]?total|"
                 r"incremental|exchang[e]?able|throughput|annual production|high[- ]grade (?:subset|zone))\b",text,re.I):
        return "another scope or material"
    if table:
        label=cell.get("row_label") or ""
        if cell["role"] in {"grade","contained_treo_kt"} and incompatible_total_header(cell.get("header") or ""):
            return "different denominator or incomplete analyte"
        if len(label.split())>8 or re.match(r"^totals? (?:measured|indicated|inferred)\s*$",label,re.I):
            return "unscoped category or interleaved prose"
        if (cell.get("panel") or {}).get("partial"):
            return "explicit subset at different cutoff"
        if stub:=cell.get("scope_stub"):
            if not identity["limit"] or not pattern(identity["limit"]).search(stub[0]):
                return "different deposit row"
            text+=" "+stub[0]
        elif cell.get("threshold"):
            if not (proof:=_report_match(cell,proofs,identity)):
                return "no same-edition reported cutoff"
            cell["cutoff_witness"]=proof
            text+=" "+proof["quote"]
        elif not (re.search(r"\b(?:totals?|overall|combined|global|all)\b",label,re.I)
                  or cell.get("category")=="MEASURED_INDICATED_INFERRED_TOTAL"):
            return "component classification"
        if cell["table_kind"]=="NON_RESOURCE":
            return "different table purpose"
        if re.search(r"\b(?:open pit|underground|subtotal)\b",text,re.I):
            return "partial resource"
    if identity["limit"] and not pattern(identity["limit"]).search(text):
        return "registered scope not explicit"
    if not table and not re.search(r"\b(?:tonnes|Mt|kt|total|estimate|contained)\b",text,re.I):
        return "no aggregate statement"
    return None


def _recommendations(cells,identity,proofs,doc):
    ranked,seen=[],set()
    def panel(cell):
        return cell["sha"],cell["page"],str(cell.get("table_box")),cell.get("caption")
    total_rows={(panel(c),tuple(c["row_box"])) for c in cells
                if re.search(r"\btotals?\b",c.get("row_label") or "",re.I) and not (c.get("panel") or {}).get("partial")}
    totals=Counter(k for k,_ in total_rows)
    for rank,cell in enumerate(cells,1):
        cell.update(raw_rank=rank,version_day=doc[cell["sha"]].get("day"),scope_request=identity["name"])
        reason=_compatibility(cell,identity,proofs[cell["sha"]])
        key=cell["sha"],cell["page"],str(cell["locator"]),cell["role"]
        if not reason and cell["kind"]=="table" and totals[panel(cell)]>1:
            if not re.search(r"\b(?:overall|grand|global|combined|project)\b",cell.get("row_label") or "",re.I):
                reason="multiple undifferentiated totals"
        if reason or key in seen:
            cell["reason"]=reason or "duplicate physical cell"
            continue
        seen.add(key)
        text=(cell.get("caption") or "")+" "+cell["quote"]
        explicit=any(p.search(text) for p in identity["names"])
        summary=bool(re.search(r"\b(?:summary|total mineral resource|in[- ]situ)\b",text,re.I))
        priority=(not bool(cell.get("cutoff_witness")),not explicit,cell["kind"]!="table",not summary,
                  not bool(re.search(r"\b(?:total|all|global)\b",text,re.I)),cell["page_rank"],
                  cell["sha"],cell["page"],str(cell["locator"]))
        ranked.append((priority,cell))
    for rank,(_,cell) in enumerate(sorted(ranked,key=lambda pair:pair[0]),1):
        cell["rank"]=rank
        yield cell


def rank_pages(results,identities,docs,index,assets,*,audit=False):
    """Re-use a frozen page budget. Labels, old ranked cells and selected answers are never inputs."""
    from .table_geometry import open_table_geometry
    work=defaultdict(set)
    for (_,goal),methods in results.items():
        if goal!="study_maturity_ord":
            for pool in methods.values():
                for h,page in pool["pages"][:10]:
                    work[h].add(page)
    evidence,reported,printed={},{},{}
    for h,pages in sorted(work.items()):
        with open_table_geometry(assets.read(h),"pymupdf") as reader:
            for page in sorted(pages):
                blocks=layout_at(index,h,page)
                local=reader.page(page)
                if audit:
                    printed[h,page]=[dict(row_box=t.bbox,quote=t.text) for t in local]
                evidence[h,page]=list(_cells(reader,page,blocks,local))
                reported[h,page]=[dict(x,page=page) for x in _reports(blocks)]
    for (pid,goal),methods in results.items():
        if goal=="study_maturity_ord":
            continue
        for pool in methods.values():
            proofs=defaultdict(list)
            cells=[]
            for i,(h,p) in enumerate(pool["pages"][:10],1):
                proofs[h].extend(reported[h,p])
                cells.extend(dict(c,sha=h,page=p,page_rank=i) for c in evidence[h,p] if c["role"]==goal)
            ranked=list(_recommendations(cells,identities[pid],proofs,docs))
            pool["cells"]=ranked[:5]
            if audit:
                pool["trace"]=cells
                pool["printed"]=[printed[h,p] for h,p in pool["pages"][:10]]
    return results


def _unique(hits,n):
    return list(dict.fromkeys(hits))[:n]


def question_search(db,index,assets,questions,*,audit=False):
    """Two rankings on the same retrieval pool. Neither is a source for Store validation."""
    identities,docs = registry(db),editions(db)
    requests = {pid:{research_intent(q.format(scope=v["name"]),v) for q in questions}
                for pid,v in identities.items()}
    pools = _question_pages(index,identities,docs,requests)
    events = defaultdict(list)
    for e in discover(db,index):
        score = (not e["reason"],e["explicit"],e["registered"],e["completion"] or "")
        events[e["project_id"]].append((score,e))
    result = {}
    for pid,goals in requests.items():
        for goal in sorted(goals):
            modes = result[pid,goal] = {}
            for dimension,mode in enumerate(("ordered","structured")):
                if goal=="study_maturity_ord":
                    items = sorted(events[pid],key=lambda pair:pair[0],reverse=True) if dimension else events[pid]
                    pages = [(e["sha256"],e["page"]) for _,e in items]
                    cells = [dict(sha=e["sha256"],page=e["page"],quote=e["quote"],role=goal,
                                  value=e["completion"],unit=e["stage"],locator=e["block"])
                             for _,e in items if e["completion"]][:5]
                else:
                    items = sorted(pools[pid,goal],key=lambda r:(-r[dimension],r[2],r[3]))
                    pages = [(h,p) for _,_,h,p in items]
                    cells = []
                modes[mode] = dict(documents=_unique((h for h,_ in pages),5),pages=pages[:10],cells=cells)
    return rank_pages(result,identities,docs,index,assets,audit=audit)
