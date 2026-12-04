
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent

# Load environment settings before importing the application.
_env = {**dotenv_values(ROOT / ".env"), **os.environ}

_test_url = _env.get("TEST_DATABASE_URL")
_production_url = _env.get("DATABASE_URL")

if not _test_url:
    raise RuntimeError(
        "TEST_DATABASE_URL is not set. Add it to your .env file."
    )

if not _production_url:
    raise RuntimeError(
        "DATABASE_URL is not set. Cannot verify that the test database "
        "is separate from the application database."
    )

try:
    _test_db = make_url(_test_url)
    _production_db = make_url(_production_url)
except Exception as exc:
    raise RuntimeError(
        "A database URL is invalid. Check DATABASE_URL and TEST_DATABASE_URL."
    ) from exc


def database_identity(url):
    """Return the database endpoint without exposing credentials."""
    return (
        (url.host or "").lower(),
        url.port,
        url.database,
    )


if database_identity(_test_db) == database_identity(_production_db):
    raise RuntimeError(
        "TEST_DATABASE_URL points to the same database as DATABASE_URL. "
        "Tests are destructive, so execution has been blocked."
    )

_test_database_name = (_test_db.database or "").lower()

if "test" not in _test_database_name:
    raise RuntimeError(
        "The TEST_DATABASE_URL database name must contain 'test'. "
        "Refusing to run destructive tests."
    )

# Point the entire application at the test database before importing it.
os.environ["DATABASE_URL"] = _test_url

# Tests never touch Paystack and never rate limit themselves. Individual tests
# switch the payment mode or the limiter back on through the fixtures below.
os.environ["PAYMENT_MODE"] = "simulated"
os.environ["RATE_LIMIT_ENABLED"] = "false"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.database.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.enums import EventStatus, UserRole  # noqa: E402
from app.models.event import Event  # noqa: E402
from app.models.ticket_tier import TicketTier  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.session_service import create_session  # noqa: E402


_SENT_EMAILS: list[dict] = []


@pytest.fixture(scope="session", autouse=True)
def database():
    """Build the isolated test database using the real Alembic migrations."""
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))

    command.downgrade(config, "base")
    command.upgrade(config, "head")

    yield

    engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables(database):
    """Empty test data before each test."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE subscription_plans, payment_webhook_events, tickets, orders, "
                "ticket_tiers, "
                "organiser_applications, events, users "
                "RESTART IDENTITY CASCADE"
            )
        )


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db():
    session = SessionLocal()

    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def make_user(db):
    def _make(
        role=UserRole.ATTENDEE,
        email=None,
        name="Test User",
        password="Password123",
        is_email_verified=True,
    ):
        user = User(
            name=name,
            email=email or f"{role.value}-{uuid4().hex[:8]}@example.com",
            hashed_password=hash_password(password),
            role=role,
            is_email_verified=is_email_verified,
        )

        db.add(user)
        db.commit()
        db.refresh(user)

        return user

    return _make


@pytest.fixture
def auth(db):
    """Create a valid database-backed session and return its access token."""
    def _auth(user):
        access_token, _, _ = create_session(db, user.id)

        return {
            "Authorization": f"Bearer {access_token}",
        }

    return _auth


@pytest.fixture
def make_event(db):
    def _make(
        organiser,
        status=EventStatus.PUBLISHED,
        starts_in=timedelta(days=30),
        **overrides,
    ):
        start = datetime.now(timezone.utc) + starts_in

        values = dict(
            organiser_id=organiser.id,
            title="Test Event",
            description="A test event",
            venue="Test Hall",
            city="Lagos",
            category="music",
            status=status,
            starts_at=start,
            ends_at=start + timedelta(hours=3),
        )

        values.update(overrides)

        event = Event(**values)
        db.add(event)
        db.commit()
        db.refresh(event)

        return event

    return _make


@pytest.fixture
def make_tier(db):
    def _make(
        event,
        name="Regular",
        price_minor=500000,
        quantity=10,
        max_per_order=4,
        **overrides,
    ):
        now = datetime.now(timezone.utc)

        values = dict(
            event_id=event.id,
            name=name,
            price_minor=price_minor,
            quantity=quantity,
            sales_start=now - timedelta(days=1),
            sales_end=now + timedelta(days=60),
            max_per_order=max_per_order,
        )

        values.update(overrides)

        tier = TicketTier(**values)
        db.add(tier)
        db.commit()
        db.refresh(tier)

        return tier

    return _make


@pytest.fixture(autouse=True)
def block_outbound_emails(monkeypatch):
    """Never send real email from a test; record it instead."""
    _SENT_EMAILS.clear()

    def fake_send_email(recipient, subject, body, **branding):
        _SENT_EMAILS.append(
            {
                "recipient": recipient,
                "subject": subject,
                "body": body,
                **branding,
            }
        )

    monkeypatch.setattr(
        "app.services.email_service.send_email", fake_send_email
    )
    monkeypatch.setattr(
        "app.services.email_verification_service.send_email", fake_send_email
    )
    monkeypatch.setattr(
        "app.services.password_reset_service.send_email", fake_send_email
    )

    yield

    _SENT_EMAILS.clear()


@pytest.fixture
def sent_emails():
    """Every email the current test asked the app to send."""
    return _SENT_EMAILS


@pytest.fixture(autouse=True)
def reset_rate_limits():
    """Keep fixed-window counters from leaking between tests."""
    from app.core.rate_limit import reset_rate_limits as _reset

    _reset()

    yield

    _reset()


@pytest.fixture
def paystack_mode(monkeypatch):
    """Switch the app into Paystack test mode with dummy credentials."""
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "payment_mode", "test")
    monkeypatch.setattr(settings, "paystack_secret_key", "sk_test_unit")
    monkeypatch.setattr(settings, "paystack_public_key", "pk_test_unit")
    monkeypatch.setattr(settings, "paystack_webhook_secret", "whsec_unit")

    return settings


@pytest.fixture
def fake_paystack(monkeypatch):
    """Replace Paystack's HTTP calls with an in-memory fake.

    `state["verify"]` maps a reference to the charge data Paystack would
    return, so a test can control exactly what verification sees.
    """
    state = {"initialize": [], "verify": {}, "refund": []}

    def initialize_transaction(**kwargs):
        state["initialize"].append(kwargs)
        reference = kwargs["reference"]

        return {
            "authorization_url": f"https://checkout.paystack.test/{reference}",
            "access_code": f"ac-{reference}",
            "reference": reference,
        }

    def verify_transaction(reference):
        if reference not in state["verify"]:
            raise AssertionError(f"unexpected verify for {reference}")

        return state["verify"][reference]

    def refund_transaction(reference, *, amount_minor=None, currency=None):
        state["refund"].append(
            {
                "reference": reference,
                "amount_minor": amount_minor,
                "currency": currency,
            }
        )

        return {"id": f"rf-{reference}", "status": "processed"}

    monkeypatch.setattr(
        "app.services.paystack_service.initialize_transaction",
        initialize_transaction,
    )
    monkeypatch.setattr(
        "app.services.paystack_service.verify_transaction", verify_transaction
    )
    monkeypatch.setattr(
        "app.services.paystack_service.refund_transaction", refund_transaction
    )

    return state
