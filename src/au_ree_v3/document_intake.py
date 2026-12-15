"""Capture anchored observations from immutable editions in a Store transaction.

A project_id routes a read. It does not establish scientific scope. Unresolved
observations belong to the document and stay candidates even on an eligible date.
"""
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from hashlib import sha256 as digest
from pathlib import Path
import re
import json

from .contracts.temporal import evaluate_temporal
from .documents import DocumentCache, DocumentError, OCRConfig, PDFDocument
from .native_geography import read_deposit_table_coordinate_candidates, read_state_wfs_location
from .native_table_discovery import DISCOVERY_RULE, discover_page_rows
from .normalization import UNIT_POLICY, exact_unit_exponent, reported_interval
from .pdf_parse_cache import parser_source_fingerprint
from .sources import ContentStore, validate_capture_proof, IntegrityError
from zoneinfo import ZoneInfo
from .resource_witness import classified_pairs
from .resource_table_binding import bind_page_row
from .research_features import record_cover
from .knowledge import caption_statement
from .research_graph import anchor, document, fact, insert, key


SCHEMA = (
    """CREATE TABLE document_read(
        id TEXT PRIMARY KEY NOT NULL,
        sha256 TEXT NOT NULL REFERENCES document_version(sha256),
        project_id TEXT NOT NULL REFERENCES graph_node(id),
        cutoff TEXT NOT NULL, reader TEXT NOT NULL, parser_sha256 TEXT NOT NULL,
        temporal_decision TEXT NOT NULL, fingerprint TEXT NOT NULL)""",
    """CREATE INDEX document_read_by_source ON document_read(sha256, project_id)""",
    """CREATE TABLE read_page(
        read_id TEXT NOT NULL REFERENCES document_read(id),
        page INTEGER NOT NULL CHECK(page>0),
        method TEXT NOT NULL, text_sha256 TEXT NOT NULL,
        status TEXT NOT NULL, metadata TEXT NOT NULL,
        PRIMARY KEY(read_id,page))""",
    """CREATE TABLE read_fact(
        read_id TEXT NOT NULL REFERENCES document_read(id),
        fact_id TEXT NOT NULL REFERENCES fact(id),
        scope_match INTEGER NOT NULL CHECK(scope_match IN (0,1)),
        PRIMARY KEY(read_id,fact_id))""",
    "CREATE INDEX read_by_fact ON read_fact(fact_id)",
)
READER = "document-observations-v2"


@dataclass(frozen=True)
class Reading:
    """The same open-vocabulary contract for prose, tables, OCR and GIS."""

    quantity: str
    value: str
    unit: str | None
    method: str
    page: int | None
    locator: str
    quote: str
    scope_text: str
    category: str | None = None
    species: str | None = None
    metadata: dict = field(default_factory=dict)


def _measure(item):
    if item.quantity == "coordinates":
        return {}
    try:
        point, low, high = reported_interval(item.value)
    except ValueError:
        return {}
    fields = {"numeric_value": str(point), "precision": str(point.as_tuple().exponent),
              "uncertainty": {"low": str(low), "high": str(high), "unit": item.unit,
                              "basis": "last printed digit"}}
    # Only normalize mass or an explicitly bound mass fraction. In particular,
    # a percentage recovery is not an ore grade.
    if item.quantity in ("ore_mass", "contained_treo"):
        target = "t"
    elif item.species and item.quantity.endswith("grade"):
        target = "ppm"
    else:
        return fields
    try:
        power = exact_unit_exponent(item.unit, target)
    except ValueError:
        return fields
    sign, digits, scale = point.as_tuple()
    fields.update(normalized_value=str(Decimal((sign, digits, scale + power))), normalized_unit=target)
    return fields


_CATEGORY = re.compile(r"\b(Measured\s*(?:\+|and|&)\s*Indicated|Measured|Indicated|Inferred|(?:Global )?Total|Sub-?total)\b", re.I)


def _table_quantity(variable):
    if not variable:
        return "unresolved_table_quantity"
    if variable == "ore_mt":
        return "ore_mass"
    if variable == "contained_treo_kt":
        return "contained_treo"
    if variable == "grade":
        return "treo_grade"
    if variable.endswith(("_ppm", "_pct")):
        return "oxide_grade"
    return variable


