import asyncio
import discord
from discord import app_commands
from discord.ext import commands, tasks
import datetime
import os
import re
from database import get_all_values

class ScheduleCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.schedule_data = []

        # .env에서 채널 id 가져오기
        channel_id_str = os.getenv("ANNOUNCE_CHANNEL_ID")
        self.announce_channel_id = int(channel_id_str) if channel_id_str else None

        # 봇 시동할 때 일정 데이터 불러오기
        asyncio.create_task(self.load_schedule_data())

        # 지정된 시간에 알림 루프
        self.daily_anniversary.start()

    # 시트에서 일정 데이터 불러오기
    async def load_schedule_data(self):
        try:
            rows = await get_all_values("일정")

            new_data = []
            for row in rows[1:]: # 1행은 헤더
                if len(row) >= 2:
                    name = row[0].strip()
                    date_str = row[1].strip()
                    is_repeat = (row[2].strip().upper() == 'O') if len(row) > 2 else False
                    desc = row[3].strip() if len(row) > 3 else ""

                    if name and date_str:
                        new_data.append({
                            "name": name,
                            "date_str": date_str,
                            "is_repeat": is_repeat,
                            "desc": desc
                        })

            self.schedule_data = new_data
            print(f"일정 데이터 {len(self.schedule_data)}개 로드 완료")

        except Exception as e:
            print(f"일정 데이터 로드 실패: {e}")
        

    
    # /동기화
    @app_commands.command(name="동기화", description="DB 시트에서 경마, 일정 데이터를 최신으로 불러옵니다.")
    async def sync_all_data(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        try:
            await self.load_schedule_data()

            # 경마 데이터 갱신
            racing_msg = "경마 데이터 동기화 실패"
            racing_cog = self.bot.get_cog("RacingCommands")
            if racing_cog:
                await racing_cog.load_racing_data()
                racing_msg = f"경마 {len(racing_cog.char_data)}명"
            
            await interaction.followup.send(f"구글 시트 데이터 동기화 완료!\n`일정 {len(self.schedule_data)}개`\n`{racing_msg}`")
        
        except Exception as e:
            await interaction.followup.send(f"동기화 중 오류가 발생했습니다. 관리자에게 문의해주세요: {e}")

    # 날짜 검증 함수
    def is_today(self, date_string: str, is_repeat: bool, now: datetime.datetime) -> bool:
        # 문자열에서 숫자만 추출
        nums = [int(n) for n in re.findall(r"\d+", date_string)]
        if len(nums) < 2:
            return False
        
        # 뒤에서 두개가 월, 일
        m, d = nums[-2], nums[-1]

        if is_repeat:
            # 매년 반복
            return m == now.month and d == now.day
        else:
            # 매년 반복 아님 / 연도 적혀있음 
            if len(nums) >= 3:
                y = nums[-3]
                if y < 100: y += 2000 # 260313 같은 두 자리 년도 대응
                return y == now.year and m == now.month and d == now.day
            
            # 매년 반복 아님 / 연도 없음 > 올해로 간주 
            else:
                return m == now.month and d == now.day
    
    kst_tz = datetime.timezone(datetime.timedelta(hours=9))

    # ===============================
    #  알림 띄울 시간 설정
    # ===============================
    target_time = datetime.time(hour=12, minute=0, second=0, tzinfo=kst_tz)

    @tasks.loop(time=target_time)
    async def daily_anniversary(self):
        # tasks.loop 안에서 예외가 나면 루프가 영구히 멈추므로 반드시 잡아준다.
        try:
            await self.send_daily_anniversary()
        except Exception as e:
            print(f"[일정 알림] 오류 발생 (내일 다시 시도합니다): {e!r}")

    async def send_daily_anniversary(self):
        print("\n설정된 시간에 도달하여 알림 프로세스를 시작합니다.")

        # 채널 id 체크
        if not self.announce_channel_id:
            print("[오류] .env 파일에 채널 id가 설정되지 않았습니다.")

            return
        
        channel = self.bot.get_channel(self.announce_channel_id)
        if not channel:
            try:
                channel = await self.bot.fetch_channel(self.announce_channel_id)
            
            except discord.NotFound:
                print(f"ID가 {self.announce_channel_id}인 채널을 찾을 수 없습니다.")
                return
            
            except discord.Forbidden:
                print("해당 채널에 봇이 메시지를 보낼 권한이 없습니다.")
                return
            
        print("구글 시트에서 최신 일정 데이터를 갱신합니다...")
        await self.load_schedule_data()

        now = datetime.datetime.now(self.kst_tz)
        today_events = []

        # 오늘 날짜와 일치하는 이벤트 필터링
        for ev in self.schedule_data:
            if self.is_today(ev["date_str"], ev["is_repeat"], now):
                today_events.append(ev)
        
        if not today_events:
            print(f"오늘({now.month}/{now.day})은 등록된 일정이 없어 메시지를 보내지 않습니다.")
            return
        
        print(f"오늘 일정 {len(today_events)}개를 감지했습니다. 디스코드에 메시지를 전송합니다.")
        date_title = now.strftime("%m월 %d일")

        embed = discord.Embed(
            title=f"{date_title} : 오늘의 일정",
            color=0x00B9C1
        )
        embed.set_thumbnail(url="https://i.imgur.com/pi6uN27.png") # 신살자 심볼

        for ev in today_events:
            desc = ev["desc"] if ev["desc"] else "오늘의 일정입니다."

            embed.add_field(name=f"`{ev['name']}`", value=desc, inline=False)
        
        await channel.send(embed=embed)
        print("메시지 전송 완료!\n")

    
    @daily_anniversary.before_loop
    async def before_daily_anniversary(self):
        await self.bot.wait_until_ready()

# 셋업 함수
async def setup(bot):
    await bot.add_cog(ScheduleCommands(bot))

