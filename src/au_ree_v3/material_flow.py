"""Evidence-bound interval arithmetic on persistent observations.

An experimental transformation is never a new approval. All operands belong to
one statement/context and the caller owns the enclosing Store transaction.
"""
from dataclasses import dataclass
from decimal import Decimal, localcontext
import json
import re

from .derivation_math import decimal_text
from .normalization import (
    ATOMIC_WEIGHTS_VERSION, UNIT_POLICY, KNOWN_OXIDE_SPECIES, MAGNET_OXIDES as MAGNET,
    exact_unit_exponent, reported_interval, stoichiometric_interval,
)

SCHEMA = (
    """CREATE TABLE formula_version(
        formula_id TEXT NOT NULL, version TEXT NOT NULL, expression TEXT NOT NULL,
        output_quantity TEXT NOT NULL, output_unit TEXT NOT NULL, requirements TEXT NOT NULL,
        PRIMARY KEY(formula_id, version))""",
    """CREATE TABLE flow_result(
        fact_id TEXT PRIMARY KEY NOT NULL REFERENCES fact, formula_id TEXT NOT NULL, version TEXT NOT NULL,
        low TEXT NOT NULL, high TEXT NOT NULL, assumptions TEXT NOT NULL,
        FOREIGN KEY(formula_id, version) REFERENCES formula_version)""",
    """CREATE TABLE flow_input(
        fact_id TEXT NOT NULL REFERENCES flow_result, ordinal INTEGER NOT NULL CHECK(ordinal>=0),
        role TEXT NOT NULL, input_id TEXT NOT NULL REFERENCES fact, PRIMARY KEY(fact_id, ordinal),
        UNIQUE(fact_id, input_id), CHECK(fact_id<>input_id))""",
    "CREATE INDEX input_dependents ON flow_input(input_id)",
    """CREATE TABLE flow_check(
        project_id TEXT NOT NULL REFERENCES graph_node, statement_id TEXT NOT NULL REFERENCES graph_node,
        anchor_id TEXT NOT NULL REFERENCES evidence_anchor, formula_id TEXT NOT NULL,
        available TEXT NOT NULL, missing TEXT NOT NULL, outputs TEXT NOT NULL, conflicts TEXT NOT NULL,
        PRIMARY KEY(project_id, statement_id, anchor_id, formula_id))""",
)

CARRIERS = {"monazite", "xenotime", "monazite+xenotime"}
OXIDES = {"Nd": "Nd2O3", "Pr": "Pr6O11", "Dy": "Dy2O3", "Tb": "Tb4O7"}
# Role ordering defines input identity, never inference by magnitude.
CATALOGUE = {
    "hm_mass": ("ore_mass hm_grade", "Mt × mass fraction of HM", "hm_mass", "Mt"),
    "carrier_mass": ("ore_mass hm_grade mineral_fraction", "ore mass [kt] × HM/ore × mineral/HM", "carrier_mass", "kt"),
    "mineral_treo": ("ore_mass hm_grade mineral_fraction mineral_treo_grade",
                     "ore mass [kt] × HM/ore × mineral/HM × TREO/mineral", "contained_treo", "kt"),
    "contained_treo": ("ore_mass treo_grade", "ore mass [kt] × TREO/ore", "contained_treo", "kt"),
    "oxide_mass": ("ore_mass oxide_grade", "ore mass [kt] × named oxide/ore", "oxide_mass", "kt"),
    "ndpr": ("Nd2O3 Pr6O11", "Nd2O3 + Pr6O11", "ndpr", "kt"),
    "dytb": ("Dy2O3 Tb4O7", "Dy2O3 + Tb4O7", "dytb", "kt"),
    "magnet_reo": (" ".join(MAGNET), "Nd2O3 + Pr6O11 + Dy2O3 + Tb4O7", "magnet_reo", "kt"),
    "magnet_share": ("magnet_reo contained_treo", "magnet REO / TREO × 100", "magnet_share", "%"),
    "reo_per_tonne": ("treo_grade", "TREO kg / tonne of ore", "reo_per_tonne", "kg/t"),
    "recoverable_reo": ("contained_treo recovery", "TREO × measured recovery", "recoverable_reo", "kt"),
    "balance": ("feed product_mass tailings", "dry feed − dry product − dry tailings", "balance_residual", "kt"),
    "annual_supply": ("annual_feed treo_grade recovery", "dry ore/yr × TREO/ore × recovery", "annual_supply", "kt/yr"),
}
PAIRS = {f"{a}_to_{b}": (a, b) for e, o in OXIDES.items() for a, b in ((e, o), (o, e))}
for _name, (_source, _target) in PAIRS.items():
    CATALOGUE[_name] = (_source, f"{_source} mass × molar factor ({ATOMIC_WEIGHTS_VERSION})",
                        f"{_target}_equivalent", "kt")


