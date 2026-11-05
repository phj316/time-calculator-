# 실제 경로·시간표로 막차 조합 찾기 (T6) — main.py가 부르고, data·logic 계층을 이어 붙인다
#
# 흐름: 역 이름 → ODsay 역 ID(stations.json) → ODsay 경로(캐시만) → 구간별 시간표(CSV 또는 TAGO)
#       → 중간 종착 열차 제외(train_filter) → 막차 조합(find_last_train_chain)
#
# ODsay는 역 쌍마다 처음 한 번만 부르고 응답을 resources/odsay_cache/subwayPath_*.json에 저장해 다시 쓴다.
# backend/.env 에 ODSAY_CACHE_ONLY=1 을 넣으면 저장된 경로만 쓰고 ODsay를 부르지 않는다
# (키가 없거나 토큰을 아끼고 싶을 때). 이때 저장된 경로가 없는 역 쌍은 ROUTE_NOT_CACHED로 실패한다.

import os
from dataclasses import dataclass, field

from data import odsay_client, station_repo, timetable_repo
from logic.reverse_calc import find_last_train_chain
from logic.time_utils import to_minutes
from logic.train_filter import filter_trains

DESTINATION_UNKNOWN = "행선지 정보 없음"
WAY_CODE_TO_DIRECTION = {1: "U", 2: "D"}  # ODsay way_code → 시간표 상행/하행 (2026-11-04 대곡역으로 확인)

_departures_cache: dict[tuple, list[dict]] = {}  # 서버가 켜져 있는 동안 같은 구간 시간표는 다시 받지 않는다


@dataclass
class RouteResult:
    route: dict | None = None            # {"segments": [...], "transfers": ["대곡", ...]}
    excluded: list[dict] = field(default_factory=list)
    error: str | None = None             # UNKNOWN_STATION | ROUTE_NOT_CACHED | ROUTE_FAILED | TIMETABLE_FAILED | NO_CONNECTING_TRAIN
    message: str = ""


def warm_up() -> None:
    """1~9호선 시간표 CSV는 처음 읽을 때 5초 넘게 걸린다. 서버 시작 때 미리 읽어 둔다."""
    if timetable_repo.CSV_PATH.exists():
        # get_departures_csv가 부르는 것과 같은 인자로 불러야 lru_cache가 같은 값을 쓴다
        timetable_repo._load_csv(str(timetable_repo.CSV_PATH))


def find_last_route(departure: str, arrival: str, day_type: str, transfer_buffer_minutes: int = 0) -> RouteResult:
    odsay_route = _find_odsay_route(departure, arrival)
    if isinstance(odsay_route, RouteResult):
        return odsay_route

    legs = odsay_route["legs"]
    segments, kept_by_leg, excluded_by_leg = [], [], []
    for leg in legs:
        direction = WAY_CODE_TO_DIRECTION.get(leg["way_code"])
        try:
            trains = _leg_departures(leg["line"], leg["from"], leg["to"], day_type, direction)
        except (timetable_repo.TimetableError, ValueError) as e:
            return RouteResult(error="TIMETABLE_FAILED", message=f"{leg['line']} {leg['from']} 시간표: {e}")
        if trains and not any(t.get("destination") for t in trains):
            # TAGO가 한 방향 행선지를 통째로 비워 주는 경우가 있다 (예: 서해선 대곡 일산 방향, 2026-11-06 확인).
            # 그대로면 전부 '종착역 정보 없음'으로 빠져 계산이 안 되므로, 하차역까지 간다고 보고 화면에 표시한다
            trains = [{**t, "destination": DESTINATION_UNKNOWN} for t in trains]
        filtered = filter_trains(trains, leg["stations"], line=leg["line"])
        kept_by_leg.append(filtered.kept)
        excluded_by_leg.append(filtered.excluded)
        segments.append({
            "line": leg["line"], "from": leg["from"], "to": leg["to"], "rideMinutes": leg["ride_minutes"],
            "departures": [t["depart"] for t in filtered.kept],
        })

    walks = [t["walk_minutes"] for t in odsay_route["transfers"]]
    chain = find_last_train_chain(segments, walks, transfer_buffer_minutes)
    if chain is None:
        return RouteResult(error="NO_CONNECTING_TRAIN", message="목적지까지 이어지는 열차가 없습니다",
                           excluded=[t for ex in excluded_by_leg for t in ex])

    for seg, kept in zip(chain, kept_by_leg):
        seg["destination"] = next((t["destination"] for t in kept if t["depart"] == seg["depart"]), None)

    return RouteResult(
        route={"segments": chain, "transfers": [s["to"] for s in chain[:-1]]},
        excluded=_relevant_excluded(chain, excluded_by_leg),
    )


def _find_odsay_route(departure: str, arrival: str) -> dict | RouteResult:
    start, end = station_repo.get_station(departure), station_repo.get_station(arrival)
    if not start or not end:
        return RouteResult(error="UNKNOWN_STATION", message=f"역 목록에 없는 역: {departure if not start else arrival}")

    # 환승역은 노선마다 ODsay ID가 달라서, 저장된 경로가 있는 조합을 찾는다
    pairs = [(s, e) for s in start["odsayIds"].values() for e in end["odsayIds"].values()]
    if _odsay_cache_only():
        pairs = [(s, e) for s, e in pairs
                 if (odsay_client.DEFAULT_CACHE_DIR / f"subwayPath_{s}_{e}_sopt1.json").exists()]
        if not pairs:
            return RouteResult(error="ROUTE_NOT_CACHED",
                               message=f"{departure}→{arrival} 경로가 저장돼 있지 않습니다 (ODsay 호출 꺼 둠)")

    result = odsay_client.find_route(*pairs[0])
    if not result["ok"]:
        return RouteResult(error="ROUTE_FAILED", message=result.get("message", ""))
    return result


def _odsay_cache_only() -> bool:
    return os.environ.get("ODSAY_CACHE_ONLY", "").strip().lower() in ("1", "true", "yes")


def _leg_departures(line: str, from_name: str, to_name: str, day_type: str, direction: str) -> list[dict]:
    key = (line, from_name, to_name, day_type, direction)
    if key not in _departures_cache:
        trains = timetable_repo.get_leg_departures(line, from_name, to_name, day_type, direction)
        if not trains and day_type == "SATURDAY":
            # 코레일 노선(경의중앙선 등)은 TAGO에 토요일 시간표가 없고(0건) 휴일 시간표를 같이 쓴다 (2026-11-04 확인)
            trains = timetable_repo.get_leg_departures(line, from_name, to_name, "HOLIDAY", direction)
        _departures_cache[key] = trains
    return _departures_cache[key]


def _relevant_excluded(chain: list[dict], excluded_by_leg: list[list[dict]]) -> list[dict]:
    """화면에는 '고른 열차보다 늦게 출발하지만 못 타는 열차'만 보여 준다 (낮 시간 열차까지 보이면 의미가 없다)."""
    result = []
    for seg, excluded in zip(chain, excluded_by_leg):
        chosen = to_minutes(seg["depart"])
        result.extend(t for t in excluded if to_minutes(t["depart"]) > chosen)
    return sorted(result, key=lambda t: to_minutes(t["depart"]))
