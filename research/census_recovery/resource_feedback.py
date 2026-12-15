"""Project-scoped evidence prepared before selection. Only verified reader output becomes an option."""

from collections import Counter, defaultdict
from datetime import date, datetime
import json
from decimal import Decimal
from pathlib import Path
import re
from urllib.parse import urlsplit

from au_ree_v3.census_display_evidence import source_anchor
from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.census_display_standard import entry
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.derivation_math import contained_mass, converted_reported_interval
from au_ree_v3.derivations import registered_formula
from au_ree_v3.normalization import reported_interval
from au_ree_v3.researcher_resource_rules import publication_bound

# Printed project rankings contain totals, never a breakdown into M&I and Inferred.
_ROW = re.compile(
    r"^\s*(?P<project>\S.*?)[ \t]{2,}(?P<stage>[A-Za-z][A-Za-z -]*?)\s{2,}"
    r"(?P<owner>\S.*?)\s{2,}(?P<ore>\d+(?:[ ,]\d{3})*(?:\.\d+)?)\s{2,}"
    r"(?P<grade>\d+(?:\.\d+)?)\s{2,}(?P<mass>\d+(?:[ ,]\d{3})*(?:\.\d+)?)"
    r"\s{2,}(?P<day>\d{2}/\d{2}/\d{4})\s*$"
)
_TOTAL = (("ore", "Mt", "礦石量"), ("grade", "%", "TREO 品位"), ("mass", "kt", "TREO 含量"))


def panel(lines):
    """Require column order, all three units, source type and resource-date heading."""
    for j, line in enumerate(lines):
        if not re.fullmatch(r"(?i)\s*Project\s+Status\s+Owner\s*", line) or not 0 < j < len(lines)-1:
            continue
        if " ".join(lines[j-1].split()) != "Resources Av. grade Contained Resource":
            continue
        if " ".join(lines[j+1].split()) != "(Mt) (% TREO) TREO (kt) date":
            continue
        heading = " ".join(" ".join(lines[max(0, j-7):j-1]).split())
        if not re.search(r"(?i)\bMineral Resource Estimates reported in accordance with JORC", heading):
            continue
        if not re.search(r"(?i)\bprojects\b.*\bcontained\b.*\bTREO\b", heading):
            continue
        yield j + 2, heading


def project_rows(text, name):
    lines = text.splitlines()
    for start, heading in panel(lines):
        for n, line in enumerate(lines[start:], start + 1):
            if not line.strip() or re.match(r"(?i)\s*(?:table |notes?\b|resource estimates have)", line):
                break
            match = _ROW.fullmatch(line)
            if match and match["project"].casefold() == name.casefold():
                yield n, line.strip(), heading, " ".join(" ".join(lines[start-3:start]).split()), match.groupdict()


def checked_total(row, latest):
    try:
        day = datetime.strptime(row["day"], "%d/%m/%Y").date()
        if day > date.fromisoformat(latest):
            return
        ore, grade, mass = (reported_interval(row[k].replace(" ", "").replace(",", "")) for k, _, _ in _TOTAL)
        if min(ore[1], grade[1], mass[1]) <= 0 or grade[0] > 100:
            return
        _, limits = contained_mass(ore, grade, 10)
        if Decimal(limits[0]) > mass[2] or Decimal(limits[1]) < mass[1]:
            return
        return day.isoformat(), limits
    except ValueError:
        return


