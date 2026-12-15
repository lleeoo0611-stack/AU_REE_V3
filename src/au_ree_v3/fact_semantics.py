"""Resolve measurement dimensions on typed facts, without changing their admission.

A complete label means that the *reported* observation is interpretable in its
own context. It does not imply currentness, source approval, comparability or
fitness for a formula. Unit conversion never changes the measured material.
"""
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .derivation_math import converted_reported_interval, decimal_text
from .documents import pdf_pages
from .normalization import UNIT_POLICY, KNOWN_OXIDE_SPECIES, MAGNET_OXIDES, exact_unit_exponent, reported_interval
from .research_graph import anchor, edge, fact, insert

RULE = "fact-meaning-v1"
FACT_SCHEMA = (
    """CREATE TABLE fact_semantic (
        fact_id TEXT NOT NULL PRIMARY KEY REFERENCES fact,
        kind TEXT NOT NULL, value TEXT, unit TEXT, complete INTEGER NOT NULL CHECK(complete IN (0,1)),
        reason TEXT NOT NULL, indicator TEXT, species TEXT, numerator TEXT, denominator TEXT,
        material TEXT, moisture TEXT, scenario TEXT, factor TEXT,
        approximate INTEGER NOT NULL CHECK(approximate IN (0,1)), rule TEXT NOT NULL,
        qualifier TEXT, low TEXT, high TEXT, proof TEXT NOT NULL CHECK(json_valid(proof)))""",
    "CREATE INDEX semantics_by_kind ON fact_semantic(kind, species, complete)",
    "CREATE INDEX semantics_by_indicator ON fact_semantic(indicator,complete)",
)
_FAMILIES = {"ndpr": MAGNET_OXIDES[:2], "dytb": MAGNET_OXIDES[2:], "magnet": MAGNET_OXIDES}
_MASS_ROLES = {"ndpr": "ndpr", "dytb": "dytb", "magnet": "magnet_reo", "oxide": "oxide_mass"}
_MASS = {"kg", "t", "kt", "Mt", "Bt", "kt TREO", "‘000 tonnes", "million tonnes"}
_FRACTION = {"%", "ppm", "kg/t"}
_RATE = {"tpa": "t", "t pa": "t", "t/yr": "t", "tonnes per annum": "t", "wet tonnes per annum": "t",
         "tonnes per year": "t", "tonnes/yr": "t", "tonne/yr": "t", "kt/yr": "kt", "ktpa": "kt", "kg/yr": "kg", "Mtpa": "Mt", "Mt/yr": "Mt"}
_TOKEN = re.compile(r"(~|≈|about|approximately|up to|[<>≤≥]=?)?\s*"
                    r"([+]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.\d+)?(?:[Ee][+-]?\d{1,3})?)\s*(.*)")
_ROLES = {
    "ore_mass": ("ore_mt", "mi_ore_mt", "inf_ore_mt", "ore_tonnage", "printed_ore"),
    "treo_grade": ("treo_grade_pct", "mi_treo_grade", "inf_treo_grade", "printed_grade"),
    "contained_treo": ("contained_treo_kt", "mi_treo_kt", "inf_treo_kt"),
    "recovery": ("process_recovery_pct",), "economics": ("capex", "opex", "npv", "irr"),
}
ALIASES = {v: k for k, names in _ROLES.items() for v in names}
_MASS_TARGETS = {"ore_mass": "Mt", "hm_mass": "Mt", "contained_treo": "kt", "recoverable_reo": "kt",
                 "carrier_mass": "kt", "hree8_kt": "kt", "feed": "kt", "product_mass": "kt",
                 "tailings": "kt", "balance_residual": "kt", "element_mass": "kt"}
_FRACTIONS = {"treo_grade", "recovery", "mineral_treo_grade", "hm_grade", "mineral_fraction", "mre_cutoff"}
_LABELS = set(("project_name developer tenements notes deposit_type location issuer_website latest_announcement "
               "product listing state review disclosure_details latest_study planned_start development_stage "
               "mineral_mention process_mention study_mention coordinates mre_date mre_scope mre_status elements_reported mineral mineral_carrier process "
               "process_stage geological_setting").split())
