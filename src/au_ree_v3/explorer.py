"""Deterministic, private, read-only explorer generated exclusively from the Store.

No CAS files, source URLs, quoted passages, attachment paths, arbitrary metadata,
old display programs or deployment pointers enter the bundle. It is never an
authorized public release. Build inside a read transaction for a consistent view.
"""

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


def rows(db, sql):
    cursor = db.execute(sql)
    keys = tuple(c[0] for c in cursor.description)
    return [dict(zip(keys, row)) for row in cursor]


def snapshot(db, *, cutoff=None):
    """Export typed, sortable fields. Only anchors and fingerprints identify originals."""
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
    return data


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def workbook(facts):
    """An OOXML sheet of raw observations. Inline text retains precision and prevents formula execution."""
    if len(facts) >= 1048576:
        raise ValueError("Too many rows for a single Excel worksheet")
    xml = 'http://schemas.openxmlformats.org/'
    mime = 'application/vnd.openxmlformats-officedocument.'
    book = xml + "spreadsheetml/2006/main"
    link = xml + "officeDocument/2006/relationships"
    result = BytesIO()

    def put(name, content):
        archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)

    def relationship(target, kind):
        return (f'<Relationships xmlns="{xml}package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{link}/{kind}" Target="{target}"/></Relationships>')

    with ZipFile(result, "w") as archive:
        put("[Content_Types].xml", f'<Types xmlns="{xml}package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{mime}spreadsheetml.sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{mime}spreadsheetml.worksheet+xml"/></Types>')
        put("_rels/.rels", relationship("xl/workbook.xml", "officeDocument"))
        put("xl/_rels/workbook.xml.rels", relationship("worksheets/sheet1.xml", "worksheet"))
        put("xl/workbook.xml", f'<workbook xmlns="{book}" xmlns:r="{link}"><sheets>'
            '<sheet name="Observations" sheetId="1" r:id="rId1"/></sheets></workbook>')
        columns = tuple(facts[0]) if facts else ("project_id", "quantity", "value", "unit")
        info = ZipInfo("xl/worksheets/sheet1.xml")
        info.compress_type = ZIP_DEFLATED
        with archive.open(info, "w") as stream:
            stream.write(f'<worksheet xmlns="{book}"><sheetData>'.encode())
            for index in range(len(facts) + 1):
                values = (facts[index-1][k] for k in columns) if index else columns
                cells = []
                for value in values:
                    text = "" if value is None else str(value)
                    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
                    if len(text) > 32767:
                        raise ValueError("Observation exceeds the Excel cell length limit")
                    cells.append(f'<c t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>')
                stream.write(f'<row>{"".join(cells)}</row>'.encode())
            stream.write(b'</sheetData></worksheet>')
    return result.getvalue()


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
    excel = workbook(data["facts"])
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
