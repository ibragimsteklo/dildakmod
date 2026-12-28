import discord
from datetime import datetime, timezone
from typing import Optional, List, Tuple

from config import BOT_NAME


async def send_audit_log(
    bot: discord.Client,
    guild: discord.Guild,
    title: str,
    description: str,
    color: discord.Color = discord.Color.blurple(),
    fields: Optional[List[Tuple[str, str, bool]]] = None,
    thumbnail_url: Optional[str] = None,
) -> bool:
    """Sends a formatted audit embed to the guild's configured audit channel."""
    settings = await bot.db.get_guild_settings(guild.id)
    channel_id = settings.get("audit_channel_id")
    if not channel_id:
        return False

    channel = guild.get_channel(channel_id)
    if channel is None:
        try:
            channel = await guild.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return False

    if not isinstance(channel, discord.TextChannel):
        return False

    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.now(timezone.utc),
    )

    if fields:
        for name, value, inline in fields:
            safe_val = str(value)[:1020] if value else "—"
            embed.add_field(name=name, value=safe_val, inline=inline)

    if thumbnail_url:
        embed.set_thumbnail(url=thumbnail_url)

    embed.set_footer(text=f"{BOT_NAME} • Аудит безопасности")

    try:
        await channel.send(embed=embed)
        return True
    except (discord.Forbidden, discord.HTTPException):
        return False