_REO_PRODUCTS = {"MIXED_REO", "RARE EARTHS OXIDES EQUIVALENTS", "RARE_EARTH_OXIDE_PRODUCTS"}
_INDICATORS = {"ore_mass", "treo_grade", "contained_treo", "ndpr", "dytb", "magnet_share", "reo_per_tonne",
               "recoverable_reo", "annual_supply", "development_stage", "infrastructure_distance", "economics"}


@dataclass
class Meaning:
    kind: str
    value: str | None = None
    unit: str | None = None
    complete: int = 1
    reason: str = "reported quantity and context"
    indicator: str | None = None
    species: str | None = None
    numerator: str | None = None
    denominator: str | None = None
    material: str | None = None
    moisture: str | None = None
    scenario: str | None = None
    factor: str | None = None
    approximate: int = 0
    rule: str = RULE
    qualifier: str | None = None
    low: str | None = None
    high: str | None = None

    def missing(self, detail, *, exclude=False):
        self.reason = detail if self.complete else self.reason + " / " + detail
        self.complete = 0
        if exclude:
            self.indicator = None


def _mass_species(q, species, basis):
    label = (species or basis or "").replace(" ", "")
    if label == "PrNdDyTb_REO":
        label = "+".join(MAGNET_OXIDES)
    parts = sorted(label.split("+"))
    for family, oxides in _FAMILIES.items():
        if parts == sorted(oxides):
            return family, "+".join(oxides)
        if parts == sorted([re.match("[a-zA-Z]+", o)[0] for o in oxides]):
            return family + "_element", label
    if label in KNOWN_OXIDE_SPECIES or label == "Ce2O3":
        return "oxide", label
    if q == "hree_dytb" or q in _FAMILIES or q.startswith(("ndpr_", "dytb_", "magnet_")):
        return "unresolved_species", label
    return None, label


def _phase(material, unit, context):
    evidence = " ".join(str(x or "") for x in (unit, material, context.get("mass_basis"),
                                               context.get("moisture"), context.get("material_basis")))
    wet = bool(re.search(r"(?<![a-z])wet(?![a-z])", evidence, re.I))
    dry = bool(re.search(r"(?<![a-z])dry(?![a-z])", evidence, re.I))
    if wet and dry:
        return "conflict"
    return "wet" if wet else "dry" if dry else None


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _attributes(row, field):
    value = row.get(field)
    return _mapping(json.loads(value) if isinstance(value, str) and value else value)


def _bounds(row, token, source, target, sig):
    point, low, high = converted_reported_interval(token, source, target, sig)
    factor = Decimal(1).scaleb(exact_unit_exponent(source, target))
    for name in ("precision", "uncertainty"):
        pair = row.get(name)
        if isinstance(pair, str) and pair.startswith("["):
            multiplier = factor
            prior = _mapping(_attributes(row, "anchor_meta").get("unit_conversion"))
            if name == "precision" and prior and prior.get("method") == UNIT_POLICY:
                power = exact_unit_exponent(prior.get("from"), source)
                if prior.get("to") != source or power != prior.get("power_of_ten"):
                    raise ValueError("precision unit transfer does not match source")
                multiplier = factor.scaleb(power)
            with localcontext() as decimal_context:
                decimal_context.prec = max(70, len(pair))
                a, b = [Decimal(v) * multiplier for v in json.loads(pair, parse_float=Decimal)]
            if not (a.is_finite() and b.is_finite() and 0 <= a <= point <= b):
                raise ValueError("interval excludes reported value")
            if row.get("origin") == "interval calculation":
                low, high = a, b
            else:
                low, high = min(low, a), max(high, b)
    return tuple(map(decimal_text, (point, low, high, factor)))


