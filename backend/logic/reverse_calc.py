# #4 역산 계산 — 로직 계층: UI·ODsay 응답 형식을 모름
#
# 입력 구간(segment)은 data 계층이 넘겨준 {"depart": "HH:MM", "arrive": "HH:MM"} 목록이다.
# 첫 구간 출발이 탑승할 막차, 구간 사이 빈 시간이 환승 시간이다.
#
#   일어날 시각   = 막차 출발 - 도보 - 여유
#   예상 소요 시간 = 도보 + 여유 + (마지막 도착 - 첫 출발)   # 승차 + 환승

from typing import NamedTuple

from logic.time_utils import to_minutes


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


def _check_non_negative(walk_minutes: int, buffer_minutes: int) -> None:
    if walk_minutes < 0 or buffer_minutes < 0:
        raise ValueError(f"도보·여유 시간은 0 이상이어야 함: {walk_minutes}, {buffer_minutes}")
