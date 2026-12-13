"""Follow issuer and exchange catalogues for open Census fields, retaining every route."""
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
import re
from types import SimpleNamespace
from urllib.parse import urljoin, urlsplit, urldefrag, unquote
from zoneinfo import ZoneInfo

from .migration.project_registry import ISSUER_DISTRIBUTION_HOSTS
from .issuer_publication import index_url, recent_index_url, parse_recent_index
from .source_link_discovery import html_anchors
from .sources import capture_edition, fetch_public, public_responses, is_public_https_url

TOPICS = {
    "estimate": r"mineral.resources?|resource.estimat|maiden.resource|resource.upgrade|JORC|reserves.and.resources|rare.earth|TREO|REEs?\b",
    "development": r"scoping|feasibility|DFS\b|PFS\b|metallurg|first.production|production.target|development.update",
    "identity": r"annual.report|quarterly.activities|tenements?|mineralisation|exploration.results|drilling.results",
}
NAV = re.compile(r"project|investor|announcement|reports?|presentations?|resources?|operations?|publication|results",re.I)
SYMBOL = re.compile(r"[A-Z0-9]{3,5}")
ZONE = ZoneInfo("Asia/Taipei")


def _topics(project):
    fields = {f for f,c in project["cells"].items() if c["status"] not in {"PRESENT","NOT_APPLICABLE"}}
    return sorted(name for name,match in {
        "estimate": any(f.startswith(("el_","mi_","inf_","mre_")) or f in ("ndpr","hree_dytb","magnet_reo","elements_reported") for f in fields),
        "development": fields.intersection({"latest_study","development_stage","product","forecast_annual_output","planned_start"}),
        "identity": fields-{"latest_study","development_stage","product","forecast_annual_output","planned_start"},
    }.items() if match)


def _routes(root, board, missing):
    for project in board["projects"]:
        if not _topics(project):
            continue
        pid = project["project_id"]
        for site in project["cells"]["issuer_website"]["entries"]:
            yield site["value"], [pid], "issuer", ""
        for issuer in project["cells"]["listing"]["entries"]:
            code=issuer["value"]
            if SYMBOL.fullmatch(code):
                yield recent_index_url(code),[pid],"exchange",code
    cfg=root/"config/research_profiles"
    for row in json.loads((cfg/"jorc_publisher_catalogues_v1.json").read_bytes())["entries"]:
        yield row["url"], row["catalogue"]["project_ids"], "issuer", ""
    for seed in json.loads((cfg/"source_seeds_2026-11-28.json").read_bytes())["seed_urls"]:
        if seed["kind"]=="pdf" and seed["channel"] in {"OFFICIAL_EXCHANGE","OFFICIAL_GOVERNMENT","ISSUER_DISTRIBUTION"}:
            yield seed["url"],seed["project_ids"],"pdf",""
    for row in missing:
        for url in row["urls"]:
            if urlsplit(url).path.lower().endswith(".pdf") or "/file/" in url:
                yield url,sorted({i for i,_ in row["cells"]}),"pdf",""


def _published_pdfs(body, topics):
    """Read embedded, public announcement records, never execute page scripts."""
    raw=body.decode("utf-8","replace")
    for hit in re.finditer(r'"pdfUrl"\s*:\s*"(https://[^"\\]+)"',raw):
        link=hit[1]
        if not is_public_https_url(link) or urlsplit(link).hostname not in ISSUER_DISTRIBUTION_HOSTS:
            continue
        start=raw.rfind("{",max(0,hit.start()-3000),hit.start())
        if start<0:
            continue
        try:
            item,_=json.JSONDecoder().raw_decode(raw,start)
        except ValueError:
            continue
        title=str(item.get("header") or item.get("slug") or "")
        if item.get("pdfUrl")==link and topics.search(title):
            yield link,"pdf",title,str(item.get("postedAt") or "")


def _child_links(record, body, topics):
    url=record["url"]
    if record["role"]=="exchange":
        for title,instant,link in parse_recent_index(body,record["code"]):
            if topics.search(title):
                yield link,"pdf",title,instant.isoformat()
    elif record["role"]=="issuer":
        yield from _published_pdfs(body,topics)
        for href,text in html_anchors(body,record["final"],"a[href]"):
            link=urldefrag(urljoin(record["final"],href))[0]
            if not is_public_https_url(link):
                continue
            destination=urlsplit(link)
            if (destination.hostname!=urlsplit(record["final"]).hostname
                    and destination.hostname not in ISSUER_DISTRIBUTION_HOSTS | {"announcements.asx.com.au"}):
                continue
            title=text+" "+unquote(destination.path.rsplit("/",1)[-1])
            if destination.path.lower().endswith(".pdf") and topics.search(title):
                yield link,"pdf",text,""
            elif destination.hostname==urlsplit(url).hostname and not destination.query and NAV.search(title) and not re.search(r"\.\w{2,5}$",destination.path):
                yield link,"issuer",text,""


