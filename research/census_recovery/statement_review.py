"""Read-only resource evidence review across the archived Census and verified layout packets."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing, nullcontext
from dataclasses import replace
import gzip
import json
from pathlib import Path
import re
import sqlite3

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.census_resource_review import page_mentions, other_statement_links
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.native_table_discovery import discover_page_rows
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.researcher_resource_rules import publication_bound
from research.census_recovery import binding_review as bindings
from research.census_recovery import statement_panels as panels
from research.census_recovery import table_alignment as alignment
from research.census_recovery.layout_review import inputs


class ReferenceSurvey(CensusSourceSurvey):
    """Read-only extension for pinned evaluation sources. Never amend the Census inventory."""

    def __init__(self, baseline, root, questions, cutoff):
        from zoneinfo import ZoneInfo
        from au_ree_v3.contracts.temporal import evaluate_temporal
        from au_ree_v3.sources import ContentStore, validate_capture_proof

        self.baseline = baseline
        store = ContentStore(root)
        allowed = {q[k] for q in questions for k in ("sha256", "original") if k in q}
        editions = []
        for captures in store.prior_captures().values():
            for receipt, record in captures:
                h = record["sha256"]
                if h not in allowed or h in baseline.editions or record["kind"] != "pdf":
                    continue
                proof = validate_capture_proof(store, receipt, h, ZoneInfo("Asia/Taipei"))
                clock = evaluate_temporal(
                    source_sha256=h, cutoff=cutoff, observation_role="DOCUMENT",
                    acquired_at=record["acquired_at"], evidence=[proof],
                )
                if publication_bound(clock, cutoff):
                    editions.append(dict(sha256=h, kind="pdf", project_ids=record["project_ids"],
                                         receipt_sha256=receipt, temporal_decision=clock.to_dict()))
        super().__init__(editions, root)
        self.editions.update(baseline.editions)

    def document(self, digest):
        if digest in self.baseline.editions:
            return self.baseline.document(digest)
        return super().document(digest)


def verified_inventory(root):
    state = json.loads((root/"current.json").read_bytes())
    store, board, index, _ = inputs(root)
    corpus = json.loads(store.read(state["inputs"]))
    raw = store.read(corpus["editions"])
    editions = json.loads(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw)
    survey = CensusSourceSurvey(editions, root/"cas")
    if set(survey.editions) != set(index) or corpus["cutoff"] != board["cutoff"]:
        raise ValueError("mismatched archive or cutoff")
    return state, board, index, corpus, survey


def eligibility(edition, pid, h, cutoff):
    if edition["sha256"] != h or edition.get("integrity") not in {None,"EXACT_SHA"} or pid not in edition["project_ids"]:
        return
    clock = TemporalDecision(**edition["temporal_decision"])
    if clock.source_sha256 == h and clock.cutoff <= cutoff and publication_bound(clock, cutoff):
        return clock.decision_id


def route(record, editions, cutoff, projects, scopes):
    """Use only the target registration. A document's incoming route never supplies a subject."""
    h = record["sha256"]
    target, = record["subjects"] if len(record["subjects"]) == 1 else [None]
    ids = sorted({pid for e in editions for pid in e["project_ids"]})
    scoped = scopes.get(target,{}).get(h)
    clock = eligibility(scoped,target,h,cutoff) if scoped else None
    clocks = [clock] if clock else []
    if not target:
        reason = "no unique statement subject"
    elif not scoped:
        reason = "target edition registration required"
    elif not clocks:
        reason = "no eligible target clock"
    elif record.get("issue"):
        reason = record["issue"]
    elif not projects[target]["cells"]["mre_scope"]["entries"]:
        reason = "target has no selected estimate"
    else:
        reason = "requires same statement verification"
    return dict(target=target, registered=ids, temporal=clocks, reason=reason, transfer_allowed=False,
                target_edition=scoped["receipt_sha256"] if scoped else None)


def layout_inventory(baseline, folder, manifest, archive):
    for row, packet, _, controls, aliases in alignment.verified_pages(baseline,folder,manifest,archive):
        original = alignment.evaluate(packet,row["routes"],controls,aliases)
        prior = dict(source=row["source"], page=row["page"], **original)
        yield dict(**row, png=packet["png"], prior_sha256=digest(as_json(prior)), original=len(original["arithmetic"]),
                   comparison=original["control_aligned"], panels=list(panels.panel_rows(packet, aliases)))


