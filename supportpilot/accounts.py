"""Seller accounts and plans.

Sellers sign up with email + password (scrypt-hashed, never stored in plain text), own their stores,
and sit on a plan with limits. Everyone can browse the demo store without an account.

    accounts = Accounts(registry.meta)
    user = accounts.signup("asha@kalamkari.in", "Asha", "a-long-password")
    accounts.login("asha@kalamkari.in", "a-long-password")
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from .db import Database

PLANS = {
    "free": {"name": "Free", "price_inr": 0, "stores": 1, "orders": 1_000, "ai_messages": 300,
             "features": ["1 store", "Up to 1,000 orders", "300 AI customer replies a month", "COD risk and returns insights"]},
    "growth": {"name": "Growth", "price_inr": 999, "stores": 3, "orders": 20_000, "ai_messages": 5_000,
               "features": ["3 stores", "Up to 20,000 orders", "5,000 AI customer replies a month",
                            "Voice and photo checks", "Ask your data"]},
    "pro": {"name": "Pro", "price_inr": 2_499, "stores": 10, "orders": 100_000, "ai_messages": 25_000,
            "features": ["10 stores", "Up to 1,00,000 orders", "25,000 AI customer replies a month",
                         "Priority support", "API and MCP access"]},
}
TRIAL_DAYS = 14
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[a-z]{2,24}$", re.I)
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}


class LimitError(ValueError):
    """The seller's plan doesn't allow this; the message says what to do."""


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        check = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **_SCRYPT)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(check.hex(), digest)


def _now() -> datetime:
    return datetime.now(timezone.utc)


MAX_FAILED_LOGINS, LOCK_SECONDS = 5, 15 * 60


class LockedError(PermissionError):
    """Too many wrong passwords in a row: the account is locked for a few minutes (stops password guessing)."""


class Accounts:
    def __init__(self, db: Database):
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS users (user_id TEXT PRIMARY KEY, email TEXT UNIQUE, name TEXT, "
                   "pw_hash TEXT, plan TEXT DEFAULT 'free', trial_plan TEXT, trial_ends TEXT, "
                   "created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        cols = {r["name"] for r in db.query("PRAGMA table_info(users)")}
        if "failed_logins" not in cols:
            db.execute("ALTER TABLE users ADD COLUMN failed_logins INTEGER DEFAULT 0")
            db.execute("ALTER TABLE users ADD COLUMN locked_until REAL DEFAULT 0")
        # remembered sign-ins: the browser keeps a random token; only its SHA-256 is stored here
        db.execute("CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id TEXT, "
                   "expires_at REAL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")

    # ---------------------------------------------------------------- remembered sign-ins
    SESSION_DAYS = 30

    @staticmethod
    def _hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def new_session(self, user_id: str) -> str:
        """A token for the seller's browser cookie (30 days). Returns the token; stores only its hash."""
        import time
        token = secrets.token_urlsafe(32)
        self.db.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
        self.db.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?,?,?)",
                        (self._hash_token(token), user_id, time.time() + self.SESSION_DAYS * 86400))
        return token

    def session_user(self, token: str | None) -> dict | None:
        import time
        if not token or len(token) < 20:
            return None
        row = self.db.one("SELECT user_id, expires_at FROM sessions WHERE token_hash=?", (self._hash_token(token),))
        if not row or row["expires_at"] < time.time():
            return None
        return self.get(row["user_id"])

    def end_session(self, token: str | None) -> None:
        if token:
            self.db.execute("DELETE FROM sessions WHERE token_hash=?", (self._hash_token(token),))

    # ---------------------------------------------------------------- sign up / log in
    def signup(self, email: str, name: str, password: str) -> dict:
        email, name = email.strip().lower(), name.strip()[:60]
        if not EMAIL_RE.match(email):
            raise ValueError("Enter a valid email address.")
        if not name:
            raise ValueError("Enter your name.")
        if len(password) < 8:
            raise ValueError("Use a password with at least 8 characters.")
        if password.lower() in {"password", "12345678", "123456789", "qwerty123", email}:
            raise ValueError("That password is too easy to guess. Pick another.")
        if self.db.one("SELECT 1 FROM users WHERE email=?", (email,)):
            raise ValueError("An account with this email already exists. Log in instead.")
        user_id = f"u_{uuid.uuid4().hex[:12]}"
        self.db.execute("INSERT INTO users (user_id, email, name, pw_hash) VALUES (?,?,?,?)",
                        (user_id, email, name, hash_password(password)))
        return self.get(user_id)

    def login(self, email: str, password: str) -> dict | None:
        row = self.db.one("SELECT * FROM users WHERE email=?", (email.strip().lower(),))
        if not row:
            hash_password(password)  # same work either way, so timing doesn't reveal which emails exist
            return None
        import time
        if (row.get("locked_until") or 0) > time.time():
            mins = int(((row["locked_until"] or 0) - time.time()) // 60) + 1
            raise LockedError(f"Too many wrong passwords. Try again in {mins} minute{'s' if mins > 1 else ''}.")
        if verify_password(password, row["pw_hash"]):
            self.db.execute("UPDATE users SET failed_logins=0, locked_until=0 WHERE user_id=?", (row["user_id"],))
            return self.get(row["user_id"])
        fails = (row.get("failed_logins") or 0) + 1
        lock = time.time() + LOCK_SECONDS if fails >= MAX_FAILED_LOGINS else 0
        self.db.execute("UPDATE users SET failed_logins=?, locked_until=? WHERE user_id=?",
                        (0 if lock else fails, lock, row["user_id"]))
        return None

    def get(self, user_id: str) -> dict | None:
        row = self.db.one("SELECT user_id, email, name, plan, trial_plan, trial_ends, created_at FROM users "
                          "WHERE user_id=?", (user_id,))
        if row:
            row["effective_plan"] = self.effective_plan(row)
        return row

    # ---------------------------------------------------------------- plans
    @staticmethod
    def effective_plan(user: dict) -> str:
        if user.get("trial_plan") and user.get("trial_ends"):
            if datetime.fromisoformat(user["trial_ends"]) > _now():
                return user["trial_plan"]
        return user.get("plan") or "free"

    def start_trial(self, user_id: str, plan: str = "growth") -> dict:
        user = self.get(user_id)
        if plan not in PLANS or plan == "free":
            raise ValueError("Unknown plan")
        if user["trial_ends"]:
            raise LimitError("You've already used your free trial. Upgrade to keep these features.")
        ends = (_now() + timedelta(days=TRIAL_DAYS)).isoformat(timespec="seconds")
        self.db.execute("UPDATE users SET trial_plan=?, trial_ends=? WHERE user_id=?", (plan, ends, user_id))
        return self.get(user_id)

    def set_plan(self, user_id: str, plan: str) -> dict:
        """Called after a successful payment (or by an admin)."""
        if plan not in PLANS:
            raise ValueError("Unknown plan")
        self.db.execute("UPDATE users SET plan=? WHERE user_id=?", (plan, user_id))
        return self.get(user_id)

    def limits(self, user: dict) -> dict:
        return PLANS[self.effective_plan(user)]

    def check_new_store(self, user: dict, owned_stores: int, order_rows: int) -> None:
        lim = self.limits(user)
        if owned_stores >= lim["stores"]:
            raise LimitError(f"Your {lim['name']} plan allows {lim['stores']} store{'s' if lim['stores'] > 1 else ''}. "
                             "Start a free trial or upgrade in Plans & account to add more.")
        if order_rows > lim["orders"]:
            raise LimitError(f"This file has {order_rows:,} orders; your {lim['name']} plan allows {lim['orders']:,}. "
                             "Upgrade in Plans & account, or upload fewer orders.")

    @staticmethod
    def month_start() -> str:
        n = _now()
        return f"{n.year:04d}-{n.month:02d}-01 00:00:00"
