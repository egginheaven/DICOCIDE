import asyncio
import logging
import logging.handlers
import os
import sys

import discord
from discord.ext import commands
from dotenv import load_dotenv

# 항상 main.py가 있는 폴더 기준으로 동작 (systemd 등 어디서 실행해도 .env / credentials.json을 찾도록)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)

# env 로드
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

# ===============================
#  로그 설정 (콘솔 + logs/bot.log, 5MB x 3개 보관)
# ===============================
os.makedirs("logs", exist_ok=True)
formatter = logging.Formatter("[{asctime}] [{levelname:<8}] {name}: {message}", "%Y-%m-%d %H:%M:%S", style="{")
file_handler = logging.handlers.RotatingFileHandler("logs/bot.log", maxBytes=5 * 1024 * 1024,
                                                    backupCount=3, encoding="utf-8")
file_handler.setFormatter(formatter)
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(formatter)
logging.basicConfig(level=logging.INFO, handlers=[file_handler, console_handler])
log = logging.getLogger("bot")


class MyBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        # 금칙어 게임에서 채팅 내용을 읽기 위해 필요
        # (디스코드 개발자 포털 > Bot > Privileged Gateway Intents > MESSAGE CONTENT INTENT 켜기)
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        for filename in sorted(os.listdir("./cogs")):
            if filename.endswith(".py") and not filename.startswith("_"):
                # Cog 하나가 실패해도 봇 전체가 죽지 않도록 개별 처리
                try:
                    await self.load_extension(f"cogs.{filename[:-3]}")
                    log.info(f"Loaded Cog: {filename}")
                except Exception:
                    log.exception(f"Cog 로드 실패: {filename}")

        # 디스코드 서버에 슬래시 명령어 동기화 (전역 동기화, 반영까지 최대 1시간)
        try:
            synced = await self.tree.sync()
            log.info(f"Slash commands synced: {len(synced)}개")
        except Exception:
            log.exception("슬래시 명령어 동기화 실패")

    async def on_ready(self):
        log.info(f"Logged in as {self.user} (ID: {self.user.id}) - Bot is ready!")

    async def on_disconnect(self):
        log.warning("디스코드 연결이 끊어졌습니다. 자동으로 재연결을 시도합니다...")

    async def on_resumed(self):
        log.info("디스코드 연결이 복구되었습니다.")

    async def on_error(self, event_method, *args, **kwargs):
        # 이벤트 처리 중 예외가 나도 봇은 계속 동작하고, 로그만 남김
        log.exception(f"이벤트 처리 중 오류: {event_method}")


async def main():
    if not TOKEN:
        log.critical(".env 파일에 DISCORD_TOKEN이 없습니다.")
        sys.exit(1)

    bot = MyBot()

    @bot.tree.error
    async def on_app_command_error(interaction: discord.Interaction, error: discord.app_commands.AppCommandError):
        log.exception(f"슬래시 명령어 오류: /{interaction.command.name if interaction.command else '?'}",
                      exc_info=error)
        msg = f"❌ 명령어 처리 중 오류가 발생했습니다: {error}"
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    async with bot:
        # reconnect=True : 네트워크가 끊겨도 discord.py가 알아서 재접속
        await bot.start(TOKEN, reconnect=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except discord.PrivilegedIntentsRequired:
        log.critical("개발자 포털에서 MESSAGE CONTENT INTENT를 켜주세요! "
                     "(https://discord.com/developers/applications > 봇 선택 > Bot > Privileged Gateway Intents)")
        sys.exit(1)
    except discord.LoginFailure:
        log.critical("디스코드 토큰이 잘못되었습니다. .env의 DISCORD_TOKEN을 확인하세요.")
        sys.exit(1)
    except KeyboardInterrupt:
        log.info("봇을 종료합니다.")
    # 그 외 예외로 프로세스가 죽으면 systemd가 자동으로 재시작합니다.
