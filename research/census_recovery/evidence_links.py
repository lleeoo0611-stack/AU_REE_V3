"""Document-level evidence for display review. A link is not a selected resource."""

from collections import defaultdict
from dataclasses import asdict, replace
from datetime import datetime
import gzip
import json
from pathlib import Path
import re

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.native_table_discovery import discover_page_rows, restore_native_rows
from au_ree_v3.researcher_resource_rules import publication_bound

RELEASE = re.compile(
    r"\b(?:ASX(?:\s*(?:&|and|/)\s*Media)?|Australian Securities Exchange)\s+"
    r"(?:announcement|release|notice)|\b(?:media release|publication date)\b", re.I)
MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|"
                 r"Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
DAY = re.compile(rf"\b(?:\d{{1,2}}(?:st|nd|rd|th)? {MONTH} 20\d\d|"
                 rf"{MONTH} \d{{1,2}}(?:st|nd|rd|th)?,? 20\d\d|20\d\d-\d\d-\d\d)\b", re.I)
SUBSTANCE = re.compile(r"\b(?:TREO|MREO|NdPr|REO|(?:La2O3|CeO2|Pr6O11|Nd2O3|Sm2O3|Eu2O3|Gd2O3|Tb4O7|"
                       r"Dy2O3|Ho2O3|Er2O3|Tm2O3|Yb2O3|Lu2O3|Y2O3)|tonnage|tonnes|ore)\b", re.I)
UNIT = re.compile(r"(?<![A-Za-z])(?:Mt|kt|ppm|tonnes|%)(?![A-Za-z])", re.I)
TABLE = re.compile(r"^\s*Table\s+(\d+(?:[.-]\d+)*)\b", re.I)
CLASS = re.compile(r"^\s*(Measured(?:\s*(?:and|&)\s*Indicated)?|Indicated|Inferred|M\s*&\s*I|Total)\b", re.I)
NUMBER = re.compile(r"(?<![\w.,])\d[\d,]*(?:\.\d+)?(?![\w.,])")
RESOURCE = re.compile(r"\b(?:mineral resources?|resource estimates?|JORC|MRE)\b", re.I)
EXCLUDE = re.compile(r"\b(?:drill holes?|drill results|intercepts?|exploration targets?|reserves?|"
                     r"concentrates?|prices?|recovery|metallurgy|comparison|peers?)\b", re.I)


def folded(text):
    return " ".join(text.split())


def explicit_day(label):
    token = re.sub(r"(?i)(?<=\d)(?:st|nd|rd|th)\b|,", "", label)
    for pattern in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(token, pattern).date().isoformat()
        except ValueError:
            continue
    raise ValueError(label)


def printed_notice(page):
    """Date and explicit release header on the cover, not a reporting period or referenced announcement."""

    head = [(n, folded(s)) for n, s in enumerate(page.splitlines(), 1) if s.strip()][:12]
    found = []
    for j, (n, line) in enumerate(head):
        if len(line) > 145 or not (mark := RELEASE.search(line)):
            continue
        if mark.start() > 10 or re.search(r"(?i)\b(?:see|refer|previous|dated|after|prior)\b", line):
            continue
        for k in range(max(0, j - 2), min(j + 3, len(head))):
            pos, label = head[k]
            match = DAY.search(label)
            if not match or len(DAY.findall(label)) != 1 or (k != j and label.strip(" .|-–") != match[0]):
                continue
            between = label[min(mark.end(), match.end()):max(mark.start(), match.start())]
            if k == j and between.strip(" •:|/–—-"):
                continue
            try:
                day = explicit_day(match[0])
            except ValueError:
                continue
            found.append(dict(day=day, page=1, line=pos, quote=label, release_line=n, release=line))
    if len({r["day"] for r in found}) == 1:
        return found[0]


def publication(h, rows, pages, cutoff):
    from descriptive_evidence import verified_source_date

    eligible = []
    for row in rows:
        td = TemporalDecision(**row["temporal_decision"])
        if td.source_sha256 != h or td.cutoff > cutoff or not publication_bound(td, cutoff):
            continue
        eligible.append(td)
    if not eligible:
        raise ValueError("missing qualified PDF", h)
    first = min(td.earliest_proven_public_date for td in eligible if td.earliest_proven_public_date)
    days = sorted({td.publication_date for td in eligible if td.publication_date})
    header = printed_notice(pages[0]) if pages else None
    proposed = header or verified_source_date(pages)
    claims = set(days)
    if header:
        claims.add(header["day"])
    conflict = len(claims) > 1 or any(day > min(first, cutoff) for day in claims)
    day = next(iter(claims)) if len(claims) == 1 and not conflict else None
    return dict(day=day, exact=days, by=first, conflict=conflict, cover=header, lead=proposed,
                receipts=sorted(r["receipt_sha256"] for r in rows))


