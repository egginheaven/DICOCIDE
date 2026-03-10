import discord
from discord import app_commands
from discord.ext import commands
import random
from datetime import datetime, timezone, timedelta
from database import spreadsheet

# 기본 이미지 주소
DEFAULT_IMAGE_URL = "https://imgur.com/EknpgY4.png" 

class SupplyCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="보급", description="확률에 따라 랜덤으로 보급 아이템을 획득합니다.")
    async def supply(self, interaction: discord.Interaction):
        await interaction.response.defer() # 응답 대기 상태

        try:
            worksheet = spreadsheet.worksheet("보급")
            rows = worksheet.get_all_values()

            if len(rows) < 2:
                await interaction.followup.send("❌ 보급 창고가 텅 비어 있습니다. 보급 시트에 데이터가 있는지 확인하세요.")

                return
            
            items = []
            weights = []

            # 2행부터 처리 (1행은 헤더)
            for row in rows[1:]:
                item_name = row[0].strip() if len(row) > 0 else ""
                frequency_str = row[1].strip() if len(row) > 1 else "0"
                description = row[2].strip() if len(row) > 2 else ""
                image_url = row[3].strip() if len(row) > 3 else ""

                if not item_name or not frequency_str.isdigit() or int(frequency_str) <= 0:
                    continue

                frequency = int(frequency_str)
                item_data = {
                    "name": item_name,
                    "description": description,
                    "image" : image_url if image_url else DEFAULT_IMAGE_URL
                }

                items.append(item_data)
                weights.append(frequency)

            if not items:
                await interaction.followup.send("❌ 보급품의 상태가 이상합니다. 유효한 보급 아이템 데이터가 없습니다.")

                return
            
            # 아이템 1개 랜덤 추출
            selected_item = random.choices(items, weights=weights, k=1)[0]

            # 닉네임
            user_name = interaction.user.display_name

            # 시간
            kst = timezone(timedelta(hours=9))
            current_time = datetime.now(kst).strftime("%Y년 %m월 %d일 %H:%M")

            # 임베드 생성
            embed = discord.Embed(
                title=f"{user_name}의 보급 결과",
                color=0x00B9C1 # 디어드 색상 
            )
            embed.add_field(name="날짜", value=f"`{current_time}`", inline=False)
            embed.add_field(name="아이템명", value=f"`{selected_item['name']}`", inline=False)
            if selected_item['description']:
                embed.add_field(name="설명", 
                                value=f"`{selected_item['description']}`", inline=False)
            embed.set_thumbnail(url=selected_item['image'])

            await interaction.followup.send(embed=embed)
        
        except Exception as e:
            await interaction.followup.send(f"❌ 까마귀가 길을 잃었습니다. 보급 중 오류가 발생했습니다: {e}")

async def setup(bot):
    await bot.add_cog(SupplyCommands(bot))