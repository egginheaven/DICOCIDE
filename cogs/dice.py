import discord
from discord import app_commands
from discord.ext import commands
import random
import re

class DiceCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="주사위", description="주사위를 굴립니다. (예: 2d6, 2d6+2, 26dx4)")
    @app_commands.describe(expression="주사위 식 (예: 2d6, 3d8+2, 26dx4)")
    async def roll_dice(self, interaction: discord.Interaction, expression: str):
        # 입력된 식에서 공백을 모두 제거하고 소문자로 변환하여 처리하기 쉽게 만듭니다.
        expr = expression.replace(" ", "").lower()
        
        # 더블크로스 식 (폭발형 주사위 NdxM) 체크
        # 패턴 분석: 숫자 + dx(또는 dx) + 숫자 + (선택사항: +-*숫자)
        dx_match = re.match(r"^(\d+)dx(\d+)(?:([\+\-\*])(\d+))?$", expr)
        if dx_match:
            return await self.roll_dx(interaction, expression, dx_match)

        # 일반 주사위 식 (NdM) 체크
        # 패턴 분석: 숫자 + d + 숫자 + (선택사항: +-*숫자)
        std_match = re.match(r"^(\d+)d(\d+)(?:([\+\-\*])(\d+))?$", expr)
        if std_match:
            return await self.roll_standard(interaction, expression, std_match)

        # 인식할 수 없는 포맷인 경우
        await interaction.response.send_message(
            "❌ 잘못된 주사위 식입니다. `NdM` (예: 2d6+2) 또는 `NdxM` (예: 5dx4) 형식으로 입력해주세요.", 
            ephemeral=True
        )

    # -----------------------------------------------------
    # 더블크로스 굴림 처리 함수
    # -----------------------------------------------------
    async def roll_dx(self, interaction: discord.Interaction, original_expr: str, match):
        n = int(match.group(1))     # 주사위 개수
        c = int(match.group(2))     # 크리티컬 수치 (M)
        op = match.group(3)         # 연산자 (+, -, *)
        mod = int(match.group(4)) if match.group(4) else 0 # 연산할 숫자

        if n <= 0 or n > 200:
            return await interaction.response.send_message("❌ 주사위 개수는 1개 이상, 200개 이하여야 합니다.", ephemeral=True)
        if c <= 1 or c > 10:
            return await interaction.response.send_message("❌ 크리티컬치는 2 이상, 10 이하여야 합니다.", ephemeral=True)

        total = 0
        steps =[]
        current_n = n

        while current_n > 0:
            # 주사위를 굴리고 보기 좋게 오름차순 정렬합니다.
            rolls =[random.randint(1, 10) for _ in range(current_n)]
            rolls.sort()
            
            # 크리티컬 수치 이상인 주사위 개수 파악
            crits = [r for r in rolls if r >= c]
            
            # 리스트를 텍스트로 변환할 때 띄어쓰기를 없애서 [1,2,3] 형태로 만듭니다.
            rolls_str = str(rolls).replace(" ", "")
            
            if crits:
                # 크리티컬이 1개라도 터지면 이번 턴의 합산값은 10으로 고정
                total += 10
                steps.append(f"10{rolls_str}")
                current_n = len(crits) # 다음 턴에는 터진 개수만큼만 굴림
            else:
                # 크리티컬이 안 터졌다면 나온 눈 중 최댓값만 더하고 루프 종료
                max_roll = max(rolls)
                total += max_roll
                steps.append(f"{max_roll}{rolls_str}")
                break

        # 과정 텍스트 합치기 (예: 10[1,2]+10[3,4]+5[5])
        result_str = "+".join(steps)
        
        # 추가 수학 연산이 있을 경우 반영
        if op:
            if op == '+': total += mod
            elif op == '-': total -= mod
            elif op == '*': total *= mod
            result_str += f"{op}{mod}"
        
        # 출력 메시지 구성
        display_expr = original_expr.replace(" ", "").upper()
        msg = f"`{display_expr}` ＞ {result_str} ＞ **{total}**"
        
        # 디스코드 메시지 제한(2000자)을 넘길 경우 대비
        if len(msg) > 1900:
            msg = f"`{display_expr}` ＞[주사위 결과가 너무 길어 생략됨] ＞ **{total}**"

        await interaction.response.send_message(msg)

    # -----------------------------------------------------
    # 일반 주사위 굴림 처리 함수
    # -----------------------------------------------------
    async def roll_standard(self, interaction: discord.Interaction, original_expr: str, match):
        n = int(match.group(1))     # 주사위 개수
        m = int(match.group(2))     # 주사위 면수
        op = match.group(3)         # 연산자 (+, -, *)
        mod = int(match.group(4)) if match.group(4) else 0

        if n <= 0 or n > 100:
            return await interaction.response.send_message("❌ 주사위 개수는 1개 이상, 100개 이하여야 합니다.", ephemeral=True)
        if m <= 1 or m > 1000:
            return await interaction.response.send_message("❌ 주사위 면수는 2 이상, 1000 이하여야 합니다.", ephemeral=True)

        # 주사위 굴리기
        rolls = [random.randint(1, m) for _ in range(n)]
        dice_sum = sum(rolls)
        total = dice_sum
        
        # 리스트 출력 모양 맞추기 ([5, 1])
        rolls_str = str(rolls)

        op_str = ""
        if op:
            if op == '+': total += mod
            elif op == '-': total -= mod
            elif op == '*': total *= mod
            op_str = f"{op}{mod}"

        display_expr = original_expr.replace(" ", "").lower()
        
        # 출력 메시지
        msg = f"`{display_expr}` ＞ {rolls_str}{op_str} ＞ **{total}**"

        if len(msg) > 1900:
            msg = f"`{display_expr}` ＞ [주사위 결과가 너무 길어 생략됨] ＞ **{total}**"

        await interaction.response.send_message(msg)

# 셋업 함수
async def setup(bot):
    await bot.add_cog(DiceCommands(bot))