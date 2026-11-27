# 시간표 API(TAGO) 상행·하행 바로잡기 — 로직 계층: API를 부르지 않고, 받은 두 방향 시간표에서 고르기만 한다
#
# ODsay 경로의 방향(wayCode)을 시간표 API의 상행(U)·하행(D)으로 바꿔 쓰는데, 노선마다 기준이 다른 경우가 있다.
#   - 우이신설경전철: ODsay와 TAGO의 상행·하행이 반대 (신설동 → 북한산우이가 ODsay는 하행, TAGO는 상행) (2026-11-27 확인)
#   - 신분당선: TAGO 상행·하행 목록에 양쪽 방향 열차(신사행·광교행)가 섞여 있음 (2026-11-27 확인)
# 그래서 TAGO 구간은 두 방향을 다 받아서
#   1) 행선지가 이 구간 안쪽 역(탑승역 다음 역 ~ 하차역)인 열차가 있는 쪽을 진짜 방향으로 고르고
#   2) 두 목록에 같은 행선지가 섞여 있으면, 역 좌표로 보아 뒤쪽(탑승역 쪽)으로 가는 열차를 뺀다.
# 1~9호선 CSV 구간은 열차별 정차역으로 방향을 정하므로 여기를 거치지 않는다.

from typing import Callable

from logic.geo import distance_m

Coords = tuple[float, float]


def _norm(name: str | None) -> str:
    from logic.train_filter import _norm as norm   # 종착 열차 제외와 같은 이름 비교 기준
    return norm(name)


def choose_direction(requested: list[dict], opposite: list[dict], stops: list[str],
                     coords_of: Callable[[str], Coords | None]) -> list[dict]:
    """ODsay 방향으로 받은 시간표(requested)와 반대 방향 시간표(opposite) 중 실제로 이 구간을 가는 열차 목록.

    stops: 이 구간에서 지나는 역 (탑승역 → 하차역). coords_of: 역 이름 → (위도, 경도), 모르면 None.
    판단할 근거가 없으면 requested를 그대로 돌려준다 (지금까지와 같은 동작).
    """
    if len(stops) < 2:
        return requested
    ahead = {_norm(s) for s in stops[1:]}
    start, end = coords_of(stops[0]), coords_of(stops[-1])

    def reaches(trains: list[dict]) -> int:   # 행선지가 구간 안쪽 역인 열차 수
        return sum(1 for t in trains if _norm(t.get("destination")) in ahead)

    def toward(trains: list[dict]) -> float:  # 좌표를 아는 행선지 중 하차역 쪽으로 가는 비율
        known = [c for c in (coords_of(t.get("destination") or "") for t in trains) if c]
        if not known or not start or not end:
            return 0.0
        return sum(1 for c in known if distance_m(*c, *end) < distance_m(*c, *start)) / len(known)

    chosen, other = requested, opposite
    r_req, r_opp = reaches(requested), reaches(opposite)
    if (r_req == 0 and r_opp > 0) or (r_req == 0 and r_opp == 0 and toward(opposite) > toward(requested)):
        chosen, other = opposite, requested

    # 두 목록에 같은 행선지가 있으면 방향이 섞인 데이터 → 뒤쪽으로 가는 열차를 뺀다
    dests = lambda trains: {_norm(t.get("destination")) for t in trains if t.get("destination")}
    if start and end and (dests(chosen) & dests(other)) - ahead:
        span = distance_m(*start, *end)

        def goes_back(t: dict) -> bool:
            if _norm(t.get("destination")) in ahead:
                return False
            c = coords_of(t.get("destination") or "")
            return bool(c) and distance_m(*c, *end) > span and distance_m(*c, *start) < distance_m(*c, *end)

        chosen = [t for t in chosen if not goes_back(t)]
    return chosen
