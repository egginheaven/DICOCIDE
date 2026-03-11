import discord
from discord import app_commands
from discord.ext import commands
import random
from database import spreadsheet

# 모달 클래스 정의 (단어습득하는신살자)
class MemeModal(discord.ui.Modal, title="봇에게 새로운 디어밈을 학습시킵니다."):
    meme_input = discord.ui.TextInput(
        label="학습시킬 밈 내용을 입력하세요",
        style=discord.TextStyle.paragraph,
        placeholder="여기에 자유롭게 입력하세요.",
        required=True
    )


    async def on_submit(self, interaction: discord.Interaction):
        # 구글 시트에 데이터를 쓰는 동안 시간이 걸릴 수 있으므로 defer 처리
        await interaction.response.defer()

        try:
            worksheet = spreadsheet.worksheet("디어밈")
            
            worksheet.append_row([self.meme_input.value])

            # 결과 안내 임베드 생성
            embed = discord.Embed(
                title="단어 습득 완료",
                description=f"디어밈 시트에 새로운 밈이 추가되었습니다.\n\n`{self.meme_input.value}`",
                color=0x00B9C1
            )
            await interaction.followup.send(embed=embed)

        except Exception as e:
            await interaction.followup.send(f"❌ 밈 학습 중 오류가 발생했습니다: {e}")


# ---------------------------------------------------------
# 명령어 Cog 클래스
# ---------------------------------------------------------
class StoryMemeCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # /스토리
    @app_commands.command(name="스토리", description="DEICIDE의 스토리 스크립트를 랜덤하게 한 줄 가져옵니다.")
    async def story(self, interaction: discord.Interaction):
        await interaction.response.defer()

        try:
            worksheet = spreadsheet.worksheet("스크립트")
            rows = worksheet.get_all_values()

            if len(rows) < 2:
                await interaction.followup.send("❌ 스크립트 시트에 데이터가 부족합니다.")
                return

            headers = rows[0]  # 1행은 헤더
            valid_cells =[]

            # 2행부터 모든 행과 열을 순회하며 빈 셀 걸러내기
            for row in rows[1:]:
                for col_idx, cell_value in enumerate(row):
                    # .strip()을 통해 공백만 있는 문자열도 거름
                    if cell_value.strip():
                        # 해당 셀이 속한 열의 헤더 이름 가져오기 (헤더보다 데이터 열이 길 경우를 대비해 예외처리)
                        header_name = headers[col_idx].strip() if col_idx < len(headers) else "알 수 없음"
                        valid_cells.append({
                            "content": cell_value.strip(),
                            "header": header_name
                        })

            if not valid_cells:
                await interaction.followup.send("❌ 스크립트 시트에 유효한 텍스트가 없습니다.")
                return

            # 랜덤으로 셀 하나 추출
            selected_cell = random.choice(valid_cells)

            # 제목 없이 내용(description)만 있는 임베드 생성
            embed = discord.Embed(
                description=selected_cell["content"],
                color=0x00B9C1
            )
            # 최하단에 해당 열의 헤더 이름 덧붙이기
            embed.set_footer(text=selected_cell["header"])

            await interaction.followup.send(embed=embed)

        except Exception as e:
            await interaction.followup.send(f"❌ 스토리 불러오기 실패: {e}")

    # /디어밈
    @app_commands.command(name="디어밈", description="저장된 디어밈 중 하나를 랜덤으로 출력합니다.")
    async def dear_meme(self, interaction: discord.Interaction):
        await interaction.response.defer()

        try:
            worksheet = spreadsheet.worksheet("디어밈")
            rows = worksheet.get_all_values()

            valid_cells =[]

            # 헤더 없이 1열로만 구성된 데이터
            for row in rows:
                # row가 존재하고 첫 번째 열(row[0])에 의미 있는 텍스트가 있을 경우
                if row and row[0].strip():
                    valid_cells.append(row[0].strip())

            if not valid_cells:
                await interaction.followup.send("❌ 디어밈 시트에 저장된 밈이 없습니다.")
                return

            # 랜덤 추출
            selected_meme = random.choice(valid_cells)

            # 제목 없이 내용만 있는 임베드
            embed = discord.Embed(
                description=selected_meme,
                color=0x00B9C1
            )

            await interaction.followup.send(embed=embed)

        except Exception as e:
            await interaction.followup.send(f"❌ 디어밈 불러오기 실패: {e}")

    # /단어습득하는신살자
    @app_commands.command(name="단어습득하는신살자", description="봇에게 새로운 디어밈을 학습시킵니다.")
    async def learn_word(self, interaction: discord.Interaction):
        await interaction.response.send_modal(MemeModal())
    
    # /한마디
    @app_commands.command(name="한마디", description="신살자의 한마디를 랜덤하게 하나 가져옵니다.")
    async def dear_phrase(self, interaction: discord.Interaction):
        await interaction.response.defer()

        try:
            worksheet = spreadsheet.worksheet("한마디")
            rows = worksheet.get_all_values()

            valid_cells =[]

            for row in rows:
                if row and row[0].strip():
                    valid_cells.append(row[0].strip())

            if not valid_cells:
                await interaction.followup.send("❌ 한마디 시트에 저장된 한마디가 없습니다.")
                return

            # 랜덤 추출
            selected_meme = random.choice(valid_cells)

            # 제목 없이 내용만 있는 임베드
            embed = discord.Embed(
                description=selected_meme,
                color=0x00B9C1
            )

            await interaction.followup.send(embed=embed)

        except Exception as e:
            await interaction.followup.send(f"❌ 한마디 불러오기 실패: {e}")


# 셋업 함수 (main.py에서 이 모듈을 로드할 때 실행됨)
async def setup(bot):
    await bot.add_cog(StoryMemeCommands(bot))