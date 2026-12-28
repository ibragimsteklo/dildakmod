import discord
from discord import app_commands
from discord.ext import commands
import asyncio
import random
from dataclasses import dataclass
from typing import Dict, List, Optional

import yt_dlp

from config import BOT_NAME

YTDL_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": False,
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
    "extract_flat": "in_playlist",
    "ignoreerrors": True,
}

FFMPEG_OPTIONS = {
    "before_options": (
        "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
    ),
    "options": "-vn",
}


def _format_duration(seconds: Optional[int]) -> str:
    if not seconds or seconds <= 0:
        return "Live / неизвестно"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


@dataclass
class Track:
    title: str
    webpage_url: str
    stream_url: Optional[str]
    duration: Optional[int]
    requester_id: int
    thumbnail: Optional[str] = None


class GuildPlayer:
    def __init__(self, guild_id: int):
        self.guild_id = guild_id
        self.queue: List[Track] = []
        self.current: Optional[Track] = None
        self.volume: float = 0.5
        self.text_channel: Optional[discord.TextChannel] = None
        self.lock = asyncio.Lock()


class MusicCog(commands.Cog, name="Музыка"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.players: Dict[int, GuildPlayer] = {}
        self.ytdl = yt_dlp.YoutubeDL(YTDL_OPTIONS)

    def _get_player(self, guild_id: int) -> GuildPlayer:
        if guild_id not in self.players:
            self.players[guild_id] = GuildPlayer(guild_id)
        return self.players[guild_id]

    async def _extract_tracks(self, query: str, requester_id: int) -> List[Track]:
        loop = asyncio.get_running_loop()

        def _run():
            return self.ytdl.extract_info(query, download=False)

        data = await loop.run_in_executor(None, _run)
        if not data:
            return []

        tracks: List[Track] = []
        entries = data.get("entries")
        if entries is not None:
            for entry in entries:
                if not entry:
                    continue
                url = entry.get("webpage_url") or entry.get("url")
                if not url:
                    continue
                tracks.append(
                    Track(
                        title=entry.get("title") or "Без названия",
                        webpage_url=url,
                        stream_url=entry.get("url") if entry.get("acodec") != "none" else None,
                        duration=entry.get("duration"),
                        requester_id=requester_id,
                        thumbnail=entry.get("thumbnail"),
                    )
                )
        else:
            tracks.append(
                Track(
                    title=data.get("title") or "Без названия",
                    webpage_url=data.get("webpage_url") or query,
                    stream_url=data.get("url"),
                    duration=data.get("duration"),
                    requester_id=requester_id,
                    thumbnail=data.get("thumbnail"),
                )
            )
        return tracks

    async def _resolve_stream_url(self, track: Track) -> Optional[str]:
        if track.stream_url and track.stream_url.startswith("http") and "youtube.com/watch" not in track.stream_url:
            return track.stream_url
        loop = asyncio.get_running_loop()

        def _run():
            opts = {**YTDL_OPTIONS, "extract_flat": False, "noplaylist": True}
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(track.webpage_url, download=False)

        info = await loop.run_in_executor(None, _run)
        if not info:
            return None
        track.stream_url = info.get("url")
        if not track.thumbnail:
            track.thumbnail = info.get("thumbnail")
        if not track.duration:
            track.duration = info.get("duration")
        return track.stream_url

    async def _play_next(self, guild: discord.Guild) -> None:
        player = self._get_player(guild.id)
        async with player.lock:
            vc = guild.voice_client
            if not vc or not vc.is_connected():
                player.current = None
                return

            if not player.queue:
                player.current = None
                if player.text_channel:
                    try:
                        await player.text_channel.send(
                            "🎵 Очередь закончилась. Используйте `/play`, чтобы добавить треки."
                        )
                    except (discord.Forbidden, discord.HTTPException):
                        pass
                return

            track = player.queue.pop(0)
            stream_url = await self._resolve_stream_url(track)
            if not stream_url:
                if player.text_channel:
                    try:
                        await player.text_channel.send(
                            f"⚠️ Не удалось получить аудиопоток для **{track.title}**, пропускаю..."
                        )
                    except (discord.Forbidden, discord.HTTPException):
                        pass
                asyncio.create_task(self._play_next(guild))
                return

            player.current = track

            source = discord.FFmpegPCMAudio(stream_url, **FFMPEG_OPTIONS)
            audio = discord.PCMVolumeTransformer(source, volume=player.volume)

            def _after(err):
                if err:
                    print(f"[Music] Ошибка воспроизведения в {guild.id}: {err}")
                coro = self._play_next(guild)
                asyncio.run_coroutine_threadsafe(coro, self.bot.loop)

            vc.play(audio, after=_after)

            if player.text_channel:
                embed = discord.Embed(
                    title="🎶 Сейчас играет",
                    description=f"[{track.title}]({track.webpage_url})",
                    color=discord.Color.purple(),
                )
                embed.add_field(
                    name="Длительность",
                    value=_format_duration(track.duration),
                    inline=True,
                )
                embed.add_field(
                    name="Заказал",
                    value=f"<@{track.requester_id}>",
                    inline=True,
                )
                embed.add_field(
                    name="Громкость",
                    value=f"{int(player.volume * 100)}%",
                    inline=True,
                )
                if track.thumbnail:
                    embed.set_thumbnail(url=track.thumbnail)
                embed.set_footer(text=f"{BOT_NAME} • YouTube / SoundCloud / yt-dlp")
                try:
                    await player.text_channel.send(embed=embed)
                except (discord.Forbidden, discord.HTTPException):
                    pass

    # -------------------- Slash Commands --------------------

    @app_commands.command(
        name="play",
        description="Включить музыку с YouTube, SoundCloud и др. (ссылка или поиск)",
    )
    @app_commands.describe(query="Название трека или ссылка (YouTube / SoundCloud / Twitch)")
    @app_commands.guild_only()
    async def play(self, interaction: discord.Interaction, query: str):
        if not interaction.user.voice or not interaction.user.voice.channel:
            await interaction.response.send_message(
                "❌ Сначала зайдите в голосовой канал!", ephemeral=True
            )
            return

        await interaction.response.defer()

        voice_channel = interaction.user.voice.channel
        vc = interaction.guild.voice_client
        if vc is None:
            try:
                vc = await voice_channel.connect()
            except Exception as e:
                await interaction.followup.send(
                    f"❌ Не удалось подключиться к голосовому каналу: `{e}`"
                )
                return
        elif vc.channel.id != voice_channel.id:
            await vc.move_to(voice_channel)

        player = self._get_player(interaction.guild.id)
        player.text_channel = interaction.channel

        try:
            tracks = await self._extract_tracks(query, interaction.user.id)
        except Exception as e:
            await interaction.followup.send(f"❌ Ошибка поиска трека: `{e}`")
            return

        if not tracks:
            await interaction.followup.send(
                "❌ Ничего не найдено. Проверьте название или ссылку."
            )
            return

        player.queue.extend(tracks)

        if len(tracks) == 1:
            msg = f"➕ Добавлено в очередь: **{tracks[0].title}** (`{_format_duration(tracks[0].duration)}`)"
        else:
            msg = f"➕ Добавлено **{len(tracks)}** треков из плейлиста в очередь!"

        await interaction.followup.send(msg)

        if not vc.is_playing() and not vc.is_paused():
            await self._play_next(interaction.guild)

    @app_commands.command(name="skip", description="Пропустить текущий трек")
    @app_commands.guild_only()
    async def skip(self, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if not vc or (not vc.is_playing() and not vc.is_paused()):
            await interaction.response.send_message(
                "❌ Сейчас ничего не играет.", ephemeral=True
            )
            return
        vc.stop()
        await interaction.response.send_message("⏭️ Трек пропущен.")

    @app_commands.command(name="pause", description="Поставить музыку на паузу")
    @app_commands.guild_only()
    async def pause(self, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if vc and vc.is_playing():
            vc.pause()
            await interaction.response.send_message("⏸️ Пауза.")
        else:
            await interaction.response.send_message(
                "❌ Сейчас ничего не играет.", ephemeral=True
            )

    @app_commands.command(name="resume", description="Продолжить воспроизведение")
    @app_commands.guild_only()
    async def resume(self, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if vc and vc.is_paused():
            vc.resume()
            await interaction.response.send_message("▶️ Воспроизведение продолжено.")
        else:
            await interaction.response.send_message(
                "❌ Музыка не на паузе.", ephemeral=True
            )

    @app_commands.command(
        name="stop", description="Остановить музыку, очистить очередь и выйти из ГЧ"
    )
    @app_commands.guild_only()
    async def stop(self, interaction: discord.Interaction):
        player = self._get_player(interaction.guild.id)
        player.queue.clear()
        player.current = None
        vc = interaction.guild.voice_client
        if vc:
            vc.stop()
            await vc.disconnect()
        await interaction.response.send_message("⏹️ Остановлено, очередь очищена.")

    @app_commands.command(name="queue", description="Показать очередь треков")
    @app_commands.guild_only()
    async def queue(self, interaction: discord.Interaction):
        player = self._get_player(interaction.guild.id)
        if not player.current and not player.queue:
            await interaction.response.send_message(
                "📭 Очередь пуста.", ephemeral=True
            )
            return

        embed = discord.Embed(
            title="🎶 Очередь воспроизведения",
            color=discord.Color.purple(),
        )
        if player.current:
            embed.add_field(
                name="Сейчас играет",
                value=f"[{player.current.title}]({player.current.webpage_url}) (`{_format_duration(player.current.duration)}`)",
                inline=False,
            )

        if player.queue:
            lines = [
                f"**{i}.** [{t.title}]({t.webpage_url}) (`{_format_duration(t.duration)}`)"
                for i, t in enumerate(player.queue[:10], start=1)
            ]
            if len(player.queue) > 10:
                lines.append(f"...и ещё **{len(player.queue) - 10}** треков")
            embed.add_field(name="Далее", value="\n".join(lines), inline=False)

        embed.set_footer(text=BOT_NAME)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="nowplaying", description="Показать текущий трек")
    @app_commands.guild_only()
    async def nowplaying(self, interaction: discord.Interaction):
        player = self._get_player(interaction.guild.id)
        if not player.current:
            await interaction.response.send_message(
                "❌ Сейчас ничего не играет.", ephemeral=True
            )
            return
        t = player.current
        embed = discord.Embed(
            title="🎧 Сейчас играет",
            description=f"[{t.title}]({t.webpage_url})",
            color=discord.Color.purple(),
        )
        embed.add_field(name="Длительность", value=_format_duration(t.duration), inline=True)
        embed.add_field(name="Заказал", value=f"<@{t.requester_id}>", inline=True)
        if t.thumbnail:
            embed.set_thumbnail(url=t.thumbnail)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="volume", description="Изменить громкость (0–100%)")
    @app_commands.describe(level="Уровень громкости от 0 до 100")
    @app_commands.guild_only()
    async def volume(
        self,
        interaction: discord.Interaction,
        level: app_commands.Range[int, 0, 100],
    ):
        player = self._get_player(interaction.guild.id)
        player.volume = level / 100.0
        vc = interaction.guild.voice_client
        if vc and vc.source and isinstance(vc.source, discord.PCMVolumeTransformer):
            vc.source.volume = player.volume
        await interaction.response.send_message(f"🔊 Громкость установлена: **{level}%**")

    @app_commands.command(name="shuffle", description="Перемешать очередь треков")
    @app_commands.guild_only()
    async def shuffle(self, interaction: discord.Interaction):
        player = self._get_player(interaction.guild.id)
        if len(player.queue) < 2:
            await interaction.response.send_message(
                "❌ В очереди недостаточно треков для перемешивания.", ephemeral=True
            )
            return
        random.shuffle(player.queue)
        await interaction.response.send_message("🔀 Очередь перемешана!")

    @app_commands.command(name="leave", description="Выгнать бота из голосового канала")
    @app_commands.guild_only()
    async def leave(self, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if not vc:
            await interaction.response.send_message(
                "❌ Бот не находится в голосовом канале.", ephemeral=True
            )
            return
        player = self._get_player(interaction.guild.id)
        player.queue.clear()
        player.current = None
        await vc.disconnect()
        await interaction.response.send_message("👋 Отключился от голосового канала.")


async def setup(bot: commands.Bot):
    await bot.add_cog(MusicCog(bot))