def _printed_role(cell):
    """Keep literal headings outside the resource validation vocabulary.

    A modified analyte (e.g. TREO + Y2O3) must retain its *complete*
    denominator and label. Never map it to the standard TREO role.
    """
    if cell.variable or not cell.header_tiers:
        return _table_quantity(cell.variable), cell.unit
    label = " ".join(part.text for part in cell.header_tiers)
    match = re.fullmatch(r"(.+?)\s+\((%|ppm|kg/t|t|Mt|kt|g/t)\)", label)
    if not match:
        return "unresolved_table_quantity", None
    return "printed:" + match[1], match[2]


def _deposit_band(lines, index):
    """A merged deposit label spans a closed, contiguous block of classes."""
    block = []
    for i in range(max(0,index-10),min(len(lines),index+11)):
        if not lines[i].strip() or lines[i].strip().lower()=="for personal use only":
            continue
        match = re.fullmatch(r"\s*(.*?)\s*\b(Measured|Indicated|Inferred|Subtotal)\s+([0-9.,\s]+)",lines[i])
        if not match:
            block.clear()
            if i>=index:
                return
            continue
        block.append((i, match))
        if match[2] != "Subtotal":
            continue
        if not any(j == index for j,_ in block):
            block.clear()
            continue
        if [m[2] for _,m in block] != ["Measured","Indicated","Inferred","Subtotal"]:
            return
        if len({len(m[3].split()) for _,m in block}) != 1:
            return
        pieces = [(j,m[1].strip()) for j,m in block if m[1].strip()]
        if pieces:
            return {"name":" ".join(s for _,s in pieces), "lines":[j+1 for j,_ in pieces],
                    "rows":[j+1 for j,_ in block]}
        return


def _local_band(document, page, row):
    lines = document.locate(page).text.splitlines()
    index = row.row_line-1
    for i in range(index-1,max(index-24,-1),-1):
        if re.search(r"\bDeposit\s+Classification\b",lines[i],re.I):
            return _deposit_band(lines,index)
        if re.match(r"\s*Table\s+\d",lines[i],re.I):
            break
        match = re.match(r"\s*(.+?)\s+Tonnes\s",lines[i])
        if match and lines[i+1].strip().startswith("Classification "):
            return {"name":match[1].strip(), "lines":[i+1]}
    return None


def _table_rows(document, page, complete_bands):
    rows = discover_page_rows(document, page=page, include_classified=True)
    yield from rows
    if not complete_bands:
        return
    found = {r.row_line for r in rows}
    for row in rows:
        band = _local_band(document,page,row)
        for line in (band or {}).get("rows", ()):
            if line in found:
                continue
            found.add(line)
            try:
                cells = bind_page_row(document,page=page,row_line=line,caption_line=row.caption_line)
            except DocumentError:
                continue
            if len(cells) == len(row.cells) and sum(bool(c.variable) for c in cells) >= 2:
                yield replace(row,row_line=line,cells=cells,strategy="closed deposit classification band")


def _bulk_panel(document, page, row, line):
    """Identify a classified bulk-tonnage axis, never assume a concentrate denominator."""
    masses = [c for c in row.cells if c.variable == "ore_mt" and c.unit in {"Mt","kt","t"}]
    if len(masses)!=1 or not masses[0].caption:
        return None
    mass = masses[0].to_dict()
    header = mass.get("header_anchor") or {}
    start = min(a["line"] for a in mass["caption_anchors"] if a["physical_page"] == page) if mass["caption_anchors"] and all(
        a["physical_page"]==page for a in mass["caption_anchors"]) else None
    if not start or start >= row.row_line or not re.search(r"\b(tonnes?|tonnage|ore)\b",header.get("text",""),re.I):
        return None
    lines = document.pages[page-1].splitlines()
    area = " ".join(lines[start-1:row.row_line])
    if not re.search(r"\bmineral resources?\b",area,re.I) or re.search(
            r"\b(?:reserve[sd]?|targets?|extractable|leachable|recoverable|concentrates?|products?|"
            r"recovery|exchangeable|beneficiated|wet|HMC|THM|HM|fraction|tailings?|distribution)\b|"
            r"heavy minerals?|%\s*of\s*TREO|size fraction",area,re.I):
        return None
    axis = mass["value_anchor"]
    if axis["physical_page"]!=page or axis["line"]!=row.row_line or axis["text"] not in line:
        return None
    return {"header":header,"mass":axis,"rule":"same-row-classified-resource-v1"}


