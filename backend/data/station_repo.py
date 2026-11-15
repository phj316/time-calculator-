# #7 역 저장소 — 데이터 계층: 계산 규칙을 모름
#
# resources/stations.json(T1, scripts/build_stations.py로 생성)을 읽어 역 검색·조회를 한다.
# 외부 API를 부르지 않는다. ODsay 역 ID도 파일에 이미 들어 있다.
#
# 화면에 돌려주는 형식 (예전 SAMPLE_STATIONS와 같음):
#   {"name": "홍대입구", "lines": ["2호선", "공항철도", "경의중앙선"]}

import json
import re
from functools import lru_cache
from pathlib import Path

from logic.geo import distance_m, walk_minutes

STATIONS_PATH = Path(__file__).resolve().parent.parent / "resources" / "stations.json"
NEAR_DISTANCE_M = 1500  # 이보다 먼 역은 '가까운 역' 후보로 보지 않는다 (걸어서 약 28분)


def search_stations(query: str) -> list[dict]:
    """역 이름 일부·줄임말로 후보 찾기. '홍대', '홍대입구역', '고터' 모두 된다.
    이름이 똑같은 역, 검색어로 시작하는 역, 나머지 순서. 각각 가나다순."""
    q = search_key(query)
    if not q:
        return []
    found = [s for s in _load()
             if q in s["searchKey"] or any(q in search_key(a) for a in s["aliases"])]
    # 이름이 똑같은 역 → 검색어로 시작하는 역 → 나머지, 각각 가나다순 ('서울역' 검색 시 서울대입구보다 서울역이 먼저)
    found.sort(key=lambda s: (s["searchKey"] != q, not s["searchKey"].startswith(q), s["name"]))
    return [{"name": s["name"], "lines": s["lines"]} for s in found]


def get_station(name: str) -> dict | None:
    """정확한 역 이름(화면에서 고른 값) → 역 항목 전체(odsayIds 포함). 목록에 없으면 None."""
    return next((s for s in _load() if s["name"] == name), None)


def get_odsay_id(name: str, line: str) -> int | None:
    """역 이름 + 노선 → ODsay 역 ID. 환승역은 노선마다 ID가 다르다."""
    station = get_station(name)
    return station["odsayIds"].get(line) if station else None


def nearest_stations(lat: float, lng: float, limit: int = 3, max_distance_m: float = NEAR_DISTANCE_M,
                     exclude: str | None = None) -> list[dict]:
    """좌표에서 가까운 역 순서로 최대 limit개. max_distance_m 안에 역이 없으면 가장 가까운 역 하나만.

    환승역은 노선마다 출입구 위치가 달라 노선별 좌표 중 가장 가까운 것을 쓴다.
    같은 이름이 다른 곳에 있는 역(5호선 양평 / 경의중앙선 양평)도 가까운 쪽으로 계산된다.
    exclude: 빼고 찾을 역 이름 (예: 도착역)
    반환: [{"name", "lines", "distanceM", "walkMinutes"}, ...]
    """
    found = []
    for s in _load():
        coords = s.get("coords") or {}
        if not coords or s["name"] == exclude:
            continue
        d = min(distance_m(lat, lng, c[0], c[1]) for c in coords.values())
        found.append((d, s))
    found.sort(key=lambda x: x[0])
    near = [x for x in found[:limit] if x[0] <= max_distance_m] or found[:1]
    return [{"name": s["name"], "lines": s["lines"], "distanceM": round(d), "walkMinutes": walk_minutes(d)}
            for d, s in near]


def station_coords(name: str, line: str | None = None) -> tuple[float, float] | None:
    """역 좌표 (위도, 경도). 환승역은 노선마다 좌표가 달라 line을 주면 그 노선 좌표, 없으면 첫 좌표.
    역이나 좌표가 없으면 None."""
    station = get_station(name)
    coords = (station or {}).get("coords") or {}
    if not coords:
        return None
    lat, lng = coords.get(line) or next(iter(coords.values()))
    return (lat, lng)


def distance_to_station(name: str, lat: float, lng: float) -> float | None:
    """좌표에서 역까지 직선거리(m). 환승역은 노선별 좌표 중 가장 가까운 것. 역·좌표가 없으면 None."""
    coords = ((get_station(name) or {}).get("coords") or {}).values()
    return min((distance_m(lat, lng, c[0], c[1]) for c in coords), default=None)


def search_key(text: str) -> str:
    """검색 비교용: 공백·괄호·가운뎃점 제거, 끝의 '역' 제거 (scripts/build_stations.py와 같은 규칙)"""
    s = re.sub(r"[\s()·.\-]", "", text)
    if s.endswith("역") and len(s) > 2:
        s = s[:-1]
    return s


@lru_cache(maxsize=1)
def _load() -> list[dict]:
    return json.loads(STATIONS_PATH.read_text(encoding="utf-8"))
