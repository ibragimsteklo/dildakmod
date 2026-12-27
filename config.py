from dataclasses import dataclass
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
BACKUPS_DIR = DATA_DIR / "backups"
MUSIC_DIR = BASE_DIR / "music"
COGS_DIR = BASE_DIR / "cogs"
DB_PATH = DATA_DIR / "dildakmod.db"


@dataclass(frozen=True)
class BotConfig:
    token: str
    prefix: str = "!"
    dev_guild_id: int | None = None
    spam_max_messages: int = 5
    spam_window_seconds: float = 6.0
    spam_mute_minutes: int = 5
    raid_max_joins: int = 6
    raid_window_seconds: float = 10.0
    raid_mute_minutes: int = 15
    max_warnings_auto_mute: int = 3
    auto_mute_on_max_warns_minutes: int = 60

    def ensure_dirs(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        MUSIC_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> BotConfig:
    token = os.getenv("DISCORD_TOKEN", "").strip()
    prefix = os.getenv("BOT_PREFIX", "!").strip() or "!"
    raw_guild_id = os.getenv("DEV_GUILD_ID", "").strip()

    dev_guild_id: int | None = None
    if raw_guild_id:
        try:
            dev_guild_id = int(raw_guild_id)
        except ValueError as exc:
            raise RuntimeError("DEV_GUILD_ID в .env должен быть целым числом.") from exc

    if not token or token in {"your_discord_bot_token_here", "ВАШ_ТОКЕН_БОТА"}:
        raise RuntimeError(
            "Укажите корректный DISCORD_TOKEN в файле .env (см. .env.example)."
        )

    return BotConfig(token=token, prefix=prefix, dev_guild_id=dev_guild_id)
