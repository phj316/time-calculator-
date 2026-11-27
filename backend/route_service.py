# 실제 경로·시간표로 막차 조합 찾기 (T6) — main.py가 부르고, data·logic 계층을 이어 붙인다
#
# 흐름: 역 이름 → ODsay 역 ID(stations.json, 없으면 ODsay 역 검색으로 그때 받음) → ODsay 경로 → 구간별 시간표(CSV 또는 TAGO)
#       → 중간 종착 열차 제외(train_filter) → 막차 조합(find_last_train_chain)
#
# ODsay는 역 쌍마다 처음 한 번만 부르고 응답을 resources/odsay_cache/subwayPath_*.json에 저장해 다시 쓴다.
# backend/.env 에 ODSAY_CACHE_ONLY=1 을 넣으면 저장된 경로만 쓰고 ODsay를 부르지 않는다
# (키가 없거나 토큰을 아끼고 싶을 때). 이때 저장된 경로가 없는 역 쌍은 ROUTE_NOT_CACHED로 실패한다.

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache

from data import odsay_client, station_repo, timetable_repo
from logic.reverse_calc import find_last_train_chain
from logic.time_utils import to_minutes
from logic.train_direction import choose_direction
from logic.train_filter import filter_trains
from scripts.build_stations import find_odsay_id, search_key, split_name  # 역 목록을 만들 때와 같은 기준으로 역 ID를 고른다

DESTINATION_UNKNOWN = "행선지 정보 없음"
WAY_CODE_TO_DIRECTION = {1: "U", 2: "D"}  # ODsay way_code → 시간표 상행/하행 (2026-11-04 대곡역으로 확인)

_departures_cache: dict[tuple, list[dict]] = {}  # 서버가 켜져 있는 동안 같은 구간 시간표는 다시 받지 않는다
_station_ids_cache: dict[str, list[int]] = {}     # 계산할 때 받은 역 ID (역 이름 → ID 목록)


@dataclass
class RouteResult:
    route: dict | None = None            # {"segments": [...], "transfers": ["대곡", ...]}
    excluded: list[dict] = field(default_factory=list)
    error: str | None = None             # UNKNOWN_STATION | ROUTE_NOT_CACHED | ROUTE_FAILED | TIMETABLE_FAILED | NO_CONNECTING_TRAIN
    message: str = ""
    target_route: dict | None = None     # arrive_by를 줬을 때 그 시각까지 도착하는 가장 늦은 열차 조합 (없으면 None)


def warm_up() -> None:
    """1~9호선 시간표 CSV는 처음 읽을 때 5초 넘게 걸린다. 서버 시작 때 미리 읽어 둔다."""
    if timetable_repo.CSV_PATH.exists():
        # get_departures_csv가 부르는 것과 같은 인자로 불러야 lru_cache가 같은 값을 쓴다
        timetable_repo._load_csv(str(timetable_repo.CSV_PATH))


def find_last_route(departure: str, arrival: str, day_type: str, transfer_buffer_minutes: int = 0,
                    arrive_by: str | int | None = None) -> RouteResult:
    """진짜 막차 조합(route)을 찾는다. arrive_by("HH:MM" 또는 운행일 기준 분, 도착역 기준)를 주면
    그 시각까지 도착하는 가장 늦은 조합(target_route)도 같은 시간표로 함께 찾는다.
    최단거리 경로로 열차가 이어지지 않으면(예: 시간표 데이터가 없는 GTX-A가 낀 경우) 최소환승 경로로 한 번 더 찾는다."""
    found = _find_last_route(departure, arrival, day_type, transfer_buffer_minutes, arrive_by, sopt=1)
    if found.error == "NO_CONNECTING_TRAIN":
        retry = _find_last_route(departure, arrival, day_type, transfer_buffer_minutes, arrive_by, sopt=2)
        if not retry.error:
            return retry
    return found


