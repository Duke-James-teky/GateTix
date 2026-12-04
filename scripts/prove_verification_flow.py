"""Prove the GateTix verification and password-reset flows for real.

Run it from ``gatetix_backend`` with the project virtualenv:

    venv/Scripts/python.exe scripts/prove_verification_flow.py

What it does
------------
* Drives the real FastAPI application in-process, so the same routes, services,
  database and provider configuration as the running server are used.
* Sends every email through the real configured provider (Brevo when it is
  configured), and only *observes* the outgoing payload so the script can read
  the six-digit code and the signed link that were actually delivered.
* Proves both verification paths (emailed link and six-digit code), the friendly
  cooldown message, replacing an expired code without registering again, and
  password-reset token rotation.

Test accounts use plus-aliases of the configured sender address, so the mail
lands in the operator's own inbox, and every row the script creates is deleted
again at the end.
"""

from __future__ import annotations

import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings
from app.main import app
from app.services import email_service
from app.services import email_verification_service as verification_service
from app.services import password_reset_service

API = "/api/v1"
PASSWORD = "ProofPass123"

settings = get_settings()

# Endpoint throttling would block a script that is deliberately fast; the
# per-user verification cooldown below is a separate rule and stays enforced.
settings.rate_limit_enabled = False


class Proof:
    """Collects pass/fail lines so the run ends with one honest summary."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def check(self, label: str, condition: bool, detail: str = "") -> None:
        mark = "PASS" if condition else "FAIL"
        line = f"[{mark}] {label}"
        if detail:
            line += f" — {detail}"
        print(line, flush=True)
        if not condition:
            self.failures.append(label)

    def equals(self, label: str, actual, expected) -> None:
        self.check(label, actual == expected, f"expected {expected!r}, got {actual!r}")


proof = Proof()

# --------------------------------------------------------------------------
# Observe the emails that are really sent, plus the provider's HTTP answers.
# --------------------------------------------------------------------------
sent: list[dict] = []
provider_calls: list[dict] = []

_real_verification_send = verification_service.send_email
_real_reset_send = password_reset_service.send_email


def _capture(kind: str, real_send):
    def wrapper(*args, **kwargs):
        record = dict(kwargs)
        record["kind"] = kind
        sent.append(record)
        return real_send(*args, **kwargs)

    return wrapper


verification_service.send_email = _capture("verification", _real_verification_send)
password_reset_service.send_email = _capture("reset", _real_reset_send)

_real_post = httpx.Client.post


def _post_watching_brevo(self, url, *args, **kwargs):
    response = _real_post(self, url, *args, **kwargs)
    if "brevo" in str(url):
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        provider_calls.append(
            {
                "status": response.status_code,
                "messageId": payload.get("messageId"),
            }
        )
    return response


httpx.Client.post = _post_watching_brevo


def last_email(kind: str) -> dict:
    for record in reversed(sent):
        if record["kind"] == kind:
            return record
    raise AssertionError(f"No {kind} email was sent")


def code_from(record: dict) -> str:
    match = re.search(r"code is (\d{6})", record.get("body", ""))
    assert match, "no six-digit code in the delivered email"
    return match.group(1)


def token_from(record: dict) -> str:
    match = re.search(r"token=([A-Za-z0-9_.\-]+)", record.get("cta_url", ""))
    assert match, "no signed token in the delivered email"
    return match.group(1)


def reset_token_from(record: dict) -> str:
    match = re.search(r"#token=([A-Za-z0-9_-]+)", record.get("body", ""))
    assert match, "no reset token in the delivered email"
    return match.group(1)


# --------------------------------------------------------------------------
# Database helpers (the real PostgreSQL database from .env).
# --------------------------------------------------------------------------
engine = create_engine(settings.database_url)

recipient_base = settings.brevo_sender_email or settings.mail_from
if not recipient_base:
    print("BREVO_SENDER_EMAIL / MAIL_FROM is not configured; cannot prove delivery.")
    sys.exit(1)

run_id = uuid.uuid4().hex[:8]


def alias(tag: str) -> str:
    local, _, domain = recipient_base.partition("@")
    return f"{local}+gatetix-{tag}-{run_id}@{domain}"


created_users: list[int] = []


def user_id_for(email: str) -> int:
    with engine.begin() as connection:
        identifier = connection.execute(
            text("SELECT id FROM users WHERE email = :email"), {"email": email}
        ).scalar()
    assert identifier, f"user {email} was not created"
    created_users.append(int(identifier))
    return int(identifier)


def shift_clock(user_id: int, *, last_sent_seconds: int, expire: bool) -> None:
    """Move the stored timestamps so cooldown/expiry can be proven instantly."""
    now = datetime.now(timezone.utc)
    values = {
        "user_id": user_id,
        "last_sent": now - timedelta(seconds=last_sent_seconds),
        "expires_at": (
            now - timedelta(minutes=1) if expire else now + timedelta(minutes=10)
        ),
    }
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE email_verifications SET last_sent_at = :last_sent, "
                "expires_at = :expires_at WHERE user_id = :user_id"
            ),
            values,
        )


def cleanup() -> None:
    if not created_users:
        return

    with engine.begin() as connection:
        try:
            connection.execute(
                text("DELETE FROM users WHERE id = ANY(:ids)"),
                {"ids": created_users},
            )
            return
        except Exception:
            pass

    # Fall back to deleting dependent rows first.
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table in inspector.get_table_names():
            columns = {column["name"] for column in inspector.get_columns(table)}
            if "user_id" not in columns or table == "users":
                continue
            connection.execute(
                text(f'DELETE FROM "{table}" WHERE user_id = ANY(:ids)'),
                {"ids": created_users},
            )
        connection.execute(
            text("DELETE FROM users WHERE id = ANY(:ids)"), {"ids": created_users}
        )


client = TestClient(app)


def post(path: str, payload: dict) -> httpx.Response:
    return client.post(f"{API}{path}", json=payload)


print("=" * 78)
print("GateTix verification + reset proof")
print("=" * 78)
print(f"API      : in-process FastAPI app ({settings.environment})")
print(f"Frontend : {settings.frontend_base_url}")
print(f"Provider : {'Brevo' if settings.brevo_api_key else 'SMTP'}")
print(f"Inbox    : {recipient_base} (plus-addressed test accounts)")
print()

try:
    # ----------------------------------------------------------------------
    # 1. Registration sends a real email with a code and a link.
    # ----------------------------------------------------------------------
    email_a = alias("link")
    response = post(
        "/auth/register",
        {"name": "Proof Link", "email": email_a, "password": PASSWORD},
    )
    proof.equals("register creates the account", response.status_code, 201)
    user_a = user_id_for(email_a)

    delivered = last_email("verification")
    proof.equals("email is addressed to the account", delivered.get("recipient"), email_a)
    proof.check(
        "email carries a six-digit code",
        bool(re.fullmatch(r"\d{6}", code_from(delivered))),
        code_from(delivered),
    )
    proof.check(
        "email link points at /verify-email with a signed token",
        delivered.get("cta_url", "").startswith(
            f"{settings.frontend_base_url.rstrip('/')}/verify-email?token="
        ),
        delivered.get("cta_url", ""),
    )
    proof.check(
        "provider accepted the message",
        bool(provider_calls) and provider_calls[-1]["status"] in {200, 201, 202},
        f"HTTP {provider_calls[-1]['status'] if provider_calls else 'none'}"
        f", messageId={provider_calls[-1]['messageId'] if provider_calls else 'none'}",
    )

    # ----------------------------------------------------------------------
    # 2. A second request inside the cooldown is a clear message, not a crash.
    # ----------------------------------------------------------------------
    emails_before = len(sent)
    response = post("/auth/resend-verification", {"email": email_a})
    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}

    proof.equals("immediate resend answers 429", response.status_code, 429)
    proof.check(
        "message explains the wait in words",
        "new code in" in str(body.get("detail", "")),
        str(body.get("detail", "")),
    )
    proof.check(
        "Retry-After header matches the JSON retry_after",
        response.headers.get("retry-after") == str(body.get("retry_after")),
        f"{response.headers.get('retry-after')} / {body.get('retry_after')}",
    )
    proof.equals("no second email was sent during the cooldown", len(sent), emails_before)

    # ----------------------------------------------------------------------
    # 3. After the cooldown a fresh code replaces the old one immediately.
    # ----------------------------------------------------------------------
    first_token = token_from(delivered)
    shift_clock(user_a, last_sent_seconds=61, expire=False)

    response = post("/auth/resend-verification", {"email": email_a})
    proof.equals("resend works after the cooldown", response.status_code, 200)

    second = last_email("verification")
    second_token = token_from(second)
    proof.check("the new code is different", second_token != first_token)

    response = post("/auth/verify-email", {"token": first_token})
    proof.equals("the replaced link is rejected", response.status_code, 400)
    proof.check(
        "replaced link says a newer email was sent",
        "newer" in response.json().get("detail", "").lower(),
        response.json().get("detail", ""),
    )

    response = post("/auth/verify-email", {"token": second_token})
    proof.equals("the emailed link verifies the account", response.status_code, 200)

    with engine.begin() as connection:
        verified = connection.execute(
            text("SELECT is_email_verified FROM users WHERE id = :id"), {"id": user_a}
        ).scalar()
        leftover = connection.execute(
            text("SELECT count(*) FROM email_verifications WHERE user_id = :id"),
            {"id": user_a},
        ).scalar()
    proof.check("account is marked verified", bool(verified), str(verified))
    proof.equals("no verification code is left behind", leftover, 0)

    # ----------------------------------------------------------------------
    # 4. The six-digit code path, and that verification unlocks login.
    # ----------------------------------------------------------------------
    email_b = alias("code")
    post("/auth/register", {"name": "Proof Code", "email": email_b, "password": PASSWORD})
    user_b = user_id_for(email_b)
    code_b = code_from(last_email("verification"))

    response = post("/auth/verify-email", {"email": email_b, "code": code_b})
    proof.equals("the six-digit code verifies the account", response.status_code, 200)

    response = post("/auth/login", {"email": email_b, "password": PASSWORD})
    proof.equals("a verified account can log in", response.status_code, 200)

    # ----------------------------------------------------------------------
    # 5. An expired code can be replaced without registering again.
    # ----------------------------------------------------------------------
    email_c = alias("expired")
    post("/auth/register", {"name": "Proof Expired", "email": email_c, "password": PASSWORD})
    user_c = user_id_for(email_c)
    old_code_c = code_from(last_email("verification"))

    shift_clock(user_c, last_sent_seconds=11 * 60, expire=True)

    response = post("/auth/verify-email", {"email": email_c, "code": old_code_c})
    proof.equals("the expired code is refused", response.status_code, 400)
    proof.check(
        "expired code asks for a new one",
        "expired" in response.json().get("detail", "").lower(),
        response.json().get("detail", ""),
    )

    response = post("/auth/resend-verification", {"email": email_c})
    proof.equals(
        "an expired code can be replaced without registering again",
        response.status_code,
        200,
    )

    response = post(
        "/auth/verify-email",
        {"email": email_c, "code": code_from(last_email("verification"))},
    )
    proof.equals("the replacement code verifies the account", response.status_code, 200)

    # ----------------------------------------------------------------------
    # 6. Password reset rotates the link immediately and keeps one active token.
    # ----------------------------------------------------------------------
    response = post("/auth/forgot-password", {"email": email_b})
    proof.equals("reset request is accepted", response.status_code, 200)
    first_reset = reset_token_from(last_email("reset"))

    response = post("/auth/forgot-password", {"email": email_b})
    proof.equals("a second reset request is accepted straight away", response.status_code, 200)
    second_reset = reset_token_from(last_email("reset"))
    proof.check("the second reset token is new", first_reset != second_reset)

    with engine.begin() as connection:
        active = connection.execute(
            text(
                "SELECT count(*) FROM password_reset_tokens "
                "WHERE user_id = :id AND used_at IS NULL"
            ),
            {"id": user_b},
        ).scalar()
    proof.equals("only one reset token is active", active, 1)

    response = post(
        "/auth/reset-password",
        {"token": first_reset, "new_password": "ReplacedPass123"},
    )
    proof.equals("the replaced reset link is refused", response.status_code, 400)

    response = post(
        "/auth/reset-password",
        {"token": second_reset, "new_password": "FreshPass123"},
    )
    proof.equals("the newest reset link works", response.status_code, 200)

    response = post("/auth/login", {"email": email_b, "password": "FreshPass123"})
    proof.equals("the new password logs in", response.status_code, 200)
finally:
    cleanup()
    httpx.Client.post = _real_post
    verification_service.send_email = _real_verification_send
    password_reset_service.send_email = _real_reset_send

print()
print("-" * 78)
print(f"Emails really sent : {len(sent)}")
for index, call in enumerate(provider_calls, start=1):
    print(f"  {index}. provider HTTP {call['status']}  messageId={call['messageId']}")
print(f"Test accounts removed: {len(created_users)}")
print("-" * 78)

if proof.failures:
    print(f"FAILED: {len(proof.failures)} check(s): {', '.join(proof.failures)}")
    sys.exit(1)

print("All checks passed.")
