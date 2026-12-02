"""Black Friday launch prices switch off on 31 Dec 2026, or by one flag."""

from datetime import date

import pytest

from src.services import catalog


def test_official_prices_replaced_the_old_ladder() -> None:
    assert [catalog.PACKAGES[key]["amount"] for key in catalog.PACKAGE_ORDER] == [
        150000, 300000, 500000,
    ]
    assert [catalog.PACKAGES[key]["price"] for key in catalog.PACKAGE_ORDER] == [
        "1500", "3000", "5000",
    ]


def test_launch_price_is_charged_until_the_end_date(monkeypatch) -> None:
    monkeypatch.delenv("LAUNCH_OFFER_ENABLED", raising=False)
    assert catalog.launch_offer_active(date(2026, 12, 31))
    assert catalog.plan_amount("bidaya") == 45000
    assert catalog.plan_amount("numuw") == 90000
    assert catalog.plan_amount("sharikat") == 150000
    assert catalog.plan_amount("numuw", "annual") == 90000 * 10


def test_the_day_after_the_offer_charges_the_official_price(monkeypatch) -> None:
    monkeypatch.delenv("LAUNCH_OFFER_ENABLED", raising=False)
    assert not catalog.launch_offer_active(date(2027, 1, 1))
    assert catalog.payable_monthly_halalas("bidaya", date(2027, 1, 1)) == 150000
    assert catalog.payable_monthly_halalas("numuw", date(2027, 1, 1)) == 300000
    assert catalog.payable_monthly_halalas("sharikat", date(2027, 1, 1)) == 500000


@pytest.mark.parametrize("flag", ["0", "false", "off"])
def test_the_flag_ends_the_offer_before_the_date(monkeypatch, flag: str) -> None:
    monkeypatch.setenv("LAUNCH_OFFER_ENABLED", flag)
    assert not catalog.launch_offer_active(date(2026, 12, 2))
    assert catalog.payable_monthly_halalas("bidaya", date(2026, 12, 2)) == 150000