def _table(document, page, method, complete_bands=False):
    for row in _table_rows(document,page,complete_bands):
        line = document.locate(page, line=row.row_line).text
        band = _local_band(document,page,row)
        labels = _CATEGORY.findall(line[:row.cells[0].value.start_column-1])
        axis = _bulk_panel(document,page,row,line) if labels and method=="native" else None
        for cell in row.cells:
            span = cell.value
            if line[span.start_column - 1:span.end_column] != span.text:
                raise ValueError("candidate span no longer matches original row")
            context = " ".join(s.text for s in (*cell.caption, *row.context_anchors))
            quantity, unit = _printed_role(cell)
            yield Reading(
                quantity, span.text, unit, method + ':' + DISCOVERY_RULE,
                page, span.locator, line, context,
                labels[-1] if labels else None, cell.chemical_basis,
                {"binding": cell.to_dict(), "strategy": row.strategy, "panel_scope": band, "bulk_axis": axis,
                 "context": [s.to_dict() for s in row.context_anchors]},
            )


_NUMBER = r"(?<![\w.,+−-])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_MEASURE = re.compile(
    rf"(?P<value>{_NUMBER})[ \t]*(?P<unit>million tonnes|tonnes per annum|tonnes?/yr|"
    r"kWh/t|MJ/t|kg/t|g/t|°C|MPa|kPa|hours?|minutes?|Mtpa|ktpa|tpa|ppm|%|km|Mt|kt|tonnes?)"
    r"(?![\w/])"
)
_MONEY = re.compile(
    rf"(?P<currency>A\$|US\$|AUD|USD|\$)\s*(?P<value>{_NUMBER})(?P<scale>\s*(?:million|billion|m|bn)\b)?"
    r"(?![\w/])", re.I,
)
_ANALYTE = re.compile(r"\s*(TREO|MREO|NdPr|DyTb|THM|HM|[A-Z][a-z]?[0-9₀-₉]*O[0-9₀-₉]+)\b")
_RECOVERY = re.compile(r"\brecover(?:y|ies)(?:\s+(?:of|was|is|at))?\s*[:=]?\s*$", re.I)
_LABELS = {
    "mineral_mention": re.compile(r"\b(?:monazite|xenotime|bastn[aä]site|zircon|ilmenite|rutile|apatite|allanite)\b", re.I),
    "geological_setting": re.compile(r"\b(?:carbonatite|regolith|ionic clay|ion[- ]adsorption clay|"
                                      r"mineral sands?|placer|weathering profile|pegmatite|alluvium)\b", re.I),
    "process_mention": re.compile(r"\b(?:flotation|leaching|solvent extraction|cracking|beneficiation|"
                                  r"hydrometallurgy|gravity separation|magnetic separation)\b", re.I),
    "study_mention": re.compile(r"\b(?:DFS|PFS|BFS|scoping study|(?:pre[- ]?)?feasibility study)\b", re.I),
}
_UNITS = {"°C": "process_temperature", "kWh/t": "specific_energy", "MJ/t": "specific_energy",
          "kPa": "pressure", "MPa": "pressure", "hours": "duration", "minutes": "duration",
          "km": "distance", "Mtpa": "annual_flow", "ktpa": "annual_flow", "tpa": "annual_flow",
          "tonnes per annum": "annual_flow", "tonnes/yr": "annual_flow"}