def _find_last_route(departure: str, arrival: str, day_type: str, transfer_buffer_minutes: int,
                     arrive_by: str | int | None, sopt: int) -> RouteResult:
    loaded = load_route_legs(departure, arrival, day_type, sopt=sopt)
    if isinstance(loaded, RouteResult):
        return loaded

    legs, walks = loaded["legs"], loaded["walks"]
    segments, kept_by_leg, excluded_by_leg = [], [], []
    for leg in legs:
        filtered = filter_trains(leg["trains"], leg["stations"], line=leg["line"])
        kept_by_leg.append(filtered.kept)
        excluded_by_leg.append(filtered.excluded)
        segments.append({
            "line": leg["line"], "from": leg["from"], "to": leg["to"], "rideMinutes": leg["rideMinutes"],
            "departures": [t["depart"] for t in filtered.kept],
        })

    chain = find_last_train_chain(segments, walks, transfer_buffer_minutes)
    if chain is None:
        return RouteResult(error="NO_CONNECTING_TRAIN", message="목적지까지 이어지는 열차가 없습니다",
                           excluded=[t for ex in excluded_by_leg for t in ex])

    target = None
    if arrive_by is not None:
        target_chain = find_last_train_chain(segments, walks, transfer_buffer_minutes, arrive_by)
        if target_chain is not None:
            target = _route_from_chain(target_chain, kept_by_leg, legs)

    return RouteResult(
        route=_route_from_chain(chain, kept_by_leg, legs),
        excluded=_relevant_excluded(chain, excluded_by_leg),
        target_route=target,
    )


def load_route_legs(departure: str, arrival: str, day_type: str, sopt: int = 1) -> dict | RouteResult:
    """ODsay 경로의 구간마다 역 목록과 걸러내지 않은 전체 시간표를 붙여 돌려준다 (막차 계산·플랜 B 공용).
    반환: {"legs": [{"line", "from", "to", "rideMinutes", "stations", "trains"}, ...], "walks": [환승 도보 분, ...]}
    실패하면 error가 든 RouteResult."""
    odsay_route = _find_odsay_route(departure, arrival, sopt)
    if isinstance(odsay_route, RouteResult):
        return odsay_route

    legs = []
    for leg in odsay_route["legs"]:
        direction = WAY_CODE_TO_DIRECTION.get(leg["way_code"])
        try:
            trains = _leg_departures(leg["line"], leg["from"], leg["to"], day_type, direction, leg["stations"])
        except (timetable_repo.TimetableError, ValueError) as e:
            return RouteResult(error="TIMETABLE_FAILED", message=f"{leg['line']} {leg['from']} 시간표: {e}")
        if trains and not any(t.get("destination") for t in trains):
            # TAGO가 한 방향 행선지를 통째로 비워 주는 경우가 있다 (예: 서해선 대곡 일산 방향, 2026-11-06 확인).
            # 그대로면 전부 '종착역 정보 없음'으로 빠져 계산이 안 되므로, 하차역까지 간다고 보고 화면에 표시한다
            trains = [{**t, "destination": DESTINATION_UNKNOWN} for t in trains]
        legs.append({
            "line": leg["line"], "from": leg["from"], "to": leg["to"], "rideMinutes": leg["ride_minutes"],
            "stations": leg["stations"], "trains": trains,
        })
    return {"legs": legs, "walks": [t["walk_minutes"] for t in odsay_route["transfers"]]}


def _route_from_chain(chain: list[dict], kept_by_leg: list[list[dict]], legs: list[dict] | None = None) -> dict:
    """열차 조합에 행선지를 붙여 화면에 넘길 경로 형식으로.
    legs를 주면 구간마다 지나는 역 전체와 실제 좌표(stops)도 붙인다 → 지도 탭에서 실제 노선 모양으로 그림."""
    for i, (seg, kept) in enumerate(zip(chain, kept_by_leg)):
        seg["destination"] = next((t["destination"] for t in kept if t["depart"] == seg["depart"]), None)
        if legs and i < len(legs):
            seg["stops"] = [_stop(name, seg["line"]) for name in legs[i]["stations"]]
    return {"segments": chain, "transfers": [s["to"] for s in chain[:-1]]}


def _line_key(line: str) -> str:
    """'수도권 공항철도' · '서해선(대곡-원시)' · '수인.분당선' → '공항철도' · '서해선' · '수인분당선' (역 좌표 노선 이름과 맞추기)"""
    return re.sub(r"^수도권\s*|\([^)]*\)|[.·\s]", "", line or "")


