"""Re-open issuer evidence and issue immutable internal study selections, never a publication."""
from collections import defaultdict
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from . import evidence_discovery as discovery
from . import component_derivations as components, oxide_derivations as oxides, derivations
from .contracts import (AcceptedResearchValue, ContractViolation, Entity, NormalizedObservation, RawObservation,
                        ResearchRelease, ResourceScope, Source, ValidatedObservation)
from .contracts.milestone import EVIDENCE, STAGES, calendar, dated_claim, milestone
from .contracts.temporal import TEMPORAL_POLICY_VERSION, evaluate_temporal
from .development import bind_native_quote, read_milestone_evidence
from .documents import DocumentCache, DocumentError
from .fresh_decision import POLICY_V4, policy_sha256
from .fresh_observations import bind_source_plan, selection_proof_ids
from .observations import digest
from .research_graph import insert
from .research_inputs import checked_research_inputs
from .resource_context import Measurement
from .resource_policy import RELEASE_PIN, RESOURCE_POLICY_V4_SHA256
from .resource_selection import propose_selections
from .resource_sources import ResourceSourceReader, plan_source_editions
from .sources import ContentStore, IntegrityError, validate_capture_proof
from .store import Store

CONFIG = Path(__file__).resolve().parents[2]/"config"
BINDINGS = "cbdae4552ef7e0b6a4d0da013e76e661a81c350f692f30cdaaff4a961d33c0a5"
EVENTS = "174b536c6a018b17fcdc094243bacb94f27c4251df14fcae4d22f054a2949cd0"
LOCATORS = "c42ada969452756d2dae9aaf01005113fd3cf0377d94153b857494fe665282af"
RULE = "issuer-dated-event-v2"
EVENT_POLICY = "683e00a63baa538f979a5e02ed7e76fd9b890596afac8d060e4376cac9ffc608"
ZONE = ZoneInfo("Asia/Taipei")


