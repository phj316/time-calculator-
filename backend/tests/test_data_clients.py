# odsay_client 캐시·변환, timetable_repo 변환 테스트 (실제 API는 부르지 않음)
from data import odsay_client, timetable_repo

# 실제 ODsay subwayPath 응답(2026-11-04, 홍대입구 SID=239 → 대화 EID=310)을 그대로 옮김.
# 원본: resources/odsay_cache/홍대입구_대화.json 의 odsayRaw
# - subwayPath의 laneName에는 "수도권" 접두어가 없다 (searchStation에는 있음)
# - 문산·대화 방면 모두 wayCode=1
# - exWalkTime은 초 단위 (240 → 4분)
# - travelTime은 출발역부터의 누적 분. 대곡→백석(20→28)에 환승 도보·대기가 섞여 있다
FAKE_SUBWAY_PATH = {
    "result": {
        "globalStartName": "홍대입구", "globalEndName": "대화", "globalTravelTime": 37,
        "globalDistance": 21.9, "globalStationCount": 13, "fare": 1850, "cashFare": 1950,
        "driveInfoSet": {"driveInfo": [
            {"laneID": "104", "laneName": "경의중앙선", "startName": "홍대입구", "stationCount": 8, "wayCode": 1, "wayName": "문산"},
            {"laneID": "3", "laneName": "3호선", "startName": "대곡", "stationCount": 5, "wayCode": 1, "wayName": "대화"},
        ]},
        "exChangeInfoSet": {"exChangeInfo": [
            {"laneName": "경의중앙선", "startName": "홍대입구", "exName": "대곡", "exSID": 315,
             "fastTrain": 4, "fastDoor": 2, "exWalkTime": 240},
        ]},
        "stationSet": {"stations": [
            {"startID": 1609, "startName": "홍대입구", "endSID": 1612, "endName": "가좌", "travelTime": 3},
            {"startID": 1612, "startName": "가좌", "endSID": 1613, "endName": "디지털미디어시티", "travelTime": 5},
            {"startID": 1613, "startName": "디지털미디어시티", "endSID": 1614, "endName": "수색", "travelTime": 7},
            {"startID": 1614, "startName": "수색", "endSID": 1615, "endName": "한국항공대", "travelTime": 11},
            {"startID": 1615, "startName": "한국항공대", "endSID": 1635, "endName": "강매", "travelTime": 14},
            {"startID": 1635, "startName": "강매", "endSID": 1616, "endName": "행신", "travelTime": 15},
            {"startID": 1616, "startName": "행신", "endSID": 1617, "endName": "능곡", "travelTime": 18},
            {"startID": 1617, "startName": "능곡", "endSID": 1618, "endName": "대곡", "travelTime": 20},
            {"startID": 315, "startName": "대곡", "endSID": 314, "endName": "백석", "travelTime": 28},
            {"startID": 314, "startName": "백석", "endSID": 313, "endName": "마두", "travelTime": 30},
            {"startID": 313, "startName": "마두", "endSID": 312, "endName": "정발산", "travelTime": 32},
            {"startID": 312, "startName": "정발산", "endSID": 311, "endName": "주엽", "travelTime": 35},
            {"startID": 311, "startName": "주엽", "endSID": 310, "endName": "대화", "travelTime": 37},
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
    # 3호선: ODsay 누적으로는 17분(20→37)이지만 대곡→백석 8분에 환승 도보·대기가 섞여 있다.
    # 첫 역 사이를 나머지 역 사이(2,2,3,2)의 중앙값 2분으로 바꿔 2 + 9 = 11분
    assert [(s["line"], s["from"], s["to"], s["rideMinutes"], s["direction"]) for s in route["segments"]] == [
        ("경의중앙선", "홍대입구", "대곡", 20, "U"),
        ("3호선", "대곡", "대화", 11, "U"),
    ]
    assert route["travelMinutes"] == 37
    assert route["transfers"] == [{"station": "대곡", "fromLine": "경의중앙선", "toLine": "3호선", "walkMinutes": 4}]


def test_ride_minutes_single_hop_after_transfer_subtracts_walk():
    # 환승 뒤 역 사이가 하나뿐이면 비교할 값이 없어 환승 도보(240초 = 4분)만 뺀다
    names, elapsed = ["A", "B", "C"], [0, 5, 12]
    assert odsay_client._ride_minutes(names, elapsed, "B", "C", after_transfer=True, transfer_walk_seconds=240) == 3
    assert odsay_client._ride_minutes(names, elapsed, "A", "B", after_transfer=False, transfer_walk_seconds=0) == 5


def test_short_line_name_with_and_without_prefix():
    # searchStation은 "수도권 3호선", subwayPath는 "3호선"으로 준다. 둘 다 같은 이름이 되어야 한다
    assert odsay_client._short_line_name("수도권 3호선") == "3호선"
    assert odsay_client._short_line_name("3호선") == "3호선"
    assert odsay_client._short_line_name("경의중앙선") == "경의중앙선"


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
    # 실제 시간표 API(2026-11-04)는 '경의중앙', ODsay는 '경의중앙선'
    assert timetable_repo._same_line("경의중앙", "경의중앙선")
    assert timetable_repo._same_line("서해선", "서해선")
    assert timetable_repo._hhmmss_to_hhmm("234830") == "23:48"  # 초 단위가 붙어 오는 경우
