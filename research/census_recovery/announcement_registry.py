"""Source-local registrations for statement readers. Never widen a whole document's scope."""
from collections import defaultdict
from functools import lru_cache
import json
import re
from zoneinfo import ZoneInfo

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.sources import CAPTURE_SCHEMA, validate_capture_proof
from au_ree_v3.public_source_intake import RECEIPT_SCHEMA
from research.census_recovery.binding_review import named_subject

VERSION = "resource-announcement-links-v1"
SUBJECT = re.compile(r"(?i)\b(?:mineral resources?|MRE|JORC|resources? (?:at|estimate)|summary of .{1,55} resources?)\b")
EXCLUDE = re.compile(r"(?i)\b(?:peers?|benchmarks?|compar(?:ed|ison|ative)|other projects?|adjacent|neighbou?ring|"
                     r"nearby|analogues?|versus|vs|references|bibliography|competitors?|formerly|exploration targets?|ore reserves?)\b")
HEADING = re.compile(r"(?i)\b(?:projects?|deposits?|prospects?|minerals? resources?|resources?|MRE|ironstone|JORC)\b")
SEPARATOR = re.compile(r"(?i)^(?:table\s*\d|(?:figure|appendix|table|section|references|schedule|notes?)\b)")
TICKER = re.compile(r"\bASX\s*(?:[:|]|I|Code\s*:)\s*([A-Z0-9]{3,6})\b")
ORDINAL = re.compile(r"(?i)^(?:phase|area|stage|block|zone|pit)\s*\w+$")


def compact(text):
    return " ".join(text.split())


def witness(page, line, quote):
    return dict(page=page,line=line,quote=compact(quote))


def local_subject(lines, page, pos, aliases):
    """Nearest enclosing section only. Never cross pages, headings, or a second project."""
    for n in range(pos-1, max(-1,pos-13), -1):
        text = compact(lines[n])
        if not text:
            continue
        if SEPARATOR.search(text) or EXCLUDE.search(text) or re.search(r"(?i)\b(?:not|without|no|never)\b",text):
            break
        ids = named_subject(text, aliases)
        if len(ids)>1:
            break
        looks_like_heading = len(text)<=125 and not text.endswith((".", ";")) and HEADING.search(text)
        if looks_like_heading and len(ids)==1:
            prefix = text[:aliases[ids[0]].search(text).start()]
            if (re.fullmatch(r"(?:[0-9.]+\s*|[•-]\s*)?",prefix)
                    and not re.search(r"(?i)\d\s*(?:ppm|mt|kt)\b|\b(?:see|reports?|announced|near|previously|was|will|located|ppm|Mt)\b",text)):
                return ids, witness(page,n+1,text)
        if ids or (looks_like_heading and re.search(r"(?i)\b(?:projects?|deposits?|prospects?)\b",text)):
            break
    return [], None


def deposit_names(project):
    parent, sep, suffix = project.name.partition(" — ")
    if not sep or not suffix.lower().endswith("scope"):
        return None
    parent = re.sub(r"(?i)\s+Project$", "",parent)
    child = re.sub(r"(?i)\s+(?:(?:niobium[–-]ree |resource )?scope)$", "",suffix)
    if not child or child not in index_scope_aliases(project) or ORDINAL.fullmatch(child):
        return None
    return parent, child


def phrase(name):
    return re.compile(r"(?<!\w)"+re.escape(name)+r"(?!\w)",re.I)


def continued_deposit(lines, a, b, pg):
    """Allow one soft break inside an explicit child-to-parent relation, never a list."""
    for n, (left, right) in enumerate(zip(lines, lines[1:]), 1):
        if not (b.search(left) and a.search(right)) or a.search(left) or b.search(right):
            continue
        text = compact(left+" "+right)
        if (len(text)>210 or EXCLUDE.search(text) or SEPARATOR.search(left.strip())
                or SEPARATOR.search(right.strip()) or re.search(r"(?i)[,;:|•]|\.\s|\b(?:no|not|outside|unrelated)\b",text)):
            continue
        link = text[b.search(text).end():a.search(text).start()]
        if re.fullmatch(r"(?i) (?:deposit |prospect )?(?:is )?(?:part of|within|located at|located in) (?:the )?",link):
            return dict(**witness(pg,n,text),end=n+1)


