from decimal import Decimal

import pytest

from app.modules.domains.pricing import calculate_domain_price, commission_rate_for


@pytest.mark.parametrize(
    ("cost", "rate"),
    [
        ("0.99", "0.35"),
        ("4.99", "0.35"),
        ("5", "0.30"),
        ("7.50", "0.30"),
        ("10", "0.30"),
        ("10.01", "0.25"),
        ("50", "0.25"),
        ("50.01", "0.20"),
        ("120", "0.20"),
    ],
)
def test_commission_tiers(cost: str, rate: str) -> None:
    assert commission_rate_for(Decimal(cost)) == Decimal(rate)


@pytest.mark.parametrize(
    ("cost", "sale"),
    [
        ("4.00", "5.40"),    # +35 %
        ("8.88", "11.54"),   # +30 % -> 11.544
        ("13.98", "17.48"),  # +25 % -> 17.475 redondea arriba
        ("100", "120.00"),   # +20 %
    ],
)
def test_sale_price_rounded_to_cents(cost: str, sale: str) -> None:
    price = calculate_domain_price(cost)
    assert price.sale_price_usd == Decimal(sale)
    assert price.commission_usd == price.sale_price_usd - price.cost_usd


def test_accepts_float_without_binary_noise() -> None:
    assert calculate_domain_price(8.88).sale_price_usd == Decimal("11.54")


def test_negative_cost_rejected() -> None:
    with pytest.raises(ValueError):
        calculate_domain_price("-1")
