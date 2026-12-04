"""
양세찬 게임
- /양세찬 [방식] : 참가자 모집 → 호스트가 시작
    · 서로지정: 각자 다음 순서 사람의 제시어를 정해줌
    · 랜덤: 봇이 기본 단어 목록에서 무작위로 배정
- /양세찬종료 : 진행 중인 게임 강제 종료 (제시어 공개)

규칙: 자기 제시어는 본인만 모르고 다른 사람은 모두 압니다.
      순서대로 자기 턴에 아래 중 하나를 합니다.
        ❓ 질문하기 : 예/아니오로 답할 수 있는 질문 1개 → 다른 사람들이 [예/아니오/애매] 버튼으로 대답
        🎯 정답 맞추기 : 자기 제시어를 추측 → 맞으면 순위 확정, 틀리면 턴 종료
      마지막 1명이 남을 때까지 진행 (먼저 맞힐수록 높은 순위)
"""
import asyncio
import random

import discord
from discord import app_commands
from discord.ext import commands

from lobby import LobbyView
from word_assign import WordAssigner, normalize

# ===============================
#  게임 설정
# ===============================
MIN_PLAYERS = 2
MAX_PLAYERS = 12
MIN_WORD_LEN = 1
MAX_WORD_LEN = 30
ASSIGN_TIME = 180       # 서로지정 방식 제시어 정하는 시간(초)
TURN_TIME = 120         # 한 턴에 행동(질문/정답)을 고르는 제한 시간(초)
ANSWER_TIME = 60        # 질문에 다른 사람들이 대답하는 제한 시간(초)
COLOR = 0x1E90FF

DEFAULT_WORDS = [
    "기린", "코끼리", "펭귄", "고양이", "강아지", "호랑이", "거북이", "문어", "판다", "다람쥐",
    "떡볶이", "치킨", "김밥", "라면", "피자", "햄버거", "수박", "바나나", "아이스크림", "김치찌개",
    "소방관", "경찰관", "선생님", "요리사", "우체부", "의사", "가수", "산타클로스",
    "냉장고", "스마트폰", "자전거", "비행기", "우산", "눈사람", "피아노", "안경", "칫솔", "시계",
    "지하철", "편의점", "엘리베이터", "해바라기", "축구공", "롤러코스터",
]

ANSWER_LABEL = {"yes": "⭕ 예", "no": "❌ 아니오", "maybe": "🤔 애매"}


