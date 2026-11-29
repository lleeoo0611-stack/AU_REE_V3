"""Printed precision and scalar arithmetic for evidence-bound derivations."""

from decimal import Decimal, localcontext

from .normalization import exact_unit_exponent, reported_interval


def decimal_text(value: Decimal) -> str:
    """Serialize a Decimal in fixed notation without trailing fractional zeros."""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def converted_reported_interval(
    token: str, unit: str, target: str, significant: int | None,
) -> tuple[Decimal, Decimal, Decimal]:
    """Reproduce a printed point and interval in another equivalent unit."""
    values = reported_interval(token, significant_figures=significant)
    move = exact_unit_exponent(unit, target)
    with localcontext() as arithmetic:
        arithmetic.prec = max(len(value.as_tuple().digits) for value in values)
        return tuple(value.scaleb(move) for value in values)


def contained_mass(ore, grade, factor) -> tuple[str, tuple[str, str]]:
    """Multiply ore and grade points and their bounds using the formula's factor."""
    factor = Decimal(factor)
    with localcontext() as arithmetic:
        arithmetic.prec = max(len(x.as_tuple().digits) for x in ore) + max(len(x.as_tuple().digits) for x in grade) + 2
        value, low, high = (decimal_text(a * b * factor) for a, b in zip(ore, grade))
    return value, (low, high)
