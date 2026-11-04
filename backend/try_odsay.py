import os, json, requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
KEY = os.getenv("ODSAY_API_KEY")
BASE = "https://api.odsay.com/v1/api"
OUT = Path("resources/odsay_cache")
OUT.mkdir(parents=True, exist_ok=True)

def call(name, **params):
    r = requests.get(f"{BASE}/{name}", params={"apiKey": KEY, **params}, timeout=5)
    data = r.json()
    print(json.dumps(data, ensure_ascii=False, indent=2)[:1500])
    return data

# 홍대입구 경의중앙선(1609) 문산 방면 시간표
data = call("subwayTimeTable", stationID=1609, wayCode=1)
path = OUT / "timetable_1609_way1.json"
path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("저장:", path)