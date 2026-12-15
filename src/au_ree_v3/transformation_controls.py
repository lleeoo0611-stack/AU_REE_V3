"""Masked arithmetic controls. No historical output value enters the recomputation.

This checks the reversible operands retained with the SQL evidence. It does not
claim an extraction result when a former operand was itself a candidate.
"""
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import json

from .derivation_math import decimal_text
from .resource_witness import PageReader, recover
from .normalization import MAGNET_OXIDES as MAGNET, exact_unit_exponent, reported_interval

MEMBERS = {"hree_dytb": MAGNET[2:], "ndpr": MAGNET[:2], "magnet_reo": MAGNET}
CLASSES = {"Measured", "Indicated"}
# A second study may add new observations after migration. Keep this historical
# comparison closed to what was available in the archived batch.
SAMPLE = """WITH sample AS (
          SELECT f.* FROM fact f
          WHERE NOT EXISTS (SELECT 1 FROM archive_entry)
             OR f.id IN (SELECT fact_id FROM archive_entry WHERE section='cells')
          ) """


def transform(value, source, target):
    return reported_interval(value)[0].scaleb(exact_unit_exponent(source, target))


def oxide_sum(role, inputs, unit):
    species = {i.get("chemical_basis") or i.get("species"): i for i in inputs}
    if len(species) != len(inputs) or len({i["unit"] for i in inputs}) != 1:
        raise ValueError("duplicated species or incompatible units")
    source = inputs[0]["unit"]
    if unit is None:
        unit = source
    if source != unit and not (source == "%" and unit in ("% of TREO", "%（組成）")):
        raise ValueError("mismatched unit")
    values = {s: reported_interval(i["value"])[0] for s, i in species.items()}
    if role == "hree_dytb" and set(species) == {"PrNdDyTb_REO", "Nd2O3+Pr6O11"}:
        amount = values["PrNdDyTb_REO"] - values["Nd2O3+Pr6O11"]
    elif set(species) == set(MEMBERS[role]):
        amount = sum(values.values())
    else:
        raise ValueError("chemical set incomplete")
    if amount < 0:
        raise ValueError("negative oxide balance")
    return amount, unit


def row_product(ore, ore_unit, grade, grade_unit, hm=None):
    mass = transform(ore, ore_unit, "kt")
    fraction = transform(grade, grade_unit, "%") / 100
    if hm is not None:
        fraction *= transform(hm, "%", "%") / 100
    if not 0 <= fraction <= 1:
        raise ValueError("impossible grade")
    return mass * fraction


def products(operands):
    groups = defaultdict(dict)
    for item in operands:
        members = groups[item.get("category")]
        name = item["species"]
        if name in members:
            raise ValueError("duplicate input within classification")
        members[name] = item
    if set(groups) not in ({None}, CLASSES):
        raise ValueError("missing classification")
    total = Decimal(0)
    for group in groups.values():
        ore, grade = group["Ore"], group["TREO"]
        hm = group.get("HM")
        if hm and hm["unit"] != "%":
            raise ValueError("unrecognised mineral fraction")
        total += row_product(ore["value"], ore["unit"], grade["value"], grade["unit"], hm and hm["value"])
    return total


def contained(meta):
    if meta.get("operands"):
        return products(meta["operands"])
    if meta.get("operand_rows"):
        panel = meta["panel"]
        return sum(row_product(r["ore"]["text"], panel["ore"]["unit"], r["grade"]["text"],
                               panel["assay"]["unit"], r.get("fraction", {}).get("text"))
                   for r in meta["operand_rows"])
    if meta.get("class_rows"):
        rows = [meta["class_rows"][k]["quantities"]["contained_treo_kt"] for k in CLASSES]
        return sum(transform(r["value"]["text"], r["unit"], "kt") for r in rows)
    rows = [meta["matching_rendition"][k]["Contained"] for k in CLASSES]
    if any(r["unit"]["text"] != "TREO (t)" for r in rows):
        raise ValueError("unrecognised contained unit")
    return sum(transform(r["literal"], "t", "kt") for r in rows)


