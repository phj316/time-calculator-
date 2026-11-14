# 위치 계산 — 로직 계층: UI·외부 API 형식을 모름
#
# 두 좌표 사이 직선거리와, 그 거리를 걷는 데 걸리는 시간(추정)을 구한다.
#   걷는 시간 = 직선거리 × 1.3(실제 길은 굽어 있음) ÷ 분당 70m, 올림, 최소 3분(역 입구 → 승강장)

import math

EARTH_RADIUS_M = 6_371_000
ROUTE_FACTOR = 1.3     # 실제 걷는 길은 직선보다 30%쯤 길다
WALK_M_PER_MIN = 70    # 술자리 끝나고 걷는 속도 (보통 걸음 80m보다 조금 느리게)
MIN_WALK_MINUTES = 3   # 역 바로 앞이어도 입구에서 승강장까지 내려가는 시간


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """두 좌표(위도, 경도) 사이 직선거리(m). 하버사인 공식."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def walk_minutes(distance: float) -> int:
    """직선거리(m) → 걷는 시간(분) 추정. 역 바로 앞이어도 승강장까지 가야 하므로 최소 3분."""
    if distance < 0:
        raise ValueError(f"거리는 0 이상이어야 함: {distance}")
    return max(MIN_WALK_MINUTES, math.ceil(distance * ROUTE_FACTOR / WALK_M_PER_MIN))
