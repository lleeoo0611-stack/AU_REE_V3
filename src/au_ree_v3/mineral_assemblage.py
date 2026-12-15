"""Reopen anchored mineral-sands rows and check HM fractions, never assume a TREO assay."""

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re

from .documents import pdf_pages
from .normalization import reported_interval
from .research_graph import anchor, edge, fact, insert, key, node

CASES = ("Avonbank", "Balranald", "Coburn", "WIM150", "Copi", "Wimmera")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def read_row(row, content):
    if hashlib.sha256(content).hexdigest() != row["sha256"]:
        raise ValueError("CAS digest mismatch")
    page = pdf_pages(content, row["page"])[-1]
    lines = page.splitlines()
    evidence = json.loads(row["evidence"])
    top = int(re.search(r"line (\d+)", evidence["header"]["locator"])[1])
    index, left, right = map(int, re.search(r"line (\d+), columns (\d+)-(\d+)", row["locator"]).groups())
    raw = lines[index-1]
    literal = raw[left-1:right]
    if " ".join(raw.split()) != " ".join(row["quote"].split()) or Decimal(literal.replace(",", "")) != Decimal(row["value"]):
        raise ValueError("anchored ore row mismatch")
    if row["unit"] != "Mt" or row["category"] != "INFERRED_ONLY" or not 0 < top < index:
        raise ValueError("ambiguous class or ore unit")
    header = []
    for pos, line in enumerate(lines[max(0, top-4):min(top+5, index-1)], max(0, top-4)):
        if pos >= top and re.match(r"\s*(?:(?:Measured|Indicated|Inferred)\s+)?\d", line):
            break
        header.append(line)
    tokens = list(NUMBER.finditer(raw, left-1))
    if not tokens or any(raw[x.end():y.start()].strip() for x, y in zip(tokens, tokens[1:])):
        raise ValueError("unresolved or censored cell")
    heading = "\n".join(header)
    pairs, mass = bindings(heading, tokens, page)
    notes = [line.strip() for line in lines[index:] if re.search(r"M \+ X represents|rare earth minerals|assemblage is .+percentage of the HM", line, re.I)]
    return "\n".join([heading, *notes]), pairs, mass


def bindings(header, tokens, page):
    labels = " ".join(header.lower().split())
    if not re.search(r"\b(?:t?hm|heavy minerals?|total heavy|heavy oversize)\b", labels) or "%" not in labels:
        raise ValueError("no heavy mineral grade header")
    mass = len(re.findall(r"\bmt\d*\b", labels)) == 2 and "in situ" in labels
    grade_idx = 2 if mass else 1
    if len(tokens) <= grade_idx:
        raise ValueError("missing heavy mineral fraction")
    grade = tokens[grade_idx]
    # Reject a shifted or blank grade even if the next percentage is plausible.
    marks = [m for line in header.splitlines() for m in re.finditer(r"%|\bT?HM\b|\bheavy\b", line, re.I)]
    if not any(abs(m.start() - grade.start()) <= (11 if mass else 5) for m in marks):
        raise ValueError("grade column shifted")
    values = [("hm_grade", "HM", grade)]
    explicit = re.search(r"assemblage in hm|% of total heavy mineral|% within .*total heavy minerals", labels)
    if explicit and re.search(r"monazite\*? xenotime\*?", labels):
        pair = next(re.search(r"monazite\*?\s+(xenotime)", line.lower()) for line in header.splitlines()
                    if "monazite" in line.lower() and "xenotime" in line.lower())
        if (pair and pair.start()-2 <= tokens[-2].start() < pair.start(1)-1
                and pair.start(1)-2 <= tokens[-1].start() <= pair.end()+2):
            values.extend([("mineral_fraction", "monazite", tokens[-2]),
                           ("mineral_fraction", "xenotime", tokens[-1])])
    elif explicit and "m + x" in labels and re.search(r"m \+ x.*monazite and xenotime", page, re.I):
        values.append(("mineral_fraction", "monazite+xenotime", tokens[-1]))
    return values, tokens[1].group() if mass else None