def recompute(db, pid, statement, role, meta):
    if role == "elements_reported":
        fields = {q for q, in db.execute(SAMPLE + """SELECT DISTINCT quantity FROM sample
                    WHERE project_id=? AND statement_id=? AND quantity GLOB 'el_*'
                      AND status NOT IN ('model','conflict')""", (pid, statement))}
        if not fields or fields != set(meta["element_fields"]):
            raise ValueError("element evidence differs")
        return f"{len(fields)}/15", ""
    if role in MEMBERS:
        value, unit = oxide_sum(role, meta["operands"], meta.get("unit"))
    else:
        value, unit = contained(meta), "kt"
    return decimal_text(value), unit


def replay(db, cas=None):
    # Separate reads: only after restoring operands, reveal the answers for comparison.
    sql = SAMPLE + """SELECT f.id,f.project_id,f.quantity
           FROM sample f JOIN evidence_anchor a ON a.id=f.anchor_id
           WHERE f.origin IN ('DISPLAY_DERIVATION','REVIEWED_ORIGINALS')
           AND json_extract(f.metadata,'$.badges')='["CALCULATED"]'
           AND f.quantity IN ('inf_treo_kt','mi_treo_kt','ndpr','hree_dytb','magnet_reo','elements_reported')
           AND (SELECT count(*) FROM sample x WHERE x.project_id=f.project_id AND x.quantity=f.quantity)=1
           ORDER BY f.project_id,f.quantity"""
    rows = []
    targets = db.execute(sql).fetchall()
    siblings = sibling_facts(db, {t[0] for t in targets})
    pages = PageReader(cas) if cas else None
    baseline = {fid: blind_prediction(siblings[pid], role) for fid, pid, role in targets}
    predictions = {fid: resolve(siblings[pid], role, baseline[fid], pages)
                   for fid, pid, role in targets}
    for fid, pid, role in targets:
        statement, evidence, page, basis = db.execute("""SELECT f.statement_id,a.metadata,a.page,f.basis FROM fact f
                                         JOIN evidence_anchor a ON a.id=f.anchor_id WHERE f.id=?""", (fid,)).fetchone()
        case = dict(project_id=pid, column_id=role, fact_id=fid, statement_id=statement)
        try:
            with localcontext() as context:
                context.prec = 60
                value, unit = recompute(db, pid, statement, role, json.loads(evidence))
        except (KeyError, ValueError, TypeError) as exc:
            value, unit = None, None
            case["reason"] = str(exc)
        expected, original_unit, sha = db.execute("SELECT value,unit,sha256 FROM observation_evidence WHERE id=?",
                                                  (fid,)).fetchone()
        chemistry = json.loads(evidence).get("native_chemical_label") or basis
        for label, output in (("baseline", baseline), ("blind", predictions)):
            attempt = compare_prediction(output[fid], role, expected, original_unit, statement, sha)
            case[label] = dict(attempt, criteria=criteria(attempt, pid, statement, page, sha, chemistry, original_unit))
        if value is None:
            rows.append(dict(**case, result="abstained"))
            continue
        same = value == expected if role == "elements_reported" else Decimal(value) == Decimal(expected)
        result = "matched" if same and original_unit == unit else "different value or unit"
        rows.append(dict(**case, computed=value, expected=expected, unit=unit, expected_unit=original_unit,
                         result=result))
    return dict(n=len(rows), scores=dict(Counter(r["result"] for r in rows)), rows=rows,
                blind_scores=dict(Counter(r.get("blind", {}).get("result", "abstained") for r in rows)),
                controls={label: metrics(rows, label) for label in ("baseline", "blind")},
                consulted=sorted(pages.opened) if pages else [],
                method="SQL sibling reconstruction and optional source reread anchored by visible facts")


def sibling_facts(db, hidden):
    """Mask all target observations *and* their anchors in one pass."""
    sql = SAMPLE + """SELECT f.project_id,f.statement_id,a.sha256,f.quantity,f.id,f.value,f.unit,
                    f.material,f.category,f.basis,a.quote,a.metadata,a.page
             FROM sample f JOIN evidence_anchor a ON a.id=f.anchor_id
             WHERE f.id NOT IN (SELECT value FROM json_each(?))
               AND f.status IN ('formal','verified','candidate')
               AND a.sha256 IS NOT NULL AND f.statement_id IS NOT NULL
               AND (f.quantity GLOB 'el_*' OR f.quantity IN
                ('mi_ore_mt','inf_ore_mt','mi_treo_grade','inf_treo_grade','magnet_reo','ndpr','mre_scope'))
             ORDER BY f.project_id,f.statement_id,a.sha256,f.quantity,f.id"""
    projects = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    cursor = db.execute(sql, (json.dumps(sorted(hidden)),))
    fields = [c[0] for c in cursor.description]
    for values in cursor:
        row = dict(zip(fields, values))
        row["metadata"] = json.loads(row["metadata"] or "{}")
        if row["metadata"].get("derivation_eligible") is False:
            continue
        projects[row["project_id"]][row["statement_id"], row["sha256"]][row["quantity"]].append(row)
    return projects


