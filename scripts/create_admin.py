import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select
from app.database import SessionLocal
from app.models.user import User
from app.services.security import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or promote a Tiqora Admin account.")
    parser.add_argument("--email", required=True, help="Admin email address")
    parser.add_argument(
        "--password",
        required=False,
        default=None,
        help="Admin password (required only when creating a new local user; optional when promoting a Supabase Auth user)",
    )
    parser.add_argument("--name", default="Tiqora Admin", help="Display name")
    parser.add_argument("--role", default="ADMIN", choices=["ADMIN", "SUPER_ADMIN"])
    args = parser.parse_args()

    email = args.email.strip().lower()
    with SessionLocal() as db:
        existing = db.scalar(select(User).where(User.email == email))
        if existing:
            existing.role = args.role
            if args.password:
                if len(args.password) < 8:
                    raise SystemExit("Password must be at least 8 characters long.")
                existing.password_hash = hash_password(args.password)
            if args.name:
                existing.display_name = args.name.strip()
            existing.is_verified = True
            db.commit()
            print(f"Updated existing user {email} to role={args.role}.")
            return

        if not args.password or len(args.password) < 8:
            raise SystemExit(
                "User does not exist in local DB yet. Either sign in once via Supabase Auth first, or pass --password (min 8 chars)."
            )

        admin = User(
            display_name=args.name.strip() or "Tiqora Admin",
            email=email,
            password_hash=hash_password(args.password),
            role=args.role,
            is_verified=True,
        )
        db.add(admin)
        db.commit()
        print(f"Created {args.role} account for {email}.")


if __name__ == "__main__":
    main()