def _partition(m, family, unit, quantity):
    if quantity.endswith("_share") and unit in _MASS:
        raise ValueError("share requires a denominator")
    if unit in _MASS:
        m.kind = _MASS_ROLES.get(family, family + "_mass")
        return unit, "kt"
    if unit.startswith("% of TREO") or quantity.endswith("_share"):
        if unit not in {"% of TREO", "% of TREO (incl. Y2O3)", "%"}:
            raise ValueError("unsupported share basis")
        m.kind = family + "_share"
        m.denominator = "TREO including Y2O3" if "Y2O3" in unit else "TREO"
        if "VALUATION" in (m.material or ""):
            m.kind = family + "_valuation_share"
        return "%", "%"
    if unit == "%(組成)" or (quantity == "oxide_composition" and unit == "%"):
        m.kind = family + "_composition"
        m.denominator = m.material
        return "%", "%"
    if unit in _FRACTION:
        m.kind = family + "_grade"
        m.denominator = m.material
        return unit, "%"
    raise ValueError("no physical quantity matches the reported unit")


def _rate(m, row, context, unit):
    m.denominator = "year"
    product = context.get("product_basis") or context.get("material_basis") or row.get("material")
    role = context.get("role") or row.get("origin")
    chemical = context.get("chemical_basis") or row.get("species") or row.get("basis")
    parts = (role, context.get("period"), context.get("scenario"), product, chemical)
    if any(v is not None and not isinstance(v, str) for v in parts):
        raise ValueError("ambiguous production context")
    m.scenario = " | ".join(filter(None, parts[:3]))
    m.material = product or chemical
    tag = (product or "").upper()
    if tag == "MREO" and chemical in {"UNKNOWN_CONTEXT", None} and re.search(
            r"mixed rare earth oxide", row.get("quote") or "", re.I):
        chemical = "mixed rare earth oxide"
    if chemical in ("TREO", "REO", "mixed rare earth oxide") or tag in _REO_PRODUCTS:
        m.kind = "annual_supply"
        m.species = chemical if chemical and chemical != "UNKNOWN_CONTEXT" else product
    elif chemical == "NDPR_OXIDE" or tag == "NDPR_OXIDE":
        m.kind, m.species = "annual_ndpr_oxide", "NdPr oxide"
    elif chemical == "NDPR_AS_REPORTED":
        m.kind, m.species = "annual_ndpr_unspecified", "NdPr as reported"
    elif "CONCENTRATE" in tag or chemical == "HMC" or tag.endswith(" CON"):
        m.kind = "annual_concentrate"
    elif tag in {"ROM", "ROM_ORE", "MINED_ORE", "DSO"}:
        m.kind = "annual_ore"
    elif row["quantity"] == "annual_feed":
        m.kind = "annual_feed"
    else:
        m.kind = "annual_product"
    m.numerator = m.species or product or chemical
    if not context.get("period"):
        m.missing("production period or scenario missing")
    if not m.numerator or m.numerator == "UNKNOWN_CONTEXT":
        m.missing("no product basis")
    if m.moisture == "wet" and m.kind == "annual_supply":
        m.kind = "annual_wet_product"
        m.missing("wet product weight does not establish oxide content")
    if unit == "oz/yr":
        m.kind = "annual_product"
        return "oz", "oz"
    return _RATE[unit], "t"