def operands(group, roles):
    rows = [group.get(role, []) for role in roles]
    if not all(len(entries) == 1 for entries in rows):
        raise ValueError("missing or ambiguous input")
    values = [entries[0] for entries in rows]
    if any(len({entry[k] for entry in values}) != 1 for k in ("category", "material")):
        raise ValueError("incompatible context")
    return values


def classified_mass(ore, grade):
    proof = grade["metadata"]
    controls = proof.get("control_rows")
    if controls and "TREO* (‘000 tonnes)" in str(proof.get("header")):
        # Prefer an explicitly labelled contained column over printed rounded grades.
        rows = [controls[k] for k in sorted(CLASSES)]
        if all(len(r[0].split()) == 4 and r[0].split()[1:3] == r[1:3] for r in rows):
            return sum(transform(r[0].split()[3], "‘000 tonnes", "kt") for r in rows)
    parts = proof.get("operands", [])
    if parts and {o.get("category") for o in parts} == CLASSES:
        return products(parts)
    return row_product(ore["value"], ore["unit"], grade["value"], grade["unit"])


def group_difference(group):
    magnet, ndpr = operands(group, ["magnet_reo", "ndpr"])
    members = magnet["metadata"].get("group_definition", {}).get("members", [])
    if set(members) != set(MAGNET) or not magnet["quote"] or magnet["quote"] != ndpr["quote"]:
        raise ValueError("no co-reported group definition")
    if magnet["basis"] != "PrNdDyTb_REO" or ndpr["basis"] != "Nd2O3+Pr6O11":
        raise ValueError("not a magnet partition")
    return [magnet, ndpr]


def independent_measure(group, role):
    if role == "elements_reported":
        keys = [k for k in group if k.startswith("el_")]
        if not 1 <= len(keys) <= 15:
            raise ValueError("no element series")
        return f"{len(keys)}/15", "", [r for k in keys for r in group[k]]
    if role in MEMBERS:
        if role == "hree_dytb" and {"magnet_reo", "ndpr"} <= group.keys():
            inputs = group_difference(group)
        else:
            inputs = operands(group, ["el_" + name.lower() for name in MEMBERS[role]])
        measured, unit = oxide_sum(role, [dict(i, species=i["basis"]) for i in inputs], None)
    else:
        prefix = role.split("_")[0]
        inputs = operands(group, [prefix + "_ore_mt", prefix + "_treo_grade"])
        if not (inputs[1]["basis"] or "").startswith("TREO"):
            raise ValueError("oxide basis unavailable")
        measured, unit = classified_mass(*inputs), "kt"
    return decimal_text(measured), unit, inputs


def blind_prediction(groups, role):
    candidates = []
    for (statement, sha), group in groups.items():
        try:
            with localcontext() as context:
                context.prec = 60
                value, unit, inputs = independent_measure(group, role)
        except (KeyError, TypeError, ValueError):
            continue
        candidates.append(dict(computed=value, unit=unit, statement_id=statement, sha256=sha,
                               inputs=[r["id"] for r in inputs], project_id=inputs[0]["project_id"],
                               pages=sorted({r["page"] for r in inputs if r.get("page")}),
                               basis=chemical_set(role, inputs)))
    if not candidates:
        return dict(result="abstained", reason="no compatible sibling observations")
    if role == "elements_reported":
        widest = max(int(r["computed"].split("/")[0]) for r in candidates)
        candidates = [r for r in candidates if r["computed"] == f"{widest}/15"]
    elif len(candidates) > 1:
        # A unique explicit statement anchor can distinguish a project resource
        # from a different tabulation. Never join those versions together.
        scoped = [c for c in candidates if "mre_scope" in groups[c["statement_id"], c["sha256"]]]
        if len(scoped) == 1:
            return scoped[0]
    if len(candidates) != 1:
        return dict(result="abstained", reason="multiple statement candidates")
    return candidates[0]


