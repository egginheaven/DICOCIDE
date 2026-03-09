import discord
from discord.ext import commands
import os
from dotenv import load_dotenv

# env 로드 
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

class MyBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)
    
    async def setup_hook(self):
        for filename in os.listdir('./cogs'):
            if filename.endswith('.py'):
                await self.load_extension(f'cogs.{filename[:-3]}')
                print(f"Loaded Cog: {filename}")
        
        # 디스코드 서버에 슬래시 명령어 동기화 (전역 동기화)
        # 봇이 서버에 등록된 후 최대 1시간이 걸릴 수 있습니다.
        await self.tree.sync()
        print("Slash commands synced.")
    
    async def on_ready(self):
        print(f"Logged in as {self.user} (ID: {self.user.id})")
        print("Bot is ready!")

# 봇 실행
if __name__ == "__main__":
    bot = MyBot()
    bot.run(TOKEN)