def panel_items(layout, packet, reference):
    h, pg = layout["source"], layout["page"]
    for panel in layout["panels"]:
        cells = packet["tables"][panel["table"]]["cells"]
        for result in panel["results"]:
            if not result["new"]:
                continue
            line = result["row"]
            quote = " ".join(alignment.text(packet,c) for c in cells if c["row"]==line).strip()
            limits = [alignment.text(packet,cells[i]) for i in result["cutoffs"]]
            yield dict(sha256=h,page=pg,lane="layout",quote=quote,ref=reference,
                       subjects=panel["subjects"], cue=layout["routes"].get("cue", []),
                       locator=f"PDF page {pg}, table {panel['table']}, row {line}",
                       panel=panel["panel"], packet=layout["packet"], line=line+1,
                       cutoff_tokens=limits, measurement=result,
                       issue=None if result["status"]=="mass intervals intersect" else result["status"])


def printed_candidates(document, page, names):
    """Use the same native reader on every relevant original, including uncued pages."""
    text = document.pages[page-1]
    if not (re.search(r"(?i)\bTREO\b",text) and panels.CLASS.search(text)):
        return
    for row in discover_page_rows(document,page=page,include_classified=True):
        lines = text.splitlines()
        title = lines[row.caption_line-1]
        yield dict(sha256=document.source_sha256, page=page, lane="native", line=row.row_line,
                   locator=f"PDF page {page}, line {row.row_line}, caption {row.caption_line}",
                   title=title, quote=lines[row.row_line-1], subjects=bindings.named_subject(title,names),
                   values=[dict(raw=c.value.text, unit=c.unit, variable=c.variable,
                                locator=c.value.locator) for c in row.cells])


def text_inventory(survey,index,names,documents):
    for h in sorted(index):
        doc = survey.document(h)
        if not doc or len(doc.pages)!=index[h]["pages"]:
            raise ValueError("cannot reproduce indexed document",h)
        # Keep the archived cache immutable when this reader attempts a new layout.
        doc = replace(doc,parse_cache=None)
        counts = Counter()
        for pg,text in enumerate(doc.pages,1):
            if not text.strip():
                counts["empty"] += 1
                continue
            for row in printed_candidates(doc,pg,names):
                counts["native"] += 1
                yield row
            for observation in panels.narratives(text,names):
                counts["prose"] += 1
                start,stop = observation["line"], observation["end"]
                yield dict(**observation, sha256=h,page=pg,lane="prose",
                           locator=f"PDF page {pg}, lines {start}-{stop}, offset {observation['offset']}")
        documents[h] = dict(pages=len(doc.pages),**counts)


def checked_rows(corpus, store):
    for lane in ("table", "caption_review"):
        for ref in sorted(set(corpus["checkpoints"].get(lane, {}).values())):
            checkpoint = json.loads(store.read(ref))
            pid, ed = checkpoint["inputs"][:2]
            for row in checkpoint["result"]["review"]:
                yield pid, ed["sha256"], row, ref


def version_review(records):
    """Audit repeated prints separately from reproducible cross-edition values."""
    seen, printed, comparable, missing = set(), defaultdict(set), defaultdict(set), Counter()
    for pid, h, row, _ in records:
        keys = row["keys"]
        identity = (pid, h, keys["row"])
        if identity in seen:
            continue
        seen.add(identity)
        values = [[t[k] for k in ("value", "variable", "unit", "chemical_basis", "precision")]
                  for t in row["tokens"]]
        signature = digest(as_json([pid, row["title"].split(), row["quote"].split(), values]))
        printed[signature].add(h)
        absent = [k for k in ("scope", "material", "cutoff", "category") if not row.get(k)]
        if not keys.get("effective"):
            absent.append("effective")
        if row.get("issue"):
            absent.append("validation")
        if absent or not keys.get("estimate") or not keys.get("partition") or not values:
            missing.update(absent or ["unresolved identity"])
            continue
        # Partition already includes project, date, scope, material, cutoff and class.
        key = digest(as_json([pid, keys["estimate"], keys["partition"], values]))
        comparable[key].add(h)
    def repeated(table):
        return {key: sorted(hashes) for key, hashes in sorted(table.items()) if len(hashes)>1}
    return dict(distinct_rows=len(seen), missing=missing, repeated_prints=repeated(printed),
                matching_contexts=repeated(comparable), transfer_allowed=False)


