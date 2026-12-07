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
from app.models.growth import CommunityMembership, EventSeries, EventTeamMember, PromoterProfile
from app.models.organiser_application import OrganiserApplication
from app.models.ticket_tier import TicketTier
from app.models.user import User
from app.schemas.community import CommunityCreate, CommunityMemberInvite
from app.services import community_service, crew_service, promoter_service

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
    if database_host not in local_hosts:
        raise SystemExit(
            "Refusing to seed demo data: use a local PostgreSQL database on "
            "localhost, 127.0.0.1 or host.docker.internal. Remote databases "
            "and unsupported local database engines are not accepted."
        )

    print(f"Target local PostgreSQL host: {database_host}")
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


def ensure_promoter_application(db: Session, user: User) -> None:
    latest = db.scalar(
        select(PromoterProfile)
        .where(PromoterProfile.user_id == user.id)
        .order_by(PromoterProfile.id.desc())
    )
    if latest is not None and latest.status in {
        ApplicationStatus.PENDING,
        ApplicationStatus.APPROVED,
    }:
        print(f"promoter application exists: {latest.status.value}")
        return
    promoter_service.apply_to_become_promoter(db, user)
    print("created  pending promoter application")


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


def ensure_checkin_crew_invitation(
    db: Session, event: Event, organiser: User, crew_member: User
) -> None:
    existing = db.scalar(
        select(EventTeamMember).where(
            EventTeamMember.event_id == event.id,
            EventTeamMember.user_id == crew_member.id,
        )
    )
    if existing is not None and existing.status != "rejected":
        print(f"crew invitation already exists: {existing.status}")
        return
    crew_service.invite_member(
        db,
        event.id,
        organiser,
        crew_member.id,
        "checkin",
    )
    print("created  pending check-in crew invitation")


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
    promoter_email = demo_email(
        "GATETIX_DEMO_PROMOTER_EMAIL", "demo.promoter@example.test"
    )
    crew_email = demo_email(
        "GATETIX_DEMO_CREW_EMAIL", "demo.gate.crew@example.test"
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
        promoter = get_or_create_demo_user(
            db, name="GateTix Demo Promoter", email=promoter_email
        )
        crew_member = get_or_create_demo_user(
            db, name="GateTix Demo Gate Crew", email=crew_email
        )
        ensure_organiser_application(db, organiser)
        ensure_promoter_application(db, promoter)
        db.commit()

        if organiser.role != UserRole.ORGANISER:
            print(
                "\nNext: sign in as an administrator and approve the pending "
                "GateTix Demo Events organiser application and GateTix Demo Promoter application."
            )
            print("Then run this script again to create the event, community and crew invitation.")
            return

        event = seed_demo_event(db, organiser)
        db.commit()
        community = seed_demo_community(db, organiser, community_admin)
        db.commit()
        ensure_checkin_crew_invitation(db, event, organiser, crew_member)

        print("\nLocal demo data is ready.")
        print(f"Attendee account: {attendee.email}")
        print(f"Organiser account: {organiser.email}")
        print(f"Community admin account: {community_admin.email}")
        print(f"Promoter account: {promoter.email}")
        print(f"Gate crew account: {crew_member.email}")
        print(f"Demo event: {event.title} (draft; publish from the organiser studio)")
        print(f"Demo community: {community.title}")
        print("Sign in as the community admin and gate crew member to accept their invitations.")
        print("An administrator must also approve the promoter application before referral links can be assigned.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
