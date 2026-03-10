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
# worksheet = spreadsheet.sheet1 