def _stop(name: str, line: str) -> dict:
    """지나는 역 하나: 이름 + 그 노선 승강장 좌표 (좌표가 없으면 lat·lng가 None)."""
    try:
        coords = (station_repo.get_station(name) or {}).get("coords") or {}
    except KeyError:   # 역 목록에 없는 역 (테스트용 가짜 목록 등) → 좌표 없이
        coords = {}
    key = _line_key(line)
    match = next((c for k, c in coords.items() if _line_key(k) == key), None)         or next((c for k, c in coords.items() if key and (key in _line_key(k) or _line_key(k) in key)), None)         or next(iter(coords.values()), None)
    return {"name": name, "lat": match[0] if match else None, "lng": match[1] if match else None}


def _find_odsay_route(departure: str, arrival: str, sopt: int = 1) -> dict | RouteResult:
    """ODsay 지하철 경로. sopt 1=최단거리(기본), 2=최소환승."""
    start, end = station_repo.get_station(departure), station_repo.get_station(arrival)
    if not start or not end:
        return RouteResult(error="UNKNOWN_STATION", message=f"역 목록에 없는 역: {departure if not start else arrival}")

    start_ids, end_ids = _station_odsay_ids(start), _station_odsay_ids(end)
    for ids in (start_ids, end_ids):
        if isinstance(ids, RouteResult):
            return ids

    # 환승역은 노선마다 ODsay ID가 달라서, 저장된 경로가 있는 조합을 찾는다
    # (역 목록의 노선 순서가 바뀌어도 이미 받은 경로를 다시 쓰도록, 저장된 조합을 항상 먼저 쓴다)
    pairs = [(s, e) for s in start_ids for e in end_ids]
    cached = [(s, e) for s, e in pairs
              if (odsay_client.DEFAULT_CACHE_DIR / f"subwayPath_{s}_{e}_sopt{sopt}.json").exists()]
    if cached:
        pairs = cached
    elif _odsay_cache_only():
            return RouteResult(error="ROUTE_NOT_CACHED",
                               message=f"{departure}→{arrival} 경로가 저장돼 있지 않습니다 (ODsay 호출 꺼 둠)")

    # 최단거리(기본)는 예전과 똑같이 부르고, 최소환승일 때만 sopt를 넘긴다
    result = odsay_client.find_route(*pairs[0]) if sopt == 1 else odsay_client.find_route(*pairs[0], sopt=sopt)
    if not result["ok"]:
        return RouteResult(error="ROUTE_FAILED", message=result.get("message", ""))
    return result


def _station_odsay_ids(station: dict) -> list[int] | RouteResult:
    """역의 ODsay ID 목록. 역 목록(stations.json)에 ID가 하나도 없으면 그때 ODsay 역 검색으로 받는다.

    역 목록은 CSV에서 이름·노선만 넣어 만들고(ODsay 호출 0번), ID는 실제로 계산하는 역만 받는다.
    받은 검색 결과는 odsay_cache/searchStation/에 저장되고, 서버가 켜져 있는 동안은 메모리에도 둔다.
    ID가 하나라도 있으면 경로 검색에는 충분하므로 역 검색을 부르지 않는다.
    """
    name = station["name"]
    ids = [i for i in station["odsayIds"].values() if isinstance(i, int)]
    if ids:
        return ids
    if name in _station_ids_cache:
        return _station_ids_cache[name]

    if _odsay_cache_only() and not odsay_client.search_station_cache_file(name).exists():
        return RouteResult(error="ROUTE_NOT_CACHED",
                           message=f"{name}역 ID가 저장돼 있지 않습니다 (ODsay 호출 꺼 둠)")

    res = odsay_client.search_station(name)
    if not res["ok"]:
        return RouteResult(error="ROUTE_FAILED", message=f"{name}역 ID 조회 실패: {res.get('message', '')}")

    found = [find_odsay_id(res["raw"], name, line) for line in station["lines"]]
    ids = [i for i in found if i is not None]
    if not ids:
        # 노선 이름 표기가 ODsay와 달라도(예: '의정부경전철') 역 이름이 같으면 그 역으로 본다
        ids = _ids_by_name_only(res["raw"], name)
    if not ids:
        return RouteResult(error="ROUTE_FAILED",
                           message=f"ODsay에서 {name}역({', '.join(station['lines'])})을 찾지 못했습니다")
    _station_ids_cache[name] = ids
    return ids


