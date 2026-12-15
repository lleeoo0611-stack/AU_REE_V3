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


def existing_checks(corpus,store):
    """Use SHA-verified readbacks only at their own subject, page and original row."""
    result = defaultdict(list)
    for lane in ("table","caption_review"):
        for ref in sorted(set(corpus["checkpoints"].get(lane,{}).values())):
            checkpoint = json.loads(store.read(ref))
            pid,ed = checkpoint["inputs"][:2]
            for row in checkpoint["result"]["review"]:
                key = (pid,ed["sha256"],row["page"]," ".join(row["quote"].split()))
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


def collect(args):
    manifest, archive = alignment.read_bundle(args.bundle.read_bytes(),args.sha256)
    layouts = list(layout_inventory(args.baseline,args.bundle.parent,manifest,archive))
    with closing(sqlite3.connect(":memory:")) as db:
        report, counts = review(args.workspace,layouts,archive,db,cache_root=args.cache_root)
    report.update(layouts=layouts,bundle=args.sha256,baseline=manifest["base"])
    return report, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline","workspace","bundle","out"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--sha256",required=True)
    parser.add_argument("--cache-root",type=Path,help="Separate disposable PDF views, omitted for a cold read")
    args = parser.parse_args()
    result, counts = collect(args)
    raw = gzip.compress(as_json(result),mtime=0)
    with args.out.open("xb") as f:
        f.write(raw)
    print(json.dumps(dict(sha256=digest(raw), documents=len(result["documents"]),cache=counts,
                          rows=len(result["evidence"]),options=len(result["options"]))))


if __name__ == "__main__":
    main()