def deposit_proof(pages, parent, child):
    """Require a printed link, not two names somewhere in the PDF."""
    a,b = phrase(parent),phrase(child)
    for pg,body in enumerate(pages,1):
        if not (a.search(body) and b.search(body)):
            continue
        for n,line in enumerate(body.splitlines(),1):
            q = compact(line)
            if (len(q)>210 or EXCLUDE.search(q) or not a.search(q) or not b.search(q)
                    or re.search(r"[.;]\s|\b(?:not|outside|formerly)\b",q,re.I)):
                continue
            # A portfolio list, map legend or shared proper noun is not a parent assertion.
            if SEPARATOR.search(q):
                continue
            left,right = sorted((a.search(q),b.search(q)),key=lambda x:x.start())
            join = q[left.end():right.start()]
            if (len(join)<=70 and not re.search(r"(?i)[,;]|\b(?:and|or|including)\b",join)
                    and re.search(r"(?i)\b(?:part of|within|located (?:at|in)|deposit at|project|at)\b|\s[-–—]\s",join)):
                return witness(pg,n,q)
        if proof := continued_deposit(body.splitlines(), a, b, pg):
            return proof
    return None


def continued_subject(lines, page, line, text, aliases, lane):
    """Keep the original caption coordinate. Require explicit grammar across an adjacent line."""
    if lane == "native" and line < len(lines) and re.search(r"(?i)\b(?:for|of|at|within)(?: the)?$", text):
        number = line+1
        extra = compact(lines[number-1])
        if not re.fullmatch(r"(?i)[\w &–-]{1,65} (?:deposit|prospect|project)\.?", extra):
            return [], None
    elif lane == "prose" and line>1 and re.match(r"(?i)(?:the )?(?:JORC )?(?:mineral resource|MRE)\b",text):
        number = line-1
        extra = compact(lines[number-1])
        if not re.fullmatch(r"(?i)[\w &–-]{1,65} (?:project|deposit|prospect) (?:has|hosts|reports|contains)(?: an?| the)?",extra):
            return [], None
    else:
        return [], None
    if EXCLUDE.search(extra) or SEPARATOR.search(extra) or re.search(r"(?i)\b(?:not|and|or|from|outside)\b",extra):
        return [], None
    ids = named_subject(extra,aliases)
    if len(ids)==1 and aliases[ids[0]].match(extra):
        return ids, witness(page,number,extra)
    return [], None


def anchor(row, lines, aliases, titles):
    """Resolve native table coordinates, layout titles or literal prose against this page."""
    lane, pg = row["lane"], row["page"]
    if lane=="native":
        match = re.search(r"caption (\d+)$",row["locator"])
        line = int(match[1]) if match else row.get("caption",0)
        if not (0 < line <= len(lines) and 0 < row["line"] <= len(lines)):
            return None
        text = compact(lines[line-1])
        if compact(row["title"])!=text or compact(lines[row["line"]-1])!=compact(row["quote"]):
            return None
        a,b = sorted([line,row["line"]])
        if any(SEPARATOR.search(q.strip()) or EXCLUDE.search(q) for q in lines[a:b-1]):
            return None
    elif lane=="layout":
        quotes = {compact(t["quote"]) for t in titles if SUBJECT.search(t["quote"])}
        matches = [(i,compact(s)) for i,s in enumerate(lines,1) if compact(s) in quotes]
        if len(matches)!=1 or len(quotes)!=1:
            return None
        line,text = matches[0]
    else:
        line = row["line"]
        if not (0 < line <= row["end"] <= len(lines)):
            return None
        text = compact(" ".join(lines[line-1:row["end"]]))
        if text!=compact(row["quote"]) or row.get("issue") in {"separate statements","unconfirmed resource context"}:
            return None
    if EXCLUDE.search(text) or not SUBJECT.search(text):
        return None
    ids = named_subject(text,aliases)
    section = None
    if not ids:
        ids, section = continued_subject(lines,pg,line,text,aliases,lane)
        if not ids and lane=="native" and line<len(lines) and named_subject(lines[line], aliases):
            return None
        if not ids:
            ids, section = local_subject(lines,pg,line-1,aliases)
    if len(ids)!=1 or (row.get("subjects") and row["subjects"]!=ids):
        return None
    return ids[0],witness(pg,line,text),section


