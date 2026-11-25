# 플랜 B: 지금부터 갈 수 있는 데까지 따라가기 (logic/plan_b.py)
import pytest

from logic.plan_b import follow_route
from logic.time_utils import to_minutes

# 홍대입구 → 대곡(경의중앙선) → 대화(3호선). 역 5개 간격이라 경의중앙선은 역마다 4분, 3호선은 역마다 3분
GYEONGUI = ["홍대입구", "가좌", "수색", "능곡", "행신", "대곡"]
LINE3 = ["대곡", "백석", "마두", "정발산", "주엽", "대화"]


def _legs(trains1, trains2):
    return [
        {"line": "경의중앙선", "from": "홍대입구", "to": "대곡", "rideMinutes": 20,
         "stations": GYEONGUI, "trains": trains1},
        {"line": "3호선", "from": "대곡", "to": "대화", "rideMinutes": 15,
         "stations": LINE3, "trains": trains2},
    ]


def _follow(trains1, trains2, now="23:30"):
    return follow_route(_legs(trains1, trains2), to_minutes(now), [3], 2)


def test_reaches_arrival():
    res = _follow([{"depart": "23:40", "destination": "문산"}],     # 대곡 너머까지
                  [{"depart": "00:05", "destination": "대화"}])
    assert res["reachesArrival"] is True
    assert res["dropStation"] == "대화"
    assert [(r["from"], r["to"], r["depart"], r["arrive"]) for r in res["rides"]] == [
        ("홍대입구", "대곡", "23:40", "00:00"), ("대곡", "대화", "00:05", "00:20")]
    assert res["dropTime"] == "00:20"


def test_stops_at_mid_terminus():
    # 남은 경의중앙선이 능곡행뿐 → 능곡(위치 3)에서 내림, 20분 × 3/5 = 12분
    res = _follow([{"depart": "23:50", "destination": "능곡"}], [])
    assert res["reachesArrival"] is False
    assert res["dropStation"] == "능곡"
    assert res["rides"] == [{"line": "경의중앙선", "from": "홍대입구", "to": "능곡", "depart": "23:50",
                             "arrive": "00:02", "rideMinutes": 12, "destination": "능곡"}]
    assert res["dropTime"] == "00:02"


def test_picks_farthest_train_not_first():
    res = _follow([{"depart": "23:35", "destination": "수색"},
                   {"depart": "23:45", "destination": "능곡"},
                   {"depart": "23:55", "destination": "가좌"}], [])
    assert res["dropStation"] == "능곡"
    assert res["rides"][0]["depart"] == "23:45"


def test_same_reach_takes_earlier_train():
    res = _follow([{"depart": "23:55", "destination": "능곡"},
                   {"depart": "23:45", "destination": "능곡"}], [])
    assert res["rides"][0]["depart"] == "23:45"


def test_no_train_left():
    res = _follow([{"depart": "23:00", "destination": "문산"}], [])   # 이미 떠남
    assert res["rides"] == []
    assert res["dropStation"] == "홍대입구"
    assert res["dropTime"] == "23:30"
    assert res["reachesArrival"] is False


def test_cut_at_transfer_station():
    # 대곡까지는 가지만 3호선이 끊김 (환승 준비 00:00 + 3 + 2 = 00:05 이후 열차 없음)
    res = _follow([{"depart": "23:40", "destination": "일산"}],
                  [{"depart": "00:03", "destination": "대화"}])
    assert res["dropStation"] == "대곡"
    assert res["dropTime"] == "00:00"
    assert len(res["rides"]) == 1
    assert res["reachesArrival"] is False


def test_mid_terminus_on_second_leg():
    res = _follow([{"depart": "23:40", "destination": "문산"}],
                  [{"depart": "00:10", "destination": "주엽"}])
    assert res["dropStation"] == "주엽"
    assert res["rides"][1]["arrive"] == "00:22"   # 15분 × 4/5 = 12분


def test_skips_cancelled_and_terminating_at_boarding_station():
    res = _follow([{"depart": "23:35", "destination": "능곡", "cancelled": True},
                   {"depart": "23:36", "destination": "홍대입구"},
                   {"depart": "23:50", "destination": "수색"}], [])
    assert res["dropStation"] == "수색"


def test_unknown_destination_treated_as_reaching_end():
    res = _follow([{"depart": "23:40", "destination": "행선지 정보 없음"}], [])
    assert res["dropStation"] == "대곡"


def test_transfer_count_mismatch_rejected():
    with pytest.raises(ValueError):
        follow_route(_legs([], []), 0, [1, 2])


def test_empty_legs_rejected():
    with pytest.raises(ValueError):
        follow_route([], 0)


def test_branch_train_drops_at_junction():
    # 1호선 수원 → 평택: 남은 열차가 서동탄행뿐이면 병점(갈림역, 위치 2)에서 내린다
    stations = ["수원", "세류", "병점", "세마", "오산대", "오산"]
    legs = [{"line": "1호선", "from": "수원", "to": "오산", "rideMinutes": 15,
             "stations": stations, "trains": [{"depart": "23:50", "destination": "서동탄"}]}]
    res = follow_route(legs, to_minutes("23:40"))
    assert res["reachesArrival"] is False
    assert res["dropStation"] == "병점"
