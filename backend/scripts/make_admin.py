# ======================================================================
# OWNER:  Person 4
# PART:   Phase 0 security fixes - admin accounts
# STATUS: DONE
# ======================================================================

"""Give (or take away) admin rights, which are needed to create, edit and delete places.

Run from the backend folder, after `alembic upgrade head`:
    python scripts/make_admin.py <username>
    python scripts/make_admin.py <username> --revoke
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy.orm import Session  # noqa: E402

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.migrations import check_database_is_current, mask_url  # noqa: E402
from app.core.settings import settings  # noqa: E402
from app.models import User  # noqa: E402


def set_admin(db: Session, username: str, admin: bool = True) -> bool:
    """Set `is_admin` for the user. Returns False if there is no such user."""
    user = db.query(User).filter(User.username == username).first()
    if user is None:
        return False
    user.is_admin = admin
    db.commit()
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grant or revoke admin rights for a user.")
    parser.add_argument("username")
    parser.add_argument("--revoke", action="store_true", help="remove admin rights instead of granting them")
    args = parser.parse_args(argv)

    print(f"Database: {mask_url(settings.DATABASE_URL)}")
    try:
        check_database_is_current(engine)
    except RuntimeError as error:
        print(error)
        return 1

    db = SessionLocal()
    try:
        if not set_admin(db, args.username, admin=not args.revoke):
            print(f"No user named {args.username!r}.")
            return 1
    finally:
        db.close()
    print(f"{args.username} is {'no longer' if args.revoke else 'now'} an admin.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
