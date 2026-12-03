"""
/금칙어 : 참가자를 모집해서 금칙어 게임을 진행합니다.

규칙
 1. 참가자마다 '다른 참가자 한 명'의 금칙어를 정해줍니다. (누가 누구 것을 정하는지는 무작위)
 2. 자기 금칙어는 본인만 모르고, 다른 사람들의 금칙어는 [금칙어 보기] 버튼으로 볼 수 있습니다.
 3. 게임 채널에서 자기 금칙어가 들어간 채팅을 치면 탈락! (띄어쓰기는 무시하고 검사)
 4. 마지막 1명이 남으면 우승. 제한 시간이 끝나면 살아남은 사람 모두 우승.

※ 채팅 내용을 읽어야 하므로 디스코드 개발자 포털에서 MESSAGE CONTENT INTENT를 켜야 합니다.
"""
import asyncio
import random
import re
from typing import Dict, List, Optional, Set

import discord
from discord import app_commands
from discord.ext import commands

from game_utils import ACTIVE_CHANNELS, recruit, relative_time

# ===============================
#  게임 설정
# ===============================
MIN_PLAYERS = 3
MAX_PLAYERS = 20
MIN_WORD_LEN = 2            # 금칙어 최소 글자 수 (띄어쓰기 제외)
MAX_WORD_LEN = 20
SETUP_SECONDS = 180         # 금칙어 정하는 시간
DEFAULT_GAME_MINUTES = 20   # 기본 게임 시간

# 시간 안에 금칙어를 못 정했을 때 대신 쓰는 단어
FALLBACK_WORDS = [
    "진짜", "근데", "아니", "그냥", "ㅋㅋ", "오늘", "배고파", "졸려", "대박", "혹시",
    "그래서", "제발", "왜냐", "너무", "아마", "일단", "사실", "그럼", "아까", "완전",
]

COLOR = 0xE0533D


def normalize(text: str) -> str:
    """띄어쓰기 제거 + 소문자 (영어 대소문자 무시)"""
    return re.sub(r"\s+", "", text).lower()