def _measurement(m, row, context, unit):
    q, basis = m.kind, row.get("basis")
    unit = {"g/t": "ppm", "tonne": "t", "tonnes": "t"}.get(unit, unit)
    if unit in _RATE or unit == "oz/yr":
        return _rate(m, row, context, unit)
    if q.startswith("printed:") or q == "reported_quantity":
        label = q.removeprefix("printed:").strip() if q.startswith("printed:") else m.species
        m.species = unicodedata.normalize("NFKC", label) if label else None
        if unit in _MASS:
            m.kind = "reported_mass"
            target = "kt"
        elif unit in _FRACTION:
            m.kind = "reported_fraction"
            target = "%"
            m.denominator = m.material
        else:
            raise ValueError("reported quantity unit not supported")
        if not m.species:
            m.missing("analyte or measured object missing")
        elif m.species in KNOWN_OXIDE_SPECIES:
            m.kind = "oxide_mass" if target == "kt" else "oxide_grade"
        elif m.species in {"MREO", "NdPr", "DyTb", "HREO"}:
            m.missing("publisher element or oxide definition missing")
        return unit, target
    if q == "reported_oxide_count" and unit == "count":
        return "count", "count"
    if q == "reo_per_tonne":
        m.denominator = m.material
        if m.material not in {"WHOLE_ORE", "WHOLE_ORE_DRY", "WHOLE_ORE_REPORTED"} or m.species != "TREO":
            raise ValueError("need a whole-ore denominator and TREO analyte")
        return unit, "kg/t"
    if q in _MASS_TARGETS:
        if q == "ore_mass":
            m.species = None
            m.numerator = "ore"
        return unit, _MASS_TARGETS[q]
    if q in _FRACTIONS:
        m.denominator = m.material
        return unit, "%"
    if q.endswith("_equivalent") and m.species:
        m.kind = "oxide_mass" if m.species in KNOWN_OXIDE_SPECIES else "element_mass"
        return unit, "kt"
    family, species = _mass_species(q, m.species, basis)
    if not family or family == "unresolved_species":
        raise ValueError("quantity or chemical species unbound")
    m.species = species
    return _partition(m, family, unit, q)


def _token(row, m):
    raw = unicodedata.normalize("NFKC", str(row["value"])).strip()
    match = _TOKEN.fullmatch(raw)
    if not match:
        raise ValueError("unparsed number or range")
    m.qualifier, number, tail = match.groups()
    m.approximate = int(m.qualifier in {"approximately", "about", "≈", "~"})
    unit = unicodedata.normalize("NFKC", row.get("unit") or "").strip()
    if m.kind == "mre_cutoff" and tail:
        dimension, _, chemical = tail.partition(" ")
        m.species = chemical or row.get("basis") or None
        return number, dimension
    if tail and unit and tail != unit and not (tail.startswith(unit+" (") and tail.endswith(")") and m.material):
        raise ValueError("reported unit or numerical range is ambiguous")
    return number, unit or tail


def _interpret_quantity(m, row, context, source_meta):
    number, unit = _token(row, m)
    if m.kind == "mre_cutoff" and unit in {"USD/t", "AUD/t"}:
        m.kind, m.unit, m.denominator = "economic_cutoff", unit, "tonne"
        m.value, m.low, m.high = map(decimal_text, reported_interval(number))
        m.factor = "1"
        return
    if m.kind == "mre_cutoff" and unit == "g/t":
        unit = "ppm"
    source, target = _measurement(m, row, context, unit)
    annual = m.kind.startswith("annual_")
    if source in {"oz", "count"}:
        m.value, m.low, m.high = map(decimal_text, reported_interval(number))
        m.factor = "1"
    else:
        sig = source_meta.get("approximation_significant_figures")
        m.value, m.low, m.high, m.factor = _bounds(row, number, source, target, sig)
    m.unit = target + "/yr" if annual else target
    m.numerator = m.numerator or m.species or row.get("basis") or m.kind
    if m.kind in _INDICATORS:
        m.indicator = m.kind
    if m.qualifier and not m.approximate:
        m.missing("one-sided bound, not a point estimate", exclude=True)
        m.low = m.high = None
    if m.unit == "%" and Decimal(m.value) > 100:
        m.missing("mass fraction exceeds unity", exclude=True)
    if annual and row["quantity"] == "annual_flow" and not context.get("period"):
        m.missing("feed versus output and reporting period unresolved", exclude=True)
    if annual or m.kind == "reported_oxide_count":
        return
    if not row.get("statement_id") or not row.get("category") or not row.get("scope"):
        m.missing("statement, classification or scope incomplete")
    if not m.material or "未另註" in m.material or m.material == "原報資源表品位":
        m.missing("material basis not specified")
    if m.kind in {"treo_grade", "contained_treo"}:
        if (m.species or row.get("basis")) != "TREO" or re.search(
                r"TREO\s*[+−-]", row.get("basis") or "", re.I):
            m.missing("TREO species or inclusion basis differs or unknown", exclude=True)
        if m.material and re.search(r"FRACTION|CONCENTRATE|HEAVY_MINERAL", m.material, re.I):
            m.missing("a separate material fraction is not bulk ore", exclude=True)