def _line_tokens(line):
    for name, pattern in _LABELS.items():
        for match in pattern.finditer(line):
            yield name, match.group(), None, match.span(), None
    for match in _MONEY.finditer(line):
        unit = (match["currency"] + " " + (match["scale"] or "").strip()).strip()
        yield "reported_currency_amount", match["value"], unit, match.span("value"), None
    for match in _MEASURE.finditer(line):
        unit = match["unit"]
        quantity = _UNITS.get(unit, "reported_quantity")
        analyte = _ANALYTE.match(line[match.end():])
        if unit == "%" and (_RECOVERY.search(line[:match.start()]) or
                            re.match(r"\s+recover(?:y|ies)\b", line[match.end():], re.I)):
            quantity = "process_recovery_pct"
        if analyte and re.match(r"\s*(?:[+−–-]|minus\b|excluding\b|including\b)", line[match.end()+analyte.end():]):
            analyte = None
        yield quantity, match["value"], unit, match.span("value"), analyte[1] if analyte else None


def _classified_readings(page, text):
    """Bind native mass and grade to one clause. Neither authorizes an estimate."""
    lines = text.splitlines()
    from .sand_layout import sand_tokens
    for cell in sand_tokens([text]):
        n,start = cell["line"],cell["column"]
        address = f"PDF page {page}, line {n}, columns {start}-{start+len(cell['raw'])-1}"
        yield Reading(cell["role"],cell["raw"],"%","native:bulk",page,address,lines[n-1],
                      "\n".join(lines[cell["header"][0]-2:n]),cell["category_token"],None,dict(cell,page=page))
    for match in classified_pairs(text):
        top = text.count("\n",0,match.start())
        bottom = top + match[0].count("\n")
        quote = "\n".join(lines[top:bottom+1])
        address = {}
        for field in ("mass", "grade"):
            begin, end = match.span(field)
            line = text.count("\n", 0, begin) + 1
            origin = text.rfind("\n", 0, begin) + 1
            address[field] = f"PDF page {page}, line {line}, columns {begin+1-origin}-{end-origin}"
        for key, unit, quantity, species in (("mass", "mu", "ore_mass", "ORE"),
                                             ("grade", "gu", "treo_grade", "TREO")):
            yield Reading(quantity, match[key], match[unit], "native:classified resource", page, address[key],
                          quote, quote, match["label"], species, {"co_reported": address})


def _page_readings(document, page, text, method):
    occupied = set()
    if method == "ocr":
        # Keep native layout caches untouched. Do not infer cross-page
        # continuity between different rendering methods.
        only = ("",) * (page - 1) + (text,)
        document = PDFDocument(document.source_sha256, only, document.runtime)
    for reading in _table(document, page, method):
        occupied.add(reading.locator)
        yield reading
    if method == "native":
        for reading in _classified_readings(page, text):
            if reading.locator not in occupied:
                occupied.add(reading.locator)
                yield reading
        for row in read_deposit_table_coordinate_candidates(document, [page]):
            yield Reading(
                "coordinates", row["latitude"] + ", " + row["longitude"], "degrees",
                "deposit-table", page, row["locator"], row["quote"], row["name"],
                metadata={"geometry_role": row["location_role"], "latitude": row["latitude"],
                          "longitude": row["longitude"], "datum": None, "crs": None},
            )
    for number, line in enumerate(text.splitlines(), start=1):
        for name, value, unit, (start, end), analyte in _line_tokens(line):
            address = f"PDF page {page}, line {number}, columns {start+1}-{end}"
            if address not in occupied:
                yield Reading(name, value, unit, method, page, address, line, line, species=analyte)


def _pages(document: PDFDocument, pages):
    lookup = {row.page: row for row in document.ocr_pages}
    requested = tuple(pages) if pages is not None else range(1, len(document.pages) + 1)
    if not requested or any(type(n) is not int or not 1 <= n <= len(document.pages) for n in requested):
        raise ValueError("invalid physical PDF page selection")
    for page in sorted(set(requested)):
        text = document.locate(page).text
        method, metadata = "native", {"runtime": document.runtime}
        if not text.strip() and (row := lookup.get(page)):
            metadata.update(reason=row.reason, ocr=asdict(row.runtime) if row.runtime else None)
            method, text = "ocr", row.text if row.status == "CANDIDATE" and row.text else ""
        yield ({"page": page, "method": method, "text_sha256": digest(text.encode()).hexdigest(),
                "status": "read" if text.strip() else "unreadable", "metadata": metadata},
               tuple(_page_readings(document, page, text, method)) if text.strip() else ())


