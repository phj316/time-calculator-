# 택시 요금 추정 (logic/taxi_fare.py)
import pytest

from logic.taxi_fare import (
    GYEONGGI, SEOUL, base_fare, city_of, estimate_fare, leaves_area, night_rate, region_of,
)


@pytest.mark.parametrize("distance, fare", [
    (0, 4800),
    (1600, 4800),          # 기본 거리까지는 기본요금
    (1601, 4900),          # 1m만 넘어도 한 단위
    (1600 + 131, 4900),
    (1600 + 132, 5000),
    (19131, 18200),        # 카카오 길찾기 19.1km (카카오 추정 18,600원 = 시간 요금 포함)
])
def test_base_fare(distance, fare):
    assert base_fare(distance) == fare


def test_negative_distance_rejected():
    with pytest.raises(ValueError):
        base_fare(-1)


@pytest.mark.parametrize("region, time, rate", [
    (SEOUL, "21:59", 0.0),
    (SEOUL, "22:00", 0.2),
    (SEOUL, "22:59", 0.2),
    (SEOUL, "23:00", 0.4),
    (SEOUL, "01:59", 0.4),
    (SEOUL, "02:00", 0.2),
    (SEOUL, "03:59", 0.2),
    (SEOUL, "04:00", 0.0),
    (GYEONGGI, "22:30", 0.0),   # 경기는 23시부터
    (GYEONGGI, "23:00", 0.3),
    (GYEONGGI, "03:59", 0.3),
    (GYEONGGI, "04:00", 0.0),
])
def test_night_rate(region, time, rate):
    assert night_rate(region, time) == rate


def test_night_rate_accepts_service_day_minutes():
    assert night_rate(SEOUL, 1470) == 0.4  # 00:30 (운행일 기준 1470분)


def test_seoul_night_base_matches_official_table():
    # 서울 심야 기본요금: 22~23시 5,800원, 23~02시 6,700원 (공식 표와 같은 값)
    assert estimate_fare(1000, "22:30", SEOUL).fare == 5800
    assert estimate_fare(1000, "23:30", SEOUL).fare == 6700


def test_daytime_no_surcharge():
    f = estimate_fare(5000, "15:00", SEOUL)
    assert f.fare == f.base_fare == base_fare(5000)
    assert f.surcharge_rate == 0


def test_gyeonggi_night():
    f = estimate_fare(10000, "00:10", GYEONGGI)
    assert f.night_rate == 0.3
    assert f.fare == round(base_fare(10000) * 1.3 / 100) * 100


def test_outside_surcharge_adds_to_night():
    f = estimate_fare(10000, "23:30", SEOUL, leaves_area=True)
    assert (f.night_rate, f.outside_rate, f.surcharge_rate) == (0.4, 0.2, 0.6)
    assert f.fare == round(base_fare(10000) * 1.6 / 100) * 100


def test_unknown_region_rejected():
    with pytest.raises(ValueError):
        estimate_fare(1000, "12:00", "BUSAN")


@pytest.mark.parametrize("sido, region", [
    ("서울특별시", SEOUL), ("경기도", GYEONGGI), ("인천광역시", GYEONGGI), (None, SEOUL),
])
def test_region_of(sido, region):
    assert region_of(sido) == region


def test_leaves_area():
    # 서울 택시: 시·도 경계
    assert leaves_area(SEOUL, "서울특별시", "마포구", "경기도", "고양시 일산서구") is True
    assert leaves_area(SEOUL, "서울특별시", "마포구", "서울특별시", "강남구") is False
    # 경기 택시: 시·군 경계 (같은 시의 다른 구는 같은 구역)
    assert leaves_area(GYEONGGI, "경기도", "고양시 덕양구", "경기도", "고양시 일산서구") is False
    assert leaves_area(GYEONGGI, "경기도", "고양시 덕양구", "경기도", "파주시") is True
    assert leaves_area(GYEONGGI, "경기도", "고양시 덕양구", "서울특별시", "은평구") is True
    # 지역을 모르면 할증 없음
    assert leaves_area(SEOUL, None, None, "경기도", "파주시") is False


def test_city_of():
    assert city_of("고양시 덕양구") == "고양시"
    assert city_of("파주시") == "파주시"
