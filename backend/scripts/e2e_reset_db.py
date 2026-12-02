# ======================================================================
# OWNER:  Person 4
# PART:   Phase 0 security fixes - isolated end-to-end tests
# STATUS: DONE
# ======================================================================

"""Delete the throwaway SQLite database used by the Playwright tests.

Refuses to delete anything except a SQLite file named exactly `e2e.db`.
"""

import os
import sys
from pathlib import Path

from sqlalchemy.engine import make_url


def reset(url: str) -> int:
    try:
        parsed = make_url(url)
    except Exception:
        print("Refusing: DATABASE_URL is not a valid database URL.")
        return 1
    if parsed.get_backend_name() != "sqlite" or not parsed.database or parsed.database == ":memory:":
        print("Refusing: DATABASE_URL must be a SQLite file URL.")
        return 1
    path = Path(parsed.database)
    if path.name != "e2e.db":
        print(f"Refusing: the database file must be named e2e.db (got {path.name!r}).")
        return 1
    for candidate in (path, *(path.with_name(path.name + suffix) for suffix in ("-journal", "-wal", "-shm"))):
        if candidate.exists():
            candidate.unlink()
    print(f"Reset {path.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(reset(os.environ.get("DATABASE_URL", "")))
