"""Deterministic, private, read-only explorer generated exclusively from the Store.

No CAS files, source URLs, quoted passages, attachment paths, arbitrary metadata,
old display programs or deployment pointers enter the bundle. It is never an
authorized public release. Build inside a read transaction for a consistent view.
"""

from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import tempfile
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED


ASSETS = ("index.html", "assets/explorer.mjs", "assets/explorer.css", "assets/australia.geojson")
MODE = "local-review-only"
VERSION = "research-browser-v1"


def rows(db, sql, params=()):
    cursor = db.execute(sql, params)
    keys = tuple(c[0] for c in cursor.description)
    return [dict(zip(keys, row)) for row in cursor]


def _group_rates(coverage, groups):
    from .research_coverage import indicator_metrics
    lookup = defaultdict(set)
    for row in groups:
        lookup[row["dimension"], row["label"]].add(row["project_id"])
    for (dimension, label), ids in sorted(lookup.items()):
        projects = [p for p in coverage["projects"] if p["project_id"] in ids]
        for metric in indicator_metrics(projects, ids, coverage["as_of"], coverage["reference_members"]):
            yield dict(dimension=dimension, label=label, **metric)


def _evidence_tables(db,review):
    # Research quotes remain available through the private Store. Do not copy
    # arbitrary event JSON, issuer URLs or PDF text into a static snapshot.
    grants={row["id"]:row for row in rows(db,"""SELECT r.observation_id AS id,a.acceptance_id,v.validation_id
        FROM accepted_values a JOIN validations v USING(validation_id) JOIN candidates c USING(candidate_id)
        JOIN raw_observations r USING(raw_record_id) WHERE a.release_id=? ORDER BY 1""",(review["source"],))}
    timeline=[]
    for pid,events in review.pop("events").items():
        for event in events:
            d=event["detail"]
            auto=d.get("source")=="autonomous"
            timeline.append(dict(project_id=pid,claim=event["claim"],origin="auto" if auto else "locator",
                       page=event["page"],sha256=event["sha256"],outcome=event["outcome"],
                       action=d.get("state"),stage=d.get("stage") or d.get("ordinal"),
                       completion=d.get("date") or d.get("completion"),precision=d.get("precision"),
                       publication=d.get("publication"),scope=d.get("scope"),block=d.get("block"),
                       conflict=d.get("opposing_claim"),precedence=[v["rule"] for v in d.get("precedence",[])],
                       fact_id=d.get("oid") if event["outcome"]=="selected" else None))
    review["timeline"]=sorted(timeline,key=lambda r:(r["project_id"],r["completion"] or "z",r["claim"]))
    contexts=review["context"]=[]
    for row in review["ledger"]:
        row.update(grants.get(row["id"],{}))
        for item in row.pop("statement_evidence",[]):
            context={k:item[k] for k in ("role","value","page","locator","sha256","anchor","statement","category")}
            if isinstance(context["value"],dict):
                context["value"]={k:v for k,v in context["value"].items() if k!="literal"}
            contexts.append(dict(context,project_id=row["project_id"],fact_id=row["id"]))


