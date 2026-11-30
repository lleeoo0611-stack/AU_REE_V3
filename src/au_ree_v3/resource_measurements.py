"""Source-backed resource records and precision reconciliation shared by readers."""

from dataclasses import dataclass, replace
from decimal import Decimal, localcontext

from .documents import DocumentError
from .normalization import exact_unit_exponent, reported_interval
from .observations import CATEGORY, digest, exact_value, half_width

VARIABLES = ("ore_mt", "grade", "contained_treo_kt")
CANONICAL_UNITS = {"ore_mt": "Mt", "grade": "%", "contained_treo_kt": "kt TREO"}
PRINTED_PRECISION_POLICY = {
    "version": "resource-printed-precision-v1", "decision": 14,
    "identity": ["source_sha256", "scope", "category", "cutoff", "cutoff_unit", "cutoff_analyte", "effective_date",
                 "variable", "material_basis", "chemical_basis", "denominator_basis"],
    "agreement": "COMMON_INTERSECTION_MOST_PRECISE_PRINTED_READING",
    "disagreement": "DIRECT_TABLE_PRECEDENCE_IF_QUALIFYING_TABLES_AGREE",
    "rounding": "DECIMAL_LAST_PRINTED_POSITION_WITH_REPORTED_SIGNIFICANT_FIGURES",
}
PRINTED_PRECISION_POLICY_SHA256 = digest(PRINTED_PRECISION_POLICY)
PRINTED_PRECISION_EVIDENCE = "printed_precision_reconciliation"
_PRINTED_POSITIONS = {"TABLE", "NARRATIVE", "SUMMARY"}


@dataclass(frozen=True)
class ResourceCell:
    """One measured resource quantity with its original source evidence."""

    variable: str
    token: str
    raw_unit: str
    page: int
    table: str
    row: str
    column: str
    quote: str
    conflict: str | None = None
    chemical_basis: str | None = None
    evidence_issue: str | None = None
    evidence_context: dict | None = None
    material_basis: str | None = None
    denominator_basis: str | None = None
    chemical_correction: dict | None = None
    material_correction: dict | None = None

    @property
    def normalized_unit(self) -> str:
        if self.variable.endswith("_ppm") or (self.variable == "grade" and self.raw_unit in {"ppm", "kg/t"}):
            return "ppm"
        return CANONICAL_UNITS[self.variable]

    @property
    def factor(self) -> str:
        exponent = exact_unit_exponent(self.raw_unit, self.normalized_unit)
        return format(Decimal((0, (1,), exponent)), "f")

    @property
    def value(self) -> str:
        if self.material_correction is not None:
            return self.material_correction["normalized_decimal"]
        if self.chemical_correction is not None:
            return self.chemical_correction["normalized_decimal"]
        value = exact_value(self.token)
        shift = exact_unit_exponent(self.raw_unit, self.normalized_unit)
        parts = value.as_tuple()
        return format(Decimal((parts.sign, parts.digits, parts.exponent + shift)), "f")


@dataclass(frozen=True)
class ResourceStatement:
    """One reported resource statement and its directly witnessed quantities."""

    scope: str
    cutoff: str | None
    effective_date: str | None
    primary: bool
    measurements: tuple[ResourceCell, ...]
    context: tuple[tuple[int, str], ...] = ()
    category: str = CATEGORY
    cutoff_unit: str | None = "%"
    cutoff_analyte: str | None = "TREO"
    reported_chemical_label: str | None = None
    treo_members: tuple[str, ...] = ()
    reporting_standard: str | None = None
    resource_class: str | None = None
    estimate_date_evidence: dict | None = None
    reported_cutoff_evidence: dict | None = None
    chemical_reconciliation: dict | None = None
    research_flags: tuple[str, ...] = ()
    chemistry_evidence: dict | None = None
    reported_base_cutoff_evidence: dict | None = None
    reaffirmed_estimate_evidence: dict | None = None

    @property
    def effective_date_upper_bound(self) -> str | None:
        return self.estimate_date_evidence.get("date") if self.estimate_date_evidence else None


def precision_interval(token, reported_unit, comparison_unit, significant_figures=None):
    """Express a source token's exact decimal interval in a common unit."""
    shift = exact_unit_exponent(reported_unit, comparison_unit)
    return tuple(Decimal((value.as_tuple().sign, value.as_tuple().digits, value.as_tuple().exponent + shift))
                 for value in reported_interval(token, significant_figures=significant_figures))