def inventory_statement(project, ed, survey, pages, cutoff, *, match_owner=False):
    """A government publisher's registered project total is display evidence only."""
    pid, sha = project.project_id, ed["sha256"]
    url = urlsplit(ed["final_url"])
    if (not match_owner and pid not in ed["project_ids"]) or url.scheme != "https" or not (url.hostname or "").endswith(".gov.au"):
        return {}
    temporal = TemporalDecision(**ed["temporal_decision"])
    clock = publication_bound(temporal, cutoff)
    if not clock or temporal.source_sha256 != sha or temporal.cutoff > cutoff:
        return {}
    matches = [(pg, *hit) for pg in pages for hit in project_rows(survey.pages(sha)[pg-1], project.name)]
    if len(matches) != 1:
        return {}
    pg, n, quote, heading, headers, row = matches[0]
    if match_owner:
        from zoneinfo import ZoneInfo
        from au_ree_v3.sources import validate_capture_proof

        if not project.developer or row["owner"].casefold() != project.developer.casefold():
            return {}
        capture = validate_capture_proof(survey.cas, ed["receipt_sha256"], sha, ZoneInfo("Asia/Taipei"))
        if (capture.evidence_id not in temporal.matching_evidence_ids
                or json.loads(survey.cas.read(ed["receipt_sha256"]))["final_url"] != ed["final_url"]):
            return {}
    checked = checked_total(row, clock["publication_sort_day"])
    if not checked or not all(survey.witness(sha, pg, part) for part in (quote, heading, headers)):
        return {}
    day, limits = checked
    sid = digest(as_json([sha, pg, n, quote, pid]))
    scope = row["project"] + " · " + day + " · 政府彙編專案合計"
    proof = source_anchor(ed, page=pg, quote=quote, locator=f"PDF page {pg}, line {n}",
                          published_at=clock["published_at"] or "", **{k:v for k,v in clock.items() if k != "published_at"},
                          subject_project=pid, capture_sha256=ed["receipt_sha256"], role="R-SCOPE-PROJECT-TOTAL",
                          header=heading, columns=headers, printed_owner=row["owner"], date_label="Resource date",
                          raw_totals={k:row[k] for k, _, _ in _TOTAL}, calculation="ore_mt × grade_pct × 10",
                          calculated_kt_interval=limits, display_only=True, formal=False, mcda_eligible=False)
    if match_owner:
        proof["metadata"]["inventory_link"] = dict(
            registered_name=project.name, registered_owner=project.developer, row_line=n,
            document_projects=sorted(ed["project_ids"]), row_only=True, statement_id=sid,
        )
    fields = dict(statement_id=sid, scope=scope, statement_date=day, category="TOTAL",
                  basis="政府彙編原報總量，未分列資源類別。原表業主 " + row["owner"] + "，不據此更新開發商。")
    return {k:entry(v, "AS_REPORTED_RESOURCE", proof, **fields, raw_value=raw)
            for k, v, raw in (("mre_scope", scope, row["project"]), ("mre_date", day, row["day"]),
                              ("mre_status", "有 MRE（政府彙編合計）", heading))}


def related_inventory_projects(project, projects, registry):
    """A shared title under the same owner can be a subordinate estimate, not a second project total."""
    from au_ree_v3.exchange_listing import same_registered_issuer

    def titles(record):
        return {r["value"] for r in record["cells"].get("tenements", {}).get("entries", ()) if r["value"]}

    pid = project["project_id"]
    for other in projects:
        peer = other["project_id"]
        if peer == pid or not other["cells"]["mre_scope"]["entries"]:
            continue
        if not same_registered_issuer(registry[pid].developer, registry[peer].developer):
            continue
        if shared := titles(project) & titles(other):
            yield other, sorted(shared)


def collision_lines(survey, project, cutoff, *, edition_sha=None):
    """Only follow qualified physical editions of each registered project."""
    for h in ([edition_sha] if edition_sha else sorted(survey.editions)):
        for e in survey.editions.get(h, ()):
            if project not in e["project_ids"]:
                continue
            td = TemporalDecision(**e["temporal_decision"])
            if td.source_sha256 == h and td.cutoff <= cutoff and publication_bound(td, cutoff):
                for n, page in enumerate(survey.pages(h), 1):
                    yield h, n, [" ".join(s.split()) for s in page.splitlines()]
                break


def comparison(totals, ore, grade, unit):
    """Compare nominal published values to all three printed intervals, for review only."""
    mass = converted_reported_interval(ore, unit, "Mt", None)
    percent = converted_reported_interval(grade, "ppm", "%", None)
    formula = registered_formula("contained-treo-from-mt-ppm-v1")
    kt, _ = contained_mass(mass, reported_interval(grade), formula.factor)
    nominal = dict(ore=mass[0], grade=percent[0], mass=Decimal(kt))
    bounds = {key: reported_interval(t.replace(" ", "").replace(",", "")) for key, t in totals.items()}
    if all(bounds[key][1] <= value <= bounds[key][2] for key, value in nominal.items()):
        return dict(formula_id=formula.formula_id, formula_sha256=formula.sha256,
                    inputs=dict(ore=ore, unit=unit, grade_ppm=grade),
                    intervals={k:[str(a), str(b)] for k, (_, a, b) in bounds.items()},
                    converted={name: format(value, "f") for name, value in nominal.items()})