def _csv(content, sha):
    source = DocumentCache().csv(content, sha)
    headings = source.rows[0]
    if not all(label.strip() for label in headings) or len(set(headings)) != len(headings):
        raise ValueError("CSV requires distinct, explicit headers")
    for column, label in enumerate(headings, start=1):
        header = source.locate(1, column)
        match = re.fullmatch(r"(.+?)\s*\(([^()]+)\)", label)
        name, unit = (match[1], match[2]) if match else (label, None)
        for row, values in enumerate(source.rows[1:], start=2):
            token = source.locate(row, column)
            if token.text.strip():
                yield Reading(name, token.text, unit, "csv", None, token.locator, token.text,
                              " ".join(values), metadata={"header": label, "header_locator": header.locator})


def _wfs(content, dataset, identity):
    location = read_state_wfs_location(content, dataset, str(identity))
    longitude, latitude = location["axes"][1]["coordinates"]
    location.update(geometry_role=location["location_role"], latitude=latitude, longitude=longitude)
    locator = location["native_locator"]["pointer"]
    # A JSON pointer is the locator. Keep the original numeric tokens in the
    # native axes rather than manufacturing a verbatim, re-serialized quote.
    return Reading("coordinates", latitude + ", " + longitude, "degrees", dataset, None, locator,
                   location["native_name"], location["native_name"], metadata=location)


def _project_index(db):
    names = db.execute("""
        SELECT id,name FROM graph_node WHERE kind='Project'
        UNION SELECT n.id,a.alias FROM graph_node n JOIN node_alias a ON a.node_id=n.id
        WHERE n.kind='Project' ORDER BY 1,2""")
    return [(pid, re.compile(r"(?<!\w)" + re.escape(" ".join(name.split())) + r"(?!\w)", re.I))
            for pid, name in names if name.strip()]


def _match(names, text):
    clean = " ".join(text.split())
    return sorted({pid for pid, pattern in names if pattern.search(clean)})


def _caption_index(db):
    """Restrict shortened company-independent names to titled resource tables."""
    index = {}
    for pid, name in db.execute("SELECT id,name FROM graph_node WHERE kind='Project'"):
        main, _, qualifier = name.partition(" — ")
        stem = re.sub(r"(?: Rare Earths?(?:-(?:Phosphate|Uranium|Mineral Sands))?| REE)? Project$", "", main, flags=re.I)
        if len(stem.split()) < 2:
            continue
        scope = re.sub(r" (?:resource )?scope$", "", qualifier, flags=re.I)
        index.setdefault(stem.casefold(), []).append((pid,scope.casefold()))
    return index


def _address(names, titles, reading):
    found = _match(names,reading.scope_text)
    spans = reading.metadata.get("binding",{}).get("caption_anchors",())
    if not spans:
        return found
    caption = " ".join(" ".join(s["text"].split()) for s in spans)
    match = re.match(r"Table \d+[.:] +(.+?)(?: (?:WA|NSW|VIC|SA|QLD|NT))?(?: Global)? Mineral Resource Estimate\b",
                     caption,re.I)
    if not match:
        return found
    band = (reading.metadata.get("panel_scope") or {}).get("name","").casefold()
    candidates = titles.get(match[1].casefold(),())
    qualified = {pid for pid,scope in candidates
                 if not scope or band==scope or band in {scope+" op",scope+" ug",scope+" total"}}
    return sorted(set(found) | qualified)


