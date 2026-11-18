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


# ---------------------------------------------------------------- 갈림역(지선)에서 다른 갈래로 빠지는 열차

# 1호선 수원 → 평택 (병점에서 서동탄 지선이 갈라짐)
L1_SUWON_TO_PYEONGTAEK = ["수원", "세류", "병점", "세마", "오산대", "오산", "진위", "송탄", "서정리", "평택지제", "평택"]


def test_branch_train_leaving_at_junction_is_excluded():
    # 서동탄행은 stops 밖이지만 병점에서 서동탄 쪽으로 빠지므로 평택에 못 간다
    trains = [{"depart": "23:59", "destination": "서동탄"}, {"depart": "23:40", "destination": "천안"}]
    result = filter_trains(trains, L1_SUWON_TO_PYEONGTAEK, line="1호선")
    assert [t["destination"] for t in result.kept] == ["천안"]
    assert result.excluded[0]["destination"] == "서동탄"
    assert result.excluded[0]["reason"] == REASON_NOT_REACHING


def test_branch_train_is_kept_when_getting_off_at_junction():
    # 병점에서 내리면 서동탄행도 병점까지는 간다
    stops = ["수원", "세류", "병점"]
    assert filter_trains([{"depart": "23:59", "destination": "서동탄"}], stops).excluded == []


def test_branch_train_is_kept_on_its_own_branch():
    # 병점 → 서동탄 구간에서는 서동탄행이 맞는 열차, 천안행은 세마 쪽으로 빠진다
    stops = ["수원", "세류", "병점", "서동탄"]
    result = filter_trains([{"depart": "23:59", "destination": "서동탄"},
                            {"depart": "23:40", "destination": "천안"}], stops)
    assert [t["destination"] for t in result.kept] == ["서동탄"]
    assert [t["destination"] for t in result.excluded] == ["천안"]


def test_boarding_at_junction_still_checks_branch():
    # 병점에서 타서 평택으로 갈 때도 서동탄행은 못 탄다
    stops = ["병점", "세마", "오산대", "오산"]
    assert filter_trains([{"depart": "23:59", "destination": "서동탄"}], stops).kept == []


def test_gyeongin_and_gyeongbu_split_at_guro():
    # 1호선 구로에서 인천행은 구일 쪽, 천안행은 가산디지털단지 쪽
    to_bupyeong = ["신도림", "구로", "구일", "개봉", "오류동", "온수", "역곡", "소사", "부천", "중동", "송내", "부개", "부평"]
    result = filter_trains([{"depart": "23:30", "destination": "인천"},
                            {"depart": "23:35", "destination": "천안"}], to_bupyeong)
    assert [t["destination"] for t in result.kept] == ["인천"]
    assert [t["destination"] for t in result.excluded] == ["천안"]


def test_line5_splits_at_gangdong():
    to_macheon = ["천호", "강동", "둔촌동", "올림픽공원", "방이", "오금", "개롱", "거여", "마천"]
    result = filter_trains([{"depart": "23:30", "destination": "하남검단산"},
                            {"depart": "23:35", "destination": "마천"}], to_macheon)
    assert [t["destination"] for t in result.kept] == ["마천"]


def test_one_sided_junction_and_station_suffix():
    # 경의중앙선 가좌에서 용산 방면으로 갈 때 서울역행은 신촌 쪽으로 빠진다
    stops = ["디지털미디어시티", "가좌", "홍대입구", "서강대"]
    assert filter_trains([{"depart": "23:30", "destination": "서울역"}], stops).kept == []


def test_unknown_destination_is_still_treated_as_beyond_target():
    # 표에 없는 종착역은 예전 규칙대로 하차역 너머로 본다
    trains = [{"depart": "23:30", "destination": "신창"}]
    assert filter_trains(trains, L1_SUWON_TO_PYEONGTAEK).kept == trains
