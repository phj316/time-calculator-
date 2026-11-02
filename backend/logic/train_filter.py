# #5 열차 필터 — 로직 계층: UI·ODsay 응답 형식을 모름
#
# 한 구간(같은 노선·같은 방향)의 출발 열차 중 하차역까지 못 가는 열차를 사유와 함께 걸러낸다.
#
#   stops = 이 구간에서 지나는 역 순서 (탑승역 → 하차역)
#   종착역이 stops 안에서 하차역보다 앞이면 하차역에 못 간다 → "목적지 미도달"
#   종착역이 하차역이거나 stops 밖이면 간다 (방향별 시간표라 stops 밖 = 하차역 너머)

from typing import NamedTuple

REASON_NOT_REACHING = "목적지 미도달"
REASON_CANCELLED = "운행 중단"
REASON_NO_DESTINATION = "종착역 정보 없음"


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

        reason = _exclude_reason(train, before_target)
        if reason is None:
            kept.append(train)
        else:
            excluded.append({"line": line, **train, "reason": reason})

    return FilterResult(kept=kept, excluded=excluded)


def _exclude_reason(train: dict, before_target: set[str]) -> str | None:
    if train.get("cancelled"):
        return REASON_CANCELLED
    destination = (train.get("destination") or "").strip()
    if not destination:
        return REASON_NO_DESTINATION
    if destination in before_target:
        return REASON_NOT_REACHING
    return None
