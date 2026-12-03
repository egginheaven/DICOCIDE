"""
금칙어 게임
- /금칙어 [방식] [제한시간] : 참가자 모집 → 호스트가 시작
    · 서로지정: 각자 다음 순서 사람의 금칙어를 정해줌 (2글자 이상)
    · 랜덤: 봇이 기본 단어 목록에서 무작위로 배정
- /금칙어종료 : 진행 중인 게임 강제 종료

규칙: 자신의 금칙어는 본인만 모르고 다른 사람은 모두 압니다.
      채팅에 자신의 금칙어를 포함한 메시지를 보내면 탈락! 마지막 1명이 남으면 승리.
      (띄어쓰기·특수문자는 무시하고 검사합니다. 예: 금칙어 '사과' → '사 과!' 도 탈락)

※ 채팅 감지를 위해 디스코드 개발자 포털에서 MESSAGE CONTENT INTENT를 켜야 합니다.
"""
import asyncio
import random
import re

import discord
from discord import app_commands
from discord.ext import commands

from lobby import LobbyView

# ===============================
#  게임 설정
# ===============================
MIN_PLAYERS = 3
MAX_PLAYERS = 20
MIN_WORD_LEN = 2        # 금칙어 최소 글자 수
MAX_WORD_LEN = 20
ASSIGN_TIME = 180       # 서로지정 방식에서 금칙어 정하는 제한 시간(초)
COLOR = 0x6A0DAD

# 랜덤 방식 / 미입력자용 기본 단어 (모두 2글자 이상)
DEFAULT_WORDS = [
    "진짜", "근데", "아니", "그냥", "완전", "대박", "나도", "우리", "사람", "오늘",
    "내일", "어제", "그래서", "그러니까", "맞아", "솔직히", "너무", "약간", "일단", "제발",
    "ㅋㅋ", "ㅎㅎ", "ㅠㅠ", "뭐야", "좋아", "싫어", "배고파", "졸려", "게임", "시간",
    "생각", "이거", "저거", "그거", "하나", "정말", "같이", "혹시", "아마", "다들",
]


def normalize(text: str) -> str:
    """띄어쓰기/특수문자 제거 + 소문자화"""
    return re.sub(r"[\W_]+", "", text).lower()


