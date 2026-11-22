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
#
# 위치로 출발역 찾기: /api/nearest-stations(좌표 → 가까운 역), /api/places(장소 이름 → 좌표, 카카오),
# /api/recommend-departure(가까운 역마다 막차를 계산해 가장 늦게 일어나도 되는 역 추천)
#
# 플랜 B(plan_b_service.py): 막차를 타고 정상 경로로 갈 수 없을 때만 A안(바로 택시)·B안(갈 수 있는 데까지 열차 + 택시)을
# 계산한다. /api/calculate는 막차가 이미 떠났으면 planB를 같이 담고(NO_CONNECTING_TRAIN이면 에러 detail에),
# 결과 화면이 열려 있다가 막차가 떠나면 /api/plan-b를 따로 부른다.
#
# 알림 받기(캘린더): /api/alarm.ics 가 일어날 시각 일정 + 알림(10분 전, 정시)이 든 .ics 파일을 내려 준다.
# 폰 캘린더에 한 번 추가해 두면 화면을 꺼도 그 시각에 알림이 온다. 시각은 화면에서 UTC로 계산해 넘긴다.
#
# 가짜 모드(fake_mode.py): backend/.env에 FAKE_MODE=1이면 장소·역·그룹 방 막차를 가짜 데이터로 (API 키 없이 시연)
#
# 그룹 방(team_service.py): POST /api/rooms(방 만들기) · GET /api/rooms/{code}(멤버별 결과) ·
# POST /api/rooms/{code}/members(들어가기) · PATCH /api/rooms/{code}/members/{id}(본인 정보 수정, X-Member-Token)
# 방은 SQLite(resources/rooms.db)에 저장되고 다음 새벽 04:00에 사라진다.

import hashlib
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import fake_mode
import plan_b_service
import route_service
import team_service
from data import kakao_client, station_repo, subway_map, team_repo, timetable_repo
from data.env import load_env
from logic.calendar_ics import UTC_PATTERN, build_ics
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


