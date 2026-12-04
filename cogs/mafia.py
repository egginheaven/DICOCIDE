"""
마피아 게임
- /마피아 : 참가자 모집 → 호스트가 시작
- /마피아종료 : 진행 중인 게임 강제 종료 (호스트 또는 메시지 관리 권한자)

직업: 마피아 / 경찰 / 의사 / 시민
- 참가자가 TWO_MAFIA_THRESHOLD명 이상이면 마피아 2명, 그 미만이면 1명
- 경찰 1명, 의사 1명, 나머지는 시민

진행: 밤(마피아 지목·경찰 조사·의사 보호) → 낮(토론 + 투표 처형) 반복
승리: 마피아가 모두 처형되면 시민 승리 / 마피아 수 ≥ 나머지 생존자 수면 마피아 승리
"""
import asyncio
import random

import discord
from discord import app_commands
from discord.ext import commands

from lobby import LobbyView

# ===============================
#  게임 설정 (원하는 대로 수정)
# ===============================
MIN_PLAYERS = 4             # 최소 인원
MAX_PLAYERS = 15            # 최대 인원
TWO_MAFIA_THRESHOLD = 7     # 이 인원 이상이면 마피아 2명
NIGHT_TIME = 60             # 밤 제한 시간(초)
DAY_TIME = 150              # 낮 토론+투표 제한 시간(초)
VOTE_REMINDER = 20          # 투표 마감 몇 초 전에 리마인드(투표 메뉴 재전송)할지

MAFIA, POLICE, DOCTOR, CITIZEN = "mafia", "police", "doctor", "citizen"
ROLE_NAME = {MAFIA: "마피아", POLICE: "경찰", DOCTOR: "의사", CITIZEN: "시민"}
ROLE_EMOJI = {MAFIA: "🔪", POLICE: "🚓", DOCTOR: "💉", CITIZEN: "🙂"}
ROLE_DESC = {
    MAFIA: "밤마다 한 명을 지목해 제거합니다. 마피아 수가 나머지 생존자 수 이상이 되면 승리합니다.",
    POLICE: "밤마다 한 명을 조사해 마피아인지 알아낼 수 있습니다.",
    DOCTOR: "밤마다 한 명(자신 포함)을 지정해 마피아의 공격으로부터 보호합니다.",
    CITIZEN: "특별한 능력은 없습니다. 토론과 투표로 마피아를 찾아내세요!",
}
COLOR = 0x8B0000