class YangGame:
    def __init__(self, cog: "YangCommands", channel, host: discord.Member,
                 players: list[discord.Member], mode: str):
        self.cog = cog
        self.channel = channel
        self.host = host
        self.players = list(players)
        random.shuffle(self.players)            # 턴 순서 무작위
        self.mode = mode
        self.words: dict[int, str] = {}
        self.finished: list[discord.Member] = []  # 정답 맞힌 순서
        self.turns_used: dict[int, int] = {p.id: 0 for p in self.players}
        self.history: list[dict] = []           # {"asker": id, "question": str, "summary": str}
        self.task: asyncio.Task | None = None
        self.phase = "assign"                   # assign / turn / answer / end

        # 현재 턴 상태
        self.turn_no = 0
        self.turn_player: discord.Member | None = None
        self.action: str | None = None          # None / "question" / "guess" / "skip"
        self.turn_event = asyncio.Event()
        self.answer_event = asyncio.Event()
        self.answers: dict[int, str] = {}
        self.current_question: str | None = None
        self.answer_msg: discord.Message | None = None
        self.answer_view: discord.ui.View | None = None

        self.assigner = WordAssigner(self.players, "제시어", MIN_WORD_LEN, MAX_WORD_LEN, ASSIGN_TIME,
                                     DEFAULT_WORDS, placeholder="예: 기린, 떡볶이, 소방관 ...")

    # ---------- 유틸 ----------
    def is_player(self, uid: int) -> bool:
        return any(p.id == uid for p in self.players)

    def is_finished(self, uid: int) -> bool:
        return any(p.id == uid for p in self.finished)

    def remaining(self) -> list[discord.Member]:
        return [p for p in self.players if not self.is_finished(p.id)]

    def words_text_for(self, uid: int) -> str:
        lines = []
        for p in self.players:
            mark = " ✅" if self.is_finished(p.id) else ""
            if p.id == uid and not self.is_finished(p.id) and self.phase != "end":
                lines.append(f"**{p.display_name}**: ❓❓❓ (본인)")
            else:
                lines.append(f"**{p.display_name}**: `{self.words.get(p.id, '?')}`{mark}")
        return "\n".join(lines)

    def history_text_for(self, uid: int) -> str:
        mine = [h for h in self.history if h["asker"] == uid]
        if not mine:
            return "아직 한 질문이 없습니다."
        return "\n".join(f"{i}. **Q. {h['question']}**\n　→ {h['summary']}" for i, h in enumerate(mine, 1))[:1900]

    def answer_summary(self) -> str:
        parts = []
        for key, label in ANSWER_LABEL.items():
            names = [self.member_name(uid) for uid, a in self.answers.items() if a == key]
            parts.append(f"{label} {len(names)}" + (f" ({', '.join(names)})" if names else ""))
        return " · ".join(parts)

    def member_name(self, uid: int) -> str:
        p = next((p for p in self.players if p.id == uid), None)
        return p.display_name if p else "?"

    def answerers(self) -> list[discord.Member]:
        return [p for p in self.players if self.turn_player and p.id != self.turn_player.id]

    # ---------- 진행 ----------
    async def run(self):
        try:
            if self.mode == "assign":
                self.words = await self.assigner.run(self.channel, COLOR)
            else:
                self.words = self.assigner.assign_all_random()

            order = " → ".join(p.display_name for p in self.players)
            embed = discord.Embed(
                title="🎭 양세찬 게임 시작!",
                description=("모든 플레이어의 제시어가 정해졌습니다.\n"
                             "**[제시어 보기]** 버튼으로 다른 사람들의 제시어를 확인하세요. (본인 것은 안 보입니다)\n\n"
                             "자기 차례에 **❓ 질문하기** 또는 **🎯 정답 맞추기** 중 하나를 할 수 있습니다.\n"
                             "질문은 예/아니오로 답할 수 있게 해주세요. 먼저 맞힐수록 높은 순위!"),
                color=COLOR,
            )
            embed.add_field(name="순서", value=order, inline=False)
            await self.channel.send(embed=embed, view=InfoView(self))
            await asyncio.sleep(3)

            idx = 0
            while len(self.remaining()) > 1:
                player = self.players[idx % len(self.players)]
                idx += 1
                if self.is_finished(player.id):
                    continue
                await self.play_turn(player)
            await self.finish()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            await self.channel.send(f"❌ 양세찬 게임 진행 중 오류가 발생하여 게임을 종료합니다: {e}")
        finally:
            self.phase = "end"
            self.cog.games.pop(self.channel.id, None)

    async def play_turn(self, player: discord.Member):
        self.turn_no += 1
        self.turn_player = player
        self.action = None
        self.turn_event = asyncio.Event()
        self.phase = "turn"
        self.turns_used[player.id] += 1

        embed = discord.Embed(
            title=f"🎯 {player.display_name} 님의 차례",
            description=(f"**❓ 질문하기** 또는 **🎯 정답 맞추기** 중 하나를 골라주세요. (제한 시간 {TURN_TIME}초)\n"
                         f"다른 분들은 **🔎 [{player.display_name} 제시어 보기]** 로 제시어를 다시 확인할 수 있어요.\n"
                         f"남은 인원: {', '.join(p.display_name for p in self.remaining())}"),
            color=COLOR,
        )
        view = TurnView(self, self.turn_no)
        msg = await self.channel.send(content=player.mention, embed=embed, view=view)
        try:
            await asyncio.wait_for(self.turn_event.wait(), timeout=TURN_TIME)
        except asyncio.TimeoutError:
            pass
        view.stop()
        await _disable_view(msg, view)

        if self.action is None:
            self.action = "timeout"
            await self.channel.send(f"⏰ **{player.display_name}** 님의 시간이 초과되어 다음 차례로 넘어갑니다.")
        elif self.action == "question":
            await self.wait_answers()

    async def wait_answers(self):
        """질문 메시지는 QuestionModal에서 이미 보냈고, 여기서는 대답을 기다림"""
        try:
            await asyncio.wait_for(self.answer_event.wait(), timeout=ANSWER_TIME)
        except asyncio.TimeoutError:
            pass
        self.phase = "turn_end"
        if self.answer_msg and self.answer_view:
            self.answer_view.stop()
            await _disable_view(self.answer_msg, self.answer_view)
        summary = self.answer_summary()
        self.history.append({"asker": self.turn_player.id, "question": self.current_question, "summary": summary})

    async def finish(self):
        if self.phase == "end":
            return
        self.phase = "end"
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, p in enumerate(self.finished):
            rank = medals[i] if i < 3 else f"{i + 1}위"
            lines.append(f"{rank} {p.display_name} - `{self.words.get(p.id)}` ({self.turns_used[p.id]}턴)")
        rest = self.remaining()
        for p in rest:
            lines.append(f"😵 {p.display_name} - `{self.words.get(p.id)}` (못 맞힘)")
        if len(rest) == 1 and self.finished:
            title = f"🏁 게임 종료! 꼴찌는 {rest[0].display_name} 님"
        else:
            title = "🏁 양세찬 게임 종료!"
        embed = discord.Embed(title=title, description="\n".join(lines)[:4000], color=0xF5C542)
        await self.channel.send(embed=embed)

    # 모달에서 호출: 정답 판정
    async def judge_guess(self, interaction: discord.Interaction, guess: str):
        player = self.turn_player
        word = self.words.get(player.id, "")
        if normalize(guess) and normalize(guess) == normalize(word):
            self.finished.append(player)
            rank = len(self.finished)
            await interaction.response.send_message(
                f"🎉 **{player.display_name}** 님 정답! 제시어는 **「{word}」**{'이었' if _has_batchim(word) else '였'}습니다. "
                f"**{rank}등** 확정! ({self.turns_used[player.id]}턴 만에)")
        else:
            await interaction.response.send_message(
                f"❌ 땡! **{player.display_name}** 님의 제시어는 **「{guess}」**{'이' if _has_batchim(guess) else '가'} 아닙니다.")
        self.turn_event.set()