def pinned(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest()!=expected:
        raise ContractViolation(f"unexpected study input {path.name}")
    return json.loads(data)


@dataclass(frozen=True)
class Event:
    source: Source
    scope: ResourceScope
    anchors: tuple
    measurement: Measurement
    content: bytes


def cover_publication(text, issuer):
    """Prefer a dated exchange heading. A cited notice is not a publication header."""
    day = r"(\d{1,2} [a-z]+ 20\d\d)\b"
    headings = list(re.finditer(r"\b(?:ASX|RNS) (?:announcement|release)[: -]+"+day,text,re.I))
    if not issuer or issuer.casefold() not in text.casefold() or len(headings)>1:
        raise ValueError("issuer or unambiguous dated cover missing")
    if headings:
        hit = headings[0]
        if re.search(r"\b(?:see|refer(?: to)?|previous|prior|per|our|from|in|the)\s*$",
                     text[:hit.start()],re.I):
            raise ValueError("cited publication")
    else:
        header = list(re.finditer(r"\b"+day,text[:300],re.I))
        if len(header)!=1:
            raise ValueError("dated cover missing")
        hit = header[0]
    if not calendar(hit[1]):
        raise ValueError("invalid publication date")
    quote = text[:hit.end()] if hit.end()<=300 else hit[0]
    return dict(date_token=hit[1],page=1,quote=quote)


def _additional(binding, pdf, key, name):
    """Locators carry no score or date. Bind the issuer, verb, dated event and mine in one edition."""
    def view(p):
        return " ".join(pdf.locate(p).text.split())
    page, target = binding["page"],binding["scope_page"]
    intro = view(1)
    fragment = binding["phrase"]
    body = view(page)
    if body.count(fragment)!=1 or binding["scope_hint"] not in body:
        raise ValueError("ambiguous event location")
    text = body[body.index(fragment):][:190]
    claim, token = dated_claim(text)
    proof = binding["corroboration"]
    witness = view(target)
    if witness.count(proof)!=1:
        raise ValueError("scope outside report")
    start = witness.index(proof)
    extra = bind_native_quote(pdf,key,target,witness[start:start+85],"scope in same issuer study")
    publication = cover_publication(intro,binding["issuer"])
    if "Mining operations" in claim and not re.search(
            rf"mine and concentrator since {re.escape(token)}\b",extra.quote,re.I):
        raise ValueError("production not corroborated by actual mine and mill operation")
    context = binding["scope_hint"]
    return dict(binding,quote=claim,scope_quote=context,scope_context=claim,scope=name,
                publication=publication,
                event_date_token=token),extra


def _typed(binding, edition, content, pdf, proof, cutoff, rules, extra):
    key,sha = edition["source_key"],edition["sha256"]
    found = milestone(binding["quote"])
    if not found or found[1]!=binding.get("event_date_token") or found[0]!=binding.get("stage",found[0]):
        raise ValueError("no explicit completed or attained event with its own date")
    stage,token,state = found
    if not binding.get("publication") or binding.get("event_date_role"):
        raise ValueError("publication is not a completion date")
    # The shadow reader continues to handle historical statements. A verified
    # mine and concentrator start is a production event, not a study completion.
    if stage=="Production" and extra:
        anchors = [bind_native_quote(pdf,key,binding["page"],binding["quote"],"DEVELOPMENT_STAGE_CLAIM"),
                   bind_native_quote(pdf,key,binding["page"],binding["scope_quote"],"DEVELOPMENT_PROJECT_SCOPE"),
                   bind_native_quote(pdf,key,1,binding["publication"]["quote"],"DEVELOPMENT_PUBLICATION_DATE")]
    else:
        review = read_milestone_evidence(dict(binding,stage=stage),edition,pdf,(proof,),cutoff)
        if review[0]!=state:
            raise ValueError("inconsistent completion language")
        anchors = review[6]
    anchors = tuple(anchors+([extra] if extra else []))
    return _issue_event(binding,edition,content,proof,cutoff,rules,anchors,found)


def _issue_event(binding,edition,content,proof,cutoff,rules,anchors,found):
    key,sha = edition["source_key"],edition["sha256"]
    stage,token,state = found
    claim,context = anchors[:2]
    pub = next(a for a in anchors if a.role in ("DEVELOPMENT_PUBLICATION_DATE","ASX_DATED_EDITION_PATH"))
    literal = binding["publication"]["date_token"]
    published = calendar(literal)
    event = calendar(token)
    if not published or event>published:
        raise ValueError("event after publication or no dated issuer cover")
    source = Source(source_key=key,sha256=sha,url=edition["url"],kind="pdf",source_version=sha,
                    publication_date=published,acquired_at=edition["acquired_at"],original_path="objects/"+sha)
    decision = evaluate_temporal(source_sha256=sha,cutoff=cutoff,observation_role="HISTORICAL_EVENT",
                                 publication_date=published,reported_publication_date=published,
                                 acquired_at=source.acquired_at,event_date=event,evidence=(proof,))
    if decision.status!="ELIGIBLE":
        raise ValueError(decision.reason)
    pid,label = binding["project_id"],binding["scope"]
    scope = ResourceScope(scope_id=digest([RULE,pid,label]),project_id=pid,name=label)
    oid = digest([RULE,scope.scope_id,claim.anchor_id])
    basis = next(k for k,v in EVIDENCE.items() if v==stage)
    raw = RawObservation(observation_id=oid,project_id=pid,scope_id=scope.scope_id,source_key=key,source_sha=sha,
          anchor_id=claim.anchor_id,variable="study_maturity_ord",quantity_kind="DEVELOPMENT_MILESTONE",
          raw_value=claim.quote,raw_unit=None,status="REPORTED",transform_version=RULE,
          event_date=event,reported_publication_date=published,acquisition_date=source.acquired_at,
          observation_role="HISTORICAL_EVENT",original_payload=dict(stage=stage,claim_state=state,
          evidence_basis=basis,event_date_token=token,scope_label=label,scope_anchor_id=context.anchor_id,
          publication_anchor_id=pub.anchor_id,publication_token=literal,receipt=binding["receipt_sha256"],
          **({"official_edition":pub.quote} if pub.page is None else {})))
    number = str(STAGES.index(stage)+1)
    norm = NormalizedObservation(candidate_id=digest([RULE,oid,number]),observation_id=oid,value=number,
                                 unit="ordinal",material_basis=None,chemical_basis=None,transform_version=RULE)
    ids = tuple(a.anchor_id for a in anchors)
    validation = ValidatedObservation(validation_id=digest([rules,norm.candidate_id,ids,decision.decision_id]),
                      candidate_id=norm.candidate_id,cutoff=cutoff,rules_sha=rules,comparable=True,outcome="VALIDATED",
                      temporal_decision_id=decision.decision_id,temporal_evidence=(proof,),
                      reason=RULE,evidence_anchor_ids=ids)
    return Event(source,scope,anchors,Measurement(raw,norm,claim,validation),content)


def _read_event(item, names, assets, cache, cutoff, rules):
    pid,sha,receipt = (item[k] for k in ("project_id","source_sha256","receipt_sha256"))
    name = names[pid]
    proof = validate_capture_proof(assets,receipt,sha,ZONE)
    captured = json.loads(assets.read(receipt))
    if pid not in captured["project_ids"] or urlparse(captured["requested_url"]).hostname not in {
            "announcements.asx.com.au","wcsecure.weblink.com.au","asx.api.markitdigital.com"}:
        raise ValueError("issuer role or project capture not verified")
    limits = set(re.findall(r"\b(?:MIN|RL|EL)\d+\b",name))
    if limits and not limits.intersection(re.findall(r"\b(?:MIN|RL|EL)\d+\b", item.get("scope",""))):
        raise ValueError("tenement outside registered project")
    content = assets.read(sha)
    pdf = cache.pdf(content,sha)
    key = "issuer-"+receipt
    edition = dict(source_key=key,sha256=sha,url=captured["requested_url"],
                   acquired_at=captured["acquired_at"],reacquired_at=None)
    extra = None
    if "phrase" in item:
        item, extra = _additional(item,pdf,key,name)
    elif "scope_section_quote" not in item and item.get("scope_quote"):
        body = " ".join(pdf.locate(item["page"]).text.split())
        start, stop = item["scope_quote"],item["quote"]
        if body.count(start)==body.count(stop)==1 and body.index(start)<body.index(stop):
            span = body[body.index(start):body.index(stop)+len(stop)]
            if len(span)<=950 and not re.search(r"\b(?:[A-Z][a-z]+ Project|prospect|study area|joint venture)\b",span[len(start):]):
                item = dict(item,scope_section_quote=span)
    return _typed(item,edition,content,pdf,proof,cutoff,rules,extra)


def select_event(events):
    # An enhancement explicitly revises a previous study. Never choose a date
    # between competing claims to the same milestone by recency.
    distinct = {(e.measurement.raw.event_date,e.measurement.candidate.value) for e in events}
    if len(distinct)==1:
        return events[0]
    latest = max(events,key=lambda e:e.measurement.raw.event_date)
    if len({k for _,k in distinct})==1 and re.search(r"\b(enhanced|revised|updated)\b",
                                                     latest.measurement.anchor.quote,re.I):
        return latest
    return None


def _read_discovery(item,identity,doc,assets,cutoff,rules):
    sha = item["sha256"]
    for receipt in item["receipts"]:
        try:
            proof = validate_capture_proof(assets,receipt,sha,ZONE)
            capture = json.loads(assets.read(receipt))
            if capture["requested_url"]!=doc["url"] or item["project_id"] not in capture["project_ids"]:
                continue
        except (FileNotFoundError,IntegrityError,KeyError,ValueError):
            continue
        key = "issued-"+receipt
        content = assets.read(sha)
        edition = dict(source_key=key,sha256=sha,url=doc["url"],acquired_at=capture["acquired_at"])
        binding,anchors,claim = discovery.read_binding(item,identity,doc,content,key,capture,receipt)
        return _issue_event(binding,edition,content,proof,cutoff,rules,anchors,claim)
    raise ValueError("missing matching issuer capture")


def _discovered(batch,assets,cutoff,rules,groups,cases):
    rows,identities,docs = batch
    opposing = defaultdict(list)
    for row in rows:
        pid,h = row["project_id"],row["sha256"]
        case = dict(project_id=pid,sha256=h,page=row["page"],claim=row["id"],detail=dict(row),outcome=row["reason"])
        cases.append(case)
        if row["reason"] and row["reason"]!="publication day not anchored":
            continue
        if row["reason"]:
            # A dated completion assertion may contradict another even when
            # the cover fails the stricter day-specific publication test.
            if row["registered"] and row["issuer"] and row["explicit"] and row["completion"]:
                opposing[pid,row["stage"]].append(row)
            continue
        try:
            e = _read_discovery(row,identities[pid],docs[h],assets,cutoff,rules)
        except (OSError,DocumentError,IntegrityError,ValueError,KeyError,IndexError) as error:
            case["outcome"]=str(error)
            continue
        case["detail"].update(date=e.measurement.raw.event_date,oid=e.measurement.raw.observation_id,
                              ordinal=e.measurement.candidate.value,anchors=e.measurement.validation.evidence_anchor_ids)
        groups[pid].append((e,case))
    return opposing


def _all_cited(candidate,group,assets,identity):
    item=next(rec["detail"] for e,rec in group if e is candidate)
    if not item.get("completion"):
        return False
    refs=[]
    for event,record in group:
        if event.measurement.candidate.value!=candidate.measurement.candidate.value:
            continue
        other=record["detail"]
        if item["completion"].startswith(other["date"]) or other["date"].startswith(item["completion"]):
            continue
        if not other.get("completion") or not (ref:=discovery.precedence(item,other,identity,assets)):
            return False
        refs.append(ref)
    if refs:
        item.update(precedence=refs,opposing_claim=refs[0]["secondary_event"])
    return bool(refs)


def _choice(group,opposing,assets,identity):
    top = max(int(e.measurement.candidate.value) for e,_ in group)
    values = [e for e,_ in group if int(e.measurement.candidate.value)==top]
    dates = [e.measurement.raw.event_date for e in values]
    precise = [e for e in values if not any(d.startswith(e.measurement.raw.event_date+"-") for d in dates)]
    # Prefer a geometry-bound reading when resolving a cross-edition disagreement.
    if opposing.get((values[0].measurement.raw.project_id,STAGES[top-1])):
        routed = {case["detail"]["oid"] for _,case in group if case["detail"].get("source")=="autonomous"}
        precise.sort(key=lambda e:e.measurement.raw.observation_id not in routed)
    choice = select_event(precise)
    if not choice:
        # Dated annual reports and primary reports may both pass the temporal gate.
        # Require the primary to identify every divergent annual independently.
        for candidate in precise:
            if _all_cited(candidate,group,assets,identity):
                choice=candidate
                break
        if not choice:
            return None
    raw = choice.measurement.raw
    if any(e.measurement.raw.event_date[:4]>raw.event_date[:4] for e,_ in group if e not in values):
        return None
    for other in opposing.get((raw.project_id,STAGES[top-1]),()):
        date = other["completion"]
        if not date.startswith(raw.event_date) and not raw.event_date.startswith(date):
            chosen = next(rec["detail"] for event,rec in group if event is choice)
            chosen["opposing_claim"]=other["id"]
            ref = discovery.precedence(chosen,other,identity,assets)
            if not ref:
                return None
            chosen.setdefault("precedence",[]).append(ref)
    return choice


def _events(bindings,names,assets,cutoff,rules,batch=None):
    groups, cases = defaultdict(list), []
    cache = DocumentCache()
    for b in bindings:
        pid,sha = b["project_id"],b["source_sha256"]
        case = dict(project_id=pid,sha256=sha,page=b["page"],claim=digest(b),
                    detail={"receipt":b["receipt_sha256"],"scope":b.get("scope",names.get(pid))})
        cases.append(case)
        try:
            e = _read_event(b,names,assets,cache,cutoff,rules)
        except (OSError,DocumentError,IntegrityError,ValueError,KeyError) as error:
            case["outcome"] = str(error)
            continue
        case["detail"].update(date=e.measurement.raw.event_date,oid=e.measurement.raw.observation_id,
                              ordinal=e.measurement.candidate.value,anchors=e.measurement.validation.evidence_anchor_ids)
        groups[pid].append((e,case))
    selected = []
    opposing = _discovered(batch,assets,cutoff,rules,groups,cases) if batch else {}
    for pid,group in groups.items():
        choice = _choice(group,opposing,assets,batch[1][pid]) if batch else select_event([e for e,_ in group])
        for event,case in group:
            case["outcome"] = "selected" if choice is event else ("superseded" if choice else "date conflict")
        if choice:
            selected.append(choice)
    return selected,cases


def _resources(manifest, assets, cutoff, mode="fixed"):
    profile = CONFIG/"research_profiles"
    settings = pinned(profile/"resource_bindings_v17.json",BINDINGS)
    sha = "e6549796e74b1b9955d5d89555551f391264c87b46dc67f435f61ef05c7b9d9f"
    bindings = []
    if mode!="auto":
        stages = pinned(profile/"development_milestone_bindings_v16.json",EVENTS)
        sha = stages["source_manifest_sha256"]
        bindings = stages["bindings"]+pinned(profile/"milestone_locators_v1.json",LOCATORS)
    plan = plan_source_editions(settings,pinned(manifest,sha),sha)
    if settings["resource_method_policy_sha256"] != RESOURCE_POLICY_V4_SHA256:
        raise ContractViolation("resource policy mismatch")
    rules = digest([plan.rules_sha,RULE,EVENTS,LOCATORS,policy_sha256(POLICY_V4)])
    if mode!="fixed":
        pinned(CONFIG/"study_event_policy_v2.json",EVENT_POLICY)
        rules = digest([plan.rules_sha,RULE,mode,EVENT_POLICY,discovery.VERSION,policy_sha256(POLICY_V4),
                        None if mode=="auto" else (EVENTS,LOCATORS)])
    plan = replace(plan,spec=dict(settings,cutoff=cutoff),rules_sha=rules)
    pages = {m.REVIEW["source_sha256"]:m.REVIEW["dry_basis"]["physical_page"] for m in (components,oxides)}
    reader = ResourceSourceReader(assets,plan,DocumentCache(),required_pages=pages)
    cases, statements = bind_source_plan(plan,reader,method_decisions=True,extended_methods=True,
                                         classified_oxide=True)
    proposal = propose_selections(statements,r1_v2=True,method_decisions=True,extended_methods=True)
    pins = {derivations.RELEASE_REGISTRY_PIN:derivations.FORMULA_REGISTRY_SHA256}
    if spec := settings.get("printed_precision_policy_sha256"):
        pins["printed_resource_precision_policy"] = spec
    for policy,check,pin,value in (
            (components,components.verify_reviewed_document,components.RELEASE_PIN,components.REGISTRY_SHA256),
            (oxides,oxides.verify_reviewed_mreo_document,oxides.OXIDE_RELEASE_PIN,oxides.OXIDE_FORMULA_REGISTRY_SHA256)):
        doc = reader.documents.get(policy.REVIEW["source_sha256"])
        if doc and check(doc):
            pins[pin] = value
    return plan,reader.originals,statements,proposal,bindings,cases,pins


def _persist(store,statements,originals,events,names):
    for s in statements:
        store.add(s.project)
        store.add(s.scope)
        store.add_source(s.source,originals[s.source.sha256])
        for m in s.measurements:
            for record in (m.anchor,m.raw,m.candidate,m.validation):
                store.add(record)
    for pid,name in names.items():
        if not store.get(Entity,pid):
            store.add(Entity(entity_id=pid,name=name,kind="PROJECT",native_namespace="study-project",native_id=pid))
    for event in events:
        store.add_source(event.source,event.content)
        m = event.measurement
        for record in (event.scope,*event.anchors,m.raw,m.candidate,m.validation):
            store.add(record)


def make_release(plan,selected,code_commit,cohort,cases,excluded,pins):
    ids = sorted((m.raw.observation_id,m.validation.validation_id,rule) for m,rule in selected)
    fingerprint = digest([ids,cases,sorted(excluded),pins])
    decisions = tuple(sorted({m.validation.temporal_decision_id for m,_ in selected}))
    proofs = tuple(sorted({p for m,_ in selected for p in selection_proof_ids(m)}))
    if not proofs or not decisions:
        raise ContractViolation("no independently verified selections")
    return ResearchRelease(release_id=digest([code_commit,plan.manifest_sha,plan.cutoff,plan.rules_sha,
                                              cohort,fingerprint]),input_sha=plan.manifest_sha,
               code_commit=code_commit,rules_sha=plan.rules_sha,cutoff=plan.cutoff,
               temporal_policy_version=TEMPORAL_POLICY_VERSION,temporal_decision_ids=decisions,
               temporal_evidence_ids=proofs,cohort=cohort,validation_status="PASS",release_mode="FORMAL",
               result_fingerprints={**pins,RELEASE_PIN:RESOURCE_POLICY_V4_SHA256,"admission_plan":fingerprint})


def admit(database,cas,manifest,code_commit,withdraw=(),*,index=None,mode="fixed"):
    """Internal release. Re-extract, never adopt an archive witness or trust stored temporal IDs."""
    from .research_runtime import refresh
    if mode not in {"fixed","auto","combined"} or (mode!="fixed" and not index):
        raise ValueError("pass an edition index for auto or combined")
    with Store(database) as base:
        db = base.connection
        (cutoff,), = db.execute("SELECT DISTINCT cutoff FROM study_context")
        names = dict(db.execute("SELECT id,name FROM graph_node WHERE kind='Project' ORDER BY id"))
        batch = discovery.event_candidates(db,index) if mode!="fixed" else None
    plan,originals,statements,proposal,bindings,reads,pins = _resources(manifest,cas,cutoff,mode)
    events,cases = _events(bindings,names,ContentStore(cas),cutoff,plan.rules_sha,batch)
    offers = [(m,proposal.selection_rule(k)) for k,m in proposal.selected.items()]
    offers.extend((e.measurement,RULE) for e in events)
    if set(withdraw)-{m.raw.observation_id for m,_ in offers}:
        raise ContractViolation("withdrawal is not a reviewed selection")
    selected = [(m,r) for m,r in offers if m.raw.observation_id not in withdraw]
    for case in cases:
        if case["detail"].get("oid") in withdraw:
            case["outcome"] = "withdrawn"
    release = make_release(plan,selected,code_commit,tuple(names),cases,withdraw,pins)
    with Store(database,trusted_temporal_evidence_ids=release.temporal_evidence_ids) as store, store.transaction():
        db = store.connection
        links = discovery.statement_links(db,ContentStore(cas),cutoff) if batch else []
        _persist(store,statements,originals,events,names)
        store.add(release)
        for case in cases:
            insert(db,"event_review",release_id=release.release_id,**case)
        for m,rule in selected:
            store.add(AcceptedResearchValue(acceptance_id=digest([release.release_id,m.validation.validation_id]),
                        validation_id=m.validation.validation_id,release_id=release.release_id,
                        selection_key=f"{m.raw.project_id}:{m.raw.variable}",reason=rule))
        inputs = checked_research_inputs(store,release,purpose="PUBLICATION")
        if {x.validation.validation_id for x in inputs}!={m.validation.validation_id for m,_ in selected}:
            raise ContractViolation("input set mismatch")
        assessed = derivations.persist_census_treo(store,release)
        oxides.persist_census_oxide(store,release)
        derived = store.derivations_for_release(release.release_id)
        built = refresh(store, release_id=release.release_id,cas=cas)
        result, audit = built["decision"], built["decision_audit"]
        return dict(release=release.release_id, evidence_ids=list(release.temporal_evidence_ids), selections=len(inputs),
                    **({"statement_links":links,"mode":mode} if batch else {}),
                    derived=[(v.derived_id,v.project_id,v.variable,v.value,v.unit) for v in derived],
                    assessed=[v.status for v in assessed],decision=result, audit=audit, events=cases,
                    resource_checks=[{k:row.get(k) for k in ("project_id","case_id","proof_status","outcome","reason")}
                                     for row in reads],withdrawn=sorted(withdraw))


def trusted_receipt(path,expected,release_id):
    """An operator must supply the digest out of band. SQLite cannot authorize its own records."""
    receipt = pinned(path,expected)
    if not release_id or receipt["release"]!=release_id or not receipt["evidence_ids"]:
        raise ContractViolation("admission receipt is not for the requested research release")
    return tuple(receipt["evidence_ids"])