GROUPS = {"ndpr": MAGNET[:2], "dytb": MAGNET[2:], "magnet": MAGNET}
for _prefix in GROUPS:
    _output = "magnet_reo" if _prefix == "magnet" else _prefix
    CATALOGUE[_prefix + "_from_grade"] = ("ore_mass " + _prefix + "_grade",
        "ore mass [kt] × named oxide group fraction in ore", _output, "kt")
    CATALOGUE[_prefix + "_from_share"] = ("contained_treo " + _prefix + "_share",
        "TREO mass [kt] × named oxide group share of TREO", _output, "kt")
CATALOGUE["oxide_from_share"] = ("contained_treo oxide_share", "TREO mass [kt] × oxide/TREO", "oxide_mass", "kt")


def definition(formula, version):
    if version != "1" or formula not in CATALOGUE:
        raise ValueError("unknown formula or revision")
    roles, expression, output, unit = CATALOGUE[formula]
    return dict(formula_id=formula, version=version, expression=expression, output_quantity=output,
                output_unit=unit, requirements=roles.split())


def register_formulas(db):
    from .research_graph import insert
    for formula in sorted(CATALOGUE):
        insert(db, "formula_version", **definition(formula, "1"))


@dataclass(frozen=True)
class Amount:
    point: Decimal
    low: Decimal
    high: Decimal

    def scaled(self, multiplier):
        return Amount(*(v * multiplier for v in (self.point, self.low, self.high)))

    def __mul__(self, other):
        return Amount(self.point * other.point, self.low * other.low, self.high * other.high)

    def __add__(self, other):
        return Amount(self.point + other.point, self.low + other.low, self.high + other.high)

    def __sub__(self, other):
        return Amount(self.point - other.point, self.low - other.high, self.high - other.low)

    def serial(self):
        return [decimal_text(v) for v in (self.point, self.low, self.high)]


def lookup(db, fid, *, resolve=False):
    cursor = db.execute("""SELECT f.*,a.sha256,a.quote,a.locator,a.page,a.metadata AS evidence,r.low,r.high FROM fact f
                        LEFT JOIN evidence_anchor a ON a.id=f.anchor_id
                        LEFT JOIN flow_result r ON r.fact_id=f.id WHERE f.id=?""", (fid,))
    item = cursor.fetchone()
    if not item:
        raise ValueError("unknown input observation")
    row = dict(zip((c[0] for c in cursor.description), item))
    # A reported "magnet_reo" may be ppm, a mass or a ratio. It cannot
    # satisfy a mass input until the unit and denominator have been resolved.
    semantics = db.execute("""SELECT kind, low, high, factor, complete, approximate
                              FROM fact_semantic WHERE fact_id=?""", (fid,)).fetchone()
    if semantics:
        kind, low, high, factor, complete, approx = semantics
        row["kind"] = kind
        row["resolved"] = complete
        row["approximate"] = approx
        if row["status"] != "experimental" and factor and low and high and row["precision"]:
            # The archive may store native tonnes' precision alongside Mt.
            # Propagate endpoints on the original input scale without rounding.
            with localcontext() as ctx:
                ctx.prec = 70
                row["precision"] = json.dumps([str(Decimal(x)/Decimal(factor)) for x in (low, high)])
        if resolve and kind in ("ndpr_grade", "magnet_grade", "dytb_grade", "oxide_grade") and row["status"] == "candidate":
            _bind_row(db, row)
    return row


