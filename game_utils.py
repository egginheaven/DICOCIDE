"""
미니게임(마피아, 금칙어 등)에서 공통으로 쓰는 참가자 모집 기능.

cogs 폴더 밖에 두는 이유: main.py가 cogs/*.py를 전부 확장으로 로드하기 때문.
"""
import asyncio
import time
from typing import Dict, List, Optional

import discord

# 채널 하나에서 동시에 게임 하나만 돌아가도록 관리 (채널 id -> 게임 이름)
ACTIVE_CHANNELS: Dict[int, str] = {}


def relative_time(seconds: float) -> str:
    """디스코드 타임스탬프 (예: '1분 후')"""
    return f"<t:{int(time.time() + seconds)}:R>"


class RecruitView(discord.ui.View):
    """참가 / 나가기 / 시작 / 취소 버튼이 달린 모집 창"""

    def __init__(
        self,
        host: discord.abc.User,
        game_name: str,
        min_players: int,
        max_players: int = 20,
        description: str = "",
        timeout: float = 600,
        color: int = 0x00B9C1,
    ):
        super().__init__(timeout=timeout)
        self.host = host
        self.game_name = game_name
        self.min_players = min_players
        self.max_players = max_players
        self.description = description
        self.color = color

        self.players: List[discord.abc.User] = [host]
        self.started = False
        self.message: Optional[discord.Message] = None
        self.done = asyncio.Event()
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------
    def build_embed(self, status: Optional[str] = None) -> discord.Embed:
        embed = discord.Embed(
            title=f"🎮 {self.game_name} 참가자 모집",
            description=self.description or None,
            color=self.color,
        )
        names = "\n".join(f"{i + 1}. {p.mention}" for i, p in enumerate(self.players))
        embed.add_field(
            name=f"참가자 ({len(self.players)}/{self.max_players}명, 최소 {self.min_players}명)",
            value=names or "없음",
            inline=False,
        )
        if status:
            embed.add_field(name="상태", value=status, inline=False)
        else:
            embed.set_footer(text=f"방장: {self.host.display_name} · 방장이 [시작]을 누르면 게임이 시작됩니다.")
        return embed

    async def _refresh(self, interaction: discord.Interaction):
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    def _finish(self):
        for item in self.children:
            item.disabled = True
        self.done.set()
        self.stop()

    # ---------------------------------------------------------
    @discord.ui.button(label="참가", style=discord.ButtonStyle.success, emoji="✋")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            if any(p.id == interaction.user.id for p in self.players):
                return await interaction.response.send_message("이미 참가했습니다.", ephemeral=True)
            if len(self.players) >= self.max_players:
                return await interaction.response.send_message("정원이 가득 찼습니다.", ephemeral=True)
            self.players.append(interaction.user)
            await self._refresh(interaction)

    @discord.ui.button(label="나가기", style=discord.ButtonStyle.secondary)
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self._lock:
            if interaction.user.id == self.host.id:
                return await interaction.response.send_message(
                    "방장은 나갈 수 없습니다. 게임을 안 할 거라면 [취소]를 눌러주세요.", ephemeral=True
                )
            before = len(self.players)
            self.players = [p for p in self.players if p.id != interaction.user.id]
            if len(self.players) == before:
                return await interaction.response.send_message("참가하지 않은 상태입니다.", ephemeral=True)
            await self._refresh(interaction)

    @discord.ui.button(label="시작", style=discord.ButtonStyle.primary, emoji="▶️")
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            return await interaction.response.send_message("방장만 시작할 수 있습니다.", ephemeral=True)
        if len(self.players) < self.min_players:
            return await interaction.response.send_message(
                f"최소 {self.min_players}명이 필요합니다. (현재 {len(self.players)}명)", ephemeral=True
            )
        self.started = True
        self._finish()
        await interaction.response.edit_message(embed=self.build_embed("✅ 모집 완료! 게임을 시작합니다."), view=self)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            return await interaction.response.send_message("방장만 취소할 수 있습니다.", ephemeral=True)
        self._finish()
        await interaction.response.edit_message(embed=self.build_embed("❌ 모집이 취소되었습니다."), view=self)

    async def on_timeout(self):
        if self.done.is_set():
            return
        self._finish()
        if self.message:
            try:
                await self.message.edit(embed=self.build_embed("⌛ 모집 시간이 끝나 취소되었습니다."), view=self)
            except discord.HTTPException:
                pass


async def recruit(
    interaction: discord.Interaction,
    game_name: str,
    min_players: int,
    max_players: int = 20,
    description: str = "",
) -> Optional[List[discord.abc.User]]:
    """
    모집 창을 띄우고 모집이 끝날 때까지 기다린다.
    시작되면 참가자 목록을, 취소/시간초과면 None을 돌려준다.
    호출 전에 ACTIVE_CHANNELS 등록은 호출한 쪽에서 한다.
    """
    view = RecruitView(interaction.user, game_name, min_players, max_players, description)
    await interaction.response.send_message(embed=view.build_embed(), view=view)
    view.message = await interaction.original_response()
    await view.done.wait()
    return list(view.players) if view.started else None
