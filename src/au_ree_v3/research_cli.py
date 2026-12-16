"""Study operations. Inputs are strictly typed commands, never executable SQL or public assets."""
from argparse import ArgumentParser
from pathlib import Path

from . import knowledge, material_flow
from .research_graph import encode, node

COMMANDS = ("index", "find", "review", "diagnose", "admit", "init", "project", "ingest", "derive", "build", "query", "site", "work", "check", "coverage", "migrate")


def arguments(args):
    cli = ArgumentParser(prog="au-ree-v3 research",
                         description="SQLite study operations. Use au-ree-v3 legacy --help for archived replay.")
    sub = cli.add_subparsers(required=True, dest="operation")
    cmds = {op: sub.add_parser(op) for op in COMMANDS}
    for cmd in cmds.values():
        cmd.add_argument("--database", required=True, type=Path)
    for opt in ("board", "formal", "sources", "links", "observations", "manifest"):
        cmds["migrate"].add_argument("--" + opt, type=Path, required=True)
    cmds["project"].add_argument("project_id")
    cmds["project"].add_argument("name")
    for op in ("index","find","admit"):
        cmds[op].add_argument("--index",type=Path,required=op!="admit")
    cmds["index"].add_argument("--workers",type=int,default=1)
    cmds["index"].add_argument("--cas",type=Path,required=True)
    cmds["index"].add_argument("--ocr-model",type=Path)
    cmds["find"].add_argument("project_id")
    cmds["find"].add_argument("question")
    cmds["find"].add_argument("--limit",type=int,default=10)
    cmds["admit"].add_argument("--mode",choices=["fixed","auto","combined"],default="fixed")
    cmds["admit"].add_argument("--manifest",type=Path,required=True)
    cmds["admit"].add_argument("--cas",type=Path,required=True)
    cmds["admit"].add_argument("--code-commit",required=True)
    cmds["admit"].add_argument("--withdraw",action="append",default=[])
    cmds["build"].add_argument("--release-id")
    cmds["build"].add_argument("--admission-receipt",type=Path)
    cmds["build"].add_argument("--receipt-sha256")
    cmds["build"].add_argument("--reference",type=Path)
    cmds["build"].add_argument("--reference-sha256",help="expected logical digest of SQLite comparison data")
    stats = cmds["coverage"]
    stats.add_argument("--cohort",choices=["fixed","all","additional"],default="all")
    stats.add_argument("--dimension")
    stats.add_argument("--label")
    stats.add_argument("--model",nargs="+",default=("R1","S1"))
    cmds["build"].add_argument("--cas", type=Path, help="also replay the six frozen mineral balance cases")
    cmds["site"].add_argument("--out", type=Path, required=True)
    cmds["site"].add_argument("--frontend", type=Path, default=Path("web"))
    cmds["query"].add_argument("operation_id", choices=knowledge.QUERIES)
    cmds["query"].add_argument("key")
    cmds["derive"].add_argument("formula", choices=material_flow.CATALOGUE)
    cmds["derive"].add_argument("inputs", nargs="*")
    cmds["work"].add_argument("method")
    cmds["work"].add_argument("rule")
    review = cmds["review"]
    review.add_argument("--cas",required=True,type=Path)
    review.add_argument("--sha256",action="append",dest="sha256s",required=True)
    review.add_argument("--focus",choices=("events","quantities"),default="events")
    review.add_argument("--offset",type=int,default=0)
    review.add_argument("--limit",type=int,default=32)
    mode = review.add_mutually_exclusive_group()
    mode.add_argument("--approve",help="send this exact public request digest to Nano")
    mode.add_argument("--receipt",help="replay a private CAS receipt without network")
    read = cmds["ingest"]
    read.add_argument("--cas", required=True, type=Path)
    for option in ("sha256","project-id","cutoff","published-at","acquired-at","dataset","identity","title","url"):
        read.add_argument("--" + option, required=option in ("sha256","project-id","cutoff"))
    read.add_argument("--ocr-model", type=Path)
    read.add_argument("--pages", type=int, nargs="+")
    return vars(cli.parse_args(args))


def dispatch(store, op, data):
    from . import research_runtime as runtime
    db = store.connection
    if op == "migrate":
        return runtime.migrate(store, **data)
    if op == "build":
        return runtime.rebuild(store, **data)
    with store.transaction():
        if op == "project":
            return node(db, data["project_id"], "Project", data["name"])
        if op == "ingest":
            from .document_intake import ingest_document
            from .documents import OCRConfig
            if model := data.pop("ocr_model", None):
                data["ocr"] = OCRConfig(model)
            result = ingest_document(db, **data)
            knowledge.index_facts(db)
            return result
        if op == "diagnose":
            from .research_support import diagnose
            return diagnose(db)
        if op == "coverage":
            from . import research_coverage
            return research_coverage.report(db, **data)
        if op == "query":
            return knowledge.query(db, data["operation_id"], data["key"])
        if op == "work":
            from . import indicators
            return list(indicators.ready(db, **data))
        if op == "derive":
            return material_flow.calculate(db, data["formula"], data["inputs"])
        if op == "site":
            from .explorer import build_site
            cutoffs = db.execute("SELECT DISTINCT cutoff FROM study_context").fetchall()
            return build_site(db, cutoff=cutoffs[0][0] if len(cutoffs)==1 else None, **data)
        return runtime.integrity(db) | runtime.fingerprint(db)


def run(args):
    data = arguments(args)
    path = data.pop("database")
    op = data.pop("operation")
    if op not in ("init", "migrate") and not path.is_file():
        raise FileNotFoundError(path)
    if op in ("index","find"):
        from contextlib import closing
        import sqlite3
        from . import candidate_search, evidence_discovery
        index=data.pop("index")
        if index.resolve()==path.resolve():
            raise ValueError("the disposable index must not be Store")
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            if op=="index":
                stats=candidate_search.build_layout_index(db,data["cas"],index,data["workers"])
                if data["ocr_model"]:
                    stats["ocr"]=candidate_search.scan_images(index,data["cas"],data["ocr_model"],data["workers"])
                print(encode(stats))
            else:
                with closing(sqlite3.connect(index.resolve().as_uri()+"?mode=ro",uri=True)) as cache:
                    print(encode(evidence_discovery.search(db,cache,**data)))
        return
    if op == "review":
        import sqlite3
        from contextlib import closing
        from .semantic_review import scan
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            print(encode(scan(db,**data)))
        return 0
    if op == "admit":
        from .study_admission import admit
        print(encode(admit(path,**data)))
        return 0
    pins = ()
    if op=="build":
        receipt,expected = data.pop("admission_receipt"),data.pop("receipt_sha256")
        if receipt or expected:
            from .study_admission import trusted_receipt
            if not receipt or not expected:
                raise ValueError("pass both the admission receipt and its independent SHA-256 pin")
            pins = trusted_receipt(receipt,expected,data["release_id"])
    from .store import Store
    with Store(path,trusted_temporal_evidence_ids=pins) as store:
        print(encode(dispatch(store, op, data)))
    return 0