class ForbiddenGame:
    def __init__(self, cog: "ForbiddenCommands", channel, host: discord.Member,
                 players: list[discord.Member], mode: str, time_limit: int):
        self.cog = cog
        self.channel = channel
        self.host = host
        self.players = players
        self.mode = mode
        self.time_limit = time_limit   # 분
        self.alive: list[discord.Member] = list(players)
        self.words: dict[int, str] = {}        # 플레이어 id -> 금칙어
        self.eliminated: list[tuple[discord.Member, str]] = []  # (플레이어, 탈락 메시지)
        self.phase = "assign"
        self.task: asyncio.Task | None = None
        self.assign_event = asyncio.Event()
        self.end_event = asyncio.Event()

        # 서로지정: players[i] 가 players[i+1] 의 금칙어를 정함
        n = len(players)
        self.assign_target: dict[int, discord.Member] = {players[i].id: players[(i + 1) % n] for i in range(n)}

    def is_player(self, uid: int) -> bool:
        return any(p.id == uid for p in self.players)

    def is_alive(self, uid: int) -> bool:
        return any(p.id == uid for p in self.alive)

    def random_word(self) -> str:
        used = set(self.words.values())
        pool = [w for w in DEFAULT_WORDS if w not in used] or DEFAULT_WORDS
        return random.choice(pool)

    def words_text_for(self, uid: int) -> str:
        lines = []
        for p in self.players:
            dead = "" if self.is_alive(p.id) else " 💀"
            if p.id == uid and self.phase != "end":
                lines.append(f"**{p.display_name}**: ❓❓❓ (본인){dead}")
            else:
                lines.append(f"**{p.display_name}**: `{self.words.get(p.id, '?')}`{dead}")
        return "\n".join(lines)

    # ---------- 진행 ----------
    async def run(self):
        try:
            if self.mode == "assign":
                await self.assign_phase()
            else:
                for p in self.players:
                    self.words[p.id] = self.random_word()

            self.phase = "play"
            limit_text = f"제한 시간 {self.time_limit}분" if self.time_limit else "제한 시간 없음"
            embed = discord.Embed(
                title="🤐 금칙어 게임 시작!",
                description=("모든 플레이어의 금칙어가 정해졌습니다.\n"
                             "**[금칙어 보기]** 버튼으로 다른 사람들의 금칙어를 확인하세요. (본인 것은 안 보입니다)\n\n"
                             "이제 이 채널에서 자유롭게 대화하세요. 자기 금칙어를 말하면 **탈락!**\n"
                             f"마지막 1명이 남으면 승리합니다. ({limit_text})"),
                color=COLOR,
            )
            embed.add_field(name="참가자", value=", ".join(p.display_name for p in self.players), inline=False)
            await self.channel.send(embed=embed, view=WordCheckView(self))

            try:
                await asyncio.wait_for(self.end_event.wait(),
                                       timeout=self.time_limit * 60 if self.time_limit else None)
            except asyncio.TimeoutError:
                pass
            await self.finish()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            await self.channel.send(f"❌ 금칙어 게임 진행 중 오류가 발생하여 게임을 종료합니다: {e}")
        finally:
            self.phase = "end"
            self.cog.games.pop(self.channel.id, None)

    async def assign_phase(self):
        embed = discord.Embed(
            title="✏️ 금칙어 정하기",
            description=(f"각자 **[금칙어 정하기]** 버튼을 눌러 지정된 상대의 금칙어를 정해주세요. "
                         f"({MIN_WORD_LEN}글자 이상, 제한 시간 {ASSIGN_TIME}초)\n"
                         "누구의 금칙어를 정할지는 버튼을 누르면 알려드립니다.\n"
                         "시간 안에 정하지 않으면 랜덤 단어가 배정됩니다."),
            color=COLOR,
        )
        view = AssignView(self)
        msg = await self.channel.send(embed=embed, view=view)
        try:
            await asyncio.wait_for(self.assign_event.wait(), timeout=ASSIGN_TIME)
        except asyncio.TimeoutError:
            pass
        view.stop()
        for item in view.children:
            item.disabled = True
        try:
            await msg.edit(view=view)
        except discord.HTTPException:
            pass

        missing = [p for p in self.players if p.id not in self.words]
        for p in missing:
            self.words[p.id] = self.random_word()
        if missing:
            await self.channel.send(f"⏰ 금칙어가 정해지지 않은 {len(missing)}명에게는 랜덤 단어가 배정되었습니다.")

    async def check_message(self, message: discord.Message):
        if self.phase != "play" or not self.is_alive(message.author.id):
            return
        word = self.words.get(message.author.id)
        if not word or normalize(word) not in normalize(message.content):
            return
        self.alive = [p for p in self.alive if p.id != message.author.id]
        self.eliminated.append((message.author, message.content))
        try:
            await message.add_reaction("💥")
        except discord.HTTPException:
            pass
        await message.reply(
            f"💥 **{message.author.display_name}** 님이 금칙어 **「{word}」** 를 말했습니다! 탈락! "
            f"(남은 인원 {len(self.alive)}명)", mention_author=False)
        if len(self.alive) <= 1:
            self.end_event.set()

    async def finish(self):
        if self.phase == "end":
            return
        self.phase = "end"
        if len(self.alive) == 1:
            title = f"🏆 {self.alive[0].display_name} 님 승리!"
        elif not self.alive:
            title = "게임 종료 - 생존자 없음"
        else:
            title = "⏰ 시간 종료! 생존자: " + ", ".join(p.display_name for p in self.alive)
        embed = discord.Embed(title=title, color=0xF5C542)
        embed.add_field(name="모든 금칙어 공개", value=self.words_text_for(0)[:1024], inline=False)
        if self.eliminated:
            order = "\n".join(f"{i}. {p.display_name}" for i, (p, _) in enumerate(self.eliminated, 1))
            embed.add_field(name="탈락 순서", value=order[:1024], inline=False)
        await self.channel.send(embed=embed)


