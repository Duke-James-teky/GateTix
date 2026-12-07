"""Reusable plain-text transactional email templates.

Every function returns ``(subject, body)`` so the caller can queue the message
through :mod:`app.services.email_outbox` without building strings inline.
"""

from datetime import datetime

from app.utils.currency import CurrencyError, format_money


SIGNATURE = "\n\nRegards,\nGateTix Team"


def _money(amount_minor: int, currency: str) -> str:
    try:
        return format_money(amount_minor, currency)
    except CurrencyError:
        return f"{amount_minor} {currency} (minor units)"


def _when(value: datetime | None) -> str:
    if value is None:
        return "soon"
    return value.strftime("%d %B %Y, %H:%M UTC")


def welcome(name: str) -> tuple[str, str]:
    return (
        "Your GateTix email is verified",
        f"Hello {name},\n\n"
        "Your email address is verified and your GateTix account is ready to use.\n\n"
        "You can now browse events, reserve tickets and apply to become an "
        "organiser." + SIGNATURE,
    )


def organiser_decision(name: str, organisation: str, approved: bool) -> tuple[str, str]:
    if approved:
        return (
            "Your GateTix organiser application was approved",
            f"Hello {name},\n\n"
            f"Good news: your application for {organisation} has been approved. "
            "You can now create events and ticket tiers on GateTix.\n\n"
            "Log in to your account to start." + SIGNATURE,
        )

    return (
        "Your GateTix organiser application was reviewed",
        f"Hello {name},\n\n"
        f"Your application for {organisation} was not approved this time. "
        "You can apply again later with more details." + SIGNATURE,
    )


def promoter_decision(name: str, approved: bool) -> tuple[str, str]:
    if approved:
        return (
            "You are now an approved GateTix promoter",
            f"Hello {name},\n\n"
            "Your promoter application was approved. Organisers can now create "
            "referral links for you, and you can track your commissions in the "
            "GateTix Agents dashboard." + SIGNATURE,
        )

    return (
        "Your GateTix promoter application was reviewed",
        f"Hello {name},\n\n"
        "Your promoter application was not approved this time. You can apply "
        "again later." + SIGNATURE,
    )


def reservation_confirmed(
    name: str,
    event_title: str,
    quantity: int,
    amount_minor: int,
    currency: str,
    expires_at: datetime | None,
) -> tuple[str, str]:
    return (
        f"Your tickets for {event_title} are held",
        f"Hello {name},\n\n"
        f"We are holding {quantity} ticket(s) for {event_title}.\n\n"
        f"Total: {_money(amount_minor, currency)}\n"
        f"Complete the payment before {_when(expires_at)}, or the tickets go "
        "back on sale." + SIGNATURE,
    )


def registration_confirmed(
    name: str,
    event_title: str,
    quantity: int,
    codes: list[str],
    tickets_url: str,
) -> tuple[str, str]:
    """Confirm a free registration and deliver the codes shown on its QR passes."""
    ticket_lines = "\n".join(f"  - {code}" for code in codes)
    return (
        f"Your registration for {event_title} is confirmed",
        f"Hello {name},\n\n"
        f"Your free registration for {event_title} is confirmed. "
        f"We have prepared {quantity} digital admission pass(es) for you.\n\n"
        "Your manual admission code(s):\n"
        f"{ticket_lines}\n\n"
        "Each code belongs to one ticket and matches the QR code on that pass. "
        "Each ticket can only be used once.\n\n"
        f"View your digital passes: {tickets_url}" + SIGNATURE,
    )


def payment_confirmed(
    name: str,
    event_title: str,
    quantity: int,
    amount_minor: int,
    currency: str,
    codes: list[str],
) -> tuple[str, str]:
    ticket_lines = "\n".join(f"  - {code}" for code in codes)
    return (
        f"Payment received for {event_title}",
        f"Hello {name},\n\n"
        f"We received your payment of {_money(amount_minor, currency)} for "
        f"{quantity} ticket(s) to {event_title}.\n\n"
        "Your tickets are ready:\n"
        f"{ticket_lines}\n\n"
        "Show each code at the gate. Every code can only be used once." + SIGNATURE,
    )


def payment_unfulfilled(
    name: str,
    event_title: str,
    amount_minor: int,
    currency: str,
) -> tuple[str, str]:
    return (
        f"We could not issue your tickets for {event_title}",
        f"Hello {name},\n\n"
        f"We received a payment of {_money(amount_minor, currency)} but the "
        "reservation had already expired, so no tickets could be issued.\n\n"
        "Our team has been notified and a refund is being arranged. You do not "
        "need to do anything." + SIGNATURE,
    )


def refund_update(
    name: str,
    event_title: str,
    amount_minor: int,
    currency: str,
    status: str,
) -> tuple[str, str]:
    return (
        f"Refund update for {event_title}",
        f"Hello {name},\n\n"
        f"Your refund of {_money(amount_minor, currency)} for {event_title} "
        f"is now: {status}.\n\n"
        "The tickets from that order can no longer be used at the gate." + SIGNATURE,
    )


def event_cancelled(
    name: str,
    event_title: str,
    refunded: bool,
) -> tuple[str, str]:
    tail = (
        "Every paid order has been refunded and unpaid reservations have been "
        "released."
        if refunded
        else "Unpaid reservations have been released. Our team will contact you "
        "about your refund."
    )

    return (
        f"{event_title} has been cancelled",
        f"Hello {name},\n\n"
        f"The organiser cancelled {event_title}.\n\n"
        f"{tail}" + SIGNATURE,
    )


def waitlist_offer(
    name: str,
    event_title: str,
    tier_name: str,
    quantity: int,
    expires_at: datetime | None,
) -> tuple[str, str]:
    return (
        f"Tickets are available for {event_title}",
        f"Hello {name},\n\n"
        f"Good news: {quantity} ticket(s) from the {tier_name} tier for "
        f"{event_title} are available to you.\n\n"
        f"Claim them before {_when(expires_at)}, or they pass to the next "
        "person on the waitlist." + SIGNATURE,
    )


def crew_invitation(
    name: str,
    event_title: str,
    inviter: str,
    role: str,
) -> tuple[str, str]:
    return (
        f"You are invited to join the {event_title} team",
        f"Hello {name},\n\n"
        f"{inviter} invited you to join the crew for {event_title} as "
        f"{role}.\n\n"
        "Open your GateTix invitations to accept or decline." + SIGNATURE,
    )


def event_announcement(
    name: str,
    event_title: str,
    title: str,
    body: str,
    preferences_url: str,
) -> tuple[str, str]:
    """Email an event update to a registered attendee who opted in."""
    return (
        f"{event_title}: {title}",
        f"Hello {name},\\n\\n"
        f"An organiser has shared an update for {event_title}.\\n\\n"
        f"{title}\\n\\n{body}\\n\\n"
        "You are receiving this because you opted in to event update emails "
        "and registered for this event. You can change this preference at any time: "
        f"{preferences_url}" + SIGNATURE,
    )


def community_announcement(
    name: str,
    community_title: str,
    title: str,
    body: str,
) -> tuple[str, str]:
    return (
        f"{community_title}: {title}",
        f"Hello {name},\n\n"
        "There is a new announcement in one of your communities:\n\n"
        f"{title}\n\n"
        f"{body}" + SIGNATURE,
    )


def admin_notice(name: str, message: str) -> tuple[str, str]:
    return (
        "An update about your GateTix account",
        f"Hello {name},\n\n"
        f"{message}" + SIGNATURE,
    )
