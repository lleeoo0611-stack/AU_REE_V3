"""Trace unselected native readings. These witnesses are never selection options."""

from collections import Counter, defaultdict
from contextlib import closing
import json
import sqlite3

from au_ree_v3.candidate_search import TextSpan, index_review_spans
from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.census_display_statement_context import single_resource_panel

SCHEMA = "census-binding-review-v1"


def identity(*parts):
    return digest(as_json([SCHEMA, *parts]))


def native_panel(rows, pages):
    """Retain interleaved panels in the audit without passing them to the extractor."""
    usable, mixed = [], []
    for row in rows:
        lines = pages[row.physical_page - 1].splitlines()
        if single_resource_panel(lines[row.caption_line - 1], lines[row.row_line - 1]):
            usable.append(row)
        else:
            mixed.append((row, dict(issue="RESOURCE_SCOPE_CONFLICT", tokens=[], detail="interleaved panels")))
    return tuple(usable), mixed


def named_subject(title, patterns):
    """A shorter matching name inside another project name does not identify its owner."""
    hits = [(pid, *m.span()) for pid, pattern in patterns.items() for m in pattern.finditer(title)]
    return sorted({p for p, a, b in hits if not any(x <= a and b <= y and y-x > b-a for _, x, y in hits)})


def semantic_keys(pid, h, row, check):
    """No cross-edition identity for incomplete context, inferred dates or anonymous cutoffs."""
    roles = check.get("roles", {})
    effective = roles.get("ESTIMATE_EFFECTIVE_DATE", {})
    day = (effective.get("value") or {}).get("date") if effective.get("status") == "BOUND" else None
    scope, cutoff, material = (check.get(k) for k in ("scope", "cutoff", "material"))
    edition = identity("panel", h, row.physical_page, row.caption_line)
    estimate = None
    if (scope and day and material and material.get("basis") and cutoff
            and all(cutoff.get(k) for k in ("amount", "unit", "analyte"))):
        estimate = identity("estimate", pid, scope, day, cutoff, material["basis"])
    category = check.get("category")
    return dict(estimate=estimate, panel=edition, effective=day, category=category,
                partition=identity("class", estimate or edition, pid, scope, category, cutoff, material) if category else None,
                row=identity("row", h, row.physical_page, row.caption_line, row.row_line))


def native_review(pid, h, document, pairs, patterns):
    pages = document.pages
    for row, check in pairs:
        pg, n = row.physical_page, row.row_line
        lines = pages[pg-1].splitlines()
        title, quote = lines[row.caption_line-1], lines[n-1]
        if check.get("issue") == "RESOURCE_STATEMENT_UNBOUND":
            recover_panel_evidence(row, document, check)
        keys = semantic_keys(pid, h, row, check)
        tokens = []
        if check["tokens"] and len(check["tokens"]) != len(row.cells):
            raise ValueError("lost native cell audit")
        for j, item in enumerate(row.cells):
            result = check["tokens"][j] if check["tokens"] else dict(field=None, issue=check["issue"])
            span = item.value
            tokens.append(dict(value=span.text, locator=span.locator, variable=item.variable,
                               role=result["field"], issue=result["issue"], unit=result.get("unit", item.unit),
                               chemical_basis=item.chemical_basis, precision=item.raw_rounding_interval,
                               column=item.header.to_dict() if item.header else None,
                               unit_source=item.unit_label.to_dict() if item.unit_label else None,
                               observation=identity("token", h, span.locator, span.text)))
        yield dict(page=pg, line=n, quote=quote, title=title, caption=row.caption_line,
                   subjects=named_subject(title, patterns), keys=keys, tokens=tokens,
                   context=[c.to_dict() for c in row.context_anchors],
                   **{k: v for k, v in check.items() if k not in {"tokens", "page", "line", "caption"}})


