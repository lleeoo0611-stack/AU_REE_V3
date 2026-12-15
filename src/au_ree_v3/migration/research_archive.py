"""Authenticated historical import into Store. No projection code runs on import.

The archive tables preserve ordering, null/absent distinctions and dispositions
for an inverse audit. Observations, sources and evidence live in the same
tables as new research. A display badge cannot confer research eligibility.
"""

import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import re

from ..contracts import ContractViolation
from ..research_graph import anchor, document, edge, encode, fact, insert, key, node

RECEIPT_SHA256 = "37229a68e1af3f6f89828325a63afc883c9b666612e0c49375e92eb3fb932234"
_SECTIONS = ("mre_details", "disclosure_details", "review")
_ENTRY = {"raw_value", "raw_unit", "statement_date", "statement_id", "scope", "basis", "category",
          "value", "unit", "origin", "material", "lineage_id", "formal_key", "evidence"}
_EVIDENCE = {"sha256", "locator", "page", "quote", "metadata", "url", "published_at"}
_DECIMAL = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?")


def _without(data, fields):
    return {k: v for k, v in data.items() if k not in fields}


def _digest(data):
    return hashlib.sha256(encode(data).encode("utf8")).hexdigest()


def _verify(path, sha):
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != sha:
        raise ContractViolation(f"archive object digest mismatch: {path.name}")


def _read(path, sha):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ContractViolation(f"archive metadata digest mismatch: {path.name}")
    return gzip.decompress(data) if data.startswith(b"\x1f\x8b") else data


def _editions(objects, corpus_sha, routing):
    corpus = json.loads(_read(objects / corpus_sha, corpus_sha))
    sha = corpus["editions"]
    editions = json.loads(_read(objects / sha, sha))
    pages = {r["sha256"]: r["pages"] for r in routing["documents"]}
    if len(pages) != len(routing["documents"]) or set(pages) != {r["sha256"] for r in editions}:
        raise ContractViolation("document inventory and physical page ledger differ")
    for sha in sorted(pages.keys() | {r["receipt_sha256"] for r in editions}):
        _verify(objects / sha, sha)
    return editions, pages


def _register_capture(db, batch, ordinal, edition):
    sha = edition["sha256"]
    receipt = edition["receipt_sha256"]
    temporal = edition["temporal_decision"]
    if temporal["source_sha256"] != sha:
        raise ContractViolation("temporal decision for another edition")
    insert(db, "archive_capture", batch_id=batch, ordinal=ordinal, sha256=sha,
           receipt_id=receipt, url=edition["url"], final_url=edition["final_url"],
           publication_date=temporal["publication_date"], public_by=temporal["earliest_proven_public_date"],
           acquired_at=temporal["acquired_at"], reacquired_at=temporal["reacquired_at"],
           decision_id=temporal["decision_id"], cutoff=temporal["cutoff"],
           policy=temporal["policy_version"], status=temporal["status"], reason=temporal["reason"],
           metadata=_without(edition, {"sha256", "receipt_sha256", "url", "final_url", "project_ids"}))
    for project in edition["project_ids"] or [None]:
        insert(db, "document_provenance", sha256=sha, receipt_id=receipt, project_id=project,
               temporal_status=temporal["status"], metadata={"decision_id": temporal["decision_id"]})


def _documents(db, batch, objects, editions, pages, rows):
    # A source can have many URLs and captures, including unrelated publication
    # claims. Do not invent one publication date from the acquisition timestamp.
    sources = {}
    for edition in editions:
        sources.setdefault(edition["sha256"], []).append(edition)
    for sha, group in sources.items():
        publications = {e["temporal_decision"]["publication_date"] for e in group} - {None, ""}
        first = min(group, key=lambda e: (e["temporal_decision"]["acquired_at"] or "~", e["receipt_sha256"]))
        document(db, sha, pages=pages[sha], url=first["final_url"], cas_path=f"cas/objects/{sha}",
                 acquired_at=first["temporal_decision"]["acquired_at"], media_type="application/pdf",
                 published_at=next(iter(publications)) if len(publications) == 1 else None,
                 integrity="EXACT_SHA")
    for ordinal, edition in enumerate(editions):
        _register_capture(db, batch, ordinal, edition)
    missing = []
    proofs = {_source(row[-1]["evidence"]) for row in rows} - {None}
    for sha in sorted(proofs - pages.keys()):
        if not re.fullmatch("[a-f0-9]{64}", sha):
            raise ContractViolation("invalid source identifier")
        if (objects / sha).is_file():
            _verify(objects / sha, sha)
            document(db, sha, cas_path=f"cas/objects/{sha}", integrity="EXACT_SHA")
        else:
            document(db, sha, integrity="unconfirmed")
            missing.append(sha)
    return missing


