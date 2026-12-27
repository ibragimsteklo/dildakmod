import time
from collections import defaultdict
from datetime import datetime, timedelta
import discord
from discord.ext import commands, tasks

from config import (
    load_config,
    LOG_CHANNEL_NAME,
    WINDOW_SECONDS,
    ANTICRASH_LIMITS,
)
from database import Database

cfg = load_config()
db = Database()

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.messages = True
intents.message_content = True
intents.moderation = True

bot = commands.Bot(command_prefix=cfg.prefix, intents=intents, help_command=None)

action_tracker = defaultdict(lambda: defaultdict(list))
spam_tracker = defaultdict(list)


def is_protected_user(guild: discord.Guild, user_id: int) -> bool:
    return (
        user_id == guild.owner_id
        or (bot.user is not None and user_id == bot.user.id)
        or db.is_whitelisted(guild.id, user_id)
    )


async def get_audit_channel(guild: discord.Guild):
    channel_id = db.get_log_channel_id(guild.id)
    if channel_id:
        ch = guild.get_channel(channel_id)
        if isinstance(ch, discord.TextChannel):
            return ch
    ch = discord.utils.get(guild.text_channels, name=LOG_CHANNEL_NAME)
    if ch:
        db.set_log_channel(guild.id, ch.id)
    return ch


async def log_event(
    guild: discord.Guild,
    category: str,
    title: str,
    description: str,
    color: discord.Color,
    actor_id=None,
    target_id=None,
):
    db.add_audit_log(guild.id, category, description, actor_id=actor_id, target_id=target_id)
    channel = await get_audit_channel(guild)
    if not channel:
        return
    embed = discord.Embed(
        title=f"[DildakMod] {title}",
        description=description,
        color=color,
        timestamp=datetime.utcnow(),
    )
    try:
        await channel.send(embed=embed)
    except discord.Forbidden:
        pass


async def send_backup_dm(guild: discord.Guild, reason: str):
    latest_path = db.save_backup(guild, reason=reason)
    try:
        owner = guild.owner or await bot.fetch_user(guild.owner_id)
        if owner:
            await owner.send(
                content=(
                    f"🛡️ **DildakMod** — резервная копия сервера **{guild.name}** (`{guild.id}`)
"
                    f"Причина: *{reason}*
"
                    f"Для восстановления напишите на сервере `{cfg.prefix}restore`."
                ),
                file=discord.File(latest_path),
            )
    except Exception:
        pass


async def punish_raider(guild: discord.Guild, member: discord.Member, reason: str):
    try:
        await guild.ban(member, reason=f"DildakMod AntiCrash: {reason}")
        punishment = "Забанен"
    except discord.Forbidden:
        try:
            removable = [r for r in member.roles if r != guild.default_role and r < guild.me.top_role]
            await member.remove_roles(*removable, reason=f"DildakMod AntiCrash: {reason}")
            punishment = "Сняты доступные роли (нет прав на бан)"
        except discord.Forbidden:
            punishment = "Не удалось наказать (роль бота ниже роли нарушителя)"

    await log_event(
        guild,
        category="anticrash",
        title="🚨 ПОПЫТКА КРАША",
        description=(
            f"**Нарушитель:** {member.mention} (`{member.id}`)
"
            f"**Причина:** {reason}
"
            f"**Действие:** {punishment}"
        ),
        color=discord.Color.red(),
        actor_id=member.id,
    )
    await send_backup_dm(guild, reason=f"Тревога антикраша: {reason}")


async def check_anticrash(guild: discord.Guild, action_key: str, audit_action: discord.AuditLogAction, label: str):
    settings = db.ensure_guild_settings(guild.id)
    if not settings.get("anti_crash_enabled", 1):
        return

    now = time.time()
    try:
        entry = None
        async for item in guild.audit_logs(limit=1, action=audit_action):
            entry = item
            break
        if not entry or not entry.user:
            return
        user = entry.user
        if is_protected_user(guild, user.id):
            return

        bucket = action_tracker[guild.id][(user.id, action_key)]
        bucket.append(now)
        action_tracker[guild.id][(user.id, action_key)] = [t for t in bucket if now - t <= WINDOW_SECONDS]

        limit = ANTICRASH_LIMITS[action_key]
        if len(action_tracker[guild.id][(user.id, action_key)]) >= limit:
            action_tracker[guild.id][(user.id, action_key)].clear()
            member = guild.get_member(user.id)
            if member:
                await punish_raider(guild, member, f"{label} (лимит {limit} за {WINDOW_SECONDS}с)")
    except discord.Forbidden:
        pass