def panel_qualifiers(rows, survey):
    """Localize the reason an edition match fails, without licensing use of any value."""
    from au_ree_v3.documents import DocumentError
    from au_ree_v3.resource_statement_qualifiers import bind_statement_qualifiers

    pages, results = defaultdict(list), {}
    for row in rows:
        if row["lane"] == "native":
            pages[row["sha256"],row["page"]].append(row)
    for (h, pg), group in sorted(pages.items()):
        document = replace(survey.document(h), parse_cache=None)
        raw = discover_page_rows(document, page=pg, include_classified=True)
        source = document.pages[pg-1].splitlines()
        for row in group:
            options = [r for r in raw if r.row_line == row["line"]
                       and row["locator"].endswith(f", caption {r.caption_line}")
                       and source[r.caption_line-1] == row["title"] and source[r.row_line-1] == row["quote"]]
            if len(options) != 1:
                results[row["id"]] = {"reason":"unresolved physical row"}
                continue
            panel, = options
            headers = ()
            if panel.strategy == "RESOURCE_CAPTION_BELOW_GRID":
                headers = tuple(c.header for c in panel.cells if c.variable and c.header)
            try:
                proof = bind_statement_qualifiers(document, panel.cells[0].caption, physical_page=pg,
                    row_line=panel.row_line, row_text=row["quote"], trailing_headers=headers)
            except (ValueError, DocumentError):
                results[row["id"]] = {"reason":"no bounded qualifier range"}
                continue
            roles = proof["roles"]
            results[row["id"]] = dict(roles={k:v["status"] for k,v in roles.items()},
                                      witnesses=digest(as_json(roles)))
    return dict(rows=results, transfer_allowed=False)


def existing_checks(corpus,store):
    """Use SHA-verified readbacks only at their own subject, page and original row."""
    result = defaultdict(list)
    for pid,h,row,ref in checked_rows(corpus,store):
        key = (pid,h,row["page"]," ".join(row["quote"].split()))
        result[key].append(dict(ref=ref, issue=row["issue"], row=row["keys"]["row"],
                                statement=row.get("statement_id")))
    return result


def reread_target(row, survey, registry, checks, links):
    """Reopen target text. A keyword, arithmetic match or model label alone is never an option."""
    pid,h,pg = row["target"],row["sha256"],row["page"]
    if not pid or not row["temporal"]:
        return
    quote = " ".join(row["quote"].split())
    if not survey.witness(h,pg,quote):
        row["reason"] = "independent text not aligned"
        return
    if row["lane"] in {"native","layout"}:
        prior = checks.get((pid,h,pg,quote),[])
        row["checks"] = prior
        if not prior:
            row["reason"] = "not bound by native statement reader"
        elif any(x["issue"] or not x["statement"] for x in prior):
            row["reason"] = "native statement still blocked"
        else:
            row["reason"] = "already routed to native selection"
        return
    if row["issue"]:
        return
    pages = survey.pages(h)
    if (pid,h) not in links:
        links[pid,h] = other_statement_links(pages,registry[pid],registry)
    hits = page_mentions({"sha256":h},pg,pages[pg-1],"text_layer",registry[pid],registry,
                         pages[0][:500],pages[pg-2] if pg>1 else "",links[pid,h])
    row["checks"] = [hit["role"] for hit in hits if hit["quote"] in quote]
    if row["checks"] != ["SCOPED_MRE"]:
        row["reason"] = "no unique native resource statement"


def index_candidates(connection, records):
    """Rebuild the existing disposable SQLite index. Do not use a missing target as a project."""
    routed = [dict(r,project=r["target"]) for r in records if r["target"]]
    bindings.sqlite_review(connection,routed)
    rows = [json.loads(x[0]) for x in connection.execute("SELECT payload FROM bindings ORDER BY binding_id")]
    if len(rows)!=len(routed):
        raise ValueError("missing evidence bindings")
    return rows