def _save_reading(db, sha, project_id, reading, matches, eligible=False):
    bound = matches == [project_id]
    panel = reading.metadata.get("panel_scope") or {}
    aid = anchor(db, sha, reading.page, reading.locator, reading.quote, {"reader": reading.method})
    # A single name hit only identifies a candidate even within a caption.
    # For an ambiguous or unmatched subject the version is the subject, and
    # the project remains the routing key for review.
    statement, scope, material = None, panel.get("name"), None
    binding = reading.metadata.get("binding") or {}
    if (bound and eligible and reading.metadata.get("bulk_axis") and reading.category
            and reading.quantity in {"ore_mass","oxide_grade","treo_grade"} and binding.get("variable")):
        spans = binding.get("caption_anchors", [])
        statement = caption_statement(db, project_id, sha, spans)
        if statement:
            scope = scope or " ".join(" ".join(a["text"].split()) for a in spans)
            material = "WHOLE_ORE"
    fid = fact(db, project_id, reading.quantity, reading.value, unit=reading.unit,
               statement_id=statement, material=material,
               subject_id=project_id if bound else sha, anchor_id=aid, status="candidate",
               origin=READER, category=reading.category, species=reading.species, scope=scope,
               metadata={**reading.metadata, "method": reading.method, "name_hits": matches,
                         "scope": "local mention" if bound else "document route only",
                         "units_policy": UNIT_POLICY}, **_measure(reading))
    insert(db, "fact_validation", fact_id=fid, purpose="scientific", rule=READER, version="2",
           status="candidate", reason=("scope and scientific validation required" if bound
                                       else "ambiguous or unbound source subject"))
    return fid


def _version(db, sha, pages, media, metadata):
    existing = db.execute("SELECT pages FROM document_version WHERE sha256=?", (sha,)).fetchone()
    if not existing:
        document(db, sha, **metadata, integrity="EXACT_SHA", pages=pages, media_type=media,
                 cas_path=f"objects/{sha}")
    elif pages and existing[0] and pages != existing[0]:
        raise ValueError("registered page count disagrees with document")


def _persist(db, sha, project_id, pages, readings, decision, source, parser):
    names = _project_index(db)
    titles = _caption_index(db)
    addressed = [(row, _address(names, titles, row)) for row in readings]
    fingerprint = key(pages, [(asdict(r), hits) for r, hits in addressed])
    read = key(READER, parser, sha, project_id, fingerprint, decision.decision_id, source)
    insert(db, "document_provenance", sha256=sha, receipt_id=read, project_id=project_id,
           temporal_status=decision.status, metadata=source)
    insert(db, "document_read", id=read, sha256=sha, project_id=project_id, cutoff=decision.cutoff,
           reader=READER, parser_sha256=parser, temporal_decision=decision.to_dict(), fingerprint=fingerprint)
    for page in pages:
        insert(db, "read_page", read_id=read, **page)
    ids = set()
    for reading, matches in addressed:
        fid = _save_reading(db, sha, project_id, reading, matches, decision.status=="ELIGIBLE")
        insert(db, "read_fact", read_id=read, fact_id=fid, scope_match=int(matches == [project_id]))
        ids.add(fid)
    unreadable = [p["page"] for p in pages if p["status"] == "unreadable"]
    return {"read_id": read, "reader": READER, "parser_sha256": parser, "fingerprint": fingerprint,
            "project_id": project_id, "source_sha256": sha, "temporal_status": decision.status,
            "pages": len(pages), "unreadable_pages": unreadable, "candidates": len(ids),
            "fact_sha256": key(sorted(ids)), "status": "partial" if unreadable else "read"}


