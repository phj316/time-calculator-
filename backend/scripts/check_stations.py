"""
T1 완료 조건 검사 — stations.json 이 제대로 만들어졌는지 확인

실행 (backend 폴더에서):  python scripts/check_stations.py
ODsay 역 ID는 비어 있어도 된다 (그 역을 처음 계산할 때 받음)
모두 [통과]면 T1 완료 조건 충족
"""

import json
import re
import sys
from pathlib import Path

STATIONS = Path(__file__).resolve().parent.parent / "resources" / "stations.json"

# (입력, 결과에 꼭 나와야 하는 역) — 5주차 완료 조건 + 시연 경로
SEARCH_CASES = [("홍대", "홍대입구"), ("대화", "대화"), ("홍대입구역", "홍대입구")]


def search_key(text: str) -> str:
    s = re.sub(r"[\s()·.\-]", "", text)
    if s.endswith("역") and len(s) > 2:
        s = s[:-1]
    return s


def search(stations, query: str):
    """역 이름 일부로 후보 찾기 (T5 역 검색칸에서도 같은 방식으로 쓰면 됨)"""
    q = search_key(query)
    if not q:
        return []
    return [s for s in stations
            if q in s["searchKey"] or any(q in search_key(a) for a in s["aliases"])]


def main():
    if not STATIONS.exists():
        sys.exit("[실패] stations.json 이 없어요. 먼저 python scripts/build_stations.py 를 실행하세요.")

    stations = json.loads(STATIONS.read_text(encoding="utf-8"))
    ok = True

    def report(passed, msg):
        nonlocal ok
        ok = ok and passed
        print(("[통과] " if passed else "[실패] ") + msg)

    names = [s["name"] for s in stations]
    report(len(names) == len(set(names)), f"역 이름 중복 없음 (역 {len(names)}개)")

    # ODsay 역 ID는 그 역을 처음 계산할 때 받으므로(route_service._station_odsay_ids) 비어 있어도 실패가 아님
    no_id = [f'{s["name"]} {line}' for s in stations for line in s["lines"]
             if not isinstance(s.get("odsayIds", {}).get(line), int)]
    bad_id = [s["name"] for s in stations
              if any(v is not None and not isinstance(v, int) for v in s.get("odsayIds", {}).values())]
    report(not bad_id, "ODsay 역 ID 형식 (숫자 또는 비어 있음)" + (f" — 잘못됨: {', '.join(bad_id)}" if bad_id else ""))
    total = sum(len(s["lines"]) for s in stations)
    print(f"[안내] ODsay 역 ID 있음 {total - len(no_id)}/{total}개 노선 - 나머지는 처음 계산할 때 받음")

    # 위치로 출발역 찾기에 쓰는 좌표 (노선별 [위도, 경도], 수도권 범위 안)
    no_coords = [f'{s["name"]} {line}' for s in stations for line in s["lines"]
                 if line not in (s.get("coords") or {})]
    bad_coords = [s["name"] for s in stations for lat, lng in (s.get("coords") or {}).values()
                  if not (36.5 < lat < 38.5 and 126 < lng < 128)]
    report(not no_coords, f"좌표 있음 {total - len(no_coords)}/{total}개 노선"
           + (f" — 없음: {', '.join(no_coords[:10])}" if no_coords else ""))
    report(not bad_coords, "좌표가 수도권 범위 안" + (f" — 벗어남: {', '.join(bad_coords)}" if bad_coords else ""))

    for query, expected in SEARCH_CASES:
        found = [s["name"] for s in search(stations, query)]
        report(expected in found, f'"{query}" 검색 → {found or "결과 없음"}')

    report(search(stations, "없는역이름") == [], '"없는역이름" 검색 → 결과 없음')

    print("\n모두 통과! T1 완료 조건 충족" if ok else "\n실패 항목을 고친 뒤 다시 실행하세요.")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
