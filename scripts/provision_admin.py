"""Safely provision the first GateTix administrator from a local terminal.

Run from the backend project root with DATABASE_URL and SECRET_KEY configured:
    python -m scripts.provision_admin

This script never accepts a password as a command-line argument and never writes
credentials to the repository. For a new account, the email must still be
verified using GateTix's normal email-verification flow before login.
"""
from getpass import getpass

from sqlalchemy import select

from app.core.security import hash_password
from app.database.session import SessionLocal
from app.models.enums import UserRole
from app.models.user import User
from app.services.email_verification_service import create_verification_code
from app.services.session_service import revoke_all_user_sessions


def read_password() -> str:
    password = getpass("New administrator password (input hidden): ")
    confirm = getpass("Confirm password: ")
    if password != confirm:
        raise SystemExit("Passwords do not match.")
    if len(password) < 12:
        raise SystemExit("Use at least 12 characters.")
    if not any(char.isalpha() for char in password) or not any(
        char.isdigit() for char in password
    ):
        raise SystemExit("Password must contain at least one letter and one number.")
    return password


def main() -> None:
    email = input("Administrator email: ").strip().lower()
    if not email or "@" not in email:
        raise SystemExit("Enter a valid email address.")

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == email))
        if user is not None:
            if user.role == UserRole.ADMIN:
                print("This account is already an administrator.")
                if not user.is_email_verified:
                    create_verification_code(db, user)
                    print("A verification code has been sent. Verify the email before signing in.")
                    return
                reset = input("Reset its password now? [y/N]: ").strip().lower()
                if reset not in {"y", "yes"}:
                    return
                user.hashed_password = hash_password(read_password())
                user.is_active = True
                db.commit()
                revoke_all_user_sessions(db, user.id)
                print("Administrator password reset. Existing sessions were revoked.")
                return

            if not user.is_email_verified:
                raise SystemExit(
                    "This account's email is not verified. Verify it through GateTix first, then rerun this script."
                )
            confirmation = input(
                f"Promote the existing verified account {email} to administrator? Type PROMOTE: "
            ).strip()
            if confirmation != "PROMOTE":
                raise SystemExit("Promotion cancelled.")
            user.role = UserRole.ADMIN
            user.is_active = True
            db.commit()
            print("Existing verified account promoted to administrator.")
            return

        name = input("Administrator display name: ").strip()
        if len(name) < 2:
            raise SystemExit("Enter a display name with at least two characters.")

        user = User(
            name=name,
            email=email,
            hashed_password=hash_password(read_password()),
            role=UserRole.ADMIN,
            is_active=True,
            is_email_verified=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        create_verification_code(db, user)
        print("Administrator account created.")
        print("A verification code has been requested through the configured GateTix email service.")
        print("Verify the email before attempting to sign in.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