def _bind_row(db, row):
    """Bridge named and internal scopes only through a verified raw selection."""
    sql = """SELECT g.object_id, a.metadata FROM fact f
      JOIN graph_edge g ON g.subject_id=f.id AND g.status='verified' AND g.relation='DERIVED_FROM'
      JOIN evidence_anchor a ON f.anchor_id=a.id
      WHERE f.status='formal' AND f.origin='FORMAL_SELECTION' AND f.project_id=:project_id
        AND f.statement_id=:statement_id AND f.scope=:scope AND f.category=:category AND f.material=:material
        AND a.sha256=:sha256 AND a.page=:page AND f.quantity IN ('ore_mt','mi_ore_mt','inf_ore_mt')"""
    bindings = db.execute(sql, row).fetchall()
    if len(bindings) != 1:
        return
    ref, spec = bindings[0]
    source = lookup(db, ref)
    if source["status"] != "verified" or not matches("ore_mass", source):
        return
    if any(row[k] != source[k] for k in ("sha256", "page", "project_id", "statement_id", "category", "material")):
        return
    if not row["quote"] or row["quote"].split() != source["quote"].split():
        return
    if row_identity(row, {}) != row_identity(source, {}):
        return
    if row["effective_date"] and row["effective_date"] != source["effective_date"]:
        return
    if row["cutoff"] and row["cutoff"] != source["cutoff"]:
        prior = json.loads(spec)
        if not row["cutoff"].startswith("{"):
            return
        actual = json.loads(row["cutoff"])
        if (not prior.get("cutoff_grade") or not actual.get("amount")
                or actual.get("unit") != prior.get("cutoff_unit")
                or actual.get("analyte") != prior.get("cutoff_analyte")
                or actual.get("operator")
                or reported_interval(actual["amount"])[0] != reported_interval(prior["cutoff_grade"])[0]):
            return
    row["scope_binding"] = ref
    for k in ("scope", "effective_date", "cutoff"):
        row[k] = source[k]


def matches(role, row):
    q = row["quantity"]
    classified = row.get("kind")
    if classified and (q.startswith("el_") or q in ("ndpr", "magnet_reo", "hree_dytb", "mreo_ppm")):
        q = classified
    species = row["species"]
    if role in {*MAGNET, *OXIDES}:
        form = "oxide_mass" if role in MAGNET else "element_mass"
        return species == role and q in (role, form, f"{role}_equivalent")
    if role.split("_")[0] in GROUPS:
        prefix = role.split("_")[0]
        group = (species or row["basis"] or "").replace(" ", "")
        exact = set(group.split("+")) == set(GROUPS[prefix])
        return role == q and (exact or (prefix == "magnet" and group == "PrNdDyTb_REO"))
    if role == "oxide_share":
        return q == role and species in KNOWN_OXIDE_SPECIES
    if role == "ore_mass":
        return q in ("ore_mass", "ore_mt", "ore_tonnage", "inf_ore_mt", "mi_ore_mt")
    if role == "oxide_grade":
        return species in KNOWN_OXIDE_SPECIES and q in ("oxide_grade", species.lower()+"_ppm")
    if role == "treo_grade":
        return q in ("treo_grade", "grade", "treo_grade_pct", "mi_treo_grade", "inf_treo_grade") and (species or row["basis"]) == "TREO"
    if role == "contained_treo":
        return q in ("contained_treo", "contained_treo_kt", "mi_treo_kt", "inf_treo_kt") and (species or row["basis"]) == "TREO"
    if role == "recovery":
        return q in ("recovery", "process_recovery_pct")
    return q == role