def _ids_by_name_only(raw: dict, name: str) -> list[int]:
    want = search_key(split_name(name)[0])
    stations = (raw.get("result") or {}).get("station") or []
    return [int(st["stationID"]) for st in stations
            if search_key(split_name(str(st.get("stationName", "")))[0]) == want]


def _odsay_cache_only() -> bool:
    return os.environ.get("ODSAY_CACHE_ONLY", "").strip().lower() in ("1", "true", "yes")


def _leg_departures(line: str, from_name: str, to_name: str, day_type: str, direction: str,
                    stations: list[str] | None = None) -> list[dict]:
    key = (line, from_name, to_name, day_type, direction)
    if key not in _departures_cache:
        trains = _fetch_departures(line, from_name, to_name, day_type, direction)
        # TAGO 구간은 상행·하행 기준이 노선마다 달라서(우이신설) 또는 두 방향이 섞여 와서(신분당선)
        # 반대 방향도 받아 실제로 이 구간을 가는 열차를 고른다 (logic/train_direction.py)
        if stations and direction in ("U", "D") and not timetable_repo.uses_csv(line, from_name, to_name, day_type):
            try:
                opposite = _fetch_departures(line, from_name, to_name, day_type, "D" if direction == "U" else "U")
            except timetable_repo.TimetableError:
                opposite = []
            trains = choose_direction(trains, opposite, stations, _coords_by_name)
        _departures_cache[key] = trains
    return _departures_cache[key]


def _fetch_departures(line: str, from_name: str, to_name: str, day_type: str, direction: str) -> list[dict]:
    trains = timetable_repo.get_leg_departures(line, from_name, to_name, day_type, direction)
    if day_type == "SATURDAY" and _unusable(trains, from_name):
        # 코레일 노선(경의중앙선 등)은 TAGO에 토요일 시간표가 없고(0건) 휴일 시간표를 같이 쓴다 (2026-11-04 확인)
        # 우이신설경전철 신설동은 토요일 행선지가 전부 '신설동'(출발역 자신)으로 잘못 들어 있다 (2026-11-27 확인, 휴일과 시각은 같음)
        trains = timetable_repo.get_leg_departures(line, from_name, to_name, "HOLIDAY", direction)
    return trains


def _unusable(trains: list[dict], from_name: str) -> bool:
    """쓸 수 없는 시간표: 비었거나, 모든 열차의 행선지가 출발역 자신(데이터 오류)."""
    here = timetable_repo._norm_station(from_name)
    return not trains or all(timetable_repo._norm_station(t.get("destination") or "") == here for t in trains)


def _coords_by_name(name: str) -> tuple[float, float] | None:
    """역 이름(시간표 API 행선지 표기 포함, 예: '광교(경기대)') → 좌표. 모르면 None."""
    return _coords_index().get(timetable_repo._norm_station(name))


@lru_cache(maxsize=1)
def _coords_index() -> dict[str, tuple[float, float]]:
    index = {}
    for s in station_repo._load():
        coords = list((s.get("coords") or {}).values())
        if coords:
            index.setdefault(timetable_repo._norm_station(s["name"]), tuple(coords[0]))
    return index


def _relevant_excluded(chain: list[dict], excluded_by_leg: list[list[dict]]) -> list[dict]:
    """화면에는 '고른 열차보다 늦게 출발하지만 못 타는 열차'만 보여 준다 (낮 시간 열차까지 보이면 의미가 없다)."""
    result = []
    for seg, excluded in zip(chain, excluded_by_leg):
        chosen = to_minutes(seg["depart"])
        result.extend(t for t in excluded if to_minutes(t["depart"]) > chosen)
    return sorted(result, key=lambda t: to_minutes(t["depart"]))
