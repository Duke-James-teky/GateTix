"""Server-side checkout fee calculation.

The event ticket subtotal is kept separate from GateTix and processing fees.
Rates are configuration-driven and snapshotted on the order at reservation
creation so that a later fee-setting change cannot rewrite an existing quote.
"""

from dataclasses import dataclass

from app.core.config import get_settings


@dataclass(frozen=True)
class CheckoutFees:
    service_fee_minor: int
    processing_fee_minor: int
    buyer_total_minor: int


def _percentage_fee(amount_minor: int, basis_points: int) -> int:
    if amount_minor <= 0 or basis_points <= 0:
        return 0
    # Round up to the next minor unit so a configured fee is not undercharged.
    return (amount_minor * basis_points + 9_999) // 10_000


def calculate_checkout_fees(subtotal_minor: int) -> CheckoutFees:
    """Calculate the buyer total using configured fee rates.

    Free registrations never incur service or processing fees. A percentage
    processing estimate is based on the subtotal plus the GateTix service fee.
    """
    if subtotal_minor < 0:
        raise ValueError("The ticket subtotal cannot be negative")
    if subtotal_minor == 0:
        return CheckoutFees(0, 0, 0)

    settings = get_settings()
    service_fee = _percentage_fee(
        subtotal_minor, settings.gatetix_service_fee_bps
    )
    processing_base = subtotal_minor + service_fee
    processing_fee = (
        _percentage_fee(
            processing_base, settings.payment_processing_fee_bps
        )
        + settings.payment_processing_fee_fixed_minor
    )

    return CheckoutFees(
        service_fee_minor=service_fee,
        processing_fee_minor=processing_fee,
        buyer_total_minor=subtotal_minor + service_fee + processing_fee,
    )