def matches_statement(item, parent, normalize):
    """Protect the legacy ID match and the fallback locator against explicit contradictions."""
    proof, selected = item["evidence"], parent["evidence"]
    if not proof.get("sha256") or proof["sha256"] != selected.get("sha256"):
        return False
    for key in ("statement_date", "material"):
        if item.get(key) and parent.get(key) and item[key] != parent[key]:
            return False
    a, b = (e.get("metadata") or {} for e in (proof, selected))
    for key in ("cutoff", "material", "table_scope"):
        if a.get(key) and b.get(key) and a[key] != b[key]:
            return False
    if item.get("statement_id") and item["statement_id"] == parent.get("statement_id"):
        return not (item.get("scope") and parent.get("scope") and normalize(item["scope"]) != normalize(parent["scope"]))
    return bool(proof.get("page") and proof["page"] == selected.get("page") and item.get("scope")
                and normalize(item["scope"]) == normalize(parent["value"]))


def scope_relation(h, page, parents):
    refs = [p["evidence"] for p in parents]
    if not refs:
        return "no selection"
    if any(x.get("sha256") == h and x.get("page") == page for x in refs):
        return "same page"
    return "other page" if any(x.get("sha256") == h for x in refs) else "other edition"


def span_of(row):
    n = row.get("line")
    return TextSpan(row["locator"], row["quote"], row["page"], n, n)


def sqlite_review(connection, rows):
    """Project the CAS ledger into the existing temporary candidate index. No formal tables."""
    index_review_spans(connection, ((r["sha256"], r["project"], span_of(r)) for r in rows), SCHEMA)
    connection.execute("""CREATE TABLE bindings (
        binding_id TEXT PRIMARY KEY, span_id TEXT NOT NULL REFERENCES spans(span_id),
        project_id TEXT NOT NULL, lane TEXT NOT NULL, checkpoint TEXT NOT NULL, payload TEXT NOT NULL)""")
    with connection:
        connection.executemany("INSERT INTO bindings VALUES (?,?,?,?,?,?)", (
            (r["id"], span_of(r).span_id(r["sha256"], SCHEMA), r["project"], r["lane"], r["ref"],
             as_json(r).decode()) for r in rows))
    if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",) or connection.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("invalid candidate span references")


def checkpoint_rows(jobs, reviewed, projects, view):
    refs = {h for review in reviewed.values() for h in review["evidence"]["readings"]}
    for lane in ("table", "species", "plans"):
        for ref in sorted(refs.intersection(jobs.used.get(lane, {}).values())):
            record = json.loads(jobs.store.read(ref))
            pid, ed = record["inputs"][:2]
            h = ed["sha256"]
            parents = projects[pid]["cells"]["mre_scope"]["entries"]
            for n, row in enumerate(record["result"].get("review", ())):
                page = row["page"]
                if (anchor := row.get("context_anchor")) and not view.witness(h, anchor["page"], anchor["quote"]):
                    raise ValueError("lost heading evidence")
                if not view.witness(h, page, row["quote"]):
                    raise ValueError("review quote not reproducible", h, page)
                yield dict(row, project=pid, sha256=h, lane=lane, ref=ref, id=identity(ref, n),
                           temporal_decision=ed["temporal_decision"]["decision_id"],
                           relation=scope_relation(h, page, parents) if lane != "plans" else None,
                           locator=row.get("locator") or f"PDF page {page}, line {row['line']}")


def field_rows(field, records):
    for r in records:
        if r["lane"] in {"table","announcement"}:
            if field.startswith("el_") and not any((t["chemical_basis"] or "").lower() == field[3:]
                                                   for t in r["tokens"]):
                continue
        elif field not in r["fields"]:
            continue
        yield r


