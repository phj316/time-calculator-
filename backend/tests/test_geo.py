# 위치 계산: 거리·걷는 시간 추정
import pytest

from logic.geo import distance_m, walk_minutes


def test_distance_known_pair():
    # 홍대입구(2호선) ↔ 합정(2호선): 직선 약 1.2km
    d = distance_m(37.556748, 126.923643, 37.549463, 126.913739)
    assert 1100 < d < 1250


def test_distance_same_point_is_zero():
    assert distance_m(37.5, 127.0, 37.5, 127.0) == 0


def test_distance_is_symmetric():
    a, b = (37.556, 126.923), (37.498, 127.027)
    assert distance_m(*a, *b) == pytest.approx(distance_m(*b, *a))


def test_walk_minutes():
    assert walk_minutes(0) == 3          # 역 바로 앞이어도 승강장까지 3분
    assert walk_minutes(100) == 3
    assert walk_minutes(700) == 13       # 700 × 1.3 ÷ 70 = 13
    assert walk_minutes(701) == 14       # 올림


def test_walk_minutes_negative_raises():
    with pytest.raises(ValueError):
        walk_minutes(-1)