def missing_inputs(db, formula, ids=(), *, version="1"):
    """Validate supplied role membership and return the remaining physical quantities."""
    roles = definition(formula, version)["requirements"]
    for fid in ids:
        row = lookup(db, fid)
        role = next((x for x in roles if matches(x, row)), None)
        if role is None:
            raise ValueError("unexpected or duplicate physical quantity")
        roles.remove(role)
    return roles


def _witnessed(row, witness, meta):
    """Accept only exact, witnessed Decimal conversions, not magnitude guesses."""
    number = re.escape(row["value"].replace(",", ""))
    conversion = meta.get("unit_conversion") or {}
    if conversion.get("method") == UNIT_POLICY:
        exponent = exact_unit_exponent(conversion["from"], row["unit"])
        if conversion.get("to") != row["unit"] or conversion.get("power_of_ten") != exponent:
            return False
        native = reported_interval(row["value"])[0].scaleb(-exponent)
        return any(reported_interval(x)[0] == native for x in re.findall(r"(?<![.\d])\d+(?:\.\d+)?(?![.\d])", witness))
    if re.search(r"(?<![.\d])" + number + r"(?![.\d])", witness):
        return True
    check = meta.get("value_check") or {}
    if check.get("status") == "PASS" and matches("ore_mass", row):
        for raw in check.get("operands", []):
            if raw.get("raw_unit") in ("t", "kt", "Mt"):
                x = raw["raw_value"].replace(",", "")
                exponent = exact_unit_exponent(raw["raw_unit"], row["unit"])
                if (re.search(r"(?<![.\d])" + re.escape(x) + r"(?![.\d])", witness)
                        and reported_interval(x)[0].scaleb(exponent) == reported_interval(row["value"])[0]):
                    return True
    return False


def evidence_ok(row):
    layers = [json.loads(row[k] or "{}") for k in ("metadata", "evidence")]
    for details in layers:
        if row["status"] in ("model", "conflict") or details.get("derivation_eligible") is False:
            raise ValueError("input restricted to review")
    meta = layers[0] | layers[1]
    if row["status"] == "experimental":
        if row["low"] is None:
            raise ValueError("experimental input lacks a registered derivation")
    elif not all(row[k] for k in ("sha256", "quote", "locator")):
        raise ValueError("unbound observation")
    elif row["status"] == "candidate":
        witness = row["quote"].replace(",", "")
        if not _witnessed(row, witness, meta):
            raise ValueError("candidate number not witnessed in source")
    return meta


def source_versions(rows, evidence):
    sources = {r["sha256"] for r in rows if r["sha256"]}
    for meta in evidence:
        sources.update(meta.get("upstream_sources", []))
    return sorted(sources)


def row_identity(r, evidence):
    """A physical table row can be quoted as separate cells."""
    if r["status"] == "experimental":
        return evidence.get("native_row")
    line = re.search(r"\bline (\d+)\b", r["locator"] or "")
    if line and r["page"]:
        return [r["sha256"], r["page"], line[1]]
    return [r["sha256"], r["page"], " ".join((r["quote"] or "").split())]


