"""Precio de venta de dominios a partir del costo de Namecheap (USD).

Comisión por tramos sobre el costo del proveedor:

- costo < 5 USD          -> +35 %
- 5 <= costo <= 10 USD   -> +30 %
- 10 < costo <= 50 USD   -> +25 %
- costo > 50 USD         -> +20 %

Se trabaja con Decimal para evitar errores de redondeo de float y el
precio final se redondea a centavos (ROUND_HALF_UP).
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


@dataclass(frozen=True)
class CommissionTier:
    """Tramo de comisión: aplica cuando costo <= upper_bound (None = sin límite)."""

    upper_bound: Decimal | None
    rate: Decimal
    inclusive: bool = True


# Ordenados de menor a mayor; se usa el primer tramo que coincide.
COMMISSION_TIERS: tuple[CommissionTier, ...] = (
    CommissionTier(upper_bound=Decimal("5"), rate=Decimal("0.35"), inclusive=False),
    CommissionTier(upper_bound=Decimal("10"), rate=Decimal("0.30")),
    CommissionTier(upper_bound=Decimal("50"), rate=Decimal("0.25")),
    CommissionTier(upper_bound=None, rate=Decimal("0.20")),
)


@dataclass(frozen=True)
class DomainPrice:
    cost_usd: Decimal
    commission_rate: Decimal
    commission_usd: Decimal
    sale_price_usd: Decimal


def _to_decimal(value: Decimal | int | str | float) -> Decimal:
    if isinstance(value, float):
        # str() evita arrastrar la representación binaria del float
        value = str(value)
    return Decimal(value)


def commission_rate_for(cost_usd: Decimal | int | str | float) -> Decimal:
    """Devuelve la tasa de comisión (p. ej. Decimal('0.30')) para un costo."""
    cost = _to_decimal(cost_usd)
    if cost < 0:
        raise ValueError("El costo del dominio no puede ser negativo.")
    for tier in COMMISSION_TIERS:
        if tier.upper_bound is None:
            return tier.rate
        if cost < tier.upper_bound or (tier.inclusive and cost == tier.upper_bound):
            return tier.rate
    raise AssertionError("COMMISSION_TIERS debe terminar en un tramo sin límite.")


def usd_to_pen(amount_usd: Decimal, rate: Decimal) -> Decimal:
    """Convierte USD a soles con el tipo de cambio dado, redondeado a céntimos."""
    if rate <= 0:
        raise ValueError("El tipo de cambio debe ser mayor que cero.")
    return (amount_usd * rate).quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_domain_price(cost_usd: Decimal | int | str | float) -> DomainPrice:
    """Calcula el precio de venta en USD aplicando la comisión del tramo."""
    cost = _to_decimal(cost_usd)
    rate = commission_rate_for(cost)
    sale_price = (cost * (Decimal("1") + rate)).quantize(CENT, rounding=ROUND_HALF_UP)
    return DomainPrice(
        cost_usd=cost,
        commission_rate=rate,
        commission_usd=sale_price - cost,
        sale_price_usd=sale_price,
    )
