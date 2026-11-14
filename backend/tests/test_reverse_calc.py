# reverse_calc 테스트
import json
from pathlib import Path

import pytest

from logic.reverse_calc import (
    calc_ride_minutes,
    calc_total_minutes,
    calc_wake_up_minutes,
    find_last_train_chain,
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


# --- find_last_train_chain: 구간별 시간표 → 막차 조합 ---

HONGIK_DAEHWA = [
    {"line": "경의중앙선", "from": "홍대입구", "to": "대곡", "rideMinutes": 22,
     "departures": ["22:48", "23:08", "23:28"]},
    {"line": "3호선", "from": "대곡", "to": "대화", "rideMinutes": 14,
     "departures": ["23:10", "23:36", "23:52"]},
]


def test_last_train_chain_picks_latest_connecting_trains():
    # 3호선 막차 23:52 → 경의중앙선은 도착 + 도보 3분 ≤ 23:52 인 23:08 (23:28은 23:53 도착이라 탈락)
    # 23:08을 타면 대곡 23:30 도착 + 도보 3분 → 23:52 막차까지 기다리지 않고 바로 오는 23:36을 탄다
    chain = find_last_train_chain(HONGIK_DAEHWA, [3])
    assert [(s["depart"], s["arrive"]) for s in chain] == [("23:08", "23:30"), ("23:36", "23:50")]
    assert chain[0]["transferMinutes"] == 6
    assert "departures" not in chain[0]


def test_last_train_chain_feeds_reverse_calc():
    chain = find_last_train_chain(HONGIK_DAEHWA, [3])
    result = reverse_calc(chain, 7, 5)
    assert to_hhmm(result.wake_up_minutes) == "22:56"
    assert result.total_minutes == 7 + 5 + (to_minutes("23:50") - to_minutes("23:08"))


def test_last_train_chain_across_midnight():
    segments = [
        {"line": "2호선", "rideMinutes": 10, "departures": ["05:30", "23:40", "23:55"]},
        {"line": "3호선", "rideMinutes": 10, "departures": ["05:40", "00:05"]},
    ]
    # 첫차(05:xx)는 운행일 기준 가장 이른 열차라 막차로 뽑히지 않는다
    chain = find_last_train_chain(segments, [2])
    assert [s["depart"] for s in chain] == ["23:40", "00:05"]


def test_last_train_chain_none_when_no_connection():
    segments = [
        {"line": "A", "rideMinutes": 30, "departures": ["23:40"]},
        {"line": "B", "rideMinutes": 10, "departures": ["23:50"]},
    ]
    assert find_last_train_chain(segments) is None


def test_last_train_chain_walk_count_mismatch_raises():
    with pytest.raises(ValueError):
        find_last_train_chain(HONGIK_DAEHWA, [3, 3])


def test_last_train_chain_transfer_buffer_skips_tight_connection():
    # 23:40 출발 → 23:50 도착 + 도보 2분 = 23:52, 다음 열차 23:53: 여유 0분이면 탈 수 있다
    segments = [
        {"line": "A", "rideMinutes": 10, "departures": ["23:20", "23:40"]},
        {"line": "B", "rideMinutes": 10, "departures": ["23:53"]},
    ]
    assert [s["depart"] for s in find_last_train_chain(segments, [2])] == ["23:40", "23:53"]
    # 여유 1분이면 23:53 ≤ 23:53 → 아직 탈 수 있다 (경계값)
    assert [s["depart"] for s in find_last_train_chain(segments, [2], 1)] == ["23:40", "23:53"]
    # 여유 2분이면 빠듯한 23:40은 빠지고 한 대 앞 23:20을 탄다. 환승 연결 시간은 실제 값(도보+대기)
    chain = find_last_train_chain(segments, [2], 2)
    assert [s["depart"] for s in chain] == ["23:20", "23:53"]
    assert chain[0]["transferMinutes"] == 23


def test_last_train_chain_negative_transfer_buffer_raises():
    with pytest.raises(ValueError):
        find_last_train_chain(HONGIK_DAEHWA, [3], -1)


def test_last_train_chain_takes_next_connecting_train_after_transfer():
    # 실제 대곡 시간표와 같은 상황: 3호선 막차는 00:28이지만, 23:26 경의중앙선(20분)을 타면
    # 23:46 도착 + 도보 4 + 여유 1 = 23:51 이후 첫 열차(23:51)를 탄다. 00:28까지 기다리지 않는다
    segments = [
        {"line": "경의중앙선", "rideMinutes": 20, "departures": ["22:57", "23:08", "23:26"]},
        {"line": "3호선", "rideMinutes": 13, "departures": ["23:45", "23:51", "00:01", "00:28"]},
    ]
    chain = find_last_train_chain(segments, [4], 1)
    assert [s["depart"] for s in chain] == ["23:26", "23:51"]
    assert chain[0]["transferMinutes"] == 5


# --- 원하는 귀가 시각(arrive_by): 마지막 구간 도착이 그 시각 이하인 조합 중 가장 늦은 것 ---

def test_arrive_by_picks_latest_chain_arriving_in_time():
    # 막차 조합은 23:50 대화 도착. 23:40까지 도착하는 3호선 중 가장 늦은 건 23:10(23:24 도착)
    # → 경의중앙선은 출발 + 22 + 도보 3 ≤ 23:10 인 22:28 (22:48은 23:13이라 탈락)
    # → 22:28을 타면 대곡 22:50 + 3 = 22:53 이후 바로 오는 22:55 3호선을 탄다 (23:09 도착)
    segments = [
        {"line": "경의중앙선", "rideMinutes": 22, "departures": ["22:28", "22:48", "23:08", "23:28"]},
        {"line": "3호선", "rideMinutes": 14, "departures": ["22:55", "23:10", "23:36", "23:52"]},
    ]
    chain = find_last_train_chain(segments, [3], arrive_by="23:40")
    assert [(s["depart"], s["arrive"]) for s in chain] == [("22:28", "22:50"), ("22:55", "23:09")]


def test_arrive_by_boundary_is_inclusive():
    segments = [{"line": "A", "rideMinutes": 10, "departures": ["23:00", "23:20", "23:30"]}]
    assert find_last_train_chain(segments, arrive_by="23:30")[0]["depart"] == "23:20"
    assert find_last_train_chain(segments, arrive_by="23:29")[0]["depart"] == "23:00"


def test_arrive_by_later_than_last_train_gives_last_train():
    assert find_last_train_chain(HONGIK_DAEHWA, [3], arrive_by="01:00") == find_last_train_chain(HONGIK_DAEHWA, [3])


def test_arrive_by_across_midnight():
    # 운행일 기준이라 00:20은 23:50보다 늦은 시각
    segments = [{"line": "A", "rideMinutes": 10, "departures": ["23:30", "23:55", "00:15"]}]
    assert find_last_train_chain(segments, arrive_by="00:20")[0]["depart"] == "23:55"
    assert find_last_train_chain(segments, arrive_by=to_minutes("00:20"))[0]["depart"] == "23:55"


def test_arrive_by_too_early_returns_none():
    assert find_last_train_chain(HONGIK_DAEHWA, [3], arrive_by="23:00") is None


# --- T7: T4 실제 경로 정답 케이스를 시간표부터 끝까지 통과하는지 ---
# 시간표(timetable)만 넣고 막차 조합 → 일어날 시각·소요 시간까지 계산해 손으로 구한 정답과 비교한다.
# 목적지 미도달 열차(unreachable)는 손으로 판단한 값을 그대로 빼고 넣는다 (#5 필터는 test_train_filter.py에서 따로 확인)
TIMETABLE_CASES = [c for c in CASES if "timetable" in c]


def _segments_from_timetable(timetable: dict) -> list[dict]:
    return [
        {
            "line": seg["line"], "from": seg["from"], "to": seg["to"], "rideMinutes": seg["rideMinutes"],
            "departures": [d for d, _ in seg["trains"] if d not in seg.get("unreachable", [])],
        }
        for seg in timetable["segments"]
    ]


def test_t4_timetable_cases_exist():
    # T4 완료 조건: 실제 경로 5개 이상, 환승 경로·중간 종착열차 경로 각 1개 이상
    assert len(TIMETABLE_CASES) >= 5
    assert any(len(c["timetable"]["segments"]) >= 2 for c in TIMETABLE_CASES)
    assert any(seg.get("unreachable") for c in TIMETABLE_CASES for seg in c["timetable"]["segments"])


@pytest.mark.parametrize("case", TIMETABLE_CASES, ids=[c["id"] for c in TIMETABLE_CASES])
def test_t4_case_from_timetable(case):
    tt, inp, exp = case["timetable"], case["input"], case["expected"]
    chain = find_last_train_chain(
        _segments_from_timetable(tt), tt["transferWalkMinutes"], tt["transferBufferMinutes"])

    assert chain is not None
    # 손으로 고른 열차(출발·도착)와 같은 열차를 고른다
    assert [(s["depart"], s["arrive"]) for s in chain] == [(s["depart"], s["arrive"]) for s in inp["segments"]]

    result = reverse_calc(chain, inp["walkMinutes"], inp["bufferMinutes"])
    assert to_hhmm(result.wake_up_minutes) == exp["wakeUpTime"]
    assert result.wake_up_minutes == exp["wakeUpMinutes"]
    assert result.total_minutes == exp["totalMinutes"]
