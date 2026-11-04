import os, json, requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
KEY = os.getenv("HOLIDAY_API_KEY")
URL = "https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo"
OUT = Path("resources/holiday_cache")
OUT.mkdir(parents=True, exist_ok=True)

for month in ("10", "12"):
    r = requests.get(URL, params={
        "serviceKey": KEY, "solYear": "2026", "solMonth": month,
        "_type": "json", "numOfRows": 50,
    }, timeout=5)
    print(month, "월 상태코드:", r.status_code)
    print(r.text[:800])
    path = OUT / f"holiday_2026{month}.json"
    path.write_text(r.text, encoding="utf-8")
    print("저장:", path, "\n")