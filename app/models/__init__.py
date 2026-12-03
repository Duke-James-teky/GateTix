"""The models GateTix knows about.

Importing this module registers every table with ``Base.metadata`` so Alembic
sees the whole schema.
"""

from app.models.user import User
from app.models.organiser_application import OrganiserApplication
from app.models.event import Event
from app.models.ticket_tier import TicketTier
from app.models.order import Order
from app.models.ticket import Ticket
from app.models.email_verification import EmailVerification
from app.models.user_session import UserSession
from app.models.password_reset import PasswordResetToken
from app.models.payments import (
    PaymentTransaction,
    PaymentWebhookEvent,
    RefundRequest,
)

from app.models.growth import (
    AdminAuditLog,
    CheckinDevice,
    CommissionLedger,
    CommunityAnnouncement,
    CommunityMembership,
    EventAuditLog,
    EventInvitation,
    EventSeries,
    EventTeamMember,
    OfflineScan,
    OrganiserFollow,
    PromoterAttribution,
    PromoterLink,
    PromoterProfile,
    SeriesEvent,
    UserNotification,
    WaitlistEntry,
)

__all__ = [
    "User",
    "OrganiserApplication",
    "Event",
    "TicketTier",
    "Order",
    "Ticket",
    "EmailVerification",
    "UserSession",
    "PasswordResetToken",
    "PaymentTransaction",
    "RefundRequest",
    "PaymentWebhookEvent",
    "EventTeamMember",
    "PromoterProfile",
    "PromoterLink",
    "PromoterAttribution",
    "CommissionLedger",
    "WaitlistEntry",
    "EventSeries",
    "SeriesEvent",
    "OrganiserFollow",
    "CommunityAnnouncement",
    "CommunityMembership",
    "EventInvitation",
    "EventAuditLog",
    "AdminAuditLog",
    "CheckinDevice",
    "OfflineScan",
    "UserNotification",
]
