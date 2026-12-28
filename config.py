import os
from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
DB_PATH = os.getenv("DB_PATH", "data/dildakmod.db")
BOT_NAME = "ДилдакМод"
BOT_VERSION = "1.0.0"

# Default warn auto-punishment thresholds
DEFAULT_WARN_MUTE = 3
DEFAULT_WARN_KICK = 5
DEFAULT_WARN_BAN = 7
