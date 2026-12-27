from datetime import datetime, timezone
import discord
from discord.ext import commands


def build_embed(
    title: str,
    description: str = "",
    color: discord.Color = discord.Color.blurple(),
) -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_footer(text="DildakMod • Модерация и защита серверов")
    return embed


def check_target_hierarchy(
    bot_user: discord.ClientUser | None,
    moderator: discord.abc.User,
    guild: discord.Guild | None,
    target: discord.Member,
) -> tuple[bool, str]:
    if bot_user and target.id == bot_user.id:
        return False, "Нельзя применить это действие к самому боту."
    if target.id == moderator.id:
        return False, "Нельзя применить это действие к самому себе."
    if guild and target.id == guild.owner_id:
        return False, "Нельзя применить это действие к владельцу сервера."
    if guild and isinstance(moderator, discord.Member) and moderator.id != guild.owner_id:
        if target.top_role >= moderator.top_role:
            return False, "Роль участника находится выше или на одном уровне с вашей."
    if guild and guild.me and target.top_role >= guild.me.top_role:
        return False, "Роль участника находится выше или на одном уровне с ролью бота."
    return True, ""


async def send_guild_log(
    bot: commands.Bot,
    guild: discord.Guild,
    embed: discord.Embed,
) -> None:
    db = getattr(bot, "db", None)
    if db is None:
        return
    settings = db.get_settings(guild.id)
    channel_id = settings["log_channel_id"]
    if not channel_id:
        return
    channel = guild.get_channel(channel_id)
    if isinstance(channel, discord.TextChannel):
        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            pass
