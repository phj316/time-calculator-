# 그룹 방 (같이 보기) — main.py가 부르고, data·logic 계층을 이어 붙인다
#
# 방장이 술자리 장소(현재 위치 또는 장소 검색 좌표)로 방을 만들면, 장소에서 가장 가까운 역이 방 기본 출발역이 된다.
# 멤버는 닉네임·도착역만 넣고 들어오며, 원하면 본인 출발역만 바꿀 수 있다.
# 방을 볼 때마다 멤버별로 막차를 계산해 '먼저 일어나야 하는 사람'부터 보여 준다.
#   걷는 시간 = 술자리 장소 → 그 멤버 출발역 거리로 추정 (logic/geo.walk_minutes)
#   막차 계산 = route_service.find_last_route (단독 화면과 같은 계산, ODsay 경로는 캐시 재사용)

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import fake_mode
import route_service
from data import station_repo, team_repo
from logic.geo import walk_minutes
from logic.reverse_calc import reverse_calc
from logic.status_judge import judge_status
from logic.team_sort import first_wake, sort_members
from logic.time_utils import service_day_end, to_hhmm

TRANSFER_BUFFER_MINUTES = 2   # 단독 화면과 같은 환승 여유
FALLBACK_WALK_MINUTES = 7     # 역 좌표가 없을 때
NICKNAME_MAX = 12


class InvalidInput(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def create_room(nickname: str, arrival: str, prep_minutes: int, lat: float, lng: float, place_label: str,
                day_type: str, now: datetime, kind: str = "drink", name: str | None = None) -> dict:
    """방을 만들고 방장을 첫 멤버로 넣는다. 반환: {"code", "memberId", "token", "defaultDeparture"}"""
    nickname = check_nickname(nickname)
    check_station(arrival)
    nearest = station_repo.nearest_stations(lat, lng, limit=1)
    if not nearest:
        raise InvalidInput("NO_STATION", "근처에 역이 없습니다")
    departure = nearest[0]["name"]
    code = team_repo.create_room(place_label.strip() or "술자리", lat, lng, departure, day_type,
                                 service_day_end(now), now, kind, (name or "").strip() or None)
    member = team_repo.add_member(code, nickname, arrival, prep_minutes, now, is_host=True)
    return {"code": code, **member, "defaultDeparture": departure}


def join_room(code: str, nickname: str, arrival: str, prep_minutes: int, now: datetime) -> dict:
    nickname = check_nickname(nickname)
    check_station(arrival)
    member = team_repo.add_member(code, nickname, arrival, prep_minutes, now)
    return {"code": code.upper(), **member}


def update_member(code: str, member_id: str, token: str, changes: dict, now: datetime) -> None:
    if "nickname" in changes:
        changes["nickname"] = check_nickname(changes["nickname"])
    for key in ("arrival", "departure"):
        if changes.get(key) is not None:
            check_station(changes[key])
    team_repo.update_member(code, member_id, token, changes, now)


def room_view(code: str, now: datetime, now_minutes: int) -> dict:
    """방 정보 + 멤버별 계산 결과(먼저 일어날 순서). now_minutes는 상태 판정용 (시연 모드면 그 시각)."""
    room = team_repo.get_room(code, now)
    members = room.pop("members")

    pairs = {(m["departure"] or room["defaultDeparture"], m["arrival"]) for m in members}
    with ThreadPoolExecutor(max_workers=4) as pool:  # 처음 보는 역 조합은 ODsay를 부르므로 동시에
        routes = dict(zip(pairs, pool.map(lambda p: _last_route(*p, room["dayType"]), pairs)))

    results = [_member_result(m, room, routes, now_minutes) for m in members]
    ordered = sort_members(results)
    first = first_wake(ordered)
    return {
        **room,
        "now": to_hhmm(now_minutes),
        "members": ordered,
        "firstWake": {"memberId": first["id"], "nickname": first["nickname"], "wakeUpTime": first["wakeUpTime"]}
                     if first else None,
        "nearbyStations": station_repo.nearest_stations(room["lat"], room["lng"], limit=5),
    }


def _last_route(departure: str, arrival: str, day_type: str):
    if departure == arrival:
        return route_service.RouteResult(error="SAME_STATION", message="출발역과 도착역이 같습니다")
    if fake_mode.is_on():  # 가짜 모드: 실제 시간표 대신 가짜 막차
        return route_service.RouteResult(route=fake_mode.fake_last_route(departure, arrival, TRANSFER_BUFFER_MINUTES))
    return route_service.find_last_route(departure, arrival, day_type, TRANSFER_BUFFER_MINUTES)


def _member_result(m: dict, room: dict, routes: dict, now_minutes: int) -> dict:
    departure = m["departure"] or room["defaultDeparture"]
    distance = station_repo.distance_to_station(departure, room["lat"], room["lng"])
    walk = walk_minutes(distance) if distance is not None else FALLBACK_WALK_MINUTES
    base = {
        "id": m["id"], "nickname": m["nickname"], "arrival": m["arrival"], "departure": departure,
        "departureIsDefault": departure == room["defaultDeparture"], "isHost": m["id"] == room["hostMemberId"],
        "left": m["left"], "arrivalCheck": m.get("arrivalCheck"),
        "prepMinutes": m["prepMinutes"], "walkMinutes": walk,
        "distanceM": round(distance) if distance is not None else None,
        "wakeUpTime": None, "wakeUpMinutes": None, "status": None, "error": None, "errorMessage": None,
    }
    found = routes[(departure, m["arrival"])]
    if found.error:
        return {**base, "error": found.error, "errorMessage": found.message}
    segments = found.route["segments"]
    result = reverse_calc(segments, walk, m["prepMinutes"])
    return {
        **base,
        "wakeUpTime": to_hhmm(result.wake_up_minutes),
        "wakeUpMinutes": result.wake_up_minutes,
        "status": judge_status(result.wake_up_minutes, now_minutes),
        "lastTrain": segments[0]["depart"],
        "arrive": segments[-1]["arrive"],
        "totalMinutes": result.total_minutes,
        "selectedRoute": found.route,
    }


def check_nickname(nickname: str) -> str:
    name = (nickname or "").strip()
    if not name:
        raise InvalidInput("BAD_NICKNAME", "닉네임을 넣어 주세요")
    if len(name) > NICKNAME_MAX:
        raise InvalidInput("BAD_NICKNAME", f"닉네임은 {NICKNAME_MAX}자까지입니다")
    return name


def check_station(name: str) -> None:
    if fake_mode.is_on() and (name or "").strip():  # 가짜 모드: 목록에 없는 역도 통과
        return
    if not station_repo.get_station(name):
        raise InvalidInput("UNKNOWN_STATION", f"역 목록에 없는 역: {name}")