def evidence_rows(raw, survey, board, registry, checks, scopes):
    projects = {p["project_id"]:p for p in board["projects"]}
    links, seen = {}, set()
    for row in raw:
        h = row["sha256"]
        row.update(route(row,survey.editions[h],board["cutoff"],projects,scopes))
        row.setdefault("ref",digest(as_json([h,row["page"],row["locator"],row["quote"]])))
        row["id"] = bindings.identity(row["lane"],h,row["locator"],row["target"],row["ref"])
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        reread_target(row,survey,registry,checks,links)
        if row["reason"] == "requires same statement verification":
            selected = projects[row["target"]]["cells"]["mre_scope"]["entries"]
            row["same_edition"] = any(e["evidence"]["sha256"] == h for e in selected)
            if not row["same_edition"]:
                row["reason"] = "different edition from scope evidence"
        yield row


class CoverReceipts:
    """Read only the pre-existing issuer checks with exactly the same inputs."""
    def __init__(self, store, corpus):
        self.store = store
        self.refs = corpus["checkpoints"]["cover"]

    def run(self, kind, params, compute):
        key = digest(as_json([kind,params]))
        if kind != "cover" or key not in self.refs:
            raise ValueError("missing issuer checkpoint")
        ref = self.refs[key]
        receipt = json.loads(self.store.read(ref))
        if receipt["kind"]!=kind or receipt["key"]!=key or receipt["inputs"]!=params:
            raise ValueError("unbound issuer checkpoint")
        return receipt["result"],ref


def recheck_options(rows, survey, scopes, projects, registry):
    """Re-enter the existing native qualifiers and selection for missing class measurements."""
    from archive_projection import direct
    from au_ree_v3.census_display_recovery import native_resource_facts
    from au_ree_v3.census_display_standard import entry

    groups = defaultdict(list)
    for r in rows:
        if r["target"] and r["temporal"] and not r.get("issue"):
            groups[r["target"],r["sha256"],r["page"]].append(r)
    options = defaultdict(list)
    for (pid,h,pg), group in sorted(groups.items()):
        ed = scopes[pid][h]
        document = replace(survey.document(h),parse_cache=None)
        native = discover_page_rows(document,page=pg,include_classified=True)
        eligible, _ = bindings.native_panel(native,document.pages)
        if not eligible:
            continue
        lines = document.pages[pg-1].splitlines()
        quotes = {" ".join(r["quote"].split()) for r in group}
        eligible = [r for r in eligible if " ".join(lines[r.row_line-1].split()) in quotes]
        if not eligible:
            continue
        facts = native_resource_facts(registry[pid],ed,survey,TemporalDecision(**ed["temporal_decision"]),
                                      discovered_rows=eligible)
        for field, value, proof, meta in facts:
            if not field.startswith(("mi_","inf_","el_")) or proof["page"]!=pg:
                continue
            if projects[pid]["cells"][field]["status"] not in {"NO_SOURCE","NEEDS_VERIFICATION","NOT_REPORTED"}:
                continue
            if proof["sha256"]==h and survey.witness(h,pg,proof["quote"]):
                options[pid,field].append(entry(value,"AS_REPORTED_RESOURCE",proof,**meta))
    return [dict(project=pid, field=f, options=len(values),
                 selected=direct(pid,f,values,projects[pid]["cells"],survey))
            for (pid,f),values in sorted(options.items())]