def _source(proof):
    return proof.get("sha256") or proof.get("registry_sha256") or proof.get("source_sha256")


def _entries(snapshot):
    for project in snapshot["projects"]:
        pid = project["project_id"]
        for field, disposition in sorted(project["cells"].items()):
            for ordinal, item in enumerate(disposition["entries"]):
                yield pid, "cells", field, ordinal, item
        for section in _SECTIONS:
            for ordinal, item in enumerate(project.get(section, [])):
                yield pid, section, "", ordinal, item


def _project(db, batch, ordinal, project):
    pid = node(db, project["project_id"], "Project", project["name"])
    extras = _without(project, {"cells", "name", "project_id", "legacy_review", *_SECTIONS})
    # Keep empty sections distinct from absent sections without copying entries.
    extras.update({section: [] for section in _SECTIONS if section in project})
    insert(db, "archive_project", batch_id=batch, project_id=pid, ordinal=ordinal,
           name=project["name"], metadata=extras)
    for field, cell in sorted(project["cells"].items()):
        insert(db, "archive_disposition", batch_id=batch, project_id=pid, field=field,
               status=cell["status"], reason=cell["status_reason"],
               metadata=_without(cell, {"entries", "status", "status_reason"}))
    for i, review in enumerate(project["legacy_review"]):
        insert(db, "archive_review", batch_id=batch, project_id=pid, ordinal=i, **review)


def _lineage(rows, formal):
    pending = {(r["project_id"], r["legacy_column_id"]): r for r in formal}
    if not pending or len(pending) != len(formal):
        raise ContractViolation("absent or duplicate formal lineage")
    for project, _, _, _, entry in rows:
        ref = entry.get("formal_key")
        if not ref:
            continue
        expected = pending.pop(tuple(ref), None)
        if (not expected or project != ref[0] or expected["result"] != "MATCH"
                or expected["formal_value"] != entry["value"]
                or expected["formal_lineage_id"] != entry["lineage_id"]
                or entry["origin"] not in {"FORMAL_DERIVED", "FORMAL_SELECTION"}):
            raise ContractViolation(f"invalid or duplicate formal entry {ref}")
    if pending:
        raise ContractViolation("unmigrated formal entries")


def _record(db, batch, project, section, field, ordinal, entry):
    proof = entry["evidence"]
    aux = proof.get("metadata", {})
    anchor_id = anchor(db, _source(proof), proof.get("page"), proof.get("locator"), proof.get("quote"), aux)
    formal = entry["formal_key"][1] if "formal_key" in entry else None
    quantity = field or formal or entry.get("legacy_id") or section
    ident = key(batch, project, section, field, ordinal)
    statement = entry["statement_id"] or None
    if statement:
        node(db, statement, "ResourceStatement")
    value = entry["value"]
    numeric = value if _DECIMAL.fullmatch(value) else None
    date = entry["statement_date"] if entry.get("date_basis") in {"EFFECTIVE_DATE", "ESTIMATE_EFFECTIVE_DATE"} else None
    status = "formal" if formal else "candidate"
    fact(db, project, quantity, value, id=ident, unit=entry["unit"], numeric_value=numeric,
         normalized_value=numeric, normalized_unit=entry["unit"] if numeric else None,
         statement_id=statement, scope=entry["scope"], material=entry.get("material"),
         basis=entry["basis"], species=entry["basis"] if field.startswith("el_") else None,
         category=entry["category"], cutoff=aux.get("cutoff") or aux.get("cutoff_grade"),
         effective_date=date, precision=entry.get("native_precision"), uncertainty=aux.get("rounding_interval"),
         anchor_id=anchor_id, status=status, origin=entry["origin"], lineage_id=entry.get("lineage_id"),
         metadata=_without(entry, _ENTRY))
    insert(db, "fact_validation", fact_id=ident, purpose="historical-research",
           rule="immutable-lineage", version=batch, status=status,
           reason="exact-value-and-lineage" if formal else "no-formal-entitlement")
    insert(db, "archive_entry", fact_id=ident, batch_id=batch, project_id=project, section=section,
           field=field, ordinal=ordinal, formal_variable=formal, raw_value=entry["raw_value"],
           raw_unit=entry["raw_unit"], statement_date=entry["statement_date"],
           formula_id=entry.get("formula_id") or aux.get("formula_id"),
           formula_sha256=entry.get("formula_sha256") or aux.get("formula_registry_sha256"),
           temporal_decision_id=entry.get("temporal_decision_id") or proof.get("temporal_decision_id")
           or aux.get("temporal_decision_id"), published_at=proof.get("published_at"), url=proof.get("url"),
           entry_sha256=_digest(entry), evidence_fields=sorted(_EVIDENCE.intersection(proof)),
           evidence_extra=_without(proof, _EVIDENCE))


