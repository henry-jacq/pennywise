"""Money helpers. Amounts are whole paise; rupees appear only on input and display."""

from decimal import Context, Decimal, DecimalException, Inexact, InvalidOperation

# Raises instead of rounding when an amount has a fraction of a paisa.
EXACT = Context(traps=[Inexact, InvalidOperation])


def to_paise(rupees: int | str | Decimal) -> int:
    if isinstance(rupees, bool) or not isinstance(rupees, (int, str, Decimal)):
        raise ValueError("amount must be a whole number, text or Decimal, not a float")
    try:
        amount = Decimal(rupees).quantize(Decimal("0.01"), context=EXACT)
    except DecimalException:
        raise ValueError(
            f"invalid amount {str(rupees)!r}: expected rupees with at most 2 decimals"
        ) from None
    return int(amount.scaleb(2))


def to_rupees(paise: int) -> Decimal:
    return Decimal(paise).scaleb(-2)


def format_inr(paise: int) -> str:
    """Format with Indian digit grouping, such as ₹1,23,456.78."""
    rupees, fraction = divmod(abs(paise), 100)
    digits = str(rupees)
    groups = [digits[-3:]]
    rest = digits[:-3]
    while rest:
        groups.insert(0, rest[-2:])
        rest = rest[:-2]
    sign = "-" if paise < 0 else ""
    return f"{sign}₹{','.join(groups)}.{fraction:02d}"


def split_evenly(total_paise: int, parts: int) -> list[int]:
    """Split so the parts add up exactly; earlier parts take the extra paise."""
    if parts < 1:
        raise ValueError("parts must be at least 1")
    share, extra = divmod(total_paise, parts)
    return [share + 1] * extra + [share] * (parts - extra)
