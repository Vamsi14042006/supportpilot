"""Permanent storage for free hosting.

Free hosts (Streamlit Community Cloud, Render free) wipe the disk on every restart. SellerPilot keeps
one SQLite database per store at runtime (fast, isolated, works with the SQL safety layer) and
*snapshots* those files to a Postgres database after every change, restoring them on start-up.
It's the same idea as Litestream (SQLite replicated to durable storage), sized for a small app.

    DATABASE_URL=postgresql://user:pass@host/db   # e.g. a free Neon or Supabase database
    DATABASE_URL=sqlite:////abs/path/backup.db     # handy for local testing

Without DATABASE_URL nothing changes: files simply live on local disk.
"""
from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import threading
from pathlib import Path

log = logging.getLogger("sellerpilot.persistence")
SKIP_DIRS = {"qdrant", "__pycache__"}
SKIP_SUFFIXES = {"-wal", "-shm", "-journal", ".lock", ".tmp"}
MAX_FILE_BYTES = 8 * 1024 * 1024
TABLE = "sellerpilot_files"


class Snapshotter:
    def __init__(self, url: str, root: str | Path):
        self.url, self.root = url, Path(root).resolve()
        self.kind = "postgres" if url.startswith(("postgres://", "postgresql://")) else "sqlite"
        if self.kind == "sqlite" and not url.startswith("sqlite:///"):
            raise ValueError("DATABASE_URL must start with postgresql:// (or sqlite:/// for local testing)")
        self._sent: dict[str, str] = {}
        self._lock = threading.Lock()
        with self._connect() as conn:
            blob = "BYTEA" if self.kind == "postgres" else "BLOB"
            conn.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (path TEXT PRIMARY KEY, data {blob} NOT NULL, "
                         "sha TEXT NOT NULL, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")

    @classmethod
    def from_env(cls, root: str | Path) -> "Snapshotter | None":
        url = os.getenv("DATABASE_URL", "").strip()
        if not url:
            return None
        try:
            return cls(url, root)
        except Exception as err:  # noqa: BLE001 - a bad link must not take the whole app down
            log.error("permanent storage disabled: %s", type(err).__name__)
            return None

    # ---------------------------------------------------------------- plumbing
    def _connect(self):
        if self.kind == "postgres":
            import psycopg
            return psycopg.connect(self.url, autocommit=True, connect_timeout=10)
        conn = sqlite3.connect(self.url.removeprefix("sqlite:///"), isolation_level=None)
        return _ClosingSqlite(conn)

    def _q(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.kind == "postgres" else sql

    def _safe_path(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if self.root not in p.parents:
            raise ValueError(f"refusing to restore outside the data folder: {rel}")
        return p

    @staticmethod
    def _read(path: Path) -> bytes:
        if path.suffix == ".db":  # consistent copy of a live SQLite database, even mid-write
            src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            dst = sqlite3.connect(":memory:")
            try:
                src.backup(dst)
                return dst.serialize()
            finally:
                src.close()
                dst.close()
        return path.read_bytes()

    def _files(self) -> list[Path]:
        out = []
        for p in self.root.rglob("*"):
            rel = p.relative_to(self.root)
            if p.is_file() and not SKIP_DIRS & set(rel.parts) and not any(p.name.endswith(s) for s in SKIP_SUFFIXES) \
                    and p.stat().st_size <= MAX_FILE_BYTES:
                out.append(p)
        return out

    # ---------------------------------------------------------------- public API
    def restore(self) -> int:
        """Write every saved file back under the data folder (the saved copy wins). Returns files restored."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(f"SELECT path, data, sha FROM {TABLE}").fetchall()
            for rel, data, sha in rows:
                p = self._safe_path(rel)
                p.parent.mkdir(parents=True, exist_ok=True)
                for suffix in ("-wal", "-shm"):
                    Path(str(p) + suffix).unlink(missing_ok=True)
                p.write_bytes(bytes(data))
                self._sent[rel] = sha
        log.info("restored %d files from permanent storage", len(rows))
        return len(rows)

    def save(self) -> int:
        """Upload files that changed since the last save. Never raises: storage hiccups mustn't break the app."""
        try:
            with self._lock, self._connect() as conn:
                n = 0
                for p in self._files():
                    rel = p.relative_to(self.root).as_posix()
                    try:
                        data = self._read(p)
                    except (OSError, sqlite3.Error) as err:
                        log.warning("skipped %s: %s", rel, err)
                        continue
                    sha = hashlib.sha1(data).hexdigest()
                    if self._sent.get(rel) == sha:
                        continue
                    conn.execute(self._q(f"INSERT INTO {TABLE} (path, data, sha) VALUES (?,?,?) ON CONFLICT (path) "
                                         "DO UPDATE SET data=excluded.data, sha=excluded.sha, "
                                         "updated_at=CURRENT_TIMESTAMP"), (rel, data, sha))
                    self._sent[rel] = sha
                    n += 1
                return n
        except Exception as err:  # noqa: BLE001
            log.error("permanent storage save failed: %s", err)
            return -1

    def delete_prefix(self, prefix: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(self._q(f"DELETE FROM {TABLE} WHERE path LIKE ?"), (prefix.rstrip("/") + "/%",))
        self._sent = {k: v for k, v in self._sent.items() if not k.startswith(prefix.rstrip("/") + "/")}


class _ClosingSqlite:
    """sqlite3 connection usable as `with` that closes (sqlite3's own context manager only commits)."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def execute(self, *a):
        return self.conn.execute(*a)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.conn.close()