def _records(db, sql, batch):
    cursor = db.execute(sql, (batch,))
    fields = [c[0] for c in cursor.description]
    for row in cursor:
        yield dict(zip(fields, row, strict=True))


def _decode(row):
    proof = json.loads(row["evidence_extra"])
    for name in json.loads(row["evidence_fields"]):
        proof[name] = json.loads(row["anchor_meta"]) if name == "metadata" else row[name]
    entry = json.loads(row["metadata"])
    entry.update(evidence=proof, statement_id=row["statement_id"] or "")
    for name in ("value", "unit", "origin", "basis", "category", "scope",
                 "raw_value", "raw_unit", "statement_date"):
        entry[name] = row[name]
    for name in ("material", "lineage_id"):
        if row[name] is not None:
            entry[name] = row[name]
    if row["formal_variable"]:
        entry["formal_key"] = [row["project_id"], row["formal_variable"]]
    if (row["status"] == "formal") != bool(row["formal_variable"]) or _digest(entry) != row["entry_sha256"]:
        raise ContractViolation(f"archive row differs from its source: {row['fact_id']}")
    return entry


def restore_archive(db, batch_id):
    """Inverse for audit only. No source files are read."""
    (header,) = db.execute("SELECT header FROM archive_batch WHERE batch_id=?", (batch_id,)).fetchone()
    saved = json.loads(header)
    projects = {}
    for pid, name, extra in db.execute(
            "SELECT project_id,name,metadata FROM archive_project WHERE batch_id=? ORDER BY ordinal", (batch_id,)):
        projects[pid] = dict(json.loads(extra), project_id=pid, name=name, legacy_review=[], cells={})
    saved["projects"] = list(projects.values())
    for row in _records(db, """SELECT project_id,legacy_id,outcome,reason,value,view
                              FROM archive_review WHERE batch_id=? ORDER BY ordinal""", batch_id):
        projects[row.pop("project_id")]["legacy_review"].append(row)
    for pid, field, status, reason, extras in db.execute(
            "SELECT project_id,field,status,reason,metadata FROM archive_disposition WHERE batch_id=?", (batch_id,)):
        projects[pid]["cells"][field] = dict(json.loads(extras), entries=[], status=status, status_reason=reason)
    for row in _records(db, """SELECT e.*,f.*,a.sha256,a.page,a.locator,a.quote,a.metadata AS anchor_meta
                               FROM archive_entry e JOIN fact f ON e.fact_id=f.id AND e.project_id=f.project_id
                               JOIN evidence_anchor a ON a.id=f.anchor_id
                               WHERE e.batch_id=? ORDER BY e.ordinal""", batch_id):
        project = projects[row["project_id"]]
        target = project[row["section"]]
        if row["section"] == "cells":
            target = target[row["field"]]["entries"]
        if len(target) != row["ordinal"]:
            raise ContractViolation("archive sequence discontinuity")
        target.append(_decode(row))
    return saved


