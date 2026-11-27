# #5 열차 필터 — 로직 계층: UI·ODsay 응답 형식을 모름
#
# 한 구간(같은 노선·같은 방향)의 출발 열차 중 하차역까지 못 가는 열차를 사유와 함께 걸러낸다.
#
#   stops = 이 구간에서 지나는 역 순서 (탑승역 → 하차역)
#   종착역이 stops 안에서 하차역보다 앞이면 하차역에 못 간다 → "목적지 미도달"
#   종착역이 하차역이거나 stops 밖이면 간다 (방향별 시간표라 stops 밖 = 하차역 너머)
#   단, 노선이 갈라지는 역(지선)이 구간 안에 있으면 stops 밖이어도 다른 갈래로 빠질 수 있다
#   예: 1호선 수원 → 평택에서 서동탄행은 병점에서 서동탄 쪽으로 빠지므로 평택에 못 간다 → BRANCH_JUNCTIONS

import re
from typing import NamedTuple

REASON_NOT_REACHING = "목적지 미도달"
REASON_CANCELLED = "운행 중단"
REASON_NO_DESTINATION = "종착역 정보 없음"


# 갈림역 → {갈림역 다음 역: 그 갈래로 가는 종착역들}
# 열차 종착역이 어느 갈래에 있는데 구간이 그 갈래로 가지 않으면, 그 열차는 갈림역에서 구간을 벗어난다.
# 한쪽 갈래만 적어도 된다 (예: 가좌는 서울역 방면만). 표에 없는 종착역은 기존 규칙대로 하차역 너머로 본다.
BRANCH_JUNCTIONS: dict[str, dict[str, set[str]]] = {
    # 1호선: 구로에서 경인선(인천 방면) / 경부선(천안 방면)
    "구로": {
        "구일": {"인천", "동인천", "주안", "부평"},
        "가산디지털단지": {"천안", "신창", "아산", "평택", "서동탄", "병점", "수원", "안양", "광명", "금천구청"},
    },
    # 1호선: 금천구청에서 광명 셔틀 / 경부선
    "금천구청": {
        "광명": {"광명"},
        "석수": {"천안", "신창", "아산", "평택", "서동탄", "병점", "수원", "안양"},
    },
    # 1호선: 병점에서 서동탄 / 경부선(천안 방면)
    "병점": {
        "서동탄": {"서동탄"},
        "세마": {"천안", "신창", "아산", "평택"},
    },
    # 5호선: 강동에서 하남 방면 / 마천 방면
    "강동": {
        "길동": {"하남검단산", "하남시청", "하남풍산", "상일동"},
        "둔촌동": {"마천"},
    },
    # 2호선 지선
    "성수": {"용답": {"신설동"}},
    "신도림": {"도림천": {"까치산"}},
    # 경의중앙선: 가좌에서 서울역 방면 / 용산 방면
    "가좌": {"신촌": {"서울"}},  # 이름은 _norm 기준으로 적는다 ('서울역' → '서울')
}


def _norm(name: str | None) -> str:
    """역 이름 비교용: 괄호 부분, 가운데 점, 끝의 '역'을 뗀다. '죽전(단국대)' → '죽전', '서울역' → '서울',
    '전대.에버랜드'(시간표 API) / '전대·에버랜드'(역 목록) → '전대에버랜드'"""
    name = re.sub(r"\(.*?\)|[.·]", "", name or "").strip()
    return name[:-1] if len(name) > 2 and name.endswith("역") else name


def branch_leave_index(destination: str | None, stops: list[str]) -> int | None:
    """열차가 갈림역에서 구간과 다른 갈래로 빠지면 그 갈림역의 stops 안 위치. 아니면 None.

    stops 마지막 역(하차역)이 갈림역이면 거기까지는 가므로 보지 않는다.
    """
    dest = _norm(destination)
    if not dest:
        return None
    names = [_norm(s) for s in stops]
    for i, name in enumerate(names[:-1]):
        sides = BRANCH_JUNCTIONS.get(name)
        if not sides:
            continue
        dest_sides = {side for side, terminals in sides.items() if dest in terminals}
        if dest_sides and names[i + 1] not in dest_sides:  # 종착역이 있는 갈래로 가지 않는다
            return i
    return None


class FilterResult(NamedTuple):
    kept: list[dict]  # 탈 수 있는 열차 (입력 순서 유지)
    excluded: list[dict]  # 제외된 열차 + "reason" (+ "line")


def filter_trains(trains: list[dict] | None, stops: list[str], line: str | None = None) -> FilterResult:
    """하차역까지 가지 않는 열차를 제외한다.

    trains: [{"depart": "HH:MM", "destination": "구파발", "cancelled": False}, ...]
            cancelled는 없으면 운행으로 본다. None이나 빈 목록이면 빈 결과
    stops:  ["대곡", "백석", ..., "대화"]  탑승역부터 하차역까지 2개 이상
    line:   제외 목록에 표시할 노선. 열차에 "line"이 이미 있으면 그 값을 쓴다

    반환: FilterResult(kept, excluded). 입력 열차는 바꾸지 않는다.
    """
    if not stops or len(stops) < 2:
        raise ValueError(f"구간 역 목록은 탑승역·하차역을 포함해 2개 이상이어야 함: {stops!r}")

    before_target = set(stops[:-1])  # 탑승역 포함: 탑승역에서 끝나는 열차도 못 탄다
    kept, excluded = [], []
    for train in trains or []:
        if not isinstance(train, dict):
            raise ValueError(f"열차 정보 형식이 잘못됨: {train!r}")

        reason = _exclude_reason(train, before_target, stops)
        if reason is None:
            kept.append(train)
        else:
            excluded.append({"line": line, **train, "reason": reason})

    return FilterResult(kept=kept, excluded=excluded)


def _exclude_reason(train: dict, before_target: set[str], stops: list[str]) -> str | None:
    if train.get("cancelled"):
        return REASON_CANCELLED
    destination = (train.get("destination") or "").strip()
    if not destination:
        return REASON_NO_DESTINATION
    if destination in before_target:
        return REASON_NOT_REACHING
    if branch_leave_index(destination, stops) is not None:  # 갈림역에서 다른 갈래로 빠짐
        return REASON_NOT_REACHING
    return None