@bot.event
async def on_ready():
    print(f"DildakMod запущен как {bot.user} (ID: {bot.user.id})")
    for guild in bot.guilds:
        db.ensure_guild_settings(guild.id)
    if not scheduled_backup.is_running():
        scheduled_backup.start()


@tasks.loop(hours=6)
async def scheduled_backup():
    for guild in bot.guilds:
        db.save_backup(guild, reason="Автоматический бэкап (каждые 6ч)")
        await log_event(
            guild,
            category="backup",
            title="Авто-бэкап",
            description="Резервная копия сервера сохранена в базу и на диск.",
            color=discord.Color.blue(),
        )


# ---------- СОБЫТИЯ АУДИТА И АНТИКРАША ----------

@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    await log_event(
        channel.guild, "channel", "Канал удалён", f"Удалён канал **#{channel.name}** (`{channel.id}`)", discord.Color.orange()
    )
    await check_anticrash(channel.guild, "channel_delete", discord.AuditLogAction.channel_delete, "Массовое удаление каналов")


@bot.event
async def on_guild_channel_create(channel: discord.abc.GuildChannel):
    await check_anticrash(channel.guild, "channel_create", discord.AuditLogAction.channel_create, "Массовое создание каналов")


@bot.event
async def on_guild_role_delete(role: discord.Role):
    await log_event(
        role.guild, "role", "Роль удалена", f"Удалена роль **{role.name}** (`{role.id}`)", discord.Color.orange()
    )
    await check_anticrash(role.guild, "role_delete", discord.AuditLogAction.role_delete, "Массовое удаление ролей")


@bot.event
async def on_guild_role_create(role: discord.Role):
    await check_anticrash(role.guild, "role_create", discord.AuditLogAction.role_create, "Массовое создание ролей")


@bot.event
async def on_member_ban(guild: discord.Guild, user: discord.User):
    await log_event(
        guild, "ban", "Участник забанен", f"Забанен **{user}** (`{user.id}`)", discord.Color.dark_red(), target_id=user.id
    )
    await check_anticrash(guild, "ban", discord.AuditLogAction.ban, "Массовые баны")


@bot.event
async def on_member_remove(member: discord.Member):
    try:
        async for entry in member.guild.audit_logs(limit=1, action=discord.AuditLogAction.kick):
            if entry.target and entry.target.id == member.id and (discord.utils.utcnow() - entry.created_at).total_seconds() < 5:
                actor_id = entry.user.id if entry.user else None
                await log_event(
                    member.guild,
                    "kick",
                    "Участник кикнут",
                    f"Кикнут **{member}** (`{member.id}`)",
                    discord.Color.orange(),
                    actor_id=actor_id,
                    target_id=member.id,
                )
                await check_anticrash(member.guild, "kick", discord.AuditLogAction.kick, "Массовые кики")
            break
    except discord.Forbidden:
        pass


@bot.event
async def on_webhooks_update(channel: discord.abc.GuildChannel):
    await check_anticrash(channel.guild, "webhook_create", discord.AuditLogAction.webhook_create, "Массовое создание вебхуков")


# ---------- АНТИСПАМ ----------

