import discord
from discord import app_commands
from discord.ext import commands
import aiohttp
import re
import json
import html
from datetime import datetime, timezone, timedelta

class OhaasaCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.cached_date = None      
        self.cached_tweet = None     

    @app_commands.command(name="오하아사", description="오늘의 오하아사 운세 순위를 확인합니다.")
    async def ohaasa(self, interaction: discord.Interaction):
        await interaction.response.defer()

        # 한국 시간(KST) 기준으로 오늘 날짜 구하기
        kst = timezone(timedelta(hours=9))
        current_date = datetime.now(kst).strftime("%Y-%m-%d")

        # 만약 오늘 날짜로 이미 캐시된 데이터가 있다면 무제한 즉시 출력
        if self.cached_date == current_date and self.cached_tweet:
            embed = self.build_ohaasa_embed(self.cached_tweet, current_date, cached=True)
            return await interaction.followup.send(embed=embed)

        # 트위터 공식 임베드(위젯) API - 뉴스나 블로그에 타임라인 띄울 때 쓰는 합법적/안정적 경로
        url = "https://syndication.twitter.com/srv/timeline-profile/screen-name/Hi_Ohaasa"
        
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=headers) as response:
                    if response.status != 200:
                        return await interaction.followup.send("❌ 트위터 데이터를 불러올 수 없습니다. (접근 차단됨)")
                    
                    # 받아온 웹페이지 내용(HTML)
                    html_text = await response.text()

                    # JSON 데이터(트윗 목록)만 정규식으로 빼내기
                    match = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.+?)</script>', html_text)
                    if not match:
                        return await interaction.followup.send("❌ 트위터 구조가 변경되어 데이터를 찾을 수 없습니다.")

                    # 추출한 문자열을 파이썬 딕셔너리로 변환
                    data = json.loads(match.group(1))
                    
                    found_tweets =[]
                    
                    # JSON 내부를 재귀적으로 샅샅이 뒤져서 '오하아사 전체순위' 텍스트 찾기
                    def search_json(obj):
                        if isinstance(obj, str) and "오하아사 전체순위" in obj and len(obj) > 30:
                            found_tweets.append(obj)
                        elif isinstance(obj, dict):
                            for v in obj.values():
                                search_json(v)
                        elif isinstance(obj, list):
                            for item in obj:
                                search_json(item)

                    search_json(data)

                    if not found_tweets:
                        return await interaction.followup.send("❌ 오늘의 오하아사 순위 트윗이 아직 안 올라왔거나 갱신되지 않았습니다.")

                    # 가장 먼저 찾은(보통 가장 최신) 트윗 텍스트 가져오기
                    raw_text = found_tweets[0]
                    
                    # 텍스트에 섞여 있을 수 있는 HTML 태그(<br> 등) 및 특수문자 클리닝
                    clean_text = re.sub(r'<[^>]+>', '\n', raw_text)  # 태그를 줄바꿈으로 변경
                    clean_text = html.unescape(clean_text)           # &amp; 등의 기호를 일반 문자로 변환
                    clean_text = re.sub(r'\n+', '\n', clean_text)    # 연속된 여러 줄바꿈을 하나로 압축
                    clean_text = clean_text.strip()                  # 앞뒤 공백 제거

                    # 정상적으로 찾아냈다면 캐시 업데이트
                    self.cached_date = current_date
                    self.cached_tweet = clean_text

                    # 결과 출력
                    embed = self.build_ohaasa_embed(self.cached_tweet, current_date, cached=False)
                    await interaction.followup.send(embed=embed)

        except Exception as e:
            await interaction.followup.send(f"❌ 정보를 불러오는 중 오류가 발생했습니다: {e}")

    # 임베드 생성용 보조 함수
    def build_ohaasa_embed(self, text: str, date_str: str, cached: bool):
        display_text = text[:4000]

        embed = discord.Embed(
            title="오늘의 오하아사 순위",
            description=display_text,
            color=discord.Color.gold()
        )
        
        embed.set_footer(text=f"기준일: {date_str} | @Hi_Ohaasa")
        return embed

# 셋업 함수
async def setup(bot):
    await bot.add_cog(OhaasaCommands(bot))