def compare_prediction(predicted, role, expected, unit, statement, sha):
    if "result" in predicted:
        return predicted
    observed = predicted["computed"]
    match = expected == observed if role == "elements_reported" else Decimal(expected) == Decimal(observed)
    if not match or predicted["unit"] != unit:
        status = "different value or unit"
    elif statement != predicted["statement_id"] or sha != predicted["sha256"]:
        status = "different statement or document"
    else:
        status = "matched"
    return dict(predicted, result=status, value_correct=match)


def chemical_set(role, inputs):
    if role == "elements_reported":
        return None
    if role in MEMBERS:
        return "+".join(MEMBERS[role])
    return inputs[1]["metadata"].get("native_chemical_label") or inputs[1]["basis"]


def recovered_quantity(proof, role):
    rows = proof["operands"]
    if role in MEMBERS:
        unit = "% of TREO" if proof["method"] == "basket TREO fraction" else "ppm"
        values = [{"species": name, "value": rows[name], "unit": unit} for name in MEMBERS[role]]
        return oxide_sum(role, values, unit)
    if proof["method"] == "subtotal contained tonnes":
        return sum(transform(n, unit, "kt") for n, unit in rows), "kt"
    return sum(row_product(*inputs) for inputs in rows), "kt"


def resolve(groups, role, previous, pages):
    """Choose only a single, locally reproducible anchor before unmasking.

    A sibling from another edition cannot override a scoped source. Reattach a
    previously unscoped result only if its quantity agrees with that source.
    """
    if pages is None or role == "elements_reported":
        return previous
    answered = "computed" in previous
    if answered and "mre_scope" in groups[previous["statement_id"],previous["sha256"]]:
        return previous
    proposals = []
    for (statement,sha), group in groups.items():
        if answered and not ("mre_scope" in group and "magnet_reo" in group):
            continue
        for row, read in recover(group, role, pages):
            try:
                with localcontext() as precision:
                    precision.prec = 60
                    proof = read()
                    value, unit = recovered_quantity(proof, role)
            except (KeyError, IndexError, TypeError, ValueError, FileNotFoundError):
                continue
            if answered and (previous["unit"] != unit or Decimal(previous["computed"]) != value):
                return dict(result="abstained", reason="conflicting anchored estimates")
            proposals.append(dict(computed=decimal_text(value), unit=unit,
                                  statement_id=statement, sha256=sha, pages=[proof["page"]],
                                  basis=proof["basis"] or "+".join(MEMBERS[role]),
                                  inputs=[row["id"]], source_panel=proof, project_id=row["project_id"]))
    if len(proposals) > 1:
        return dict(result="abstained", reason="ambiguous source panels")
    return proposals[0] if proposals else previous


def constituents(chemical):
    return sorted((chemical or "").replace(" ", "").split("+"))


def criteria(attempt, project, statement, page, sha, basis, unit):
    """The original SHA/statement score remains comparable to the frozen run.

    The stronger complete score also requires the correct physical page and
    chemical set. The element count has no numerator chemistry to compare.
    """
    answered = "computed" in attempt
    score = dict(value=attempt.get("value_correct", False), unit=answered and attempt["unit"] == unit,
                 project=answered and attempt["project_id"] == project,
                 estimate=answered and attempt["statement_id"] == statement,
                 evidence=answered and attempt["sha256"] == sha and page in attempt["pages"])
    if basis:
        score["chemistry"] = answered and constituents(attempt["basis"]) == constituents(basis)
    return dict(score, complete=all(score.values()))


def metrics(rows, label):
    scores = [r[label]["criteria"] for r in rows]
    abstained = sum(r[label]["result"]=="abstained" for r in rows)
    metrics_by_field = {field: [sum(s.get(field, False) for s in scores),sum(field in s for s in scores)]
                        for field in sorted({k for s in scores for k in s})}
    answers = len(rows) - abstained
    errors = answers - sum(s["complete"] for s in scores)
    return dict(metrics_by_field, wrong_of_answered=[errors,answers],
                abstained=[abstained,len(rows)], wrong_of_all=[errors,len(rows)])
