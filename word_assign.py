"""
'서로 제시어 정해주기' 공용 단계 (금칙어 게임, 양세찬 게임에서 사용)

players[i] 가 players[i+1] 의 단어를 정해주고, 제한 시간 안에 못 정하면 랜덤 단어를 배정합니다.
"""
import asyncio
import random
import re

import discord


def normalize(text: str) -> str:
    """띄어쓰기/특수문자 제거 + 소문자화"""
    return re.sub(r"[\W_]+", "", text).lower()


class WordAssigner:
    def __init__(self, players: list[discord.Member], word_label: str, min_len: int, max_len: int,
                 time_limit: int, default_words: list[str], placeholder: str = ""):
        self.players = players
        self.word_label = word_label        # 예: "금칙어", "제시어"
        self.min_len = min_len
        self.max_len = max_len
        self.time_limit = time_limit
        self.default_words = default_words
        self.placeholder = placeholder
        self.words: dict[int, str] = {}
        self.open = False
        self.done_event = asyncio.Event()
        n = len(players)
        self.target_of: dict[int, discord.Member] = {players[i].id: players[(i + 1) % n] for i in range(n)}

    def random_word(self) -> str:
        used = {normalize(w) for w in self.words.values()}
        pool = [w for w in self.default_words if normalize(w) not in used] or self.default_words
        return random.choice(pool)

    def assign_all_random(self) -> dict[int, str]:
        for p in self.players:
            self.words[p.id] = self.random_word()
        return self.words

    async def run(self, channel, color: int, extra_desc: str = "") -> dict[int, str]:
        """버튼 메시지를 보내고 모두 정하거나 시간이 끝날 때까지 기다린 뒤 {플레이어 id: 단어} 반환"""
        self.open = True
        embed = discord.Embed(
            title=f"✏️ {self.word_label} 정하기",
            description=(f"각자 **[{self.word_label} 정하기]** 버튼을 눌러 지정된 상대의 {self.word_label}를 정해주세요. "
                         f"({self.min_len}글자 이상, 제한 시간 {self.time_limit}초)\n"
                         "누구의 것을 정할지는 버튼을 누르면 알려드립니다.\n"
                         f"시간 안에 정하지 않으면 랜덤 단어가 배정됩니다.{extra_desc}"),
            color=color,
        )
        view = AssignView(self)
        msg = await channel.send(embed=embed, view=view)
        try:
            await asyncio.wait_for(self.done_event.wait(), timeout=self.time_limit)
        except asyncio.TimeoutError:
            pass
        self.open = False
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
            await channel.send(f"⏰ {self.word_label}가 정해지지 않은 {len(missing)}명에게는 랜덤 단어가 배정되었습니다.")
        return self.words


class AssignView(discord.ui.View):
    def __init__(self, assigner: WordAssigner):
        super().__init__(timeout=assigner.time_limit + 10)
        self.assigner = assigner
        self.assign.label = f"{assigner.word_label} 정하기"

    @discord.ui.button(label="정하기", style=discord.ButtonStyle.primary, emoji="✏️")
    async def assign(self, interaction: discord.Interaction, button: discord.ui.Button):
        a = self.assigner
        if not a.open:
            return await interaction.response.send_message(f"{a.word_label} 정하기 시간이 끝났습니다.", ephemeral=True)
        target = a.target_of.get(interaction.user.id)
        if not target:
            return await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        await interaction.response.send_modal(WordModal(a, target))


class WordModal(discord.ui.Modal):
    def __init__(self, assigner: WordAssigner, target: discord.Member):
        super().__init__(title=f"{target.display_name[:30]} 님의 {assigner.word_label}")
        self.assigner = assigner
        self.target = target
        self.word = discord.ui.TextInput(
            label=f"{target.display_name[:30]} 님의 {assigner.word_label} ({assigner.min_len}글자 이상)",
            min_length=assigner.min_len, max_length=assigner.max_len,
            placeholder=assigner.placeholder or None,
            default=assigner.words.get(target.id),
        )
        self.add_item(self.word)

    async def on_submit(self, interaction: discord.Interaction):
        a = self.assigner
        if not a.open:
            return await interaction.response.send_message(f"{a.word_label} 정하기 시간이 끝났습니다.", ephemeral=True)
        word = self.word.value.strip()
        if len(normalize(word)) < a.min_len:
            return await interaction.response.send_message(
                f"❌ {a.word_label}는 띄어쓰기·특수문자를 제외하고 {a.min_len}글자 이상이어야 합니다. 다시 눌러주세요.",
                ephemeral=True)
        a.words[self.target.id] = word
        done = len(a.words)
        await interaction.response.send_message(
            f"✅ **{self.target.display_name}** 님의 {a.word_label}를 **「{word}」** 로 정했습니다. "
            f"(시간 내 다시 눌러 변경 가능 · {done}/{len(a.players)}명 완료)", ephemeral=True)
        if done >= len(a.players):
            a.done_event.set()
