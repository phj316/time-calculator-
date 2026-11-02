# 계산 API 라우트, 시연 모드(now 지정) 처리
#
# 실행: .venv\Scripts\python -m uvicorn main:app --app-dir backend --reload
# 브라우저: http://localhost:8000  (frontend/ 를 같이 서빙)
#
# 지금은 화면 흐름 확인용 골격이다. ODsay(#2)·역 검색(#7)·역산(#4)·상태 판정(#6)이
# 붙기 전까지 아래 STUB 표시 부분이 더미 값을 돌려준다.
# 더미 시간표도 실제와 같은 흐름(train_filter → find_last_train_chain → reverse_calc)을 거친다.

from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from logic.reverse_calc import find_last_train_chain, reverse_calc
from logic.train_filter import filter_trains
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

# STUB(#2, #3): ODsay·시간표 연동 전까지 쓰는 더미 구간·시간표 (홍대입구→대화, week-05 ④ walking skeleton 값)
# stops는 탑승역 → 하차역 순서 (경의중앙선은 중간역 일부 생략).
# 3호선 23:45 주엽행은 #5 제외 확인용 가상 열차: 남지 않으면 막차가 23:36 → 23:45로 바뀐다.
DUMMY_SEGMENTS = [
    {
        "line": "경의중앙선", "from": "홍대입구", "to": "대곡", "rideMinutes": 22,
        "stops": ["홍대입구", "가좌", "디지털미디어시티", "수색", "능곡", "대곡"],
        "trains": [
            {"depart": "22:48", "destination": "문산"},
            {"depart": "23:08", "destination": "일산"},
            {"depart": "23:28", "destination": "문산"},
        ],
    },
    {
        "line": "3호선", "from": "대곡", "to": "대화", "rideMinutes": 14,
        "stops": ["대곡", "백석", "마두", "정발산", "주엽", "대화"],
        "trains": [
            {"depart": "23:10", "destination": "대화"},
            {"depart": "23:36", "destination": "대화"},
            {"depart": "23:45", "destination": "주엽"},
        ],
    },
]
DUMMY_TRANSFER_WALK_MINUTES = [3]  # 대곡 환승 도보


class CalcRequest(BaseModel):
    departure: str
    arrival: str
    dayType: str = "WEEKDAY"  # WEEKDAY | SATURDAY | HOLIDAY
    walkMinutes: int = Field(default=7, ge=0)
    bufferMinutes: int = Field(default=5, ge=0)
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

    route, excluded = _find_dummy_last_route()
    if route is None:
        raise HTTPException(status_code=502, detail="NO_CONNECTING_TRAIN")

    result = reverse_calc(route["segments"], req.walkMinutes, req.bufferMinutes)
    wake_up = result.wake_up_minutes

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
        "totalMinutes": result.total_minutes,
        "now": to_hhmm(now),
        "selectedRoute": route,
        "excludedTrains": excluded,
        "isDummy": True,
    }


def _find_dummy_last_route() -> tuple[dict | None, list[dict]]:
    """더미 구간마다 못 타는 열차를 거르고(#5) 이어지는 막차 조합을 고른다."""
    segments, excluded = [], []
    for seg in DUMMY_SEGMENTS:
        filtered = filter_trains(seg["trains"], seg["stops"], line=seg["line"])
        excluded.extend(filtered.excluded)
        segments.append({
            "line": seg["line"], "from": seg["from"], "to": seg["to"], "rideMinutes": seg["rideMinutes"],
            "departures": [t["depart"] for t in filtered.kept],
        })

    chain = find_last_train_chain(segments, DUMMY_TRANSFER_WALK_MINUTES)
    if chain is None:
        return None, excluded
    return {"segments": chain, "transfers": [s["to"] for s in chain[:-1]]}, excluded


# API 라우트 뒤에 마운트해야 /api/* 가 가려지지 않는다
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