def _seed(record):
    key="catalogue-"+sha256(record["url"].encode()).hexdigest()[:24]
    return dict(url=record["url"],source_key=key,source_keys=[key],references=record["parents"],
                kind="pdf",historical_sha256=[],project_ids=record["projects"])


def _focused_routes(board, archived, store):
    """Use a broad official index and previously captured issuer pages for projects without a bound MRE."""
    from .issuer_status import index_scope_aliases
    targets = {}
    for project in board["projects"]:
        if project["cells"]["mre_scope"]["entries"]:
            continue
        pid = project["project_id"]
        aliases = index_scope_aliases(SimpleNamespace(name=project["name"]))
        terms = [re.escape(n) for n in aliases if len(n)>=4]
        terms.extend([r"mineral resources? (?:estimate|update|statement)",r"maiden (?:JORC |REE )?resource",
                      r"rare.earth|quarterly.activities|annual.report", r"\b(?:MRE|TREO|REE)\b"])
        targets[pid] = re.compile(r"(?<!\w)(?:"+"|".join(terms)+r")(?!\w)",re.I)
        for x in project["cells"]["listing"]["entries"]:
            if SYMBOL.fullmatch(x["value"]):
                yield index_url(x["value"]),[pid],"exchange",x["value"]
    for row in archived["routes"]:
        ids=sorted(set(row["projects"]).intersection(targets))
        if not ids or row["status"]!="FETCHED":
            continue
        if row["role"]=="pdf":
            continue
        for i in ids:
            try:
                for link,role,text,instant in _child_links(row,store.read(row["sha256"]),targets[i]):
                    if role=="pdf":
                        yield link,[i],role,"",row["sha256"],text,instant
            except (ValueError,TypeError,KeyError,UnicodeError,AttributeError):
                continue


def discover_for_gaps(root, board, missing, sources, store, *, fetcher=fetch_public, depth=2, previous=None):
    """Deduplicate routes before each wave. Discovery alone never associates a PDF with an estimate."""
    demands={p["project_id"]:_topics(p) for p in board["projects"]}
    prior=store.prior_captures()
    known=defaultdict(list)
    for values in prior.values():
        for ref,receipt in values:
            known[receipt["sha256"]].append((ref,receipt))
    restricted, work, seen = {}, {}, {r["url"] for r in sources["editions"]}
    log, editions = [], []
    def enqueue(url, ids, role, code="", parent="", title="", instant=""):
        if not is_public_https_url(url) or url in seen or len(url)>2048:
            return
        ids=[i for i in ids if demands.get(i)]
        if not ids:
            return
        item=work.setdefault(url,dict(url=url,projects=[],role=role,code=code,parents=[],title=title[:400],instant=instant))
        item["projects"]=sorted(set(item["projects"]+ids))
        if parent and parent not in item["parents"]:
            item["parents"].append(parent)

    routes=_routes(root,board,missing)
    if previous:
        archived=json.loads(store.read(previous))
        seen.update(x["url"] for x in archived["routes"])
        for x in archived["routes"]:
            if x["status"] in {"HOST_RESTRICTED_AFTER_RESPONSE","TERMS_CONFIRMATION_REQUIRED","HTTP_403"}:
                restricted[urlsplit(x["url"]).hostname]=x["status"]
        routes=_focused_routes(board,archived,store)
    for route in routes:
        enqueue(*route)
    for level in range(depth+2):
        batch=sorted(work.values(),key=lambda r:(r["role"]=="pdf",r["url"]))
        if not batch:
            break
        work.clear()
        seen.update(r["url"] for r in batch)
        stream=public_responses(batch,"GET",8,15,40*1024*1024,fetcher,restricted_hosts=restricted)
        for record,response in zip(batch,stream,strict=True):
            record.update(depth=level,status=response.status,final=response.final_url,at=response.at)
            log.append(record)
            if response.status!="FETCHED":
                continue
            record["sha256"]=store.put(response.payload)
            if record["role"]=="pdf":
                profile=SimpleNamespace(timezone=ZONE,research_cutoff=datetime.fromisoformat(response.at).astimezone(ZONE).date())
                event, edition=capture_edition(_seed(record),response,store,profile,prior,known)
                record["status"]=event["status"]
                if edition:
                    editions.append(edition)
                continue
            if previous:
                patterns=[re.escape(p["name"].split(" — ")[0].split(" Project")[0].split(" REE")[0])
                          for p in board["projects"] if p["project_id"] in record["projects"]]
                topics=re.compile("|".join(patterns+[r"mineral resources? (?:estimate|update|statement)|maiden (?:JORC |REE )?resource|rare.earth|\b(?:MRE|TREO|REE)\b"]),re.I)
            else:
                topics=re.compile("|".join(TOPICS[t] for i in record["projects"] for t in demands[i]),re.I)
            try:
                for link,role,text,instant in _child_links(record,response.payload,topics):
                    if role=="pdf" or level<depth:
                        enqueue(link,record["projects"],role,parent=record["sha256"],title=text,instant=instant)
            except (ValueError,TypeError,KeyError,AttributeError,UnicodeError) as exc:
                record["parse_error"]=type(exc).__name__
    return dict(schema="census-discovery-v1",parent=board["candidate_id"],depth=depth,demands=demands,
                routes=log,editions=editions,previous=previous,previous_parent=archived["parent"] if previous else None)