def preferred_printed_reading(positions):
    """Choose from already bound readings of one quantity, or hold conflicting tables."""
    intervals = [tuple(map(Decimal, row["normalized_rounding_interval"])) for row in positions]
    if len(positions) < 2 or len({(row["physical_page"], row["locator"]) for row in positions}) != len(positions):
        raise ValueError("Printed precision requires distinct original locations")

    def compatible(indices):
        return max(intervals[i][0] for i in indices) <= min(intervals[i][1] for i in indices)

    def most_precise(indices):
        # Exact-unit scaling already accounts for differences such as 4.39 Mt and 4,389 kt.
        return min(indices, key=lambda i: (positions[i]["normalized_precision_exponent"], i))

    indices = tuple(range(len(positions)))
    if compatible(indices):
        flag = "PRINTED_PRECISION_RECONCILED" if len({(row["normalized_decimal"], tuple(interval))
                                                      for row, interval in zip(positions, intervals)}) > 1 else None
        return most_precise(indices), flag
    tables = tuple(i for i in indices if positions[i]["position_kind"] == "TABLE")
    if tables and compatible(tables):
        return most_precise(tables), "TABLE_PRECEDENCE"
    return None, "CONFLICTING_QUALIFYING_PRINTED_READINGS"


def printed_precision_positions(positions, unit):
    """Bind numeric parts of each original location using the same normalization rules."""
    result = []
    for row in positions:
        figures = row.get("reported_significant_figures")
        value, low, high = precision_interval(row["token"], row["raw_unit"], unit, figures)
        exponent = value.as_tuple().exponent
        if figures is not None and value:
            exponent = max(exponent, value.adjusted() - figures + 1)
        result.append({**row, "normalized_decimal": format(value, "f"),
                       "normalized_rounding_interval": [format(bound, "f") for bound in (low, high)],
                       "normalized_precision_exponent": exponent})
    return result


def reconcile_printed_resource_cells(cells, positions, identity):
    """Preserve every original location and keep independent scientific holds intact."""
    if (len(cells) != len(positions) or len(cells) < 2 or not identity["scope"] or not identity["category"]
            or not identity["material_basis"] or not identity["chemical_basis"]
            or any(not _matched_printed_reading(cell, row, identity) for cell, row in zip(cells, positions))):
        raise ValueError("Printed precision requires one source and scientific identity")
    unit = "ppm" if cells[0].variable.endswith("_ppm") else CANONICAL_UNITS[cells[0].variable]
    rows = printed_precision_positions(positions, unit)
    selected, flag = preferred_printed_reading(rows)
    proof = {"policy_sha256": PRINTED_PRECISION_POLICY_SHA256, "identity": identity,
             "comparison_unit": unit, "selected_reading": selected, "flag": flag, "positions": rows}
    prior_conflict = next((cell.conflict for cell in cells if cell.conflict), None)
    prior_issue = next((cell.evidence_issue for cell in cells if cell.evidence_issue), None)

    def attach(cell, *, conflict=None):
        return replace(cell, evidence_context={**(cell.evidence_context or {}), PRINTED_PRECISION_EVIDENCE: proof},
                       conflict=cell.conflict or prior_conflict or conflict, evidence_issue=cell.evidence_issue or prior_issue)

    if selected is None:
        return tuple(attach(cell, conflict=flag) for cell in cells)
    return (attach(cells[selected]),)


def _matched_printed_reading(cell, row, identity):
    original = (cell.token, cell.raw_unit, cell.page, cell.table, cell.row, cell.column)
    return (
        cell.variable == identity["variable"] and not cell.chemical_correction
        and cell.chemical_basis in (None, identity["chemical_basis"])
        and cell.material_basis in (None, identity["material_basis"])
        and cell.denominator_basis in (None, identity["denominator_basis"])
        and row["source_sha256"] == identity["source_sha256"] and row["position_kind"] in _PRINTED_POSITIONS
        and tuple(row[key] for key in ("token", "raw_unit", "physical_page", "table", "row", "column")) == original
    )


def check_resource_estimate(cells: tuple[ResourceCell, ...], *, native_precision: bool = False) -> None:
    """Check that ore, grade and contained mass agree at their reported precision."""
    ore, grade, contained = [Decimal(cell.value) for cell in cells]
    with localcontext() as context:
        context.prec = sum(len(value.as_tuple().digits) for value in (ore, grade, contained)) + 15
        ppm = cells[1].normalized_unit == "ppm"
        factor = Decimal("0.001") if ppm else Decimal(10)
        if native_precision:
            intervals = [
                tuple(Decimal(bound) * Decimal(cell.factor)
                      for bound in cell.evidence_context["native_table_binding"]["raw_rounding_interval"])
                for cell in cells
            ]
        else:
            intervals = [(amount - half_width(amount), amount + half_width(amount)) for amount in (ore, grade, contained)]
        (ore_low, ore_high), (grade_low, grade_high), (contained_low, contained_high) = intervals
        lower = ore_low * grade_low * factor
        upper = ore_high * grade_high * factor
        compatible = lower <= contained_high and contained_low <= upper
    if ore <= 0 or not 0 < grade <= (1_000_000 if ppm else 100) or not compatible:
        raise DocumentError("SCIENTIFIC_CONFLICT", "TONNAGE_GRADE_CONTAINED_MISMATCH")