def amount_overlap(lines, subject, totals):
    """Compare printed Bt and ppm to a summary's Mt, percent and kt. Never return an operand."""
    caption = re.compile(rf"\b{re.escape(subject)}\s+(?:Inferred|Indicated|Measured) Mineral Resource Estimate\b", re.I)
    for n, title in enumerate(lines):
        if not caption.search(title):
            continue
        body = [(k, s) for k, s in enumerate(lines[n+1:n+9], n+2) if s]
        if (len(body) < 3 or not body[0][1].startswith("Cut-off Tonnage TREO ")
                or not body[1][1].startswith("TREO (ppm) (Bt) (ppm)")):
            continue
        for k, line in body[2:]:
            values = line.replace(",", "").split()
            if len(values) < 3 or not all(re.fullmatch(r"\d+(?:\.\d+)?", t) for t in values[:3]):
                break
            if result := comparison(totals, values[1], values[2], "Bt"):
                yield dict(caption=title, headers=body[:2], line=k, quote=line, **result)


def inventory_conflict(project, other, shared, item, cutoff, survey):
    pid, peer = project["project_id"], other["project_id"]
    proof = item["evidence"]
    finding = dict(project_id=pid, overlapping_project=peer, shared_titles=shared,
                   reason="Shared holder and mining title with another selected estimate. Need an independent whole-project breakdown.",
                   summary=proof, issuer_comparisons=[])
    revised = re.compile(r"\bsupersedes the maiden (.{2,48}?) MRE announced on (\d{1,2} [A-Za-z]+ 20\d\d)\.", re.I)
    for scope in other["cells"]["mre_scope"]["entries"]:
        for sha, pg, text in collision_lines(survey, peer, cutoff, edition_sha=scope["evidence"]["sha256"]):
            for change in revised.finditer(" ".join(" ".join(text).split())):
                if change[1] not in scope["scope"] or change[1] not in other["name"]:
                    continue
                try:
                    day = datetime.strptime(change[2], "%d %B %Y").date().isoformat()
                except ValueError:
                    continue
                if day != item["statement_date"]:
                    continue
                for h, n, lines in collision_lines(survey, pid, cutoff):
                    for match in amount_overlap(lines, change[1], proof["metadata"]["raw_totals"]):
                        finding["issuer_comparisons"].append(dict(
                            original=dict(sha256=h, page=n, **match),
                            supersession=dict(sha256=sha, page=pg, quote=change[0])))
    return finding


def official_tables(survey, cutoff):
    for h in sorted(survey.editions):
        choices = [e for e in survey.editions[h] if e["kind"] == "pdf" and e.get("integrity") == "EXACT_SHA"
                   and (urlsplit(e["final_url"]).hostname or "").endswith(".gov.au")
                   and e["temporal_decision"]["status"] == "ELIGIBLE"
                   and e["temporal_decision"]["cutoff"] <= cutoff]
        if not choices:
            continue
        ed = min(choices, key=lambda e: (e["temporal_decision"]["earliest_proven_public_date"], e["receipt_sha256"]))
        pages = [n for n, text in enumerate(survey.pages(h), 1) if any(panel(text.splitlines()))]
        if pages:
            yield ed, pages


