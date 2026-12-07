"""Create safe, repeatable local GateTix demo data.

This is intentionally NOT a production provisioning script. It only creates
verified attendee demo users in a development/test database. Organiser access
still goes through the normal admin approval flow.

PowerShell (from the backend project root):
    $env:ENVIRONMENT = "development"
    $env:GATETIX_ALLOW_DEMO_SEED = "yes"
    python -m scripts.seed_demo

The first run creates the demo accounts and a pending organiser application.
Approve the organiser application in the admin dashboard, then run the script
again to create a draft event, ticket tiers and a community invitation.
"""
from datetime import datetime, timedelta, timezone
import os
import secrets
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.database.session import SessionLocal
from app.models.enums import ApplicationStatus, EventStatus, UserRole
from app.models.event import Event
from app.models.growth import CommunityMembership, EventSeries
from app.models.organiser_application import OrganiserApplication
from app.models.ticket_tier import TicketTier
from app.models.user import User
from app.schemas.community import CommunityCreate, CommunityMemberInvite
from app.services import community_service

EVENT_TITLE = "GateTix Demo Workshop"
COMMUNITY_TITLE = "GateTix Demo Community"


def require_local_demo_confirmation() -> None:
    settings = get_settings()
    if settings.environment.lower() not in {"development", "test"}:
        raise SystemExit(
            "Refusing to seed demo data: ENVIRONMENT must be development or test."
        )
    if os.getenv("GATETIX_ALLOW_DEMO_SEED", "").strip().lower() != "yes":
        raise SystemExit(
            "Refusing to seed demo data. Set GATETIX_ALLOW_DEMO_SEED=yes "
            "for a local development database."
        )

    database_url = urlparse(settings.database_url)
    database_host = (database_url.hostname or "").lower()
    local_hosts = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
    is_local_sqlite = database_url.scheme.startswith("sqlite") and not database_url.netloc
    if not is_local_sqlite and database_host not in local_hosts:
        raise SystemExit(
            "Refusing to seed demo data: the configured database is not a local "
            "development database. Use localhost/127.0.0.1 or a local SQLite file."
        )

    print(f"Target local database: {database_host or database_url.path}")
    if input("Type SEED LOCAL DEMO DATA to continue: ").strip() != "SEED LOCAL DEMO DATA":
        raise SystemExit("Demo seed cancelled.")


def demo_email(environment_name: str, default: str) -> str:
    value = os.getenv(environment_name, default).strip().lower()
    if "@" not in value or "." not in value.rsplit("@", 1)[-1]:
        raise SystemExit(f"{environment_name} must contain a valid email address.")
    return value


def get_or_create_demo_user(
    db: Session,
    *,
    name: str,
    email: str,
) -> User:
    user = db.scalar(select(User).where(User.email == email))
    if user is not None:
        print(f"exists   {email} · role: {user.role.value}")
        return user

    password = secrets.token_urlsafe(18)
    user = User(
        name=name,
        email=email,
        hashed_password=hash_password(password),
        role=UserRole.ATTENDEE,
        is_active=True,
        # This shortcut is allowed only because the script refuses production.
        is_email_verified=True,
    )
    db.add(user)
    db.flush()
    print(f"created  {email}")
    print(f"         one-time local demo password: {password}")
    return user


def ensure_organiser_application(db: Session, user: User) -> None:
    if user.role == UserRole.ORGANISER:
        print("organiser account is approved")
        return
    if user.role != UserRole.ATTENDEE:
        print(f"organiser demo skipped; current role is {user.role.value}")
        return

    latest = db.scalar(
        select(OrganiserApplication)
        .where(OrganiserApplication.user_id == user.id)
        .order_by(OrganiserApplication.id.desc())
    )
    if latest is not None:
        print(f"organiser application exists: {latest.status.value}")
        return

    db.add(
        OrganiserApplication(
            user_id=user.id,
            organisation_name="GateTix Demo Events",
            status=ApplicationStatus.PENDING,
        )
    )
    db.flush()
    print("created  pending organiser application")