def _write(db, snapshot, proof, formal, objects, editions, pages):
    batch_id = snapshot["candidate_id"]
    evidence = proof["evidence"]
    rows = list(_entries(snapshot))
    _lineage(rows, formal)
    insert(db, "archive_batch", batch_id=batch_id, cutoff=snapshot["cutoff"],
           payload_sha256=proof["replay"]["outputs"]["census_candidate_r364.json.gz"],
           formal_sha256=evidence["formal"], corpus_sha256=evidence["archive"],
           header=_without(snapshot, {"projects"}))
    for ordinal, project in enumerate(snapshot["projects"]):
        _project(db, batch_id, ordinal, project)
    missing = _documents(db, batch_id, objects, editions, pages, rows)
    for row in rows:
        _record(db, batch_id, *row)
    restored = restore_archive(db, batch_id)
    restored_sha = _digest(restored)
    if restored_sha != _digest(snapshot):
        raise ContractViolation("lossless archive reconciliation failed")
    projects = restored["projects"]
    entries = sum(section == "cells" for _, section, *_ in rows)
    present = sum(c["status"] == "PRESENT" for p in projects for c in p["cells"].values())
    return dict(batch_id=batch_id, projects=len(projects), present=present, entries=entries,
                details=len(rows) - entries, formal=len(formal), dispositions=sum(len(p["cells"]) for p in projects),
                pdfs=len(pages), pages=sum(pages.values()), captures=len(editions),
                acquisition_receipts=len({e["receipt_sha256"] for e in editions}), missing_auxiliary=missing,
                reconstructed_sha256=restored_sha, original_sha256=_digest(snapshot))


def import_archive(db, board, formal, sources):
    """Only a pinned archive and matching formal ledger can restore formal status.

    The caller owns the surrounding Store transaction. Hashing also covers
    unassigned documents and original acquisition receipts. A missing ancillary
    reference is preserved as unconfirmed, never substituted by another edition.
    """
    if not db.in_transaction:
        raise RuntimeError("migration requires a Store transaction")
    directory = Path(formal).parent
    proof = json.loads(_read(directory / "round_summary_r364.json", RECEIPT_SHA256))
    evidence = proof["evidence"]
    digest = proof["replay"]["outputs"]["census_candidate_r364.json.gz"]
    snapshot = json.loads(_read(Path(board), digest))
    if snapshot["candidate_id"] != proof["candidate_id"] or snapshot["cutoff"] != proof["cutoff"]:
        raise ContractViolation("unexpected release identity or cutoff")
    lineage = list(csv.DictReader(io.StringIO(_read(Path(formal), evidence["formal"]).decode("utf-8"))))
    routing = json.loads(_read(directory / "census_routing_r360.json.gz", evidence["routing"]))
    objects = Path(sources) / "cas" / "objects"
    editions, pages = _editions(objects, evidence["archive"], routing)
    db.execute("SAVEPOINT archive_import")
    try:
        return _write(db, snapshot, proof, lineage, objects, editions, pages)
    except BaseException:
        db.execute("ROLLBACK TO archive_import")
        raise
    finally:
        db.execute("RELEASE archive_import")


def _dependencies(metadata, proof):
    for source, payload in (("entry", metadata), ("evidence", proof)):
        for role in ("input_observation_ids", "input_ids", "source_lineage_ids"):
            for i, ident in enumerate(payload.get(role, [])):
                yield f"{source}.{role}", i, ident
    for i, item in enumerate(proof.get("operands", [])):
        lineage = item.get("lineage_id") or item.get("derived_lineage_id")
        if lineage:
            yield "operand.lineage", i, lineage


def _located_input(db, row, proof, ref):
    # Some versions used the operand record hash as ID instead of the
    # observation hash. Rebind only to a unique exact printed observation.
    for item in proof.get("operands", []):
        if ref not in {_digest(item), item.get("lineage_id"), item.get("derived_lineage_id")}:
            continue
        source = item.get("evidence", item)
        matches = db.execute("""SELECT f.id FROM fact f JOIN evidence_anchor a ON a.id=f.anchor_id
            WHERE f.project_id=? AND f.statement_id=? AND a.sha256=? AND a.locator=?
              AND f.value=? AND f.unit=? AND (COALESCE(f.species,f.basis)=? OR f.quantity=?)""",
            (row["project_id"], row["statement_id"], source.get("sha256") or source.get("source"),
             source.get("locator"), item["value"], item["unit"], item.get("species"), item.get("column"))
        ).fetchall()
        if len(matches) == 1:
            return matches[0][0]
        if (not matches and item.get("lineage_id") == ref and item.get("species")
                and source.get("sha256") == row["sha256"] and source.get("page") and source.get("locator")
                and item["value"] in source.get("quote", "").split()):
            # A printed operand can survive only inside the formula witness.
            # Restore that distinct candidate, never the result as its own input.
            aid = anchor(db, source["sha256"], source["page"], source["locator"], source["quote"],
                         source.get("metadata"))
            return fact(db, row["project_id"], "printed_operand", item["value"], id=ref,
                        origin="archived-operand", unit=item["unit"], species=item["species"],
                        statement_id=row["statement_id"], anchor_id=aid)
    return None