def rerouted_readings(rows, scoped, view, jobs, rules, index, read_table, batches):
    """Run the same native validator under the target registration. No recursive fanout."""
    seen = {(r["project"], r["keys"]["row"]) for r in rows if r["lane"] == "table"}
    needed = defaultdict(set)
    for r in rows:
        if r["lane"] != "table" or len(r["subjects"]) != 1:
            continue
        pid, = r["subjects"]
        h, key = r["sha256"], r["keys"]["row"]
        if pid in scoped and h in scoped[pid] and (pid, key) not in seen:
            needed[pid, h].add(key)
    for (pid, h), locations in sorted(needed.items()):
        ed = scoped[pid][h]
        clock = ed["temporal_decision"]["decision_id"]
        from resource_feedback import queue_options, routed_options
        batch = batches.get(pid)
        fields = {f for f in batch["fields"] if f.startswith(("mre_", "mi_", "inf_", "el_"))} if batch else set()
        params = [pid, ed, rules["table"], rules["feedback"], view.evidence_refs[h],
                  index[h]["aliases"], sorted(fields)]
        data, ref = jobs.run("caption_review", params, lambda: read_table(
            pid, ed, view, fields, index[h], None))
        if fields:
            queue_options(fields, batch["readings"], routed_options(data, locations, pid, h, clock, view), ref)
        for n, r in enumerate(data["review"]):
            if r["keys"]["row"] in locations:
                if not view.witness(h, r["page"], r["quote"]):
                    raise ValueError("redirected row absent")
                yield dict(r, project=pid, sha256=h, lane="table", ref=ref, id=identity(ref, n),
                           temporal_decision=clock, relation="caption review",
                           locator=f"PDF page {r['page']}, line {r['line']}")


def redirect(rows, scoped):
    """A caption is a routing hint. Reuse the actual target reading, never the sender's values."""
    index = {(r["project"], r["keys"]["row"]): r for r in rows if r["lane"] == "table"}
    for row in index.values():
        subjects = row["subjects"]
        if len(subjects) != 1 or subjects[0] == row["project"]:
            continue
        target = subjects[0]
        actual = index.get((target, row["keys"]["row"]))
        registered = row["sha256"] in scoped[target]
        if bool(actual) != registered:
            raise ValueError("unresolved target reading")
        row["reroute"] = dict(project=target, qualified=registered,
                              target_binding=actual["id"] if actual else None, transfer_allowed=False)


def prepare_routes(jobs, projects, batches, view, scoped, rules, index, read_table):
    """Use a second native reading in the registered target before deciding any dependent field."""
    inputs = {(pid, f): {"evidence": {"readings": batch["readings"][2][f]}}
              for pid, batch in batches.items() for f in batch["fields"]}
    rows = list(checkpoint_rows(jobs, inputs, projects, view))
    view.caption_rows = list(rerouted_readings(rows, scoped, view, jobs, rules, index, read_table, batches))
    from resource_feedback import corroborate_rows
    rows.extend(view.caption_rows)
    redirect(rows, scoped)
    view.restatements = corroborate_rows(rows, view.corroboration)
    return rows


def annotate(jobs, projects, reviewed, view, pack, scoped):
    """Freeze the final evidence after dependency refresh. This step never creates options."""
    rows = list(checkpoint_rows(jobs, reviewed, projects, view))
    rows.extend(view.caption_rows)
    redirect(rows, scoped)
    for row in rows:
        if witnesses := view.restatements.get(row["id"]):
            row["corroboration"] = witnesses
    by_ref = defaultdict(list)
    with closing(sqlite3.connect(":memory:")) as db:
        sqlite_review(db, rows)
        spans = db.execute("SELECT count(*) FROM spans").fetchone()[0]
        for ref, data in db.execute("SELECT checkpoint,payload FROM bindings ORDER BY binding_id"):
            by_ref[ref].append(json.loads(data))
    for (_, field), review in reviewed.items():
        audit = review["evidence"]
        hits = list(field_rows(field, (r for h in audit["readings"] for r in by_ref[h])))
        audit["preselection"] = dict(
            rows=len(hits), tokens=sum(len(r.get("tokens", ())) for r in hits),
            by_reader=Counter(r["lane"] for r in hits),
            issues=Counter(r["issue"] for r in hits if r.get("issue")),
            roles=Counter(r["role"] for r in hits if r.get("role")),
            relations=Counter(r["relation"] for r in hits if r.get("relation")),
            binding_ids=[r["id"] for r in hits],
        )
    return dict(schema=SCHEMA, ledger=pack(jobs.store, rows), spans=spans, bindings=len(rows),
                corroborated_rows=len(view.restatements), candidate_only=True)


