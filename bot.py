import asyncio
import discord
from discord.ext import commands
from cogs.reports import ReportPanelView
from config import COGS_DIR, BotConfig, DB_PATH, load_config
from database import Database
from utils import build_embed


class DildakModBot(commands.Bot):
    def __init__(self, cfg: BotConfig, db: Database) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.voice_states = True

        super().__init__(
            command_prefix=commands.when_mentioned_or(cfg.prefix),
            intents=intents,
            help_command=None,
        )
        self.cfg = cfg
        self.db = db

    async def setup_hook(self) -> None:
        self.add_view(ReportPanelView(self))

        for file_path in sorted(COGS_DIR.glob("*.py")):
            if file_path.name.startswith("_"):
                continue
            ext_name = f"cogs.{file_path.stem}"
            await self.load_extension(ext_name)

        if self.cfg.dev_guild_id:
            guild_obj = discord.Object(id=self.cfg.dev_guild_id)
            self.tree.copy_global_to(guild=guild_obj)
            await self.tree.sync(guild=guild_obj)

    async def on_ready(self) -> None:
        assert self.user is not None
        print(f"[DildakMod] Запущен как {self.user} (ID: {self.user.id})")
        for guild in self.guilds:
            self.db.ensure_guild(guild.id)

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.NoPrivateMessage):
            await ctx.send(
                embed=build_embed(
                    "❌ Только на сервере",
                    "Эта команда работает только в текстовых каналах серверов.",
                    discord.Color.red(),
                )
            )
        elif isinstance(error, commands.MissingPermissions):
            await ctx.send(
                embed=build_embed(
                    "❌ Недостаточно прав",
                    "У вас нет прав для выполнения этой команды.",
                    discord.Color.red(),
                )
            )
        elif isinstance(error, commands.BotMissingPermissions):
            perms = ", ".join(error.missing_permissions)
            await ctx.send(
                embed=build_embed(
                    "❌ Недостаточно прав у бота",
                    f"Боту не хватает прав: `{perms}`.",
                    discord.Color.red(),
                )
            )
        elif isinstance(error, commands.MemberNotFound):
            await ctx.send(
                embed=build_embed(
                    "❌ Участник не найден",
                    "Укажите @упоминание или корректный ID участника.",
                    discord.Color.red(),
                )
            )
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(
                embed=build_embed(
                    "❌ Не хватает аргументов",
                    f"Проверьте параметры команды. Напишите `{self.cfg.prefix}help`.",
                    discord.Color.red(),
                )
            )
        else:
            print(f"[DildakMod] Ошибка команды {ctx.command}: {error}")


async def _main() -> None:
    cfg = load_config()
    cfg.ensure_dirs()
    db = Database(DB_PATH)
    bot = DildakModBot(cfg=cfg, db=db)

    @bot.command(name="help")
    async def cmd_help(ctx: commands.Context) -> None:
        p = cfg.prefix
        embed = build_embed(
            "🛡️ Справка DildakMod",
            "Модульный бот модерации, защиты серверов, жалоб и воспроизведения аудио в ГС.",
            discord.Color.blurple(),
        )
        embed.add_field(
            name="🔨 Модерация",
            value=(
                f"`{p}kick @user [причина]` — исключить участника
"
                f"`{p}ban @user [причина]` — забанить участника
"
                f"`{p}unban <ID> [причина]` — разбанить по ID
"
                f"`{p}mute @user [минуты] [причина]` — тайм-аут / мут
"
                f"`{p}unmute @user` — снять мут
"
                f"`{p}clear <1-100>` — очистить сообщения"
            ),
            inline=False,
        )
        embed.add_field(
            name="⚠️ Предупреждения и жалобы",
            value=(
                f"`{p}warn @user [причина]` — выдать предупреждение
"
                f"`{p}warnings @user` — посмотреть предупреждения
"
                f"`{p}clearwarns @user` — очистить предупреждения
"
                f"`{p}report` — открыть форму жалобы
"
                f"`{p}reportpanel` — опубликовать панель жалоб с кнопкой"
            ),
            inline=False,
        )
        embed.add_field(
            name="🛡️ Защита, логи и бэкапы",
            value=(
                f"`{p}setup [#канал_логов] [#канал_жалоб]` — настройка каналов
"
                f"`{p}protection [spam|raid] [on|off]` — статус/переключение защиты
"
                f"`{p}whitelist @user` — белый список
"
                f"`{p}backup` — сохранить JSON-бэкап структуры сервера"
            ),
            inline=False,
        )
        embed.add_field(
            name="🎧 Голосовой канал (папка `music/`)",
            value=(
                f"`{p}join` — зайти в голосовой канал
"
                f"`{p}play <файл.mp3>` — проиграть файл из `music/`
"
                f"`{p}stop` — остановить воспроизведение
"
                f"`{p}leave` — выйти из голосового канала"
            ),
            inline=False,
        )
        await ctx.send(embed=embed)

    try:
        async with bot:
            await bot.start(cfg.token)
    finally:
        db.close()


if __name__ == "__main__":
    asyncio.run(_main())