def _printed_inputs(db, row, proof):
    # Only explicitly declared operands participate. A row can contain other
    # numbers (e.g. ore tonnage beside a formula that only uses grades).
    panel = proof.get("panel", {})
    for source in proof.get("operand_rows", []):
        for role, spec in (("ore", "ore"), ("grade", "assay"), ("fraction", "fraction")):
            cell = source.get(role, {})
            oid = cell.get("input_id")
            if not oid or oid not in proof.get("input_ids", []):
                continue
            aid = anchor(db, row["sha256"], source["physical_page"], f"line {source['line']}, {role}",
                         source["quote"], {"cell": cell, "headers": source.get("headers"), "panel": panel})
            unit = panel.get(spec, {}).get("unit")
            fact(db, row["project_id"], "printed_" + role, cell["text"], id=oid,
                 origin="archived-operand", unit=unit, category=source["role"], anchor_id=aid,
                 statement_id=row["statement_id"], basis=panel.get(spec, {}).get("chemical_label"))


def _operand(db, pid, reference):
    rows = db.execute("""SELECT f.id FROM fact f LEFT JOIN archive_entry e ON e.fact_id=f.id
                         WHERE f.project_id=? AND (f.id=? OR f.lineage_id=? OR e.entry_sha256=?)
                         ORDER BY f.id""", (pid, reference, reference, reference)).fetchall()
    return rows[0][0] if len(rows) == 1 else None


def _selected_sources(db, batch_id):
    rows = db.execute("""SELECT e.fact_id,r.id
        FROM archive_entry e JOIN fact f ON f.id=e.fact_id
        JOIN evidence_anchor a ON a.id=f.anchor_id
        JOIN fact r ON r.project_id=f.project_id AND r.statement_id=f.statement_id
          AND r.origin='archived-raw' AND r.status='verified'
          AND r.value=e.raw_value AND r.unit=e.raw_unit
        JOIN evidence_anchor b ON b.id=r.anchor_id AND b.sha256=a.sha256 AND b.page=a.page
        WHERE e.batch_id=? AND f.status='formal' AND f.origin='FORMAL_SELECTION'
          AND r.quantity=CASE e.formal_variable WHEN 'treo_grade_pct' THEN 'grade' ELSE e.formal_variable END""",
        (batch_id,))
    direct = {}
    for source, target in rows:
        if source in direct:
            raise ContractViolation("ambiguous archived raw observation")
        direct[source] = target
    return direct


def _bind(db, row, ref, target, batch_id):
    if target:
        edge(db, row["id"], "DERIVED_FROM", target, anchor_id=row["anchor_id"],
             rule="archival-input-reference", version=batch_id,
             status="verified" if row["status"] == "formal" else "candidate")
    else:
        marker = node(db, key("claim-reference", row["project_id"], ref), "ObservationReference", ref)
        edge(db, row["id"], "DERIVED_FROM", marker, anchor_id=row["anchor_id"],
             rule="unresolved-input-reference", status="candidate", version=batch_id)


def bind_operands(db, batch_id):
    """Run after raw observations are loaded. Never infer identity from value alone."""
    sql = """SELECT f.id,f.project_id,f.statement_id,f.metadata,a.sha256,a.metadata AS proof,f.anchor_id,f.status
             FROM archive_entry e JOIN fact f ON e.fact_id=f.id JOIN evidence_anchor a ON a.id=f.anchor_id
             WHERE e.batch_id=? ORDER BY f.id"""
    selected = _selected_sources(db, batch_id)
    count = bound = 0
    for row in _records(db, sql, batch_id):
        proof = json.loads(row["proof"])
        _printed_inputs(db, row, proof)
        inputs = list(_dependencies(json.loads(row["metadata"]), proof))
        if row["id"] in selected:
            inputs.append(("raw.selection", 0, selected[row["id"]]))
        for kind, position, ref in inputs:
            target = _operand(db, row["project_id"], ref) or _located_input(db, row, proof, ref)
            insert(db, "archive_operand", fact_id=row["id"], kind=kind, ordinal=position,
                   input_id=ref, input_fact_id=target)
            count += 1
            _bind(db, row, ref, target, batch_id)
            bound += int(target is not None)
    return {"references": count, "resolved": bound, "unresolved": count - bound, "selected_sources": len(selected)}