# 화면 파일(html·js·css)은 브라우저·앱이 예전 것을 기억해 두지 않고 매번 서버에 바뀌었는지 물어보게 한다.
# (안 바뀌었으면 304로 짧게 끝나서 느려지지 않음) 고친 화면이 새로고침 한 번에 바로 보이게 하려는 것
@app.middleware("http")
async def no_stale_frontend(request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# useDummy=true 일 때 쓰는 더미 구간·시간표 (홍대입구→대화, week-05 ④ walking skeleton 값)
# stops는 탑승역 → 하차역 순서 (경의중앙선은 중간역 일부 생략).
# 3호선 23:45 주엽행은 #5 제외 확인용 가상 열차: 남지 않으면 막차가 23:36 → 23:45로 바뀐다.
# 22:28 경의중앙선·22:55 3호선은 귀가 목표 시각 확인용: 목표가 이르면 이 조합(23:09 대화 도착)을 고른다.
# 23:48 경의중앙선 능곡행은 플랜 B 확인용: 막차 뒤 남은 열차가 능곡까지만 간다 (능곡에서 택시).
DUMMY_SEGMENTS = [
    {
        "line": "경의중앙선", "from": "홍대입구", "to": "대곡", "rideMinutes": 22,
        "stops": ["홍대입구", "가좌", "디지털미디어시티", "수색", "능곡", "대곡"],
        "trains": [
            {"depart": "22:28", "destination": "문산"},
            {"depart": "22:48", "destination": "문산"},
            {"depart": "23:08", "destination": "일산"},
            {"depart": "23:28", "destination": "문산"},
            {"depart": "23:48", "destination": "능곡"},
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
RECOMMEND_CANDIDATES = 3  # 출발역 추천 때 막차를 계산해 볼 가까운 역 수 (역마다 ODsay 경로 1번, 저장본 있으면 0번)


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
    lat: float | None = Field(default=None, ge=33, le=39)    # 플랜 B: 브라우저 위치 (없으면 출발역에서 택시)
    lng: float | None = Field(default=None, ge=124, le=132)


class PlanBRequest(BaseModel):
    departure: str
    arrival: str
    dayType: str = "WEEKDAY"
    walkMinutes: int = Field(default=7, ge=0)
    transferBufferMinutes: int = Field(default=2, ge=0)
    now: str | None = None  # 시연 모드
    useDummy: bool = False
    lat: float | None = Field(default=None, ge=33, le=39)
    lng: float | None = Field(default=None, ge=124, le=132)


@app.get("/api/stations")
def search_stations(q: str = ""):
    found = station_repo.search_stations(q)
    # 가짜 모드: 목록에 없는 이름도 친 그대로 고를 수 있게
    if not found and q.strip() and fake_mode.is_on():
        return [fake_mode.fake_station(q)]
    return found


@app.get("/api/subway-map")
def get_subway_map():
    """노선도 그리기용: 노선마다 이어진 역 쌍 + 역 좌표 (data/subway_map.py)."""
    return subway_map.subway_map()


@app.get("/api/station-coords")
def station_coords(names: str = ""):
    """역 이름들(쉼표로 구분) → {역 이름: [위도, 경도]}. 지도에 경로를 그릴 때 씀. 좌표 없는 역은 빠짐."""
    found = {}
    for name in dict.fromkeys(n.strip() for n in names.split(",") if n.strip()):
        coords = station_repo.station_coords(name)
        if coords:
            found[name] = list(coords)
    return found


@app.get("/api/default-day-type")
def default_day_type():
    return timetable_repo.day_type_for(datetime.now())


@app.get("/api/nearest-stations")
def nearest_stations(lat: float = Query(ge=33, le=39), lng: float = Query(ge=124, le=132),
                     limit: int = Query(default=3, ge=1, le=5), exclude: str | None = None):
    """좌표(위도·경도)에서 가까운 역. 거리(m)·걷는 시간(분, 추정) 포함."""
    return station_repo.nearest_stations(lat, lng, limit, exclude=exclude)


@app.get("/api/places")
def search_places(q: str = ""):
    """장소 이름 → 후보 장소와 좌표 (카카오 로컬). 키가 없으면 503 PLACE_NO_KEY."""
    if not q.strip():
        return []
    if fake_mode.is_on():  # 가짜 모드: 카카오 키 없이 아무 이름이나 가짜 장소로
        return fake_mode.fake_places(q)
    res = kakao_client.search_places(q.strip())
    if not res["ok"]:
        status = 503 if res["error"] == "NO_KEY" else 502
        raise HTTPException(status_code=status, detail={"code": "PLACE_" + res["error"], "message": res["message"]})
    return res["places"]


class RecommendRequest(BaseModel):
    lat: float = Field(ge=33, le=39)
    lng: float = Field(ge=124, le=132)
    arrival: str
    dayType: str = "WEEKDAY"
    bufferMinutes: int = Field(default=5, ge=0)
    transferBufferMinutes: int = Field(default=2, ge=0)
    now: str | None = None  # 시연 모드


@app.post("/api/recommend-departure")
def recommend_departure(req: RecommendRequest):
    """가까운 역마다 그 역까지 걷는 시간으로 막차를 계산해, 가장 늦게 일어나도 되는 역을 추천한다.
    일어날 시각이 같으면 더 가까운 역. 계산이 안 되는 역은 error를 달고 후보에 남긴다 (화면에서 고를 수는 있게)."""
    candidates = station_repo.nearest_stations(req.lat, req.lng, RECOMMEND_CANDIDATES, exclude=req.arrival)
    now = to_minutes(req.now or datetime.now().strftime("%H:%M"))
    for c in candidates:
        found = route_service.find_last_route(c["name"], req.arrival, req.dayType, req.transferBufferMinutes)
        if found.error:
            c["error"] = found.error
            continue
        segments = found.route["segments"]
        result = reverse_calc(segments, c["walkMinutes"], req.bufferMinutes)
        c.update({
            "wakeUpTime": to_hhmm(result.wake_up_minutes),
            "wakeUpMinutes": result.wake_up_minutes,
            "lastTrain": segments[0]["depart"],
            "status": judge_status(result.wake_up_minutes, now),
        })
    ok = [c for c in candidates if "wakeUpMinutes" in c]
    recommended = max(ok, key=lambda c: c["wakeUpMinutes"]) if ok else (candidates[0] if candidates else None)
    return {"candidates": candidates, "recommended": recommended["name"] if recommended else None}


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

    now = to_minutes(req.now or datetime.now().strftime("%H:%M"))
    if req.useDummy:
        route, excluded, target_route = _find_dummy_last_route(req.transferBufferMinutes, arrive_by)
        if route is None:
            raise HTTPException(status_code=502, detail="NO_CONNECTING_TRAIN")
    else:
        found = route_service.find_last_route(req.departure, req.arrival, req.dayType, req.transferBufferMinutes,
                                              arrive_by)
        if found.error:
            detail = {"code": found.error, "message": found.message}
            if found.error == "NO_CONNECTING_TRAIN":  # 정상 경로가 막힘 → 플랜 B를 같이 보낸다
                detail["planB"] = _plan_b(req, now)
            raise HTTPException(status_code=502, detail=detail)
        route, excluded, target_route = found.route, found.excluded, found.target_route

    main_result = _result_for(route, req, now)
    # 막차가 이미 떠났으면(지금 ≥ 막차 출발) 정상 경로가 막힌 것 → 플랜 B
    plan_b = _plan_b(req, now) if now >= to_minutes(route["segments"][0]["depart"]) else None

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
        "planB": plan_b,
    }


@app.post("/api/plan-b")
def plan_b(req: PlanBRequest):
    """막차를 놓쳤을 때 A안(바로 택시)·B안(갈 수 있는 데까지 열차 + 택시). 결과 화면에서 막차가 떠난 순간 부른다."""
    now = to_minutes(req.now or datetime.now().strftime("%H:%M"))
    result = _plan_b(req, now)
    if result is None:
        raise HTTPException(status_code=502, detail={"code": "ROUTE_FAILED", "message": "경로를 불러오지 못했습니다"})
    return result


def _plan_b(req: CalcRequest | PlanBRequest, now: int) -> dict | None:
    """경로 구간(전체 시간표 포함)을 불러와 플랜 B 계산. 경로를 못 불러오면 None."""
    if req.useDummy:
        legs, walks = _dummy_legs(), DUMMY_TRANSFER_WALK_MINUTES
    else:
        loaded = route_service.load_route_legs(req.departure, req.arrival, req.dayType)
        if isinstance(loaded, route_service.RouteResult):
            return None
        legs, walks = loaded["legs"], loaded["walks"]
    departure, arrival = (legs[0]["from"], legs[-1]["to"]) if req.useDummy else (req.departure, req.arrival)
    location = (req.lat, req.lng) if req.lat is not None and req.lng is not None else None
    return plan_b_service.build_plan_b(legs, walks, req.transferBufferMinutes, now, req.walkMinutes,
                                       departure, arrival, location)


def _dummy_legs() -> list[dict]:
    return [{"line": s["line"], "from": s["from"], "to": s["to"], "rideMinutes": s["rideMinutes"],
             "stations": s["stops"], "trains": s["trains"]} for s in DUMMY_SEGMENTS]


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


ALARM_MINUTES_BEFORE = [10, 0]  # 일어날 시각 10분 전, 정시 (시끄러운 술집에서 한 번은 놓칠 수 있어서 두 번)


@app.get("/api/alarm.ics")
def alarm_ics(start: str = Query(pattern=UTC_PATTERN.pattern), end: str = Query(pattern=UTC_PATTERN.pattern),
              title: str = Query(max_length=100), detail: str = Query(default="", max_length=1000),
              url: str | None = Query(default=None, max_length=2000)):
    """일어날 시각 캘린더 일정(.ics). start=일어날 시각, end=막차 출발 (둘 다 UTC "YYYYMMDDTHHMMSSZ").
    아이폰 사파리는 열면 바로 '캘린더에 추가' 화면, 안드로이드는 파일로 받아 캘린더 앱으로 연다."""
    if url and not url.startswith(("http://", "https://")):
        url = None
    uid = hashlib.sha1(f"{start}|{end}|{title}|{detail}".encode()).hexdigest() + "@makcha"  # 같은 일정은 같은 UID
    try:
        text = build_ics(uid, start, end, title, detail, ALARM_MINUTES_BEFORE, url)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return Response(content=text, media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'inline; filename="makcha-alarm.ics"'})


# ---------------------------------------------------------------- 그룹 방

class RoomCreateRequest(BaseModel):
    nickname: str = Field(max_length=40)
    arrival: str
    prepMinutes: int = Field(default=5, ge=0, le=60)
    lat: float = Field(ge=33, le=39)
    lng: float = Field(ge=124, le=132)
    placeLabel: str = Field(default="술자리", max_length=60)
    name: str | None = Field(default=None, max_length=20)  # 모임 이름 (없으면 화면에서 장소 이름을 씀)
    # 모임 종류 — 화면(room-common.js의 ROOM_KINDS)과 목록을 맞춰야 함
    kind: str = Field(default="drink", pattern="^(drink|meal|cafe|show|movie|game|sports|etc)$")
    dayType: str | None = Field(default=None, pattern="^(WEEKDAY|SATURDAY|HOLIDAY)$")  # 없으면 오늘 기준 자동


class RoomJoinRequest(BaseModel):
    nickname: str = Field(max_length=40)
    arrival: str
    prepMinutes: int = Field(default=5, ge=0, le=60)


class MemberUpdateRequest(BaseModel):
    nickname: str | None = Field(default=None, max_length=40)
    arrival: str | None = None
    departure: str | None = None       # 다른 역으로 바꾸기
    useDefaultDeparture: bool = False  # true면 방 기본 출발역으로 되돌리기
    prepMinutes: int | None = Field(default=None, ge=0, le=60)
    left: bool | None = None           # true: 나 먼저 갈게 / false: 다시 있을래
    arrivalCheck: Literal["arrived", "failed", "none"] | None = None  # 집 도착 확인 (none: 지우기)


def _room_error(e: Exception):
    if isinstance(e, team_repo.RoomNotFound):
        return HTTPException(status_code=404, detail={"code": "ROOM_NOT_FOUND", "message": "방이 없거나 끝났습니다"})
    if isinstance(e, team_repo.NotYourMember):
        return HTTPException(status_code=403, detail={"code": "NOT_YOUR_MEMBER", "message": "본인 정보만 바꿀 수 있습니다"})
    if isinstance(e, team_service.InvalidInput):
        return HTTPException(status_code=422, detail={"code": e.code, "message": str(e)})
    raise e


@app.post("/api/rooms")
def create_room(req: RoomCreateRequest):
    """방 만들기. 술자리 장소에서 가장 가까운 역이 방 기본 출발역. 반환한 token은 방장 폰에만 저장한다."""
    now = datetime.now()
    day_type = req.dayType or timetable_repo.day_type_for(now)["dayType"]
    try:
        return team_service.create_room(req.nickname, req.arrival, req.prepMinutes, req.lat, req.lng,
                                        req.placeLabel, day_type, now, req.kind, req.name)
    except (team_repo.RoomNotFound, team_service.InvalidInput) as e:
        raise _room_error(e)


@app.get("/api/rooms/{code}")
def get_room(code: str, now: str | None = Query(default=None, pattern=r"^\d{2}:\d{2}$")):
    """방 정보 + 멤버별 막차 결과 (먼저 일어날 사람부터). now는 시연 모드 (상태 판정에만 씀)."""
    current = datetime.now()
    now_minutes = to_minutes(now or current.strftime("%H:%M"))
    try:
        return team_service.room_view(code, current, now_minutes)
    except team_repo.RoomNotFound as e:
        raise _room_error(e)


@app.post("/api/rooms/{code}/members")
def join_room(code: str, req: RoomJoinRequest):
    try:
        return team_service.join_room(code, req.nickname, req.arrival, req.prepMinutes, datetime.now())
    except (team_repo.RoomNotFound, team_service.InvalidInput) as e:
        raise _room_error(e)


@app.patch("/api/rooms/{code}/members/{member_id}")
def update_member(code: str, member_id: str, req: MemberUpdateRequest,
                  x_member_token: str = Header(default="")):
    """본인 정보 수정 (들어올 때 받은 토큰이 있어야 함). 출발역은 바꾸거나 방 기본값으로 되돌릴 수 있다."""
    changes = {k: v for k, v in {"nickname": req.nickname, "arrival": req.arrival,
                                 "prepMinutes": req.prepMinutes, "departure": req.departure,
                                 "left": req.left}.items()
               if v is not None}
    if req.useDefaultDeparture:
        changes["departure"] = None
    if req.arrivalCheck is not None:
        changes["arrivalCheck"] = None if req.arrivalCheck == "none" else req.arrivalCheck
    if not changes:
        raise HTTPException(status_code=422, detail={"code": "NO_CHANGES", "message": "바꿀 내용이 없습니다"})
    try:
        team_service.update_member(code, member_id, x_member_token, changes, datetime.now())
    except (team_repo.RoomNotFound, team_repo.NotYourMember, team_service.InvalidInput) as e:
        raise _room_error(e)
    return {"ok": True}


# 첫 화면은 t2 화면 (팀 결정: 시연은 t2로 함)
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/t2-flow/")


# API 라우트 뒤에 마운트해야 /api/* 가 가려지지 않는다
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