def context(rows, formula):
    for name in ("project_id", "statement_id", "scope", "category"):
        if not rows[0][name] or any(r[name] != rows[0][name] for r in rows):
            raise ValueError("missing or inconsistent " + name)
    if any(len({r[k] for r in rows}) != 1 for k in ("cutoff", "effective_date")):
        raise ValueError("cutoff or effective date mismatch")
    if any(not row["material"] for row in rows):
        raise ValueError("missing material")
    evidence = [evidence_ok(r) for r in rows]
    if not rows[0]["cutoff"] or not rows[0]["effective_date"]:
        if len(source_versions(rows, evidence)) > 1:
            raise ValueError("cross-document calculation requires cutoff and date")
        identities = [row_identity(r, m) for r, m in zip(rows, evidence)]
        same_quote = rows[0]["quote"] and len({(r["page"], r["quote"]) for r in rows}) == 1
        if not same_quote and (not identities[0] or any(x != identities[0] for x in identities)):
            raise ValueError("different rows require explicit cutoff and date")
    if formula.endswith("_from_share"):
        prefix = formula.split("_")[0]
        components = GROUPS.get(prefix, (rows[1]["species"],))
        if not set(components) <= set(evidence[0].get("members", [])):
            raise ValueError("TREO speciation not established")
        if rows[1]["material"] not in ("REPORTED_TREO", "TREO") or rows[1]["unit"] not in ("% of TREO", "%"):
            raise ValueError("share not bound to TREO")
    if formula in ("balance", "recoverable_reo", "annual_supply"):
        for field in ("process_id", "feed_id", "endpoint", "period", "mass_basis"):
            if not evidence[0].get(field) or any(x.get(field) != evidence[0][field] for x in evidence):
                raise ValueError("incompatible or missing process " + field)
        if evidence[0]["mass_basis"] != "dry":
            raise ValueError("process balance requires dry mass")
    if formula in ("ndpr", "dytb", "magnet_reo", "magnet_share"):
        if len({row["material"] for row in rows}) != 1:
            raise ValueError("oxide input materials differ")
        if formula == "magnet_share":
            if not set(MAGNET) <= set(evidence[-1].get("members", [])):
                raise ValueError("TREO does not establish the magnet set")
            if set(evidence[0].get("members", [])) != set(MAGNET):
                raise ValueError("incompatible magnet composition")
    return evidence


def _scale(unit, target):
    if target == "kt/yr":
        unit = {"tpa": "t", "t/yr": "t", "ktpa": "kt", "kt/yr": "kt", "Mt/yr": "Mt",
                "Mtpa": "Mt", "kg/yr": "kg", "tonnes per annum": "t", "tonnes per year": "t"}.get(unit)
        target = "kt"
    return Decimal(10) ** exact_unit_exponent(unit, target)


def amount(row, target):
    factor = _scale(row["unit"], target)
    if row["low"] is not None:
        return Amount(*(Decimal(row[k]) for k in ("value", "low", "high"))).scaled(factor)
    printed = Amount(*reported_interval(row["value"]))
    for field in ("precision", "uncertainty"):
        token = row.get(field) or ""
        if token.startswith("["):
            low, high = map(Decimal, json.loads(token, parse_float=Decimal))
            if not (low.is_finite() and high.is_finite() and 0 <= low <= printed.point <= high):
                raise ValueError("invalid declared interval")
            printed = Amount(printed.point, min(printed.low, low), max(printed.high, high))
    return printed.scaled(factor)


def fraction(row):
    x = amount(row, "%").scaled(Decimal("0.01"))
    if x.point > 1:
        raise ValueError("fraction above unity")
    return Amount(x.point, x.low, min(x.high, Decimal(1)))


def products(formula, inputs):
    first = inputs[0]
    if first["material"] != "WHOLE_ORE":
        raise ValueError("whole ore required")
    mass = amount(first, CATALOGUE[formula][-1])
    if formula in ("contained_treo", "oxide_mass"):
        if inputs[1]["material"] != first["material"]:
            raise ValueError("grade not relative to ore")
        return mass * fraction(inputs[1]), inputs[1]["species"] if formula == "oxide_mass" else "TREO"
    hm = inputs[1]
    if hm["material"] != "WHOLE_ORE" or hm["species"] not in ("HM", "THM"):
        raise ValueError("HM denominator must be whole ore")
    mass *= fraction(hm)
    if formula == "hm_mass":
        return mass, hm["species"]
    mineral = inputs[2]
    if mineral["material"] != "HEAVY_MINERAL" or mineral["species"] not in CARRIERS:
        raise ValueError("carrier must be relative to heavy minerals")
    mass *= fraction(mineral)
    if formula == "carrier_mass":
        return mass, mineral["species"]
    if inputs[3]["material"] != mineral["species"] or inputs[3]["species"] != "TREO":
        raise ValueError("carrier assay missing or on a different basis")
    return mass * fraction(inputs[3]), "TREO"