def review(workspace, layouts, packets, connection, *, cache_root=None):
    from descriptive_evidence import names, PROJECTS
    from archive_projection import route_editions
    import inputs as z

    with (using_pdf_parse_cache(cache_root) if cache_root else nullcontext()) as cache:
        state, board, index, corpus, survey = verified_inventory(workspace)
    patterns = {pid:names(pid) for pid in PROJECTS}
    projects = {p["project_id"]:p for p in board["projects"]}
    previous = z.board
    try:
        z.board = dict(previous,cutoff=board["cutoff"])
        scopes, _ = route_editions([e for group in survey.editions.values() for e in group],index,
                                    survey,projects,CoverReceipts(survey.cas,corpus))
    finally:
        z.board = previous
    checks = existing_checks(corpus,survey.cas)
    documents = {}
    def candidates():
        for r in layouts:
            if r["source"] not in index:
                raise ValueError("layout outside current inventory")
            yield from panel_items(r,packets[r["packet"]],r["packet"])
        yield from text_inventory(survey,index,patterns,documents)
    rows = list(evidence_rows(candidates(),survey,board,PROJECTS,checks,scopes))
    entries = recheck_options(rows,survey,scopes,projects,PROJECTS)
    statistics = cache.statistics() if cache else None
    indexed = index_candidates(connection,rows)
    return dict(candidate=state["candidate"],inputs=state["inputs"],cutoff=board["cutoff"],
                documents=documents, evidence=rows, options=entries, indexed=len(indexed), projection_allowed=False), statistics


def compare_registrations(report, survey, board, db):
    """Reopen qualifying rows, never convert a model response or old source binding to a value."""
    from archive_projection import direct
    from research.census_recovery.announcement_registry import grouped, read_located, registration_audit

    register = survey.announcements
    registration_audit(report["evidence"],report["layouts"],register)
    projects = {p["project_id"]:p for p in board["projects"]}
    pool, checks = defaultdict(list), {}
    for group in grouped(register.by_row.values()):
        pid = group[0]["project"]
        result = read_located(register,group)
        for row in result["review"]:
            link = row["association"]
            checks[link["evidence"]] = dict(
                issue=row["issue"],statement=row.get("statement_id"),row=row["keys"]["row"],
                fields=[t["role"] for t in row["tokens"] if t["role"]])
        for field, values in result["options"].items():
            pool[pid,field].extend(values)
    evidence = []
    for original in report["evidence"]:
        link = original["registration"]
        if not link:
            continue
        item = dict(original,project=link["project"],ref=link["id"])
        if link["lane"]=="native":
            item["readback"] = checks.get(link["evidence"])
        evidence.append(item)
    bindings.sqlite_review(db,evidence)
    count = db.execute("SELECT count(*) FROM bindings").fetchone()[0]
    if count!=len(evidence):
        raise ValueError("missing statement links in SQLite")
    options = []
    for (pid,f),values in sorted(pool.items()):
        cells = projects[pid]["cells"]
        status = cells[f]["status"]
        missing = status in {"NO_SOURCE","NEEDS_VERIFICATION","NOT_REPORTED"}
        chosen = direct(pid,f,values,cells,survey) if missing else []
        options.append(dict(project=pid,field=f,status=status,options=len(values),selected=chosen))
    return dict(checks=checks,indexed=count,options=options,
                multiple=sorted(h for h,links in register.by_source.items()
                                if len({pid for e in survey.editions[h] for pid in e["project_ids"]}
                                       | {link["project"] for link in links.values()})>1))


def receipt_inventory(survey):
    """A replay with missing proof objects is incomplete, not a negative reading."""
    from au_ree_v3.public_intake_schedule import verify_intake_objects
    from au_ree_v3.public_source_intake import RECEIPT_SCHEMA

    sources = defaultdict(set)
    for group in survey.editions.values():
        for ed in group:
            sources[ed["receipt_sha256"]].add(ed["url"])
    for ref, urls in sources.items():
        receipt = json.loads(survey.cas.read(ref))
        if receipt.get("schema") == RECEIPT_SCHEMA:
            for item in receipt["entries"]:
                if item["url"] in urls and item["status"] == "FETCHED":
                    verify_intake_objects(survey.cas, item)
    return dict(count=len(sources), sha256=digest(as_json(sorted(sources))))


