import discord
from discord import app_commands
from discord.ext import commands

from config import BOT_NAME
from utils.audit import send_audit_log
from cogs.backup import create_guild_backup


class AuditCog(commands.Cog, name="Аудит"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # -------------------- Slash Commands --------------------

    @app_commands.command(
        name="audit_setup", description="Указать канал для отправки логов аудита"
    )
    @app_commands.describe(channel="Текстовый канал для аудитов")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def audit_setup(
        self, interaction: discord.Interaction, channel: discord.TextChannel
    ):
        await self.bot.db.set_audit_channel(interaction.guild.id, channel.id)
        await interaction.response.send_message(
            f"✅ Канал аудита установлен: {channel.mention}", ephemeral=True
        )
        await send_audit_log(
            self.bot,
            interaction.guild,
            title="✅ Аудит настроен",
            description=f"Этот канал назначен для журналов аудита бота **{BOT_NAME}**.",
            color=discord.Color.green(),
            fields=[("Настроил", f"{interaction.user} (`{interaction.user.id}`)", True)],
        )

    @app_commands.command(name="audit_disable", description="Отключить логи аудита")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def audit_disable(self, interaction: discord.Interaction):
        await self.bot.db.set_audit_channel(interaction.guild.id, None)
        await interaction.response.send_message(
            "❎ Логи аудита отключены.", ephemeral=True
        )

    @app_commands.command(
        name="autobackup_toggle",
        description="Включить/выключить авто-бэкап при добавлении других ботов",
    )
    @app_commands.describe(enabled="True — включено, False — выключено")
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def autobackup_toggle(self, interaction: discord.Interaction, enabled: bool):
        await self.bot.db.set_auto_backup(interaction.guild.id, enabled)
        status = "включён ✅" if enabled else "выключен ❌"
        await interaction.response.send_message(
            f"Авто-бэкап при добавлении любых ботов: **{status}**", ephemeral=True
        )

    @app_commands.command(
        name="audit_status", description="Показать текущие настройки аудита и авто-бэкапа"
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.guild_only()
    async def audit_status(self, interaction: discord.Interaction):
        settings = await self.bot.db.get_guild_settings(interaction.guild.id)
        ch_id = settings.get("audit_channel_id")
        ch_text = f"<#{ch_id}>" if ch_id else "Не назначен"
        auto_bkp = (
            "Включён ✅" if settings.get("auto_backup_on_bot", 1) else "Выключен ❌"
        )

        embed = discord.Embed(
            title=f"⚙️ Настройки аудита • {interaction.guild.name}",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="Канал аудита", value=ch_text, inline=True)
        embed.add_field(
            name="Авто-бэкап при входе бота", value=auto_bkp, inline=True
        )
        embed.set_footer(text=BOT_NAME)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # -------------------- Automatic Audit Listeners --------------------

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """Auto-backup & critical audit when ANY other bot is added to the server."""
        if not member.bot or member.id == self.bot.user.id:
            return

        guild = member.guild
        inviter_text = "Не удалось определить"

        try:
            async for entry in guild.audit_logs(
                limit=5, action=discord.AuditLogAction.bot_add
            ):
                if entry.target and entry.target.id == member.id:
                    inviter_text = f"{entry.user} (`{entry.user.id}`)"
                    break
        except (discord.Forbidden, discord.HTTPException):
            pass

        settings = await self.bot.db.get_guild_settings(guild.id)
        backup_field = "Отключён в настройках"

        if settings.get("auto_backup_on_bot", 1):
            try:
                info = await create_guild_backup(
                    self.bot,
                    guild,
                    created_by=self.bot.user.id,
                    reason=f"Авто-бэкап: добавлен бот {member} ({member.id})",
                )
                backup_field = (
                    f"**ID:** `{info['backup_id']}` "
                    f"({info['roles_count']} ролей, {info['categories_count']} кат., "
                    f"{info['channels_count']} кан.)"
                )
            except Exception as e:
                backup_field = f"Ошибка создания бэкапа: `{e}`"

        await send_audit_log(
            self.bot,
            guild,
            title="🤖🚨 Аудит: Добавлен новый бот (авто-бэкап)",
            description=f"На сервер добавлен бот {member.mention}.",
            color=discord.Color.red(),
            fields=[
                ("Бот", f"{member} (`{member.id}`)", True),
                ("Кто добавил", inviter_text, True),
                ("Авто-бэкап сервера", backup_field, False),
            ],
            thumbnail_url=member.display_avatar.url,
        )

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if not message.guild or message.author.bot:
            return
        content = message.content[:1000] if message.content else "*(вложение / без текста)*"
        await send_audit_log(
            self.bot,
            message.guild,
            title="🗑️ Аудит: Удалено сообщение",
            description=f"В канале {message.channel.mention} удалено сообщение.",
            color=discord.Color.dark_gray(),
            fields=[
                ("Автор", f"{message.author} (`{message.author.id}`)", True),
                ("Канал", message.channel.mention, True),
                ("Текст", content, False),
            ],
        )

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if not before.guild or before.author.bot or before.content == after.content:
            return
        await send_audit_log(
            self.bot,
            before.guild,
            title="✏️ Аудит: Изменено сообщение",
            description=f"В канале {before.channel.mention} отредактировано сообщение ([перейти]({after.jump_url})).",
            color=discord.Color.blue(),
            fields=[
                ("Автор", f"{before.author} (`{before.author.id}`)", True),
                ("До", before.content[:500] or "—", False),
                ("После", after.content[:500] or "—", False),
            ],
        )

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        await send_audit_log(
            self.bot,
            role.guild,
            title="➕ Аудит: Создана роль",
            description=f"Создана роль **{role.name}** (`{role.id}`).",
            color=discord.Color.green(),
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        await send_audit_log(
            self.bot,
            role.guild,
            title="➖ Аудит: Удалена роль",
            description=f"Удалена роль **{role.name}** (`{role.id}`).",
            color=discord.Color.orange(),
        )

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        await send_audit_log(
            self.bot,
            channel.guild,
            title="📁 Аудит: Создан канал",
            description=f"Создан канал **{channel.name}** (`{channel.id}`).",
            color=discord.Color.green(),
        )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        await send_audit_log(
            self.bot,
            channel.guild,
            title="🗑️ Аудит: Удалён канал",
            description=f"Удалён канал **{channel.name}** (`{channel.id}`).",
            color=discord.Color.orange(),
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(AuditCog(bot))