_PROCESS_UNITS = {
    "process_temperature": {"°C"}, "duration": {"minute", "minutes", "hours", "hour"},
    "specific_energy": {"MJ/t", "kWh/t"}, "pressure": {"kPa", "MPa"}, "distance": {"km"},
}


def _process_measurement(m, row):
    # Preserve native technical units when the reference basis is not proven.
    unit = row.get("unit")
    if m.kind == "reported_currency_amount":
        if not re.fullmatch(r"(?:A\$|US\$|AUD|USD|\$)(?: (?:million|billion|m|bn))?", unit or "", re.I):
            m.missing("unresolved currency or scale")
            return
        m.missing("economic measure, price date and scenario needed")
    elif unit not in _PROCESS_UNITS[m.kind]:
        m.missing("measurement disagrees with technical unit")
        return
    elif m.kind == "distance":
        m.missing("no qualified site and infrastructure endpoints")
    elif not _attributes(row, "metadata").get("process_id"):
        m.missing("process step and conditions unbound")
    if m.kind == "specific_energy":
        m.denominator = m.material
        if not m.material:
            m.missing("energy denominator unbound")
    try:
        m.value, m.low, m.high = map(decimal_text, reported_interval(row["value"]))
        m.unit, m.factor = unit, "1"
    except ValueError:
        m.missing("unreadable reported measurement")


def _aligned_hm(meta):
    box = _mapping(meta.get("cell")).get("bbox")
    if not isinstance(box, list) or len(box) != 4 or not all(isinstance(v, (float, int)) for v in box):
        return False
    x = (box[0] + box[2]) / 2
    headers = meta.get("headers")
    if not isinstance(headers, list):
        return False
    tiers = []
    for header in headers:
        rect = _mapping(header).get("bbox")
        if not isinstance(rect, list) or len(rect) != 4 or not all(isinstance(v, (float, int)) for v in rect):
            return False
        if rect[0] <= x <= rect[2]:
            tiers.append(header.get("text"))
    return tiers == ["(THM)", "(%)"]


