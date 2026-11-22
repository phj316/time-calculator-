# 가짜 모드 — 실제 API(카카오 장소 검색, 시간표, 경로) 없이 그룹 방 화면을 끝까지 볼 수 있게 한다
#
# 켜는 법: backend/.env 에 FAKE_MODE=1  (끄려면 지우거나 0)
# 켜져 있으면
#   - 장소 검색(/api/places): 무엇을 치든 그 이름의 가짜 장소 3곳 (홍대·강남·종각 근처 좌표)
#   - 역 검색(/api/stations): 목록에 없는 이름이면 친 그대로를 '가짜역'으로 돌려줌
#   - 역 확인(방 만들기·들어가기): 목록에 없는 역도 통과
#   - 그룹 방 막차 계산: 실제 시간표 대신 가짜 시간표 (같은 역 조합이면 늘 같은 결과)
#     경로는 노선 연결(data/subway_map.py)을 따라 실제로 갈아타는 길을 찾음: 역 사이 2분, 갈아타기 4분
#     (목록에 없는 '가짜역'이면 예전처럼 한 번에 가는 가짜선)
# 좌표 → 가까운 역(/api/nearest-stations)은 역 좌표 파일만 쓰므로 원래대로 동작한다.

import hashlib
import heapq
import re
from functools import lru_cache

from data import subway_map
from data.env import get_key
from logic.reverse_calc import find_last_train_chain

FAKE_LINE = "가짜선"
STOP_MINUTES = 2        # 역과 역 사이
TRANSFER_MINUTES = 4    # 갈아타기 (걷기 3분 + 기다림)
TRANSFER_WALK = 3

# 가짜 장소가 놓일 곳 (이름 뒤에 붙는 말, 주소, 위도, 경도)
FAKE_SPOTS = [
    ("", "서울 마포구 양화로 (가짜 주소)", 37.5571, 126.9245),    # 홍대입구 근처
    (" 강남점", "서울 강남구 강남대로 (가짜 주소)", 37.4979, 127.0276),  # 강남 근처
    (" 종로점", "서울 종로구 종로 (가짜 주소)", 37.5702, 126.9831),    # 종각 근처
]


def is_on() -> bool:
    return get_key("FAKE_MODE") == "1"


def fake_places(q: str) -> list[dict]:
    """장소 이름 → 가짜 후보 3곳. 모양은 카카오 검색 결과와 같음."""
    name = q.strip()
    return [{"name": name + suffix, "address": address, "lat": lat, "lng": lng}
            for suffix, address, lat, lng in FAKE_SPOTS]


def fake_station(name: str) -> dict:
    return {"name": name.strip(), "lines": [FAKE_LINE]}


def _number(text: str) -> int:
    """글자 → 늘 같은 숫자 (역 조합마다 결과가 달라 보이게)"""
    return int(hashlib.md5(text.encode("utf-8")).hexdigest()[:8], 16)


def fake_last_route(departure: str, arrival: str, transfer_buffer_minutes: int = 0) -> dict:
    """departure → arrival 가짜 막차 조합. 반환 모양은 route_service의 route와 같음 (구간마다 stops 포함).
    노선 연결로 길을 찾으면 그 길을 따라, 못 찾으면 한 번에 가는 가짜선."""
    n = _number(departure + "→" + arrival)
    legs = _path_legs(departure, arrival)
    if not legs:
        return _direct_route(departure, arrival, n, transfer_buffer_minutes)
    # 마지막 구간 막차가 23:20~24:09 사이에 오도록, 모든 구간에 6분 간격 열차를 둠
    last = 23 * 60 + 20 + n % 50
    segments = []
    for i, leg in enumerate(legs):
        ride = STOP_MINUTES * (len(leg["stops"]) - 1)
        end = last if i == len(legs) - 1 else last + 30
        segments.append({"line": leg["line"], "from": leg["stops"][0], "to": leg["stops"][-1], "rideMinutes": ride,
                         "departures": [_hhmm(m) for m in range(end - 6 * 40, end + 1, 6)]})
    chain = find_last_train_chain(segments, [TRANSFER_WALK] * (len(legs) - 1), transfer_buffer_minutes)
    if chain is None:
        return _direct_route(departure, arrival, n, transfer_buffer_minutes)
    for seg, leg in zip(chain, legs):
        seg["stops"] = leg["stops"]
    return {"segments": chain, "transfers": [seg["to"] for seg in chain[:-1]]}


