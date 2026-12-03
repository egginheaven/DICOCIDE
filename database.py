import asyncio
import gspread
import os
from dotenv import load_dotenv

load_dotenv()

SCOPES =[
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

# 서비스 계정 키를 통해 구글 API 인증
gc = gspread.service_account(filename="credentials.json", scopes=SCOPES)

# 스프레드시트 열기
SPREADSHEET_ID = os.getenv("SPREADSHEET_ID")
spreadsheet = gc.open_by_key(SPREADSHEET_ID)


# ---------------------------------------------------------
# gspread는 동기(blocking) 라이브러리라서 그대로 부르면 시트 응답을 기다리는 동안
# 봇 전체가 멈춥니다. (디스코드 연결이 끊기는 원인 중 하나)
# 아래 함수들은 별도 스레드에서 실행해서 봇이 멈추지 않게 합니다.
# ---------------------------------------------------------
async def get_all_values(sheet_name: str):
    return await asyncio.to_thread(lambda: spreadsheet.worksheet(sheet_name).get_all_values())


async def append_row(sheet_name: str, row: list):
    return await asyncio.to_thread(lambda: spreadsheet.worksheet(sheet_name).append_row(row))
