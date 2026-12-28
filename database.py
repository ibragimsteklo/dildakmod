import os
import json
import uuid
import aiosqlite
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from config import DB_PATH, DEFAULT_WARN_MUTE, DEFAULT_WARN_KICK, DEFAULT_WARN_BAN


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class Database:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self.conn: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        db_dir = os.path.dirname(self.db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        self.conn = await aiosqlite.connect(self.db_path)
        self.conn.row_factory = aiosqlite.Row
        await self._init_tables()

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()
            self.conn = None

    async def _init_tables(self) -> None:
        await self.conn.executescript(
            f"""
            CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id INTEGER PRIMARY KEY,
                audit_channel_id INTEGER DEFAULT NULL,
                warn_mute_threshold INTEGER DEFAULT {DEFAULT_WARN_MUTE},
                warn_kick_threshold INTEGER DEFAULT {DEFAULT_WARN_KICK},
                warn_ban_threshold INTEGER DEFAULT {DEFAULT_WARN_BAN},
                auto_backup_on_bot INTEGER DEFAULT 1,
                antinuke_enabled INTEGER DEFAULT 1,
                antinuke_action TEXT DEFAULT 'ban',
                antiraid_enabled INTEGER DEFAULT 1,
                antiraid_max_joins INTEGER DEFAULT 8,
                antiraid_window_sec INTEGER DEFAULT 10
            );

            CREATE TABLE IF NOT EXISTS antinuke_whitelist (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                PRIMARY KEY (guild_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS warns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                moderator_id INTEGER NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_warns_guild_user
                ON warns (guild_id, user_id);

            CREATE TABLE IF NOT EXISTS backups (
                backup_id TEXT PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                guild_name TEXT NOT NULL,
                created_by INTEGER NOT NULL,
                reason TEXT NOT NULL,
                roles_count INTEGER NOT NULL DEFAULT 0,
                channels_count INTEGER NOT NULL DEFAULT 0,
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_backups_guild
                ON backups (guild_id, created_at);
            """
        )
        await self.conn.commit()

    # -------------------- Guild Settings --------------------

    async def ensure_guild(self, guild_id: int) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)",
            (guild_id,),
        )
        await self.conn.commit()

    async def get_guild_settings(self, guild_id: int) -> Dict[str, Any]:
        await self.ensure_guild(guild_id)
        async with self.conn.execute(
            "SELECT * FROM guild_settings WHERE guild_id = ?", (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else {}

    async def set_audit_channel(self, guild_id: int, channel_id: Optional[int]) -> None:
        await self.ensure_guild(guild_id)
        await self.conn.execute(
            "UPDATE guild_settings SET audit_channel_id = ? WHERE guild_id = ?",
            (channel_id, guild_id),
        )
        await self.conn.commit()

    async def set_auto_backup(self, guild_id: int, enabled: bool) -> None:
        await self.ensure_guild(guild_id)
        await self.conn.execute(
            "UPDATE guild_settings SET auto_backup_on_bot = ? WHERE guild_id = ?",
            (1 if enabled else 0, guild_id),
        )
        await self.conn.commit()

    async def set_warn_thresholds(
        self, guild_id: int, mute_at: int, kick_at: int, ban_at: int
    ) -> None:
        await self.ensure_guild(guild_id)
        await self.conn.execute(
            """
            UPDATE guild_settings
            SET warn_mute_threshold = ?, warn_kick_threshold = ?, warn_ban_threshold = ?
            WHERE guild_id = ?
            """,
            (mute_at, kick_at, ban_at, guild_id),
        )
        await self.conn.commit()

    # -------------------- Anti-Nuke & Anti-Raid --------------------

    async def set_antinuke_enabled(self, guild_id: int, enabled: bool) -> None:
        await self.ensure_guild(guild_id)
        await self.conn.execute(
            "UPDATE guild_settings SET antinuke_enabled = ? WHERE guild_id = ?",
            (1 if enabled else 0, guild_id),
        )
        await self.conn.commit()

    async def set_antinuke_action(self, guild_id: int, action: str) -> None:
        await self.ensure_guild(guild_id)
        await self.conn.execute(
            "UPDATE guild_settings SET antinuke_action = ? WHERE guild_id = ?",
            (action, guild_id),
        )
        await self.conn.commit()

    async def set_antiraid_enabled(self, guild_id: int, enabled: bool) -> None:
        await self.ensure_guild(guild_id)
        await self.conn.execute(
            "UPDATE guild_settings SET antiraid_enabled = ? WHERE guild_id = ?",
            (1 if enabled else 0, guild_id),
        )
        await self.conn.commit()

    async def add_whitelist(self, guild_id: int, user_id: int) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO antinuke_whitelist (guild_id, user_id) VALUES (?, ?)",
            (guild_id, user_id),
        )
        await self.conn.commit()

    async def remove_whitelist(self, guild_id: int, user_id: int) -> bool:
        cursor = await self.conn.execute(
            "DELETE FROM antinuke_whitelist WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        await self.conn.commit()
        return cursor.rowcount > 0

    async def is_whitelisted(self, guild_id: int, user_id: int) -> bool:
        async with self.conn.execute(
            "SELECT 1 FROM antinuke_whitelist WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        ) as cursor:
            return (await cursor.fetchone()) is not None

    async def get_whitelist(self, guild_id: int) -> List[int]:
        async with self.conn.execute(
            "SELECT user_id FROM antinuke_whitelist WHERE guild_id = ?", (guild_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [int(r["user_id"]) for r in rows]

    # -------------------- Warns --------------------

    async def add_warn(
        self, guild_id: int, user_id: int, moderator_id: int, reason: str
    ) -> Dict[str, Any]:
        created_at = _now_iso()
        cursor = await self.conn.execute(
            """
            INSERT INTO warns (guild_id, user_id, moderator_id, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (guild_id, user_id, moderator_id, reason, created_at),
        )
        await self.conn.commit()
        total = await self.count_warns(guild_id, user_id)
        return {
            "id": cursor.lastrowid,
            "total": total,
            "created_at": created_at,
        }

    async def get_warns(self, guild_id: int, user_id: int) -> List[Dict[str, Any]]:
        async with self.conn.execute(
            """
            SELECT * FROM warns
            WHERE guild_id = ? AND user_id = ?
            ORDER BY id DESC
            """,
            (guild_id, user_id),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def count_warns(self, guild_id: int, user_id: int) -> int:
        async with self.conn.execute(
            "SELECT COUNT(*) FROM warns WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        ) as cursor:
            row = await cursor.fetchone()
            return int(row[0]) if row else 0

    async def remove_warn(self, guild_id: int, warn_id: int) -> Optional[Dict[str, Any]]:
        async with self.conn.execute(
            "SELECT * FROM warns WHERE guild_id = ? AND id = ?",
            (guild_id, warn_id),
        ) as cursor:
            row = await cursor.fetchone()
        if not row:
            return None
        await self.conn.execute(
            "DELETE FROM warns WHERE guild_id = ? AND id = ?",
            (guild_id, warn_id),
        )
        await self.conn.commit()
        return dict(row)

    async def clear_warns(self, guild_id: int, user_id: int) -> int:
        cursor = await self.conn.execute(
            "DELETE FROM warns WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        await self.conn.commit()
        return cursor.rowcount

    # -------------------- Backups --------------------

    async def save_backup(
        self,
        guild_id: int,
        guild_name: str,
        created_by: int,
        reason: str,
        snapshot: Dict[str, Any],
    ) -> str:
        backup_id = uuid.uuid4().hex[:10].upper()
        created_at = _now_iso()
        roles_count = len(snapshot.get("roles", []))
        channels_count = len(snapshot.get("categories", [])) + len(
            snapshot.get("channels", [])
        )
        snapshot_json = json.dumps(snapshot, ensure_ascii=False)

        await self.conn.execute(
            """
            INSERT INTO backups (
                backup_id, guild_id, guild_name, created_by, reason,
                roles_count, channels_count, snapshot_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                backup_id,
                guild_id,
                guild_name,
                created_by,
                reason,
                roles_count,
                channels_count,
                snapshot_json,
                created_at,
            ),
        )
        await self.conn.commit()
        return backup_id

    async def list_backups(
        self, guild_id: int, limit: int = 20
    ) -> List[Dict[str, Any]]:
        async with self.conn.execute(
            """
            SELECT backup_id, guild_id, guild_name, created_by, reason,
                   roles_count, channels_count, created_at
            FROM backups
            WHERE guild_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (guild_id, limit),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def get_backup(
        self, guild_id: int, backup_id: str
    ) -> Optional[Dict[str, Any]]:
        async with self.conn.execute(
            "SELECT * FROM backups WHERE guild_id = ? AND UPPER(backup_id) = UPPER(?)",
            (guild_id, backup_id.strip()),
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return None
            data = dict(row)
            data["snapshot"] = json.loads(data["snapshot_json"])
            return data

    async def delete_backup(self, guild_id: int, backup_id: str) -> bool:
        cursor = await self.conn.execute(
            "DELETE FROM backups WHERE guild_id = ? AND UPPER(backup_id) = UPPER(?)",
            (guild_id, backup_id.strip()),
        )
        await self.conn.commit()
        return cursor.rowcount > 0
