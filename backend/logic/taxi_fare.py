# 택시 요금 추정 — 로직 계층: UI·카카오 응답 형식을 모름
#
# 도로 거리(m)와 택시를 타는 시각, 타는 곳·내리는 곳의 지역으로 중형택시 예상 요금을 구한다.
# 거리는 카카오모빌리티 길찾기 결과(실제 도로 거리)를 넣는다. 길찾기가 실패하면 직선거리 × 1.3을 넣는다.
#
# 요금표 (중형택시, 2026-11-15 확인)
#   서울 (2023-02-01~): 기본 4,800원(1.6km), 131m당 100원
#        심야 할증 22~23시·02~04시 20%, 23~02시 40%
#        시계외 할증: 서울 밖으로 나가면 20%
#        출처: 서울시 교통 누리집 택시요금 (news.seoul.go.kr/traffic/archives/1659)
#   경기 (2023-07-01~, 표준형 15개 시군): 기본 4,800원(1.6km), 131m당 100원
#        심야 할증 23~04시 30%
#        사업구역(시·군) 밖으로 나가면 20% (복합할증, 실제로는 시·군마다 다름)
#   인천: 1차에서는 경기와 같은 방식으로 계산 (팀 결정)
#
# 단순화한 것 (화면에 '예상'으로 표시):
#   - 시간 요금(30초당 100원, 저속 주행 때만)은 넣지 않는다. 심야에는 도로가 비어 영향이 작다
#   - 시계외 할증은 경계 밖 구간만이 아니라 전체 요금에 붙인다 (조금 비싸게 나올 수 있음)
#   - 심야 할증과 시계외 할증이 겹치면 더한다 (서울 23시 + 시계외 → 60%)
#   - 할증은 타는 시각 하나로 정한다 (가는 도중 시간대가 바뀌어도 그대로)

import math
from typing import NamedTuple

from logic.time_utils import MINUTES_PER_DAY, to_minutes

SEOUL = "SEOUL"
GYEONGGI = "GYEONGGI"  # 인천 포함

BASE_FARE = 4800
BASE_DISTANCE_M = 1600
UNIT_DISTANCE_M = 131
UNIT_FARE = 100
OUTSIDE_SURCHARGE = 0.2   # 시계외(사업구역 밖) 할증
ROAD_FACTOR = 1.3         # 길찾기가 안 될 때: 도로 거리 ≈ 직선거리 × 1.3

# (시작 시, 끝 시, 할증률) — 시각은 0~23시, 끝 시는 포함하지 않음
NIGHT_SURCHARGE = {
    SEOUL: [(22, 23, 0.2), (23, 24, 0.4), (0, 2, 0.4), (2, 4, 0.2)],
    GYEONGGI: [(23, 24, 0.3), (0, 4, 0.3)],
}


class TaxiFare(NamedTuple):
    fare: int              # 예상 요금(원), 100원 단위
    base_fare: int         # 할증 전 요금
    night_rate: float      # 심야 할증률 (0.2 = 20%)
    outside_rate: float    # 시계외 할증률
    surcharge_rate: float  # 합친 할증률


def region_of(sido: str | None) -> str:
    """카카오 행정구역의 시·도 이름 → 요금표. '서울특별시' → SEOUL, 그 외(경기도·인천광역시 등) → GYEONGGI.
    지역을 모르면(None) 서울 요금으로 본다."""
    if not sido or sido.startswith("서울"):
        return SEOUL
    return GYEONGGI


def night_rate(region: str, depart: str | int) -> float:
    """택시를 타는 시각("HH:MM" 또는 운행일 기준 분)의 심야 할증률. 서울 23:30 → 0.4, 경기 22:30 → 0"""
    minutes = to_minutes(depart) if isinstance(depart, str) else depart
    hour = (minutes % MINUTES_PER_DAY) // 60
    for start, end, rate in NIGHT_SURCHARGE[region]:
        if start <= hour < end:
            return rate
    return 0.0


def base_fare(distance_m: float) -> int:
    """할증 전 요금: 기본 1.6km 4,800원, 넘으면 131m마다 100원 (모자란 m도 한 단위로)."""
    if distance_m < 0:
        raise ValueError(f"거리는 0 이상이어야 함: {distance_m}")
    extra = max(0.0, distance_m - BASE_DISTANCE_M)
    return BASE_FARE + math.ceil(extra / UNIT_DISTANCE_M) * UNIT_FARE


def estimate_fare(distance_m: float, depart: str | int, region: str, leaves_area: bool = False) -> TaxiFare:
    """예상 택시 요금.

    distance_m: 도로 거리(m)
    depart: 택시 타는 시각 ("HH:MM" 또는 운행일 기준 분)
    region: 타는 곳의 요금표 (SEOUL | GYEONGGI)
    leaves_area: 사업구역 밖으로 나가는지 (서울 택시 → 서울 밖, 경기 택시 → 다른 시·군)
    """
    if region not in NIGHT_SURCHARGE:
        raise ValueError(f"알 수 없는 지역: {region}")
    base = base_fare(distance_m)
    night = night_rate(region, depart)
    outside = OUTSIDE_SURCHARGE if leaves_area else 0.0
    rate = round(night + outside, 2)
    fare = int(round(base * (1 + rate) / 100) * 100)  # 미터기처럼 100원 단위
    return TaxiFare(fare=fare, base_fare=base, night_rate=night, outside_rate=outside, surcharge_rate=rate)


def leaves_area(region: str, from_sido: str | None, from_sigungu: str | None,
                to_sido: str | None, to_sigungu: str | None) -> bool:
    """사업구역 밖으로 나가는지. 서울 택시는 시·도, 경기(인천) 택시는 시·군 단위로 본다.
    한쪽이라도 지역을 모르면 할증 없음으로 본다."""
    if region == SEOUL:
        return bool(from_sido and to_sido) and from_sido != to_sido
    if not (from_sido and to_sido):
        return False
    if from_sido != to_sido:
        return True
    return bool(from_sigungu and to_sigungu) and city_of(from_sigungu) != city_of(to_sigungu)


def city_of(sigungu: str) -> str:
    """'고양시 덕양구' → '고양시' (같은 시 안의 구끼리는 같은 사업구역)"""
    return sigungu.split()[0] if sigungu else sigungu
