"""Password hash check (bcrypt) for the Hive's Basic login (middleware/hive_auth.py)."""
from __future__ import annotations

import bcrypt


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its bcrypt hash."""
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
