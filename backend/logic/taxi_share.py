# 택시 같이 타기 — 로직 계층: 카카오·화면을 모름
#
# 술자리 장소에서 도착역들이 비슷한 방향이고, 내리는 곳끼리 역 1~2개 차이(MAX_GAP_M 안)일 때만 택시 한 대로 묶는다.
# 가까운 사람부터 내린다.
# 요금은 미터기가 이어서 올라가는 것처럼 계산한다:
#   meter[k] = 장소에서 k번째로 내리는 곳까지 누적 거리의 요금
#   구간 k 요금(meter[k] - meter[k-1])은 그 구간에 타고 있던 사람끼리 똑같이 나눈다
#   → 먼저 내리는 사람은 앞 구간만, 마지막 사람은 혼자 남은 구간까지 낸다

import math

MAX_ANGLE_DEG = 40    # 한 대로 묶을 수 있는 방향 차이 (장소에서 본 각도)
MAX_RIDERS = 4        # 중형택시 승객 수
MAX_GAP_M = 3000      # 앞사람 내린 곳 → 다음 사람 내릴 곳 직선거리 한도 (서울 지하철 역 1~2개 정도)
ROUND_UNIT = 100      # 나눈 금액은 100원 단위


def bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """1 → 2 방향 (북쪽 0°, 동쪽 90°, 0~360)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lng2 - lng1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def angle_gap(a: float, b: float) -> float:
    """두 방향 사이 각도 (0~180)."""
    d = abs(a - b) % 360
    return 360 - d if d > 180 else d


def group_nearby(people: list[dict], distance, max_gap: float = MAX_GAP_M, max_angle: float = MAX_ANGLE_DEG) -> list[list]:
    """people: [{"id", "point", "bearing"}] → 같이 탈 수 있는 사람끼리 id 묶음 (두 명 이상만).
    두 사람의 내릴 곳이 max_gap 안이고 장소에서 본 방향이 max_angle 안이면 이어 주고, 이어진 사람끼리 한 묶음."""
    parent = {p["id"]: p["id"] for p in people}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a_i, a in enumerate(people):
        for b in people[a_i + 1:]:
            if distance(a["point"], b["point"]) <= max_gap and angle_gap(a["bearing"], b["bearing"]) <= max_angle:
                parent[root(a["id"])] = root(b["id"])
    groups = {}
    for p in people:
        groups.setdefault(root(p["id"]), []).append(p["id"])
    return [g for g in groups.values() if len(g) >= 2]


def chunk(order: list, size: int = MAX_RIDERS) -> list[list]:
    """내리는 순서대로 size명씩 (택시 한 대 정원). 마지막에 한 명만 남으면 앞 차에서 한 명 넘겨 둘이 되게."""
    chunks = [order[i:i + size] for i in range(0, len(order), size)]
    if len(chunks) > 1 and len(chunks[-1]) == 1:
        chunks[-1].insert(0, chunks[-2].pop())
    return chunks


def drop_order(origin: tuple[float, float], stops: dict, distance) -> list:
    """stops: {id: (위도, 경도)} → 내리는 순서 (지금 있는 곳에서 가장 가까운 곳부터 차례로).
    distance(a, b): 두 좌표 사이 거리 함수."""
    left, here, order = dict(stops), origin, []
    while left:
        nxt = min(left, key=lambda k: distance(here, left[k]))
        order.append(nxt)
        here = left.pop(nxt)
    return order


def split_by_gap(order: list, points: dict, distance, max_gap: float = MAX_GAP_M) -> list[list]:
    """내리는 순서(order)를 앞사람 내린 곳과 max_gap보다 멀어지는 곳에서 끊는다. 두 명 이상인 묶음만 돌려준다."""
    chains, current = [], []
    for i in order:
        if current and distance(points[current[-1]], points[i]) > max_gap:
            chains.append(current)
            current = []
        current.append(i)
    chains.append(current)
    return [c for c in chains if len(c) >= 2]


def split_by_segment(meter: list[int]) -> list[int]:
    """meter: 내리는 순서대로 누적 요금 → 사람마다 낼 돈 (같은 순서).
    구간 요금을 그 구간에 탄 사람 수로 나누고 100원 단위로 맞춘다. 합계는 마지막 요금과 같다."""
    n = len(meter)
    shares, owed, prev = [], 0.0, 0
    for k, total in enumerate(meter):
        owed += (total - prev) / (n - k)   # 구간 k에는 n - k명이 타고 있음
        prev = total
        shares.append(owed)
    rounded = [int(round(s / ROUND_UNIT) * ROUND_UNIT) for s in shares]
    if rounded:
        rounded[-1] += meter[-1] - sum(rounded)   # 반올림 차이는 마지막 사람에게
    return rounded
