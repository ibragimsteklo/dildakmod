import discord
from discord import app_commands
from discord.ext import commands
import asyncio
from typing import Dict, Any, List, Optional

from config import BOT_NAME
from utils.audit import send_audit_log


def _serialize_overwrites(
    channel: discord.abc.GuildChannel,
) -> List[Dict[str, Any]]:
    data = []
    for target, overwrite in channel.overwrites.items():
        if isinstance(target, discord.Role):
            allow, deny = overwrite.pair()
            data.append(
                {
                    "type": "role",
                    "name": target.name,
                    "is_everyone": target.is_default(),
                    "allow": allow.value,
                    "deny": deny.value,
                }
            )
    return data


async def create_guild_backup(
    bot: commands.Bot,
    guild: discord.Guild,
    created_by: int,
    reason: str = "Ручной бэкап",
) -> Dict[str, Any]:
    """Creates a JSON snapshot of the guild and saves it to the SQLite database."""
    roles_data = []
    for role in sorted(guild.roles, key=lambda r: r.position):
        if role.is_default() or role.managed:
            continue
        roles_data.append(
            {
                "name": role.name,
                "color": role.color.value,
                "hoist": role.hoist,
                "mentionable": role.mentionable,
                "permissions": role.permissions.value,
                "position": role.position,
            }
        )

    categories_data = []
    for cat in sorted(guild.categories, key=lambda c: c.position):
        categories_data.append(
            {
                "name": cat.name,
                "position": cat.position,
                "overwrites": _serialize_overwrites(cat),
            }
        )

    channels_data = []
    for ch in sorted(guild.channels, key=lambda c: c.position):
        if isinstance(ch, discord.CategoryChannel):
            continue
        item: Dict[str, Any] = {
            "name": ch.name,
            "type": str(ch.type),
            "position": ch.position,
            "category": ch.category.name if ch.category else None,
            "overwrites": _serialize_overwrites(ch),
        }
        if isinstance(ch, discord.TextChannel):
            item["topic"] = ch.topic
            item["nsfw"] = ch.nsfw
            item["slowmode_delay"] = ch.slowmode_delay
        elif isinstance(ch, discord.VoiceChannel):
            item["bitrate"] = ch.bitrate
            item["user_limit"] = ch.user_limit
        elif isinstance(ch, discord.StageChannel):
            item["topic"] = ch.topic
            item["user_limit"] = ch.user_limit
        channels_data.append(item)

    snapshot = {
        "guild": {
            "name": guild.name,
            "description": guild.description,
            "verification_level": guild.verification_level.value,
            "afk_timeout": guild.afk_timeout,
        },
        "roles": roles_data,
        "categories": categories_data,
        "channels": channels_data,
    }

    backup_id = await bot.db.save_backup(
        guild_id=guild.id,
        guild_name=guild.name,
        created_by=created_by,
        reason=reason,
        snapshot=snapshot,
    )

    return {
        "backup_id": backup_id,
        "roles_count": len(roles_data),
        "categories_count": len(categories_data),
        "channels_count": len(channels_data),
    }


def _build_overwrites(
    guild: discord.Guild,
    raw_overwrites: List[Dict[str, Any]],
    role_map: Dict[str, discord.Role],
) -> Dict[discord.Role, discord.PermissionOverwrite]:
    overwrites: Dict[discord.Role, discord.PermissionOverwrite] = {}
    for ow in raw_overwrites:
        if ow.get("type") != "role":
            continue
        if ow.get("is_everyone"):
            target_role = guild.default_role
        else:
            target_role = role_map.get(ow.get("name", ""))
        if not target_role:
            continue
        allow = discord.Permissions(ow.get("allow", 0))
        deny = discord.Permissions(ow.get("deny", 0))
        overwrites[target_role] = discord.PermissionOverwrite.from_pair(allow, deny)
    return overwrites


