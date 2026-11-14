# #4 역산 계산 — 로직 계층: UI·ODsay 응답 형식을 모름
#
# 입력 구간(segment)은 data 계층이 넘겨준 {"depart": "HH:MM", "arrive": "HH:MM"} 목록이다.
# 첫 구간 출발이 탑승할 막차, 구간 사이 빈 시간이 환승 시간이다.
#
#   일어날 시각   = 막차 출발 - 도보 - 여유
#   예상 소요 시간 = 도보 + 여유 + (마지막 도착 - 첫 출발)   # 승차 + 환승

from typing import NamedTuple

from logic.time_utils import to_hhmm, to_minutes


class ReverseCalcResult(NamedTuple):
    wake_up_minutes: int  # 운행일 기준 분 (time_utils.to_hhmm으로 표시)
    total_minutes: int


def calc_wake_up_minutes(train_depart: int, walk_minutes: int, buffer_minutes: int) -> int:
    """막차 출발(분)에서 도보·여유 시간을 빼서 일어날 시각(분)을 구한다. 1388, 7, 5 → 1376"""
    _check_non_negative(walk_minutes, buffer_minutes)
    return train_depart - walk_minutes - buffer_minutes


def calc_ride_minutes(segments: list[dict]) -> int:
    """승차 + 환승 시간 = 마지막 구간 도착 - 첫 구간 출발"""
    if not segments:
        raise ValueError("구간이 비어 있음")

    prev_arrive = None
    for seg in segments:
        depart, arrive = to_minutes(seg["depart"]), to_minutes(seg["arrive"])
        if arrive < depart:
            raise ValueError(f"도착이 출발보다 빠른 구간: {seg}")
        if prev_arrive is not None and depart < prev_arrive:
            raise ValueError(f"이전 구간 도착 전에 출발하는 구간: {seg}")
        prev_arrive = arrive

    return to_minutes(segments[-1]["arrive"]) - to_minutes(segments[0]["depart"])


def calc_total_minutes(segments: list[dict], walk_minutes: int, buffer_minutes: int) -> int:
    """예상 소요 시간 = 도보 + 여유 + 승차 + 환승"""
    _check_non_negative(walk_minutes, buffer_minutes)
    return walk_minutes + buffer_minutes + calc_ride_minutes(segments)


def reverse_calc(segments: list[dict], walk_minutes: int, buffer_minutes: int) -> ReverseCalcResult:
    """막차 경로 하나에 대해 일어날 시각과 예상 소요 시간을 함께 계산한다."""
    total = calc_total_minutes(segments, walk_minutes, buffer_minutes)
    wake_up = calc_wake_up_minutes(to_minutes(segments[0]["depart"]), walk_minutes, buffer_minutes)
    return ReverseCalcResult(wake_up_minutes=wake_up, total_minutes=total)


def find_last_train_chain(segments: list[dict], transfer_walk_minutes: list[int] | None = None,
                          transfer_buffer_minutes: int = 0, arrive_by: str | int | None = None) -> list[dict] | None:
    """구간별 시간표로 '목적지까지 이어지는 가장 늦은 열차 조합'을 뒤에서부터 고른다.

    segments: [{"line", "from", "to", "rideMinutes", "departures": ["HH:MM", ...]}, ...]
              departures는 그 구간 끝까지 가는 열차만 남긴 목록이어야 한다 (#5 train_filter)
    transfer_walk_minutes: 구간 i → i+1 환승 도보 시간(분). 없으면 0분
    transfer_buffer_minutes: 환승마다 더 두는 여유(분). 열차 지연·혼잡으로 환승을 놓치지 않도록
                             '도보만으로 빠듯하게 갈아타는' 조합은 고르지 않는다
    arrive_by: "HH:MM" 또는 운행일 기준 분. 주면 마지막 구간 도착이 이 시각 이하인 열차 중에서 고른다 (원하는 귀가 시각 기준).
               없으면 진짜 막차. 운행일 기준(04:00 시작)으로 비교하므로 "00:30"은 "23:50"보다 늦다

    마지막 구간의 막차를 고른 뒤, 앞 구간은 '도착 + 환승 도보 + 환승 여유 ≤ 다음 구간 출발'을
    만족하는 가장 늦은 열차를 고른다. 그렇게 정해진 첫 열차를 타고, 환승역에서는 바로 오는
    열차를 탄다. 이어지는 조합이 없으면 None.
    반환 구간에는 depart/arrive("HH:MM")와 환승 연결 시간(transferMinutes = 도보 + 대기)이 붙어
    reverse_calc()에 그대로 넘길 수 있다.
    """
    if not segments:
        raise ValueError("구간이 비어 있음")
    walks = transfer_walk_minutes or [0] * (len(segments) - 1)
    if len(walks) != len(segments) - 1:
        raise ValueError(f"환승 도보 시간 개수가 맞지 않음: 구간 {len(segments)}개, 환승 {len(walks)}개")
    if transfer_buffer_minutes < 0:
        raise ValueError(f"환승 여유 시간은 0 이상이어야 함: {transfer_buffer_minutes}")

    departures = [[to_minutes(d) for d in seg["departures"]] for seg in segments]
    if arrive_by is not None:
        limit = to_minutes(arrive_by) if isinstance(arrive_by, str) else arrive_by
        last_ride = segments[-1]["rideMinutes"]
        departures[-1] = [d for d in departures[-1] if d + last_ride <= limit]
    gap = [w + transfer_buffer_minutes for w in walks]  # 환승마다 필요한 최소 연결 시간

    # 1) 뒤에서부터: 각 구간에서 '다음 구간 막차에 이어지는' 가장 늦은 열차 → 첫 구간 열차가 정해진다
    departs = [0] * len(segments)
    next_depart = None  # 다음 구간 열차 출발(분)
    for i in reversed(range(len(segments))):
        ride = segments[i]["rideMinutes"]
        candidates = departures[i]
        if next_depart is not None:
            candidates = [d for d in candidates if d + ride + gap[i] <= next_depart]
        if not candidates:
            return None
        departs[i] = next_depart = max(candidates)

    # 2) 앞에서부터: 첫 열차는 그대로 두고, 갈아탈 때는 바로 오는 열차를 탄다.
    #    (뒤 구간까지 막차로 두면 환승역에서 막차까지 기다리는 것으로 계산돼 도착·소요 시간이 늘어난다)
    #    바로 오는 열차는 1)에서 고른 열차보다 늦지 않으므로 arrive_by도 그대로 지켜진다
    for i in range(1, len(segments)):
        ready = departs[i - 1] + segments[i - 1]["rideMinutes"] + gap[i - 1]
        departs[i] = min(d for d in departures[i] if d >= ready)  # 1)에서 고른 열차가 있으므로 비지 않는다

    chain = [
        {
            **{k: v for k, v in seg.items() if k != "departures"},
            "depart": to_hhmm(depart),
            "arrive": to_hhmm(depart + seg["rideMinutes"]),
        }
        for seg, depart in zip(segments, departs)
    ]
    for cur, nxt in zip(chain, chain[1:]):
        cur["transferMinutes"] = to_minutes(nxt["depart"]) - to_minutes(cur["arrive"])
    return chain


def _check_non_negative(walk_minutes: int, buffer_minutes: int) -> None:
    if walk_minutes < 0 or buffer_minutes < 0:
        raise ValueError(f"도보·여유 시간은 0 이상이어야 함: {walk_minutes}, {buffer_minutes}")
