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
    assert fake_data == [("경의중앙선", "WEEKDAY", "U"), ("3호선", "WEEKDAY", "U")]
    # 낮 열차(08:26 능곡행)는 빼고, 고른 열차보다 늦은 23:50 능곡행만 제외 목록에 보인다
    assert [(t["depart"], t["reason"]) for t in r.excluded] == [("23:50", "목적지 미도달")]


def test_same_leg_timetable_is_fetched_once(fake_data):
    route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1)
    route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1)
    assert len(fake_data) == 2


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


def test_all_destinations_missing_keeps_trains(fake_data, monkeypatch):
    # TAGO가 한 방향 행선지를 통째로 비워 줄 때(서해선 대곡 일산 방향) 전부 빼지 않고 탈 수 있다고 본다
    no_dest = [{"depart": d, "destination": None} for d in ("23:45", "00:01", "00:28")]
    monkeypatch.setitem(TIMETABLE, "3호선", no_dest)
    r = route_service.find_last_route("홍대입구", "대화", "WEEKDAY", 1)
    assert r.error is None
    assert r.route["segments"][1]["depart"] == "00:01"
    assert r.route["segments"][1]["destination"] == route_service.DESTINATION_UNKNOWN