def resolve(row):
    """Classify one observation using its own chemistry, context and token only."""
    q = row["quantity"]
    if q == "study_maturity_ord" and row.get("origin") == "store-selection":
        return Meaning("development_stage", indicator="development_stage", reason="dated issuer event")
    role = ALIASES.get(q, q)
    basis = row.get("basis") or ""
    if q == "mre_details":
        role = {"礦石量": "ore_mass", "TREO 品位": "treo_grade",
                "TREO 含量": "contained_treo"}.get(basis.split(" · ")[0], q)
    if q == "grade" and (row.get("species") or basis) == "TREO":
        role = "treo_grade"
    meta = _attributes(row, "metadata")
    context = meta["context"] if isinstance(meta.get("context"), dict) else meta
    source_meta = _attributes(row, "anchor_meta")
    if role == "printed_operand":
        for title in ("source_indicated", "source_inferred"):
            tonnes = _mapping(_mapping(source_meta.get(title)).get("Tonnes"))
            if tonnes.get("text") == row["value"] and tonnes.get("locator") == row.get("locator"):
                role = "ore_mass"
    m = Meaning(role, species=row.get("species"), material=row.get("material"),
                moisture=_phase(row.get("material"), row.get("unit"), context))
    if role in ("treo_grade", "contained_treo", "reo_per_tonne") and not m.species:
        if not basis or basis.startswith("TREO ") and " · " in basis and q == "mre_details":
            m.species = "TREO"
        elif basis.startswith("TREO"):
            m.species = basis
    if role == "mre_cutoff" and row["value"].casefold() == "no cutoff applied":
        m.kind, m.reason = "no_cutoff", "explicit absence of cutoff"
    elif role == "printed_fraction" and _aligned_hm(source_meta):
        m.kind, m.unit, m.denominator, m.species = "hm_grade", "%", "ore", "THM"
        try:
            m.value, m.low, m.high = map(decimal_text, reported_interval(row["value"]))
            m.factor = "1"
        except ValueError:
            m.missing("unreadable mass fraction")
        m.missing("check statement and mineral fraction basis")
    elif role in _LABELS:
        m.reason = "descriptive observation"
        if role == "development_stage":
            m.indicator = role
    elif role in _PROCESS_UNITS or role == "reported_currency_amount":
        _process_measurement(m, row)
    elif role == "unresolved_table_quantity":
        m.missing("need linked column header, unit and physical role")
    elif role in ("economics", "infrastructure_distance"):
        m.missing("requires currency, period and scenario or qualified infrastructure point")
    else:
        try:
            _interpret_quantity(m, row, context, source_meta)
        except (ValueError, InvalidOperation, TypeError) as exc:
            m.missing(str(exc) if isinstance(exc, ValueError) else "invalid unit or decimal", exclude=True)
    if m.moisture == "conflict":
        m.missing("conflicting moisture bases", exclude=True)
    if m.kind in {"magnet_share", "ndpr_share", "dytb_share"} and m.material == "MINERAL_DISTRIBUTION":
        m.missing("mineral distribution cannot establish resource share", exclude=True)
    if row.get("status") in {"conflict", "model"}:
        m.missing("conflict or model restricted to review", exclude=True)
    if row.get("unbound"):
        m.missing("no validated project assignment", exclude=True)
    return m


def _items(db):
    cursor = db.execute("""SELECT f.*,a.metadata AS anchor_meta,a.sha256,a.quote,a.locator,a.page,
            EXISTS(SELECT 1 FROM read_fact r WHERE r.fact_id=f.id AND r.scope_match=0) AS unbound
            FROM fact f LEFT JOIN evidence_anchor a ON a.id=f.anchor_id ORDER BY f.id""")
    names = [c[0] for c in cursor.description]
    for raw in cursor:
        row = dict(zip(names, raw, strict=True))
        yield row, resolve(row)


def _audit_pair(row, item, components):
    if item.kind not in ("ndpr", "dytb", "magnet_reo") or row["origin"] != "DISPLAY_DERIVATION" or not item.complete:
        return {}
    names = item.species.split("+")
    inputs = [components.get((_context(row), n), []) for n in names]
    if any(len(v) != 1 for v in inputs):
        item.missing("component mass missing or ambiguous in this statement", exclude=True)
        return {}
    values = [pair[0] for pair in inputs]
    with localcontext() as ctx:
        ctx.prec = max(70, sum(len(v) for fid, v in values))
        total = sum(Decimal(v) for fid, v in values)
    if total != Decimal(item.value):
        item.missing("component sum differs from reported mass", exclude=True)
    return {"input_ids": [fid for fid, v in values], "component_sum_kt": decimal_text(total)}


def _context(row):
    return tuple(row[n] for n in ("project_id", "statement_id", "scope", "material", "category",
                                  "cutoff", "effective_date", "sha256"))


def _row_material(records):
    """Only borrow an explicit bulk basis from the identical printed resource row."""
    peers = {}
    for row,m in records:
        context = _context(row)
        key = (*context[:3],*context[4:],row["page"],row["quote"])
        if not all(key[:4]) or not all(key[-3:]):
            continue
        if m.complete and m.material=="WHOLE_ORE" and m.kind in (
                "ore_mass","treo_grade","contained_treo","oxide_grade","oxide_mass","ndpr_grade","dytb_grade"):
            peers.setdefault(key,[]).append(row["id"])
    for row,m in records:
        context = _context(row)
        key = (*context[:3],*context[4:],row["page"],row["quote"])
        proof = {}
        if (key in peers and m.reason=="material basis not specified"
                and m.kind in ("ore_mass","treo_grade","oxide_grade","contained_treo")
                and not re.search(r"concentrate|% of|slimes|heavy mineral|\bHM\b",row["quote"],re.I)):
            bound = resolve(dict(row,material="WHOLE_ORE"))
            if bound.complete:
                m = bound
                proof["same_row_material"] = peers[key]
        yield row,m,proof