def issuer_proof(target, origins, pages, registry):
    """Require the target's issuer on the original or a common registered code with a named issuer."""
    project = registry[target]
    ticker = project.listing_code
    if not ticker:
        return None
    related = [registry[p] for p in sorted(origins) if p in registry and registry[p].listing_code==ticker]
    issuers = related+[project]
    if not related:
        # A differently named operator in the registry still needs the exact issuer
        # name in the document AND its ticker on the cover.
        issuers += [registry[p] for p in sorted(registry) if registry[p].listing_code==ticker and p!=target]
    head = "\n".join(pages[:3])
    codes = set(TICKER.findall(head))
    if codes and codes!={ticker}:
        return None
    if not related and ticker not in codes:
        return None
    for issuer in issuers:
        if not issuer.developer or len(issuer.developer)<4:
            continue
        match = phrase(re.sub(r"(?i)\s+(?:limited|ltd)\.?$", "",issuer.developer))
        for pg,body in enumerate(pages,1):
            if not match.search(body):
                continue
            for n,line in enumerate(body.splitlines(),1):
                if match.search(line) and not EXCLUDE.search(line):
                    return dict(**witness(pg,n,line),code=ticker,issuer_project=issuer.project_id)
    return None


class AnnouncementRegistry:
    """Attach one immutable association per exact row. Candidate links confer no other field rights."""
    def __init__(self, survey, projects, aliases, cutoff, intake=None):
        self.survey, self.projects, self.aliases = survey,projects,aliases
        self.cutoff, self.intake = cutoff, intake
        self.failed = {}
        self.by_row = {}
        self.by_source = defaultdict(dict)
        self.issuer = lru_cache(None)(self._issuer)
        self.parent = lru_cache(None)(self._parent)
        self.clock = lru_cache(None)(self._clock)

    def _issuer(self, target, h, origins):
        return issuer_proof(target,origins,self.survey.pages(h),self.projects)

    def _parent(self, h, parent, child):
        return deposit_proof(self.survey.pages(h),parent,child)

    def _clock(self, h, ref):
        ed = next(e for e in self.survey.editions[h] if e["receipt_sha256"]==ref)
        td = TemporalDecision(**ed["temporal_decision"])
        if (ed["sha256"]!=h or td.source_sha256!=h or td.cutoff>self.cutoff
                or not publication_bound(td,self.cutoff)):
            return None
        raw = json.loads(self.survey.cas.read(ref))
        if raw.get("schema")==RECEIPT_SCHEMA and self.intake:
            pin = dict(url=ed["url"],source_sha256=h,intake_sha256=ref)
            checked = self.intake(self.survey.cas,pin,td.cutoff)
            if (checked["temporal_decision"]["decision_id"]==td.decision_id
                    and checked["sha256"]==h and checked["receipt_sha256"]==ref):
                return td.decision_id
            return None
        if raw.get("schema")!=CAPTURE_SCHEMA or ed.get("integrity")!="EXACT_SHA":
            return None
        if set(ed["project_ids"])!=set(raw["project_ids"]):
            return None
        validate_capture_proof(self.survey.cas,ref,h,ZoneInfo("Asia/Taipei"))
        return td.decision_id

    def register(self, row, titles=()):
        key = row["id"]
        previous = self.by_row.pop(key, None)
        if previous:
            self.by_source[previous["sha256"]].pop(previous["id"])
        self.failed[key] = "no unique local statement heading"
        h, pg = row["sha256"],row["page"]
        pages = self.survey.pages(h)
        if not 0 < pg <= len(pages) or row["lane"] not in {"native","layout","prose"}:
            return None
        located = anchor(row,pages[pg-1].splitlines(),self.aliases,titles)
        if not located:
            return None
        target, title, section = located
        project = self.projects[target]
        if row["lane"]=="native":
            lines = pages[pg-1].splitlines()
            a,b = sorted((title["line"], row["line"]))
            interior = compact(" ".join(lines[a-1:b]))
            if set(named_subject(interior,self.aliases)) - {target}:
                self.failed[key] = "conflicting names within panel"
                return None
        parent = None
        narrow = deposit_names(project)
        if narrow:
            self.failed[key] = "deposit and parent not explicitly linked"
            if not phrase(narrow[1]).search((section or title)["quote"]):
                return None
            parent = self.parent(h,*narrow)
        self.failed[key] = "receipt or clock not reverified"
        for ed in sorted(self.survey.editions[h], key=lambda e:(
                target not in e["project_ids"],not e["temporal_decision"].get("publication_date"),
                e["receipt_sha256"])):
            ref = ed["receipt_sha256"]
            try:
                clock = self.clock(h,ref)
            except (ValueError, KeyError, OSError):
                continue
            if not clock:
                continue
            origins = tuple(sorted(ed["project_ids"]))
            if narrow and not parent:
                # A registered target can identify its own printed deposit. Never
                # extend that registration to a new project without parent evidence.
                if target not in origins:
                    self.failed[key] = "deposit and parent not explicitly linked"
                    continue
            issuer = None if target in origins else self.issuer(target,h,origins)
            if target not in origins and not issuer:
                self.failed[key] = "unconfirmed or conflicting issuer"
                continue
            link = dict(schema=VERSION,sha256=h,receipt=ref,project=target,origins=origins,
                        page=pg,line=row["line"],lane=row["lane"],title=title,section=section,
                        parent=parent,issuer=issuer,temporal=clock,cutoff=self.cutoff,
                        evidence=row["id"],transfer_allowed=False)
            link["id"] = digest(as_json(link))
            self.failed.pop(key,None)
            self.by_row[key] = link
            self.by_source[h][link["id"]] = link
            return link
        return None

    def target_edition(self, link):
        """Return only the original, and only when the exact association was re-derived."""
        if link != self.by_row.get(link["evidence"]) or link["id"]!=digest(as_json(
                {k:v for k,v in link.items() if k!="id"})):
            raise ValueError("altered project link")
        return next(e for e in self.survey.editions[link["sha256"]] if e["receipt_sha256"]==link["receipt"])