def store_partition(db, ore, heading, pairs):
    pid, statement = ore["project_id"], ore["statement_id"]
    context = {k: ore[k] for k in ("statement_id", "scope", "category", "cutoff", "effective_date")}
    source = ore["anchor_id"]
    rule = dict(anchor_id=source, rule="mineral partition experiment")
    ore_node = node(db, key(statement, "ore"), "Material", "whole ore")
    hm = node(db, key(statement, "heavy"), "Material", "heavy minerals")
    step = node(db, key(statement, "partition"), "ProcessStage", "HM accounting, no recovery assumed")
    edge(db, statement, "HAS_MATERIAL", ore_node, **rule)
    edge(db, ore_node, "INPUT_TO", step, **rule)
    edge(db, hm, "OUTPUT_OF", step, **rule)
    edge(db, ore_node, "CONTAINS", hm, **rule)
    for label in ("monazite", "xenotime", "zircon", "rutile", "ilmenite", "leucoxene"):
        terms = heading.lower().splitlines()
        split_header = any(re.search(label[:4]+"-", x) and label[4:] in y for x, y in zip(terms, terms[1:]))
        if label in heading.lower() or split_header or any(label in s for _, s, _ in pairs):
            mineral = node(db, key(statement, label), "Mineral", label)
            edge(db, hm, "HAS_MINERAL", mineral, metadata={"header": heading}, **rule)
    observations = {"ore_mass": ore["id"]}
    for role, species, token in pairs:
        locator = ore["locator"].split("columns")[0] + f"columns {token.start()+1}-{token.end()}"
        witness = anchor(db, ore["sha256"], page=ore["page"], locator=locator, quote=ore["quote"],
                         metadata={"header": heading, "reported_species": species, "ore": ore["id"]})
        target = "WHOLE_ORE" if role == "hm_grade" else "HEAVY_MINERAL"
        fid = fact(db, pid, role, token.group(), origin="mineral assemblage table", anchor_id=witness,
                   subject_id=ore_node if role == "hm_grade" else hm, unit="%", numeric_value=token.group(),
                   species=species, basis="mass fraction", material=target, **context)
        observations[role if role == "hm_grade" else species] = fid
    return observations


def check(db, ore, content, calculate, missing_inputs):
    heading, pairs, reported = read_row(ore, content)
    available = store_partition(db, ore, heading, pairs)
    ids = [available["ore_mass"], available["hm_grade"]]
    results = [calculate(db, "hm_mass", ids)]
    conflicts = []
    if reported:
        _, lo, hi = reported_interval(reported)
        if hi < Decimal(results[0]["low"]) or lo > Decimal(results[0]["high"]):
            conflicts.append("calculated HM outside reported mass interval")
    carriers = list(available.values())[2:]
    if not conflicts:
        for carrier in carriers:
            results.append(calculate(db, "carrier_mass", [*ids, carrier]))
    needed = missing_inputs(db, "mineral_treo", ids + carriers[:1])
    fields = dict(project_id=ore["project_id"], statement_id=ore["statement_id"], anchor_id=ore["anchor_id"],
                  formula_id="mineral_treo", available=available, missing=needed, outputs=results, conflicts=conflicts)
    insert(db, "flow_check", **fields)
    return dict(**fields, status="conflict" if conflicts else "checked", page=ore["page"], sha256=ore["sha256"],
                reported_hm_mt=reported, scope=ore["scope"], category=ore["category"],
                input_header=heading, uses="experimental HM accounting only, not contained TREO or recoverable mineral")


def verify_assemblages(db, cas, calculate, lookup, missing_inputs):
    results = []
    for name in CASES:
        matches = db.execute("""SELECT f.id FROM fact f JOIN graph_node n ON n.id=f.project_id
                        WHERE n.name LIKE ? AND f.quantity IN ('inf_ore_mt','ore_mass','ore_tonnage')
                        AND f.category='INFERRED_ONLY' AND f.origin!='interval calculation'
                        AND f.status IN ('candidate','formal','verified') ORDER BY f.id""", ("%"+name+"%",)).fetchall()
        if not matches:
            results.append(dict(project=name, status="BLOCKED", missing=["anchored ore row"]))
        for fid, in matches:
            ore = lookup(db, fid)
            file = Path(cas) / "objects" / ore["sha256"]
            if not file.is_file():
                results.append(dict(project=name, status="BLOCKED", missing=[ore["sha256"]]))
                continue
            results.append(dict(project=name, **check(db, ore, file.read_bytes(), calculate, missing_inputs)))
    return results


