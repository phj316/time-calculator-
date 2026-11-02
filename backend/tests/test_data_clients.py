# odsay_client 캐시·변환, timetable_repo 변환 테스트 (실제 API는 부르지 않음)
from data import odsay_client, timetable_repo

FAKE_SUBWAY_PATH = {
    "result": {
        "globalStartName": "홍대입구", "globalEndName": "대화", "globalTravelTime": 42,
        "driveInfoSet": {"driveInfo": [
            {"laneName": "수도권 경의중앙선", "startName": "홍대입구", "stationCount": 6, "wayCode": 2, "wayName": "문산"},
            {"laneName": "수도권 3호선", "startName": "대곡", "stationCount": 4, "wayCode": 2, "wayName": "대화"},
        ]},
        "exChangeInfoSet": {"exChangeInfo": [{"laneName": "수도권 3호선", "startName": "홍대입구", "exName": "대곡", "exWalkTime": 150}]},
        "stationSet": {"stations": [
            {"endName": "가좌", "travelTime": 3},
            {"endName": "대곡", "travelTime": 22},
            {"endName": "화정", "travelTime": 25},
            {"endName": "대화", "travelTime": 42},
        ]},
    }
}


def test_cache_miss_calls_once_then_hits_cache(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(odsay_client, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(odsay_client, "_call", lambda api, **p: calls.append(api) or FAKE_SUBWAY_PATH)

    first = odsay_client.search_route("홍대입구", "대화", start_sid=1, end_sid=2)
    second = odsay_client.search_route("홍대입구", "대화")

    assert calls == ["subwayPath"]
    assert (tmp_path / "홍대입구_대화.json").exists()
    assert first == second
    route = first["route"]
    assert [(s["line"], s["from"], s["to"], s["rideMinutes"], s["direction"]) for s in route["segments"]] == [
        ("경의중앙선", "홍대입구", "대곡", 22, "D"),
        ("3호선", "대곡", "대화", 20, "D"),
    ]
    assert route["transfers"] == [{"station": "대곡", "fromLine": "경의중앙선", "toLine": "3호선", "walkMinutes": 3}]


def test_api_failure_returns_failure_result(tmp_path, monkeypatch):
    def fail(api, **p):
        raise odsay_client.OdsayError("timeout")
    monkeypatch.setattr(odsay_client, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(odsay_client, "_call", fail)

    assert odsay_client.search_route("홍대입구", "대화", 1, 2) == {"ok": False, "error": "timeout"}
    assert not any(tmp_path.iterdir())


def test_timetable_time_and_line_normalizing():
    assert timetable_repo._hhmmss_to_hhmm("230800") == "23:08"
    assert timetable_repo._hhmmss_to_hhmm("241000") == "00:10"
    assert timetable_repo._same_line("서울 3호선", "3호선")
    assert not timetable_repo._same_line("서울 3호선", "경의중앙선")