def inventory_options(board, survey, *, registry=None, conflicts=None):
    """Link a printed government ranking row, without registering its siblings for that project."""
    from au_ree_v3.census_display_recovery import select_readback_items
    from au_ree_v3.registry import load_registry

    if registry is None:
        path = Path(__file__).resolve().parents[2] / "config/research_profiles/project_registry_2026-11-28.json"
        registry = {p.project_id: p for p in load_registry(path).projects}
    names = Counter(p.name.casefold() for p in registry.values())
    needed = ("mre_scope", "mre_date", "mre_status")
    pending = {p["project_id"]: registry[p["project_id"]] for p in board["projects"]
               if p["name"] == registry[p["project_id"]].name and names[p["name"].casefold()] == 1
               and all(not p["cells"][f]["entries"] and p["cells"][f]["status"] in {"NO_SOURCE", "NEEDS_VERIFICATION"}
                       for f in needed)}
    batches = defaultdict(list)
    for ed, pages in official_tables(survey, board["cutoff"]):
        for pid, project in pending.items():
            data = inventory_statement(project, ed, survey, pages, board["cutoff"], match_owner=True)
            if data:
                batches[pid].append(data)
    result = []
    by_id = {p["project_id"]: p for p in board["projects"]}
    for pid, group in sorted(batches.items()):
        if len(group) != 1:
            continue  # No priority rule between distinct government editions.
        related = list(related_inventory_projects(by_id[pid], board["projects"], registry))
        if related:
            if conflicts is not None:
                for other, shared in related:
                    conflicts.append(inventory_conflict(by_id[pid], other, shared, group[0]["mre_scope"],
                                                        board["cutoff"], survey))
            continue
        selected = select_readback_items("mre_scope", [group[0]["mre_scope"]])
        if not selected:
            continue
        for f in needed:
            for item in linked_options([group[0][f]], selected):
                result.append(dict(project_id=pid, column_id=f, entry=item, method="mass", extra_entries=[],
                                   note="政府彙編專案全名及表列業主與登錄一致。限該列專案合計，不分攤至子礦床與分類。"))
    return result


def total_details(anchor):
    """Materialise the printed numeric totals in details only. No operands for class formulas."""
    proof = anchor["evidence"]
    meta = proof["metadata"]
    for k, unit, label in _TOTAL:
        raw = meta["raw_totals"][k]
        yield entry(raw.replace(" ", "").replace(",", ""), "AS_REPORTED_RESOURCE", proof,
                    raw_value=raw, unit=unit, raw_unit=unit, basis=label + " · 政府彙編，限專案合計",
                    scope=anchor["scope"], statement_date=anchor["statement_date"],
                    statement_id=anchor["statement_id"], category="TOTAL", badges=["TOTAL_ONLY"])


def queue_options(fields, inputs, additions, receipt):
    """Schedule newly witnessed candidates only for missing keys. Preserve conflicts for direct()."""
    options, _, refs = inputs
    for field in sorted(fields.intersection(additions)):
        seen = {digest(as_json(x)) for x in options[field]}
        for item in additions[field]:
            fingerprint = digest(as_json(item))
            if fingerprint not in seen:
                options[field].append(item)
                seen.add(fingerprint)
                if receipt and receipt not in refs[field]:
                    refs[field].append(receipt)


def statement_feedback(project, scope, index, view, jobs, rules, cutoff, fields, inputs):
    """Account for every registered statement cue, separating document, page and bound readings."""
    pid = project.project_id
    result = dict(documents=0, same_page=0, pages=0, candidates=0, cases=[])
    if "mre_scope" not in fields:
        return result
    for h, ed in sorted(scope.items()):
        pages = index[h]["roles"].get("statement", [])
        if not pages:
            continue
        local = sorted(set(index[h]["aliases"].get(pid, ())).intersection(pages))
        result["documents"] += 1
        result["same_page"] += bool(local)
        result["pages"] += len(local)
        if not local:
            continue
        data, stamp = jobs.run("project_statement", [pid, ed, local, rules["feedback"], cutoff],
                               lambda: inventory_statement(project, ed, view, local, cutoff))
        result["cases"].append(dict(sha256=h, pages=local, receipt=stamp, qualified=bool(data)))
        if data:
            result["candidates"] += 1
            queue_options(fields, inputs, {k:[v] for k, v in data.items()}, stamp)
    return result


def linked_options(values, selected):
    """Never detach an inventory status or resource date from its selected scope."""
    return [v for v in values if v["evidence"].get("metadata", {}).get("role") != "R-SCOPE-PROJECT-TOTAL"
            or any(s.get("statement_id") == v["statement_id"] and v["statement_id"] and
                   s["evidence"]["sha256"] == v["evidence"]["sha256"] for s in selected)]


