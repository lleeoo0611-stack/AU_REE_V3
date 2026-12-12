"""All-project Census run. Capture once or replay the very same immutable inputs."""
from datetime import datetime
import gzip
from hashlib import sha256
import json

from .census_binding_run import run_census_binding_loop
from .census_discovery import ZONE, discover_for_gaps
from .census_government_requery import acquire_requeries
from .evidence_learning import shadow_experiment
from .source_refresh import refresh_sources
from .sources import ContentStore


def _inputs(args,store):
    if not args.checkpoint or args.ocr_budget is not None:
        raise ValueError("Complete requires a checkpoint and unrestricted OCR")
    manifest=json.loads((args.checkpoint/"manifest.json").read_bytes())
    def read(name):
        raw=(args.checkpoint/name).read_bytes()
        if sha256(raw).hexdigest()!=manifest["artifacts"][name]:
            raise ValueError("Unpinned checkpoint artifact")
        return raw
    board=json.loads(read("census.json"))
    ledger=json.loads(gzip.decompress(read("census_field_binding_loop.json.gz")))
    if len(board["projects"])!=93 or any(len(p["cells"])!=45 for p in board["projects"]):
        raise ValueError("Incomplete project coverage")
    pins=(args.refresh_sha256,args.discovery_sha256,args.government_requery_sha256)
    if any(pins) and not all(pins):
        raise ValueError("Supply all three capture pins for an offline run or none to capture")
    if not any(pins):
        sources=json.loads(args.sources.read_bytes())
        if sha256(args.sources.read_bytes()).hexdigest()!=manifest["inputs"]["source_manifest_sha256"]:
            raise ValueError("Unpinned catalogue")
        links=discover_for_gaps(args.repository,board,ledger["missing_originals"],sources,store,
                                previous=ledger["snapshot"].get("completion",{}).get("discovery_sha256"))
        args.discovery_sha256=store.put(json.dumps(links,sort_keys=True,separators=(",",":")).encode())
        _,args.government_requery_sha256=acquire_requeries(
            ledger["government_requery"]["baseline_routes"],datetime.now(ZONE).date().isoformat(),store)
        refresh=refresh_sources(args.sources,args.assets,args.out.with_name(args.out.name+"-captures"),review_all=True)
        args.refresh_sha256=refresh["refresh_sha256"]
    return board,ledger


def _complete(args):
    store=ContentStore(args.assets)
    board,ledger=_inputs(args,store)
    snapshot={"parent":board["candidate_id"],"discovery_sha256":args.discovery_sha256,
              "claims_sha256":args.claims_sha256,"database_sha256":store.put(args.database.read_bytes())}
    snapshot["previous_discovery_sha256"]=ledger["snapshot"].get("completion",{}).get("discovery_sha256")
    snapshot["previous_parent"]=ledger["snapshot"].get("completion",{}).get("parent")
    snapshot["learning"]=shadow_experiment(args.database,board,store,args.claims_sha256)
    return run_census_binding_loop(
        args.repository,args.baseline,args.sources,args.assets,args.out,None,args.checkpoint,
        args.publication_intake_sha256,args.ocr_cache,args.government_requery_sha256,True,
        args.positioned_ocr_sha256 or ledger["snapshot"]["positioned_ocr_sha256"],
        args.reopen_from or args.checkpoint,args.refresh_sha256,completion=snapshot)


def complete(args):
    """The OCR option also memoizes source-only geometry and decoded text, never a verdict."""
    from .pdf_parse_cache import active_pdf_parse_cache, using_pdf_parse_cache
    if not args.ocr_cache or active_pdf_parse_cache() is not None:
        return _complete(args)
    with using_pdf_parse_cache(args.ocr_cache/"native"):
        return _complete(args)