def _transcripts(completion,store):
    from .sources import IntegrityError
    pin=completion["discovery_sha256"]
    expected=completion["parent"]
    seen=set()
    while pin:
        if pin in seen:
            raise IntegrityError("Repeated discovery transcript")
        log=json.loads(store.read(pin))
        if log.get("schema")!="census-discovery-v1" or log["parent"]!=expected:
            raise IntegrityError("Unrelated discovery transcript")
        if not seen and log.get("previous")!=completion.get("previous_discovery_sha256"):
            raise IntegrityError("Discovery predecessor changed")
        seen.add(pin)
        yield pin,log
        pin=log.get("previous")
        expected=log.get("previous_parent") or completion.get("previous_parent")


def _verified_routes(log,store):
    from .sources import IntegrityError
    routes={r["url"]:r for r in log["routes"]}
    if len(routes)!=len(log["routes"]):
        raise IntegrityError("Duplicated discovery route")
    for route in routes.values():
        if route.get("sha256"):
            store.read(route["sha256"])
    for e in log["editions"]:
        route=routes[e["url"]]
        if route["sha256"]!=e["sha256"] or route["projects"]!=e["project_ids"] or e["kind"]!="pdf":
            raise IntegrityError("Catalogue identity mismatch")
        yield e


def eligible_discoveries(completion,registry,store,existing,cutoff):
    """Authenticate the original capture before narrowing the downstream project view."""
    from .census_input_diagnosis import CensusSourceSurvey
    from .issuer_status import discover_named_project_witnesses
    from .source_inventory import CheckedSourceBody, verify_source_edition
    from .sources import IntegrityError
    captures=[(pin,e) for pin,log in _transcripts(completion,store) for e in _verified_routes(log,store)]
    survey=CensusSourceSurvey([e for _,e in captures],store.root,research_timezone=ZONE)
    decisions=completion["catalogue_checks"]=[]
    registered=set()
    for pin,e in captures:
        h=e["sha256"]
        row=verify_source_edition(e,CheckedSourceBody(store,h,store.read(h)),cutoff,ZONE)
        if not row.get("decision_id"):
            raise IntegrityError("Unverified discovery capture")
        check=dict(sha256=h,receipt=e["receipt_sha256"],catalogue=pin,duplicate_bytes=h in existing,
                   status="unbound",temporal=row,requested=e["project_ids"])
        decisions.append(check)
        doc=survey.document(h)
        if not doc:
            check["status"]="unreadable"
            continue
        witnesses={i:next(discover_named_project_witnesses(doc,e["source_key"],registry[i]),None)
                   for i in e["project_ids"]}
        check["witnesses"]={k:v for k,v in witnesses.items() if v}
        if not check["witnesses"]:
            continue
        if check["receipt"] in registered:
            check["status"]="duplicate"
            continue
        registered.add(check["receipt"])
        check["status"]="registered"
        existing.add(h)
        yield e


# Public entry points for evidence-bound Census readback.
child_links = _child_links
discovery_seed = _seed
discovery_topics = _topics
