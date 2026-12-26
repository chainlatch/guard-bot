"""SQLite persistence for captchas and warnings. No external dependencies."""
from __future__ import annotations

import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any


class Database:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS captchas (
                token TEXT PRIMARY KEY,
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                solved_at INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_captchas_user ON captchas(chat_id, user_id, solved_at);
            CREATE TABLE IF NOT EXISTS strikes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_strikes_user ON strikes(chat_id, user_id, created_at);
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # ── Captcha ──────────────────────────────────────────────────────────────
    def create_captcha(self, chat_id: int, user_id: int, ttl_seconds: int, *, now: int | None = None) -> str | None:
        """Create a one-time captcha token. Returns None if an active one already exists."""
        now = int(time.time()) if now is None else int(now)
        self._delete_expired(now)
        existing = self._conn.execute(
            "SELECT 1 FROM captchas WHERE chat_id=? AND user_id=? AND solved_at IS NULL AND expires_at>? LIMIT 1",
            (chat_id, user_id, now),
        ).fetchone()
        if existing:
            return None
        token = secrets.token_urlsafe(9)  # 12 url-safe chars, fits callback_data easily
        self._conn.execute(
            "INSERT INTO captchas(token, chat_id, user_id, created_at, expires_at, solved_at) VALUES (?,?,?,?,?,NULL)",
            (token, chat_id, user_id, now, now + int(ttl_seconds)),
        )
        self._conn.commit()
        return token

    def get_captcha(self, token: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM captchas WHERE token=?", (token,)).fetchone()
        return dict(row) if row else None

    def solve_captcha(self, token: str, user_id: int, *, now: int | None = None) -> bool:
        """Atomically mark a captcha as solved. Returns False for expired, wrong-user, or already-solved tokens."""
        now = int(time.time()) if now is None else int(now)
        cur = self._conn.execute(
            "UPDATE captchas SET solved_at=? WHERE token=? AND user_id=? AND solved_at IS NULL AND expires_at>=?",
            (now, token, user_id, now),
        )
        self._conn.commit()
        return cur.rowcount == 1

    def clear_user_captchas(self, chat_id: int, user_id: int, *, now: int | None = None) -> None:
        """Remove pending captchas for a user (used by /unmute)."""
        self._conn.execute("DELETE FROM captchas WHERE chat_id=? AND user_id=? AND solved_at IS NULL", (chat_id, user_id))
        self._conn.commit()

    def _delete_expired(self, now: int) -> None:
        # Keep expired rows for stats; only remove rows older than 7 days to bound the DB.
        self._conn.execute("DELETE FROM captchas WHERE expires_at < ?", (now - 7 * 86400,))
        self._conn.commit()

    # ── Strikes ──────────────────────────────────────────────────────────────
    def add_strike(self, chat_id: int, user_id: int, window_seconds: int, *, now: int | None = None) -> int:
        """Record a warning and return the number of strikes within the sliding window."""
        now = int(time.time()) if now is None else int(now)
        self._conn.execute("DELETE FROM strikes WHERE chat_id=? AND user_id=? AND created_at < ?", (chat_id, user_id, now - int(window_seconds)))
        self._conn.execute("INSERT INTO strikes(chat_id, user_id, created_at) VALUES (?,?,?)", (chat_id, user_id, now))
        self._conn.commit()
        row = self._conn.execute("SELECT COUNT(*) AS n FROM strikes WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()
        return int(row["n"])

    def reset_strikes(self, chat_id: int, user_id: int) -> None:
        self._conn.execute("DELETE FROM strikes WHERE chat_id=? AND user_id=?", (chat_id, user_id))
        self._conn.commit()

    def active_strikes(self, chat_id: int, user_id: int, window_seconds: int, *, now: int | None = None) -> int:
        now = int(time.time()) if now is None else int(now)
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM strikes WHERE chat_id=? AND user_id=? AND created_at >= ?",
            (chat_id, user_id, now - int(window_seconds)),
        ).fetchone()
        return int(row["n"])

    # ── Stats ────────────────────────────────────────────────────────────────
    def stats(self, chat_id: int, window_seconds: int, *, now: int | None = None) -> dict[str, int]:
        now = int(time.time()) if now is None else int(now)
        active = self._conn.execute(
            "SELECT COUNT(*) AS n FROM strikes WHERE chat_id=? AND created_at >= ?", (chat_id, now - int(window_seconds))
        ).fetchone()["n"]
        solved = self._conn.execute("SELECT COUNT(*) AS n FROM captchas WHERE chat_id=? AND solved_at IS NOT NULL", (chat_id,)).fetchone()["n"]
        pending = self._conn.execute(
            "SELECT COUNT(*) AS n FROM captchas WHERE chat_id=? AND solved_at IS NULL AND expires_at>=?", (chat_id, now)
        ).fetchone()["n"]
        return {"active_warnings": int(active), "captchas_solved": int(solved), "captchas_pending": int(pending)}