def routed_options(data, locations, pid, sha, clock, view):
    """Only entries emitted by the target's native reader for the exact re-read row."""
    eligible = [r for r in data["review"] if r["keys"]["row"] in locations
                and r["subjects"] == [pid] and not r["issue"] and r.get("statement_id")]
    result = {}
    for f, items in data["options"].items():
        for item in items:
            a = item["evidence"]
            if a["sha256"] != sha or a["metadata"].get("temporal_decision_id") != clock:
                continue
            if not any(belongs(item, f, r) for r in eligible):
                continue
            if not view.witness(sha, a["page"], a["quote"]):
                raise ValueError("missing target original")
            result.setdefault(f, []).append(item)
    return result


def belongs(item, field, row):
    if field.startswith("mre_"):
        return (item["scope"] == row["scope"] and item["evidence"]["page"] == row["page"]
                and field in ("mre_scope", "mre_status") and item["evidence"]["quote"] == row["scope"])
    return item["statement_id"] == row["statement_id"] and any(
        t["role"] == field and t["locator"] == item["evidence"]["locator"] for t in row["tokens"])


def refresh_options(field, changed, readings, cells, plan_fields, reread):
    """Refresh only field readers that consume a newly selected prerequisite."""
    options, signals, refs = readings
    if changed and (field in plan_fields or field.startswith("el_")):
        o, s, r = reread()
        if field in plan_fields:
            options[field] = o[field]
        else:
            queue_options({field}, readings, o, None)
        signals[field] = s[field]
        refs[field] = sorted(set(refs[field] + r[field]))
    if field != "mre_scope" and field.startswith("mre_"):
        options[field] = linked_options(options[field], cells["mre_scope"]["entries"])


def corroborate_rows(rows, signatures):
    """Require both the full semantic partition and the same printed table in another edition."""
    from collections import defaultdict

    lookup = defaultdict(list)
    for r in rows:
        if r["lane"] == "table" and not r.get("issue") and r["keys"]["estimate"] and r["keys"]["partition"]:
            lookup[r["project"], r["sha256"], r["page"], r["caption"], r["keys"]["partition"]].append(r)
    result = {}
    for (pid, h, pg, caption, partition), candidates in lookup.items():
        if len(candidates) != 1:
            continue
        row, = candidates
        for link in signatures.get((pid, h), ()):
            other, n, line = link["other"]
            if other == h or (link["page"], link["caption"]) != (pg, caption):
                continue
            targets = lookup.get((pid, other, n, line, partition), [])
            if len(targets) != 1 or values(row) != values(targets[0]) or not values(row):
                continue
            result.setdefault(row["id"], []).append(dict(signature=link["signature"], witness=targets[0]["id"]))
    return result


def values(row):
    return [(t["role"], t["value"], t["unit"], t["chemical_basis"]) for t in row["tokens"] if t.get("role")]


# These window labels describe where to search. They are never measurement or selection inputs.
_SCOPE_HINT = re.compile(r"(?i)\b(?:mineral resources?|MRE|JORC|resource (?:estimate|statement|summary)|"
                         r"measured|indicated|inferred|resources? at|\d+(?:\.\d+)?\s*Mt\b)")
_CONTEXT = {
    "estimate": r"\b(?:mineral resources?|MRE|resource (?:estimate|statement|summary))\b",
    "classification": r"\b(?:Measured|Indicated|Inferred|M\s*&\s*I)\b",
    "threshold": r"\bcut[ -]?off\b",
    "chemical": r"\b(?:TREO|REO|MREO|TREYO|[a-z]{1,2}[2-6]O(?:3|7|11)|CeO2)\b",
    "material": r"\b(?:in[ -]situ|whole[ -]ore|concentrate|heavy minerals?|ore tonnes|dry tonnes)\b",
    "amount": r"\d\s*(?:Mt|kt|tonnes)\b",
    "other commodity": r"\b(?:gold|copper|lithium|scandium|gallium|zinc|coal|uranium|HM|THM|nickel)\b",
    "non resource": r"\b(?:exploration target|insufficient|has not|no mineral resource|"
                    r"not established|uncertain|proximit[y]|adjacent|competent person|sampling techniques)\b",
    "trial": r"(?i)\b(?:vesting|upon reporting|samples?|fractions?|metallurg\w+|recoveries|drill holes?)\b",
    "update": r"\b(?:upgraded?|updated?|revised|increase[d]?)\b",
}
_CONTEXT = {k: re.compile(v, re.I) for k, v in _CONTEXT.items()}