def extend(report, workspace, *, cache_root=None, joint=False, refresh_links=False):
    from descriptive_evidence import PROJECTS, names
    from archive_inventory import edition
    from research.census_recovery.announcement_registry import AnnouncementRegistry

    with (using_pdf_parse_cache(cache_root) if cache_root else nullcontext()):
        state, board, index, corpus, survey = verified_inventory(workspace)
    if (any(state[k]!=report[k] for k in ("inputs","candidate")) or report["cutoff"]!=board["cutoff"]
            or set(index)!=set(report["documents"]) or report["projection_allowed"] is not False):
        raise ValueError("unbound reading archive")
    receipts = receipt_inventory(survey)
    survey.announcements = AnnouncementRegistry(survey,PROJECTS,{pid:names(pid) for pid in PROJECTS},
                                                 board["cutoff"],edition)
    if refresh_links:
        report.pop("registrations", None)
        report["version_review"] = version_review(checked_rows(corpus, survey.cas))
        report["qualifier_review"] = panel_qualifiers(report["evidence"],survey)
    if "registrations" not in report:
        with closing(sqlite3.connect(":memory:")) as db:
            report["registrations"] = compare_registrations(report,survey,board,db)
            report["registrations"]["proof_inventory"] = receipts
    elif not joint or report["registrations"]["proof_inventory"]!=receipts:
        raise ValueError("different registration proof inventory")
    if joint:
        from research.census_recovery.panel_review import inventory
        report["joint"] = inventory(report,board,survey,survey.announcements,diagnostics=refresh_links)
    return report


def collect(args):
    if args.readings:
        raw = args.readings.read_bytes()
        if digest(raw)!=args.sha256:
            raise ValueError("reading archive digest differs")
        result = json.loads(gzip.decompress(raw))
        if "joint" in result or ("registrations" in result and not args.joint):
            raise ValueError("expected original readings or a pre-joint registration archive")
        return result, None
    if not args.baseline:
        raise ValueError("layout bundle requires its baseline")
    manifest, archive = alignment.read_bundle(args.bundle.read_bytes(),args.sha256)
    layouts = list(layout_inventory(args.baseline,args.bundle.parent,manifest,archive))
    with closing(sqlite3.connect(":memory:")) as db:
        report, counts = review(args.workspace,layouts,archive,db,cache_root=args.cache_root)
    report.update(layouts=layouts,bundle=args.sha256,baseline=manifest["base"])
    return report, counts