def evaluate(formula, rows):
    a = rows[0]
    if formula.endswith(("_from_grade", "_from_share")):
        prefix = formula.split("_")[0]
        if formula.endswith("_from_grade") and (a["material"] != "WHOLE_ORE" or rows[1]["material"] != a["material"]):
            raise ValueError("grade not relative to whole ore")
        species = "+".join(GROUPS[prefix]) if prefix in GROUPS else rows[1]["species"]
        component = rows[1]
        if formula.endswith("_from_share"):
            component = dict(component, unit="%")
        return amount(a, "kt") * fraction(component), species
    if formula in PAIRS:
        source, target = PAIRS[formula]
        return amount(a, "kt") * Amount(*stoichiometric_interval(source, target)), target
    if formula in ("ndpr", "dytb", "magnet_reo"):
        return sum((amount(r, "kt") for r in rows[1:]), amount(a, "kt")), "+".join(r["species"] for r in rows)
    if formula == "magnet_share":
        n, d = (amount(r, "kt") for r in rows)
        if d.low <= 0 or n.point > d.point:
            raise ValueError("invalid magnet share")
        return Amount(n.point / d.point, n.low / d.high, min(Decimal(1), n.high / d.low)).scaled(100), a["species"]
    if formula == "reo_per_tonne":
        if a["material"] != "WHOLE_ORE":
            raise ValueError("ore denominator required")
        return amount(a, "kg/t"), "TREO"
    if formula == "balance":
        feed, product, tails = (amount(r, "kt") for r in rows)
        result = feed - product - tails
        if not result.low <= 0 <= result.high:
            raise ValueError("mass balance outside printed uncertainty")
        return result, "dry mass"
    if formula in ("annual_supply", "recoverable_reo"):
        if rows[-1]["species"] != "TREO" or rows[-1]["material"] != a["material"]:
            raise ValueError("recovery and feed target or material mismatch")
        if formula == "recoverable_reo":
            return amount(a, "kt") * fraction(rows[-1]), "TREO"
        if a["material"] != rows[1]["material"] or a["material"] != "WHOLE_ORE":
            raise ValueError("annual feed and ore grade mismatch")
        return amount(a, "kt/yr") * fraction(rows[1]) * fraction(rows[-1]), "TREO"
    return products(formula, rows)


def _denominator_proof(db, row):
    """Inherit only a witnessed chemical definition, never a decision score."""
    proof = db.execute("SELECT definition FROM flow_chemistry WHERE grade_id=?", (row["id"],)).fetchone()
    return json.loads(proof[0]) if proof else {}


def preflight(db, formula, ids, *, version="1"):
    """Validate roles, context, chemistry, units and intervals before any write."""
    spec = definition(formula, version)
    missing = missing_inputs(db, formula, ids, version=version)
    if missing:
        return {"missing": missing, "formula_id": formula}
    rows = [lookup(db, fid, resolve=True) for fid in ids]
    if not all(matches(role, r) for role, r in zip(spec["requirements"], rows, strict=True)):
        raise ValueError("inputs must follow the registered role order")
    if formula == "magnet_share" or formula.endswith("_from_share"):
        denominator = rows[-1] if formula == "magnet_share" else rows[0]
        proof = _denominator_proof(db, denominator)
        if proof:
            meta = json.loads(denominator["metadata"])
            meta.setdefault("members", proof["chemical_species"])
            denominator["metadata"] = json.dumps(meta)
    evidence = context(rows, formula)
    with localcontext() as arithmetic:
        arithmetic.prec = 70
        result, species = evaluate(formula, rows)
    return dict(spec=spec, rows=rows, evidence=evidence, result=result, species=species)