def context_markers(text):
    return {role: m[0] for role, pattern in _CONTEXT.items() if (m := pattern.search(text))}


def scope_passages(text, alias, page):
    """Look in the same paragraph or neighbouring printed lines, preserving the physical positions."""
    from research.census_recovery.announcement_registry import compact
    lines = [compact(line) for line in text.splitlines()]
    for i, line in enumerate(lines):
        if not alias.search(line):
            continue
        nearby = [j for j in range(max(0, i-3), min(len(lines), i+4)) if _SCOPE_HINT.search(lines[j])]
        if not nearby:
            continue
        closest = min(nearby, key=lambda j: (abs(j-i), j))
        start, stop = min(i, closest), max(i, closest)
        quote = " ".join(" ".join(lines[start:stop+1]).split())
        yield dict(page=page, line=i+1, start=start+1, end=stop+1, quote=quote, roles=context_markers(quote))


def search_need(reasons, *, physical_pages, unbound):
    """Choose a document type, not a substitute source or an inferred scientific value."""
    if not physical_pages:
        return "publisher notice identifying the project or tenure"
    if not reasons:
        return "local estimate table and named deposit" if unbound else "issuer resource announcement"
    if reasons.get("scope and REE lead"):
        return "dated original with a named REE table, grade denominator and class partition"
    if reasons.get("other commodity"):
        return "separate REE disclosure for this deposit, not a co-product total"
    if reasons.get("other issuer") or reasons.get("multiple projects"):
        return "issuer or tenure match for the local section"
    if reasons.get("non resource"):
        return "published resource statement beyond exploration or sampling"
    return "original deposit table with explicit rare-earth chemistry"


def scope_inputs(case, index, records, owners, gaps, roster, reader, cutoff, rule):
    """Only an edition read by this case should invalidate a cached local name review."""
    pid = case["project_id"]
    documents = {a["sha256"] for a in case["scope_search"]["cases"]}
    documents.update(h for h, item in index.items() if pid in item["aliases"])
    evidence = [(h, records[h]["checkpoint"], sorted(owners[h]), index[h]["pages"],
                 index[h]["aliases"].get(pid, ())) for h in sorted(documents)]
    return [pid, "mre_scope", rule, cutoff, reader, roster, case["gate"], case["scope_search"]["cases"],
            evidence, gaps]


def printed_class_conflict(quote, category):
    """Warn when a printed total explicitly includes a class absent from the proposed label."""
    if not category:
        return False
    match = re.search(r"(?i)\bM(?:easured)?\s*\+\s*Ind(?:icated)?\s*\+\s*Inf(?:erred)?\b", quote)
    return bool(match and "INFERRED" not in category.upper())


def percentage_role(line, column, width):
    """Classify an anchored quantity in context. A relative change cannot supply a grade."""
    from research.census_recovery.statement_panels import role
    start = column-1
    if not re.fullmatch(r"\d+(?:\.\d+)?", line[start:start+width]):
        return None
    following = line[start+width:]
    if re.match(r"(?i)\s*%\s+(?:increase|decrease|growth|higher|lower)\b", following):
        return "change"
    prefix = line[:start]
    if re.search(r"(?i)\b(?:increase|decrease|growth)\s+(?:of|by)\s*$",prefix):
        return "change"
    if re.search(r"(?i)\bcut[ –-]?off(?:\s+grade)?(?:\s+of)?\s*[=:>≥]*\s*$",prefix):
        return "cutoff"
    if re.match(r"(?i)\s*-?\s*(?:ppm|%)\s*(?:[a-z0-9–\-]+\s+){0,3}cut[ –-]?off\b",following):
        return "cutoff"
    if len(re.findall(r"\d+(?:\.\d+)?\s*(?:ppm|%)",line,re.I)) == 1:
        return role(line)
    return None
