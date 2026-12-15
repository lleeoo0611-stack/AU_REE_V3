"""Local, read-only review of table links. Suggestions contain indices, never quantities."""
from collections import Counter, defaultdict
from decimal import Decimal
from functools import lru_cache
import json
import re

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.derivation_math import contained_mass, converted_reported_interval
from research.census_recovery.binding_review import named_subject
from research.census_recovery.layout_review import matches

CATEGORY = re.compile(r"(?i)(?:Measured(?:\s*(?:and|&)\s*Indicated)?|Indicated|Inferred|M\s*&\s*I|Total)")
VALUE = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
REJECT = re.compile(r"(?i)\b(?:reserves?|targets?|cut[- ]?off|concentrate|equivalent|recovery|"
                    r"magnet|MREO|NdPr|overburden|waste|excluding|minus|TREO\s*[-–])")
SHA = r"^[0-9a-f]{64}$"


@lru_cache(maxsize=1)
def response_model():
    """Optional strict interchange. A suggestion can only point into the hashed page packet."""
    from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

    class Pointer(BaseModel):
        model_config = ConfigDict(strict=True, extra="forbid")
        table: NonNegativeInt
        category: NonNegativeInt
        tonnes: NonNegativeInt
        grade: NonNegativeInt
        contained: NonNegativeInt | None

    class Response(BaseModel):
        model_config = ConfigDict(strict=True, extra="forbid")
        packet: str = Field(pattern=SHA)
        pointers: list[Pointer] = Field(max_length=256)

    return Response


def references(packet):
    """Provide a compact input next to the PNG. Untrusted document contents remain data."""
    return dict(packet=digest(as_json(packet)), source=packet["key"]["source"], page=packet["key"]["page"],
                png=packet["png"], tables=[[dict(id=i, text=text(packet,c),
                    row=c["row"], column=c["col"], row_span=c["height"], column_span=c["width"])
                    for i,c in enumerate(t["cells"])] for t in packet["tables"]])


def text(packet, cell):
    return " ".join(packet["words"][i]["text"] for i in cell["words"])


def column(packet, cells, i):
    """Bind a numeric token to its own single column. Reject rival units or roles."""
    c = cells[i]
    if c["width"] != 1 or c["height"] != 1 or c["unmatched"] or not VALUE.fullmatch(text(packet,c)):
        return
    headers = [(j,x) for j,x in enumerate(cells) if x["row"]+x["height"] <= c["row"]
               and x["col"] <= c["col"] < x["col"]+x["width"] and text(packet,x).strip()
               and not VALUE.fullmatch(text(packet,x))]
    headers.sort(key=lambda pair:pair[1]["row"])
    title = " ".join(text(packet,x) for _,x in headers)
    if REJECT.search(title) or any(x["unmatched"] for _,x in headers):
        return
    title = re.sub(r"[()\[\]]", " ", title)
    title = " ".join(title.split())
    parsed = header(title)
    if parsed:
        return (*parsed, [j for j,_ in headers])


def header(title):
    """Only whole labels. In particular, 'Million Tonnes' is not 't'."""
    if re.fullmatch(r"(?i)(?:(?:ore|resource) )?(?:million|m) tonnes", title):
        return "tonnes", "Mt"
    mass = re.fullmatch(r"(?:(?i:ore |resource ))?(?:(?i:tonnes?|tonnage|mass) )?(Mt|kt|t|(?i:tonnes))", title)
    if mass:
        unit = "t" if mass[1].lower()=="tonnes" else mass[1]
        return "tonnes", unit
    for unit in ("ppm","%"):
        if re.fullmatch(rf"(?i)(?:grade )?(?:TREO(?: grade)? *{unit}|{unit} *TREO(?: grade)?)", title):
            return "grade", unit
    contained = re.fullmatch(r"(?i:contained )?(?:(?i:TREO) (kt|t)|(kt|t) (?i:TREO))", title)
    if contained:
        return "contained", contained[1] or contained[2]


