import os
import discord
from discord.ext import commands
from config import BASE_DIR, MUSIC_DIR
from utils import build_embed


class VoiceMusicCog(commands.Cog, name="VoiceMusic"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.command(name="join")
    @commands.guild_only()
    async def cmd_join(self, ctx: commands.Context) -> None:
        assert isinstance(ctx.author, discord.Member)
        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.send(
                embed=build_embed(
                    "❌ Голосовой канал",
                    "Сначала зайдите в любой голосовой канал.",
                    discord.Color.red(),
                )
            )
            return

        channel = ctx.author.voice.channel
        if ctx.voice_client:
            await ctx.voice_client.move_to(channel)
        else:
            await channel.connect()

        await ctx.send(
            embed=build_embed(
                "🎧 Подключено",
                f"Зашёл в голосовой канал **{channel.name}**.",
                discord.Color.green(),
            )
        )

    @commands.command(name="play")
    @commands.guild_only()
    async def cmd_play(self, ctx: commands.Context, *, filename: str) -> None:
        assert isinstance(ctx.author, discord.Member)
        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.send(
                embed=build_embed(
                    "❌ Голосовой канал",
                    "Сначала зайдите в голосовой канал перед запуском трека.",
                    discord.Color.red(),
                )
            )
            return

        MUSIC_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = os.path.basename(filename)
        track_path = MUSIC_DIR / safe_name
        if not track_path.is_file():
            await ctx.send(
                embed=build_embed(
                    "❌ Файл не найден",
                    (
                        f"Поместите аудиофайл в `{MUSIC_DIR.relative_to(BASE_DIR)}/` "
                        f"и попробуйте снова.
Ожидался файл: `{safe_name}`"
                    ),
                    discord.Color.red(),
                )
            )
            return

        channel = ctx.author.voice.channel
        vc = ctx.voice_client
        if not vc:
            vc = await channel.connect()
        elif vc.channel != channel:
            await vc.move_to(channel)

        if vc.is_playing():
            vc.stop()

        try:
            audio_source = discord.FFmpegPCMAudio(str(track_path))
        except Exception as exc:
            await ctx.send(
                embed=build_embed(
                    "❌ Ошибка FFmpeg",
                    f"Проверьте установку `ffmpeg` в системе.
Подробности: `{exc}`",
                    discord.Color.red(),
                )
            )
            return

        vc.play(
            audio_source,
            after=lambda err: print(f"[VoiceMusic] Ошибка воспроизведения: {err}") if err else None,
        )
        await ctx.send(
            embed=build_embed(
                "▶️ Воспроизведение",
                f"**Трек:** `{safe_name}`
**Канал:** **{channel.name}**",
                discord.Color.blurple(),
            )
        )

    @commands.command(name="stop")
    @commands.guild_only()
    async def cmd_stop(self, ctx: commands.Context) -> None:
        if ctx.voice_client and ctx.voice_client.is_playing():
            ctx.voice_client.stop()
            await ctx.send(
                embed=build_embed(
                    "⏹️ Остановлено",
                    "Воспроизведение остановлено.",
                    discord.Color.orange(),
                )
            )
        else:
            await ctx.send(
                embed=build_embed(
                    "ℹ️ Плеер",
                    "Сейчас ничего не воспроизводится.",
                    discord.Color.blurple(),
                )
            )

    @commands.command(name="leave", aliases=["dc"])
    @commands.guild_only()
    async def cmd_leave(self, ctx: commands.Context) -> None:
        if ctx.voice_client:
            await ctx.voice_client.disconnect()
            await ctx.send(
                embed=build_embed(
                    "👋 Отключено",
                    "Вышел из голосового канала.",
                    discord.Color.green(),
                )
            )
        else:
            await ctx.send(
                embed=build_embed(
                    "ℹ️ Плеер",
                    "Бот сейчас не в голосовом канале.",
                    discord.Color.blurple(),
                )
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(VoiceMusicCog(bot))