class ForbiddenGame:
    def __init__(self, channel, host, players: List[discord.abc.User], minutes: int):
        self.channel = channel
        self.host = host
        self.players: Dict[int, discord.abc.User] = {p.id: p for p in players}
        self.minutes = minutes
        self.alive: Set[int] = set(self.players)
        self.words: Dict[int, str] = {}           # 대상 -> 금칙어
        self.word_setter: Dict[int, int] = {}     # 대상 -> 정해준 사람

        # 무작위로 원형 배치해서 각자 다음 사람의 금칙어를 정함 (A→B→C→A)
        ids = list(self.players)
        random.shuffle(ids)
        self.target_of: Dict[int, int] = {ids[i]: ids[(i + 1) % len(ids)] for i in range(len(ids))}

        self.phase = "setup"   # setup / play / end
        self.event = asyncio.Event()
        self.stopped = False
        self.messages: List[discord.Message] = []

    def name(self, uid: int) -> str:
        return self.players[uid].display_name

    def stop(self):
        self.stopped = True
        self.event.set()

    async def close_messages(self):
        for msg in self.messages:
            try:
                await msg.edit(view=None)
            except discord.HTTPException:
                pass
        self.messages.clear()

    # ---------------------------------------------------------
    async def run(self):
        # 1) 금칙어 정하기
        embed = discord.Embed(
            title="🤐 금칙어 게임 - 금칙어 정하기",
            description=(
                "각자 **[금칙어 정하기]** 버튼을 눌러, 배정된 사람의 금칙어를 입력하세요.\n"
                "(누구의 금칙어를 정하게 되는지는 버튼을 누르면 나에게만 보입니다)\n"
                f"금칙어는 띄어쓰기 제외 **{MIN_WORD_LEN}글자 이상**이어야 합니다.\n\n"
                f"⏰ 마감: {relative_time(SETUP_SECONDS)} (안 정하면 무작위 단어가 들어갑니다)"
            ),
            color=COLOR,
        )
        msg = await self.channel.send(embed=embed, view=SetupView(self))
        self.messages.append(msg)

        self.event.clear()
        try:
            await asyncio.wait_for(self.event.wait(), timeout=SETUP_SECONDS)
        except asyncio.TimeoutError:
            pass
        await self.close_messages()
        if self.stopped:
            return await self.channel.send("🛑 금칙어 게임이 종료되었습니다.")

        missing = [t for t in self.players if t not in self.words]
        for t in missing:
            self.words[t] = random.choice(FALLBACK_WORDS)
        if missing:
            await self.channel.send(
                f"⌛ 시간 안에 정해지지 않은 {len(missing)}명의 금칙어는 무작위 단어로 정해졌습니다."
            )

        # 2) 게임 진행
        self.phase = "play"
        seconds = self.minutes * 60
        embed = discord.Embed(
            title="🤐 금칙어 게임 시작!",
            description=(
                "이제부터 이 채널에서 **자기 금칙어**가 들어간 채팅을 치면 탈락입니다!\n"
                "**[금칙어 보기]**로 다른 사람들의 금칙어를 확인하고, 말하도록 유도해보세요.\n\n"
                f"⏰ 게임 종료: {relative_time(seconds)}"
            ),
            color=COLOR,
        )
        embed.add_field(name="참가자", value=self.alive_text(), inline=False)
        msg = await self.channel.send(embed=embed, view=PlayView(self))
        self.messages.append(msg)

        self.event.clear()
        try:
            await asyncio.wait_for(self.event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        await self.close_messages()
        self.phase = "end"

        # 3) 결과
        if self.stopped:
            title = "🛑 금칙어 게임이 강제 종료되었습니다."
        elif len(self.alive) == 1:
            winner = next(iter(self.alive))
            title = f"🏆 {self.name(winner)}님 우승!"
        elif len(self.alive) == 0:
            title = "모두 탈락했습니다!"
        else:
            title = f"⏰ 시간 종료! 생존자 {len(self.alive)}명 공동 우승!"
        await self.channel.send(embed=self.result_embed(title))

    # ---------------------------------------------------------
    async def check_message(self, message: discord.Message):
        if self.phase != "play":
            return
        uid = message.author.id
        if uid not in self.alive:
            return
        word = self.words.get(uid)
        if not word or normalize(word) not in normalize(message.content):
            return

        self.alive.discard(uid)
        setter = self.word_setter.get(uid)
        by = f" (정해준 사람: {self.name(setter)})" if setter else ""
        await message.reply(
            f"💥 **{self.name(uid)}**님이 금칙어 「**{word}**」를 말해서 탈락했습니다!{by}\n"
            f"남은 인원: {len(self.alive)}명",
            mention_author=False,
        )
        if len(self.alive) <= 1:
            self.event.set()

    def alive_text(self) -> str:
        return ", ".join(self.name(u) for u in sorted(self.alive, key=self.name)) or "없음"

    def result_embed(self, title: str) -> discord.Embed:
        embed = discord.Embed(title=title, color=COLOR)
        lines = []
        for uid in self.players:
            mark = "🟢" if uid in self.alive else "💀"
            lines.append(f"{mark} {self.players[uid].mention} : 「{self.words.get(uid, '?')}」")
        embed.add_field(name="모두의 금칙어", value="\n".join(lines), inline=False)
        return embed


# =====================================================================
#  버튼 / 모달
# =====================================================================
class WordModal(discord.ui.Modal):
    def __init__(self, game: ForbiddenGame, target: int):
        super().__init__(title=f"{game.name(target)[:30]}님의 금칙어")
        self.game = game
        self.target = target
        self.word = discord.ui.TextInput(
            label="금칙어 (띄어쓰기 제외 2글자 이상)",
            placeholder="예: 진짜",
            min_length=MIN_WORD_LEN,
            max_length=MAX_WORD_LEN,
            default=game.words.get(target),
        )
        self.add_item(self.word)

    async def on_submit(self, interaction: discord.Interaction):
        game = self.game
        if game.phase != "setup":
            return await interaction.response.send_message("이미 금칙어 정하기 시간이 끝났습니다.", ephemeral=True)
        word = self.word.value.strip()
        if len(normalize(word)) < MIN_WORD_LEN:
            return await interaction.response.send_message(
                f"❌ 금칙어는 띄어쓰기를 빼고 {MIN_WORD_LEN}글자 이상이어야 합니다. 다시 눌러 입력해주세요.",
                ephemeral=True,
            )
        game.words[self.target] = word
        game.word_setter[self.target] = interaction.user.id
        done = len(game.words)
        await interaction.response.send_message(
            f"✅ **{game.name(self.target)}**님의 금칙어를 「**{word}**」로 정했습니다. "
            f"(마감 전까지 다시 눌러 바꿀 수 있습니다)",
            ephemeral=True,
        )
        await game.channel.send(f"✍️ 금칙어 입력 현황: {done}/{len(game.players)}명")
        if done >= len(game.players):
            game.event.set()


class SetupView(discord.ui.View):
    def __init__(self, game: ForbiddenGame):
        super().__init__(timeout=None)
        self.game = game

    @discord.ui.button(label="금칙어 정하기", style=discord.ButtonStyle.primary, emoji="✍️")
    async def set_word(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = self.game
        if interaction.user.id not in game.players:
            return await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        if game.phase != "setup":
            return await interaction.response.send_message("금칙어 정하기 시간이 끝났습니다.", ephemeral=True)
        target = game.target_of[interaction.user.id]
        await interaction.response.send_modal(WordModal(game, target))


class PlayView(discord.ui.View):
    def __init__(self, game: ForbiddenGame):
        super().__init__(timeout=None)
        self.game = game

    @discord.ui.button(label="금칙어 보기", style=discord.ButtonStyle.primary, emoji="👀")
    async def show_words(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = self.game
        me = interaction.user.id
        if me not in game.players:
            return await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        lines = []
        for uid in game.players:
            mark = "🟢" if uid in game.alive else "💀"
            word = "❓ (비밀)" if uid == me and me in game.alive else f"「{game.words.get(uid, '?')}」"
            lines.append(f"{mark} {game.name(uid)} : {word}")
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @discord.ui.button(label="생존자", style=discord.ButtonStyle.secondary, emoji="🟢")
    async def show_alive(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            f"생존자 {len(self.game.alive)}명: {self.game.alive_text()}", ephemeral=True
        )


# =====================================================================
#  명령어
# =====================================================================
class ForbiddenCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.games: Dict[int, ForbiddenGame] = {}

    @app_commands.command(name="금칙어", description="참가자를 모집해서 금칙어 게임을 시작합니다.")
    @app_commands.describe(제한시간="게임 시간(분). 기본 20분")
    async def forbidden(self, interaction: discord.Interaction, 제한시간: app_commands.Range[int, 1, 180] = DEFAULT_GAME_MINUTES):
        if not self.bot.intents.message_content:
            return await interaction.response.send_message(
                "❌ 금칙어 게임은 채팅 내용을 읽어야 해서, 디스코드 개발자 포털에서 "
                "**MESSAGE CONTENT INTENT**를 켜고 봇을 재시작해야 합니다.",
                ephemeral=True,
            )
        channel_id = interaction.channel_id
        if channel_id in ACTIVE_CHANNELS:
            return await interaction.response.send_message(
                f"이 채널에서는 이미 **{ACTIVE_CHANNELS[channel_id]}** 게임이 진행 중입니다.", ephemeral=True
            )
        ACTIVE_CHANNELS[channel_id] = "금칙어"
        try:
            desc = (
                "서로의 금칙어를 정해주고, 자기 금칙어를 말하면 탈락!\n"
                f"자기 금칙어는 본인만 모릅니다. 마지막 1명이 우승합니다.\n"
                f"⏰ 게임 시간: {제한시간}분 · 최소 {MIN_PLAYERS}명"
            )
            players = await recruit(interaction, "금칙어", MIN_PLAYERS, MAX_PLAYERS, desc)
            if not players:
                return
            game = ForbiddenGame(interaction.channel, interaction.user, players, 제한시간)
            self.games[channel_id] = game
            await game.run()
        except Exception as e:
            print(f"[금칙어] 게임 중 오류: {e!r}")
            try:
                await interaction.channel.send(f"❌ 금칙어 게임 중 오류가 발생해 게임을 종료합니다: {e}")
            except discord.HTTPException:
                pass
        finally:
            self.games.pop(channel_id, None)
            ACTIVE_CHANNELS.pop(channel_id, None)

    @app_commands.command(name="금칙어종료", description="진행 중인 금칙어 게임을 강제로 종료합니다. (방장 또는 관리자)")
    async def forbidden_stop(self, interaction: discord.Interaction):
        game = self.games.get(interaction.channel_id)
        if not game:
            return await interaction.response.send_message("이 채널에서 진행 중인 금칙어 게임이 없습니다.", ephemeral=True)
        perms = getattr(interaction.user, "guild_permissions", None)
        if interaction.user.id != game.host.id and not (perms and perms.manage_messages):
            return await interaction.response.send_message("방장 또는 관리자만 종료할 수 있습니다.", ephemeral=True)
        game.stop()
        await interaction.response.send_message("🛑 금칙어 게임을 종료합니다.")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        game = self.games.get(message.channel.id)
        if game:
            await game.check_message(message)


async def setup(bot):
    await bot.add_cog(ForbiddenCommands(bot))
