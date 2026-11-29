# 택시 같이 타기: 방향 묶기·내리는 순서·구간별 나누기 + 그룹 API (카카오는 가짜로, 외부 호출 없음)
from datetime import datetime

import pytest

import taxi_share_service
from data import kakao_client, team_repo
from logic.geo import distance_m
from logic.taxi_share import angle_gap, bearing_deg, chunk, drop_order, group_nearby, split_by_gap, split_by_segment
from logic.time_utils import service_day_end

NOW = datetime(2026, 11, 26, 21, 0)
HONGDAE = (37.5572, 126.9245)


# ---------------------------------------------------------------- 로직

def test_bearing_and_gap():
    assert round(bearing_deg(37.0, 127.0, 38.0, 127.0)) == 0      # 북
    assert round(bearing_deg(37.0, 127.0, 37.0, 128.0)) == 90     # 동
    assert angle_gap(350, 10) == 20 and angle_gap(10, 200) == 170


def test_group_nearby_links_close_stops_in_same_direction():
    gap = lambda p, q: abs(p[1] - q[1])
    people = [{"id": "a", "point": (0, 10), "bearing": 100}, {"id": "b", "point": (0, 12), "bearing": 110},
              {"id": "c", "point": (0, 14), "bearing": 115},   # b를 거쳐 a와 이어짐
              {"id": "d", "point": (0, 13), "bearing": 300},   # 가깝지만 방향이 반대
              {"id": "e", "point": (0, 40), "bearing": 105}]   # 방향은 같지만 멂
    assert sorted(map(sorted, group_nearby(people, gap, max_gap=3))) == [["a", "b", "c"]]


def test_chunk_four_per_taxi():
    assert chunk(list("abcdef")) == [list("abcd"), list("ef")]
    assert chunk(list("abcde")) == [list("abc"), list("de")]        # 혼자 남지 않게


def test_drop_order_nearest_first():
    stops = {"far": (0, 10), "near": (0, 1), "mid": (0, 5)}
    assert drop_order((0, 0), stops, lambda a, b: abs(a[1] - b[1])) == ["near", "mid", "far"]


def test_split_by_gap():
    pts = {"a": (0, 1), "b": (0, 2), "c": (0, 9), "d": (0, 10), "e": (0, 30)}
    gap = lambda p, q: abs(p[1] - q[1])
    assert split_by_gap(["a", "b", "c", "d", "e"], pts, gap, max_gap=3) == [["a", "b"], ["c", "d"]]   # 혼자 남은 e는 빠짐


def test_split_by_segment():
    # 누적 요금 6,000 → 12,000 → 21,000원, 세 명이 차례로 내림
    # 1구간 6,000/3 = 2,000 · 2구간 6,000/2 = 3,000 · 3구간 9,000/1
    assert split_by_segment([6000, 12000, 21000]) == [2000, 5000, 14000]
    assert sum(split_by_segment([4800, 7300, 9900])) == 9900          # 반올림해도 합계는 그대로


# ---------------------------------------------------------------- 서비스

@pytest.fixture(autouse=True)
def temp_db(tmp_path):
    team_repo.set_db_path(tmp_path / "rooms.db")
    yield
    team_repo.set_db_path(team_repo.DEFAULT_DB_PATH)


@pytest.fixture
def kakao(monkeypatch):
    # 도로 거리 = 직선 × 1.3, 지역은 모두 서울 (시계외 할증 없음)
    monkeypatch.setattr(kakao_client, "region_of", lambda lat, lng: {"ok": True, "sido": "서울특별시", "sigungu": "마포구"})
    monkeypatch.setattr(kakao_client, "directions", lambda o, d: {
        "ok": True, "distanceM": int(distance_m(*o, *d) * 1.3), "durationSec": 600, "kakaoTaxiFare": None})


def _room(members):
    code = team_repo.create_room("홍대 술집", *HONGDAE, "홍대입구", "WEEKDAY", service_day_end(NOW), NOW)
    ids = {}
    for i, (nick, arrival) in enumerate(members):
        ids[nick] = team_repo.add_member(code, nick, arrival, 5, NOW, is_host=(i == 0))
    return code, ids


def test_only_nearby_stops_share(kakao):
    # 사당·낙성대(역 1개 차이)는 같이, 이태원·강남은 사당에서 3km 넘게 떨어져서 따로, 대화는 방향이 다름
    code, _ = _room([("지현", "대화"), ("서준", "이태원"), ("민석", "사당"), ("유나", "낙성대"), ("도윤", "강남")])
    plan = taxi_share_service.share_plan(code, NOW, 24 * 60 + 30)   # 00:30
    assert [sorted(g["stops"]) for g in plan["groups"]] == [["낙성대", "사당"]]
    g = plan["groups"][0]
    for r in g["riders"]:
        assert 0 < r["share"] < r["solo"] and r["saving"] == r["solo"] - r["share"]
    assert sum(r["share"] for r in g["riders"]) == g["total"]


def test_far_apart_same_direction_do_not_share(kakao):
    code, _ = _room([("서준", "이태원"), ("민석", "사당"), ("도윤", "강남")])
    assert taxi_share_service.share_plan(code, NOW, 24 * 60 + 30)["groups"] == []


def test_people_who_left_are_not_included(kakao):
    code, ids = _room([("서준", "이태원"), ("민석", "사당")])
    team_repo.update_member(code, ids["민석"]["memberId"], ids["민석"]["token"], {"departed": True}, NOW)
    assert taxi_share_service.share_plan(code, NOW, 24 * 60)["groups"] == []