def proposals(packet):
    """One unambiguous printed class and one reading of each proposed role."""
    for table_id, table in enumerate(packet["tables"]):
        cells = table["cells"]
        rows = defaultdict(lambda: defaultdict(list))
        for i,c in enumerate(cells):
            if CATEGORY.fullmatch(text(packet,c)) and not c["unmatched"] and c["height"] == 1:
                rows[c["row"]]["category"].append(i)
            elif label := column(packet, cells, i):
                rows[c["row"]][label[0]].append(i)
        for cols in rows.values():
            if not {"tonnes","grade","category"} <= cols.keys() or any(len(x)!=1 for x in cols.values()):
                continue
            yield dict(table=table_id, contained=None) | {k:v[0] for k,v in cols.items()}


def measurement(packet, pointer):
    """Derive only a quarantine record from literal native words, never from response text."""
    cells = packet["tables"][pointer["table"]]["cells"]
    ids = [v for k,v in pointer.items() if k!="table" and v is not None]
    used = Counter(w for c in cells for w in c["words"])
    references_used = set(ids)
    quantities, intervals = {}, {}
    for name,target in (("tonnes","Mt"),("grade","%"),("contained","kt")):
        i = pointer[name]
        if i is None:
            continue
        _,unit,headers = column(packet, cells, i)
        references_used.update(headers)
        raw = text(packet, cells[i])
        intervals[name] = converted_reported_interval(raw,unit,target,None)
        quantities[name] = dict(raw=raw, unit=unit, headers=headers)
    if any(used[w]!=1 for j in references_used for w in cells[j]["words"]):
        return "overlapping tokens", {}
    if min(v[1] for v in intervals.values()) <= 0 or intervals["grade"][0] > 100:
        return "outside physical range", {}
    point, bounds = contained_mass(intervals["tonnes"],intervals["grade"],10)
    record = dict(category=text(packet,cells[pointer["category"]]), quantities=quantities,
                  calculated_kt=point, interval_kt=bounds, reference=pointer)
    if "contained" not in intervals:
        return "no contained comparison", record
    _, lo, hi = intervals["contained"]
    if lo > Decimal(bounds[1]) or hi < Decimal(bounds[0]):
        return "inconsistent mass", record
    return "mass intervals intersect", record


def check(packet, raw):
    """External links are re-enumerated locally. No subset of a conflicting row is accepted."""
    response = response_model().model_validate_json(raw)
    if response.packet != digest(as_json(packet)):
        raise ValueError("wrong packet")
    allowed = list(proposals(packet))
    seen = set()
    for item in response.pointers:
        pointer = item.model_dump()
        key = as_json(pointer)
        if key in seen or pointer not in allowed:
            raise ValueError("unbound or duplicated cell reference")
        seen.add(key)
    return [measurement(packet,x.model_dump()) for x in response.pointers]


def physical_rows(packet):
    for table in packet["tables"]:
        rows = defaultdict(list)
        for c in table["cells"]:
            rows[c["row"]].append((c["col"],text(packet,c)))
        for row in rows.values():
            yield " ".join(v for _,v in sorted(row))


def context(packet, table, aliases):
    """Nearby lines are locators for follow-up, never transferable statement identifiers."""
    from research.census_recovery.layout_review import bands

    x0,y0,x1,y1 = table["box"]
    scale = packet["scale"]
    above,below = [],[]
    for word in packet["words"]:
        b = word["bbox"]
        if not x0-20*scale < b["l"] < x1:
            continue
        data = b["l"],(b["t"]+b["b"])/2,b["b"]-b["t"],word["text"]
        if y0-95*scale <= data[1] < y0:
            above.append(data)
        elif y1 < data[1] <= y1+95*scale:
            below.append(data)
    titles = [s for s in bands(above) if re.search(r"(?i)\b(?:table|resource|MRE|JORC)\b",s)]
    notes = [s for s in bands(below) if re.search(r"(?i)\b(?:cut[- ]?off|rounded|notes?|TREO)\b",s)]
    return dict(title_hashes=[digest(s.encode()) for s in titles], notes=[digest(s.encode()) for s in notes],
                title_mentions=named_subject(" ".join(titles),aliases))