# ==========================================================
#  View / Modal
# ==========================================================
class WordCheckView(discord.ui.View):
    def __init__(self, game: ForbiddenGame):
        super().__init__(timeout=None)
        self.game = game

    @discord.ui.button(label="금칙어 보기", style=discord.ButtonStyle.secondary, emoji="👀")
    async def show_words(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.game.is_player(interaction.user.id):
            # 관전자는 전체를 볼 수 있음
            text = self.game.words_text_for(0)
        else:
            text = self.game.words_text_for(interaction.user.id)
        await interaction.response.send_message(text, ephemeral=True)


class AssignView(discord.ui.View):
    def __init__(self, game: ForbiddenGame):
        super().__init__(timeout=ASSIGN_TIME + 10)
        self.game = game

    @discord.ui.button(label="금칙어 정하기", style=discord.ButtonStyle.primary, emoji="✏️")
    async def assign(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = self.game
        if game.phase != "assign":
            return await interaction.response.send_message("금칙어 정하기 시간이 끝났습니다.", ephemeral=True)
        target = game.assign_target.get(interaction.user.id)
        if not target:
            return await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        await interaction.response.send_modal(WordModal(game, target))


class WordModal(discord.ui.Modal):
    def __init__(self, game: ForbiddenGame, target: discord.Member):
        super().__init__(title=f"{target.display_name[:30]} 님의 금칙어")
        self.game = game
        self.target = target
        self.word = discord.ui.TextInput(
            label=f"{target.display_name[:30]} 님의 금칙어 ({MIN_WORD_LEN}글자 이상)",
            min_length=MIN_WORD_LEN, max_length=MAX_WORD_LEN,
            placeholder="예: 진짜, 근데, 아니 ...",
            default=game.words.get(target.id),
        )
        self.add_item(self.word)

    async def on_submit(self, interaction: discord.Interaction):
        game = self.game
        if game.phase != "assign":
            return await interaction.response.send_message("금칙어 정하기 시간이 끝났습니다.", ephemeral=True)
        word = self.word.value.strip()
        if len(normalize(word)) < MIN_WORD_LEN:
            return await interaction.response.send_message(
                f"❌ 금칙어는 띄어쓰기·특수문자를 제외하고 {MIN_WORD_LEN}글자 이상이어야 합니다. 다시 눌러주세요.",
                ephemeral=True)
        game.words[self.target.id] = word
        done = len(game.words)
        await interaction.response.send_message(
            f"✅ **{self.target.display_name}** 님의 금칙어를 **「{word}」** 로 정했습니다. "
            f"(시간 내 다시 눌러 변경 가능 · {done}/{len(game.players)}명 완료)", ephemeral=True)
        if done >= len(game.players):
            game.assign_event.set()


# ==========================================================
#  Cog
# ==========================================================
class ForbiddenCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.games: dict[int, ForbiddenGame | str] = {}

    @app_commands.command(name="금칙어", description="참가자를 모집해 금칙어 게임을 시작합니다.")
    @app_commands.guild_only()
    @app_commands.describe(방식="금칙어를 정하는 방식", 제한시간="게임 제한 시간(분), 0이면 무제한 (기본 10분)")
    @app_commands.choices(방식=[
        app_commands.Choice(name="서로지정 (다음 사람의 금칙어를 정해줌)", value="assign"),
        app_commands.Choice(name="랜덤 (봇이 무작위 배정)", value="random"),
    ])
    async def forbidden(self, interaction: discord.Interaction,
                        방식: app_commands.Choice[str] | None = None,
                        제한시간: app_commands.Range[int, 0, 120] = 10):
        channel_id = interaction.channel_id
        if channel_id in self.games:
            return await interaction.response.send_message("❌ 이 채널에서 이미 금칙어 게임이 모집 중이거나 진행 중입니다.", ephemeral=True)
        mode = 방식.value if 방식 else "assign"
        self.games[channel_id] = "lobby"

        async def on_start(inter: discord.Interaction, players: list[discord.Member]):
            game = ForbiddenGame(self, inter.channel, inter.user, players, mode, 제한시간)
            self.games[channel_id] = game
            game.task = asyncio.create_task(game.run())

        async def on_close():
            if self.games.get(channel_id) == "lobby":
                self.games.pop(channel_id, None)

        mode_text = "서로지정" if mode == "assign" else "랜덤"
        limit_text = f"{제한시간}분" if 제한시간 else "무제한"
        desc = (f"방식: **{mode_text}** · 제한 시간: **{limit_text}**\n"
                f"자기 금칙어({MIN_WORD_LEN}글자 이상)를 채팅에 말하면 탈락! 마지막 1명이 승리합니다.")
        view = LobbyView(interaction.user, "금칙어 게임", MIN_PLAYERS, MAX_PLAYERS,
                         on_start=on_start, on_close=on_close, description=desc, color=COLOR)
        await interaction.response.send_message(embed=view.build_embed(), view=view)
        view.message = await interaction.original_response()

    @app_commands.command(name="금칙어종료", description="이 채널에서 진행 중인 금칙어 게임을 종료하고 결과를 공개합니다.")
    @app_commands.guild_only()
    async def forbidden_stop(self, interaction: discord.Interaction):
        game = self.games.get(interaction.channel_id)
        if not isinstance(game, ForbiddenGame):
            return await interaction.response.send_message("이 채널에서 진행 중인 금칙어 게임이 없습니다.", ephemeral=True)
        perms = interaction.channel.permissions_for(interaction.user)
        if interaction.user.id != game.host.id and not perms.manage_messages:
            return await interaction.response.send_message("호스트 또는 메시지 관리 권한이 있는 사람만 종료할 수 있습니다.", ephemeral=True)
        await interaction.response.send_message("⛔ 금칙어 게임을 종료합니다.")
        if game.phase == "play":
            game.end_event.set()   # run()이 finish()를 호출하며 결과 공개
        elif game.task:
            game.task.cancel()
            self.games.pop(interaction.channel_id, None)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        game = self.games.get(message.channel.id)
        if isinstance(game, ForbiddenGame):
            await game.check_message(message)

    def cog_unload(self):
        for game in self.games.values():
            if isinstance(game, ForbiddenGame) and game.task:
                game.task.cancel()


async def setup(bot):
    await bot.add_cog(ForbiddenCommands(bot))
