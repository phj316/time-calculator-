# 플랜 B API: /api/calculate의 planB, /api/plan-b — 더미 시간표 + 카카오 가짜 응답 (네트워크 없이)
#
# 더미 경로: 홍대입구 → 대곡(경의중앙선 22분) → 대화(3호선 14분), 대곡 환승 도보 3분 + 여유 2분
#   경의중앙선: 22:28·22:48 문산, 23:08 일산, 23:28 문산, 23:48 능곡
#   3호선: 22:55·23:10·23:36 대화, 23:45 주엽
#   막차 조합: 23:08 → 23:36 (일어날 시각 22:56)
import pytest

import plan_b_service
from data import kakao_client
from main import CalcRequest, PlanBRequest, calculate, plan_b

GYEONGGI_GOYANG = {"ok": True, "sido": "경기도", "sigungu": "고양시 덕양구"}
GYEONGGI_ILSAN = {"ok": True, "sido": "경기도", "sigungu": "고양시 일산서구"}
SEOUL_MAPO = {"ok": True, "sido": "서울특별시", "sigungu": "마포구"}


@pytest.fixture
def kakao(monkeypatch):
    """카카오 가짜: 위도 37.6 아래는 서울 마포, 37.66 위는 일산, 나머지 덕양. 거리는 직선 × 1.4."""
    calls = []

    def region(lat, lng):
        calls.append(("region", lat, lng))
        return SEOUL_MAPO if lat < 37.6 else GYEONGGI_ILSAN if lat > 37.66 else GYEONGGI_GOYANG

    def directions(origin, destination):
        calls.append(("directions", origin, destination))
        from logic.geo import distance_m
        return {"ok": True, "distanceM": int(distance_m(*origin, *destination) * 1.4), "durationSec": 900,
                "kakaoTaxiFare": None}

    monkeypatch.setattr(kakao_client, "region_of", region)
    monkeypatch.setattr(kakao_client, "directions", directions)
    return calls


def _calc(**kw):
    base = dict(departure="홍대입구", arrival="대화", walkMinutes=7, bufferMinutes=5, useDummy=True)
    return calculate(CalcRequest(**{**base, **kw}))


def _plan_b(**kw):
    base = dict(departure="홍대입구", arrival="대화", walkMinutes=7, useDummy=True)
    return plan_b(PlanBRequest(**{**base, **kw}))


def test_no_plan_b_while_last_train_catchable(kakao):
    res = _calc(now="23:00")          # 일어날 시각은 지났지만 23:08 막차는 아직
    assert res["planB"] is None
    assert kakao == []                # 카카오도 부르지 않는다


def test_plan_b_when_last_train_left(kakao):
    # 23:40 → 23:47부터 탈 수 있음 → 23:48 능곡행만 남음 → 능곡에서 택시
    res = _calc(now="23:40")
    assert res["status"] == "MISSED"
    pb = res["planB"]
    b = pb["optionB"]
    assert b["dropStation"] == "능곡" and b["reachesArrival"] is False
    assert b["rides"][0]["depart"] == "23:48" and b["rides"][0]["destination"] == "능곡"
    assert b["dropTime"] == "00:06"   # 22분 × 4/5 ≈ 18분
    assert b["taxi"]["from"] == "능곡" and b["taxi"]["to"] == "대화"
    assert b["taxi"]["departTime"] == "00:06"
    assert b["taxi"]["region"] == "GYEONGGI" and b["taxi"]["nightRate"] == 0.3
    assert b["taxi"]["source"] == "kakao"

    a = pb["optionA"]
    assert a["origin"] == "station" and a["taxi"]["from"] == "홍대입구"
    assert a["taxi"]["region"] == "SEOUL" and a["taxi"]["nightRate"] == 0.4
    assert a["taxi"]["outsideRate"] == 0.2        # 서울 → 고양 시계외
    assert pb["cheaper"] == "B"
    assert pb["saving"] == a["taxi"]["fare"] - b["taxi"]["fare"] > 0


def test_cut_at_transfer_station(kakao):
    # 23:15 → 23:22부터: 가장 멀리 가는 23:28 문산행으로 대곡 23:50, 환승 준비 23:55 → 3호선 없음 → 대곡에서 택시
    b = _calc(now="23:15")["planB"]["optionB"]
    assert b["dropStation"] == "대곡" and b["dropTime"] == "23:50"
    assert len(b["rides"]) == 1


def test_no_train_left_only_option_a(kakao):
    pb = _calc(now="23:50")["planB"]
    assert pb["optionB"] is None
    assert pb["optionA"]["taxi"]["fare"] > 0
    assert pb["cheaper"] == "A"


def test_browser_location_used_for_option_a(kakao):
    pb = _plan_b(now="23:40", lat=37.5563, lng=126.9236)
    assert pb["optionA"]["origin"] == "location"
    assert pb["optionA"]["taxi"]["from"] == "현재 위치"
    assert ("directions", (37.5563, 126.9236), pytest.approx((37.675883, 126.747756))) in [
        (c[0], c[1], c[2]) for c in kakao if c[0] == "directions"]


def test_kakao_failure_falls_back_to_estimate(monkeypatch):
    fail = {"ok": False, "error": "TIMEOUT", "message": "x"}
    monkeypatch.setattr(kakao_client, "region_of", lambda lat, lng: fail)
    monkeypatch.setattr(kakao_client, "directions", lambda o, d: fail)
    taxi = _plan_b(now="23:40")["optionB"]["taxi"]
    assert taxi["source"] == "estimate"
    assert taxi["region"] == "SEOUL"     # 지역을 모르면 서울 요금
    assert taxi["durationMinutes"] is None and taxi["fare"] > 0


def test_compare_reaches_arrival_is_free():
    a = {"taxi": {"fare": 30000}}
    assert plan_b_service._compare(a, {"reachesArrival": True, "taxi": None}) == ("B", 30000)
    assert plan_b_service._compare(a, {"reachesArrival": False, "taxi": {"fare": 40000}}) == ("A", 0)
    assert plan_b_service._compare(a, None) == ("A", 0)


def test_parse_kakao_responses():
    body = {"routes": [{"result_code": 0, "summary": {"distance": 19131, "duration": 1278, "fare": {"taxi": 18600}}}]}
    assert kakao_client.parse_directions(body) == {"ok": True, "distanceM": 19131, "durationSec": 1278,
                                                   "kakaoTaxiFare": 18600}
    assert kakao_client.parse_directions({"routes": [{"result_code": 104, "result_msg": "5m 이내"}]})["ok"] is False
    region = {"documents": [{"region_type": "H", "region_1depth_name": "경기도", "region_2depth_name": "고양시 덕양구"},
                            {"region_type": "B", "region_1depth_name": "경기도", "region_2depth_name": "고양시 덕양구"}]}
    assert kakao_client.parse_region(region) == {"ok": True, "sido": "경기도", "sigungu": "고양시 덕양구"}
    assert kakao_client.parse_region({"documents": []})["ok"] is False