def attribution(packet, findings, routes, controls, aliases):
    """Compare row positions only to existing audits from this exact document and page."""
    for status,r in findings:
        if not r:
            continue
        table = packet["tables"][r["reference"]["table"]]
        position = context(packet, table, aliases)
        pair = [r["quantities"][k]["raw"].replace(",", "") for k in ("tonnes","grade")]
        prior = []
        for key in routes.get("control",[]):
            old = controls[key]
            if matches(pair,[" ".join(x["value"] for x in old["tokens"])]):
                prior.append(key)
        r["review"] = dict(**position, matching_control_pairs=prior,
                           cue_subjects=sorted(set(position["title_mentions"]) & set(routes.get("cue",[]))),
                           prior_issues=sorted({controls[k]["issue"] for k in prior}))


def evaluate(packet, routes, controls, aliases):
    lines = list(physical_rows(packet))
    aligned = []
    for key in routes.get("control",[]):
        r = controls[key]
        if (r["sha256"],r["page"]) != (packet["key"]["source"],packet["key"]["page"]):
            raise ValueError("wrong control page")
        values = [x["value"].replace(",","") for x in r["tokens"]]
        if values and matches(values,lines):
            aligned.append(key)
    compact = references(packet)
    response = as_json(dict(packet=compact["packet"], pointers=list(proposals(packet))))
    findings = check(packet,response)
    attribution(packet,findings,routes,controls,aliases)
    return dict(packet=compact["packet"], png=packet["png"], routes=routes,
                partitions=list(totals(findings)), strategy=packet["strategy"], tables=len(packet["tables"]), rows=len(lines),
                errors=[x["error"] for x in packet["tables"] if "error" in x],
                control_aligned=aligned, projection_allowed=False,
                arithmetic=[dict(status=status, record=row) for status,row in findings],
                class_rows=sum(any(CATEGORY.fullmatch(s.strip()) for s in line.split()) for line in lines),
                page_mentions=named_subject(" ".join(w["text"] for w in packet["words"]),aliases),
                request=digest(as_json(compact)), response=digest(response))


def totals(findings):
    """Do not sum repeated deposits, partial classes or overlapping subtotals."""
    groups = defaultdict(list)
    for status, r in findings:
        if r:
            groups[r["reference"]["table"]].append(r)
    for t,rows in groups.items():
        by_class = {re.sub(r"\s+","",r["category"].lower()):r for r in rows}
        if len(by_class)!=len(rows) or set(by_class) not in (
            {"measured","indicated","inferred","total"},
            {"measuredandindicated","inferred","total"},
            {"measured&indicated","inferred","total"}, {"m&i","inferred","total"}
        ):
            yield dict(table=t, status="class partition unproven")
            continue
        total = by_class.pop("total")
        for name,unit in (("tonnes","Mt"),("contained","kt")):
            if not all(name in r["quantities"] for r in rows):
                continue
            def interval(row):
                value = row["quantities"][name]
                return converted_reported_interval(value["raw"], value["unit"], unit, None)
            _,lo,hi = interval(total)
            parts = [interval(r) for r in by_class.values()]
            match = sum(x[1] for x in parts)<=hi and sum(x[2] for x in parts)>=lo
            yield dict(table=t, quantity=name, status="overlap" if match else "class conflict")


