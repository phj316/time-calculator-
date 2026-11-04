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

# 2) 지하철 경로 검색: 홍대입구(2호선, 239) → 대화(3호선, 310)
#    Sopt=1: 최단거리, Sopt=2: 최소환승
from pathlib import Path

out_dir = Path("resources/odsay_cache")
out_dir.mkdir(parents=True, exist_ok=True)

for sopt in (1, 2):
    data = call("subwayPath", CID=1000, SID=239, EID=310, Sopt=sopt)
    path = out_dir / f"subwayPath_239_310_sopt{sopt}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("저장:", path)