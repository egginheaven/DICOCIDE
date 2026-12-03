"""
/마피아 : 참가자를 모집해서 마피아 게임을 진행합니다.

직업: 마피아 / 경찰 / 의사 / 시민
 - 참가자가 MAFIA2_MIN_PLAYERS명 이상이면 마피아 2명, 아니면 1명
 - 경찰 1명, 의사 1명, 나머지는 시민

진행: 밤 → 아침(결과 발표) → 낮 토론 → 투표 → 밤 → ...
 - 직업 확인, 밤 행동, 투표는 모두 '나만 보기(ephemeral)' 메시지로 처리되어 DM이 막혀 있어도 됩니다.
"""
import asyncio
import random
from collections import Counter
from typing import Dict, List, Optional, Set

import discord
from discord import app_commands
from discord.ext import commands

from game_utils import ACTIVE_CHANNELS, recruit, relative_time

# ===============================
#  게임 설정 (필요하면 숫자만 바꾸세요)
# ===============================
MIN_PLAYERS = 4             # 최소 인원 (마피아1 경찰1 의사1 시민1)
MAX_PLAYERS = 20
MAFIA2_MIN_PLAYERS = 7      # 이 인원 이상이면 마피아 2명
NIGHT_SECONDS = 60          # 밤 행동 제한 시간
DAY_SECONDS = 120           # 낮 토론 시간
VOTE_SECONDS = 60           # 투표 시간
REVEAL_ROLE_ON_DEATH = True # 죽은 사람의 직업을 공개할지

MAFIA, POLICE, DOCTOR, CITIZEN = "마피아", "경찰", "의사", "시민"
ROLE_EMOJI = {MAFIA: "🔪", POLICE: "👮", DOCTOR: "💉", CITIZEN: "🧑"}
ROLE_DESC = {
    MAFIA: "밤마다 동료와 함께 한 명을 골라 제거합니다. 마피아 수가 시민 측 수 이상이 되면 승리!",
    POLICE: "밤마다 한 명을 조사해서 마피아인지 알아낼 수 있습니다.",
    DOCTOR: "밤마다 한 명을 골라 마피아의 공격으로부터 지킵니다. (자기 자신도 가능)",
    CITIZEN: "특별한 능력은 없지만, 토론과 투표로 마피아를 찾아내세요!",
}
COLOR_NIGHT = 0x2C2F5B
COLOR_DAY = 0xF5B841
COLOR_INFO = 0x00B9C1


class GameStopped(Exception):
    pass