def _has_batchim(word: str) -> bool:
    """마지막 글자에 받침이 있는지 (조사 이/가, 였/이었 선택용)"""
    for ch in reversed(word):
        if "가" <= ch <= "힣":
            return (ord(ch) - 0xAC00) % 28 != 0
        if ch.isalnum():
            return False
    return False


async def _show_turn_word(game: "YangGame", interaction: discord.Interaction, turn_no: int):
    """이번 차례 플레이어의 제시어를 본인 제외 다른 사람에게만 보여줌 (본인에게만 보이는 메시지)"""
    player = game.turn_player
    if game.turn_no != turn_no or player is None:
        return await interaction.response.send_message("이미 지난 차례입니다. 최신 메시지의 버튼을 눌러주세요.", ephemeral=True)
    if interaction.user.id == player.id:
        return await interaction.response.send_message("본인 제시어는 볼 수 없어요! 😉", ephemeral=True)
    await interaction.response.send_message(
        f"🔎 **{player.display_name}** 님의 제시어: **「{game.words.get(player.id, '?')}」**", ephemeral=True)


async def _disable_view(msg: discord.Message, view: discord.ui.View):
    for item in view.children:
        item.disabled = True
    try:
        await msg.edit(view=view)
    except discord.HTTPException:
        pass


