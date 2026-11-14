# 계산 API 라우트, 시연 모드(now 지정) 처리
#
# 실행: .venv\Scripts\python -m uvicorn main:app --app-dir backend --reload
# 브라우저: http://localhost:8000  (frontend/ 를 같이 서빙, / 는 t2 화면 frontend/t2-flow/ 로 보냄)
#          예전 React 화면은 http://localhost:8000/index.html
#
# /api/calculate 는 실제 경로(ODsay)·시간표(CSV/TAGO)로 계산한다 (route_service.py).
# 요청에 useDummy=true 를 넣으면 아래 더미 시간표로 계산한다 (API 없이 화면 확인용).
# 상태(OK/SOON/NOW/MISSED)는 status_judge(#6)가 정한다.
#
# 도착 목표 시각(arriveBy)을 주면 진짜 막차 결과는 그대로 두고,
# '도착역에 그 시각까지 닿는 가장 늦은 열차' 기준 결과를 target에 같이 담는다.

from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import route_service
from data import station_repo, timetable_repo
from data.env import load_env
from logic.reverse_calc import find_last_train_chain, reverse_calc
from logic.status_judge import judge_status
from logic.train_filter import filter_trains
from logic.time_utils import to_hhmm, to_minutes

load_env()  # backend/.env 의 API 키를 서버 시작 때 한 번 읽는다

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"



@asynccontextmanager
async def lifespan(app: FastAPI):
    # 시간표 CSV(6초가량)를 다 읽은 뒤에 요청을 받는다.
    # 읽는 도중에 계산 요청이 오면 CSV를 한 번 더 읽느라 첫 계산이 20초까지 걸렸다 (2026-11-06 확인)
    route_service.warm_up()
    yield


app = FastAPI(title="막차연산알림", lifespan=lifespan)


# useDummy=true 일 때 쓰는 더미 구간·시간표 (홍대입구→대화, week-05 ④ walking skeleton 값)
# stops는 탑승역 → 하차역 순서 (경의중앙선은 중간역 일부 생략).
# 3호선 23:45 주엽행은 #5 제외 확인용 가상 열차: 남지 않으면 막차가 23:36 → 23:45로 바뀐다.
# 22:28 경의중앙선·22:55 3호선은 귀가 목표 시각 확인용: 목표가 이르면 이 조합(23:09 대화 도착)을 고른다.
DUMMY_SEGMENTS = [
    {
        "line": "경의중앙선", "from": "홍대입구", "to": "대곡", "rideMinutes": 22,
        "stops": ["홍대입구", "가좌", "디지털미디어시티", "수색", "능곡", "대곡"],
        "trains": [
            {"depart": "22:28", "destination": "문산"},
            {"depart": "22:48", "destination": "문산"},
            {"depart": "23:08", "destination": "일산"},
            {"depart": "23:28", "destination": "문산"},
        ],
    },
    {
        "line": "3호선", "from": "대곡", "to": "대화", "rideMinutes": 14,
        "stops": ["대곡", "백석", "마두", "정발산", "주엽", "대화"],
        "trains": [
            {"depart": "22:55", "destination": "대화"},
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
    transferBufferMinutes: int = Field(default=2, ge=0)  # 환승마다 도보 외에 더 두는 여유 (팀 결정: 2분)
    now: str | None = None  # 시연 모드: "HH:MM"으로 현재 시각 지정
    simulateFailure: bool = False  # 시연 모드: API 실패 경로(AC-5) 확인용
    useDummy: bool = False  # 시연 모드: 실제 경로 대신 아래 더미 시간표로 계산
    arriveBy: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")  # 도착역 도착 목표 "HH:MM". 없으면 막차만


@app.get("/api/stations")
def search_stations(q: str = ""):
    return station_repo.search_stations(q)


@app.get("/api/default-day-type")
def default_day_type():
    return timetable_repo.day_type_for(datetime.now())


@app.post("/api/calculate")
def calculate(req: CalcRequest):
    if req.simulateFailure:
        raise HTTPException(status_code=502, detail="ROUTE_FAILED")

    arrive_by = None
    if req.arriveBy:
        try:
            arrive_by = to_minutes(req.arriveBy)
        except ValueError:
            raise HTTPException(status_code=422, detail="arriveBy는 HH:MM 형식이어야 함")

    if req.useDummy:
        route, excluded, target_route = _find_dummy_last_route(req.transferBufferMinutes, arrive_by)
        if route is None:
            raise HTTPException(status_code=502, detail="NO_CONNECTING_TRAIN")
    else:
        found = route_service.find_last_route(req.departure, req.arrival, req.dayType, req.transferBufferMinutes,
                                              arrive_by)
        if found.error:
            raise HTTPException(status_code=502, detail={"code": found.error, "message": found.message})
        route, excluded, target_route = found.route, found.excluded, found.target_route

    now = to_minutes(req.now or datetime.now().strftime("%H:%M"))
    main_result = _result_for(route, req, now)

    target = None
    if req.arriveBy:
        target = {"arriveBy": req.arriveBy, "found": target_route is not None}
        if target_route is not None:
            target.update(_result_for(target_route, req, now))
            target["sameAsLastTrain"] = _same_trains(target_route, route)

    return {
        **main_result,
        "now": to_hhmm(now),
        "excludedTrains": excluded,
        "isDummy": req.useDummy,
        "target": target,
    }


def _result_for(route: dict, req: CalcRequest, now: int) -> dict:
    """열차 조합 하나로 일어날 시각·상태·소요 시간을 계산한다."""
    result = reverse_calc(route["segments"], req.walkMinutes, req.bufferMinutes)
    return {
        "status": judge_status(result.wake_up_minutes, now),
        "wakeUpTime": to_hhmm(result.wake_up_minutes),
        "wakeUpMinutes": result.wake_up_minutes,
        "totalMinutes": result.total_minutes,
        "selectedRoute": route,
    }


def _same_trains(a: dict, b: dict) -> bool:
    return [(s["depart"], s["line"]) for s in a["segments"]] == [(s["depart"], s["line"]) for s in b["segments"]]


def _find_dummy_last_route(transfer_buffer_minutes: int = 0, arrive_by: int | None = None
                           ) -> tuple[dict | None, list[dict], dict | None]:
    """더미 구간마다 못 타는 열차를 거르고(#5) 이어지는 막차 조합을 고른다.
    arrive_by(도착역 기준, 운행일 분)를 주면 그 시각까지 도착하는 조합도 같이 고른다."""
    segments, excluded = [], []
    for seg in DUMMY_SEGMENTS:
        filtered = filter_trains(seg["trains"], seg["stops"], line=seg["line"])
        excluded.extend(filtered.excluded)
        segments.append({
            "line": seg["line"], "from": seg["from"], "to": seg["to"], "rideMinutes": seg["rideMinutes"],
            "departures": [t["depart"] for t in filtered.kept],
        })

    def as_route(chain):
        return None if chain is None else {"segments": chain, "transfers": [s["to"] for s in chain[:-1]]}

    route = as_route(find_last_train_chain(segments, DUMMY_TRANSFER_WALK_MINUTES, transfer_buffer_minutes))
    target = None
    if route is not None and arrive_by is not None:
        target = as_route(find_last_train_chain(segments, DUMMY_TRANSFER_WALK_MINUTES, transfer_buffer_minutes,
                                                arrive_by))
    return route, excluded, target


# 첫 화면은 t2 화면 (팀 결정: 시연은 t2로 함)
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/t2-flow/")


# API 라우트 뒤에 마운트해야 /api/* 가 가려지지 않는다
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
