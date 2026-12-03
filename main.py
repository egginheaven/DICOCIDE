import discord
from discord.ext import commands
import logging
import os
import sys
from dotenv import load_dotenv

# 어느 폴더에서 실행하든 .env, credentials.json, cogs 를 찾을 수 있게 작업 폴더를 이 파일 위치로 고정
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# env 로드
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
# (선택) 서버 ID를 넣으면 그 서버에는 슬래시 명령어가 즉시 반영됩니다.
GUILD_ID = os.getenv("GUILD_ID")


class MyBot(commands.Bot):
    def __init__(self, message_content: bool = True):
        intents = discord.Intents.default()
        # 금칙어 게임에서 채팅 내용을 읽기 위해 필요 (개발자 포털에서 MESSAGE CONTENT INTENT 켜기)
        intents.message_content = message_content
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        for filename in sorted(os.listdir('./cogs')):
            if filename.endswith('.py') and not filename.startswith('_'):
                try:
                    await self.load_extension(f'cogs.{filename[:-3]}')
                    print(f"Loaded Cog: {filename}")
                except Exception as e:
                    # 기능 하나가 고장나도 봇 전체가 꺼지지 않도록
                    print(f"[오류] {filename} 로드 실패: {e!r}")

        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            print(f"Slash commands synced to guild {GUILD_ID}.")
        else:
            # 전역 동기화: 반영까지 최대 1시간이 걸릴 수 있습니다.
            await self.tree.sync()
            print("Slash commands synced.")

    async def on_ready(self):
        print(f"Logged in as {self.user} (ID: {self.user.id})")
        print("Bot is ready!")


def run(message_content: bool = True):
    bot = MyBot(message_content=message_content)
    # discord.py는 네트워크가 끊기면 스스로 재접속합니다 (reconnect=True 기본값).
    # 그래도 프로세스가 죽으면 systemd가 다시 살려줍니다. (deploy/ 폴더 참고)
    bot.run(TOKEN, log_level=logging.INFO)


# 봇 실행
if __name__ == "__main__":
    if not TOKEN:
        print("[오류] .env 파일에 DISCORD_TOKEN이 없습니다.")
        sys.exit(1)
    try:
        run(message_content=True)
    except discord.PrivilegedIntentsRequired:
        print(
            "\n[경고] 개발자 포털에서 MESSAGE CONTENT INTENT가 꺼져 있습니다.\n"
            "       금칙어 게임을 빼고 나머지 기능만으로 실행합니다.\n"
        )
        run(message_content=False)
