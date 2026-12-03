"""
참가자 모집용 공용 View (마피아, 금칙어 게임에서 공통으로 사용)

사용법:
    view = LobbyView(host, "마피아 게임", min_players=4, max_players=12,
                     on_start=콜백(interaction, players), on_close=콜백())
    await interaction.response.send_message(embed=view.build_embed(), view=view)
    view.message = await interaction.original_response()
"""
import discord

LOBBY_TIMEOUT = 600  # 모집 제한 시간(초) - 10분


class LobbyView(discord.ui.View):
    def __init__(self, host: discord.Member, title: str, min_players: int, max_players: int,
                 on_start, on_close, description: str = "", color: int = 0x00B9C1):
        super().__init__(timeout=LOBBY_TIMEOUT)
        self.host = host
        self.title = title
        self.description = description
        self.min_players = min_players
        self.max_players = max_players
        self.color = color
        self.players: list[discord.Member] = [host]
        self.on_start = on_start    # async (interaction, players) -> None
        self.on_close = on_close    # async () -> None  (취소/시간초과 시 호출)
        self.message: discord.Message | None = None
        self.finished = False

    def build_embed(self, status: str | None = None) -> discord.Embed:
        embed = discord.Embed(title=f"🎲 {self.title} 참가자 모집", description=self.description, color=self.color)
        names = "\n".join(f"{i}. {p.display_name}" + (" 👑" if p.id == self.host.id else "")
                          for i, p in enumerate(self.players, 1))
        embed.add_field(name=f"참가자 ({len(self.players)}/{self.max_players})", value=names or "-", inline=False)
        embed.set_footer(text=status or f"최소 {self.min_players}명 필요 · 호스트가 [시작]을 누르면 게임이 시작됩니다.")
        return embed

    def _disable_all(self):
        for item in self.children:
            item.disabled = True

    async def _refresh(self, interaction: discord.Interaction):
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="참가", style=discord.ButtonStyle.success, emoji="✋")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        if any(p.id == interaction.user.id for p in self.players):
            return await interaction.response.send_message("이미 참가했습니다.", ephemeral=True)
        if len(self.players) >= self.max_players:
            return await interaction.response.send_message("❌ 정원이 가득 찼습니다.", ephemeral=True)
        self.players.append(interaction.user)
        await self._refresh(interaction)

    @discord.ui.button(label="나가기", style=discord.ButtonStyle.secondary, emoji="🚪")
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id == self.host.id:
            return await interaction.response.send_message("호스트는 나갈 수 없습니다. [취소]를 눌러 모집을 취소하세요.", ephemeral=True)
        before = len(self.players)
        self.players = [p for p in self.players if p.id != interaction.user.id]
        if len(self.players) == before:
            return await interaction.response.send_message("참가하지 않은 상태입니다.", ephemeral=True)
        await self._refresh(interaction)

    @discord.ui.button(label="시작", style=discord.ButtonStyle.primary, emoji="▶️")
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            return await interaction.response.send_message("호스트만 게임을 시작할 수 있습니다.", ephemeral=True)
        if len(self.players) < self.min_players:
            return await interaction.response.send_message(
                f"❌ 최소 {self.min_players}명이 필요합니다. (현재 {len(self.players)}명)", ephemeral=True)
        self.finished = True
        self.stop()
        self._disable_all()
        await interaction.response.edit_message(embed=self.build_embed("게임이 시작되었습니다!"), view=self)
        await self.on_start(interaction, list(self.players))

    @discord.ui.button(label="취소", style=discord.ButtonStyle.danger, emoji="✖️")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            return await interaction.response.send_message("호스트만 모집을 취소할 수 있습니다.", ephemeral=True)
        self.finished = True
        self.stop()
        self._disable_all()
        await interaction.response.edit_message(embed=self.build_embed("모집이 취소되었습니다."), view=self)
        await self.on_close()

    async def on_timeout(self):
        if self.finished:
            return
        self.finished = True
        self._disable_all()
        if self.message:
            try:
                await self.message.edit(embed=self.build_embed("모집 시간이 초과되어 취소되었습니다."), view=self)
            except discord.HTTPException:
                pass
        await self.on_close()