async def apply_timeout(guild: discord.Guild, member: discord.Member, minutes: int, reason: str):
    try:
        until = discord.utils.utcnow() + timedelta(minutes=minutes)
        await member.timeout(until, reason=f"DildakMod AntiSpam: {reason}")
        await log_event(
            guild,
            category="antispam",
            title="🛡️ АНТИСПАМ",
            description=(
                f"**Пользователь:** {member.mention} (`{member.id}`)
"
                f"**Причина:** {reason}
"
                f"**Наказание:** Тайм-аут на {minutes} мин."
            ),
            color=discord.Color.gold(),
            target_id=member.id,
        )
    except discord.Forbidden:
        pass


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
        return

    guild = message.guild
    member = message.author
    settings = db.ensure_guild_settings(guild.id)

    if not is_protected_user(guild, member.id) and not member.guild_permissions.administrator:
        max_mentions = settings["max_mentions"]
        if len(message.mentions) + len(message.role_mentions) >= max_mentions:
            try:
                await message.delete()
            except discord.Forbidden:
                pass
            await apply_timeout(guild, member, settings["timeout_minutes"], "Массовые упоминания")
            return

        content_lower = message.content.lower()
        if settings["anti_invite"] and ("discord.gg/" in content_lower or "discord.com/invite/" in content_lower):
            try:
                await message.delete()
                await message.channel.send(f"{member.mention}, ссылки-приглашения запрещены.", delete_after=5)
            except discord.Forbidden:
                pass
            await log_event(
                guild,
                category="antispam",
                title="Анти-реклама",
                description=f"Удалена ссылка-приглашение от {member.mention} (`{member.id}`) в <#{message.channel.id}>.",
                color=discord.Color.gold(),
                actor_id=member.id,
            )
            return

        now = time.time()
        key = (guild.id, member.id)
        spam_tracker[key].append(now)
        spam_tracker[key] = [t for t in spam_tracker[key] if now - t <= settings["spam_time_window"]]

        if len(spam_tracker[key]) >= settings["spam_msg_count"]:
            spam_tracker[key].clear()
            try:
                await message.delete()
            except discord.Forbidden:
                pass
            await apply_timeout(
                guild,
                member,
                settings["timeout_minutes"],
                f"Флуд ({settings['spam_msg_count']} сообщ. за {settings['spam_time_window']}с)",
            )
            return

    await bot.process_commands(message)


# ---------- КОМАНДЫ ----------

def admin_or_owner():
    async def predicate(ctx: commands.Context) -> bool:
        if not ctx.guild or not isinstance(ctx.author, discord.Member):
            return False
        return ctx.author.id == ctx.guild.owner_id or ctx.author.guild_permissions.administrator
    return commands.check(predicate)


@bot.command(name="setup")
@admin_or_owner()
async def cmd_setup(ctx: commands.Context):
    guild = ctx.guild
    channel = await get_audit_channel(guild)
    if not channel:
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True),
        }
        channel = await guild.create_text_channel(LOG_CHANNEL_NAME, overwrites=overwrites, reason="DildakMod Setup")
        db.set_log_channel(guild.id, channel.id)

    db.save_backup(guild, reason="Начальный бэкап после !setup")
    await ctx.send(
        f"✅ **DildakMod** настроен!
"
        f"• Канал аудита: {channel.mention}
"
        f"• База данных: готова (`data/dildakmod.db`)
"
        f"• Первая резервная копия сохранена."
    )


@bot.command(name="backup")
@admin_or_owner()
async def cmd_backup(ctx: commands.Context):
    await send_backup_dm(ctx.guild, reason=f"Ручной запрос от {ctx.author}")
    await ctx.send("✅ Резервная копия сохранена и отправлена владельцу сервера в личные сообщения.")


@bot.command(name="restore")
async def cmd_restore(ctx: commands.Context):
    if not ctx.guild or ctx.author.id != ctx.guild.owner_id:
        await ctx.send("❌ Восстановить сервер из бэкапа может **только владелец сервера**.")
        return

    data = db.load_latest_backup(ctx.guild.id)
    if not data:
        await ctx.send("❌ Резервная копия для этого сервера не найдена.")
        return

    await ctx.send("⚠️ Начинаю восстановление структуры сервера из последней резервной копии...")

    existing_roles = {r.name for r in ctx.guild.roles}
    for r in data.get("roles", []):
        if r["name"] not in existing_roles:
            try:
                await ctx.guild.create_role(
                    name=r["name"],
                    color=discord.Color(r["color"]),
                    permissions=discord.Permissions(r["permissions"]),
                    hoist=r["hoist"],
                    mentionable=r["mentionable"],
                    reason="DildakMod Restore",
                )
            except discord.Forbidden:
                pass

    existing_cats = {c.name: c for c in ctx.guild.categories}
    for c in data.get("categories", []):
        if c["name"] not in existing_cats:
            try:
                created = await ctx.guild.create_category(name=c["name"], reason="DildakMod Restore")
                existing_cats[c["name"]] = created
            except discord.Forbidden:
                pass

    existing_text = {c.name for c in ctx.guild.text_channels}
    for ch in data.get("text_channels", []):
        if ch["name"] not in existing_text:
            try:
                cat = existing_cats.get(ch["category"]) if ch.get("category") else None
                await ctx.guild.create_text_channel(
                    name=ch["name"],
                    category=cat,
                    topic=ch.get("topic"),
                    nsfw=ch.get("nsfw", False),
                    slowmode_delay=ch.get("slowmode_delay", 0),
                    reason="DildakMod Restore",
                )
            except discord.Forbidden:
                pass

    existing_voice = {c.name for c in ctx.guild.voice_channels}
    for ch in data.get("voice_channels", []):
        if ch["name"] not in existing_voice:
            try:
                cat = existing_cats.get(ch["category"]) if ch.get("category") else None
                await ctx.guild.create_voice_channel(
                    name=ch["name"],
                    category=cat,
                    bitrate=min(ch.get("bitrate", 64000), ctx.guild.bitrate_limit),
                    user_limit=ch.get("user_limit", 0),
                    reason="DildakMod Restore",
                )
            except discord.Forbidden:
                pass

    await log_event(
        ctx.guild,
        category="restore",
        title="Восстановление завершено",
        description="Недостающие роли, категории и каналы восстановлены владельцем.",
        color=discord.Color.green(),
        actor_id=ctx.author.id,
    )
    await ctx.send("✅ Восстановление сервера завершено!")


