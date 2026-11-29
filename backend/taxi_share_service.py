# 택시 같이 타기 (그룹 홈 맨 아래) — main.py가 부르고, data·logic 계층을 이어 붙인다
#
# 그룹에 남아 있는 사람(먼저 감·출발·도착을 안 누른 사람) 전원을 대상으로,
# 술자리 장소에서 도착역 방향이 비슷하고 내리는 곳끼리 역 1~2개 차이인 사람끼리 택시 한 대로 묶어 따로 탈 때와 비교한다.
#   묶기·내리는 순서·나누기: logic/taxi_share.py
#   거리: 카카오모빌리티 길찾기 (안 되면 직선 × 1.3), 요금표·할증: logic/taxi_fare.py (타는 곳 지역·지금 시각 기준)
# 같이 타서 '모두' 돈을 아낄 때만 보여 준다. 손해 보는 사람이 있으면 그 사람을 빼고 다시 계산한다.

from concurrent.futures import ThreadPoolExecutor

import plan_b_service
from data import kakao_client, station_repo, team_repo
from logic.geo import distance_m
from logic.taxi_fare import ROAD_FACTOR, estimate_fare, leaves_area, region_of
from logic.taxi_share import bearing_deg, chunk, drop_order, group_nearby, split_by_gap, split_by_segment
from logic.time_utils import to_hhmm

PLACE_LABEL = "술자리"


def share_plan(code: str, now, now_minutes: int) -> dict:
    """반환: {"now", "groups": [{"stops", "distanceKm", "total", "nightRate", "outsideRate",
                                 "riders": [{"id", "nickname", "avatar", "arrival", "share", "solo", "saving"}]}]}"""
    room = team_repo.get_room(code, now)
    origin = (room["lat"], room["lng"])
    people = {}
    for m in room["members"]:
        if m["left"] or m["departed"] or m["arrived"]:
            continue
        point = station_repo.station_coords(m["arrival"])
        if point:
            people[m["id"]] = {**m, "point": point, "bearing": bearing_deg(*origin, *point)}

    # 내릴 곳이 가깝고 방향이 비슷한 사람끼리 → 내리는 순서로 늘어놓고 → 간격이 벌어지면 끊고 → 4명씩
    dist = lambda a, b: distance_m(*a, *b)
    candidates = []
    for ids in group_nearby(list(people.values()), dist):
        points = {i: people[i]["point"] for i in ids}
        for chain in split_by_gap(drop_order(origin, points, dist), points, dist):
            candidates += chunk(chain)
    # 따로 탈 때 요금 (묶음에 든 사람만)
    solo_ids = [i for ids in candidates for i in ids]
    with ThreadPoolExecutor(max_workers=4) as pool:
        solos = dict(zip(solo_ids, pool.map(
            lambda i: plan_b_service.taxi_quote(origin, people[i]["point"], now_minutes, PLACE_LABEL, people[i]["arrival"]),
            solo_ids)))
        origin_area = pool.submit(kakao_client.region_of, *origin).result()

    groups = []
    for ids in candidates:
        groups += _best_rides(ids, people, solos, origin, origin_area, now_minutes)
    groups.sort(key=lambda g: -sum(r["saving"] for r in g["riders"]))
    return {"now": to_hhmm(now_minutes), "groups": groups}


def _best_rides(ids, people, solos, origin, origin_area, now_minutes) -> list[dict]:
    """같이 타서 모두 아끼는 묶음들. 손해 보는 사람이 있으면 가장 손해가 큰 사람을 빼고,
    남은 사람을 내리는 순서로 다시 늘어놓아 간격이 벌어지는 곳에서 끊은 뒤 각각 다시 계산한다."""
    ids = [i for i in ids if solos.get(i)]
    if len(ids) < 2:
        return []
    ride = _shared_ride(ids, people, solos, origin, origin_area, now_minutes)
    losers = [r for r in ride["riders"] if r["saving"] <= 0]
    if not losers:
        return [ride]
    rest = [i for i in ids if i != min(losers, key=lambda r: r["saving"])["id"]]
    dist = lambda a, b: distance_m(*a, *b)
    order = drop_order(origin, {i: people[i]["point"] for i in rest}, dist)
    rides = []
    for chain in split_by_gap(order, {i: people[i]["point"] for i in rest}, dist):
        rides += _best_rides(chain, people, solos, origin, origin_area, now_minutes)
    return rides


def _shared_ride(ids, people, solos, origin, origin_area, now_minutes) -> dict:
    order = drop_order(origin, {i: people[i]["point"] for i in ids}, lambda a, b: distance_m(*a, *b))
    points = [origin] + [people[i]["point"] for i in order]
    with ThreadPoolExecutor(max_workers=4) as pool:
        legs = list(pool.map(lambda k: kakao_client.directions(points[k], points[k + 1]), range(len(order))))
        areas = list(pool.map(lambda i: kakao_client.region_of(*people[i]["point"]), order))

    from_sido = origin_area.get("sido") if origin_area["ok"] else None
    from_sigungu = origin_area.get("sigungu") if origin_area["ok"] else None
    region = region_of(from_sido)

    meter, cumulative, outside, estimated = [], 0.0, False, False
    last = None
    for k, (leg, area) in enumerate(zip(legs, areas)):
        if leg["ok"] and leg["distanceM"] > 0:
            cumulative += leg["distanceM"]
        else:
            cumulative += distance_m(*points[k], *points[k + 1]) * ROAD_FACTOR
            estimated = True
        to_sido = area.get("sido") if area["ok"] else None
        to_sigungu = area.get("sigungu") if area["ok"] else None
        # 한 번 사업구역 밖으로 나가면 그 뒤 요금에는 시계외 할증이 붙는다
        outside = outside or leaves_area(region, from_sido, from_sigungu, to_sido, to_sigungu)
        last = estimate_fare(cumulative, now_minutes, region, outside)
        meter.append(last.fare)

    shares = split_by_segment(meter)
    riders = []
    for i, share in zip(order, shares):
        solo = solos[i]["fare"]
        m = people[i]
        riders.append({"id": i, "nickname": m["nickname"], "avatar": m["avatar"], "arrival": m["arrival"],
                       "share": share, "solo": solo, "saving": solo - share})
    return {
        "stops": [people[i]["arrival"] for i in order],
        "distanceKm": round(cumulative / 1000, 1),
        "total": meter[-1],
        "nightRate": last.night_rate,
        "outsideRate": last.outside_rate,
        "region": region,
        "source": "estimate" if estimated else "kakao",
        "riders": riders,
    }