# =====================================================================
#  게임 상태
# =====================================================================
class MafiaGame:
    def __init__(self, channel: discord.abc.Messageable, host: discord.abc.User, players: List[discord.abc.User]):
        self.channel = channel
        self.host = host
        self.players: Dict[int, discord.abc.User] = {p.id: p for p in players}
        self.roles: Dict[int, str] = {}
        self.alive: Set[int] = set(self.players)

        self.phase = "setup"   # night / day / vote / end
        self.day = 0
        self.stopped = False
        self.event = asyncio.Event()   # 단계를 일찍 끝낼 때 사용
        self.phase_messages: List[discord.Message] = []

        # 밤 행동
        self.mafia_votes: Dict[int, int] = {}
        self.doctor_target: Optional[int] = None
        self.police_result: Optional[str] = None

        # 낮
        self.skip_votes: Set[int] = set()
        self.votes: Dict[int, int] = {}   # 투표자 -> 대상 (0 = 기권)

        self._assign_roles()

    # ---------------------------------------------------------
    def _assign_roles(self):
        ids = list(self.players)
        random.shuffle(ids)
        mafia_count = 2 if len(ids) >= MAFIA2_MIN_PLAYERS else 1
        roles = [MAFIA] * mafia_count + [POLICE, DOCTOR]
        roles += [CITIZEN] * (len(ids) - len(roles))
        self.roles = dict(zip(ids, roles))

    def name(self, uid: int) -> str:
        return self.players[uid].display_name

    def alive_with(self, role: str) -> List[int]:
        return [uid for uid in self.alive if self.roles[uid] == role]

    def alive_sorted(self) -> List[int]:
        return sorted(self.alive, key=lambda u: self.name(u))

    def winner(self) -> Optional[str]:
        mafia = len(self.alive_with(MAFIA))
        others = len(self.alive) - mafia
        if mafia == 0:
            return "시민"
        if mafia >= others:
            return "마피아"
        return None

    def role_text(self, uid: int) -> str:
        role = self.roles[uid]
        text = f"당신의 직업은 {ROLE_EMOJI[role]} **{role}** 입니다.\n{ROLE_DESC[role]}"
        if role == MAFIA:
            mates = [self.name(u) for u, r in self.roles.items() if r == MAFIA and u != uid]
            if mates:
                text += f"\n\n🤝 동료 마피아: **{', '.join(mates)}**"
        if uid not in self.alive:
            text += "\n\n💀 당신은 이미 사망했습니다. 채팅으로 정보를 흘리지 말아주세요!"
        return text

    # 밤 행동이 모두 끝났는지
    def night_complete(self) -> bool:
        if any(m not in self.mafia_votes for m in self.alive_with(MAFIA)):
            return False
        if self.alive_with(DOCTOR) and self.doctor_target is None:
            return False
        if self.alive_with(POLICE) and self.police_result is None:
            return False
        return True

    def vote_complete(self) -> bool:
        return all(uid in self.votes for uid in self.alive)

    # ---------------------------------------------------------
    async def wait_phase(self, seconds: float):
        self.event.clear()
        try:
            await asyncio.wait_for(self.event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        if self.stopped:
            raise GameStopped()

    def stop(self):
        self.stopped = True
        self.event.set()

    async def close_phase_messages(self):
        for msg in self.phase_messages:
            try:
                await msg.edit(view=None)
            except discord.HTTPException:
                pass
        self.phase_messages.clear()

    async def send(self, **kwargs) -> discord.Message:
        msg = await self.channel.send(**kwargs)
        if kwargs.get("view"):
            self.phase_messages.append(msg)
        return msg

    def death_line(self, uid: int) -> str:
        if REVEAL_ROLE_ON_DEATH:
            role = self.roles[uid]
            return f"**{self.name(uid)}**님의 직업은 {ROLE_EMOJI[role]} **{role}**였습니다."
        return ""

    # =================================================================
    #  메인 루프
    # =================================================================
    async def run(self):
        mafia_count = len([r for r in self.roles.values() if r == MAFIA])
        embed = discord.Embed(
            title="🔪 마피아 게임 시작!",
            description=(
                f"참가자 {len(self.players)}명 · 마피아 {mafia_count}명 · 경찰 1명 · 의사 1명 · "
                f"시민 {len(self.players) - mafia_count - 2}명\n\n"
                "아래 **[내 직업 확인]** 버튼을 눌러 자신의 직업을 확인하세요. (나에게만 보입니다)\n"
                "죽은 사람은 채팅을 자제해주세요."
            ),
            color=COLOR_INFO,
        )
        embed.add_field(name="참가자", value=" ".join(p.mention for p in self.players.values()), inline=False)
        await self.send(embed=embed, view=RoleView(self))

        try:
            while True:
                self.day += 1
                await self.night()
                if await self.check_end():
                    return
                await self.day_discussion()
                await self.vote()
                if await self.check_end():
                    return
        except GameStopped:
            await self.close_phase_messages()
            await self.channel.send(embed=self.result_embed("🛑 게임이 강제 종료되었습니다."))

    # ---------------------------------------------------------
    async def night(self):
        self.phase = "night"
        self.mafia_votes.clear()
        self.doctor_target = None
        self.police_result = None

        embed = discord.Embed(
            title=f"🌙 {self.day}번째 밤",
            description=(
                "밤이 되었습니다. 모두 **[밤 행동하기]** 버튼을 눌러주세요.\n"
                "(시민도 눌러야 누가 능력자인지 티가 나지 않습니다!)\n\n"
                f"⏰ 밤 종료: {relative_time(NIGHT_SECONDS)}"
            ),
            color=COLOR_NIGHT,
        )
        embed.add_field(name="생존자", value=self.alive_list_text(), inline=False)
        await self.send(embed=embed, view=NightView(self))

        await self.wait_phase(NIGHT_SECONDS)
        await self.close_phase_messages()

        # --- 밤 결과 계산 ---
        target = None
        if self.mafia_votes:
            target = random.choice(list(self.mafia_votes.values()))  # 의견이 갈리면 무작위

        if target is None:
            text = "조용한 밤이었습니다. 아무 일도 일어나지 않았습니다."
        elif target == self.doctor_target:
            text = f"마피아가 누군가를 노렸지만, 💉 의사의 치료로 **살아났습니다!**"
        else:
            self.alive.discard(target)
            text = f"💀 **{self.name(target)}**님이 마피아에게 살해당했습니다.\n{self.death_line(target)}"

        await self.channel.send(
            embed=discord.Embed(title=f"☀️ {self.day}번째 아침", description=text, color=COLOR_DAY)
        )

    # ---------------------------------------------------------
    async def day_discussion(self):
        self.phase = "day"
        self.skip_votes.clear()
        embed = discord.Embed(
            title=f"🗣️ {self.day}번째 낮 - 토론 시간",
            description=(
                "자유롭게 토론하며 마피아를 찾아내세요!\n"
                "생존자 과반이 **[토론 스킵]**을 누르면 바로 투표로 넘어갑니다.\n\n"
                f"⏰ 투표 시작: {relative_time(DAY_SECONDS)}"
            ),
            color=COLOR_DAY,
        )
        embed.add_field(name="생존자", value=self.alive_list_text(), inline=False)
        await self.send(embed=embed, view=DayView(self))
        await self.wait_phase(DAY_SECONDS)
        await self.close_phase_messages()

    # ---------------------------------------------------------
    async def vote(self):
        self.phase = "vote"
        self.votes.clear()
        embed = discord.Embed(
            title=f"🗳️ {self.day}번째 투표",
            description=(
                "처형할 사람을 아래 목록에서 골라주세요. (투표 내용은 결과 발표 전까지 비공개)\n"
                "시간 안에 다시 고르면 표가 바뀝니다. 최다 득표가 동률이거나 기권표보다 적으면 아무도 처형되지 않습니다.\n\n"
                f"⏰ 투표 마감: {relative_time(VOTE_SECONDS)}"
            ),
            color=COLOR_DAY,
        )
        await self.send(embed=embed, view=VoteView(self))
        await self.wait_phase(VOTE_SECONDS)
        await self.close_phase_messages()

        # --- 개표 ---
        tally = Counter(t for t in self.votes.values())
        lines = []
        for uid in self.alive_sorted():
            if tally.get(uid):
                lines.append(f"{self.name(uid)}: {tally[uid]}표")
        if tally.get(0):
            lines.append(f"기권: {tally[0]}표")
        not_voted = len(self.alive) - len(self.votes)
        if not_voted:
            lines.append(f"미투표: {not_voted}명")

        candidates = [(u, c) for u, c in tally.items() if u != 0]
        executed = None
        if candidates:
            top = max(c for _, c in candidates)
            tops = [u for u, c in candidates if c == top]
            if len(tops) == 1 and top > tally.get(0, 0):
                executed = tops[0]

        if executed is None:
            text = "투표 결과 아무도 처형되지 않았습니다."
        else:
            self.alive.discard(executed)
            text = f"⚖️ **{self.name(executed)}**님이 처형되었습니다.\n{self.death_line(executed)}"

        embed = discord.Embed(title="📢 투표 결과", description=text, color=COLOR_DAY)
        embed.add_field(name="득표", value="\n".join(lines) or "투표한 사람이 없습니다.", inline=False)
        await self.channel.send(embed=embed)

    # ---------------------------------------------------------
    async def check_end(self) -> bool:
        win = self.winner()
        if not win:
            return False
        self.phase = "end"
        title = "🎉 시민 팀 승리! 마피아를 모두 찾아냈습니다." if win == "시민" else "🔪 마피아 팀 승리! 마을이 마피아에게 넘어갔습니다."
        await self.channel.send(embed=self.result_embed(title))
        return True

    def result_embed(self, title: str) -> discord.Embed:
        embed = discord.Embed(title=title, color=COLOR_INFO)
        lines = []
        for uid, role in sorted(self.roles.items(), key=lambda x: [MAFIA, POLICE, DOCTOR, CITIZEN].index(x[1])):
            status = "" if uid in self.alive else " 💀"
            lines.append(f"{ROLE_EMOJI[role]} {role} - {self.players[uid].mention}{status}")
        embed.add_field(name="직업 공개", value="\n".join(lines), inline=False)
        return embed

    def alive_list_text(self) -> str:
        return ", ".join(self.name(u) for u in self.alive_sorted())


# =====================================================================
#  버튼 / 선택 메뉴
# =====================================================================
async def check_player(game: MafiaGame, interaction: discord.Interaction, need_alive=True) -> bool:
    uid = interaction.user.id
    if uid not in game.players:
        await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        return False
    if need_alive and uid not in game.alive:
        await interaction.response.send_message("💀 이미 사망했습니다.", ephemeral=True)
        return False
    return True


class RoleButton(discord.ui.Button):
    def __init__(self, game: MafiaGame):
        super().__init__(label="내 직업 확인", style=discord.ButtonStyle.secondary, emoji="🃏")
        self.game = game

    async def callback(self, interaction: discord.Interaction):
        if not await check_player(self.game, interaction, need_alive=False):
            return
        await interaction.response.send_message(self.game.role_text(interaction.user.id), ephemeral=True)


class RoleView(discord.ui.View):
    def __init__(self, game: MafiaGame):
        super().__init__(timeout=None)
        self.add_item(RoleButton(game))


# ---------------- 밤 ----------------
class NightView(discord.ui.View):
    def __init__(self, game: MafiaGame):
        super().__init__(timeout=None)
        self.game = game
        self.night_no = game.day
        self.add_item(RoleButton(game))

    @discord.ui.button(label="밤 행동하기", style=discord.ButtonStyle.primary, emoji="🌙")
    async def act(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = self.game
        if game.phase != "night" or game.day != self.night_no:
            return await interaction.response.send_message("지금은 밤이 아닙니다.", ephemeral=True)
        if not await check_player(game, interaction):
            return
        uid = interaction.user.id
        role = game.roles[uid]

        if role == CITIZEN:
            return await interaction.response.send_message(
                "🧑 시민은 밤에 할 일이 없습니다. 아침이 올 때까지 기다려주세요.", ephemeral=True
            )

        if role == POLICE and game.police_result is not None:
            return await interaction.response.send_message(
                f"이번 밤에는 이미 조사했습니다.\n{game.police_result}", ephemeral=True
            )

        if role == MAFIA:
            targets = [u for u in game.alive_sorted() if game.roles[u] != MAFIA]
            info = "🔪 오늘 밤 제거할 사람을 고르세요."
            mates = [u for u in game.alive_with(MAFIA) if u != uid]
            for m in mates:
                picked = game.mafia_votes.get(m)
                info += f"\n🤝 {game.name(m)}님의 선택: **{game.name(picked) if picked else '아직 안 고름'}**"
            if mates:
                info += "\n(의견이 다르면 둘 중 무작위로 결정됩니다.)"
        elif role == POLICE:
            targets = [u for u in game.alive_sorted() if u != uid]
            info = "👮 조사할 사람을 고르세요. (한 밤에 한 번)"
        else:  # DOCTOR
            targets = game.alive_sorted()
            info = "💉 오늘 밤 지킬 사람을 고르세요. (자기 자신 가능)"

        view = discord.ui.View(timeout=NIGHT_SECONDS + 10)
        view.add_item(NightSelect(game, self.night_no, role, targets))
        await interaction.response.send_message(info, view=view, ephemeral=True)


class NightSelect(discord.ui.Select):
    def __init__(self, game: MafiaGame, night_no: int, role: str, targets: List[int]):
        options = [discord.SelectOption(label=game.name(u)[:100], value=str(u)) for u in targets[:25]]
        super().__init__(placeholder="대상을 선택하세요", options=options)
        self.game = game
        self.night_no = night_no
        self.role = role

    async def callback(self, interaction: discord.Interaction):
        game = self.game
        uid = interaction.user.id
        if game.phase != "night" or game.day != self.night_no or uid not in game.alive:
            return await interaction.response.edit_message(content="밤이 이미 끝났습니다.", view=None)
        target = int(self.values[0])
        if target not in game.alive:
            return await interaction.response.edit_message(content="이미 죽은 사람입니다.", view=None)

        if self.role == MAFIA:
            game.mafia_votes[uid] = target
            msg = f"🔪 **{game.name(target)}**님을 지목했습니다. (밤이 끝나기 전까지 버튼을 다시 눌러 바꿀 수 있습니다)"
        elif self.role == DOCTOR:
            game.doctor_target = target
            msg = f"💉 **{game.name(target)}**님을 지킵니다. (밤이 끝나기 전까지 바꿀 수 있습니다)"
        else:  # POLICE
            if game.police_result is not None:
                return await interaction.response.edit_message(content=f"이미 조사했습니다.\n{game.police_result}", view=None)
            is_mafia = game.roles[target] == MAFIA
            game.police_result = (
                f"🔍 **{game.name(target)}**님은 **{'마피아입니다! 🔪' if is_mafia else '마피아가 아닙니다.'}**"
            )
            msg = game.police_result

        await interaction.response.edit_message(content=msg, view=None)
        if game.night_complete():
            game.event.set()


# ---------------- 낮 ----------------
class DayView(discord.ui.View):
    def __init__(self, game: MafiaGame):
        super().__init__(timeout=None)
        self.game = game
        self.day_no = game.day
        self.add_item(RoleButton(game))

    @discord.ui.button(label="토론 스킵", style=discord.ButtonStyle.secondary, emoji="⏩")
    async def skip(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = self.game
        if game.phase != "day" or game.day != self.day_no:
            return await interaction.response.send_message("지금은 토론 시간이 아닙니다.", ephemeral=True)
        if not await check_player(game, interaction):
            return
        game.skip_votes.add(interaction.user.id)
        need = len(game.alive) // 2 + 1
        count = len(game.skip_votes & game.alive)
        await interaction.response.send_message(f"⏩ 스킵에 찬성했습니다. ({count}/{need})", ephemeral=True)
        if count >= need:
            await game.channel.send(f"⏩ 생존자 과반({count}명)이 스킵에 찬성해 투표로 넘어갑니다!")
            game.event.set()


# ---------------- 투표 ----------------
class VoteView(discord.ui.View):
    def __init__(self, game: MafiaGame):
        super().__init__(timeout=None)
        self.add_item(VoteSelect(game))
        self.add_item(RoleButton(game))


class VoteSelect(discord.ui.Select):
    def __init__(self, game: MafiaGame):
        options = [discord.SelectOption(label=game.name(u)[:100], value=str(u)) for u in game.alive_sorted()[:24]]
        options.append(discord.SelectOption(label="기권", value="0", emoji="🙅"))
        super().__init__(placeholder="처형할 사람을 고르세요", options=options)
        self.game = game
        self.day_no = game.day

    async def callback(self, interaction: discord.Interaction):
        game = self.game
        if game.phase != "vote" or game.day != self.day_no:
            return await interaction.response.send_message("투표가 이미 끝났습니다.", ephemeral=True)
        if not await check_player(game, interaction):
            return
        target = int(self.values[0])
        game.votes[interaction.user.id] = target
        label = "기권" if target == 0 else f"{game.name(target)}님"
        await interaction.response.send_message(
            f"🗳️ **{label}**에게 투표했습니다. ({len(game.votes)}/{len(game.alive)}명 투표 완료)", ephemeral=True
        )
        if game.vote_complete():
            game.event.set()


# =====================================================================
#  명령어
# =====================================================================
class MafiaCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.games: Dict[int, MafiaGame] = {}

    @app_commands.command(name="마피아", description="참가자를 모집해서 마피아 게임을 시작합니다.")
    async def mafia(self, interaction: discord.Interaction):
        channel_id = interaction.channel_id
        if channel_id in ACTIVE_CHANNELS:
            return await interaction.response.send_message(
                f"이 채널에서는 이미 **{ACTIVE_CHANNELS[channel_id]}** 게임이 진행 중입니다.", ephemeral=True
            )
        ACTIVE_CHANNELS[channel_id] = "마피아"
        try:
            desc = (
                f"직업: 🔪마피아 👮경찰 💉의사 🧑시민\n"
                f"{MIN_PLAYERS}명부터 가능, {MAFIA2_MIN_PLAYERS}명 이상이면 마피아가 2명이 됩니다.\n"
                "[참가] 버튼을 눌러 참여하세요!"
            )
            players = await recruit(interaction, "마피아", MIN_PLAYERS, MAX_PLAYERS, desc)
            if not players:
                return
            game = MafiaGame(interaction.channel, interaction.user, players)
            self.games[channel_id] = game
            await game.run()
        except Exception as e:
            print(f"[마피아] 게임 중 오류: {e!r}")
            try:
                await interaction.channel.send(f"❌ 마피아 게임 중 오류가 발생해 게임을 종료합니다: {e}")
            except discord.HTTPException:
                pass
        finally:
            self.games.pop(channel_id, None)
            ACTIVE_CHANNELS.pop(channel_id, None)

    @app_commands.command(name="마피아종료", description="진행 중인 마피아 게임을 강제로 종료합니다. (방장 또는 관리자)")
    async def mafia_stop(self, interaction: discord.Interaction):
        game = self.games.get(interaction.channel_id)
        if not game:
            return await interaction.response.send_message("이 채널에서 진행 중인 마피아 게임이 없습니다.", ephemeral=True)
        perms = getattr(interaction.user, "guild_permissions", None)
        if interaction.user.id != game.host.id and not (perms and perms.manage_messages):
            return await interaction.response.send_message("방장 또는 관리자만 종료할 수 있습니다.", ephemeral=True)
        game.stop()
        await interaction.response.send_message("🛑 마피아 게임을 종료합니다.")


async def setup(bot):
    await bot.add_cog(MafiaCommands(bot))
