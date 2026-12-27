import asyncio
from datetime import timedelta
import discord
from discord.ext import commands
from utils import build_embed, check_target_hierarchy, send_guild_log


class ModerationCog(commands.Cog, name="Moderation"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.command(name="kick")
    @commands.guild_only()
    @commands.has_permissions(kick_members=True)
    @commands.bot_has_permissions(kick_members=True)
    async def cmd_kick(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "Причина не указана",
    ) -> None:
        ok, err = check_target_hierarchy(self.bot.user, ctx.author, ctx.guild, member)
        if not ok:
            await ctx.send(embed=build_embed("❌ Действие отклонено", err, discord.Color.red()))
            return

        await member.kick(reason=f"{reason} | Модератор: {ctx.author}")
        embed = build_embed(
            "👢 Участник исключён",
            (
                f"**Участник:** {member.mention} (`{member.id}`)
"
                f"**Модератор:** {ctx.author.mention}
"
                f"**Причина:** {reason}"
            ),
            discord.Color.orange(),
        )
        await ctx.send(embed=embed)
        if ctx.guild:
            await send_guild_log(self.bot, ctx.guild, embed)

    @commands.command(name="ban")
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def cmd_ban(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "Причина не указана",
    ) -> None:
        ok, err = check_target_hierarchy(self.bot.user, ctx.author, ctx.guild, member)
        if not ok:
            await ctx.send(embed=build_embed("❌ Действие отклонено", err, discord.Color.red()))
            return

        await member.ban(reason=f"{reason} | Модератор: {ctx.author}", delete_message_days=0)
        embed = build_embed(
            "🔨 Участник забанен",
            (
                f"**Участник:** {member.mention} (`{member.id}`)
"
                f"**Модератор:** {ctx.author.mention}
"
                f"**Причина:** {reason}"
            ),
            discord.Color.red(),
        )
        await ctx.send(embed=embed)
        if ctx.guild:
            await send_guild_log(self.bot, ctx.guild, embed)

    @commands.command(name="unban")
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def cmd_unban(
        self,
        ctx: commands.Context,
        user_id: int,
        *,
        reason: str = "Разбан по решению модератора",
    ) -> None:
        assert ctx.guild is not None
        try:
            user = await self.bot.fetch_user(user_id)
            await ctx.guild.unban(user, reason=f"{reason} | Модератор: {ctx.author}")
        except discord.NotFound:
            await ctx.send(
                embed=build_embed(
                    "❌ Бан не найден",
                    f"Активный бан для пользователя с ID `{user_id}` отсутствует.",
                    discord.Color.red(),
                )
            )
            return

        embed = build_embed(
            "🔓 Бан снят",
            (
                f"**Пользователь:** {user.mention} (`{user.id}`)
"
                f"**Модератор:** {ctx.author.mention}
"
                f"**Причина:** {reason}"
            ),
            discord.Color.green(),
        )
        await ctx.send(embed=embed)
        await send_guild_log(self.bot, ctx.guild, embed)

    @commands.command(name="mute")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def cmd_mute(
        self,
        ctx: commands.Context,
        member: discord.Member,
        minutes: int = 10,
        *,
        reason: str = "Нарушение правил сервера",
    ) -> None:
        if minutes < 1 or minutes > 40320:
            await ctx.send(
                embed=build_embed(
                    "❌ Неверная длительность",
                    "Укажите число минут от **1** до **40320** (максимум 28 дней).",
                    discord.Color.red(),
                )
            )
            return

        ok, err = check_target_hierarchy(self.bot.user, ctx.author, ctx.guild, member)
        if not ok:
            await ctx.send(embed=build_embed("❌ Действие отклонено", err, discord.Color.red()))
            return

        await member.timeout(
            timedelta(minutes=minutes),
            reason=f"{reason} | Модератор: {ctx.author}",
        )
        embed = build_embed(
            "🔇 Участник замучен",
            (
                f"**Участник:** {member.mention} (`{member.id}`)
"
                f"**Длительность:** {minutes} мин.
"
                f"**Модератор:** {ctx.author.mention}
"
                f"**Причина:** {reason}"
            ),
            discord.Color.gold(),
        )
        await ctx.send(embed=embed)
        if ctx.guild:
            await send_guild_log(self.bot, ctx.guild, embed)

    @commands.command(name="unmute")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def cmd_unmute(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "Мут снят модератором",
    ) -> None:
        await member.timeout(None, reason=f"{reason} | Модератор: {ctx.author}")
        embed = build_embed(
            "🔊 Мут снят",
            (
                f"**Участник:** {member.mention} (`{member.id}`)
"
                f"**Модератор:** {ctx.author.mention}"
            ),
            discord.Color.green(),
        )
        await ctx.send(embed=embed)
        if ctx.guild:
            await send_guild_log(self.bot, ctx.guild, embed)

    @commands.command(name="warn")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def cmd_warn(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "Нарушение правил сервера",
    ) -> None:
        assert ctx.guild is not None
        db = self.bot.db  # type: ignore[attr-defined]
        cfg = self.bot.cfg  # type: ignore[attr-defined]

        warn_id = db.add_warning(ctx.guild.id, member.id, ctx.author.id, reason)
        warns = db.get_warnings(ctx.guild.id, member.id)
        total = len(warns)

        auto_mute_note = ""
        if (
            total >= cfg.max_warnings_auto_mute
            and ctx.guild.me
            and ctx.guild.me.guild_permissions.moderate_members
            and member.top_role < ctx.guild.me.top_role
        ):
            try:
                await member.timeout(
                    timedelta(minutes=cfg.auto_mute_on_max_warns_minutes),
                    reason=f"Достигнут лимит предупреждений ({total})",
                )
                auto_mute_note = (
                    f"
⏳ Выдан авто-мут на **{cfg.auto_mute_on_max_warns_minutes} мин.** "
                    f"за достижение {total} предупреждений."
                )
            except discord.HTTPException:
                pass

        embed = build_embed(
            f"⚠️ Предупреждение #{warn_id}",
            (
                f"**Участник:** {member.mention} (`{member.id}`)
"
                f"**Всего предупреждений:** {total}
"
                f"**Модератор:** {ctx.author.mention}
"
                f"**Причина:** {reason}"
                f"{auto_mute_note}"
            ),
            discord.Color.yellow(),
        )
        await ctx.send(embed=embed)
        await send_guild_log(self.bot, ctx.guild, embed)

    @commands.command(name="warnings")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def cmd_warnings(self, ctx: commands.Context, member: discord.Member) -> None:
        assert ctx.guild is not None
        db = self.bot.db  # type: ignore[attr-defined]
        rows = db.get_warnings(ctx.guild.id, member.id)
        if not rows:
            await ctx.send(
                embed=build_embed(
                    "📋 Предупреждения",
                    f"У {member.mention} нет предупреждений.",
                    discord.Color.blurple(),
                )
            )
            return

        lines = [
            f"**#{r['id']}** — {r['reason']} *({r['created_at']}, <@{r['moderator_id']}>)*"
            for r in rows[:15]
        ]
        await ctx.send(
            embed=build_embed(
                f"📋 Предупреждения {member.display_name} ({len(rows)})",
                "
".join(lines),
                discord.Color.yellow(),
            )
        )

    @commands.command(name="clearwarns")
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def cmd_clearwarns(self, ctx: commands.Context, member: discord.Member) -> None:
        assert ctx.guild is not None
        db = self.bot.db  # type: ignore[attr-defined]
        removed = db.clear_warnings(ctx.guild.id, member.id)
        await ctx.send(
            embed=build_embed(
                "🧹 Предупреждения очищены",
                f"Удалено предупреждений для {member.mention}: **{removed}**.",
                discord.Color.green(),
            )
        )

    @commands.command(name="clear", aliases=["purge"])
    @commands.guild_only()
    @commands.has_permissions(manage_messages=True)
    @commands.bot_has_permissions(manage_messages=True)
    async def cmd_clear(self, ctx: commands.Context, amount: int = 10) -> None:
        if amount < 1 or amount > 100:
            await ctx.send(
                embed=build_embed(
                    "❌ Неверное количество",
                    "Укажите число сообщений от **1** до **100**.",
                    discord.Color.red(),
                )
            )
            return
        assert isinstance(ctx.channel, discord.TextChannel)
        deleted = await ctx.channel.purge(limit=amount + 1)
        notice = await ctx.send(
            embed=build_embed(
                "🧹 Сообщения удалены",
                f"Очищено сообщений: **{max(len(deleted) - 1, 0)}**.",
                discord.Color.green(),
            )
        )
        await asyncio.sleep(4)
        try:
            await notice.delete()
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ModerationCog(bot))
