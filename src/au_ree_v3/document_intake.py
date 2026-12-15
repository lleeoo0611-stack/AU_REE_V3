"""Capture anchored observations from immutable editions in a Store transaction.

A project_id routes a read. It does not establish scientific scope. Unresolved
observations belong to the document and stay candidates even on an eligible date.
"""
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from hashlib import sha256 as digest
from pathlib import Path
import re

from .contracts.temporal import evaluate_temporal
from .documents import DocumentCache, OCRConfig, PDFDocument
from .native_geography import read_deposit_table_coordinate_candidates, read_state_wfs_location
from .native_table_discovery import DISCOVERY_RULE, discover_page_rows
from .normalization import UNIT_POLICY, exact_unit_exponent, reported_interval
from .pdf_parse_cache import parser_source_fingerprint
from .sources import ContentStore
from .research_features import record_cover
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
READER = "document-observations-v1"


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


def _table(document, page, method):
    for row in discover_page_rows(document, page=page, include_classified=True):
        line = document.locate(page, line=row.row_line).text
        labels = _CATEGORY.findall(line[:row.cells[0].value.start_column-1])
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
                {"binding": cell.to_dict(), "strategy": row.strategy,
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
        yield quantity, match["value"], unit, match.span("value"), analyte[1] if analyte else None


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


def _save_reading(db, sha, project_id, reading, matches):
    bound = matches == [project_id]
    aid = anchor(db, sha, reading.page, reading.locator, reading.quote, {"reader": reading.method})
    # A single name hit only identifies a candidate even within a caption.
    # For an ambiguous or unmatched subject the version is the subject, and
    # the project remains the routing key for review.
    fid = fact(db, project_id, reading.quantity, reading.value, unit=reading.unit,
               subject_id=project_id if bound else sha, anchor_id=aid, status="candidate",
               origin=READER, category=reading.category, species=reading.species,
               metadata={**reading.metadata, "method": reading.method, "name_hits": matches,
                         "scope": "local mention" if bound else "document route only",
                         "units_policy": UNIT_POLICY}, **_measure(reading))
    insert(db, "fact_validation", fact_id=fid, purpose="scientific", rule=READER, version="1",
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
    addressed = [(row, _match(names, row.scope_text)) for row in readings]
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
        fid = _save_reading(db, sha, project_id, reading, matches)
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
    parser = parser_source_fingerprint(
        "document_intake.py", "documents.py", "native_table_discovery.py", "resource_table_binding.py",
        "resource_table_layout.py", "normalization.py", "native_geography.py",
    )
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