def refresh(db):
    """Rebuild a lossless one-to-one interpretation of all registered facts."""
    if not db.in_transaction:
        raise RuntimeError("semantic rebuild requires a transaction")
    db.execute("DELETE FROM fact_semantic")
    records = list(_row_material(list(_items(db))))
    components = {}
    for row, m, _ in records:
        if m.kind == "oxide_mass" and m.complete and not m.qualifier:
            components.setdefault((_context(row), m.species), []).append((row["id"], m.value))
    for row, m, proof in records:
        info = proof | _audit_pair(row, m, components)
        insert(db, "fact_semantic", fact_id=row["id"], proof=info, **asdict(m))
    total, complete, normalized = db.execute(
        "SELECT count(*),sum(complete),count(value) FROM fact_semantic").fetchone()
    return dict(total=total, complete=complete or 0, normalized=normalized)


def _material_row(lines, pinned):
    """Recheck physical positions before reading *other* columns on the row."""
    numbers = {}
    for species, binding in pinned.items():
        for part, expected in (("header", species), ("value", binding["literal"]), ("unit", "t")):
            mark = binding[part]
            line = mark["line"]
            if not 0 < line <= len(lines) or not 0 < mark["start_column"] <= mark["end_column"] <= len(lines[line-1]):
                raise ValueError("invalid component line")
            if lines[line-1][mark["start_column"]-1:mark["end_column"]] != expected:
                raise ValueError("component witness changed")
            if numbers.setdefault(part, line) != line:
                raise ValueError("different component rows")
    head, units, total = (numbers[x] for x in ("header", "unit", "value"))
    if not head < units < total or not lines[total-1].lstrip().startswith("Total "):
        raise ValueError("resource total or header missing")
    labels = [s for s in lines[head-1].split() if s in KNOWN_OXIDE_SPECIES]
    columns = list(re.finditer(r"\S+", lines[total-1]))[1:]
    if (not labels or len(set(labels)) != len(labels) or lines[units-1].split() != ["t"] * len(labels)
            or lines[head-1].split()[-len(labels):] != labels):
        raise ValueError("unsupported chemical header or mass basis")
    data = dict(zip(labels, columns, strict=True))
    if any(data[s].group() != pinned[s]["literal"] for s in pinned):
        raise ValueError("reference shifted from registered column")
    for value in columns:
        reported_interval(value.group())
    return numbers, data


def _reopen(cas, row, metadata):
    original = metadata["original_estimate"]
    sha = original["sha256"]
    if not re.fullmatch("[a-f0-9]{64}", sha):
        raise ValueError("invalid edition reference")
    content = (Path(cas) / "objects" / sha).read_bytes()
    if hashlib.sha256(content).hexdigest() != sha:
        raise ValueError("edition mismatch")
    pinned = original["chemical_components"]
    pages = {v[k]["physical_page"] for v in pinned.values() for k in ("value", "header", "unit")}
    if len(pages) != 1 or set(pinned) != set(_FAMILIES["dytb"]) or min(pages) <= 0:
        raise ValueError("no single page and explicit pair")
    page = pages.pop()
    lines = pdf_pages(content, page)[-1].splitlines()
    positions, values = _material_row(lines, pinned)
    combined = sum(Decimal(values[s].group().replace(",", "")) for s in pinned)
    low, high = map(Decimal, metadata["rounded_comparison_interval_t"])
    reported = resolve(row)
    if (not low <= combined <= high or row["unit"] != "t" or reported.kind != "dytb"
            or not reported.approximate or not reported.complete or
            (low, high) != (Decimal(reported.low)*1000, Decimal(reported.high)*1000)):
        raise ValueError("original does not reconcile with restatement")
    title = " ".join(" ".join(lines[max(0, positions["header"]-5):positions["header"]-1]).split())
    ore = original["estimate"]["inf_ore_mt"]
    scope = ore["metadata"]["table_scope"]
    raw_header = re.split(r"\s+by\s+", scope, flags=re.I)[0]
    prefix = re.sub(r"^Table\s+\d+\s*-\s*", "", raw_header, flags=re.I)
    if (prefix not in title or "Inferred Mineral Resource" not in prefix or "Material Content" not in title
            or ore["metadata"]["cutoff"] != metadata["cutoff"] or ore["sha256"] != sha):
        raise ValueError("cannot match classification, material or estimate title")
    cutoff = re.search(r"\(using [^)]+cut-off\)", scope, re.I)
    if not cutoff or cutoff[0] not in title:
        raise ValueError("cutoff definition differs")
    return sha, page, lines, positions, title, values, combined