def ingest_document(db, cas, sha256, project_id, *, cutoff, published_at=None, acquired_at=None,
                    title=None, url=None, pages=None, ocr: OCRConfig | None = None,
                    evidence=(), dataset=None, identity=None):
    """Read a CAS PDF (physical pages), CSV (dataset="csv") or a state WFS feature.

    The caller owns the Store transaction and supplies existing same-version
    temporal proofs if available. Re-reading with a different cutoff records a
    different decision without duplicating the anchored observations.
    """
    if not db.in_transaction:
        raise RuntimeError("ingest_document requires Store.transaction()")
    if not db.execute("SELECT 1 FROM graph_node WHERE kind='Project' AND id=?", (project_id,)).fetchone():
        raise ValueError("ingest route requires a registered Project")
    content = ContentStore(Path(cas)).read(sha256)
    metadata = dict(published_at=published_at, acquired_at=acquired_at, title=title, url=url)
    proofs = tuple(evidence)
    decision = evaluate_temporal(source_sha256=sha256, cutoff=cutoff, publication_date=published_at,
                                 acquired_at=acquired_at, observation_role="DOCUMENT", evidence=proofs)
    parser = _parser_key()
    if dataset == "csv":
        if any(option is not None for option in (identity, pages, ocr)):
            raise ValueError("a CSV import reads the complete file")
        records, readings = [], list(_csv(content, sha256))
        count, media = None, "text/csv"
    elif dataset is not None:
        if identity is None or pages is not None or ocr is not None:
            raise ValueError("state WFS requires an identity and no PDF options")
        records, readings = [], [_wfs(content, dataset, identity)]
        count, media = None, "application/geo+json"
    else:
        if identity is not None:
            raise ValueError("missing WFS dataset")
        pdf = DocumentCache().pdf(content, sha256, ocr=ocr)
        records, readings = [], []
        for record, observations in _pages(pdf, pages):
            records.append(record)
            readings.extend(observations)
        count, media = len(pdf.pages), "application/pdf"
    _version(db, sha256, count, media, metadata)
    if media == 'application/pdf':
        record_cover(db, sha256, pdf.pages[0])
    source = dict(**metadata, integrity="EXACT_SHA", media_type=media, pages=count,
                  cas_path=f"objects/{sha256}", evidence=sorted([asdict(p) for p in proofs], key=key))
    return _persist(db, sha256, project_id, records, readings, decision, source, parser)


def _parser_key():
    return parser_source_fingerprint(
        "document_intake.py", "resource_witness.py", "documents.py", "native_table_discovery.py",
        "resource_table_binding.py", "resource_table_layout.py", "sand_layout.py", "normalization.py", "native_geography.py",
    )


def _links(db):
    """Determine local search windows using source-pinned estimates only."""
    sql = """SELECT DISTINCT v.sha256,f.project_id,v.pages,v.published_at,v.acquired_at,a.page
        FROM fact f JOIN evidence_anchor a ON a.id=f.anchor_id JOIN document_version v USING(sha256)
        JOIN document_provenance d ON d.sha256=a.sha256 AND d.project_id=f.project_id
        WHERE v.integrity='EXACT_SHA' AND v.media_type='application/pdf' AND d.temporal_status='ELIGIBLE'
        AND f.status NOT IN ('model','conflict','experimental') AND a.page BETWEEN 1 AND v.pages
        AND (f.quantity='mre_scope' OR f.quantity GLOB 'el_*' OR
             (f.quantity='latest_announcement' AND lower(a.quote) LIKE '%mineral resource estimate%'))
        ORDER BY 1,2,6"""
    windows = {}
    for sha,pid,size,published,acquired,page in db.execute(sql):
        budget = windows.setdefault((sha,pid,size,published,acquired),set())
        budget.update(range(max(1,page-1),min(size,page+1)+1))
    return windows


def _linked_rows(db, doc, pid, pages, names, titles):
    previous = set(db.execute("""SELECT locator,value FROM observation_evidence
        WHERE sha256=? AND project_id=? AND subject_id=project_id AND origin<>?""",
                              (doc.source_sha256,pid,READER)))
    for page in pages:
        for reading in _table(doc,page,"native",complete_bands=True):
            binding = reading.metadata["binding"]
            if not binding.get("variable") or not reading.unit or not binding.get("caption_anchors"):
                continue
            if (reading.locator,reading.value) in previous or _address(names,titles,reading)!=[pid]:
                continue
            caption = " ".join(s["text"] for s in binding["caption_anchors"])
            if re.search(r"\bmineral resources?\b",caption,re.I) and not re.search(
                    r"\b(reserves?|targets?)\b",caption,re.I):
                yield reading