def header_units(lines, k, terms):
    """Require one unambiguous unit for each column. No sideways copying."""
    units = {}
    for n in (k, k + 1, k - 1):
        if n < 0 or n >= len(lines) or CLASS.search(lines[n]):
            continue
        for unit in UNIT.finditer(lines[n]):
            mid = (unit.start() + unit.end()) / 2
            centres = [(abs((t.start() + t.end()) / 2 - mid), j) for j, t in enumerate(terms)]
            distances = sorted(centres)
            if distances[0][0] > 4 or distances[0][0] == distances[1][0]:
                continue
            col = distances[0][1]
            if n == k and unit.start() < terms[col].end():
                continue
            units.setdefault(col, {}).setdefault(unit[0].lower(), (unit[0], n + 1))
    return [next(iter(units[j].values())) if len(units.get(j, {})) == 1 else None for j in range(len(terms))]


def panel_rows(lines, k, terms, units):
    result = []
    for n in range(k + 1, min(len(lines), k + 17)):
        line = lines[n]
        if TABLE.search(line) or len(SUBSTANCE.findall(line)) >= 2:
            break
        kind = CLASS.search(line)
        if not kind:
            continue
        numbers = list(NUMBER.finditer(line, kind.end()))
        if len(numbers) != len(terms):
            continue
        pairs = list(zip(terms, numbers))
        if any(abs(t.start() + t.end() - x.start() - x.end()) > 10 for t, x in pairs):
            continue
        result.append(dict(line=n + 1, category=folded(kind[1]), quote=folded(line),
                           values=[[t[0], v[0], u] for (t, v), u in zip(pairs, units)]))
    return result


def grids(pages):
    """Re-read physical pages. A repeated table number, continuation and ordered roles are all required."""
    previous = {}
    for pg, page in enumerate(pages, 1):
        lines = page.splitlines()
        current, caption = {}, None
        for k, line in enumerate(lines):
            if label := TABLE.search(line):
                caption = (label[1], k, folded(line))
            terms = list(SUBSTANCE.finditer(line))
            if len(terms) < 2 or len(terms) > 20 or len(line) > 350:
                continue
            order = tuple(v[0].lower() for v in terms)
            if len(set(order)) != len(order) or not set(order) - {"tonnage", "ore", "tonnes"}:
                continue
            units = header_units(lines, k, terms)
            label, start, title = caption if caption and k - caption[1] <= 9 else ("", k, "")
            key = label, order
            inherited = None
            if label and key in previous and re.search(r"(?i)\bcont(?:inued|['’]?d)?\b", title):
                parents = previous[key]
                if len(parents) == 1 and not EXCLUDE.search(title):
                    src = parents[0]
                    if (RESOURCE.search(src["title"]) and
                            all(not v or v[0].lower() == w[0].lower() for v, w in zip(units, src["units"]))):
                        inherited = src
                        units = [u or old for u, old in zip(units, src["units"])]
            elif label and all(units) and not EXCLUDE.search(title):
                current.setdefault(key, []).append(dict(page=pg, header=k+1, caption=start+1, units=units, title=title))
            rows = panel_rows(lines, k, terms, units)
            if rows:
                yield dict(page=pg, line=k+1, header=folded(line), title=title, caption=start+1, rows=rows,
                           inherited=inherited, units=units, resource=bool(inherited or RESOURCE.search(title) and not EXCLUDE.search(title)))
        previous = current


def native_rows(document):
    # Avoid a second per-page cache. The batch checkpoint already binds the parser and original bytes.
    doc = replace(document, parse_cache=None)
    for pg in range(1, len(doc.pages) + 1):
        for row in discover_page_rows(doc, page=pg, include_classified=True):
            yield dict(native=asdict(row), page=pg, caption=row.caption_line, line=row.row_line, strategy=row.strategy,
                       cells=[dict(role=c.variable, unit=c.unit, species=c.chemical_basis, value=asdict(c.value),
                                   header=asdict(c.header) if c.header else None,
                                   unit_label=asdict(c.unit_label) if c.unit_label else None,
                                   reason=c.reason) for c in row.cells])


