# 플랜 B (막차를 놓쳤을 때 택시비 비교) — main.py가 부르고, data·logic 계층을 이어 붙인다
#
# 막차를 타고 정상 경로로 갈 수 없을 때만 쓴다 (막차가 떠났거나, 도착역까지 이어지는 열차 조합이 없을 때).
#   A안: 지금 바로 택시 — 브라우저 위치(허용했을 때) 또는 출발역 → 도착역, 지금 시각 기준 할증
#   B안: 남은 열차로 갈 수 있는 데까지(logic/plan_b.follow_route) → 내린 역에서 도착역까지 택시, 내린 시각 기준 할증
# 택시 거리는 카카오모빌리티 자동차 길찾기(도로 거리), 요금표는 타는 곳의 지역(카카오 좌표→행정구역)으로 정한다.
# 카카오가 안 되면 거리는 직선 × 1.3, 지역은 모름(서울 요금)으로 계산하고 source="estimate"로 표시한다.

from concurrent.futures import ThreadPoolExecutor

from data import kakao_client, station_repo
from logic.geo import distance_m
from logic.plan_b import follow_route
from logic.taxi_fare import ROAD_FACTOR, estimate_fare, leaves_area, region_of
from logic.time_utils import to_hhmm

LOCATION_LABEL = "현재 위치"


def build_plan_b(legs: list[dict], walks: list[int], transfer_buffer_minutes: int, now: int, walk_minutes: int,
                 departure: str, arrival: str, location: tuple[float, float] | None = None) -> dict:
    """A안·B안을 계산해 화면에 넘길 형식으로.

    legs·walks: route_service.load_route_legs 결과 (전체 시간표 포함)
    now: 지금 시각(운행일 기준 분). 첫 열차는 now + walk_minutes 이후 출발하는 것부터 탈 수 있다
    location: 브라우저 위치 (위도, 경도). 없으면 출발역에서 택시를 탄다고 본다
    """
    follow = follow_route(legs, now + walk_minutes, walks, transfer_buffer_minutes)
    arrival_at = station_repo.station_coords(arrival, legs[-1]["line"])

    a_from_label = LOCATION_LABEL if location else departure
    a_origin = location or station_repo.station_coords(departure, legs[0]["line"])

    need_b = bool(follow["rides"]) and not follow["reachesArrival"]
    b_from = follow["dropStation"]
    b_origin = station_repo.station_coords(b_from, follow["rides"][-1]["line"]) if need_b else None

    with ThreadPoolExecutor(max_workers=2) as pool:
        a_job = pool.submit(taxi_quote, a_origin, arrival_at, now, a_from_label, arrival)
        b_job = pool.submit(taxi_quote, b_origin, arrival_at, follow["dropMinutes"], b_from, arrival) if need_b else None
        option_a = {"kind": "TAXI_NOW", "origin": "location" if location else "station", "taxi": a_job.result()}
        b_taxi = b_job.result() if b_job else None

    option_b = None
    if follow["rides"]:
        option_b = {
            "kind": "TRAIN_THEN_TAXI",
            "rides": follow["rides"],
            "dropStation": follow["dropStation"],
            "dropTime": follow["dropTime"],
            "reachesArrival": follow["reachesArrival"],
            "taxi": b_taxi,
        }

    cheaper, saving = _compare(option_a, option_b)
    return {"now": to_hhmm(now), "arrival": arrival, "optionA": option_a, "optionB": option_b,
            "cheaper": cheaper, "saving": saving}


def taxi_quote(origin: tuple[float, float] | None, destination: tuple[float, float] | None, depart: int,
               from_label: str, to_label: str) -> dict | None:
    """origin → destination 택시 예상 요금. 좌표가 없으면 None.
    카카오 호출 3번(타는 곳 지역, 내리는 곳 지역, 길찾기)을 동시에 한다."""
    if not origin or not destination:
        return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        from_job = pool.submit(kakao_client.region_of, *origin)
        to_job = pool.submit(kakao_client.region_of, *destination)
        route_job = pool.submit(kakao_client.directions, origin, destination)
        from_area, to_area, route = from_job.result(), to_job.result(), route_job.result()

    if route["ok"] and route["distanceM"] > 0:
        dist, duration, source = route["distanceM"], route["durationSec"] / 60, "kakao"
    else:
        dist = distance_m(*origin, *destination) * ROAD_FACTOR
        duration, source = None, "estimate"

    from_sido = from_area.get("sido") if from_area["ok"] else None
    from_sigungu = from_area.get("sigungu") if from_area["ok"] else None
    to_sido = to_area.get("sido") if to_area["ok"] else None
    to_sigungu = to_area.get("sigungu") if to_area["ok"] else None
    region = region_of(from_sido)
    fare = estimate_fare(dist, depart, region, leaves_area(region, from_sido, from_sigungu, to_sido, to_sigungu))

    return {
        "from": from_label,
        "to": to_label,
        "departTime": to_hhmm(depart),
        "distanceKm": round(dist / 1000, 1),
        "durationMinutes": round(duration) if duration is not None else None,
        "fare": fare.fare,
        "baseFare": fare.base_fare,
        "nightRate": fare.night_rate,
        "outsideRate": fare.outside_rate,
        "surchargeRate": fare.surcharge_rate,
        "region": region,
        "fromArea": " ".join(x for x in (from_sido, from_sigungu) if x) or None,
        "toArea": " ".join(x for x in (to_sido, to_sigungu) if x) or None,
        "source": source,
    }


def _compare(option_a: dict, option_b: dict | None) -> tuple[str | None, int]:
    """더 싼 쪽과 아끼는 금액. B안이 도착역까지 열차로 가면 택시비 0원."""
    a = (option_a.get("taxi") or {}).get("fare")
    if option_b is None or a is None:
        return ("A" if a is not None else None), 0
    b = 0 if option_b["reachesArrival"] else (option_b.get("taxi") or {}).get("fare")
    if b is None:
        return "A", 0
    return ("B", a - b) if b < a else ("A", 0)
