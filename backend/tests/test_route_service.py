# route_service: 실제 경로 흐름 (ODsay·시간표는 가짜로 바꿔서 API를 부르지 않는다)
import pytest

import route_service
from data import odsay_client, timetable_repo

ODSAY_ROUTE = {
    "ok": True, "start": "홍대입구", "end": "대화", "total_minutes": 37,
    "legs": [
        {"line": "경의중앙선", "from": "홍대입구", "to": "대곡", "way_code": 1, "ride_minutes": 20,
         "stations": ["홍대입구", "가좌", "능곡", "대곡"]},
        {"line": "3호선", "from": "대곡", "to": "대화", "way_code": 1, "ride_minutes": 13,
         "stations": ["대곡", "백석", "주엽", "대화"]},
    ],
    "transfers": [{"station": "대곡", "from_line": "경의중앙선", "to_line": "3호선", "walk_minutes": 4}],
}
TIMETABLE = {
    "경의중앙선": [{"depart": "08:26", "destination": "능곡"}, {"depart": "23:08", "destination": "문산"},
               {"depart": "23:26", "destination": "문산"}, {"depart": "23:50", "destination": "능곡"}],
    "3호선": [{"depart": "23:45", "destination": "대화"}, {"depart": "00:01", "destination": "대화"},
             {"depart": "00:28", "destination": "대화"}],
}


@pytest.fixture
def fake_data(monkeypatch):
    calls = []
    monkeypatch.setattr(route_service, "_departures_cache", {})
    monkeypatch.delenv("ODSAY_CACHE_ONLY", raising=False)
    monkeypatch.setattr(odsay_client, "find_route", lambda s, e: ODSAY_ROUTE)

    def departures(line, f, t, day, direction):
        calls.append((line, day, direction))
        return [] if day == "SATURDAY" and line == "경의중앙선" else TIMETABLE[line]
    monkeypatch.setattr(timetable_repo, "get_leg_departures", departures)
    return calls


def test_real_route_flow(fake_data):
    r = route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1)
    assert r.error is None
    segs = r.route["segments"]
    assert [(s["depart"], s["arrive"], s["destination"]) for s in segs] == [
        ("23:26", "23:46", "문산"), ("00:01", "00:14", "대화")]
    assert r.route["transfers"] == ["대곡"]
    # 경의중앙선은 TAGO 구간이라 반대 방향도 받아 실제 방향을 확인한다 (3호선은 CSV라 한 번)
    assert fake_data == [("경의중앙선", "WEEKDAY", "U"), ("경의중앙선", "WEEKDAY", "D"), ("3호선", "WEEKDAY", "U")]
    # 낮 열차(08:26 능곡행)는 빼고, 고른 열차보다 늦은 23:50 능곡행만 제외 목록에 보인다
    assert [(t["depart"], t["reason"]) for t in r.excluded] == [("23:50", "목적지 미도달")]


def test_arrive_by_returns_target_route_with_last_train(fake_data):
    # 막차 조합은 00:14 대화 도착. 23:59까지 도착하려면 23:08 → 대곡 23:28 + 5분 → 23:45 3호선(23:58 도착)
    r = route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1, arrive_by="23:59")
    assert [s["depart"] for s in r.route["segments"]] == ["23:26", "00:01"]
    segs = r.target_route["segments"]
    assert [(s["depart"], s["arrive"], s["destination"]) for s in segs] == [
        ("23:08", "23:28", "문산"), ("23:45", "23:58", "대화")]
    assert r.target_route["transfers"] == ["대곡"]
    assert len(fake_data) == 3  # 시간표는 한 번만 받는다 (경의중앙선 두 방향 + 3호선)


def test_arrive_by_too_early_has_no_target(fake_data):
    r = route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1, arrive_by="23:30")
    assert r.error is None and r.route is not None
    assert r.target_route is None


def test_no_arrive_by_has_no_target(fake_data):
    assert route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1).target_route is None


def test_same_leg_timetable_is_fetched_once(fake_data):
    route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1)
    route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1)
    assert len(fake_data) == 3  # 경의중앙선 두 방향 + 3호선, 두 번째 계산은 저장해 둔 것 사용


def test_saturday_falls_back_to_holiday_when_empty(fake_data):
    r = route_service.find_last_route("홍대입구", "대화", "SATURDAY", 1)
    assert r.error is None
    assert ("경의중앙선", "HOLIDAY", "U") in fake_data


def test_unknown_station():
    assert route_service.find_last_route("없는역", "대화", "WEEKDAY").error == "UNKNOWN_STATION"


def test_route_not_cached_does_not_call_odsay(monkeypatch, tmp_path):
    monkeypatch.setenv("ODSAY_CACHE_ONLY", "1")
    monkeypatch.setattr(odsay_client, "DEFAULT_CACHE_DIR", tmp_path)  # 빈 캐시 폴더
    monkeypatch.setattr(odsay_client, "find_route", lambda *a: pytest.fail("ODsay를 부르면 안 됨"))
    assert route_service.find_last_route("홍대입구", "대화", "WEEKDAY").error == "ROUTE_NOT_CACHED"


# ---------------------------------------------------------------- 역 ID를 계산할 때 받기

NO_ID_STATION = {"name": "새역", "lines": ["3호선"], "odsayIds": {"3호선": None}}
SEARCH_RAW = {"result": {"station": [{"stationName": "새역", "stationID": 777, "laneName": "수도권 3호선"}]}}


