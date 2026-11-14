# 위치로 출발역 찾기: 가까운 역, 장소 검색(카카오), 출발역 추천 — 외부 API는 가짜로 바꿔서 부르지 않는다
import pytest
from fastapi import HTTPException

import main
import route_service
from data import kakao_client, station_repo

HONGDAE = (37.5563, 126.9236)  # 홍대입구역 바로 앞


def test_nearest_stations_sorted_with_walk_time():
    found = station_repo.nearest_stations(*HONGDAE)
    assert found[0]["name"] == "홍대입구"
    assert [s["distanceM"] for s in found] == sorted(s["distanceM"] for s in found)
    assert all(s["distanceM"] <= station_repo.NEAR_DISTANCE_M for s in found)
    assert set(found[0]) == {"name", "lines", "distanceM", "walkMinutes"}


def test_nearest_stations_exclude():
    assert "홍대입구" not in [s["name"] for s in station_repo.nearest_stations(*HONGDAE, exclude="홍대입구")]


def test_far_away_returns_only_the_nearest():
    found = station_repo.nearest_stations(37.53, 127.48)  # 경기 양평 들판: 1.5km 안에 역 없음
    assert len(found) == 1 and found[0]["distanceM"] > station_repo.NEAR_DISTANCE_M


def test_same_name_far_apart_uses_nearest_line_coords():
    # 양평: 5호선(서울 영등포)과 경의중앙선(경기 양평) — 서울 쪽에서 찾으면 5호선 좌표로 가깝게 나와야 함
    found = station_repo.nearest_stations(37.5256, 126.8862, limit=1)
    assert found[0]["name"] == "양평" and found[0]["distanceM"] < 100


def test_places_without_key(monkeypatch):
    monkeypatch.setattr(kakao_client, "get_key", lambda name: None)
    with pytest.raises(HTTPException) as e:
        main.search_places("강남역 포차")
    assert e.value.status_code == 503 and e.value.detail["code"] == "PLACE_NO_KEY"


def test_places_empty_query_does_not_call():
    assert main.search_places("  ") == []


def test_parse_kakao_place():
    doc = {"place_name": "OO포차", "road_address_name": "서울 강남구 강남대로 1", "address_name": "역삼동 1",
           "x": "127.0276", "y": "37.4979"}
    assert kakao_client.parse_place(doc) == {"name": "OO포차", "address": "서울 강남구 강남대로 1",
                                             "lat": 37.4979, "lng": 127.0276}


def _fake_route(depart):
    return route_service.RouteResult(route={"segments": [
        {"line": "2호선", "from": "x", "to": "대화", "rideMinutes": 30, "depart": depart, "arrive": "00:30"}],
        "transfers": []})


def test_recommend_picks_latest_wake_up(monkeypatch):
    # 가까운 역(걷기 짧음)보다 조금 먼 역의 막차가 많이 늦으면 먼 역을 추천
    near = [{"name": "가", "lines": ["2호선"], "distanceM": 100, "walkMinutes": 3},
            {"name": "나", "lines": ["6호선"], "distanceM": 900, "walkMinutes": 17},
            {"name": "다", "lines": ["9호선"], "distanceM": 1200, "walkMinutes": 23}]
    monkeypatch.setattr(station_repo, "nearest_stations", lambda *a, **k: [dict(c) for c in near])
    trains = {"가": "23:00", "나": "23:40"}
    monkeypatch.setattr(route_service, "find_last_route",
                        lambda dep, arr, day, buf: _fake_route(trains[dep]) if dep in trains
                        else route_service.RouteResult(error="ROUTE_NOT_CACHED"))

    res = main.recommend_departure(main.RecommendRequest(lat=37.5, lng=127.0, arrival="대화", bufferMinutes=5,
                                                         now="21:00"))
    by_name = {c["name"]: c for c in res["candidates"]}
    assert by_name["가"]["wakeUpTime"] == "22:52"   # 23:00 − 3 − 5
    assert by_name["나"]["wakeUpTime"] == "23:18"   # 23:40 − 17 − 5
    assert by_name["다"]["error"] == "ROUTE_NOT_CACHED"
    assert res["recommended"] == "나"


def test_recommend_tie_goes_to_nearer(monkeypatch):
    near = [{"name": "가", "lines": [], "distanceM": 100, "walkMinutes": 3},
            {"name": "나", "lines": [], "distanceM": 500, "walkMinutes": 10}]
    monkeypatch.setattr(station_repo, "nearest_stations", lambda *a, **k: [dict(c) for c in near])
    trains = {"가": "23:00", "나": "23:07"}  # 둘 다 22:52에 일어나기
    monkeypatch.setattr(route_service, "find_last_route", lambda dep, *a: _fake_route(trains[dep]))
    res = main.recommend_departure(main.RecommendRequest(lat=37.5, lng=127.0, arrival="대화", bufferMinutes=5))
    assert res["recommended"] == "가"


def test_recommend_all_failed_falls_back_to_nearest(monkeypatch):
    near = [{"name": "가", "lines": [], "distanceM": 100, "walkMinutes": 3}]
    monkeypatch.setattr(station_repo, "nearest_stations", lambda *a, **k: [dict(c) for c in near])
    monkeypatch.setattr(route_service, "find_last_route",
                        lambda *a: route_service.RouteResult(error="NO_CONNECTING_TRAIN"))
    res = main.recommend_departure(main.RecommendRequest(lat=37.5, lng=127.0, arrival="대화"))
    assert res["recommended"] == "가" and res["candidates"][0]["error"] == "NO_CONNECTING_TRAIN"