@bot.command(name="whitelist")
async def cmd_whitelist(ctx: commands.Context, member: discord.Member):
    if not ctx.guild or ctx.author.id != ctx.guild.owner_id:
        await ctx.send("❌ Управлять белым списком может **только владелец сервера**.")
        return
    added = db.toggle_whitelist(ctx.guild.id, member.id, ctx.author.id)
    if added:
        await ctx.send(f"➕ {member.mention} добавлен в белый список антикраша.")
    else:
        await ctx.send(f"➖ {member.mention} удалён из белого списка антикраша.")


@bot.command(name="warn")
@admin_or_owner()
async def cmd_warn(ctx: commands.Context, member: discord.Member, *, reason: str = "Без причины"):
    warn_id = db.add_warning(ctx.guild.id, member.id, ctx.author.id, reason)
    warns = db.get_warnings(ctx.guild.id, member.id)
    await log_event(
        ctx.guild,
        category="warn",
        title="Предупреждение",
        description=f"**Участник:** {member.mention} (`{member.id}`)
**Модератор:** {ctx.author.mention}
**Причина:** {reason}",
        color=discord.Color.orange(),
        actor_id=ctx.author.id,
        target_id=member.id,
    )
    await ctx.send(f"⚠️ Выдано предупреждение #{warn_id} для {member.mention} (всего: {len(warns)}). Причина: *{reason}*")


@bot.command(name="warnings")
@admin_or_owner()
async def cmd_warnings(ctx: commands.Context, member: discord.Member):
    warns = db.get_warnings(ctx.guild.id, member.id)
    if not warns:
        await ctx.send(f"У {member.mention} нет предупреждений.")
        return
    lines = [f"`#{w['id']}` — {w['reason']} (*<@{w['moderator_id']}>*)" for w in warns[:10]]
    await ctx.send(f"📋 Предупреждения {member.mention}:
" + "
".join(lines))


@bot.command(name="help")
async def cmd_help(ctx: commands.Context):
    p = cfg.prefix
    embed = discord.Embed(title="🛡️ DildakMod — Справка", color=discord.Color.blurple())
    embed.add_field(name=f"{p}setup", value="Создать канал аудита, инициализировать БД и сделать бэкап", inline=False)
    embed.add_field(name=f"{p}backup", value="Сохранить бэкап и отправить владельцу в ЛС", inline=False)
    embed.add_field(name=f"{p}restore", value="Восстановить роли и каналы из последнего бэкапа (только владелец)", inline=False)
    embed.add_field(name=f"{p}whitelist @user", value="Добавить/убрать участника из белого списка (только владелец)", inline=False)
    embed.add_field(name=f"{p}warn @user [причина]", value="Выдать предупреждение и записать в БД", inline=False)
    embed.add_field(name=f"{p}warnings @user", value="Посмотреть список предупреждений участника", inline=False)
    await ctx.send(embed=embed)


if __name__ == "__main__":
    if not cfg.token or cfg.token == "ВАШ_ТОКЕН_БОТА":
        raise RuntimeError("Укажите DISCORD_TOKEN в файле .env (см. .env.example)")
    bot.run(cfg.token)