@pytest.fixture
def no_id_station(fake_data, monkeypatch):
    """출발역(새역)만 역 목록에 ID가 없는 상황"""
    real_get = route_service.station_repo.get_station
    monkeypatch.setattr(route_service.station_repo, "get_station",
                        lambda name: NO_ID_STATION if name == "새역" else real_get(name))
    monkeypatch.setattr(route_service, "_station_ids_cache", {})
    searched, routed = [], []
    monkeypatch.setattr(odsay_client, "search_station", lambda name: searched.append(name) or {"ok": True, "raw": SEARCH_RAW})
    monkeypatch.setattr(odsay_client, "find_route", lambda s, e: routed.append((s, e)) or ODSAY_ROUTE)
    return searched, routed


def test_missing_station_id_is_fetched_when_calculating(no_id_station):
    searched, routed = no_id_station
    r = route_service.find_last_route("새역", "대화", "WEEKDAY", 1)
    assert r.error is None
    assert searched == ["새역"]
    assert routed[0] == (777, 310)  # 받은 ID로 경로 검색 (대화 3호선 = 310)


def test_fetched_station_id_is_reused(no_id_station):
    searched, _ = no_id_station
    route_service.find_last_route("새역", "대화", "WEEKDAY", 1)
    route_service.find_last_route("새역", "대화", "WEEKDAY", 1)
    assert searched == ["새역"]


def test_station_with_id_does_not_search(no_id_station):
    searched, _ = no_id_station
    route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1)
    assert searched == []


def test_station_id_search_fails(no_id_station, monkeypatch):
    monkeypatch.setattr(odsay_client, "search_station", lambda name: {"ok": False, "error": "API_ERROR", "message": "키 오류"})
    r = route_service.find_last_route("새역", "대화", "WEEKDAY", 1)
    assert r.error == "ROUTE_FAILED"
    assert "새역역 ID 조회 실패" in r.message


def test_station_not_found_in_odsay(no_id_station, monkeypatch):
    monkeypatch.setattr(odsay_client, "search_station", lambda name: {"ok": True, "raw": {"result": {"station": []}}})
    r = route_service.find_last_route("새역", "대화", "WEEKDAY", 1)
    assert r.error == "ROUTE_FAILED"


def test_cached_route_pair_is_used_first(fake_data, monkeypatch, tmp_path):
    # 홍대입구는 노선이 여러 개(ID 여러 개). 노선 순서와 상관없이 경로가 저장된 ID 조합을 쓴다
    monkeypatch.setattr(odsay_client, "DEFAULT_CACHE_DIR", tmp_path)
    (tmp_path / "subwayPath_239_310_sopt1.json").write_text("{}", encoding="utf-8")  # 2호선 홍대입구 → 대화
    routed = []
    monkeypatch.setattr(odsay_client, "find_route", lambda s, e: routed.append((s, e)) or ODSAY_ROUTE)
    monkeypatch.setattr(route_service.station_repo, "get_station", lambda name: {
        "홍대입구": {"name": "홍대입구", "lines": ["공항철도", "2호선"], "odsayIds": {"공항철도": 4003, "2호선": 239}},
        "대화": {"name": "대화", "lines": ["3호선"], "odsayIds": {"3호선": 310}}}[name])
    route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1)
    assert routed == [(239, 310)]


def test_station_id_matched_by_name_when_line_name_differs(no_id_station, monkeypatch):
    # ODsay 노선 표기가 우리와 달라도('수도권 3호선(일산)') 역 이름이 같으면 그 ID를 쓴다
    raw = {"result": {"station": [{"stationName": "새역", "stationID": 888, "laneName": "알 수 없는 노선"},
                                  {"stationName": "새역앞", "stationID": 999, "laneName": "3호선"}]}}
    monkeypatch.setattr(odsay_client, "search_station", lambda name: {"ok": True, "raw": raw})
    _, routed = no_id_station
    assert route_service.find_last_route("새역", "대화", "WEEKDAY", 1).error is None
    assert routed[0] == (888, 310)


def test_station_id_not_cached_does_not_call_odsay(no_id_station, monkeypatch, tmp_path):
    monkeypatch.setenv("ODSAY_CACHE_ONLY", "1")
    monkeypatch.setattr(odsay_client, "DEFAULT_CACHE_DIR", tmp_path)  # 빈 캐시 폴더
    monkeypatch.setattr(odsay_client, "search_station", lambda name: pytest.fail("ODsay를 부르면 안 됨"))
    assert route_service.find_last_route("새역", "대화", "WEEKDAY").error == "ROUTE_NOT_CACHED"


def test_all_destinations_missing_keeps_trains(fake_data, monkeypatch):
    # TAGO가 한 방향 행선지를 통째로 비워 줄 때(서해선 대곡 일산 방향) 전부 빼지 않고 탈 수 있다고 본다
    no_dest = [{"depart": d, "destination": None} for d in ("23:45", "00:01", "00:28")]
    monkeypatch.setitem(TIMETABLE, "3호선", no_dest)
    r = route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1)
    assert r.error is None
    assert r.route["segments"][1]["depart"] == "00:01"
    assert r.route["segments"][1]["destination"] == route_service.DESTINATION_UNKNOWN
