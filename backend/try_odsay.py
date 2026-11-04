import os, json, requests
from dotenv import load_dotenv

load_dotenv()
KEY = os.getenv("ODSAY_API_KEY")
BASE = "https://api.odsay.com/v1/api"

def call(name, **params):
    r = requests.get(f"{BASE}/{name}", params={"apiKey": KEY, **params}, timeout=5)
    data = r.json()
    print(json.dumps(data, ensure_ascii=False, indent=2)[:2000])
    return data

# 1) 역 ID 찾기 (stationClass=2: 지하철)
call("searchStation", stationName="홍대입구", stationClass=2)
call("searchStation", stationName="대화", stationClass=2)