def conversion(role, unit, formula):
    """Expose the actual coefficient applied before arithmetic."""
    if role.endswith(("_grade", "_share")) or role in {"recovery", "mineral_fraction"}:
        if formula == "reo_per_tonne":
            return {"unit": "kg/t", "factor": str(_scale(unit, "kg/t"))}
        source = "%" if role.endswith("_share") and unit == "% of TREO" else unit
        return {"unit": "mass fraction", "factor": str(_scale(source, "%") / 100)}
    target = "kt/yr" if role == "annual_feed" else "kt"
    if formula == "hm_mass":
        target = "Mt"
    return {"unit": target, "factor": str(_scale(unit, target))}


def calculate(db, formula, ids, *, version="1"):
    from .research_graph import fact, insert, key, edge
    ids = tuple(ids)
    check = preflight(db, formula, ids, version=version)
    if "missing" in check:
        return check
    spec, rows, evidence = check["spec"], check["rows"], check["evidence"]
    result, species = check["result"], check["species"]
    value, low, high = result.serial()
    primary = rows[0]
    ident = key("flow", formula, version, ids)
    target = {"hm_mass": "HEAVY_MINERAL", "carrier_mass": species}.get(formula, primary["material"])
    metadata = dict(formula=formula, version=version, input_units=[r["unit"] for r in rows],
                    upstream_sources=source_versions(rows, evidence), target_material=target,
                    materials=[r["material"] for r in rows], uncertainty="printed intervals", members=species.split("+"))
    if formula not in ("hm_mass", "carrier_mass"):
        metadata["unit_policy"] = UNIT_POLICY
        metadata["conversions"] = [conversion(role, r["unit"], formula)
                                   for role, r in zip(spec["requirements"], rows, strict=True)]
        if formula in PAIRS:
            metadata["stoichiometry"] = [str(x) for x in stoichiometric_interval(*PAIRS[formula])]
        metadata["scope_bindings"] = {r["id"]: r["scope_binding"] for r in rows if r.get("scope_binding")}
        metadata["approximate"] = any(r.get("approximate") or m.get("approximate") for r, m in zip(rows, evidence))
        native = [row_identity(r, m) for r, m in zip(rows, evidence)]
        if native[0] and all(x == native[0] for x in native):
            metadata["native_row"] = native[0]
        if formula == "contained_treo":
            proof = _denominator_proof(db, rows[1])
            if proof:
                metadata["definition"] = proof
            metadata["members"] = evidence[1].get("members") or proof.get("chemical_species", [])
    for k in ("process_id", "feed_id", "endpoint", "period", "mass_basis"):
        if evidence[0].get(k):
            metadata[k] = evidence[0][k]
    attributes = {k: primary[k] for k in ("scope", "statement_id", "category", "cutoff", "effective_date")}
    insert(db, "formula_version", **spec)
    out = fact(db, primary["project_id"], spec["output_quantity"], value, id=ident, unit=spec["output_unit"],
               numeric_value=value, uncertainty=f"[{low},{high}]", origin="interval calculation", status="experimental",
               basis=species, species=species, material=primary["material"], metadata=metadata, **attributes)
    insert(db, "flow_result", fact_id=out, formula_id=formula, version=version,
           low=low, high=high, assumptions=metadata)
    insert(db, "fact_validation", fact_id=out, purpose="experimental arithmetic", rule=formula, version=version,
           status="consistent", reason="context and unit checks passed", metadata=metadata)
    for i, (role, r) in enumerate(zip(spec["requirements"], rows, strict=True)):
        insert(db, "flow_input", fact_id=out, ordinal=i, role=role, input_id=r["id"])
        edge(db, out, "DERIVED_FROM", r["id"], rule=formula, version=version, anchor_id=r["anchor_id"])
    return dict(fact_id=out, formula_id=formula, value=value, unit=spec["output_unit"], low=low, high=high,
                status="experimental", species=species)


def verify_flows(db, cas):
    from .mineral_assemblage import verify_assemblages
    register_formulas(db)
    return verify_assemblages(db, cas, calculate, lookup, missing_inputs)


def masked_replay(db, cas=None):
    from .transformation_controls import replay
    return replay(db, cas)