class MafiaGame:
    def __init__(self, cog: "MafiaCommands", channel: discord.abc.Messageable, host: discord.Member,
                 players: list[discord.Member]):
        self.cog = cog
        self.channel = channel
        self.host = host
        self.players = players
        self.alive: list[discord.Member] = list(players)
        self.roles: dict[int, str] = {}
        self.phase = "setup"   # setup / night / day / end
        self.day = 0
        self.task: asyncio.Task | None = None

        # 밤 행동 기록
        self.mafia_votes: dict[int, int] = {}   # 마피아 id -> 대상 id
        self.doctor_target: int | None = None
        self.police_done = False
        self.night_acted: set[int] = set()
        # 낮 투표 기록
        self.votes: dict[int, int] = {}         # 투표자 id -> 대상 id (0 = 기권)
        self.phase_event = asyncio.Event()

        self._assign_roles()

    # ---------- 유틸 ----------
    def _assign_roles(self):
        shuffled = list(self.players)
        random.shuffle(shuffled)
        mafia_count = 2 if len(shuffled) >= TWO_MAFIA_THRESHOLD else 1
        roles = [MAFIA] * mafia_count + [POLICE, DOCTOR]
        roles += [CITIZEN] * (len(shuffled) - len(roles))
        for member, role in zip(shuffled, roles):
            self.roles[member.id] = role

    def role_of(self, member_id: int) -> str:
        return self.roles.get(member_id, CITIZEN)

    def is_alive(self, member_id: int) -> bool:
        return any(m.id == member_id for m in self.alive)

    def is_player(self, member_id: int) -> bool:
        return member_id in self.roles

    def member(self, member_id: int) -> discord.Member | None:
        return next((m for m in self.players if m.id == member_id), None)

    def alive_with_role(self, role: str) -> list[discord.Member]:
        return [m for m in self.alive if self.role_of(m.id) == role]

    def role_text(self, member_id: int) -> str:
        role = self.role_of(member_id)
        text = f"{ROLE_EMOJI[role]} 당신의 직업은 **{ROLE_NAME[role]}** 입니다.\n{ROLE_DESC[role]}"
        if role == MAFIA:
            mates = [m.display_name for m in self.players if self.role_of(m.id) == MAFIA and m.id != member_id]
            if mates:
                text += f"\n\n🤝 동료 마피아: **{', '.join(mates)}**"
        if not self.is_alive(member_id):
            text += "\n\n💀 (현재 사망한 상태입니다)"
        return text

    def required_night_actors(self) -> set[int]:
        ids = {m.id for m in self.alive_with_role(MAFIA)}
        ids |= {m.id for m in self.alive_with_role(POLICE)}
        ids |= {m.id for m in self.alive_with_role(DOCTOR)}
        return ids

    def check_night_done(self):
        if self.required_night_actors() <= self.night_acted:
            self.phase_event.set()

    def check_vote_done(self):
        if all(m.id in self.votes for m in self.alive):
            self.phase_event.set()

    def winner(self) -> str | None:
        mafia = len(self.alive_with_role(MAFIA))
        others = len(self.alive) - mafia
        if mafia == 0:
            return "citizen"
        if mafia >= others:
            return "mafia"
        return None

    def alive_list_text(self) -> str:
        return ", ".join(m.display_name for m in self.alive)

    # ---------- 진행 ----------
    async def run(self):
        try:
            mafia_count = len(self.alive_with_role(MAFIA))
            embed = discord.Embed(
                title="🌆 마피아 게임 시작!",
                description=(f"참가자 {len(self.players)}명 · 마피아 {mafia_count}명 · 경찰 1명 · 의사 1명 · "
                             f"시민 {len(self.players) - mafia_count - 2}명\n\n"
                             "아래 **[내 직업 확인]** 버튼으로 자신의 직업을 확인하세요. (본인에게만 보입니다)\n"
                             "잠시 후 첫 번째 밤이 시작됩니다."),
                color=COLOR,
            )
            embed.add_field(name="참가자", value=self.alive_list_text(), inline=False)
            await self.channel.send(embed=embed, view=RoleCheckView(self))
            await asyncio.sleep(15)

            while True:
                self.day += 1
                await self.night_phase()
                if await self.check_end():
                    return
                await self.day_phase()
                if await self.check_end():
                    return
        except asyncio.CancelledError:
            raise
        except Exception as e:
            await self.channel.send(f"❌ 마피아 게임 진행 중 오류가 발생하여 게임을 종료합니다: {e}")
        finally:
            self.phase = "end"
            self.cog.games.pop(self.channel.id, None)

    async def night_phase(self):
        self.phase = "night"
        self.mafia_votes.clear()
        self.doctor_target = None
        self.police_done = False
        self.night_acted.clear()
        self.phase_event = asyncio.Event()

        embed = discord.Embed(
            title=f"🌙 {self.day}번째 밤",
            description=(f"모두 눈을 감습니다... (제한 시간 {NIGHT_TIME}초)\n\n"
                         "**[밤 행동하기]** 버튼을 누르세요. 시민도 눌러도 괜찮습니다(티 나지 않게!).\n"
                         "마피아·경찰·의사가 모두 행동하면 바로 아침이 됩니다."),
            color=0x1A1A40,
        )
        embed.add_field(name="생존자", value=self.alive_list_text(), inline=False)
        view = NightView(self)
        msg = await self.channel.send(embed=embed, view=view)
        try:
            await asyncio.wait_for(self.phase_event.wait(), timeout=NIGHT_TIME)
        except asyncio.TimeoutError:
            pass
        view.stop()
        await _disable_view(msg, view)

        # 마피아 대상 결정 (마피아끼리 의견이 다르면 그 중 무작위)
        target_id = random.choice(list(self.mafia_votes.values())) if self.mafia_votes else None

        self.phase = "day"
        if target_id is None:
            text = "조용한 밤이었습니다. 아무 일도 일어나지 않았습니다."
        elif target_id == self.doctor_target:
            text = "마피아의 습격이 있었지만, 의사의 치료로 누군가 목숨을 건졌습니다! 💉"
        else:
            victim = self.member(target_id)
            self.alive = [m for m in self.alive if m.id != target_id]
            text = f"💀 **{victim.display_name}** 님이 마피아에게 살해당했습니다."
        await self.channel.send(embed=discord.Embed(title=f"☀️ {self.day}번째 아침", description=text, color=0xF5C542))

    async def day_phase(self):
        self.phase = "vote"
        self.votes.clear()
        self.phase_event = asyncio.Event()

        embed = discord.Embed(
            title=f"🗳️ {self.day}번째 낮 - 토론 & 투표",
            description=(f"자유롭게 토론한 뒤 아래 메뉴에서 처형할 사람에게 투표하세요. (제한 시간 {DAY_TIME}초)\n"
                         "투표는 시간 내에 몇 번이든 바꿀 수 있고, 생존자 전원이 투표하면 바로 종료됩니다.\n"
                         "최다 득표자가 처형되며, **동률이면 아무도 처형되지 않습니다.**\n"
                         "※ 사망자는 채팅에 참여하지 말아 주세요!"),
            color=0xF5C542,
        )
        embed.add_field(name="생존자", value=self.alive_list_text(), inline=False)
        view = VoteView(self)
        msg = await self.channel.send(embed=embed, view=view)
        posted = [(msg, view)]

        # 1차 대기: 마감 VOTE_REMINDER초 전까지
        first_wait = max(DAY_TIME - VOTE_REMINDER, 0)
        try:
            await asyncio.wait_for(self.phase_event.wait(), timeout=first_wait)
        except asyncio.TimeoutError:
            # 투표 메시지가 채팅에 묻히지 않도록 맨 아래에 투표 메뉴를 다시 올림
            not_voted = [m for m in self.alive if m.id not in self.votes]
            mentions = " ".join(m.mention for m in not_voted)
            remind = discord.Embed(
                title=f"⏰ 투표 마감 {VOTE_REMINDER}초 전!",
                description=(f"아직 투표하지 않은 사람: {mentions}\n"
                             "아래 메뉴에서 바로 투표할 수 있습니다. (이미 투표했다면 변경도 가능)"),
                color=0xFF8C00,
            )
            remind_view = VoteView(self)
            remind_msg = await self.channel.send(embed=remind, view=remind_view)
            posted.append((remind_msg, remind_view))
            try:
                await asyncio.wait_for(self.phase_event.wait(), timeout=DAY_TIME - first_wait)
            except asyncio.TimeoutError:
                pass
        for m, v in posted:
            v.stop()
            await _disable_view(m, v)
        self.phase = "after_vote"

        # 집계 (기권 제외, 생존자 표만)
        tally: dict[int, int] = {}
        for voter_id, target_id in self.votes.items():
            if target_id and self.is_alive(voter_id) and self.is_alive(target_id):
                tally[target_id] = tally.get(target_id, 0) + 1

        lines = [f"{self.member(t).display_name}: {c}표" for t, c in sorted(tally.items(), key=lambda x: -x[1])]
        abstain = len(self.alive) - sum(tally.values())
        lines.append(f"기권/미투표: {abstain}표")
        result = "\n".join(lines)

        if not tally:
            text = "아무도 투표하지 않아 처형이 없습니다."
        else:
            top = max(tally.values())
            tops = [t for t, c in tally.items() if c == top]
            if len(tops) > 1:
                text = "최다 득표가 동률이라 아무도 처형되지 않았습니다."
            else:
                executed = self.member(tops[0])
                self.alive = [m for m in self.alive if m.id != executed.id]
                text = f"⚖️ **{executed.display_name}** 님이 처형되었습니다."
        embed = discord.Embed(title="🗳️ 투표 결과", description=f"{text}\n\n```\n{result}\n```", color=0xF5C542)
        await self.channel.send(embed=embed)

    async def check_end(self) -> bool:
        win = self.winner()
        if not win:
            return False
        self.phase = "end"
        if win == "mafia":
            title, color = "🔪 마피아 승리!", COLOR
        else:
            title, color = "🎉 시민 승리!", 0x2E8B57
        lines = []
        for m in self.players:
            role = self.role_of(m.id)
            dead = "" if self.is_alive(m.id) else " 💀"
            lines.append(f"{ROLE_EMOJI[role]} {m.display_name} - {ROLE_NAME[role]}{dead}")
        embed = discord.Embed(title=title, description="\n".join(lines), color=color)
        embed.set_footer(text=f"{self.day}일차에 게임이 종료되었습니다.")
        await self.channel.send(embed=embed)
        return True