def compare_reported(value, previous, inputs):
    """Side-by-side review, with the exact printed and calculated intervals in kt."""
    from decimal import Decimal
    from au_ree_v3.normalization import reported_interval

    meta = value["evidence"]["metadata"]
    if value["unit"] != "kt" or not meta.get("calculated_kt") or not meta.get("rounding_interval"):
        return
    keys = ("statement_id", "category", "unit", "scope", "material", "basis")
    matches = [v for v in previous if v["origin"] == "AS_REPORTED_RESOURCE" and value.get("statement_id")
               and all(v.get(k) == value.get(k) for k in keys)
               and v["evidence"]["sha256"] == value["evidence"]["sha256"]]
    if len(matches) != 1:
        return
    original, = matches
    scale = {"kt": "1", "t": "0.001", "kg": "0.000001"}.get(original["raw_unit"])
    if not scale:
        return
    center, low, high = (x * Decimal(scale) for x in reported_interval(original["raw_value"]))
    if center != Decimal(original["value"]) or center == Decimal(meta["calculated_kt"]):
        return
    a, b = map(Decimal, meta["rounding_interval"])
    return dict(reported=original["value"], calculated=meta["calculated_kt"], unit=value["unit"],
                reported_interval=[str(low), str(high)], calculated_interval=meta["rounding_interval"],
                overlaps=a <= high and low <= b, formula=meta["formula"], formula_sha256=meta["formula_sha256"],
                inputs={k: digest(as_json(v)) for k, v in inputs.items()}, statement_id=value["statement_id"],
                source_sha256=original["evidence"]["sha256"], display_only=True)


def recover_panel_evidence(row, document, check):
    """Recover caption qualifiers for review. Repeated domains and cutoff panels still need a row scope."""
    from au_ree_v3.resource_statement_qualifiers import bind_statement_qualifiers
    from au_ree_v3.documents import DocumentError

    caption = row.cells[0].caption
    page = row.physical_page
    lines = document.pages[page-1].splitlines()
    headers = ()
    if row.strategy == "RESOURCE_CAPTION_BELOW_GRID":
        headers = tuple(c.header for c in row.cells if c.variable and c.header)
        if len(headers) < 2:
            return
    elif (len(caption) == 2 and caption[0].physical_page == caption[1].physical_page == page
          and caption[1].text.strip() == "JORC" and caption[1].line == caption[0].line + 2
          and not lines[caption[0].line].strip() and lines[caption[1].line-1].strip() == "JORC"):
        caption = caption[:1]
    else:
        return
    try:
        proof = bind_statement_qualifiers(document, caption, physical_page=page, row_line=row.row_line,
                                          row_text=lines[row.row_line-1], trailing_headers=headers)
    except (ValueError, DocumentError):
        return
    check["panel_evidence"] = dict(roles=proof["roles"], transfer_allowed=False,
                                   missing="row scope within deposit or cutoff panels")


def review_reason(row, scope, leads, history, signals, index, pid):
    if row["group"] == "C":
        missing = sum(not t["available"] for t in history.values())
        return (
            f"歷史同版原件仍缺 {missing}/{len(history)} 份。另版按新來源查核，不能替代舊 SHA。"
            + row["reason"]
        )
    if row["group"] == "A":
        same_page = sum(
            bool(set(index[h]["roles"].get("statement", ())) & set(index[h]["aliases"].get(pid, ())))
            for h in scope
        )
        return (
            f"已連結 {len(scope)} 份文件，案名、資源、稀土及噸量同頁 {same_page} 份。"
            f"另有 {len(leads - scope.keys())} 份僅為搜尋線索。未確認可用的同案稀土估算，未推定不適用。"
        )
    if row["column_id"].startswith("el_"):
        roles = Counter(mark[1] for _, marks in signals for mark in marks if isinstance(mark, list))
        if roles["UNIT"]:
            return "全案合計有化學式及數字，但分項缺單位，不沿用 TREO 單位。"
    return row["reason"]


