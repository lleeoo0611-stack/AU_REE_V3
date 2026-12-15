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
    ATOMIC_WEIGHTS_VERSION, KNOWN_OXIDE_SPECIES, MAGNET_OXIDES as MAGNET,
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


def lookup(db, fid):
    cursor = db.execute("""SELECT f.*,a.sha256,a.quote,a.locator,a.page,a.metadata AS evidence,r.low,r.high FROM fact f
                        LEFT JOIN evidence_anchor a ON a.id=f.anchor_id
                        LEFT JOIN flow_result r ON r.fact_id=f.id WHERE f.id=?""", (fid,))
    item = cursor.fetchone()
    if not item:
        raise ValueError("unknown input observation")
    return dict(zip((c[0] for c in cursor.description), item))


def matches(role, row):
    q = row["quantity"]
    species = row["species"]
    if role in {*MAGNET, *OXIDES}:
        form = "oxide_mass" if role in MAGNET else "element_mass"
        return species == role and q in (role, form, f"{role}_equivalent")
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
        number = re.escape(row["value"].replace(",", ""))
        if not re.search(r"(?<![.\d])" + number + r"(?![.\d])", witness):
            raise ValueError("candidate number not witnessed in source")
    return meta


def source_versions(rows, evidence):
    sources = {r["sha256"] for r in rows if r["sha256"]}
    for meta in evidence:
        sources.update(meta.get("upstream_sources", []))
    return sorted(sources)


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
        if len({(r["page"], r["quote"]) for r in rows}) > 1:
            raise ValueError("different rows require explicit cutoff and date")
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


def amount(row, target):
    unit = row["unit"]
    if target == "kt/yr":
        unit = {"tpa": "t", "t/yr": "t", "ktpa": "kt", "kt/yr": "kt", "Mt/yr": "Mt"}.get(unit)
        target = "kt"
    factor = Decimal(10) ** exact_unit_exponent(unit, target)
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


def calculate(db, formula, ids, *, version="1"):
    from .research_graph import fact, insert, key, edge
    ids = tuple(ids)
    spec = definition(formula, version)
    missing = missing_inputs(db, formula, ids, version=version)
    if missing:
        return {"missing": missing, "formula_id": formula}
    rows = [lookup(db, fid) for fid in ids]
    if not all(matches(role, r) for role, r in zip(spec["requirements"], rows, strict=True)):
        raise ValueError("inputs must follow the registered role order")
    evidence = context(rows, formula)
    with localcontext() as arithmetic:
        arithmetic.prec = 70
        result, species = evaluate(formula, rows)
    value, low, high = result.serial()
    primary = rows[0]
    ident = key("flow", formula, version, ids)
    target = {"hm_mass": "HEAVY_MINERAL", "carrier_mass": species}.get(formula, primary["material"])
    metadata = dict(formula=formula, version=version, input_units=[r["unit"] for r in rows],
                    upstream_sources=source_versions(rows, evidence), target_material=target,
                    materials=[r["material"] for r in rows], uncertainty="printed intervals", members=species.split("+"))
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


def masked_replay(db):
    from .transformation_controls import replay
    return replay(db)