def registration_audit(rows, layouts, registry):
    """One disposition per original reading, even without an eligible association."""
    titles = {p["panel"]:p["titles"] for page in layouts for p in page["panels"]}
    for row in rows:
        link = registry.register(row,titles.get(row.get("panel"),()))
        row["registration"] = link
        row["registration_issue"] = registry.failed.get(row["id"])


def read_located(registry, records):
    """Use the same class, measurement, material and witness checks as the Census native reader."""
    from au_ree_v3.census_display_recovery import native_resource_facts
    from au_ree_v3.census_display_standard import entry
    from au_ree_v3.native_table_discovery import discover_page_rows
    from research.census_recovery.binding_review import native_panel, native_review
    from research.census_recovery.resource_feedback import routed_options

    first = records[0]
    h, pg, pid = first["sha256"],first["page"],first["project"]
    ed = registry.target_edition(first)
    survey = registry.survey
    doc = survey.document(h)
    links = {}
    for link in records:
        if (link["sha256"],link["page"],link["project"])!=(h,pg,pid) or registry.target_edition(link)!=ed:
            raise ValueError("mixed statement routes")
        links[pg,link["title"]["line"],link["line"]] = link
    native = discover_page_rows(doc,page=pg,include_classified=True)
    native = [r for r in native if (pg,r.caption_line,r.row_line) in links]
    rows, held = native_panel(native,doc.pages)
    checks,options = [],defaultdict(list)
    td = TemporalDecision(**ed["temporal_decision"])
    for f,value,proof,meta in native_resource_facts(
            registry.projects[pid],ed,survey,td,discovered_rows=rows,row_checks=checks,registrations=links):
        if proof["sha256"]==h and proof["page"]==pg and survey.witness(h,pg,proof["quote"]):
            options[f].append(entry(value,"AS_REPORTED_RESOURCE",proof,**meta))
    found = list(native_review(pid,h,doc,[*zip(rows,checks,strict=True),*held],registry.aliases))
    for row in found:
        link = links[pg,row["caption"],row["line"]]
        row["association"] = link
        if not row["subjects"] and link["section"]:
            row["subjects"] = [pid]
        if row["subjects"] != [pid]:
            raise ValueError("native subject drift")
    results = dict(review=found,options=options)
    selected = routed_options(results,{r["keys"]["row"] for r in found},pid,h,td.decision_id,survey)
    return dict(review=found,options=selected)