async def _disable_view(msg: discord.Message, view: discord.ui.View):
    for item in view.children:
        item.disabled = True
    try:
        await msg.edit(view=view)
    except discord.HTTPException:
        pass


# ==========================================================
#  View / Select
# ==========================================================
class RoleCheckView(discord.ui.View):
    """게임 내내 직업을 다시 확인할 수 있는 버튼"""
    def __init__(self, game: MafiaGame):
        super().__init__(timeout=None)
        self.game = game

    @discord.ui.button(label="내 직업 확인", style=discord.ButtonStyle.secondary, emoji="🃏")
    async def check_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.game.is_player(interaction.user.id):
            return await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        await interaction.response.send_message(self.game.role_text(interaction.user.id), ephemeral=True)


class NightView(RoleCheckView):
    def __init__(self, game: MafiaGame):
        super().__init__(game)
        self.timeout = NIGHT_TIME + 10

    @discord.ui.button(label="밤 행동하기", style=discord.ButtonStyle.primary, emoji="🌙")
    async def night_action(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = self.game
        uid = interaction.user.id
        if not game.is_player(uid):
            return await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        if not game.is_alive(uid):
            return await interaction.response.send_message("💀 사망한 플레이어는 행동할 수 없습니다.", ephemeral=True)
        if game.phase != "night":
            return await interaction.response.send_message("지금은 밤이 아닙니다.", ephemeral=True)

        role = game.role_of(uid)
        if role == CITIZEN:
            return await interaction.response.send_message("🙂 시민은 밤에 할 일이 없습니다. 아침을 기다리세요.", ephemeral=True)
        if role == POLICE and game.police_done:
            return await interaction.response.send_message("🚓 오늘 밤은 이미 조사를 마쳤습니다.", ephemeral=True)

        if role == MAFIA:
            targets = [m for m in game.alive if game.role_of(m.id) != MAFIA]
            prompt = "🔪 오늘 밤 제거할 대상을 고르세요."
            mates_votes = [f"{game.member(mid).display_name} → {game.member(tid).display_name}"
                           for mid, tid in game.mafia_votes.items() if mid != uid]
            if mates_votes:
                prompt += "\n동료의 선택: " + ", ".join(mates_votes)
        elif role == POLICE:
            targets = [m for m in game.alive if m.id != uid]
            prompt = "🚓 조사할 대상을 고르세요."
        else:
            targets = list(game.alive)
            prompt = "💉 오늘 밤 보호할 대상을 고르세요. (자신도 가능)"

        view = discord.ui.View(timeout=NIGHT_TIME)
        view.add_item(NightTargetSelect(game, role, targets))
        await interaction.response.send_message(prompt, view=view, ephemeral=True)


class NightTargetSelect(discord.ui.Select):
    def __init__(self, game: MafiaGame, role: str, targets: list[discord.Member]):
        options = [discord.SelectOption(label=m.display_name[:100], value=str(m.id)) for m in targets[:25]]
        super().__init__(placeholder="대상 선택", options=options, min_values=1, max_values=1)
        self.game = game
        self.role = role

    async def callback(self, interaction: discord.Interaction):
        game = self.game
        uid = interaction.user.id
        if game.phase != "night" or not game.is_alive(uid):
            return await interaction.response.edit_message(content="이미 밤이 끝났습니다.", view=None)
        target_id = int(self.values[0])
        target = game.member(target_id)

        if self.role == MAFIA:
            game.mafia_votes[uid] = target_id
            msg = f"🔪 **{target.display_name}** 님을 지목했습니다. (밤이 끝나기 전까지 다시 눌러 변경 가능)"
        elif self.role == POLICE:
            if game.police_done:
                return await interaction.response.edit_message(content="🚓 오늘 밤은 이미 조사를 마쳤습니다.", view=None)
            game.police_done = True
            is_mafia = game.role_of(target_id) == MAFIA
            msg = (f"🚓 조사 결과: **{target.display_name}** 님은 "
                   + ("**마피아입니다!** 🔪" if is_mafia else "마피아가 **아닙니다.**"))
        else:
            game.doctor_target = target_id
            msg = f"💉 **{target.display_name}** 님을 보호합니다. (밤이 끝나기 전까지 다시 눌러 변경 가능)"

        game.night_acted.add(uid)
        await interaction.response.edit_message(content=msg, view=None)
        game.check_night_done()


class VoteView(RoleCheckView):
    def __init__(self, game: MafiaGame):
        super().__init__(game)
        self.timeout = DAY_TIME + 10
        options = [discord.SelectOption(label=m.display_name[:100], value=str(m.id)) for m in game.alive[:24]]
        options.append(discord.SelectOption(label="기권", value="0", emoji="🙅"))
        self.add_item(VoteSelect(game, options))


class VoteSelect(discord.ui.Select):
    def __init__(self, game: MafiaGame, options: list[discord.SelectOption]):
        super().__init__(placeholder="처형할 사람에게 투표하세요", options=options, min_values=1, max_values=1)
        self.game = game

    async def callback(self, interaction: discord.Interaction):
        game = self.game
        uid = interaction.user.id
        if not game.is_player(uid):
            return await interaction.response.send_message("이 게임의 참가자가 아닙니다.", ephemeral=True)
        if not game.is_alive(uid):
            return await interaction.response.send_message("💀 사망한 플레이어는 투표할 수 없습니다.", ephemeral=True)
        if game.phase != "vote":
            return await interaction.response.send_message("투표 시간이 아닙니다.", ephemeral=True)
        target_id = int(self.values[0])
        game.votes[uid] = target_id
        name = "기권" if target_id == 0 else game.member(target_id).display_name
        voted = sum(1 for m in game.alive if m.id in game.votes)
        await interaction.response.send_message(
            f"🗳️ **{name}** 에 투표했습니다. ({voted}/{len(game.alive)}명 투표 완료)", ephemeral=True)
        game.check_vote_done()


# ==========================================================
#  Cog
# ==========================================================
class MafiaCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.games: dict[int, MafiaGame | str] = {}   # 채널 id -> 게임 (모집 중이면 "lobby")

    @app_commands.command(name="마피아", description="참가자를 모집해 마피아 게임을 시작합니다.")
    @app_commands.guild_only()
    async def mafia(self, interaction: discord.Interaction):
        channel_id = interaction.channel_id
        if channel_id in self.games:
            return await interaction.response.send_message("❌ 이 채널에서 이미 마피아 게임이 모집 중이거나 진행 중입니다.", ephemeral=True)
        self.games[channel_id] = "lobby"

        async def on_start(inter: discord.Interaction, players: list[discord.Member]):
            game = MafiaGame(self, inter.channel, inter.user, players)
            self.games[channel_id] = game
            game.task = asyncio.create_task(game.run())

        async def on_close():
            if self.games.get(channel_id) == "lobby":
                self.games.pop(channel_id, None)

        desc = (f"직업: 🔪마피아 / 🚓경찰 / 💉의사 / 🙂시민\n"
                f"{TWO_MAFIA_THRESHOLD}명 이상이면 마피아가 2명이 됩니다.")
        view = LobbyView(interaction.user, "마피아 게임", MIN_PLAYERS, MAX_PLAYERS,
                         on_start=on_start, on_close=on_close, description=desc, color=COLOR)
        await interaction.response.send_message(embed=view.build_embed(), view=view)
        view.message = await interaction.original_response()

    @app_commands.command(name="마피아종료", description="이 채널에서 진행 중인 마피아 게임을 강제 종료합니다.")
    @app_commands.guild_only()
    async def mafia_stop(self, interaction: discord.Interaction):
        game = self.games.get(interaction.channel_id)
        if not isinstance(game, MafiaGame):
            return await interaction.response.send_message("이 채널에서 진행 중인 마피아 게임이 없습니다.", ephemeral=True)
        perms = interaction.channel.permissions_for(interaction.user)
        if interaction.user.id != game.host.id and not perms.manage_messages:
            return await interaction.response.send_message("호스트 또는 메시지 관리 권한이 있는 사람만 종료할 수 있습니다.", ephemeral=True)
        if game.task:
            game.task.cancel()
        self.games.pop(interaction.channel_id, None)
        roles = "\n".join(f"{ROLE_EMOJI[game.role_of(m.id)]} {m.display_name} - {ROLE_NAME[game.role_of(m.id)]}"
                          for m in game.players)
        await interaction.response.send_message(
            embed=discord.Embed(title="⛔ 마피아 게임이 강제 종료되었습니다.", description=roles, color=0x808080))

    def cog_unload(self):
        for game in self.games.values():
            if isinstance(game, MafiaGame) and game.task:
                game.task.cancel()


async def setup(bot):
    await bot.add_cog(MafiaCommands(bot))
