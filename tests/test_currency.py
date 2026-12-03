
import pytest
from decimal import Decimal

from app.utils.currency import (
    CurrencyError,
    format_money,
    from_minor_units,
    get_currency,
    to_minor_units,
)


def test_get_supported_currency():
    currency = get_currency("NGN")

    assert currency.code == "NGN"
    assert currency.symbol == "₦"


def test_currency_code_is_case_insensitive():
    assert get_currency("usd").code == "USD"


def test_convert_naira_to_minor_units():
    assert to_minor_units("5000.00", "NGN") == 500000


def test_convert_usd_to_minor_units():
    assert to_minor_units("25.50", "USD") == 2550


def test_zero_decimal_currency():
    assert to_minor_units("1000", "JPY") == 1000


def test_three_decimal_currency():
    assert to_minor_units("1.250", "KWD") == 1250


def test_reject_excess_decimal_places():
    with pytest.raises(CurrencyError):
        to_minor_units("1.251", "NGN")


def test_reject_float_amounts():
    with pytest.raises(CurrencyError):
        to_minor_units(10.50, "NGN")


def test_reject_negative_amounts():
    with pytest.raises(CurrencyError):
        to_minor_units("-10", "NGN")


def test_reject_unsupported_currency():
    with pytest.raises(CurrencyError):
        get_currency("XYZ")


def test_convert_minor_units_to_major_units():
    assert from_minor_units(500000, "NGN") == Decimal("5000")


def test_format_naira():
    assert format_money(500000, "NGN") == "₦5,000.00"


def test_format_usd():
    assert format_money(2550, "USD") == "$25.50"


def test_format_jpy():
    assert format_money(1000, "JPY") == "¥1,000"


def test_format_kwd():
    assert format_money(1250, "KWD") == "KD1.250"
