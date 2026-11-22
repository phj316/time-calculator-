# 지하철 노선도 그리기용 데이터 — 데이터 계층: 계산 규칙을 모름
#
# resources/stations_source.csv(노선별 역 좌표)로 '어느 역과 어느 역이 이어져 있는지'를 만든다.
# 파일 속 역 순서는 지선·구간마다 섞여 있어서 그대로 이을 수 없다. 그래서
#   1. 노선마다 가까운 역끼리 잇는다 (최소 신장 트리: 모든 역을 가장 짧은 선들로 한 번씩 이음)
#      → 대부분의 노선은 역이 줄지어 있어서 실제 노선 모양과 같아진다
#   2. 지선·순환선처럼 1번으로 틀리는 곳은 FIXES 표에서 손으로 고친다
# 외부 API를 부르지 않는다. 결과는 처음 한 번 만들고 저장해 둔다.

import csv
import math
from functools import lru_cache
from pathlib import Path

SOURCE_PATH = Path(__file__).resolve().parent.parent / "resources" / "stations_source.csv"

# 가까운 역끼리 이었을 때 실제와 다른 곳: remove(빼기) / add(더하기). 역 이름은 stations_source.csv와 똑같이
FIXES = {
    "2호선": {
        # 성수지선(성수–용답–신답–용두–신설동)이 한양대·신당에 붙어 버림
        "remove": [("한양대", "용답"), ("신당", "신설동")],
        "add": [("성수", "용답"), ("용두(동대문구청)", "신설동")],
    },
    "1호선": {
        # 경부선은 구로에서, 광명 셔틀은 금천구청에서, 서동탄은 병점에서 갈라짐
        "remove": [("구일", "가산디지털단지"), ("관악", "광명"), ("서동탄", "세마")],
        "add": [("구로", "가산디지털단지"), ("금천구청", "광명"), ("병점", "세마")],
    },
    "6호선": {
        # 응암 순환: 응암 → 역촌 → 불광 → 독바위 → 연신내 → 구산 → 응암
        "remove": [("역촌", "구산")],
        "add": [("구산", "응암"), ("독바위", "연신내")],
    },
    "경의중앙선": {
        # 서울역 쪽(서울역–신촌–가좌)과 용산 쪽(용산–효창공원앞–공덕–서강대–홍대입구–가좌)은 따로 감
        "remove": [("효창공원앞", "서울역"), ("서강대", "신촌"), ("중랑", "광운대")],
        "add": [("서울역", "신촌"), ("신촌", "가좌"), ("회기", "광운대")],   # 광운대행은 회기에서 갈라짐
    },
    "의정부경전철": {
        # 한 줄로 이어진 노선인데 의정부중앙이 경전철의정부에 붙어 버림
        "remove": [("경전철의정부", "의정부중앙")],
        "add": [("흥선", "의정부중앙")],
    },
}
# 순환선: 가까운 역끼리 이으면 고리 한 칸이 빠지므로, 끝이 하나뿐인 두 역(지선 끝 제외)을 마저 이음
LOOP_LINES = {"2호선": {"신설동", "까치산", "신정네거리"}}   # 노선: 지선 끝 역들 (이 역들은 끝이 맞음)


def _km(a: tuple, b: tuple) -> float:
    """두 좌표 (위도, 경도) 사이 거리(km). 서울 근처라 평면으로 어림해도 충분"""
    return math.hypot((a[0] - b[0]) * 111.0, (a[1] - b[1]) * 88.4)


def _nearest_tree(points: list[tuple]) -> list[tuple[int, int]]:
    """모든 점을 가장 짧은 선들로 한 번씩 잇기 (프림 알고리즘). 반환: [(i, j), ...]"""
    n = len(points)
    if n < 2:
        return []
    used, best, parent, edges = [False] * n, [math.inf] * n, [-1] * n, []
    best[0] = 0
    for _ in range(n):
        u = min((i for i in range(n) if not used[i]), key=lambda i: best[i])
        used[u] = True
        if parent[u] >= 0:
            edges.append((parent[u], u))
        for v in range(n):
            if not used[v]:
                d = _km(points[u], points[v])
                if d < best[v]:
                    best[v], parent[v] = d, u
    return edges


@lru_cache(maxsize=1)
def subway_map() -> dict:
    """노선도 데이터.
    반환: {"lines": [{"name", "edges": [[from, to], ...], "coords": {역 이름: [위도, 경도]}}],
           "stations": [{"name", "lat", "lng", "lines": [...]}]}
    edges의 from·to는 역 이름. 선은 그 노선의 coords로 그림 (환승역은 노선마다 위치가 조금씩 다름)
    """
    by_line: dict[str, dict[str, tuple]] = {}
    with SOURCE_PATH.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            by_line.setdefault(row["line"], {})[row["name"]] = (float(row["lat"]), float(row["lng"]))

    lines = []
    stations: dict[str, dict] = {}
    for line, coords in by_line.items():
        names = list(coords)
        edges = {frozenset((names[i], names[j])) for i, j in _nearest_tree([coords[n] for n in names])}
        fix = FIXES.get(line, {})
        for a, b in fix.get("remove", []):
            edges.discard(frozenset((a, b)))
        for a, b in fix.get("add", []):
            if a in coords and b in coords:
                edges.add(frozenset((a, b)))
        if line in LOOP_LINES:
            ends = [n for n in names if sum(n in e for e in edges) == 1 and n not in LOOP_LINES[line]]
            if len(ends) == 2:
                edges.add(frozenset(ends))
        lines.append({"name": line, "edges": sorted(sorted(e) for e in edges),
                      "coords": {n: [lat, lng] for n, (lat, lng) in coords.items()}})
        for name, (lat, lng) in coords.items():
            st = stations.setdefault(name, {"name": name, "lat": lat, "lng": lng, "lines": []})
            st["lines"].append(line)
    return {"lines": lines, "stations": list(stations.values())}