def composition_rows(previous, page, resource_scope):
    """Join an explicit forward reference to a normalized oxide distribution.

    This is a distribution within oxides, not an assay of oxide mass in HM.
    It has no resource classification even when the adjacent page has one.
    """
    from .normalization import KNOWN_OXIDE_SPECIES
    scope = re.fullmatch(r"Table \d+: (.+?) Mineral Resource Estimate\.?", resource_scope, re.I)
    header = re.match(r"\s*(Table (\d+): Ratio of rare earth oxide elements contained in the "
                      r"monazite and xenotime\.)\s+Rare earth oxide\s+Oxide %", page, re.I)
    if not header or not scope:
        return []
    prior = " ".join(previous.split())
    name = re.escape(scope[1])
    ref = re.search(rf"For {name} the ratio of monazite to xenotime is .{{1,96}}?based on .+?composite "
                    rf"samples\. The ratio of rare earth elements contained in the rare earth bearing "
                    rf"minerals monazite and xenotime is presented in Table {header[2]} below\.", prior, re.I)
    if not ref:
        return []
    data = re.search(r"(?m)^\s*Total\s+100%\s*$", page[header.end():])
    if not data:
        return []
    body = page[header.end():header.end()+data.start()]
    pairs = []
    pattern = r"([A-Za-z]+)\s+(?:\((\w+)\)\s+(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s+\((\w+)\))"
    for hit in re.finditer(pattern, body):
        species, value = hit[2] or hit[5], hit[3] or hit[4]
        if species not in KNOWN_OXIDE_SPECIES:
            return []
        line = page.count("\n", 0, header.end()+hit.start()) + 1
        pairs.append((species, value, line, hit[0], header[1], ref[0]))
    if not pairs or len(set(x[0] for x in pairs)) != len(pairs):
        return []
    if re.sub(pattern, "", body).replace("For personal use only", "").strip():
        return []
    bounds = [reported_interval(x[1]) for x in pairs]
    if sum(x[1] for x in bounds) <= 100 <= sum(x[2] for x in bounds):
        return pairs
    return []


def relative_assemblages(db, cas):
    """Resolve scoped, same-version carrier distributions with an explicit total."""
    sql = """SELECT c.project_id,c.statement_id,f.scope,a.sha256 FROM flow_check c
             JOIN fact f ON f.id=c.available->>'$.ore_mass'
             JOIN evidence_anchor a ON a.id=c.anchor_id WHERE c.conflicts='[]'
               AND EXISTS(SELECT 1 FROM document_provenance p WHERE p.sha256=a.sha256
                 AND p.project_id=c.project_id AND p.temporal_status='ELIGIBLE')
             ORDER BY c.project_id,c.statement_id"""
    saved = []
    for pid, statement, scope, sha in db.execute(sql):
        if not re.fullmatch(r"Table \d+: (.+?) Mineral Resource Estimate\.?", scope, re.I):
            continue
        path = Path(cas) / "objects" / sha
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError("composition CAS digest mismatch")
        pages = pdf_pages(raw, None)
        for index in range(1, len(pages)):
            for species, value, line, quote, title, ref in composition_rows(pages[index-1], pages[index], scope):
                proof = dict(header=title, reference_page=index, reference=ref, total="100%",
                             unit="%", derivation_eligible=False, rule="relative-assemblage-v1")
                evidence = anchor(db, sha, index+1, f"{title} line {line}", quote, proof)
                saved.append(fact(db, pid, "oxide_composition", value, numeric_value=value, unit="%",
                    species=species, basis=species, material="OXIDE_DISTRIBUTION_IN_MONAZITE_XENOTIME",
                    statement_id=statement, scope=scope, category="MINERAL_COMPOSITE",
                    origin="relative mineral assemblage", anchor_id=evidence))
    return saved
