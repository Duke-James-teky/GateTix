
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TypeAlias


MoneyInput: TypeAlias = str | int | Decimal


@dataclass(frozen=True)
class Currency:
    code: str
    name: str
    symbol: str
    minor_unit_exponent: int


SUPPORTED_CURRENCIES: dict[str, Currency] = {
    "NGN": Currency("NGN", "Nigerian Naira", "₦", 2),
    "USD": Currency("USD", "US Dollar", "$", 2),
    "GBP": Currency("GBP", "British Pound", "£", 2),
    "EUR": Currency("EUR", "Euro", "€", 2),
    "GHS": Currency("GHS", "Ghanaian Cedi", "GH₵", 2),
    "KES": Currency("KES", "Kenyan Shilling", "KSh", 2),
    "ZAR": Currency("ZAR", "South African Rand", "R", 2),
    "JPY": Currency("JPY", "Japanese Yen", "¥", 0),
    "KWD": Currency("KWD", "Kuwaiti Dinar", "KD", 3),
}


class CurrencyError(ValueError):
    """Raised when a currency or monetary amount is invalid."""


def get_currency(currency_code: str) -> Currency:
    """Return currency metadata for a supported ISO currency code."""
    code = currency_code.strip().upper()

    currency = SUPPORTED_CURRENCIES.get(code)
    if currency is None:
        raise CurrencyError(f"Unsupported currency: {currency_code}")

    return currency


def to_minor_units(amount: MoneyInput, currency_code: str) -> int:
    """
    Convert a major-unit amount into integer minor units.

    Examples:
        NGN 5000.00 -> 500000
        USD 25.50   -> 2550
        JPY 1000    -> 1000
        KWD 1.250   -> 1250
    """
    currency = get_currency(currency_code)

    if isinstance(amount, bool) or isinstance(amount, float):
        raise CurrencyError("Provide monetary amounts as strings, integers or Decimal.")

    try:
        value = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        raise CurrencyError("Invalid monetary amount.") from None

    if not value.is_finite():
        raise CurrencyError("Monetary amount must be finite.")

    if value < 0:
        raise CurrencyError("Monetary amount cannot be negative.")

    multiplier = Decimal(10) ** currency.minor_unit_exponent
    minor_value = value * multiplier

    if minor_value != minor_value.to_integral_value():
        raise CurrencyError(
            f"{currency.code} supports at most "
            f"{currency.minor_unit_exponent} decimal places."
        )

    return int(minor_value)


def from_minor_units(amount_minor: int, currency_code: str) -> Decimal:
    """Convert integer minor units into a Decimal major-unit amount."""
    currency = get_currency(currency_code)

    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        raise CurrencyError("Minor-unit amount must be an integer.")

    if amount_minor < 0:
        raise CurrencyError("Minor-unit amount cannot be negative.")

    divisor = Decimal(10) ** currency.minor_unit_exponent
    return Decimal(amount_minor) / divisor


def format_money(amount_minor: int, currency_code: str) -> str:
    """Format an integer minor-unit amount for display."""
    currency = get_currency(currency_code)
    amount = from_minor_units(amount_minor, currency.code)

    formatted_amount = f"{amount:,.{currency.minor_unit_exponent}f}"

    return f"{currency.symbol}{formatted_amount}"
