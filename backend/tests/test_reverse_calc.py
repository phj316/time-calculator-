# reverse_calc 테스트
import json
from pathlib import Path

import pytest

from logic.reverse_calc import (
    calc_ride_minutes,
    calc_total_minutes,
    calc_wake_up_minutes,
    reverse_calc,
)
from logic.time_utils import to_hhmm, to_minutes

CASES = [
    c for c in json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
    if c["issue"] == 4
]


def test_wake_up_from_last_train():
    # #4 완료 조건: 23:08 출발, 도보 7분, 여유 5분 → 22:56(1376분)
    assert calc_wake_up_minutes(to_minutes("23:08"), 7, 5) == 1376


def test_total_is_walk_buffer_plus_ride_and_transfer():
    # #4 완료 조건: 승차·환승 합 50분 → 7 + 5 + 50 = 62분
    segments = [
        {"depart": "23:08", "arrive": "23:30"},
        {"depart": "23:36", "arrive": "23:58"},
    ]
    assert calc_ride_minutes(segments) == 50
    assert calc_total_minutes(segments, 7, 5) == 62


def test_changing_walk_or_buffer_shifts_result_by_same_amount():
    segments = [{"depart": "23:08", "arrive": "23:30"}]
    base = reverse_calc(segments, 7, 5)
    longer = reverse_calc(segments, 10, 8)
    assert base.wake_up_minutes - longer.wake_up_minutes == 6
    assert longer.total_minutes - base.total_minutes == 6


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_cases_json(case):
    inp, exp = case["input"], case["expected"]
    result = reverse_calc(inp["segments"], inp["walkMinutes"], inp["bufferMinutes"])
    assert result.wake_up_minutes == exp["wakeUpMinutes"]
    assert to_hhmm(result.wake_up_minutes) == exp["wakeUpTime"]
    assert result.total_minutes == exp["totalMinutes"]


def test_empty_segments_raises():
    with pytest.raises(ValueError):
        reverse_calc([], 7, 5)


@pytest.mark.parametrize("walk, buffer", [(-1, 5), (7, -1)])
def test_negative_walk_or_buffer_raises(walk, buffer):
    with pytest.raises(ValueError):
        reverse_calc([{"depart": "23:08", "arrive": "23:30"}], walk, buffer)


@pytest.mark.parametrize("segments", [
    [{"depart": "23:30", "arrive": "23:08"}],
    [{"depart": "23:08", "arrive": "23:30"}, {"depart": "23:20", "arrive": "23:50"}],
])
def test_out_of_order_segments_raise(segments):
    with pytest.raises(ValueError):
        calc_ride_minutes(segments)