def annotate_columns(result):
    """Join by the exact sealed panel. Never share advice across a page or alter its options."""
    hints = defaultdict(list)
    columns = result["columns"]
    for key,role in columns.get("advisory",{}).items():
        if not role:
            continue
        for c in columns["occurrences"][columns["labels"][key]]:
            hints[c["sha256"],c["page"],c["panel"]].append(dict(
                column=c["col"],cells=c["cells"],label=key,role=role,receipt=columns["receipt"]))
    for row in result["evidence"]:
        if row.get("panel"):
            row["column_hints"] = hints[row["sha256"],row["page"],row["panel"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--readings",type=Path,help="Reuse an exact original reading archive")
    mode.add_argument("--bundle",type=Path)
    parser.add_argument("--baseline",type=Path)
    parser.add_argument("--responses",type=Path)
    parser.add_argument("--register",action="store_true",help="Add scoped registrations to a fresh layout review")
    parser.add_argument("--refresh-links", action="store_true", help="Rebind all locations before joint review")
    parser.add_argument("--joint",action="store_true",help="Prioritize Census gaps and review whole table contexts")
    parser.add_argument("--reuse-nano",action="append",default=[],help="Reuse verified joint receipt from the private CAS")
    nano = parser.add_mutually_exclusive_group()
    nano.add_argument("--nano-receipt")
    nano.add_argument("--approve-nano",help="Opt in to one billable request with this exact digest")
    for name in ("workspace","out"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--sha256",required=True)
    parser.add_argument("--cache-root",type=Path,help="Separate disposable PDF views, omitted for a cold read")
    args = parser.parse_args()
    if args.out.exists() or args.out.is_symlink():
        parser.error("output already exists")
    from research.census_recovery.column_review import advise
    from au_ree_v3.sources import ContentStore
    if args.refresh_links and not args.joint:
        parser.error("refresh requires --joint")
    if args.reuse_nano and not args.joint:
        parser.error("cached panel reuse requires --joint")
    if (args.nano_receipt or args.approve_nano or args.reuse_nano) and not args.responses:
        parser.error("private response CAS required")
    result, counts = collect(args)
    # The original layout-only CLI remains an exact input to historical score receipts.
    stats = dict(documents=len(result["documents"]),cache=counts,
                 rows=len(result["evidence"]),options=len(result["options"]))
    if args.joint or args.readings or args.register or args.nano_receipt or args.approve_nano:
        extend(result,args.workspace,cache_root=args.cache_root,joint=args.joint,refresh_links=args.refresh_links)
        cache = ContentStore(args.responses) if args.responses else None
        if args.joint:
            from research.census_recovery.panel_review import assess
            review = result["joint"]
            assess(review,cache,approval=args.approve_nano,receipt=args.nano_receipt,reuse=args.reuse_nano)
            stats.update(contexts=review["unique_contexts"],reused=review["reused"],pending=review["pending"])
        else:
            review = advise(result["layouts"],cache,approval=args.approve_nano,receipt=args.nano_receipt)
            result["columns"] = review
            annotate_columns(result)
        stats.update(registered=result["registrations"]["indexed"],
                     nano_request=review.get("request"),options=len(result["registrations"]["options"]))
    raw = gzip.compress(as_json(result),mtime=0)
    with args.out.open("xb") as f:
        f.write(raw)
    print(json.dumps(dict(sha256=digest(raw), **stats)))


def verified_document_records(corpus, index, store):
    """Join only document checkpoints belonging to the sealed edition index."""
    records = {}
    for key, ref in corpus["checkpoints"]["document_evidence"].items():
        packet = json.loads(store.read(ref))
        reader, version, sha, captures, cutoff = packet["inputs"]
        if (packet["kind"] != "document_evidence" or key != packet["key"] or sha in records
                or sha not in index or reader != corpus["reconstruction"]["reader"]
                or version != corpus["index_version"] or cutoff != corpus["cutoff"]):
            raise ValueError("document evidence is not from this snapshot")
        body = json.loads(gzip.decompress(store.read(packet["result"])))
        if sorted(x[0] for x in captures) != body["clock"]["receipts"]:
            raise ValueError("different capture set")
        records[sha] = dict(clock=body["clock"], statements=body["statements"],
                            checkpoint=ref, rows=body["rows"], captures=captures)
    if records.keys() != index.keys():
        raise ValueError("incomplete document records")
    return records



def local_caption(lines, row):
    """Only attach an immediately following title to a bare numbered caption."""
    title = re.sub(r"(?i)(?<=\d)(?=(?:mineral resources?|ore reserves?)\b)", " ", row["title"])
    if not re.fullmatch(r"(?i)table\s+\d+(?:[.-]\d+)*[.:]?", title):
        return title
    offset = row["caption"]
    if offset >= len(lines) or offset >= row["line"]-1:
        return title
    below = " ".join(lines[offset].split())
    if not re.search(r"(?i)\b(?:mineral resources?|ore reserves?)\b", below):
        return title
    return title + " " + below


def aligned_mass_unit(lines, row, cell):
    """Check split magnitude/tonnage headings on their original character rail for retrieval."""
    from au_ree_v3.resource_table_binding import printed_unit

    label = cell.get("unit_label")
    if label and cell["unit"] in {"t", "kt", "Mt"}:
        # Match against the source, even if the tokenizer kept only the denominator.
        original = lines[label["line"] - 1][: label["end_column"]]
        if re.search(r"/\s*(?:[kM]?t)\s*\)?$", original):
            return None, None
    if not label or cell["unit"] != "t" or cell["role"] != "ore_mt":
        return cell["unit"], None
    end = label["line"]
    title = lines[end-1]
    found = list(re.finditer(r"(?i)\btonnes?\b", title))
    found = [m for m in found if label["start_column"] <= m.start()+1 and m.end() <= label["end_column"]]
    if len(found) != 1:
        return "t", None
    token, = found
    start = max(row["caption"]+1, end-3)
    tiers = []
    for line in range(start, end):
        for tier in re.finditer(r"(?i)\b(?:billion|million|thousand)\b", lines[line-1]):
            if abs(tier.start()-token.start()) <= 1 and abs(tier.end()-token.end()) <= 2:
                tiers.append((line, tier[0]))
    if not tiers:
        return "t", None
    if len(tiers) != 1 or not re.fullmatch(r"(?i)\s*(?:category\s+)?tonnes?\s*", label["text"]):
        return None, None
    line, magnitude = tiers[0]
    if any(s[token.start():token.end()].strip() for s in lines[line:end-1]):
        return None, None
    unit = printed_unit(magnitude + " " + token[0])
    return unit, dict(page=row["page"], magnitude=line, tonnes=end, column=token.start()+1,
                      labels=[magnitude, token[0]], previous=cell["unit"], unit=unit)



def distinct_periods(survey, patterns, pid, first, other, cutoff):
    """A mismatch vetoes transfer. Even a day match does not prove two statements are identical."""
    witnesses = []
    for h, page in (first, other):
        if not any(eligibility(e, pid, h, cutoff) for e in survey.editions[h]):
            return
        matches = list(panels.period_anchors(survey.pages(h), page, patterns, pid, cutoff))
        if len(matches) != 1:
            return
        witnesses.append(dict(sha256=h, **matches[0]))
    dated = {row["notes"][0]["day"] for row in witnesses if row["notes"]}
    if len(dated) > 1 or witnesses[0]["period"] != witnesses[1]["period"]:
        return dict(tables=witnesses, transfer_allowed=False)


def _peer_routes(peer, candidates, owners, index, projects):
    def same_code(pid):
        return pid in projects and projects[pid].listing_code == peer["issuer"]

    for h in sorted(candidates):
        registered = sorted(pid for pid in owners[h] if same_code(pid))
        mentions = sorted(pid for pid in index[h]["aliases"] if same_code(pid))
        if registered or mentions:
            yield dict(sha256=h, registered=registered, mentioned=mentions)


def related_sections(survey, index, cases, records, projects, patterns, owners, reviewed):
    """Search remaining indexed pages for classified panels. Never transfer by alias or citation."""
    days = defaultdict(set)
    for h, record in records.items():
        clock = record["clock"]
        if clock["day"] and not clock["conflict"]:
            days[clock["day"]].add(h)
    for h, doc in sorted(index.items()):
        for pid in sorted(doc["aliases"].keys() & cases.keys()):
            if (pid, h) in reviewed:
                continue
            pages = survey.pages(h)
            selected = sorted(set(doc["aliases"][pid]))
            sections = []
            for pg in selected:
                if not 1 <= pg <= len(pages):
                    raise ValueError("invalid section locator")
                result = panels.page_context(pages[pg - 1], patterns, pid, projects[pid].listing_code)
                if result is None:
                    continue
                for peer in result["peer_dates"]:
                    peer["search_only"] = list(
                        _peer_routes(peer, days[peer["day"]] - {h}, owners, index, projects)
                    )
                sections.append(dict(page=pg, page_sha256=digest(pages[pg - 1].encode()), **result))
            yield dict(
                project=pid,
                sha256=h,
                registered=pid in owners[h],
                indexed_pages=len(selected),
                sections=sections,
                projection_allowed=False,
            )


def original_inventory(survey, patterns, cutoff, checked, historical, cases):
    """Reuse text analysis, never eligibility, between byte-distinct renditions of the same route."""
    work = defaultdict(set)
    for item in checked:
        work[item["project"], item["origin"]].add("citation")
    for (pid, url), editions in historical.items():
        for h in editions:
            work[pid, h].add(url)
    for pid, case in cases.items():
        for item in case["scope_search"]["cases"]:
            work[pid, item["sha256"]].add("scope search")
    analysis, seen = {}, {}
    for (pid, h), origins in sorted(work.items()):
        registered = any(pid in e["project_ids"] for e in survey.editions[h])
        valid = any(eligibility(e, pid, h, cutoff) for e in survey.editions[h])
        restriction = None if valid else ("verify capture date" if registered else "need project registration")
        pages = survey.pages(h)
        fingerprint = digest(as_json(pages))
        key = pid, fingerprint
        if key not in analysis:
            analysis[key] = panels.inspect_original(pages, patterns, pid, cutoff)
            if pages and any(s.strip() for s in pages):
                seen[key] = h
        yield dict(
            project=pid,
            sha256=h,
            routes=sorted(origins),
            text_sha256=fingerprint,
            excluded=restriction,
            repeated_text_of=seen.get(key) if seen.get(key) != h else None,
            **analysis[key],
        )


if __name__ == "__main__":
    main()