def verified_pages(workspace, folder, manifest, archive=None, *, cue_only=False, packet_id=None):
    """Read a sealed manifest and the actual source CAS. Independent of PyTorch or a network."""
    import pymupdf
    from research.census_recovery.layout_review import inputs
    from research.census_recovery.table_layout import targets
    from au_ree_v3.sources import ContentStore
    from descriptive_evidence import names

    store,board,index,controls = inputs(workspace)
    state = json.loads((workspace/"current.json").read_bytes())
    if state["candidate"] != manifest["base"]:
        raise ValueError("different baseline")
    ledger = json.loads(store.read(json.loads(store.read(state["balance"]))["ledger"]))
    expected = targets(ledger,index,controls if any("control" in v["routes"] for v in manifest["pages"]) else [])
    controls = {r["id"]:r for r in controls}
    aliases = {p["project_id"]:names(p["project_id"]) for p in board["projects"]}
    cas = ContentStore(folder)
    recipe = digest(as_json(manifest["recipe"]))
    by_sha = defaultdict(list)
    for row in manifest["pages"]:
        if row["recipe"]!=recipe or expected.pop((row["source"],row["page"]),None)!=row["routes"]:
            raise ValueError("page set, model or route mismatch")
        if cue_only and not row["routes"].get("cue"):
            continue
        if packet_id is None or row["packet"] == packet_id:
            by_sha[row["source"]].append(row)
    if expected:
        raise ValueError("missing pages")
    if packet_id is not None and sum(map(len, by_sha.values())) != 1:
        raise ValueError("expected one target page")
    for h,group in sorted(by_sha.items()):
        with pymupdf.open(stream=store.read(h),filetype="pdf") as doc:
            for row in sorted(group,key=lambda x:x["page"]):
                ref = row["packet"]
                data = json.loads(cas.read(ref)) if archive is None else archive[ref]
                if data["key"]!={k:row[k] for k in ("recipe","source","page")} or digest(as_json(data))!=ref:
                    raise ValueError("stale page")
                png = verify_native(doc[row["page"]-1],data,cas if archive is None else None)
                yield row, data, png, controls, aliases


def replay(workspace, folder, manifest, archive=None):
    for row, data, _, controls, aliases in verified_pages(workspace, folder, manifest, archive):
        yield dict(source=row["source"], page=row["page"], **evaluate(data,row["routes"],controls,aliases))


def verify_native(page, packet, cas):
    import pymupdf
    if page.rotation:
        page.set_rotation(0)
    scale = packet["scale"]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale,scale), colorspace=pymupdf.csRGB, alpha=False)
    png = pix.tobytes("png")
    if digest(png)!=packet["png"] or (cas and not cas.read(packet["png"])):
        raise ValueError("changed page pixels")
    words = page.get_text("words",sort=True)
    for i,(w,t) in enumerate(zip(words,packet["words"],strict=True)):
        if t["id"]!=i or t["text"]!=w[4] or any(t["bbox"][k]!=w[j]*scale for j,k in enumerate("ltrb")):
            raise ValueError("changed original word")
    return png


def read_bundle(packed, sha256):
    import gzip
    if digest(packed) != sha256:
        raise ValueError("missing or invalid bundle digest")
    saved = json.loads(gzip.decompress(packed))
    return saved["manifest"], saved["packets"]


def run():
    """Stage the immutable predictions or replay them without the inference dependencies."""
    import argparse
    import gzip
    from pathlib import Path
    from research.census_recovery.table_layout import build
    from au_ree_v3.sources import ContentStore

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--bundle",type=Path,required=True,help="Private, compressed JSON, contains page text")
    parser.add_argument("--sha256",help="Required for offline replay of a previously sealed bundle")
    parser.add_argument("--cache",type=Path)
    parser.add_argument("--model",type=Path)
    args = parser.parse_args()
    archive = None
    if args.model:
        if not args.cache or args.sha256 or args.bundle.exists():
            parser.error("choose a cache and a new private bundle for extraction")
        manifest = build(args.workspace,args.model,args.cache,controls=True)
        cas = ContentStore(args.cache)
        packets = {v["packet"]:json.loads(cas.read(v["packet"])) for v in manifest["pages"]}
        packed = gzip.compress(as_json(dict(manifest=manifest,packets=packets)),mtime=0)
    else:
        packed = args.bundle.read_bytes()
        manifest, archive = read_bundle(packed, args.sha256)
    pages = list(replay(args.workspace,args.cache or args.bundle.parent,manifest,archive))
    if args.model:
        with args.bundle.open("xb") as out:
            out.write(packed)
    result = dict(baseline=manifest["base"], bundle=digest(packed), recipe=manifest["recipe"], pages=pages,
                  contract=digest(as_json(response_model().model_json_schema())),
                  verifier=digest(Path(__file__).read_bytes()), formal=False, mcda=False)
    with args.out.open("xb") as out:
        out.write(gzip.compress(as_json(result),mtime=0))
    print(result["bundle"], len(pages))


if __name__ == "__main__":
    run()
