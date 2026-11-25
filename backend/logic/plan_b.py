# 플랜 B: 지금부터 갈 수 있는 데까지 열차 타기 — 로직 계층: UI·ODsay·카카오 응답 형식을 모름
#
# 막차(도착역까지 이어지는 조합)를 놓쳤을 때, 같은 경로 위에서 지금 남은 열차로 가장 멀리 가는 방법을 찾는다.
#   - 구간마다 '탈 수 있는 시각' 이후 출발하는 열차 중 가장 멀리 가는 열차를 탄다 (같으면 먼저 오는 열차)
#   - 구간 끝까지 가면 환승(도보 + 여유) 후 다음 구간에서 반복
#   - 중간에서 끝나는 열차면 그 종착역에서 내린다
#   - 탈 열차가 없으면 지금 있는 역(출발역 또는 환승역)에서 멈춘다
# 내린 역에서 도착역까지는 택시 (요금은 logic/taxi_fare.py)
#
# 열차 종착역(destination)이 구간 역 목록(stations)에 있으면 그 역까지, 목록 밖이면 구간 끝 너머까지 간다고 본다
# (train_filter와 같은 기준. 방향별 시간표라 목록 밖 = 하차역 너머).
# 중간역 도착 시각은 구간 승차 시간을 역 수로 나눠 추정한다.

from logic.time_utils import to_hhmm, to_minutes
from logic.train_filter import branch_leave_index


def follow_route(legs: list[dict], start: int, transfer_walk_minutes: list[int] | None = None,
                 transfer_buffer_minutes: int = 0) -> dict:
    """start(운행일 기준 분)부터 경로를 따라가며 탈 열차와 내릴 역을 정한다.

    legs: [{"line", "from", "to", "rideMinutes", "stations": [탑승역, ..., 하차역],
            "trains": [{"depart": "HH:MM", "destination": "능곡", "cancelled": False}, ...]}, ...]
          trains는 걸러내지 않은 전체 열차 (중간 종착 열차 포함)
    start: 첫 구간 승강장에 닿는 시각 (지금 + 역까지 도보)
    반환: {"rides": [{"line", "from", "to", "depart", "arrive", "destination", "rideMinutes"}, ...],
           "dropStation": 내릴 역, "dropTime": "HH:MM", "dropMinutes": 분, "reachesArrival": bool}
    """
    if not legs:
        raise ValueError("구간이 비어 있음")
    walks = transfer_walk_minutes or [0] * (len(legs) - 1)
    if len(walks) != len(legs) - 1:
        raise ValueError(f"환승 도보 시간 개수가 맞지 않음: 구간 {len(legs)}개, 환승 {len(walks)}개")

    rides = []
    ready = start          # 이 구간 승강장에 닿는 시각
    here = legs[0]["from"]  # 지금 있는 역
    here_time = start       # 그 역에 있는 시각 (열차를 하나도 못 타면 출발 시각 그대로)
    for i, leg in enumerate(legs):
        stations = leg["stations"]
        if len(stations) < 2:
            raise ValueError(f"구간 역 목록은 2개 이상이어야 함: {stations!r}")
        best = _farthest_train(leg["trains"], stations, ready)
        if best is None:
            break
        depart, reach = best
        ride = round(leg["rideMinutes"] * reach / (len(stations) - 1))
        arrive = depart + ride
        rides.append({
            "line": leg["line"], "from": stations[0], "to": stations[reach],
            "depart": to_hhmm(depart), "arrive": to_hhmm(arrive), "rideMinutes": ride,
            "destination": _destination(leg["trains"], depart, reach, stations),
        })
        here, here_time = stations[reach], arrive
        if reach < len(stations) - 1:
            break  # 중간 종착: 여기서 내린다
        if i < len(legs) - 1:
            ready = arrive + walks[i] + transfer_buffer_minutes

    reaches = bool(rides) and len(rides) == len(legs) and rides[-1]["to"] == legs[-1]["stations"][-1]
    return {
        "rides": rides,
        "dropStation": here,
        "dropTime": to_hhmm(here_time),
        "dropMinutes": here_time,
        "reachesArrival": reaches,
    }


def _farthest_train(trains: list[dict], stations: list[str], ready: int) -> tuple[int, int] | None:
    """ready 이후 출발하는 열차 중 가장 멀리 가는 열차 → (출발 분, 내릴 역 위치). 같으면 먼저 오는 열차.
    탑승역에서 끝나는 열차(위치 0)는 못 탄다."""
    best = None
    for t in trains or []:
        if t.get("cancelled"):
            continue
        depart = to_minutes(t["depart"])
        if depart < ready:
            continue
        reach = _reach_index(t.get("destination"), stations)
        if reach == 0:
            continue
        if best is None or reach > best[1] or (reach == best[1] and depart < best[0]):
            best = (depart, reach)
    return best


def _reach_index(destination: str | None, stations: list[str]) -> int:
    """열차가 이 구간에서 어디까지 가는지 (stations 안 위치). 목록 밖·정보 없음 → 구간 끝."""
    dest = (destination or "").strip()
    if dest in stations:
        return stations.index(dest)
    leave = branch_leave_index(dest, stations)  # 갈림역에서 다른 갈래로 빠지면 거기서 내린다
    if leave is not None:
        return leave
    return len(stations) - 1


def _destination(trains: list[dict], depart: int, reach: int, stations: list[str]) -> str | None:
    for t in trains:
        if to_minutes(t["depart"]) == depart and _reach_index(t.get("destination"), stations) == reach:
            return t.get("destination")
    return None
