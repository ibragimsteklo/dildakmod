import json
import os
import sqlite3
from datetime import datetime
from typing import Optional, List, Dict, Any
import discord

from config import (
    DB_PATH,
    BACKUP_DIR,
    DEFAULT_SPAM_MSG_COUNT,
    DEFAULT_SPAM_TIME_WINDOW,
    DEFAULT_MAX_MENTIONS,
    DEFAULT_TIMEOUT_MINUTES,
    DEFAULT_AUTO_BACKUP_HOURS,
)


class Database:
    def __init__(self, db_path: str = DB_PATH, backup_dir: str = BACKUP_DIR):
        self.db_path = db_path
        self.backup_dir = backup_dir
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        os.makedirs(self.backup_dir, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS whitelist (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                added_by INTEGER,
                added_at TEXT NOT NULL,
                PRIMARY KEY (guild_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id INTEGER PRIMARY KEY,
                log_channel_id INTEGER,
                auto_backup_hours INTEGER NOT NULL DEFAULT 6,
                spam_msg_count INTEGER NOT NULL DEFAULT 5,
                spam_time_window INTEGER NOT NULL DEFAULT 5,
                max_mentions INTEGER NOT NULL DEFAULT 5,
                timeout_minutes INTEGER NOT NULL DEFAULT 10,
                anti_invite INTEGER NOT NULL DEFAULT 1,
                anti_crash_enabled INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                actor_id INTEGER,
                target_id INTEGER,
                details TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS warnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                moderator_id INTEGER NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS backups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                reason TEXT NOT NULL,
                file_path TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """)

    # ---------- НАСТРОЙКИ СЕРВЕРА ----------

    def ensure_guild_settings(self, guild_id: int) -> Dict[str, Any]:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO guild_settings (
                    guild_id, auto_backup_hours, spam_msg_count, spam_time_window,
                    max_mentions, timeout_minutes, anti_invite, anti_crash_enabled
                ) VALUES (?, ?, ?, ?, ?, ?, 1, 1)
                """,
                (
                    guild_id,
                    DEFAULT_AUTO_BACKUP_HOURS,
                    DEFAULT_SPAM_MSG_COUNT,
                    DEFAULT_SPAM_TIME_WINDOW,
                    DEFAULT_MAX_MENTIONS,
                    DEFAULT_TIMEOUT_MINUTES,
                ),
            )
            row = conn.execute("SELECT * FROM guild_settings WHERE guild_id = ?", (guild_id,)).fetchone()
            return dict(row)

    def set_log_channel(self, guild_id: int, channel_id: int) -> None:
        self.ensure_guild_settings(guild_id)
        with self._connect() as conn:
            conn.execute(
                "UPDATE guild_settings SET log_channel_id = ? WHERE guild_id = ?",
                (channel_id, guild_id),
            )

    def get_log_channel_id(self, guild_id: int) -> Optional[int]:
        settings = self.ensure_guild_settings(guild_id)
        return settings.get("log_channel_id")

    # ---------- БЕЛЫЙ СПИСОК ----------

    def is_whitelisted(self, guild_id: int, user_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM whitelist WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            ).fetchone()
            return row is not None

    def toggle_whitelist(self, guild_id: int, user_id: int, added_by: int) -> bool:
        """Возвращает True, если добавлен в белый список, False — если удалён."""
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM whitelist WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            ).fetchone()
            if exists:
                conn.execute(
                    "DELETE FROM whitelist WHERE guild_id = ? AND user_id = ?",
                    (guild_id, user_id),
                )
                return False
            conn.execute(
                "INSERT INTO whitelist (guild_id, user_id, added_by, added_at) VALUES (?, ?, ?, ?)",
                (guild_id, user_id, added_by, datetime.utcnow().isoformat()),
            )
            return True

    def list_whitelist(self, guild_id: int) -> List[int]:
        with self._connect() as conn:
            rows = conn.execute("SELECT user_id FROM whitelist WHERE guild_id = ?", (guild_id,)).fetchall()
            return [r["user_id"] for r in rows]

    # ---------- АУДИТ И ПРЕДУПРЕЖДЕНИЯ ----------

    def add_audit_log(
        self,
        guild_id: int,
        category: str,
        details: str,
        actor_id: Optional[int] = None,
        target_id: Optional[int] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (guild_id, category, actor_id, target_id, details, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (guild_id, category, actor_id, target_id, details, datetime.utcnow().isoformat()),
            )

    def add_warning(self, guild_id: int, user_id: int, moderator_id: int, reason: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO warnings (guild_id, user_id, moderator_id, reason, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (guild_id, user_id, moderator_id, reason, datetime.utcnow().isoformat()),
            )
            return int(cur.lastrowid)

    def get_warnings(self, guild_id: int, user_id: int) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, moderator_id, reason, created_at
                FROM warnings
                WHERE guild_id = ? AND user_id = ?
                ORDER BY id DESC
                """,
                (guild_id, user_id),
            ).fetchall()
            return [dict(r) for r in rows]

    # ---------- РЕЗЕРВНЫЕ КОПИИ (JSON + РЕЕСТР В SQLITE) ----------

    def serialize_guild(self, guild: discord.Guild) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "guild_name": guild.name,
            "guild_id": guild.id,
            "created_at": datetime.utcnow().isoformat(),
            "roles": [],
            "categories": [],
            "text_channels": [],
            "voice_channels": [],
        }

        for role in sorted(guild.roles, key=lambda r: r.position):
            if role.is_default() or role.managed:
                continue
            payload["roles"].append({
                "name": role.name,
                "color": role.color.value,
                "permissions": role.permissions.value,
                "hoist": role.hoist,
                "mentionable": role.mentionable,
                "position": role.position,
            })

        for cat in sorted(guild.categories, key=lambda c: c.position):
            payload["categories"].append({
                "name": cat.name,
                "position": cat.position,
            })

        for ch in sorted(guild.text_channels, key=lambda c: c.position):
            payload["text_channels"].append({
                "name": ch.name,
                "category": ch.category.name if ch.category else None,
                "topic": ch.topic,
                "nsfw": ch.nsfw,
                "slowmode_delay": ch.slowmode_delay,
                "position": ch.position,
            })

        for ch in sorted(guild.voice_channels, key=lambda c: c.position):
            payload["voice_channels"].append({
                "name": ch.name,
                "category": ch.category.name if ch.category else None,
                "bitrate": ch.bitrate,
                "user_limit": ch.user_limit,
                "position": ch.position,
            })

        return payload

    def save_backup(self, guild: discord.Guild, reason: str = "Плановый бэкап") -> str:
        data = self.serialize_guild(guild)
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename = f"guild_{guild.id}_{ts}.json"
        full_path = os.path.join(self.backup_dir, filename)
        latest_path = os.path.join(self.backup_dir, f"guild_{guild.id}_latest.json")

        with open(full_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        with open(latest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        with self._connect() as conn:
            conn.execute(
                "INSERT INTO backups (guild_id, reason, file_path, created_at) VALUES (?, ?, ?, ?)",
                (guild.id, reason, full_path, datetime.utcnow().isoformat()),
            )
        return latest_path

    def load_latest_backup(self, guild_id: int) -> Optional[Dict[str, Any]]:
        latest_path = os.path.join(self.backup_dir, f"guild_{guild_id}_latest.json")
        if not os.path.exists(latest_path):
            return None
        with open(latest_path, "r", encoding="utf-8") as f:
            return json.load(f)