def _companion(db, cas, row, metadata):
    sha, page, lines, pos, scope, values, pair = _reopen(cas, row, metadata)
    sql = """SELECT DISTINCT f.statement_id FROM observation_evidence f
             WHERE f.project_id=? AND f.sha256=? AND f.scope=? AND f.category=? AND f.cutoff=?
             AND f.statement_id IS NOT NULL"""
    ore = metadata["original_estimate"]["estimate"]["inf_ore_mt"]
    statements = db.execute(sql, (row["project_id"], sha, ore["metadata"]["table_scope"],
                                  row["category"], row["cutoff"])).fetchall()
    if len(statements) != 1 or statements[0][0] != row["statement_id"]:
        raise ValueError("ambiguous referenced estimate")
    related = []
    for species, token in sorted(values.items()):
        where = f"PDF page {page}, line {pos['value']}, columns {token.start()+1}-{token.end()}"
        aid = anchor(db, sha, page, where, lines[pos["value"]-1], metadata=dict(
            rule=RULE, scope=scope, header=lines[pos["header"]-1], units=lines[pos["unit"]-1],
            reference=row["anchor_id"], positions=pos))
        number, low, high = reported_interval(token.group())
        fid = fact(db, row["project_id"], "oxide_mass", token.group(), unit="t", species=species, basis=species,
                   numeric_value=str(number), uncertainty=[str(low), str(high)], anchor_id=aid,
                   statement_id=statements[0][0], scope=scope, category=row["category"], cutoff=row["cutoff"],
                   material="ORIGINAL_RESOURCE_CONTAINED_OXIDES", origin="anchored material content")
        if species in _FAMILIES["dytb"]:
            edge(db, row["id"], "SUPPORTED_BY", fid, anchor_id=aid, rule=RULE,
                 metadata=dict(reported=row["value"], component_total_t=str(pair)))
        related.append(fid)
    return related


def enrich(db, cas):
    """Recover same-row components from pinned cross-document evidence."""
    if not db.in_transaction:
        raise RuntimeError("component recovery requires a transaction")
    found, blocked = [], {}
    cursor = db.execute("""SELECT f.*,a.metadata AS anchor_meta FROM attributed_fact f
        JOIN evidence_anchor a ON a.id=f.anchor_id
        WHERE json_type(a.metadata,'$.original_estimate.chemical_components')='object'
        AND f.status IN ('formal','verified','candidate') ORDER BY f.id""")
    names = [c[0] for c in cursor.description]
    for raw in cursor.fetchall():
        row = dict(zip(names, raw, strict=True))
        db.execute("SAVEPOINT component_row")
        try:
            found += _companion(db, cas, row, json.loads(row["anchor_meta"]))
        except (ValueError, OSError, KeyError, TypeError, IndexError, InvalidOperation) as exc:
            db.execute("ROLLBACK TO component_row")
            blocked[row["id"]] = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        finally:
            db.execute("RELEASE component_row")
    return dict(component_ids=sorted(set(found)), blocked=blocked)
