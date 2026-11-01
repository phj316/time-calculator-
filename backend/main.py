# 계산 API 라우트, 시연 모드(now 지정) 처리
#
# 실행: .venv\Scripts\python -m uvicorn main:app --app-dir backend --reload
# 브라우저: http://localhost:8000  (frontend/ 를 같이 서빙)
#
# 지금은 화면 흐름 확인용 골격이다. ODsay(#2)·역 검색(#7)·역산(#4)·상태 판정(#6)이
# 붙기 전까지 아래 STUB 표시 부분이 더미 값을 돌려준다.

from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from logic.time_utils import to_hhmm, to_minutes

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="막차연산알림")


# STUB(#7): station_repo + stations.json 완성 전까지 쓰는 샘플 역 목록
SAMPLE_STATIONS = [
    {"name": "홍대입구", "lines": ["2호선", "경의중앙선", "공항철도"]},
    {"name": "합정", "lines": ["2호선", "6호선"]},
    {"name": "신촌", "lines": ["2호선"]},
    {"name": "강남", "lines": ["2호선", "신분당선"]},
    {"name": "서울역", "lines": ["1호선", "4호선", "경의중앙선", "공항철도"]},
    {"name": "대곡", "lines": ["3호선", "경의중앙선"]},
    {"name": "대화", "lines": ["3호선"]},
    {"name": "구파발", "lines": ["3호선"]},
]

# STUB(#2, #5): ODsay 연동 전까지 쓰는 더미 막차 경로 (week-05 ④ walking skeleton 값)
DUMMY_ROUTE = {
    "segments": [
        {"line": "경의중앙선", "from": "홍대입구", "to": "대곡", "depart": "23:08", "arrive": "23:30"},
        {"line": "3호선", "from": "대곡", "to": "대화", "depart": "23:36", "arrive": "23:50"},
    ],
    "transfers": ["대곡"],
}
DUMMY_EXCLUDED = [
    {"line": "3호선", "depart": "23:45", "destination": "구파발", "reason": "목적지 미도달"},
]


class CalcRequest(BaseModel):
    departure: str
    arrival: str
    dayType: str = "WEEKDAY"  # WEEKDAY | SATURDAY | HOLIDAY
    walkMinutes: int = 7
    bufferMinutes: int = 5
    now: str | None = None  # 시연 모드: "HH:MM"으로 현재 시각 지정
    simulateFailure: bool = False  # 시연 모드: API 실패 경로(AC-5) 확인용


@app.get("/api/stations")
def search_stations(q: str = ""):
    q = q.strip()
    if not q:
        return []
    return [s for s in SAMPLE_STATIONS if q in s["name"]]


@app.post("/api/calculate")
def calculate(req: CalcRequest):
    if req.simulateFailure:
        raise HTTPException(status_code=502, detail="ROUTE_FAILED")

    segments = DUMMY_ROUTE["segments"]
    train_depart = to_minutes(segments[0]["depart"])
    final_arrive = to_minutes(segments[-1]["arrive"])

    # STUB(#4): reverse_calc 완성 후 교체
    wake_up = train_depart - req.walkMinutes - req.bufferMinutes
    total = req.walkMinutes + req.bufferMinutes + (final_arrive - train_depart)

    # STUB(#6): status_judge 완성 후 교체
    now = to_minutes(req.now or datetime.now().strftime("%H:%M"))
    remaining = wake_up - now
    if remaining < 0:
        status = "MISSED"
    elif remaining == 0:
        status = "NOW"
    elif remaining <= 10:
        status = "SOON"
    else:
        status = "OK"

    return {
        "status": status,
        "wakeUpTime": to_hhmm(wake_up),
        "wakeUpMinutes": wake_up,
        "totalMinutes": total,
        "now": to_hhmm(now),
        "selectedRoute": DUMMY_ROUTE,
        "excludedTrains": DUMMY_EXCLUDED,
        "isDummy": True,
    }


# API 라우트 뒤에 마운트해야 /api/* 가 가려지지 않는다
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