# ==========================================================
#  View / Modal
# ==========================================================
class InfoView(discord.ui.View):
    """제시어 보기 / 내 질문 기록 (게임 내내 사용)"""
    def __init__(self, game: YangGame):
        super().__init__(timeout=None)
        self.game = game

    @discord.ui.button(label="제시어 보기", style=discord.ButtonStyle.secondary, emoji="👀")
    async def show_words(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id if self.game.is_player(interaction.user.id) else 0
        await interaction.response.send_message(self.game.words_text_for(uid), ephemeral=True)

    @discord.ui.button(label="내 질문 기록", style=discord.ButtonStyle.secondary, emoji="📜")
    async def show_history(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.game.is_player(interaction.user.id):
            return await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        await interaction.response.send_message(self.game.history_text_for(interaction.user.id), ephemeral=True)


class TurnView(InfoView):
    def __init__(self, game: YangGame, turn_no: int):
        super().__init__(game)
        self.timeout = TURN_TIME + 10
        self.turn_no = turn_no
        self.turn_word.label = f"{game.turn_player.display_name[:30]} 제시어 보기"

    @discord.ui.button(label="이번 차례 제시어 보기", style=discord.ButtonStyle.secondary, emoji="🔎", row=0)
    async def turn_word(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _show_turn_word(self.game, interaction, self.turn_no)

    async def _check_turn(self, interaction: discord.Interaction) -> bool:
        g = self.game
        if g.turn_no != self.turn_no or g.phase != "turn":
            await interaction.response.send_message("이미 지난 차례입니다.", ephemeral=True)
            return False
        if interaction.user.id != g.turn_player.id:
            await interaction.response.send_message(
                f"지금은 **{g.turn_player.display_name}** 님의 차례입니다.", ephemeral=True)
            return False
        if g.action is not None:
            await interaction.response.send_message("이번 턴에는 이미 행동했습니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="질문하기", style=discord.ButtonStyle.primary, emoji="❓", row=1)
    async def ask(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await self._check_turn(interaction):
            await interaction.response.send_modal(QuestionModal(self.game, self.turn_no))

    @discord.ui.button(label="정답 맞추기", style=discord.ButtonStyle.success, emoji="🎯", row=1)
    async def guess(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await self._check_turn(interaction):
            await interaction.response.send_modal(GuessModal(self.game, self.turn_no))

    @discord.ui.button(label="넘기기", style=discord.ButtonStyle.secondary, emoji="⏭️", row=1)
    async def skip(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await self._check_turn(interaction):
            self.game.action = "skip"
            await interaction.response.send_message(f"⏭️ **{interaction.user.display_name}** 님이 차례를 넘겼습니다.")
            self.game.turn_event.set()


class QuestionModal(discord.ui.Modal, title="질문하기"):
    question = discord.ui.TextInput(label="예/아니오로 답할 수 있는 질문", max_length=200,
                                    placeholder="예: 저는 동물인가요?")

    def __init__(self, game: YangGame, turn_no: int):
        super().__init__()
        self.game = game
        self.turn_no = turn_no

    async def on_submit(self, interaction: discord.Interaction):
        g = self.game
        if g.turn_no != self.turn_no or g.phase != "turn" or g.action is not None:
            return await interaction.response.send_message("이미 지난 차례입니다.", ephemeral=True)
        g.action = "question"
        g.phase = "answer"
        g.current_question = self.question.value.strip()
        g.answers = {}
        g.answer_event = asyncio.Event()
        view = AnswerView(g, self.turn_no)
        g.answer_view = view
        await interaction.response.send_message(embed=view.build_embed(), view=view)
        g.answer_msg = await interaction.original_response()
        g.turn_event.set()


class GuessModal(discord.ui.Modal, title="정답 맞추기"):
    guess = discord.ui.TextInput(label="내 제시어는?", max_length=MAX_WORD_LEN, placeholder="정답을 입력하세요")

    def __init__(self, game: YangGame, turn_no: int):
        super().__init__()
        self.game = game
        self.turn_no = turn_no

    async def on_submit(self, interaction: discord.Interaction):
        g = self.game
        if g.turn_no != self.turn_no or g.phase != "turn" or g.action is not None:
            return await interaction.response.send_message("이미 지난 차례입니다.", ephemeral=True)
        g.action = "guess"
        await g.judge_guess(interaction, self.guess.value.strip())


class AnswerView(discord.ui.View):
    def __init__(self, game: YangGame, turn_no: int):
        super().__init__(timeout=ANSWER_TIME + 10)
        self.game = game
        self.turn_no = turn_no
        self.turn_word.label = f"{game.turn_player.display_name[:30]} 제시어 보기"

    def build_embed(self) -> discord.Embed:
        g = self.game
        answered = len([p for p in g.answerers() if p.id in g.answers])
        embed = discord.Embed(
            title=f"❓ {g.turn_player.display_name} 님의 질문",
            description=f"## {g.current_question}",
            color=COLOR,
        )
        embed.add_field(name=f"대답 ({answered}/{len(g.answerers())})", value=g.answer_summary(), inline=False)
        embed.set_footer(text=f"질문자 외 전원 대답 시 다음 차례로 넘어갑니다. (제한 {ANSWER_TIME}초)")
        return embed

    async def _answer(self, interaction: discord.Interaction, key: str):
        g = self.game
        if g.turn_no != self.turn_no or g.phase != "answer":
            return await interaction.response.send_message("이미 끝난 질문입니다.", ephemeral=True)
        if not g.is_player(interaction.user.id):
            return await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        if interaction.user.id == g.turn_player.id:
            return await interaction.response.send_message("자기 질문에는 대답할 수 없습니다. 😉", ephemeral=True)
        g.answers[interaction.user.id] = key
        await interaction.response.edit_message(embed=self.build_embed(), view=self)
        if all(p.id in g.answers for p in g.answerers()):
            g.answer_event.set()

    @discord.ui.button(label="예", style=discord.ButtonStyle.success, emoji="⭕")
    async def yes(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._answer(interaction, "yes")

    @discord.ui.button(label="아니오", style=discord.ButtonStyle.danger, emoji="❌")
    async def no(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._answer(interaction, "no")

    @discord.ui.button(label="애매", style=discord.ButtonStyle.secondary, emoji="🤔")
    async def maybe(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._answer(interaction, "maybe")

    @discord.ui.button(label="이번 차례 제시어 보기", style=discord.ButtonStyle.secondary, emoji="🔎", row=1)
    async def turn_word(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _show_turn_word(self.game, interaction, self.turn_no)

    @discord.ui.button(label="다음 차례로", style=discord.ButtonStyle.primary, emoji="▶️", row=1)
    async def next_turn(self, interaction: discord.Interaction, button: discord.ui.Button):
        g = self.game
        if interaction.user.id not in (g.turn_player.id, g.host.id):
            return await interaction.response.send_message("질문자 또는 호스트만 넘길 수 있습니다.", ephemeral=True)
        if g.turn_no != self.turn_no or g.phase != "answer":
            return await interaction.response.send_message("이미 끝난 질문입니다.", ephemeral=True)
        await interaction.response.defer()
        g.answer_event.set()


# ==========================================================
#  Cog
# ==========================================================
class YangCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.games: dict[int, YangGame | str] = {}

    @app_commands.command(name="양세찬", description="참가자를 모집해 양세찬 게임(내 제시어 맞히기)을 시작합니다.")
    @app_commands.guild_only()
    @app_commands.describe(방식="제시어를 정하는 방식")
    @app_commands.choices(방식=[
        app_commands.Choice(name="서로지정 (다음 사람의 제시어를 정해줌)", value="assign"),
        app_commands.Choice(name="랜덤 (봇이 무작위 배정)", value="random"),
    ])
    async def yang(self, interaction: discord.Interaction,
                   방식: app_commands.Choice[str] | None = None):
        channel_id = interaction.channel_id
        if channel_id in self.games:
            return await interaction.response.send_message("❌ 이 채널에서 이미 양세찬 게임이 모집 중이거나 진행 중입니다.", ephemeral=True)
        mode = 방식.value if 방식 else "assign"
        self.games[channel_id] = "lobby"

        async def on_start(inter: discord.Interaction, players: list[discord.Member]):
            game = YangGame(self, inter.channel, inter.user, players, mode)
            self.games[channel_id] = game
            game.task = asyncio.create_task(game.run())

        async def on_close():
            if self.games.get(channel_id) == "lobby":
                self.games.pop(channel_id, None)

        mode_text = "서로지정" if mode == "assign" else "랜덤"
        desc = (f"방식: **{mode_text}**\n"
                "내 제시어는 나만 모릅니다! 자기 차례에 질문 1개를 하거나 정답을 맞혀보세요.")
        view = LobbyView(interaction.user, "양세찬 게임", MIN_PLAYERS, MAX_PLAYERS,
                         on_start=on_start, on_close=on_close, description=desc, color=COLOR)
        await interaction.response.send_message(embed=view.build_embed(), view=view)
        view.message = await interaction.original_response()

    @app_commands.command(name="양세찬종료", description="이 채널에서 진행 중인 양세찬 게임을 종료하고 제시어를 공개합니다.")
    @app_commands.guild_only()
    async def yang_stop(self, interaction: discord.Interaction):
        game = self.games.get(interaction.channel_id)
        if not isinstance(game, YangGame):
            return await interaction.response.send_message("이 채널에서 진행 중인 양세찬 게임이 없습니다.", ephemeral=True)
        perms = interaction.channel.permissions_for(interaction.user)
        if interaction.user.id != game.host.id and not perms.manage_messages:
            return await interaction.response.send_message("호스트 또는 메시지 관리 권한이 있는 사람만 종료할 수 있습니다.", ephemeral=True)
        if game.task:
            game.task.cancel()
        self.games.pop(interaction.channel_id, None)
        await interaction.response.send_message("⛔ 양세찬 게임을 종료합니다.")
        if game.words:
            await game.finish()

    def cog_unload(self):
        for game in self.games.values():
            if isinstance(game, YangGame) and game.task:
                game.task.cancel()


async def setup(bot):
    await bot.add_cog(YangCommands(bot))