def statements(rows, pages, aliases):
    """Link repeated printed tables, without assuming a shared effective date or borrowing cells."""
    groups = defaultdict(list)
    for r in rows:
        p = r["page"]
        lines = pages[p - 1].splitlines()
        title = folded(lines[r["caption"] - 1])
        quote = folded(lines[r["line"] - 1])
        r.update(title=title, quote=quote)
        if not RESOURCE.search(title) or EXCLUDE.search(title):
            continue
        terms = [(c["role"], c["species"], c["unit"], c["value"]["text"])
                 for c in r["cells"] if c["role"] and c["unit"] and c["header"]]
        if not {"ore_mt", "grade"}.issubset(t[0] for t in terms):
            continue
        groups[p, r["caption"], title].append((quote, terms))
    for (p, n, title), values in groups.items():
        caption = TABLE.sub("", title).strip(" .:-–").casefold()
        yield dict(page=p, line=n, caption=title, rows=len(values),
                   named_on_page=sorted(i for i in aliases if p in aliases[i]),
                   signature=digest(as_json([caption, values])))


def connect(documents):
    repeated = defaultdict(list)
    for h, doc in sorted(documents.items()):
        for row in doc["statements"]:
            repeated[row["signature"]].append(dict(sha256=h, **row))
    for key, rows in sorted(repeated.items()):
        if len({r["sha256"] for r in rows}) < 2:
            continue
        names = sorted(set.intersection(*(set(r["named_on_page"]) for r in rows)))
        yield dict(signature=key, witnesses=rows, common_names=names,
                   role="REPEATED_PRINTED_TABLE", transfer_allowed=False)


def joint(page, number):
    """Use the same physical passage to retain the study, its tense and its engineering context."""
    from forecast_scan import ANNUAL, MATERIAL, OUTPUT, TIME
    from reported_context import STUDY, PLAN, ACTIVE, CLAUSE

    if not STUDY.search(page) and not ANNUAL.search(page):
        return
    for text in CLAUSE.split(folded(page)):
        study = STUDY.search(text)
        annual = ANNUAL.search(text)
        if not study and not annual:
            continue
        if len(text) > 600 or len(text) < 8:
            continue
        material = MATERIAL.search(text)
        values = list(NUMBER.finditer(text, 0, annual.start())) if annual else []
        qty = values[-1] if values and not text[values[-1].end():annual.start()].strip() else None
        role = study_role(text, study, PLAN, ACTIVE)
        yield dict(page=number, quote=text, study=study[0] if study else None, role=role,
                   annual=annual[0] if annual else None, quantity=qty[0] if qty else None,
                   material=material[0] if material else None, periods=TIME.findall(text),
                   joint=bool(study and qty and material and OUTPUT.search(text)
                              and len(STUDY.findall(text)) == len(MATERIAL.findall(text)) == len(ANNUAL.findall(text)) == 1),
                   purpose="REVIEW_ONLY")


def study_role(text, match, plan, active):
    if not match:
        return "RATE_ONLY"
    if re.search(r"(?i)\b(?:not|no|without|cancelled|abandoned|delayed|never|on hold|suspended|subject to)\b", text):
        return "QUALIFIED"
    if active.search(text) and not re.search(r"(?i)\b(?:will|may|could|expected to)\b", text):
        return "IN_PROGRESS"
    if plan.search(text):
        return "PLANNED"
    if re.search(r"(?i)\b(?:completed|released|finalised|published)\b", text):
        return "COMPLETION_MENTION"
    return "UNRESOLVED"


def document_record(view, h, index, cutoff):
    from descriptive_evidence import names

    doc = view.document(h)
    pages = doc.pages
    clock = publication(h, view.editions[h], pages, cutoff)
    rows = list(native_rows(doc))
    studies, sections = [], []
    for p, page in enumerate(pages, 1):
        current = list(joint(page, p))
        for signal in current:
            signal["named_on_page"] = sorted(i for i, pp in index["aliases"].items() if p in pp)
            signal["named_in_passage"] = [i for i in signal["named_on_page"] if names(i).search(signal["quote"])]
            studies.append(signal)
        if current and len(current[0]["named_on_page"]) == 1:
            pid, = current[0]["named_on_page"]
            sections.extend(dict(project=pid, **v) for v in study_sections(pid, page, p, current, names(pid)))
    tables = list(statements(rows, pages, index["aliases"]))
    return dict(clock=clock, rows=rows, grids=list(grids(pages)), statements=tables, studies=studies, sections=sections)


