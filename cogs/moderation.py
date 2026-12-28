import discord
from discord import app_commands
from discord.ext import commands
from datetime import timedelta
from typing import Optional

from config import BOT_NAME
from utils.audit import send_audit_log


class ModerationCog(commands.Cog, name="Модерация"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # -------------------- Warns --------------------

    @app_commands.command(name="warn", description="Выдать предупреждение (варн) участнику")
    @app_commands.describe(user="Участник", reason="Причина предупреждения")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def warn(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        reason: str = "Причина не указана",
    ):
        if user.bot:
            await interaction.response.send_message(
                "❌ Нельзя выдать варн боту.", ephemeral=True
            )
            return
        if user.id == interaction.user.id:
            await interaction.response.send_message(
                "❌ Нельзя выдать варн самому себе.", ephemeral=True
            )
            return
        if user.id == interaction.guild.owner_id:
            await interaction.response.send_message(
                "❌ Нельзя выдать варн владельцу сервера.", ephemeral=True
            )
            return
        if (
            interaction.user.id != interaction.guild.owner_id
            and user.top_role >= interaction.user.top_role
        ):
            await interaction.response.send_message(
                "❌ Вы не можете выдать варн участнику с ролью выше или равной вашей.",
                ephemeral=True,
            )
            return

        result = await self.bot.db.add_warn(
            interaction.guild.id, user.id, interaction.user.id, reason
        )
        warn_id = result["id"]
        total = result["total"]

        settings = await self.bot.db.get_guild_settings(interaction.guild.id)
        mute_at = settings.get("warn_mute_threshold", 3)
        kick_at = settings.get("warn_kick_threshold", 5)
        ban_at = settings.get("warn_ban_threshold", 7)

        auto_action = "Нет"

        try:
            if ban_at > 0 and total >= ban_at:
                await user.ban(
                    reason=f"[{BOT_NAME}] Автобан: достигнуто {total} варнов"
                )
                auto_action = f"Автобан (порог: {ban_at} варнов)"
            elif kick_at > 0 and total >= kick_at:
                await user.kick(
                    reason=f"[{BOT_NAME}] Автокик: достигнуто {total} варнов"
                )
                auto_action = f"Автокик (порог: {kick_at} варнов)"
            elif mute_at > 0 and total >= mute_at:
                await user.timeout(
                    timedelta(hours=1),
                    reason=f"[{BOT_NAME}] Автомут на 1 час: достигнуто {total} варнов",
                )
                auto_action = f"Тайм-аут на 1 час (порог: {mute_at} варнов)"
        except discord.Forbidden:
            auto_action = "Не удалось применить (недостаточно прав у бота)"
        except discord.HTTPException:
            auto_action = "Ошибка Discord API при автонаказании"

        # Try DMing user
        try:
            dm_embed = discord.Embed(
                title=f"⚠️ Вы получили предупреждение на сервере {interaction.guild.name}",
                color=discord.Color.orange(),
            )
            dm_embed.add_field(name="ID варна", value=f"`#{warn_id}`", inline=True)
            dm_embed.add_field(name="Всего варнов", value=f"`{total}`", inline=True)
            dm_embed.add_field(name="Причина", value=reason, inline=False)
            if auto_action != "Нет":
                dm_embed.add_field(name="Автонаказание", value=auto_action, inline=False)
            dm_embed.set_footer(text=BOT_NAME)
            await user.send(embed=dm_embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

        embed = discord.Embed(
            title="⚠️ Выдано предупреждение",
            color=discord.Color.orange(),
        )
        embed.add_field(name="Участник", value=f"{user.mention} (`{user.id}`)", inline=True)
        embed.add_field(name="Модератор", value=interaction.user.mention, inline=True)
        embed.add_field(name="ID варна / Всего", value=f"`#{warn_id}` / `{total}`", inline=True)
        embed.add_field(name="Причина", value=reason, inline=False)
        if auto_action != "Нет":
            embed.add_field(name="Автонаказание", value=auto_action, inline=False)
        embed.set_footer(text=BOT_NAME)

        await interaction.response.send_message(embed=embed)

        await send_audit_log(
            self.bot,
            interaction.guild,
            title="⚠️ Аудит: Выдан варн",
            description=f"Участнику {user.mention} выдано предупреждение.",
            color=discord.Color.orange(),
            fields=[
                ("Участник", f"{user} (`{user.id}`)", True),
                ("Модератор", f"{interaction.user} (`{interaction.user.id}`)", True),
                ("ID / Всего варнов", f"`#{warn_id}` / `{total}`", True),
                ("Причина", reason, False),
                ("Автонаказание", auto_action, False),
            ],
            thumbnail_url=user.display_avatar.url,
        )

    @app_commands.command(name="warns", description="Посмотреть список варнов участника")
    @app_commands.describe(user="Участник")
    @app_commands.guild_only()
    async def warns(self, interaction: discord.Interaction, user: discord.Member):
        rows = await self.bot.db.get_warns(interaction.guild.id, user.id)
        if not rows:
            await interaction.response.send_message(
                f"✅ У {user.mention} нет предупреждений.", ephemeral=True
            )
            return

        embed = discord.Embed(
            title=f"📋 Варны пользователя {user.display_name} ({len(rows)})",
            color=discord.Color.gold(),
        )
        embed.set_thumbnail(url=user.display_avatar.url)

        for r in rows[:15]:
            embed.add_field(
                name=f"Варн #{r['id']} • {r['created_at']}",
                value=f"**Модератор:** <@{r['moderator_id']}>\n**Причина:** {r['reason']}",
                inline=False,
            )

        if len(rows) > 15:
            embed.set_footer(text=f"{BOT_NAME} • Показаны последние 15 из {len(rows)} варнов")
        else:
            embed.set_footer(text=BOT_NAME)

        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="unwarn", description="Удалить конкретный варн по ID")
    @app_commands.describe(warn_id="ID предупреждения (например, 12)")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def unwarn(self, interaction: discord.Interaction, warn_id: int):
        removed = await self.bot.db.remove_warn(interaction.guild.id, warn_id)
        if not removed:
            await interaction.response.send_message(
                f"❌ Варн `#{warn_id}` не найден на этом сервере.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"✅ Варн `#{warn_id}` у пользователя <@{removed['user_id']}> удалён."
        )

        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🗑️ Аудит: Снят варн",
            description=f"Модератор {interaction.user.mention} снял предупреждение `#{warn_id}`.",
            color=discord.Color.green(),
            fields=[
                ("Пользователь", f"<@{removed['user_id']}> (`{removed['user_id']}`)", True),
                ("Модератор", f"{interaction.user} (`{interaction.user.id}`)", True),
                ("Старая причина", removed["reason"], False),
            ],
        )

    @app_commands.command(name="clearwarns", description="Очистить все варны участника")
    @app_commands.describe(user="Участник")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def clearwarns(self, interaction: discord.Interaction, user: discord.Member):
        count = await self.bot.db.clear_warns(interaction.guild.id, user.id)
        await interaction.response.send_message(
            f"✅ Очищено **{count}** варнов у {user.mention}."
        )

        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🧹 Аудит: Очистка варнов",
            description=f"Все варны участника {user.mention} были очищены.",
            color=discord.Color.green(),
            fields=[
                ("Участник", f"{user} (`{user.id}`)", True),
                ("Модератор", f"{interaction.user} (`{interaction.user.id}`)", True),
                ("Удалено варнов", str(count), True),
            ],
        )

    @app_commands.command(
        name="warn_settings",
        description="Настроить пороги автонаказаний за варны (0 — отключить)",
    )
    @app_commands.describe(
        mute_at="Количество варнов для тайм-аута на 1 час",
        kick_at="Количество варнов для кика",
        ban_at="Количество варнов для бана",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def warn_settings(
        self,
        interaction: discord.Interaction,
        mute_at: int = 3,
        kick_at: int = 5,
        ban_at: int = 7,
    ):
        if mute_at < 0 or kick_at < 0 or ban_at < 0:
            await interaction.response.send_message(
                "❌ Пороги не могут быть отрицательными.", ephemeral=True
            )
            return

        await self.bot.db.set_warn_thresholds(
            interaction.guild.id, mute_at, kick_at, ban_at
        )
        await interaction.response.send_message(
            f"✅ Пороги автонаказаний обновлены:\n"
            f"• Тайм-аут (1ч): **{mute_at if mute_at else 'выкл'}**\n"
            f"• Кик: **{kick_at if kick_at else 'выкл'}**\n"
            f"• Бан: **{ban_at if ban_at else 'выкл'}**",
            ephemeral=True,
        )

    # -------------------- Basic Moderation --------------------

    @app_commands.command(name="kick", description="Кикнуть участника с сервера")
    @app_commands.describe(user="Участник", reason="Причина кика")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.guild_only()
    async def kick(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        reason: str = "Причина не указана",
    ):
        if user.id == interaction.guild.owner_id:
            await interaction.response.send_message(
                "❌ Нельзя кикнуть владельца сервера.", ephemeral=True
            )
            return
        try:
            await user.kick(reason=f"[{interaction.user}] {reason}")
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Недостаточно прав для кика этого участника.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"👢 {user.mention} был кикнут. Причина: **{reason}**"
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="👢 Аудит: Кик участника",
            description=f"{user.mention} исключён с сервера.",
            color=discord.Color.orange(),
            fields=[
                ("Участник", f"{user} (`{user.id}`)", True),
                ("Модератор", f"{interaction.user} (`{interaction.user.id}`)", True),
                ("Причина", reason, False),
            ],
        )

    @app_commands.command(name="ban", description="Забанить участника")
    @app_commands.describe(
        user="Участник",
        reason="Причина бана",
        delete_days="Удалить сообщения за N дней (0-7)",
    )
    @app_commands.default_permissions(ban_members=True)
    @app_commands.guild_only()
    async def ban(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        reason: str = "Причина не указана",
        delete_days: app_commands.Range[int, 0, 7] = 0,
    ):
        if user.id == interaction.guild.owner_id:
            await interaction.response.send_message(
                "❌ Нельзя забанить владельца сервера.", ephemeral=True
            )
            return
        try:
            await user.ban(
                reason=f"[{interaction.user}] {reason}",
                delete_message_seconds=delete_days * 86400,
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Недостаточно прав для бана этого участника.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"🔨 {user.mention} был забанен. Причина: **{reason}**"
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🔨 Аудит: Бан участника",
            description=f"{user.mention} заблокирован на сервере.",
            color=discord.Color.red(),
            fields=[
                ("Участник", f"{user} (`{user.id}`)", True),
                ("Модератор", f"{interaction.user} (`{interaction.user.id}`)", True),
                ("Причина", reason, False),
            ],
        )

    @app_commands.command(name="unban", description="Разбанить пользователя по ID")
    @app_commands.describe(user_id="ID пользователя", reason="Причина разбана")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.guild_only()
    async def unban(
        self,
        interaction: discord.Interaction,
        user_id: str,
        reason: str = "Причина не указана",
    ):
        try:
            uid = int(user_id.strip())
            user_obj = discord.Object(id=uid)
            await interaction.guild.unban(
                user_obj, reason=f"[{interaction.user}] {reason}"
            )
        except ValueError:
            await interaction.response.send_message(
                "❌ Укажите корректный числовой ID пользователя.", ephemeral=True
            )
            return
        except discord.NotFound:
            await interaction.response.send_message(
                "❌ Пользователь не найден в списке банов.", ephemeral=True
            )
            return
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Недостаточно прав для разбана.", ephemeral=True
            )
            return

        await interaction.response.send_message(f"✅ Пользователь `{uid}` разбанен.")
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="✅ Аудит: Разбан",
            description=f"Пользователь `{uid}` разблокирован.",
            color=discord.Color.green(),
            fields=[
                ("Модератор", f"{interaction.user} (`{interaction.user.id}`)", True),
                ("Причина", reason, False),
            ],
        )

    @app_commands.command(name="timeout", description="Выдать тайм-аут (мут) участнику")
    @app_commands.describe(
        user="Участник",
        minutes="Длительность в минутах",
        reason="Причина",
    )
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def timeout(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        minutes: app_commands.Range[int, 1, 40320],
        reason: str = "Причина не указана",
    ):
        try:
            await user.timeout(
                timedelta(minutes=minutes),
                reason=f"[{interaction.user}] {reason}",
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Недостаточно прав для тайм-аута.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"🔇 {user.mention} получил тайм-аут на **{minutes} мин.** Причина: **{reason}**"
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🔇 Аудит: Тайм-аут",
            description=f"Участнику {user.mention} выдан тайм-аут на {minutes} мин.",
            color=discord.Color.orange(),
            fields=[
                ("Участник", f"{user} (`{user.id}`)", True),
                ("Модератор", f"{interaction.user} (`{interaction.user.id}`)", True),
                ("Причина", reason, False),
            ],
        )

    @app_commands.command(name="purge", description="Удалить последние сообщения в канале")
    @app_commands.describe(amount="Количество сообщений (1-100)")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    async def purge(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, 100],
    ):
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=amount)
        await interaction.followup.send(
            f"🧹 Удалено **{len(deleted)}** сообщений.", ephemeral=True
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🧹 Аудит: Очистка сообщений",
            description=f"В канале {interaction.channel.mention} удалено **{len(deleted)}** сообщений.",
            color=discord.Color.blue(),
            fields=[
                ("Модератор", f"{interaction.user} (`{interaction.user.id}`)", True),
                ("Канал", interaction.channel.mention, True),
            ],
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(ModerationCog(bot))