def _direct_route(departure: str, arrival: str, n: int, transfer_buffer_minutes: int) -> dict:
    """한 번에 가는 가짜선 (막차 23:05~23:44, 타는 시간 15~44분)"""
    ride = 15 + n % 30
    last = 23 * 60 + 5 + (n // 30) % 40
    segment = {"line": FAKE_LINE, "from": departure, "to": arrival, "rideMinutes": ride,
               "departures": [_hhmm(last - 15 * i) for i in range(6, -1, -1)]}
    chain = find_last_train_chain([segment], [], transfer_buffer_minutes)
    chain[0]["stops"] = [departure, arrival]   # 중간 역 없음
    return {"segments": chain, "transfers": []}


def _hhmm(m: int) -> str:
    """운행일 기준 분 → "HH:MM" (자정 넘으면 00:xx — time_utils가 새벽 4시 전은 전날 밤으로 봄)"""
    m %= 24 * 60
    return f"{m // 60:02d}:{m % 60:02d}"


def _base(name: str) -> str:
    return re.sub(r"\(.*?\)", "", name).strip()


@lru_cache(maxsize=1)
def _graph() -> tuple[dict, dict]:
    """(역, 노선) 칸끼리 잇는 그래프 + 괄호 뺀 이름 → 노선도 역 이름"""
    graph: dict[tuple, list] = {}
    names: dict[str, str] = {}
    for line in subway_map.subway_map()["lines"]:
        for a, b in line["edges"]:
            for x, y in ((a, b), (b, a)):
                graph.setdefault((x, line["name"]), []).append(((y, line["name"]), STOP_MINUTES))
            names.setdefault(_base(a), a)
            names.setdefault(_base(b), b)
    by_station: dict[str, list] = {}
    for st, ln in graph:
        by_station.setdefault(st, []).append(ln)
    for st, lines in by_station.items():   # 같은 역의 다른 노선으로 갈아타기
        for x in lines:
            for y in lines:
                if x != y:
                    graph[(st, x)].append(((st, y), TRANSFER_MINUTES))
    return graph, names


def _path_legs(departure: str, arrival: str) -> list[dict]:
    """가장 빨리 가는 길을 노선별로 나눈 것: [{"line", "stops": [역, ...]}]. 못 찾으면 []"""
    graph, names = _graph()
    start, goal = names.get(_base(departure)), names.get(_base(arrival))
    if not start or not goal or start == goal:
        return []
    dist, prev, heap = {}, {}, []
    for node in graph:
        if node[0] == start:
            dist[node] = 0
            heapq.heappush(heap, (0, node))
    end = None
    while heap:
        d, node = heapq.heappop(heap)
        if d > dist.get(node, 1e9):
            continue
        if node[0] == goal:
            end = node
            break
        for nxt, w in graph[node]:
            if d + w < dist.get(nxt, 1e9):
                dist[nxt], prev[nxt] = d + w, node
                heapq.heappush(heap, (d + w, nxt))
    if end is None:
        return []
    path = [end]
    while path[-1] in prev:
        path.append(prev[path[-1]])
    path.reverse()
    legs: list[dict] = []
    for st, ln in path:
        if legs and legs[-1]["line"] == ln:
            if legs[-1]["stops"][-1] != st:
                legs[-1]["stops"].append(st)
        elif legs and legs[-1]["stops"][-1] == st:   # 갈아타기: 같은 역에서 새 노선 시작
            legs.append({"line": ln, "stops": [st]})
        else:
            legs.append({"line": ln, "stops": [st]})
    return [leg for leg in legs if len(leg["stops"]) >= 2]