def reconstruction_version():
    root = Path(__file__).resolve().parent
    core = root.parents[1] / "src/au_ree_v3"
    paths = [Path(__file__), root / "forecast_scan.py", root / "reported_context.py",
             root / "descriptive_evidence.py", core / "native_table_discovery.py",
             core / "researcher_resource_rules.py", core / "development.py", core / "resource_table_layout.py",
             core / "resource_table_binding.py", core / "normalization.py"]
    return digest(as_json([digest(p.read_bytes()) for p in paths]))


def pack(store, record):
    return store.put(gzip.compress(as_json(record), mtime=0))


def reconstruct(view, index, cutoff, jobs, revision):
    version = reconstruction_version()
    records = {}
    view.evidence_refs = {}
    for h in sorted(index):
        clocks = sorted([r["receipt_sha256"], r["temporal_decision"]["decision_id"]] for r in view.editions[h])
        key = [version, revision, h, clocks, cutoff]
        obj, _ = jobs.run("document_evidence", key,
                          lambda: pack(jobs.store, document_record(view, h, index[h], cutoff)))
        view.evidence_refs[h] = obj
        records[h] = json.loads(gzip.decompress(jobs.store.read(obj)))
    view.reconstruction = records
    links = list(connect(records))
    view.corroboration = corroboration(links)
    return dict(schema="census-document-evidence-v2", documents=len(records), reader=version,
                repeated_tables=pack(jobs.store, links), links=len(links))


def reconcile_derivations(projects, scoped, view, conflicts, targets, calculate, prerequisite):
    """Shadow check every formula after projection. Previously frozen values are immutable."""
    result = []
    for pid, project in sorted(projects.items()):
        cells = project["cells"]
        for field in sorted(set(targets) | {"elements_reported"}):
            inputs = {k: digest(as_json(cells[k]["entries"])) for k in prerequisite(field, cells)}
            values, audit = calculate(pid, field, cells, scoped[pid], view, conflicts.get((pid, field)))
            printed = cells[field]["entries"]
            result.append(dict(project_id=pid, column_id=field, inputs=inputs, audit=audit,
                               comparisons=[compare_value(v, printed) for v in values],
                               projected=[v["value"] for v in printed], computed=[v["evidence"].get("metadata", {}).get("calculated_kt", v["value"]) for v in values],
                               proof_sha256=digest(as_json(values))))
    return result

def compare_value(value, previous):
    from decimal import Decimal

    # A direct quote may replace the arithmetic in the public entry. Always
    # compare the actual computed point, never the quote against itself.
    computed = value["evidence"].get("metadata", {}).get("calculated_kt")
    if computed is not None and value.get("unit") == "kt":
        value = dict(value, value=computed)
    meta = {k: value.get(k, "") for k in ("statement_id", "unit", "category", "scope")}
    same = [v for v in previous if all(v.get(k, "") == x for k, x in meta.items())]
    result = "OTHER_STATEMENT_OR_BASIS" if previous else "EMPTY"
    if same:
        def normal(v):
            raw = v["value"].replace(",", "")
            return raw if "/" in raw else Decimal(raw)
        result = "MATCH" if any(normal(value) == normal(v) for v in same) else "DIFFERENT_KEEP_REPORTED"
    return dict(meta, value=value["value"], result=result, evidence=value["evidence"]["sha256"])


def audit_derivations(projects, scoped, view, conflicts, jobs):
    from archive_projection import TARGETS, calculated, prerequisite
    rows = reconcile_derivations(projects, scoped, view, conflicts, TARGETS, calculated, prerequisite)
    return pack(jobs.store, rows)


def corroboration(links):
    """Index the other original locators for a unique named project, never its values."""
    result = defaultdict(list)
    for link in links:
        if len(link["common_names"]) != 1:
            continue
        pid, = link["common_names"]
        rows = link["witnesses"]
        for r in rows:
            if r["named_on_page"] != [pid]:
                continue
            for other in rows:
                if other["sha256"] == r["sha256"] or other["named_on_page"] != [pid]:
                    continue
                result[pid, r["sha256"]].append(dict(page=r["page"], caption=r["line"],
                    signature=link["signature"], other=[other[k] for k in ("sha256", "page", "line")]))
    return result


