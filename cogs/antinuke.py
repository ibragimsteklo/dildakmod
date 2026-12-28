import discord
from discord import app_commands
from discord.ext import commands
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Literal, Optional

from config import BOT_NAME
from utils.audit import send_audit_log

# Anti-nuke limits: (max_actions, window_seconds)
ANTINUKE_LIMITS = {
    "channel_delete": (3, 60),
    "channel_create": (5, 60),
    "role_delete": (3, 60),
    "role_create": (5, 60),
    "member_ban": (3, 60),
    "member_kick": (3, 60),
    "webhook_update": (3, 60),
}

ACTION_LABELS = {
    "channel_delete": "Массовое удаление каналов",
    "channel_create": "Массовое создание каналов",
    "role_delete": "Массовое удаление ролей",
    "role_create": "Массовое создание ролей",
    "member_ban": "Массовые баны",
    "member_kick": "Массовые кики",
    "webhook_update": "Спам вебхуками",
}


class AntiNukeCog(commands.Cog, name="Антикраш и Антирейд"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # tracker[(guild_id, user_id, action_key)] -> deque[timestamps]
        self.tracker: Dict[tuple, Deque[float]] = defaultdict(deque)
        # join_tracker[guild_id] -> deque[timestamps]
        self.join_tracker: Dict[int, Deque[float]] = defaultdict(deque)
        # raid_active_until[guild_id] -> timestamp
        self.raid_active_until: Dict[int, float] = {}

    async def _is_exempt(self, guild: discord.Guild, user_id: int) -> bool:
        if user_id == guild.owner_id or user_id == self.bot.user.id:
            return True
        return await self.bot.db.is_whitelisted(guild.id, user_id)

    async def _fetch_executor(
        self,
        guild: discord.Guild,
        audit_action: discord.AuditLogAction,
        target_id: Optional[int] = None,
    ) -> Optional[discord.abc.User]:
        try:
            async for entry in guild.audit_logs(limit=5, action=audit_action):
                if target_id is None or (entry.target and entry.target.id == target_id):
                    return entry.user
        except (discord.Forbidden, discord.HTTPException):
            pass
        return None

    async def _punish_nuker(
        self, guild: discord.Guild, user: discord.abc.User, action_key: str, count: int
    ) -> str:
        settings = await self.bot.db.get_guild_settings(guild.id)
        punishment = settings.get("antinuke_action", "ban")
        reason = f"[{BOT_NAME} Anti-Nuke] {ACTION_LABELS.get(action_key, action_key)} ({count} действий)"

        result = "Не удалось применить"
        member = guild.get_member(user.id)

        try:
            if punishment == "ban":
                await guild.ban(discord.Object(id=user.id), reason=reason)
                result = "🔨 Забанен"
            elif punishment == "kick" and member:
                await member.kick(reason=reason)
                result = "👢 Кикнут"
            elif punishment == "quarantine" and member:
                roles_to_remove = [
                    r for r in member.roles if not r.is_default() and not r.managed and r < guild.me.top_role
                ]
                await member.remove_roles(*roles_to_remove, reason=reason)
                result = f"🔒 Карантин (снято ролей: {len(roles_to_remove)})"
            else:
                await guild.ban(discord.Object(id=user.id), reason=reason)
                result = "🔨 Забанен"
        except discord.Forbidden:
            result = "Ошибка: недостаточно прав (проверьте позицию роли бота!)"
        except discord.HTTPException as e:
            result = f"Ошибка API: {e}"

        # Send critical alert to audit channel
        await send_audit_log(
            self.bot,
            guild,
            title="🚨🛡️ АНТИКРАШ СРАБОТАЛ!",
            description=f"Обнаружена попытка краша сервера от **{user}** (`{user.id}`).",
            color=discord.Color.dark_red(),
            fields=[
                ("Нарушение", f"{ACTION_LABELS.get(action_key, action_key)} ({count}x)", True),
                ("Принятые меры", result, True),
                ("Совет владельцу", "Используйте `/backup_list` и `/backup_restore` при необходимости.", False),
            ],
        )

        # Notify server owner in DM
        if guild.owner:
            try:
                await guild.owner.send(
                    f"🚨 **Антикраш {BOT_NAME}** сработал на сервере **{guild.name}**!\n"
                    f"• Нарушитель: **{user}** (`{user.id}`)\n"
                    f"• Причина: **{ACTION_LABELS.get(action_key, action_key)}** ({count} действий)\n"
                    f"• Мера: **{result}**"
                )
            except (discord.Forbidden, discord.HTTPException):
                pass

        return result

    async def _check_action(
        self,
        guild: discord.Guild,
        action_key: str,
        audit_action: discord.AuditLogAction,
        target_id: Optional[int] = None,
    ) -> None:
        settings = await self.bot.db.get_guild_settings(guild.id)
        if not settings.get("antinuke_enabled", 1):
            return

        executor = await self._fetch_executor(guild, audit_action, target_id)
        if not executor or await self._is_exempt(guild, executor.id):
            return

        max_actions, window_sec = ANTINUKE_LIMITS[action_key]
        now = time.monotonic()
        key = (guild.id, executor.id, action_key)
        dq = self.tracker[key]
        dq.append(now)

        while dq and now - dq[0] > window_sec:
            dq.popleft()

        if len(dq) >= max_actions:
            count = len(dq)
            dq.clear()
            await self._punish_nuker(guild, executor, action_key, count)

    # -------------------- Anti-Nuke Listeners --------------------

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        await self._check_action(
            channel.guild,
            "channel_delete",
            discord.AuditLogAction.channel_delete,
            channel.id,
        )

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        await self._check_action(
            channel.guild,
            "channel_create",
            discord.AuditLogAction.channel_create,
            channel.id,
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        await self._check_action(
            role.guild,
            "role_delete",
            discord.AuditLogAction.role_delete,
            role.id,
        )

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        await self._check_action(
            role.guild,
            "role_create",
            discord.AuditLogAction.role_create,
            role.id,
        )

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        await self._check_action(
            guild,
            "member_ban",
            discord.AuditLogAction.ban,
            user.id,
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        # Detect kick via audit log
        await self._check_action(
            member.guild,
            "member_kick",
            discord.AuditLogAction.kick,
            member.id,
        )

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel: discord.abc.GuildChannel):
        await self._check_action(
            channel.guild,
            "webhook_update",
            discord.AuditLogAction.webhook_create,
            None,
        )

    # -------------------- Anti-Raid Listener --------------------

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return  # Bots handled by AuditCog (auto-backup)

        guild = member.guild
        settings = await self.bot.db.get_guild_settings(guild.id)
        if not settings.get("antiraid_enabled", 1):
            return

        now = time.monotonic()
        max_joins = settings.get("antiraid_max_joins", 8)
        window_sec = settings.get("antiraid_window_sec", 10)

        dq = self.join_tracker[guild.id]
        dq.append(now)
        while dq and now - dq[0] > window_sec:
            dq.popleft()

        # If currently in active raid mode, kick incoming joiners
        if now < self.raid_active_until.get(guild.id, 0):
            try:
                await member.kick(reason=f"[{BOT_NAME} Anti-Raid] Активный режим защиты от рейда")
            except (discord.Forbidden, discord.HTTPException):
                pass
            return

        if len(dq) >= max_joins:
            # Activate 60s raid lockdown
            self.raid_active_until[guild.id] = now + 60
            await send_audit_log(
                self.bot,
                guild,
                title="🌊🚨 АНТИРЕЙД СРАБОТАЛ!",
                description=(
                    f"Зафиксировано **{len(dq)}** входов за {window_sec} сек.!\n"
                    f"Включён автоматический режим защиты на **60 секунд** (новые аккаунты кикаются)."
                ),
                color=discord.Color.dark_red(),
            )
            if guild.owner:
                try:
                    await guild.owner.send(
                        f"🚨 **Антирейд {BOT_NAME}** сработал на сервере **{guild.name}**! "
                        f"Массовый вход ({len(dq)} за {window_sec} сек.). Защита активна 60 сек."
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass
            try:
                await member.kick(reason=f"[{BOT_NAME} Anti-Raid] Массовый рейд")
            except (discord.Forbidden, discord.HTTPException):
                pass

    # -------------------- Slash Commands --------------------

    @app_commands.command(
        name="antinuke_toggle",
        description="Включить/выключить защиту от крашей (ТОЛЬКО владелец)",
    )
    @app_commands.describe(enabled="True — включено, False — выключено")
    @app_commands.guild_only()
    async def antinuke_toggle(self, interaction: discord.Interaction, enabled: bool):
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "🚫 Только **владелец сервера** может менять настройки антикраша.",
                ephemeral=True,
            )
            return
        await self.bot.db.set_antinuke_enabled(interaction.guild.id, enabled)
        await interaction.response.send_message(
            f"🛡️ Антикраш: **{'включён ✅' if enabled else 'выключен ❌'}**",
            ephemeral=True,
        )

    @app_commands.command(
        name="antiraid_toggle",
        description="Включить/выключить защиту от рейдов (ТОЛЬКО владелец)",
    )
    @app_commands.describe(enabled="True — включено, False — выключено")
    @app_commands.guild_only()
    async def antiraid_toggle(self, interaction: discord.Interaction, enabled: bool):
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "🚫 Только **владелец сервера** может менять настройки антирейда.",
                ephemeral=True,
            )
            return
        await self.bot.db.set_antiraid_enabled(interaction.guild.id, enabled)
        await interaction.response.send_message(
            f"🌊 Антирейд: **{'включён ✅' if enabled else 'выключен ❌'}**",
            ephemeral=True,
        )

    @app_commands.command(
        name="antinuke_action",
        description="Выбрать наказание при попытке краша (ТОЛЬКО владелец)",
    )
    @app_commands.describe(action="Мера наказания")
    @app_commands.guild_only()
    async def antinuke_action(
        self,
        interaction: discord.Interaction,
        action: Literal["ban", "kick", "quarantine"],
    ):
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "🚫 Только **владелец сервера** может менять меру наказания.",
                ephemeral=True,
            )
            return
        await self.bot.db.set_antinuke_action(interaction.guild.id, action)
        labels = {"ban": "Бан", "kick": "Кик", "quarantine": "Карантин (снятие ролей)"}
        await interaction.response.send_message(
            f"🛡️ Мера антикраша установлена: **{labels[action]}**", ephemeral=True
        )

    @app_commands.command(
        name="antinuke_status", description="Статус защиты антикраша и антирейда"
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def antinuke_status(self, interaction: discord.Interaction):
        settings = await self.bot.db.get_guild_settings(interaction.guild.id)
        wl = await self.bot.db.get_whitelist(interaction.guild.id)
        labels = {"ban": "Бан", "kick": "Кик", "quarantine": "Карантин"}

        embed = discord.Embed(
            title=f"🛡️ Защита сервера {interaction.guild.name}",
            color=discord.Color.blurple(),
        )
        embed.add_field(
            name="Антикраш",
            value="Включён ✅" if settings.get("antinuke_enabled", 1) else "Выключен ❌",
            inline=True,
        )
        embed.add_field(
            name="Мера антикраша",
            value=labels.get(settings.get("antinuke_action", "ban"), "Бан"),
            inline=True,
        )
        embed.add_field(
            name="Антирейд",
            value=(
                f"Включён ✅ ({settings.get('antiraid_max_joins', 8)} входов / {settings.get('antiraid_window_sec', 10)}с)"
                if settings.get("antiraid_enabled", 1)
                else "Выключен ❌"
            ),
            inline=False,
        )
        wl_text = ", ".join(f"<@{uid}>" for uid in wl) if wl else "Пусто"
        embed.add_field(name="Белый список (whitelist)", value=wl_text, inline=False)
        embed.set_footer(text=BOT_NAME)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="whitelist_add",
        description="Добавить пользователя/бота в белый список антикраша (ТОЛЬКО владелец)",
    )
    @app_commands.describe(user="Пользователь или бот")
    @app_commands.guild_only()
    async def whitelist_add(self, interaction: discord.Interaction, user: discord.User):
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "🚫 Только **владелец сервера** может управлять белым списком.",
                ephemeral=True,
            )
            return
        await self.bot.db.add_whitelist(interaction.guild.id, user.id)
        await interaction.response.send_message(
            f"✅ {user.mention} добавлен в белый список антикраша.", ephemeral=True
        )

    @app_commands.command(
        name="whitelist_remove",
        description="Удалить пользователя из белого списка антикраша (ТОЛЬКО владелец)",
    )
    @app_commands.describe(user="Пользователь или бот")
    @app_commands.guild_only()
    async def whitelist_remove(
        self, interaction: discord.Interaction, user: discord.User
    ):
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "🚫 Только **владелец сервера** может управлять белым списком.",
                ephemeral=True,
            )
            return
        removed = await self.bot.db.remove_whitelist(interaction.guild.id, user.id)
        if removed:
            await interaction.response.send_message(
                f"🗑️ {user.mention} удалён из белого списка.", ephemeral=True
            )
        else:
            await interaction.response.send_message(
                f"❌ {user.mention} не был в белом списке.", ephemeral=True
            )

    @app_commands.command(
        name="whitelist_list", description="Показать белый список антикраша"
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def whitelist_list(self, interaction: discord.Interaction):
        wl = await self.bot.db.get_whitelist(interaction.guild.id)
        if not wl:
            await interaction.response.send_message(
                "Белый список пуст (владелец сервера всегда в исключениях).",
                ephemeral=True,
            )
            return
        text = "\n".join(f"• <@{uid}> (`{uid}`)" for uid in wl)
        embed = discord.Embed(
            title="📋 Белый список антикраша",
            description=text,
            color=discord.Color.green(),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # -------------------- Lockdown Commands --------------------

    @app_commands.command(
        name="lockdown", description="Закрыть текущий канал для сообщений (@everyone)"
    )
    @app_commands.describe(reason="Причина блокировки")
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.guild_only()
    async def lockdown(
        self, interaction: discord.Interaction, reason: str = "Режим защиты"
    ):
        overwrite = interaction.channel.overwrites_for(interaction.guild.default_role)
        overwrite.send_messages = False
        await interaction.channel.set_permissions(
            interaction.guild.default_role,
            overwrite=overwrite,
            reason=f"[{BOT_NAME}] Lockdown: {reason}",
        )
        await interaction.response.send_message(
            f"🔒 Канал {interaction.channel.mention} закрыт. Причина: **{reason}**"
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🔒 Аудит: Канал закрыт (Lockdown)",
            description=f"{interaction.channel.mention} закрыт модератором {interaction.user.mention}.",
            color=discord.Color.red(),
            fields=[("Причина", reason, False)],
        )

    @app_commands.command(
        name="unlock", description="Открыть текущий канал для сообщений (@everyone)"
    )
    @app_commands.describe(reason="Причина разблокировки")
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.guild_only()
    async def unlock(
        self, interaction: discord.Interaction, reason: str = "Снятие защиты"
    ):
        overwrite = interaction.channel.overwrites_for(interaction.guild.default_role)
        overwrite.send_messages = None
        await interaction.channel.set_permissions(
            interaction.guild.default_role,
            overwrite=overwrite,
            reason=f"[{BOT_NAME}] Unlock: {reason}",
        )
        await interaction.response.send_message(
            f"🔓 Канал {interaction.channel.mention} открыт."
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🔓 Аудит: Канал открыт (Unlock)",
            description=f"{interaction.channel.mention} открыт модератором {interaction.user.mention}.",
            color=discord.Color.green(),
        )

    @app_commands.command(
        name="lockserver",
        description="Экстренно закрыть ВСЕ текстовые каналы (при рейде)",
    )
    @app_commands.describe(reason="Причина")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def lockserver(
        self, interaction: discord.Interaction, reason: str = "Экстренная блокировка"
    ):
        await interaction.response.defer(ephemeral=True)
        locked = 0
        for ch in interaction.guild.text_channels:
            try:
                ow = ch.overwrites_for(interaction.guild.default_role)
                ow.send_messages = False
                await ch.set_permissions(
                    interaction.guild.default_role,
                    overwrite=ow,
                    reason=f"[{BOT_NAME}] Server lockdown: {reason}",
                )
                locked += 1
            except (discord.Forbidden, discord.HTTPException):
                pass
        await interaction.followup.send(
            f"🔒 Экстренно закрыто **{locked}** текстовых каналов.", ephemeral=True
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🚨🔒 Аудит: Экстренная блокировка сервера",
            description=f"{interaction.user.mention} закрыл **{locked}** каналов.",
            color=discord.Color.dark_red(),
            fields=[("Причина", reason, False)],
        )

    @app_commands.command(
        name="unlockserver", description="Открыть ВСЕ текстовые каналы на сервере"
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def unlockserver(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        unlocked = 0
        for ch in interaction.guild.text_channels:
            try:
                ow = ch.overwrites_for(interaction.guild.default_role)
                ow.send_messages = None
                await ch.set_permissions(
                    interaction.guild.default_role,
                    overwrite=ow,
                    reason=f"[{BOT_NAME}] Server unlock",
                )
                unlocked += 1
            except (discord.Forbidden, discord.HTTPException):
                pass
        await interaction.followup.send(
            f"🔓 Открыто **{unlocked}** текстовых каналов.", ephemeral=True
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🔓 Аудит: Снята блокировка сервера",
            description=f"{interaction.user.mention} открыл **{unlocked}** каналов.",
            color=discord.Color.green(),
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(AntiNukeCog(bot))
