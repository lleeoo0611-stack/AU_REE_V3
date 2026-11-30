"""Source-backed resource records and precision reconciliation shared by readers."""

from dataclasses import dataclass
from decimal import Decimal, localcontext

from .documents import DocumentError
from .normalization import exact_unit_exponent
from .observations import CATEGORY, exact_value, half_width

VARIABLES = ("ore_mt", "grade", "contained_treo_kt")
CANONICAL_UNITS = {"ore_mt": "Mt", "grade": "%", "contained_treo_kt": "kt TREO"}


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

    @property
    def effective_date_upper_bound(self) -> str | None:
        return self.estimate_date_evidence.get("date") if self.estimate_date_evidence else None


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
