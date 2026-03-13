import discord
from discord import app_commands
from discord.ext import commands
import random
import asyncio
from typing import List
from database import spreadsheet

# 경마 트랙 길이
TRACK_LENGTH = 14

class RacingCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.char_data = {}
        # 봇이 켜질 때 시트 데이터를 미리 불러옴
        self.bot.loop.create_task(self.load_racing_data())

    # 시트에서 데이터 읽어오기 함수
    async def load_racing_data(self):
        try:
            worksheet = spreadsheet.worksheet("경마")
            rows = worksheet.get_all_values()
            
            new_data = {}
            # 1행은 헤더이므로 제외하고 반복
            for row in rows[1:]:
                if len(row) >= 2:
                    name = row[0].strip()
                    emoji_id = row[1].strip()
                    if name:
                        new_data[name] = emoji_id
            
            self.char_data = new_data
            print(f"경마 데이터 {len(self.char_data)}명 로드 완료")
        except Exception as e:
            print(f"경마 데이터 로드 실패: {e}")

    # 오토컴플리트(자동완성) 함수
    async def player_autocomplete(self, interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        choices =[]
        for name in self.char_data.keys():
            if current.lower() in name.lower():
                choices.append(app_commands.Choice(name=name, value=name))
        return choices[:25]

    """
    # 데이터 수동 새로고침 명령어
    @app_commands.command(name="경마동기화", description="경마 캐릭터 데이터를 구글 시트에서 새롭게 불러옵니다.")
    async def sync_racing_data(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.load_racing_data()
        await interaction.followup.send(f"✅ 구글 시트에서 {len(self.char_data)}명의 캐릭터 데이터를 동기화했습니다.")
    """

    # 메인 경마 명령어
    @app_commands.command(name="경마", description="선택한 캐릭터들로 경마를 진행합니다.")
    @app_commands.describe(
        player1="첫 번째 참가자",
        player2="두 번째 참가자",
        player3="세 번째 참가자 (선택)",
        player4="네 번째 참가자 (선택)",
        player5="다섯 번째 참가자 (선택)"
    )
    @app_commands.autocomplete(
        player1=player_autocomplete,
        player2=player_autocomplete,
        player3=player_autocomplete,
        player4=player_autocomplete,
        player5=player_autocomplete,
    )
    async def racing(self, interaction: discord.Interaction, player1: str, player2: str, player3: str = None, player4: str = None, player5: str = None):
        players_input =[player1, player2, player3, player4, player5]
        players =[]
        for p in players_input:
            if p and p not in players:
                players.append(p)
        
        if len(players) < 2:
            await interaction.response.send_message("❌ 서로 다른 참가자가 최소 2명 이상 필요합니다.", ephemeral=True)
            return

        await interaction.response.defer()

        racers =[]
        for p in players:
            # 시트에서 값을 가져옴
            emoji_raw = self.char_data.get(p)
            
            # 이모지 없는 캐릭터면 기본 말 이모지 적용
            if not emoji_raw: 
                emoji_raw = "🐎"
            
            if emoji_raw.isdigit():
                emoji_str = f"<:char:{emoji_raw}>"
            else:
                emoji_str = emoji_raw
            
            racers.append({
                "name": p,
                "emoji": emoji_str,
                "pos": 0,
            })
            
        # 트랙 그리기 내부 함수 (마크다운 수정됨)
        def generate_board(status_msg: str):
            lines =[f"**{status_msg}**"]
            for r in racers:
                display_pos = min(r["pos"], TRACK_LENGTH)
                
                left_space = "　" * (TRACK_LENGTH - display_pos)
                right_space = "　" * display_pos

                # left_str = f"`{left_space}`" if left_space else ""
                # right_str = f"`{right_space}`" if right_space else ""
                
                lines.append(f"|{left_space}{r['emoji']}{right_space}| `{r['name']}`")
            return "\n".join(lines)

        msg = await interaction.followup.send(generate_board("⏳ 3초 후 경기를 시작합니다."))
        for i in [2, 1]:
            await asyncio.sleep(1)
            await msg.edit(content=generate_board(f"⏳ {i}초 후 경기를 시작합니다."))
        
        await asyncio.sleep(1)
        await msg.edit(content=generate_board("🏁 경기 시작합니다!"))

        finished_racers =[]
        
        while len(finished_racers) < len(racers):
            await asyncio.sleep(1.5)
            
            for r in racers:
                if r["pos"] < TRACK_LENGTH:
                    r["pos"] += random.randint(0, 3)

            just_finished = [r for r in racers if r["pos"] >= TRACK_LENGTH and r not in finished_racers]
            
            if just_finished:
                random.shuffle(just_finished)
                just_finished.sort(key=lambda x: x["pos"], reverse=True)
                finished_racers.extend(just_finished)
            
            await msg.edit(content=generate_board("🏁 경기 진행 중..."))

        await asyncio.sleep(1)
        
        medals = ["🥇", "🥈", "🥉"]
        result_parts =[]
        for i, r in enumerate(finished_racers):
            # i가 0, 1, 2일 때는 메달을, 그 이상일 때는 (i+1)위 텍스트를 부여
            rank_display = medals[i] if i < 3 else f"{i + 1}위"
            result_parts.append(f"{rank_display} {r['name']}")

        result_text = " ".join(result_parts)
        
        final_board = generate_board("🏆 경기 종료합니다.")
        await msg.edit(content=f"{final_board}\n\n{result_text}")

# 셋업 함수
async def setup(bot):
    await bot.add_cog(RacingCommands(bot))