import discord
from discord.ext import commands
from utils import build_embed


class ReportModal(discord.ui.Modal, title="📝 Новая жалоба"):
    target_input = discord.ui.TextInput(
        label="На кого или что вы жалуетесь?",
        placeholder="Никнейм, @упоминание, ID или нарушение в канале",
        max_length=150,
        required=True,
    )
    reason_input = discord.ui.TextInput(
        label="Подробное описание нарушения",
        style=discord.TextStyle.paragraph,
        placeholder="Опишите ситуацию и укажите, какое правило нарушено...",
        max_length=1000,
        required=True,
    )
    evidence_input = discord.ui.TextInput(
        label="Доказательства (ссылки / время)",
        placeholder="Ссылка на сообщение, скриншот или время по UTC",
        max_length=300,
        required=False,
    )

    def __init__(self, bot: commands.Bot) -> None:
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            await interaction.response.send_message(
                "❌ Жалобы можно отправлять только на сервере.",
                ephemeral=True,
            )
            return

        db = self.bot.db  # type: ignore[attr-defined]
        evidence = self.evidence_input.value.strip() or "Не указаны"
        report_id = db.add_report(
            guild_id=interaction.guild.id,
            reporter_id=interaction.user.id,
            target_text=self.target_input.value.strip(),
            reason=self.reason_input.value.strip(),
            evidence=evidence,
        )

        settings = db.get_settings(interaction.guild.id)
        channel_id = settings["report_channel_id"] or settings["log_channel_id"]
        channel = interaction.guild.get_channel(channel_id) if channel_id else None

        report_embed = build_embed(
            title=f"🚨 Жалоба #{report_id} • OPEN",
            color=discord.Color.orange(),
        )
        report_embed.add_field(
            name="Автор жалобы",
            value=f"{interaction.user.mention} (`{interaction.user.id}`)",
            inline=False,
        )
        report_embed.add_field(
            name="Объект жалобы",
            value=f"`{self.target_input.value.strip()}`",
            inline=False,
        )
        report_embed.add_field(
            name="Причина",
            value=self.reason_input.value.strip(),
            inline=False,
        )
        report_embed.add_field(
            name="Доказательства",
            value=evidence,
            inline=False,
        )

        if isinstance(channel, discord.TextChannel):
            try:
                await channel.send(
                    embed=report_embed,
                    view=ReportReviewView(self.bot, report_id=report_id),
                )
            except discord.HTTPException:
                pass

        await interaction.response.send_message(
            f"✅ Жалоба **#{report_id}** отправлена модераторам.",
            ephemeral=True,
        )


class ReportReviewView(discord.ui.View):
    def __init__(self, bot: commands.Bot, report_id: int) -> None:
        super().__init__(timeout=None)
        self.bot = bot
        self.report_id = report_id

    async def _update_status(
        self,
        interaction: discord.Interaction,
        new_status: str,
        label_text: str,
        color: discord.Color,
    ) -> None:
        if not interaction.user.guild_permissions.moderate_members:  # type: ignore[union-attr]
            await interaction.response.send_message(
                "❌ Только модераторы могут менять статус жалоб.",
                ephemeral=True,
            )
            return

        db = self.bot.db  # type: ignore[attr-defined]
        db.set_report_status(self.report_id, new_status)

        embed = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else None
        if embed:
            embed.title = f"🚨 Жалоба #{self.report_id} • {new_status}"
            embed.color = color
            embed.set_footer(
                text=f"Статус обновил {interaction.user} • DildakMod"
            )
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True

        await interaction.response.edit_message(embed=embed, view=self)
        await interaction.followup.send(
            f"Жалоба **#{self.report_id}** помечена как **{label_text}**.",
            ephemeral=True,
        )

    @discord.ui.button(
        label="Принято в работу",
        style=discord.ButtonStyle.primary,
        emoji="🔍",
    )
    async def mark_review(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._update_status(interaction, "IN_REVIEW", "На рассмотрении", discord.Color.blurple())

    @discord.ui.button(
        label="Закрыть жалобу",
        style=discord.ButtonStyle.success,
        emoji="✅",
    )
    async def mark_resolved(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._update_status(interaction, "RESOLVED", "Закрыта", discord.Color.green())


class ReportPanelView(discord.ui.View):
    def __init__(self, bot: commands.Bot) -> None:
        super().__init__(timeout=None)
        self.bot = bot

    @discord.ui.button(
        label="Подать жалобу",
        style=discord.ButtonStyle.danger,
        emoji="🚨",
        custom_id="dildakmod:report_panel_btn",
    )
    async def submit_report(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(ReportModal(self.bot))


class ReportsCog(commands.Cog, name="Reports"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.command(name="report")
    @commands.guild_only()
    async def cmd_report(self, ctx: commands.Context) -> None:
        view = discord.ui.View(timeout=120)

        async def _callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != ctx.author.id:
                await interaction.response.send_message(
                    "❌ Эту форму вызвал другой пользователь.",
                    ephemeral=True,
                )
                return
            await interaction.response.send_modal(ReportModal(self.bot))

        button = discord.ui.Button(
            label="Заполнить форму жалобы",
            style=discord.ButtonStyle.danger,
            emoji="📝",
        )
        button.callback = _callback
        view.add_item(button)

        await ctx.send(
            embed=build_embed(
                "📝 Подача жалобы",
                "Нажмите кнопку ниже, чтобы открыть форму жалобы.",
                discord.Color.orange(),
            ),
            view=view,
        )

    @commands.command(name="reportpanel")
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def cmd_reportpanel(self, ctx: commands.Context) -> None:
        embed = build_embed(
            "🚨 Центр жалоб",
            (
                "Если вы заметили спам, оскорбления или нарушение правил сервера, "
                "нажмите **«Подать жалобу»** и заполните форму."
            ),
            discord.Color.orange(),
        )
        await ctx.send(embed=embed, view=ReportPanelView(self.bot))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ReportsCog(bot))
