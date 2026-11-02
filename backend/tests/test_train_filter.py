# train_filter 테스트
import json
from pathlib import Path

import pytest

from logic.train_filter import (
    REASON_CANCELLED,
    REASON_NO_DESTINATION,
    REASON_NOT_REACHING,
    filter_trains,
)

CASES = [
    c for c in json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
    if c["issue"] == 5
]

# 3호선 연신내 → 대화 (대화 방면)
L3_TO_DAEHWA = ["연신내", "구파발", "지축", "삼송", "원흥", "원당", "화정",
                "대곡", "백석", "마두", "정발산", "주엽", "대화"]


def test_terminating_train_is_excluded_with_reason():
    # #5 완료 조건: 대화까지 못 가는 3호선 23:45 구파발행이 빠지고 사유가 남는다
    trains = [
        {"depart": "23:30", "destination": "대화"},
        {"depart": "23:45", "destination": "구파발"},
    ]
    result = filter_trains(trains, L3_TO_DAEHWA, line="3호선")
    assert result.kept == [{"depart": "23:30", "destination": "대화"}]
    assert result.excluded == [
        {"line": "3호선", "depart": "23:45", "destination": "구파발", "reason": REASON_NOT_REACHING},
    ]


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_cases_json(case):
    inp, exp = case["input"], case["expected"]
    result = filter_trains(inp["trains"], inp["stops"], inp.get("line"))
    assert [t["depart"] for t in result.kept] == exp["keptDepartures"]
    assert [(t["depart"], t["reason"]) for t in result.excluded] == [tuple(e) for e in exp["excluded"]]


def test_all_trains_excluded_returns_empty_kept():
    trains = [
        {"depart": "23:40", "destination": "구파발"},
        {"depart": "23:50", "destination": "화정"},
    ]
    result = filter_trains(trains, L3_TO_DAEHWA)
    assert result.kept == []
    assert len(result.excluded) == 2


def test_nothing_excluded_keeps_original_list():
    trains = [
        {"depart": "23:10", "destination": "대화"},
        {"depart": "23:36", "destination": "대화"},
    ]
    result = filter_trains(trains, L3_TO_DAEHWA)
    assert result.kept == trains
    assert result.excluded == []


def test_train_going_beyond_target_is_kept():
    # 경의중앙선 대곡 하차: 일산·문산행은 대곡 너머까지 가므로 탈 수 있다
    stops = ["홍대입구", "가좌", "디지털미디어시티", "수색", "능곡", "대곡"]
    trains = [{"depart": "23:08", "destination": "일산"}, {"depart": "23:28", "destination": "문산"}]
    assert filter_trains(trains, stops).kept == trains


def test_train_ending_at_boarding_station_is_excluded():
    result = filter_trains([{"depart": "23:50", "destination": "연신내"}], L3_TO_DAEHWA)
    assert result.excluded[0]["reason"] == REASON_NOT_REACHING


def test_cancelled_train_is_excluded_first():
    result = filter_trains([{"depart": "23:36", "destination": "대화", "cancelled": True}], L3_TO_DAEHWA)
    assert result.kept == []
    assert result.excluded[0]["reason"] == REASON_CANCELLED


@pytest.mark.parametrize("train", [{"depart": "23:36"}, {"depart": "23:36", "destination": None},
                                   {"depart": "23:36", "destination": "  "}])
def test_missing_destination_is_excluded(train):
    assert filter_trains([train], L3_TO_DAEHWA).excluded[0]["reason"] == REASON_NO_DESTINATION


def test_train_line_wins_over_default_line():
    result = filter_trains([{"line": "3호선(급행)", "depart": "23:45", "destination": "구파발"}],
                           L3_TO_DAEHWA, line="3호선")
    assert result.excluded[0]["line"] == "3호선(급행)"


@pytest.mark.parametrize("trains", [[], None])
def test_empty_input_is_safe(trains):
    assert filter_trains(trains, L3_TO_DAEHWA) == ([], [])


def test_input_is_not_modified():
    trains = [{"depart": "23:45", "destination": "구파발"}]
    filter_trains(trains, L3_TO_DAEHWA, line="3호선")
    assert trains == [{"depart": "23:45", "destination": "구파발"}]


@pytest.mark.parametrize("stops", [[], ["대화"], None])
def test_invalid_stops_raise(stops):
    with pytest.raises(ValueError):
        filter_trains([{"depart": "23:36", "destination": "대화"}], stops)


def test_invalid_train_item_raises():
    with pytest.raises(ValueError):
        filter_trains(["23:36"], L3_TO_DAEHWA)