async def _restore_guild_from_snapshot(
    guild: discord.Guild, snapshot: Dict[str, Any]
) -> Dict[str, int]:
    """Restores guild name, roles, categories, and channels from a snapshot."""
    stats = {"roles": 0, "categories": 0, "channels": 0, "errors": 0}

    # 1. Restore basic server name
    guild_info = snapshot.get("guild", {})
    if guild_info.get("name"):
        try:
            await guild.edit(
                name=guild_info["name"],
                reason=f"[{BOT_NAME}] Восстановление из бэкапа владельцем",
            )
        except (discord.Forbidden, discord.HTTPException):
            stats["errors"] += 1

    # 2. Delete existing channels
    for ch in list(guild.channels):
        try:
            await ch.delete(reason=f"[{BOT_NAME}] Восстановление из бэкапа")
            await asyncio.sleep(0.15)
        except (discord.Forbidden, discord.HTTPException):
            stats["errors"] += 1

    # 3. Delete existing non-default, non-managed roles
    for role in list(guild.roles):
        if role.is_default() or role.managed:
            continue
        if role >= guild.me.top_role:
            continue
        try:
            await role.delete(reason=f"[{BOT_NAME}] Восстановление из бэкапа")
            await asyncio.sleep(0.15)
        except (discord.Forbidden, discord.HTTPException):
            stats["errors"] += 1

    # 4. Recreate roles (from lowest to highest position)
    role_map: Dict[str, discord.Role] = {}
    for r_data in sorted(snapshot.get("roles", []), key=lambda r: r.get("position", 0)):
        try:
            new_role = await guild.create_role(
                name=r_data["name"],
                color=discord.Color(r_data.get("color", 0)),
                hoist=r_data.get("hoist", False),
                mentionable=r_data.get("mentionable", False),
                permissions=discord.Permissions(r_data.get("permissions", 0)),
                reason=f"[{BOT_NAME}] Восстановление из бэкапа",
            )
            role_map[r_data["name"]] = new_role
            stats["roles"] += 1
            await asyncio.sleep(0.15)
        except (discord.Forbidden, discord.HTTPException):
            stats["errors"] += 1

    # 5. Recreate categories
    cat_map: Dict[str, discord.CategoryChannel] = {}
    for c_data in sorted(
        snapshot.get("categories", []), key=lambda c: c.get("position", 0)
    ):
        try:
            overwrites = _build_overwrites(
                guild, c_data.get("overwrites", []), role_map
            )
            new_cat = await guild.create_category(
                name=c_data["name"],
                overwrites=overwrites,
                reason=f"[{BOT_NAME}] Восстановление из бэкапа",
            )
            cat_map[c_data["name"]] = new_cat
            stats["categories"] += 1
            await asyncio.sleep(0.15)
        except (discord.Forbidden, discord.HTTPException):
            stats["errors"] += 1

    # 6. Recreate channels
    for ch_data in sorted(
        snapshot.get("channels", []), key=lambda c: c.get("position", 0)
    ):
        ch_type = ch_data.get("type", "text")
        category = cat_map.get(ch_data.get("category")) if ch_data.get("category") else None
        overwrites = _build_overwrites(
            guild, ch_data.get("overwrites", []), role_map
        )
        try:
            if ch_type == "voice":
                await guild.create_voice_channel(
                    name=ch_data["name"],
                    category=category,
                    overwrites=overwrites,
                    bitrate=min(ch_data.get("bitrate", 64000), guild.bitrate_limit),
                    user_limit=ch_data.get("user_limit", 0),
                    reason=f"[{BOT_NAME}] Восстановление из бэкапа",
                )
            elif ch_type == "stage_voice":
                await guild.create_stage_channel(
                    name=ch_data["name"],
                    category=category,
                    overwrites=overwrites,
                    topic=ch_data.get("topic"),
                    reason=f"[{BOT_NAME}] Восстановление из бэкапа",
                )
            else:
                await guild.create_text_channel(
                    name=ch_data["name"],
                    category=category,
                    overwrites=overwrites,
                    topic=ch_data.get("topic"),
                    nsfw=ch_data.get("nsfw", False),
                    slowmode_delay=ch_data.get("slowmode_delay", 0),
                    reason=f"[{BOT_NAME}] Восстановление из бэкапа",
                )
            stats["channels"] += 1
            await asyncio.sleep(0.15)
        except (discord.Forbidden, discord.HTTPException):
            stats["errors"] += 1

    return stats