def projected_rows(view, h):
    """Restore the parser's complete typed rows. An empty result is conclusive for this reader."""
    record = getattr(view, "reconstruction", {}).get(h)
    if record is None:
        return None
    native = restore_native_rows([r["native"] for r in record["rows"]])
    if not record.get("grids"):
        return native
    return native + tuple(supplementary_rows(view.pages(h), record["grids"], native))


def supplementary_rows(pages, panels, native):
    """Require agreement with the native column reader, including for continuation headers."""
    from au_ree_v3.resource_table_binding import classify_source_row, original_line_span, printed_unit
    from au_ree_v3.native_table_discovery import NativeResourceRow

    seen = {(r.physical_page, r.row_line) for r in native}
    counts = defaultdict(int)
    for panel in panels:
        for row in panel["rows"]:
            counts[panel["page"], row["line"]] += 1
    for panel in panels:
        if not panel["resource"] or not all(panel["units"]):
            continue
        pg, parent = panel["page"], panel["inherited"]
        lines = pages[pg - 1].splitlines()
        caption = (original_line_span(lines, panel["caption"], pg),)
        if parent:
            old = pages[pg - 2].splitlines()
            caption = (original_line_span(old, parent["caption"], pg - 1),) + caption
        first = panel["rows"][0]["line"]
        for row in panel["rows"]:
            key = pg, row["line"]
            if key in seen or counts[key] != 1 or not CLASS.search(row["quote"]):
                continue
            cells = classify_source_row(lines, pg, key[1], panel["line"], first, caption)
            if parent:
                cells = continued_cells(cells, old, pg - 1, parent, row)
            if (len(cells) == len(row["values"]) and len(cells) >= 2
                    and all(c.header and c.variable and c.unit_label and c.value.text == val
                            and c.unit == printed_unit(unit[0]) and c.header.text.casefold() == token.casefold()
                            for c, (token, val, unit) in zip(cells, row["values"]))):
                yield NativeResourceRow(pg, panel["caption"], key[1], "REPEATED_RESOURCE_GRID", cells)


def continued_cells(cells, old, pg, parent, row):
    """Use the same native classifier on the prior header only at identical horizontal positions."""
    from au_ree_v3.resource_table_binding import classify_source_row, find_first_table_row

    if not cells or len(cells) != len(row["values"]) or any(
        c.reason not in {"HEADER_OR_UNIT_UNBOUND"} and not c.variable for c in cells
    ):
        return cells
    first = find_first_table_row(old, pg, parent["header"], len(old) + 1)
    if first > len(old) or not CLASS.search(old[first - 1]):
        return cells
    previous = classify_source_row(old, pg, first, parent["header"], first, cells[0].caption)
    if len(previous) != len(cells):
        return cells
    from au_ree_v3.normalization import reported_interval
    result = []
    for current, prior in zip(cells, previous):
        if (not prior.variable or not prior.unit_label or not prior.header or
                current.value.end_column != prior.value.end_column or
                (current.variable and (current.variable, current.unit) != (prior.variable, prior.unit))):
            return cells
        if current.variable:
            result.append(current)
        else:
            _, low, high = reported_interval(current.value.text)
            result.append(replace(current, variable=prior.variable, unit=prior.unit, header=prior.header,
                                  unit_label=prior.unit_label, chemical_basis=prior.chemical_basis,
                                  raw_rounding_interval=(format(low, "f"), format(high, "f")),
                                  reason=prior.reason, layout_method="CONTINUED_TABLE_ORIGINAL_HEADER"))
    return tuple(result)


def field_pages(record, columns, index):
    """Do not let a generic resource heading mark every missing oxide as disclosed."""
    marks = {f: set(index["roles"].get("statement", ())) if not f.startswith("el_") else set()
             for f in columns}
    for row in record.get("rows", ()):
        for f in columns:
            if not f.startswith("el_") or any((c["species"] or "").lower() == f[3:] for c in row["cells"]):
                marks[f].add(row["page"])
    for panel in record.get("grids", ()):
        if panel["resource"]:
            for row in panel["rows"]:
                for token, value, unit in row["values"]:
                    key = "el_" + token.lower()
                    if key in marks:
                        marks[key].add(panel["page"])
    return {f: sorted(pages) for f, pages in marks.items()}


