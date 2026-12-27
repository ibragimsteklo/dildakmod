from collections import defaultdict, deque
from datetime import timedelta
import json
import time
import discord
from discord.ext import commands
from config import BACKUPS_DIR, BASE_DIR
from utils import build_embed, send_guild_log


class SecurityCog(commands.Cog, name="Security"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.user_messages: dict[tuple[int, int], deque[float]] = defaultdict(
            lambda: deque(maxlen=15)
        )
        self.recent_joins: dict[int, deque[float]] = defaultdict(
            lambda: deque(maxlen=30)
        )

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        guild = member.guild
        db = self.bot.db  # type: ignore[attr-defined]
        cfg = self.bot.cfg  # type: ignore[attr-defined]
        settings = db.get_settings(guild.id)
        now = time.monotonic()

        if settings["anti_raid"] and not db.is_whitelisted(guild.id, member.id):
            joins = self.recent_joins[guild.id]
            joins.append(now)
            recent = [t for t in joins if now - t <= cfg.raid_window_seconds]
            if len(recent) >= cfg.raid_max_joins:
                try:
                    await member.timeout(
                        timedelta(minutes=cfg.raid_mute_minutes),
                        reason="DildakMod Anti-Raid: массовый вход",
                    )
                except discord.HTTPException:
                    pass
                await send_guild_log(
                    self.bot,
                    guild,
                    build_embed(
                        "🚨 Anti-Raid активирован",
                        (
                            f"Зафиксирован всплеск входов ({len(recent)} за "
                            f"{cfg.raid_window_seconds:.0f} сек.). "
                            f"Участнику {member.mention} (`{member.id}`) выдан временный мут "
                            f"на **{cfg.raid_mute_minutes} мин.**"
                        ),
                        discord.Color.red(),
                    ),
                )

        await send_guild_log(
            self.bot,
            guild,
            build_embed(
                "📥 Вход на сервер",
                f"{member.mention} (`{member.id}`) присоединился к серверу.",
                discord.Color.green(),
            ),
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        await send_guild_log(
            self.bot,
            member.guild,
            build_embed(
                "📤 Выход с сервера",
                f"{member.mention} (`{member.id}`) покинул сервер.",
                discord.Color.light_grey(),
            ),
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild:
            return
        if not isinstance(message.author, discord.Member):
            return

        guild = message.guild
        member = message.author
        db = self.bot.db  # type: ignore[attr-defined]
        cfg = self.bot.cfg  # type: ignore[attr-defined]
        settings = db.get_settings(guild.id)

        exempt = member.guild_permissions.manage_messages or db.is_whitelisted(guild.id, member.id)
        if settings["anti_spam"] and not exempt:
            now = time.monotonic()
            queue = self.user_messages[(guild.id, member.id)]
            queue.append(now)
            recent_msgs = [t for t in queue if now - t <= cfg.spam_window_seconds]
            if len(recent_msgs) >= cfg.spam_max_messages:
                queue.clear()
                try:
                    await message.delete()
                except discord.HTTPException:
                    pass
                try:
                    await member.timeout(
                        timedelta(minutes=cfg.spam_mute_minutes),
                        reason="DildakMod Anti-Spam: флуд сообщениями",
                    )
                except discord.HTTPException:
                    pass

                try:
                    await message.channel.send(
                        f"🔇 {member.mention} получил мут на **{cfg.spam_mute_minutes} мин.** за спам.",
                        delete_after=8,
                    )
                except discord.HTTPException:
                    pass

                await send_guild_log(
                    self.bot,
                    guild,
                    build_embed(
                        "🛡️ Anti-Spam сработал",
                        (
                            f"**Участник:** {member.mention} (`{member.id}`)
"
                            f"**Канал:** {message.channel.mention}
"
                            f"**Действие:** мут на **{cfg.spam_mute_minutes} мин.**"
                        ),
                        discord.Color.red(),
                    ),
                )

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if not message.guild or message.author.bot:
            return
        content = message.content[:1000] if message.content else "*[пусто / вложение]*"
        await send_guild_log(
            self.bot,
            message.guild,
            build_embed(
                "🗑️ Удалено сообщение",
                (
                    f"**Автор:** {message.author.mention} (`{message.author.id}`)
"
                    f"**Канал:** {message.channel.mention}
"
                    f"**Содержимое:**
{content}"
                ),
                discord.Color.dark_grey(),
            ),
        )

    @commands.command(name="setup")
    @commands.guild_only()
    @commands.has_permissions(administrator=True)
    async def cmd_setup(
        self,
        ctx: commands.Context,
        log_channel: discord.TextChannel | None = None,
        report_channel: discord.TextChannel | None = None,
    ) -> None:
        assert ctx.guild is not None
        db = self.bot.db  # type: ignore[attr-defined]
        target_log = log_channel or ctx.channel
        target_report = report_channel or target_log

        db.set_channels(
            ctx.guild.id,
            target_log.id if isinstance(target_log, discord.TextChannel) else None,
            target_report.id if isinstance(target_report, discord.TextChannel) else None,
        )
        await ctx.send(
            embed=build_embed(
                "✅ Настройки сохранены",
                (
                    f"• **Канал аудита:** {target_log.mention}
"
                    f"• **Канал жалоб:** {target_report.mention}"
                ),
                discord.Color.green(),
            )
        )

    @commands.command(name="protection")
    @commands.guild_only()
    @commands.has_permissions(administrator=True)
    async def cmd_protection(
        self,
        ctx: commands.Context,
        feature: str | None = None,
        state: str | None = None,
    ) -> None:
        assert ctx.guild is not None
        db = self.bot.db  # type: ignore[attr-defined]
        mapping = {"on": True, "off": False, "1": True, "0": False}

        if feature and state and feature.lower() in {"spam", "raid"} and state.lower() in mapping:
            enabled = mapping[state.lower()]
            if feature.lower() == "spam":
                settings = db.set_protection(ctx.guild.id, anti_spam=enabled)
            else:
                settings = db.set_protection(ctx.guild.id, anti_raid=enabled)
        else:
            settings = db.get_settings(ctx.guild.id)

        spam_state = "ВКЛ ✅" if settings["anti_spam"] else "ВЫКЛ ❌"
        raid_state = "ВКЛ ✅" if settings["anti_raid"] else "ВЫКЛ ❌"
        await ctx.send(
            embed=build_embed(
                "🛡️ Состояние защиты",
                f"• **Anti-Spam:** {spam_state}
• **Anti-Raid:** {raid_state}",
                discord.Color.blurple(),
            )
        )

    @commands.command(name="whitelist")
    @commands.guild_only()
    @commands.has_permissions(administrator=True)
    async def cmd_whitelist(self, ctx: commands.Context, member: discord.Member) -> None:
        assert ctx.guild is not None
        db = self.bot.db  # type: ignore[attr-defined]
        added = db.toggle_whitelist(ctx.guild.id, member.id)
        msg = (
            f"{member.mention} (`{member.id}`) добавлен в белый список ✅"
            if added
            else f"{member.mention} (`{member.id}`) удалён из белого списка ❌"
        )
        await ctx.send(embed=build_embed("🛡️ Белый список", msg, discord.Color.teal()))

    @commands.command(name="backup")
    @commands.guild_only()
    @commands.has_permissions(administrator=True)
    async def cmd_backup(self, ctx: commands.Context) -> None:
        assert ctx.guild is not None
        guild = ctx.guild
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)

        snapshot = {
            "guild_id": guild.id,
            "guild_name": guild.name,
            "member_count": guild.member_count,
            "roles": [
                {
                    "id": role.id,
                    "name": role.name,
                    "position": role.position,
                    "permissions": role.permissions.value,
                }
                for role in reversed(guild.roles)
                if not role.is_default()
            ],
            "channels": [
                {
                    "id": ch.id,
                    "name": ch.name,
                    "type": str(ch.type),
                    "category": ch.category.name if ch.category else None,
                    "position": ch.position,
                }
                for ch in guild.channels
            ],
        }

        stamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
        file_path = BACKUPS_DIR / f"backup_{guild.id}_{stamp}.json"
        file_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

        await ctx.send(
            embed=build_embed(
                "💾 Бэкап сохранён",
                (
                    f"**Файл:** `{file_path.relative_to(BASE_DIR)}`
"
                    f"**Ролей:** {len(snapshot['roles'])} • **Каналов:** {len(snapshot['channels'])}"
                ),
                discord.Color.green(),
            )
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SecurityCog(bot))