def missing_history(pid, scope, store, previous):
    history = {}
    for r in previous:
        if pid in r["project_ids"]:
            h = r["sha256"]
            present = store.path(h).is_file()
            if present:
                store.read(h)
            history[h] = dict(available=present, qualified=h in scope,
                              previous_receipt=r["receipt_sha256"], alternative=r["reacquired_sha256"])
    return history


def oxide_context(lines, index, previous, page):
    """Bind an exclusion heading to an oxide run. No inherited label can authorize a grade."""
    import re

    units = re.compile(r"\d[\d,.]*\s*(ppm\b|%)", re.I)

    def signature(line):
        if re.match(r"^\s*[A-Za-z]{1,2}\d?O\d{1,2}\s+\d", line):
            return tuple(x.lower() for x in units.findall(line))
        return ()

    shape = signature(lines[index])
    k, origin = index, lines
    if shape:
        while k and signature(lines[k-1]) == shape:
            k -= 1
        if not k and previous:
            tail = previous.rstrip().splitlines()
            j = len(tail)
            while j and signature(tail[j-1]) == shape:
                j -= 1
            if len(tail) - j >= 2:
                origin, k, page = tail, j, page - 1
    for j in range(k - 1, max(-1, k - (10 if shape else 6)), -1):
        label = origin[j].strip()
        if not label:
            continue
        for role, pattern in (
            ("threshold", r"\btop[- ]?cut(?:s|ting)?\b|\bcapping\b"),
            ("price", r"\b(?:price[s]?|pricing|valuation)\b"),
            ("sample or process", r"\b(?:MREC recover(?:y|ies)|product streams?|flotation test|bulk surface sample|calculated head grade)\b"),
            ("product", r"\b(?:xenotime concentrate|composite product)\b"),
        ):
            if re.search(pattern, label, re.I):
                return dict(role=role, page=page, line=j+1, quote=origin[j])
        if re.search(r"(?i)^\s*(?:table|fig(?:ure)?|appendix)\b|\b(?:mineral resources?|ore reserves?)\b", label):
            break


def index_estimate_links(connection, edges):
    """Use the review connection. Temporary relationships never enter research selection."""
    from au_ree_v3.contracts import EntityRelationship

    connection.execute("""CREATE TEMP TABLE IF NOT EXISTS estimate_links(
        link_id TEXT PRIMARY KEY, project TEXT NOT NULL, estimate TEXT, report TEXT NOT NULL,
        original TEXT, relation TEXT NOT NULL, anchor TEXT NOT NULL, payload TEXT NOT NULL)""")
    connection.execute("SAVEPOINT register_estimate_evidence")
    try:
        for edge in edges:
            relationship = EntityRelationship(**edge["link"])
            if digest(as_json(edge["anchor"])) != relationship.anchor_id or edge.get("projection_allowed") is not False:
                raise ValueError("invalid review anchor or permissions")
            key = relationship.relationship_id
            text = as_json(edge).decode()
            previous = connection.execute("SELECT payload FROM temp.estimate_links WHERE link_id=?", (key,)).fetchone()
            if previous and previous[0] != text:
                raise ValueError("different evidence under one relationship")
            connection.execute("INSERT OR IGNORE INTO temp.estimate_links VALUES(?,?,?,?,?,?,?,?)",
                               (key, edge["project"], edge.get("estimate"), edge["report"],
                                edge.get("original"), relationship.relation, relationship.anchor_id, text))
    except Exception:
        connection.execute("ROLLBACK TO register_estimate_evidence")
        raise
    finally:
        connection.execute("RELEASE register_estimate_evidence")


def estimate_history(connection, *, project=None, estimate=None, source=None):
    query = """SELECT payload FROM temp.estimate_links
               WHERE (? IS NULL OR project=?) AND (? IS NULL OR estimate=?)
               AND (? IS NULL OR report=? OR original=?) ORDER BY link_id"""
    return [json.loads(r[0]) for r in connection.execute(
        query, (project, project, estimate, estimate, source, source, source))]