def routing(lane, idx, pid, record, default):
    if default(lane, idx, pid):
        return True
    if lane == "table":
        return bool(record.get("rows") or any(g["resource"] for g in record.get("grids", ())))
    if lane in {"plans", "latest_study", "development_stage"}:
        return any(pid in r["named_on_page"] for r in record.get("studies", ()))
    return False


def dispatch(scopes, domain, index, pid, view, default):
    records = getattr(view, "reconstruction", {})
    for lane, columns in sorted(domain.items()):
        selected = [h for h in sorted(scopes) if routing(lane, index[h], pid, records.get(h, {}), default)]
        # An index is a hint. If no edition matched, run the actual reader over
        # every registered edition before classifying the absence of evidence.
        for h in selected or sorted(scopes):
            yield h, scopes[h], lane, columns


def distinct_reason(reason):
    """Repeated deliveries may already contain the same historical shortage sentence."""
    return "".join(dict.fromkeys(re.findall(r"[^。]+。?", reason)))


def named_section(text, pid, passages, alias):
    """A single named project profile may support adjacent clauses, not unrelated portfolio text."""
    if not passages or not any(r["named_on_page"] == [pid] for r in passages):
        return
    heading = alias.search(text[:175])
    if not heading or not re.search(r"(?i)\b(?:rare earths?|REE|TREO)\b", text[:850]):
        return
    title = text[heading.start():heading.end()+70]
    if not re.search(r"(?i)\b(?:project|WA|SA|NSW|NT|QLD|VIC|TAS)\b", title):
        return
    if not re.search(r"(?i)\b(?:project description|investment summary|project overview)\b", text[:1650]):
        return
    for signal in passages:
        if signal["named_on_page"] != [pid] or not signal["study"]:
            continue
        quote = signal["quote"]
        start = text.find(quote)
        if start < heading.end() or start > 2400 or text.count(quote) != 1:
            continue
        excerpt = text[heading.start():start + len(quote)]
        if re.search(r"(?i)\b(?:other projects?|adjacent|nearby|peers?|references|other deposits?|"
                     r"compared (?:to|with)|abandoned|cancelled|on hold|withdrawn|previously)\b", excerpt):
            continue
        yield signal, excerpt, heading.start()


def profile_heading(project, section):
    """Only a named profile with the registered state and developer may be routed off the cover."""
    from au_ree_v3.census_government_requery import STATE_PREFIXES, fold_location_name

    heading = fold_location_name(section["quote"][:230])
    state = STATE_PREFIXES.get(project.state)
    company = fold_location_name(project.developer or "")
    stem = re.sub(r" (?:pty )?(?:ltd|limited)$", "", company)
    if not state or len(stem.split()) < 2 or not project.name:
        return False
    prefix = fold_location_name(project.name) + " " + state.lower() + " " + stem
    return bool(re.match(re.escape(prefix) + r" (?:pty )?(?:ltd|limited)\b", heading))


def study_sections(project, page, number, records, alias):
    """Keep the study, completion and any output statements distinct within the same source section."""
    text = folded(page)
    signals = [r for r in records if r["page"] == number]
    for signal, excerpt, start in named_section(text, project, signals, alias):
        end = start + len(excerpt)
        linked = []
        for reading in signals:
            q = reading["quote"]
            if not reading["annual"] or not reading["quantity"] or not reading["material"] or text.count(q) != 1:
                continue
            pos = text.index(q)
            if q == signal["quote"] or (end <= pos <= end + 260 and not RESOURCE.search(text[end:pos])
                                        and not any(r["study"] and r["quote"] in text[end:pos+len(q)] for r in signals)):
                linked.append(reading)
        yield dict(page=number, start=start, quote=excerpt, passage=signal,
                   rates=linked, transfer_allowed=False)


