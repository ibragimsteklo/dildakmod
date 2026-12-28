import asyncio
import discord
from discord.ext import commands

from config import DISCORD_TOKEN, BOT_NAME, BOT_VERSION
from database import Database

EXTENSIONS = [
    "cogs.moderation",
    "cogs.backup",
    "cogs.audit",
    "cogs.antinuke",
    "cogs.music",
]


class DildakModBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.guilds = True
        intents.voice_states = True
        intents.moderation = True

        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None,
        )
        self.db = Database()

    async def setup_hook(self) -> None:
        await self.db.connect()
        print(f"[{BOT_NAME}] База данных SQLite подключена.")

        for ext in EXTENSIONS:
            try:
                await self.load_extension(ext)
                print(f"[{BOT_NAME}] Загружен модуль: {ext}")
            except Exception as e:
                print(f"[{BOT_NAME}] Ошибка загрузки {ext}: {e}")

        synced = await self.tree.sync()
        print(f"[{BOT_NAME}] Синхронизировано слэш-команд: {len(synced)}")

    async def on_ready(self) -> None:
        print(f"========================================")
        print(f"  {BOT_NAME} v{BOT_VERSION} запущен!")
        print(f"  Аккаунт: {self.user} ({self.user.id})")
        print(f"  Серверов: {len(self.guilds)}")
        print(f"========================================")

        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name="за порядком | /help",
            )
        )

    async def close(self) -> None:
        await self.db.close()
        await super().close()


bot = DildakModBot()


@bot.tree.command(name="help", description=f"Показать список команд бота {BOT_NAME}")
async def help_command(interaction: discord.Interaction):
    embed = discord.Embed(
        title=f"📖 Команды бота {BOT_NAME} v{BOT_VERSION}",
        description="Все команды работают через слэш (`/`).",
        color=discord.Color.blurple(),
    )
    embed.add_field(
        name="🔨 Модерация и варны",
        value=(
            "`/warn` `/warns` `/unwarn` `/clearwarns` `/warn_settings`\n"
            "`/kick` `/ban` `/unban` `/timeout` `/purge`"
        ),
        inline=False,
    )
    embed.add_field(
        name="💾 Бэкапы сервера (в БД)",
        value=(
            "`/backup_create` `/backup_list` `/backup_info`\n"
            "`/backup_restore` *(ТОЛЬКО владелец)* `/backup_delete` *(ТОЛЬКО владелец)*"
        ),
        inline=False,
    )
    embed.add_field(
        name="🛡️ Антикраш и Антирейд",
        value=(
            "`/antinuke_toggle` `/antiraid_toggle` `/antinuke_action` `/antinuke_status`\n"
            "`/whitelist_add` `/whitelist_remove` `/whitelist_list`\n"
            "`/lockdown` `/unlock` `/lockserver` `/unlockserver`"
        ),
        inline=False,
    )
    embed.add_field(
        name="📋 Аудит и авто-бэкап",
        value="`/audit_setup` `/audit_disable` `/audit_status` `/autobackup_toggle`",
        inline=False,
    )
    embed.add_field(
        name="🎵 Музыка (YouTube, SoundCloud и др.)",
        value=(
            "`/play` `/skip` `/pause` `/resume` `/stop`\n"
            "`/queue` `/nowplaying` `/volume` `/shuffle` `/leave`"
        ),
        inline=False,
    )
    embed.set_footer(text=f"{BOT_NAME} • Авто-бэкап при добавлении любых ботов включён по умолчанию")
    await interaction.response.send_message(embed=embed, ephemeral=True)


async def main():
    if not DISCORD_TOKEN:
        print(
            "❌ ОШИБКА: Не найден DISCORD_TOKEN! "
            "Скопируйте .env.example в .env и вставьте токен вашего бота."
        )
        return
    async with bot:
        await bot.start(DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