def seed_demo_event(db: Session, organiser: User) -> Event:
    event = db.scalar(
        select(Event).where(
            Event.organiser_id == organiser.id,
            Event.title == EVENT_TITLE,
        )
    )
    if event is None:
        now = datetime.now(timezone.utc)
        starts_at = now + timedelta(days=30)
        event = Event(
            organiser_id=organiser.id,
            title=EVENT_TITLE,
            short_description="A sample event for testing GateTix registrations and tickets.",
            description=(
                "A local demo workshop for testing event pages, custom registration, "
                "free admission passes, paid test-mode checkout and crew operations."
            ),
            venue="Community Hall",
            city="Bonny Island",
            state="Rivers",
            category="education",
            event_type="workshops_training",
            subcategory="Technology workshop",
            event_format="physical",
            currency="NGN",
            visibility="unlisted",
            registration_fields=[
                {
                    "id": "full_name",
                    "label": "Full name",
                    "type": "short_text",
                    "required": True,
                    "options": [],
                },
                {
                    "id": "institution",
                    "label": "School or organisation",
                    "type": "short_text",
                    "required": False,
                    "options": [],
                },
            ],
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=3),
            status=EventStatus.DRAFT,
        )
        db.add(event)
        db.flush()
        print(f"created  draft event: {EVENT_TITLE}")
    else:
        print(f"exists   event: {EVENT_TITLE}")

    now = datetime.now(timezone.utc)
    sales_end = event.starts_at - timedelta(hours=1)
    tiers = [
        ("Free Registration", 0, 50, 4),
        ("Regular", 500_000, 100, 4),
        ("VIP", 1_500_000, 20, 2),
    ]
    for name, price_minor, quantity, max_per_order in tiers:
        exists = db.scalar(
            select(TicketTier.id).where(
                TicketTier.event_id == event.id,
                TicketTier.name == name,
            )
        )
        if exists is not None:
            continue
        db.add(
            TicketTier(
                event_id=event.id,
                name=name,
                description="Local demo ticket tier.",
                benefits=[],
                price_minor=price_minor,
                quantity=quantity,
                sales_start=now - timedelta(minutes=5),
                sales_end=sales_end,
                max_per_order=max_per_order,
            )
        )
        print(f"created  tier: {name}")

    db.flush()
    return event


def seed_demo_community(
    db: Session,
    organiser: User,
    community_admin: User,
) -> EventSeries:
    community = db.scalar(
        select(EventSeries).where(
            EventSeries.organiser_id == organiser.id,
            EventSeries.title == COMMUNITY_TITLE,
        )
    )
    if community is None:
        community = community_service.create_community(
            db,
            organiser,
            CommunityCreate(
                title=COMMUNITY_TITLE,
                description=(
                    "A local demo community for testing invitations, members, "
                    "event association and community announcements."
                ),
                is_public=True,
            ),
        )
        print(f"created  community: {COMMUNITY_TITLE}")
    else:
        print(f"exists   community: {COMMUNITY_TITLE}")

    if community_admin.id == organiser.id:
        return community

    membership = db.scalar(
        select(CommunityMembership).where(
            CommunityMembership.community_id == community.id,
            CommunityMembership.user_id == community_admin.id,
        )
    )
    if membership is None or membership.status == "removed":
        community_service.invite_member(
            db,
            community,
            organiser,
            CommunityMemberInvite(user_id=community_admin.id, role="admin"),
        )
        print("created  pending community-admin invitation")
    else:
        print(f"community invitation/member already exists: {membership.status}")

    return community


def main() -> None:
    require_local_demo_confirmation()

    attendee_email = demo_email(
        "GATETIX_DEMO_ATTENDEE_EMAIL", "demo.attendee@example.test"
    )
    organiser_email = demo_email(
        "GATETIX_DEMO_ORGANISER_EMAIL", "demo.organiser@example.test"
    )
    community_admin_email = demo_email(
        "GATETIX_DEMO_COMMUNITY_ADMIN_EMAIL", "demo.community.admin@example.test"
    )

    db = SessionLocal()
    try:
        attendee = get_or_create_demo_user(
            db, name="GateTix Demo Attendee", email=attendee_email
        )
        organiser = get_or_create_demo_user(
            db, name="GateTix Demo Organiser", email=organiser_email
        )
        community_admin = get_or_create_demo_user(
            db, name="GateTix Demo Community Admin", email=community_admin_email
        )
        ensure_organiser_application(db, organiser)
        db.commit()

        if organiser.role != UserRole.ORGANISER:
            print(
                "\nNext: sign in as an administrator and approve the pending "
                "GateTix Demo Events application."
            )
            print("Then run this script again to create the event and community.")
            return

        event = seed_demo_event(db, organiser)
        db.commit()
        community = seed_demo_community(db, organiser, community_admin)
        db.commit()

        print("\nLocal demo data is ready.")
        print(f"Attendee account: {attendee.email}")
        print(f"Organiser account: {organiser.email}")
        print(f"Community admin account: {community_admin.email}")
        print(f"Demo event: {event.title} (draft; publish from the organiser studio)")
        print(f"Demo community: {community.title}")
        print("Sign in as the community admin and accept the pending invitation.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