def binding_trace(row, audit, operands, scope, history, conflict):
    """Distinguish broad page cues from actual readings, candidates and formula inputs."""
    calc = audit.get("calculation", {})
    missing = sorted(calc.get("missing", [key for key, values in operands.items() if not values]))
    signals = audit["signals"]
    gaps = sorted(h for h, x in history.items() if not x["available"])
    if "selected" in audit:
        gate = "selected"
    elif conflict:
        gate = "statement or value conflict"
    elif row["category"] == "RULE_LIMIT":
        gate = "existing description policy limit"
    elif row["category"] == "ACCESS_BLOCK":
        gate = "access restricted"
    elif not scope:
        gate = "no eligible project edition"
    elif "mre_scope" in missing:
        gate = "resource scope"
    elif calc.get("rejected"):
        gate = "calculation validation"
    elif missing:
        gate = "missing prerequisite"
    elif audit["candidate_count"]:
        gate = "selection or evidence validation"
    elif not audit["readings"]:
        gate = "no routed reading"
    elif signals:
        gate = "page cue without bound value"
    else:
        gate = "no field cue"
    return dict(gate=gate, missing_inputs=missing, editions=len(scope), historical_gaps=gaps,
                cue_sources=len({h for h, marks in signals if marks}), readers=len(audit["readings"]))


REFERENCE = re.compile(r"(?i)\b(?:ASX|release[ds]?|announc\w+|unchanged|reported|refer to)\b")
ESTIMATE = re.compile(r"(?i)\b(?:MRE|JORC|resources?|inferred|indicated|measured|TREO)\b")


_BOUNDARY = re.compile(
    r"(?i)(?<=[.!?;])\s+|\s+(?=(?:[¹²³⁴⁵⁶⁷⁸⁹]|\d{1,2})\s*(?:details|note|see|refer|ASX)\b)"
)


def citation_clause(quote, start, end):
    """Keep dates joined by 'and' together, separate neighbouring footnotes and sentences."""
    left = _BOUNDARY.split(quote[:start])[-1]
    right = _BOUNDARY.split(quote[end:], maxsplit=1)[0]
    return (left + quote[start:end] + right).strip()


def dated_mentions(pages):
    """Only a retrieval key. Neither a citation nor a date nearby establishes the effective day."""
    mentions = {}
    for pg, body in enumerate(pages, 1):
        if not ESTIMATE.search(body):
            continue
        text = folded(body)
        for hit in DAY.finditer(text):
            quote = text[max(0, hit.start() - 165) : hit.end() + 165]
            if not ESTIMATE.search(quote) or not REFERENCE.search(quote):
                continue
            try:
                day = explicit_day(hit[0])
            except ValueError:
                continue
            pos = min(165, hit.start())
            clause = citation_clause(quote, pos, pos + len(hit[0]))
            mentions.setdefault(
                day, dict(page=pg, offset=hit.start(), literal=hit[0], quote=quote, clause=clause)
            )
    return mentions


def financial_period(anchor):
    """A year end in a report masthead is not an ASX release date."""
    literal = anchor.get("literal")
    if not literal:
        return False
    left = anchor["clause"].partition(literal)[0]
    return bool(re.search(r"(?i)\b(?:year|quarter|period|months?) (?:ended|ending)\s*$", left))


def titled_citation(original_pages, page, reference_page, alias, publication_day):
    """Follow an explicitly titled ASX citation, without transferring the printed quantities."""
    cover = printed_notice(original_pages[0])
    if not cover or cover["day"] != publication_day:
        return None
    report = folded(reference_page)
    primary = original_pages[page-1]
    title = re.compile(r"(?i)\bMineral Resource Estimate\b")
    if not title.search(folded(primary)):
        return None
    candidates = []
    for match in re.finditer(r"(?i)\bASX\s+announcement\b", report):
        span = report[match.start():match.start()+185]
        label = re.search(r'[“"]([^”"]{4,115})[”"]', span)
        if not label or not title.search(label[1]):
            continue
        deposits = {x[0].casefold() for x in alias.finditer(label[1])}
        if len(deposits) != 1:
            continue
        deposit, = deposits
        if deposit not in {x[0].casefold() for x in alias.finditer(primary)}:
            continue
        dates = [x for x in DAY.finditer(span) if x.end() <= label.start()
                 or (x.start() >= label.end() and re.fullmatch(r"(?i)[, ]*(?:dated\s*)?", span[label.end():x.start()]))]
        if len(dates) != 1 or len(DAY.findall(span[:label.start()])) > 1:
            continue
        try:
            day = explicit_day(dates[0][0])
        except ValueError:
            continue
        if day == publication_day:
            candidates.append(dict(cover=cover, deposit=deposit, primary_page=page,
                                   quote=span[:max(dates[0].end(),label.end())], transfer_allowed=False))
    return candidates[0] if len(candidates) == 1 else None