def linked_pdf_proof(store, ref, sha, url, acquired):
    """Replay either one capture or a dated publisher edition in a batch receipt."""
    from .issuer_publication import PUBLICATION_SCHEMA, verify_publisher_edition
    from .public_intake_schedule import verify_intake_objects
    from .public_source_intake import RECEIPT_SCHEMA

    zone = ZoneInfo("Asia/Taipei")
    receipt = json.loads(store.read(ref))
    if receipt.get("schema") != RECEIPT_SCHEMA:
        return validate_capture_proof(store, ref, sha, zone)
    row, = [r for r in receipt["entries"] if r["url"] == url and r["status"] == "FETCHED"]
    captured = row["response"]
    if (not url or not acquired or row["transport"] != "http" or captured["status"] != "FETCHED"
            or (captured["final_url"],captured["http_status"],captured["response_mime"]) != (url,200,"application/pdf")
            or captured["sha256"] != sha or captured["at"] != acquired):
        raise IntegrityError("Intake row does not attest this PDF edition")
    verify_intake_objects(store,row)
    record = dict(schema=PUBLICATION_SCHEMA,kind="ASX_DATED_EDITION_PATH",source_sha256=sha,capture_sha256=ref)
    edition = dict(sha256=sha,url=url,final_url=url,receipt_sha256=ref,acquired_at=acquired)
    return verify_publisher_edition(record,receipt=dict(requested_url=url,final_url=captured["final_url"]),
                                    edition=edition,timezone=zone,reference_sha=ref)


def ingest_linked(db, cas):
    """Revisit estimate panels, retaining candidates with a unique local title and explicit units."""
    if not db.in_transaction:
        raise RuntimeError("linked readings require a Store transaction")
    cutoff, = db.execute("SELECT max(cutoff) FROM study_context").fetchone()
    if not cutoff:
        return {}
    names, titles = _project_index(db), _caption_index(db)
    keys = key([(pid,pattern.pattern) for pid,pattern in names],titles)
    parser = _parser_key()
    windows = _links(db)
    counts = Counter()
    attempts = []
    cache = DocumentCache()
    for (sha,pid,size,pub,acq), pages in windows.items():
        refs = [r[0] for r in db.execute("""SELECT receipt_id FROM document_provenance
            WHERE sha256=? AND project_id=? AND temporal_status='ELIGIBLE'
            AND json_extract(metadata,'$.decision_id') IS NOT NULL ORDER BY receipt_id""",(sha,pid))]
        url, = db.execute("SELECT url FROM document_version WHERE sha256=?",(sha,)).fetchone()
        method = key(parser,keys,sorted(pages),cutoff,pub,acq,url,refs)
        stored = db.execute("""SELECT receipt_id FROM document_provenance
            WHERE sha256=? AND project_id=? AND json_extract(metadata,'$.panel_request')=?""",
                            (sha,pid,method)).fetchone()
        if stored:
            attempts.append(stored[0])
            continue
        proofs = []
        for ref in refs:
            try:
                proofs.append(linked_pdf_proof(ContentStore(Path(cas)),ref,sha,url,acq))
            except (FileNotFoundError, IntegrityError, ValueError, KeyError, TypeError):
                continue
        decision = evaluate_temporal(source_sha256=sha,cutoff=cutoff,publication_date=pub,
                                     acquired_at=acq,observation_role="DOCUMENT",evidence=proofs)
        if decision.status != "ELIGIBLE":
            counts["time"] += 1
            continue
        try:
            doc = cache.pdf(ContentStore(Path(cas)).read(sha),sha)
        except (DocumentError, FileNotFoundError):
            counts["source"] += 1
            continue
        if len(doc.pages) != size:
            raise ValueError("registered page count disagrees with linked document")
        readings = list(_linked_rows(db,doc,pid,sorted(pages),names,titles))
        records = [dict(page=n,method="native",text_sha256=digest(doc.pages[n-1].encode()).hexdigest(),
                        status="read" if doc.pages[n-1].strip() else "unreadable", metadata={"runtime":doc.runtime})
                   for n in sorted(pages)]
        result = _persist(db,sha,pid,records,readings,decision,
                          {"panel_request":method,"integrity":"EXACT_SHA","evidence":[asdict(p) for p in proofs]},parser)
        attempts.append(result["read_id"])
    return {"routes":len(windows),"pages":sum(map(len,windows.values())),"blocked":dict(counts),
            "read_ids":attempts,"candidates":db.execute("""SELECT count(DISTINCT fact_id) FROM read_fact
             WHERE read_id IN (SELECT value FROM json_each(?))""",(json.dumps(attempts),)).fetchone()[0]}
