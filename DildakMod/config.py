import os
from dataclasses import dataclass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
DB_PATH = os.path.join(DATA_DIR, "dildakmod.db")

LOG_CHANNEL_NAME = "dildakmod-audit"
WINDOW_SECONDS = 10

ANTICRASH_LIMITS = {
    "channel_delete": 2,
    "channel_create": 3,
    "role_delete": 2,
    "role_create": 3,
    "ban": 3,
    "kick": 3,
    "webhook_create": 2,
}

DEFAULT_SPAM_MSG_COUNT = 5
DEFAULT_SPAM_TIME_WINDOW = 5
DEFAULT_MAX_MENTIONS = 5
DEFAULT_TIMEOUT_MINUTES = 10
DEFAULT_AUTO_BACKUP_HOURS = 6


@dataclass
class BotConfig:
    token: str
    prefix: str = "!"


def load_config() -> BotConfig:
    env_path = os.path.join(BASE_DIR, ".env")
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

    token = os.getenv("DISCORD_TOKEN", "").strip()
    prefix = os.getenv("BOT_PREFIX", "!").strip() or "!"
    return BotConfig(token=token, prefix=prefix)