class ConfirmRestoreView(discord.ui.View):
    def __init__(self, bot: commands.Bot, backup: Dict[str, Any]):
        super().__init__(timeout=60)
        self.bot = bot
        self.backup = backup
        self.executed = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "🚫 **Только владелец сервера** может подтвердить или отменить восстановление!",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(
        label="✅ Подтвердить восстановление", style=discord.ButtonStyle.danger
    )
    async def confirm(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if self.executed:
            return
        self.executed = True
        for child in self.children:
            child.disabled = True

        await interaction.response.edit_message(
            content=f"⏳ Восстанавливаю сервер из бэкапа **`{self.backup['backup_id']}`**... Это может занять некоторое время.",
            view=self,
        )

        # Notify owner in DM as channels will be wiped during restore
        stats = await _restore_guild_from_snapshot(
            interaction.guild, self.backup["snapshot"]
        )

        summary = (
            f"✅ Сервер **{interaction.guild.name}** восстановлен из бэкапа **`{self.backup['backup_id']}`**!\n"
            f"• Ролей создано: **{stats['roles']}**\n"
            f"• Категорий создано: **{stats['categories']}**\n"
            f"• Каналов создано: **{stats['channels']}**\n"
            f"• Ошибок прав/API: **{stats['errors']}**"
        )
        try:
            await interaction.user.send(summary)
        except (discord.Forbidden, discord.HTTPException):
            pass

        await send_audit_log(
            self.bot,
            interaction.guild,
            title="♻️ Аудит: Сервер восстановлен из бэкапа",
            description=summary,
            color=discord.Color.green(),
        )

    @discord.ui.button(label="❌ Отмена", style=discord.ButtonStyle.secondary)
    async def cancel(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        self.executed = True
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content="❎ Восстановление из бэкапа отменено.", view=self
        )


class BackupCog(commands.Cog, name="Бэкапы"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="backup_create", description="Создать бэкап сервера в базе данных"
    )
    @app_commands.describe(reason="Причина или заметка к бэкапу")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def backup_create(
        self, interaction: discord.Interaction, reason: str = "Ручной бэкап"
    ):
        await interaction.response.defer(ephemeral=True)
        info = await create_guild_backup(
            self.bot, interaction.guild, interaction.user.id, reason
        )

        embed = discord.Embed(
            title="💾 Бэкап успешно создан!",
            color=discord.Color.green(),
        )
        embed.add_field(name="ID бэкапа", value=f"`{info['backup_id']}`", inline=True)
        embed.add_field(name="Ролей", value=str(info["roles_count"]), inline=True)
        embed.add_field(
            name="Категорий / Каналов",
            value=f"{info['categories_count']} / {info['channels_count']}",
            inline=True,
        )
        embed.add_field(name="Причина", value=reason, inline=False)
        embed.set_footer(
            text=f"{BOT_NAME} • Восстанавливать может ТОЛЬКО владелец сервера"
        )

        await interaction.followup.send(embed=embed, ephemeral=True)

        await send_audit_log(
            self.bot,
            interaction.guild,
            title="💾 Аудит: Создан бэкап сервера",
            description=f"Бэкап **`{info['backup_id']}`** сохранён в базу данных.",
            color=discord.Color.blue(),
            fields=[
                ("Инициатор", f"{interaction.user} (`{interaction.user.id}`)", True),
                ("Ролей / Категорий / Каналов", f"{info['roles_count']} / {info['categories_count']} / {info['channels_count']}", True),
                ("Причина", reason, False),
            ],
        )

    @app_commands.command(
        name="backup_list", description="Показать список бэкапов этого сервера"
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def backup_list(self, interaction: discord.Interaction):
        backups = await self.bot.db.list_backups(interaction.guild.id, limit=15)
        if not backups:
            await interaction.response.send_message(
                "📭 Для этого сервера ещё нет сохранённых бэкапов.", ephemeral=True
            )
            return

        embed = discord.Embed(
            title=f"💾 Бэкапы сервера {interaction.guild.name}",
            color=discord.Color.blurple(),
        )
        for b in backups:
            embed.add_field(
                name=f"ID: {b['backup_id']} • {b['created_at']}",
                value=(
                    f"**Автор:** <@{b['created_by']}>\n"
                    f"**Причина:** {b['reason']}\n"
                    f"**Состав:** {b['roles_count']} ролей, {b['channels_count']} каналов/категорий"
                ),
                inline=False,
            )
        embed.set_footer(
            text=f"{BOT_NAME} • Показаны последние {len(backups)} бэкапов"
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="backup_info", description="Подробная информация о бэкапе"
    )
    @app_commands.describe(backup_id="ID бэкапа из /backup_list")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def backup_info(self, interaction: discord.Interaction, backup_id: str):
        backup = await self.bot.db.get_backup(interaction.guild.id, backup_id)
        if not backup:
            await interaction.response.send_message(
                f"❌ Бэкап `{backup_id}` не найден для этого сервера.", ephemeral=True
            )
            return

        snap = backup["snapshot"]
        embed = discord.Embed(
            title=f"📦 Информация о бэкапе `{backup['backup_id']}`",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="Название сервера", value=backup["guild_name"], inline=True)
        embed.add_field(name="Дата создания", value=backup["created_at"], inline=True)
        embed.add_field(name="Автор", value=f"<@{backup['created_by']}>", inline=True)
        embed.add_field(
            name="Ролей", value=str(len(snap.get("roles", []))), inline=True
        )
        embed.add_field(
            name="Категорий", value=str(len(snap.get("categories", []))), inline=True
        )
        embed.add_field(
            name="Каналов", value=str(len(snap.get("channels", []))), inline=True
        )
        embed.add_field(name="Причина", value=backup["reason"], inline=False)
        embed.set_footer(text=BOT_NAME)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="backup_restore",
        description="Восстановить сервер из бэкапа (ТОЛЬКО владелец сервера)",
    )
    @app_commands.describe(backup_id="ID бэкапа из /backup_list")
    @app_commands.guild_only()
    async def backup_restore(self, interaction: discord.Interaction, backup_id: str):
        # STRICT OWNER-ONLY CHECK
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "🚫 **Доступ запрещён!** Восстанавливать сервер из бэкапа может **ТОЛЬКО владелец сервера**.",
                ephemeral=True,
            )
            await send_audit_log(
                self.bot,
                interaction.guild,
                title="🚨 Аудит: Попытка восстановления бэкапа",
                description=(
                    f"{interaction.user.mention} попытался восстановить сервер "
                    f"из бэкапа `{backup_id}`, но не является владельцем сервера!"
                ),
                color=discord.Color.red(),
            )
            return

        backup = await self.bot.db.get_backup(interaction.guild.id, backup_id)
        if not backup:
            await interaction.response.send_message(
                f"❌ Бэкап `{backup_id}` не найден для этого сервера.", ephemeral=True
            )
            return

        view = ConfirmRestoreView(self.bot, backup)
        await interaction.response.send_message(
            f"⚠️ **ВНИМАНИЕ!** Вы собираетесь восстановить сервер из бэкапа **`{backup['backup_id']}`** "
            f"(от {backup['created_at']}).\n"
            f"Текущие каналы и роли (ниже роли бота) будут удалены и созданы заново из снимка!\n"
            f"Результат также придёт вам в личные сообщения.",
            view=view,
            ephemeral=True,
        )

    @app_commands.command(
        name="backup_delete", description="Удалить бэкап из базы данных"
    )
    @app_commands.describe(backup_id="ID бэкапа")
    @app_commands.guild_only()
    async def backup_delete(self, interaction: discord.Interaction, backup_id: str):
        if interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "🚫 Удалять бэкапы может **ТОЛЬКО владелец сервера**.", ephemeral=True
            )
            return

        deleted = await self.bot.db.delete_backup(interaction.guild.id, backup_id)
        if not deleted:
            await interaction.response.send_message(
                f"❌ Бэкап `{backup_id}` не найден.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"🗑️ Бэкап `{backup_id}` удалён из базы данных.", ephemeral=True
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="🗑️ Аудит: Удалён бэкап",
            description=f"Владелец {interaction.user.mention} удалил бэкап `{backup_id}`.",
            color=discord.Color.orange(),
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(BackupCog(bot))