def snapshot(db, *, cutoff=None):
    """Export typed, sortable fields. Only anchors and fingerprints identify originals."""
    from .research_coverage import report
    from .research_graph import key
    upgraded = db.execute("SELECT 1 FROM sqlite_master WHERE name='fact_semantic'").fetchone()
    data = dict(schema=VERSION, mode=MODE, cutoff=cutoff)
    data["projects"] = rows(db, "SELECT id,name FROM graph_node WHERE kind='Project' ORDER BY name,id")
    data["facts"] = rows(db, """
        SELECT f.id,f.project_id,f.subject_id,f.quantity,f.value,f.unit,f.status,
               f.normalized_value,f.normalized_unit,
               f.origin,f.statement_id,
               CASE WHEN f.subject_id=a.sha256 THEN 'DOCUMENT ONLY · PROJECT UNCONFIRMED' ELSE f.scope END AS scope,
               f.material,f.basis,f.species,f.category,
               f.cutoff,f.effective_date,f.precision,f.uncertainty,f.lineage_id,f.anchor_id,
               a.sha256,a.page,a.locator,d.published_at
        FROM fact f LEFT JOIN evidence_anchor a ON f.anchor_id=a.id
        LEFT JOIN document_version d ON a.sha256=d.sha256
        ORDER BY f.project_id,f.quantity,f.effective_date DESC,f.id""")
    data["checksByFact"] = rows(db, """
        SELECT fact_id,purpose,rule,version,status,reason FROM fact_validation ORDER BY 1,2,3,4""")
    data["edges"] = rows(db, """
        SELECT e.subject_id,e.relation,e.object_id,e.status,e.eligible,e.valid_from,e.valid_to,
               e.rule,e.version,a.sha256,a.page,a.locator
        FROM graph_edge e LEFT JOIN evidence_anchor a ON a.id=e.anchor_id ORDER BY e.id""")
    data["nodes"] = rows(db, """
        SELECT id,kind,name FROM graph_node WHERE kind NOT IN ('Observation','DocumentVersion')
        ORDER BY id""")
    data["documents"] = db.execute("SELECT count(*) FROM document_version").fetchone()[0]
    data["groups"] = rows(db, """
        SELECT DISTINCT project_id,dimension,label FROM project_group ORDER BY 2,3,1""")
    data["points"] = rows(db, """
        SELECT project_id,fact_id,latitude,longitude,crs,role,sha256,locator
        FROM spatial_observation ORDER BY 1,2""")
    data["checks"] = rows(db, """
        SELECT project_id,statement_id,formula_id,available,missing,outputs,conflicts
        FROM flow_check ORDER BY 1,2,3,4,5,6,7""")
    data["formulas"] = rows(db, """
        SELECT r.fact_id,r.formula_id,r.version,r.low,r.high,v.expression,
               i.role,i.input_id FROM flow_result r JOIN formula_version v
               USING(formula_id,version) LEFT JOIN flow_input i ON r.fact_id=i.fact_id
        ORDER BY r.fact_id,i.ordinal""")
    data["indicators"] = rows(db, """
        SELECT project_id,indicator,fact_id,status,reason FROM indicator_result ORDER BY id""")
    data["matrix"] = rows(db, """
        SELECT project_id,code,value,unit,utility,state,reason,version
        FROM decision_matrix ORDER BY 1,2,8""")
    data["inputs"] = rows(db, "SELECT project_id,code,fact_id FROM decision_lineage ORDER BY 1,2,3")
    data["weights"] = rows(db, "SELECT panel,scenario,code,weight,version FROM decision_weight ORDER BY 1,2,3,5")
    data["ranks"] = rows(db, """
        SELECT panel,scenario,method,project_id,score,rank FROM ranking_result ORDER BY 1,2,3,6,4""")
    data["sensitivity"] = rows(db, """
        SELECT panel,scenario,change_type,removed,project_id,
               json_extract(metadata,'$.rank') AS rank,json_extract(metadata,'$.rank_change') AS rank_change
        FROM sensitivity_result ORDER BY 1,2,3,4,5""")
    if upgraded:
        semantics = rows(db, """SELECT fact_id,kind,value AS standard_value,unit AS standard_unit,
            complete,reason AS semantic_reason,denominator,numerator,scenario,approximate,rule,
            factor,low,high,qualifier FROM fact_semantic""")
        by_fact = {row.pop("fact_id"): row for row in semantics}
        for f in data["facts"]:
            f.update(by_fact.get(f["id"], {}))
        coverage = data["coverage"] = report(db)
        data["cutoff"] = cutoff or coverage["as_of"]
        coverage["groups"] = list(_group_rates(coverage, data["groups"]))
        coverage["paths"] = [
            dict(member=key(context, formula), project_id=pid, formula=formula, outputs=json.loads(outputs))
            for pid,context,formula,outputs in db.execute("""SELECT project_id,context_id,formula_id,outputs
                FROM flow_applicability WHERE eligible>0 ORDER BY 1,2,3""")]
    else:
        data["coverage"] = None
    if upgraded and db.execute("SELECT 1 FROM sqlite_master WHERE name='event_review'").fetchone():
        from .research_support import diagnose
        review = diagnose(db)
        review.pop("relations")
        _evidence_tables(db,review)
        positions = {r["id"]:r["locator"] for r in review["ledger"] if r["locator"]}
        for fact in data["facts"]:
            fact["locator"] = fact["locator"] or positions.get(fact["id"])
        for row in review["ledger"]:
            for field in ("locator","literal","scope","material","anchor_id","category","statement_id"):
                row.pop(field,None)
        data["admission"] = review
    # Keep superseded shadow runs available to auditors in SQLite, not mixed
    # with current predictions in a versioned snapshot.
    from .research_features import REVIEW_VERSION
    data["predictions"] = rows(db, """
        SELECT f.project_id,p.fact_id,p.label,p.model_id,p.set_id,m.version
        FROM shadow_prediction p JOIN feature_model m ON m.id=p.model_id
        JOIN fact f ON f.id=p.fact_id
        WHERE m.version NOT LIKE 'raw-anchor-role-review-%' OR m.version LIKE ?
        ORDER BY 1,2,4""", (REVIEW_VERSION+"/%",))
    return data


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def workbook(facts, *, coverage=None, matrix=(), predictions=(), admission=None):
    """Use inline text for all worksheets, including the same denominators used by the CLI."""
    sheets = {"Observations": facts}
    if coverage:
        def summary(name):
            return [{k:v for k,v in m.items() if k!="members"} for m in coverage.get(name, [])]
        members = [dict(metric=r["code"], member=member)
                   for r in coverage["metrics"] + coverage["indicators"] for member in r["members"]]
        sheets.update(Coverage=summary("metrics"), Indicators=summary("indicators"),
                      Members=members, Paths=coverage["paths"], GroupCoverage=summary("groups"),
                      Projects=coverage["projects"], Tasks=[dict(reason=k, count=v)
                                                          for k, v in sorted(coverage["tasks"].items())])
    sheets.update(Eligibility=matrix, Shadow=predictions)
    if admission:
        sheets.update(Timeline=admission.get("timeline",[]),StatementContext=admission.get("context",[]))
        sheets.update(Gates=admission["funnel"],Admissions=admission["ledger"],Support=admission["support"],
                      Combinations=admission["combinations"],Needs=admission["needs"],Reasons=admission["cells"])
    xml = 'http://schemas.openxmlformats.org/'
    mime = 'application/vnd.openxmlformats-officedocument.'
    book = xml + "spreadsheetml/2006/main"
    link = xml + "officeDocument/2006/relationships"
    result = BytesIO()
    def put(name, content):
        archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)

    def relationships(targets, kind):
        entries = (f'<Relationship Id="rId{i}" Type="{link}/{kind}" Target="{target}"/>'
                   for i, target in enumerate(targets, 1))
        return f'<Relationships xmlns="{xml}package/2006/relationships">' + ''.join(entries) + '</Relationships>'

    with ZipFile(result, "w") as archive:
        targets = [f"worksheets/sheet{i}.xml" for i in range(1, len(sheets)+1)]
        overrides = ''.join(f'<Override PartName="/xl/{t}" ContentType="{mime}spreadsheetml.worksheet+xml"/>'
                            for t in targets)
        put("[Content_Types].xml", f'<Types xmlns="{xml}package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{mime}spreadsheetml.sheet.main+xml"/>'
            f'{overrides}</Types>')
        put("_rels/.rels", relationships(["xl/workbook.xml"], "officeDocument"))
        put("xl/_rels/workbook.xml.rels", relationships(targets, "worksheet"))
        names = ''.join(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>' for i, name in enumerate(sheets, 1))
        put("xl/workbook.xml", f'<workbook xmlns="{book}" xmlns:r="{link}"><sheets>{names}</sheets></workbook>')
        for target, records in zip(targets, sheets.values(), strict=True):
            _sheet(archive, target, book, records)
    return result.getvalue()


def _sheet(archive, target, book, records):
    if len(records) >= 1048576:
        raise ValueError("Too many rows for a single Excel worksheet")
    columns = tuple(dict.fromkeys(k for row in records for k in row))
    info = ZipInfo("xl/" + target)
    info.compress_type = ZIP_DEFLATED
    with archive.open(info, "w") as stream:
        stream.write(f'<worksheet xmlns="{book}"><sheetData>'.encode())
        for index in range(len(records) + 1):
            values = (records[index-1].get(k) for k in columns) if index else columns
            cells = []
            for value in values:
                if isinstance(value, (list, dict)):
                    value = encoded(value).decode()
                text = "" if value is None else str(value)
                text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
                if len(text) > 32767:
                    raise ValueError("Observation exceeds the Excel cell length limit")
                cells.append(f'<c t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>')
            stream.write(f'<row>{"".join(cells)}</row>'.encode())
        stream.write(b'</sheetData></worksheet>')


def build_site(db, out, *, frontend=Path("web"), cutoff=None):
    """Materialize one private snapshot to a new folder. No publication side effects."""
    out, frontend = Path(out), Path(frontend)
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    db.execute("SAVEPOINT browser_read")
    try:
        data = snapshot(db, cutoff=cutoff)
    finally:
        db.execute("RELEASE browser_read")
    payload = encoded(data)
    key = sha256(payload).hexdigest()
    excel = workbook(data["facts"], coverage=data["coverage"], matrix=data["matrix"], predictions=data["predictions"],
                     admission=data.get("admission"))
    pointer = dict(schema=VERSION, mode=MODE, snapshot_sha256=key, workbook_sha256=sha256(excel).hexdigest())
    files = {f"data/{key}/research.json": payload, f"data/{key}/observations.xlsx": excel,
             "data/snapshot.json": encoded(pointer)}
    for asset in ASSETS:
        path = frontend / asset
        if path.is_symlink() or not path.is_file() or frontend.resolve() not in path.resolve().parents:
            raise ValueError(f"Invalid frontend path {asset}")
        files[asset] = path.read_bytes()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "review"
        stage.mkdir(mode=0o700)
        for name, content in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        stage.rename(out)
    return dict(**pointer, projects=len(data["projects"]), facts=len(data["facts"]),
                edges=len(data["edges"]), ranked_rows=len(data["ranks"]), gis_points=len(data["points"]),
                files={name: sha256(blob).hexdigest() for name, blob in files.items()})