def grouped(links):
    batches = defaultdict(dict)
    for link in links:
        if link["lane"]=="native":
            key = link["project"],link["sha256"],link["receipt"],link["page"]
            batches[key].setdefault((link["title"]["line"],link["line"]),link)
    for _,group in sorted(batches.items()):
        yield [group[key] for key in sorted(group)]


def supplemental_rows(rows, registry, jobs, rules, batches):
    """Re-enter the existing selection queue for exact local bindings only."""
    from research.census_recovery.resource_feedback import queue_options
    from research.census_recovery.binding_review import identity

    links = []
    for row in rows:
        if row["lane"]!="table":
            continue
        record = dict(row,lane="native")
        link = registry.register(record)
        if link and (link["project"]!=row["project"] or row["issue"]=="PROJECT_SCOPE_UNBOUND"):
            links.append(link)
    for group in grouped(links):
        pid,h = group[0]["project"],group[0]["sha256"]
        params = [pid,registry.target_edition(group[0]),rules["table"],rules["feedback"],group]
        data,ref = jobs.run("announcement",params,lambda:read_located(registry,group))
        if pid in batches:
            batch = batches[pid]
            queue_options(batch["fields"],batch["readings"],data["options"],ref)
        for n,row in enumerate(data["review"]):
            yield dict(row,project=pid,sha256=h,lane="announcement",ref=ref,id=identity(ref,n),
                       temporal_decision=row["association"]["temporal"],relation="scoped announcement",
                       locator=f"PDF page {row['page']}, line {row['line']}")


def documentary_subjects(text, patterns, registrations, projects):
    """Separate a registered project, an issuer's related project and a mere name hit."""
    result = {}
    owners = {projects[pid].listing_code for pid in registrations if pid in projects}
    for pid in named_subject(text, patterns):
        ticker = projects[pid].listing_code
        if pid in registrations:
            result[pid] = "registered"
        elif ticker and ticker in owners:
            result[pid] = "same issuer"
        elif ticker and owners - {None, ""}:
            result[pid] = "other issuer"
        else:
            result[pid] = "name only"
    return result


def search_aliases(projects, patterns):
    """A unique leading alphanumeric deposit code is a discovery alias, never a scope claim."""
    codes = defaultdict(list)
    for pid, project in projects.items():
        hit = re.match(r"([A-Z]{2,}[0-9]{2,})\b", project.name)
        if hit:
            codes[hit[1]].append(pid)
    result = dict(patterns)
    for code, ids in codes.items():
        if len(ids) == 1:
            pid, = ids
            result[pid] = re.compile(patterns[pid].pattern + rf"|\b{re.escape(code)}\b", re.I)
    return result
