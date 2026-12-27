from datetime import datetime, timezone
from pathlib import Path
import sqlite3


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS guild_settings (
                    guild_id INTEGER PRIMARY KEY,
                    log_channel_id INTEGER,
                    report_channel_id INTEGER,
                    anti_spam INTEGER NOT NULL DEFAULT 1,
                    anti_raid INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS warnings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    moderator_id INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    reporter_id INTEGER NOT NULL,
                    target_text TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    evidence TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    created_at TEXT NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS whitelist (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, user_id)
                )
                """
            )

    @staticmethod
    def _now_utc() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def ensure_guild(self, guild_id: int) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)",
                (guild_id,),
            )

    def get_settings(self, guild_id: int) -> sqlite3.Row:
        self.ensure_guild(guild_id)
        cur = self.conn.execute(
            "SELECT * FROM guild_settings WHERE guild_id = ?",
            (guild_id,),
        )
        return cur.fetchone()

    def set_channels(
        self,
        guild_id: int,
        log_channel_id: int | None,
        report_channel_id: int | None,
    ) -> None:
        self.ensure_guild(guild_id)
        with self.conn:
            self.conn.execute(
                """
                UPDATE guild_settings
                SET log_channel_id = ?, report_channel_id = ?
                WHERE guild_id = ?
                """,
                (log_channel_id, report_channel_id, guild_id),
            )

    def set_protection(
        self,
        guild_id: int,
        anti_spam: bool | None = None,
        anti_raid: bool | None = None,
    ) -> sqlite3.Row:
        current = self.get_settings(guild_id)
        next_spam = int(anti_spam) if anti_spam is not None else int(current["anti_spam"])
        next_raid = int(anti_raid) if anti_raid is not None else int(current["anti_raid"])
        with self.conn:
            self.conn.execute(
                """
                UPDATE guild_settings
                SET anti_spam = ?, anti_raid = ?
                WHERE guild_id = ?
                """,
                (next_spam, next_raid, guild_id),
            )
        return self.get_settings(guild_id)

    def add_warning(
        self,
        guild_id: int,
        user_id: int,
        moderator_id: int,
        reason: str,
    ) -> int:
        with self.conn:
            cur = self.conn.execute(
                """
                INSERT INTO warnings (guild_id, user_id, moderator_id, reason, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (guild_id, user_id, moderator_id, reason, self._now_utc()),
            )
            return int(cur.lastrowid)

    def get_warnings(self, guild_id: int, user_id: int) -> list[sqlite3.Row]:
        cur = self.conn.execute(
            """
            SELECT * FROM warnings
            WHERE guild_id = ? AND user_id = ?
            ORDER BY id DESC
            """,
            (guild_id, user_id),
        )
        return cur.fetchall()

    def clear_warnings(self, guild_id: int, user_id: int) -> int:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM warnings WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
            return cur.rowcount

    def add_report(
        self,
        guild_id: int,
        reporter_id: int,
        target_text: str,
        reason: str,
        evidence: str,
    ) -> int:
        with self.conn:
            cur = self.conn.execute(
                """
                INSERT INTO reports (
                    guild_id, reporter_id, target_text, reason, evidence, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, 'OPEN', ?)
                """,
                (guild_id, reporter_id, target_text, reason, evidence, self._now_utc()),
            )
            return int(cur.lastrowid)

    def set_report_status(self, report_id: int, status: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE reports SET status = ? WHERE id = ?",
                (status, report_id),
            )

    def is_whitelisted(self, guild_id: int, user_id: int) -> bool:
        cur = self.conn.execute(
            "SELECT 1 FROM whitelist WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        return cur.fetchone() is not None

    def toggle_whitelist(self, guild_id: int, user_id: int) -> bool:
        if self.is_whitelisted(guild_id, user_id):
            with self.conn:
                self.conn.execute(
                    "DELETE FROM whitelist WHERE guild_id = ? AND user_id = ?",
                    (guild_id, user_id),
                )
            return False
        with self.conn:
            self.conn.execute(
                "INSERT INTO whitelist (guild_id, user_id) VALUES (?, ?)",
                (guild_id, user_id),
            )
        return True

    def close(self) -> None:
        self.conn.close()
