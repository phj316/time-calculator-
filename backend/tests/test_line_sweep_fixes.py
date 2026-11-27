# 2026-11-27 노선 전체 점검에서 찾은 버그 (API를 부르지 않는다)
#   1) ODsay가 인천 1·2호선을 '1호선'·'2호선'으로 줌 → laneID로 이름 바로잡기
#   2) 의정부경전철: 시간표 API 노선 이름은 '의정부'
#   3) 전대·에버랜드: 시간표 API는 '전대.에버랜드'
#   4) 우이신설경전철: ODsay와 시간표 API의 상행·하행이 반대 / 신분당선: 두 방향 열차가 섞여 옴
from data import odsay_client, timetable_repo as tr
from logic.train_direction import choose_direction
from logic.train_filter import filter_trains


def _drive(lane_id, lane_name, start, count, way=2):
    return {"laneID": lane_id, "laneName": lane_name, "startName": start, "stationCount": count,
            "wayCode": way, "wayName": ""}


def test_incheon_lines_get_their_own_names():
    stations = [
        {"startName": "신도림", "startID": 1, "endName": "부평", "endSID": 2, "travelTime": 27},
        {"startName": "부평", "startID": 3, "endName": "인천시청", "endSID": 4, "travelTime": 39},
    ]
    raw = {"result": {
        "globalStartName": "신도림", "globalEndName": "인천시청", "globalTravelTime": 39,
        "driveInfoSet": {"driveInfo": [_drive("1", "1호선", "신도림", 1), _drive("21", "1호선", "부평", 1)]},
        "exChangeInfoSet": {"exChangeInfo": [{"exName": "부평", "exWalkTime": 180}]},
        "stationSet": {"stations": stations},
    }}
    route = odsay_client.parse_subway_path(raw)
    assert [leg["line"] for leg in route["legs"]] == ["1호선", "인천1호선"]
    assert tr._csv_line_no("인천1호선") is None          # 서울 1호선 CSV로 계산하지 않는다
    assert odsay_client.LANE_NAME_BY_ID["22"] == "인천2호선"


def test_light_rail_line_names_match_timetable_api():
    assert tr._same_line("의정부", "의정부경전철")
    assert tr._same_line("의정부", "수도권 의정부경전철")
    assert tr._same_line("우이신설", "우이신설경전철")
    assert not tr._same_line("의정부", "1호선")
    assert not tr._same_line("인천1호선", "1호선")


def test_middle_dot_station_names_match():
    assert tr._same_station("전대.에버랜드", "전대·에버랜드")
    assert tr._norm_station("전대.에버랜드") == tr._norm_station("전대·에버랜드")
    # 전대·에버랜드에서 끝나는 열차가 하차역 전대·에버랜드까지 간다고 본다
    result = filter_trains([{"depart": "23:00", "destination": "전대.에버랜드"}], ["어정", "동백", "전대·에버랜드"])
    assert len(result.kept) == 1


COORDS = {
    "신사": (37.516, 127.020), "강남": (37.497, 127.028), "양재": (37.484, 127.034),
    "판교": (37.394, 127.111), "광교": (37.300, 127.044), "정자": (37.367, 127.108),
    "신설동": (37.575, 127.025), "보문": (37.585, 127.019), "북한산우이": (37.663, 127.012),
}
coords_of = lambda name: COORDS.get(tr._norm_station(name))


def test_inverted_direction_is_swapped():
    # 우이신설: ODsay 방향(D)으로 받으면 0건, 반대(U)가 북한산우이행
    stops = ["신설동", "보문", "북한산우이"]
    requested, opposite = [], [{"depart": "23:30", "destination": "북한산우이"}]
    assert choose_direction(requested, opposite, stops, coords_of) == opposite


def test_wrong_direction_mid_station_is_swapped():
    stops = ["보문", "북한산우이"]
    requested = [{"depart": "23:30", "destination": "신설동"}]
    opposite = [{"depart": "23:31", "destination": "북한산우이"}]
    assert choose_direction(requested, opposite, stops, coords_of) == opposite


def test_mixed_directions_drop_trains_going_back():
    # 신분당선: 두 목록 모두 신사행(반대 방향)·광교행이 섞여 있음 → 강남 → 판교에서는 신사행을 뺀다
    mixed = [{"depart": "23:15", "destination": "광교(경기대)"}, {"depart": "23:19", "destination": "신사"},
             {"depart": "23:35", "destination": "정자"}]
    stops = ["강남", "양재", "판교"]
    chosen = choose_direction(mixed, list(mixed), stops, coords_of)
    assert [t["destination"] for t in chosen] == ["광교(경기대)", "정자"]


def test_saturday_with_broken_destinations_uses_holiday(monkeypatch):
    # 우이신설 신설동 토요일: 행선지가 전부 '신설동'(출발역) → 휴일 시간표를 쓴다
    import route_service
    def fake(line, f, t, day, direction):
        if day == "SATURDAY":
            return [{"depart": "23:37", "destination": "신설동"}]
        return [{"depart": "23:37", "destination": "북한산우이"}]
    monkeypatch.setattr(tr, "get_leg_departures", fake)
    trains = route_service._fetch_departures("우이신설경전철", "신설동", "북한산우이", "SATURDAY", "U")
    assert trains == [{"depart": "23:37", "destination": "북한산우이"}]
    # 정상인 토요일 시간표는 그대로 쓴다
    assert not route_service._unusable([{"depart": "23:00", "destination": "북한산우이"}], "신설동")


def test_normal_data_is_unchanged():
    # 방향이 맞고 섞이지 않은 데이터는 그대로 (경의중앙선 홍대입구 → 대곡처럼 하차역 너머로 가는 열차 포함)
    requested = [{"depart": "23:26", "destination": "문산"}, {"depart": "23:50", "destination": "능곡"}]
    opposite = [{"depart": "23:30", "destination": "용문"}]
    stops = ["홍대입구", "가좌", "능곡", "대곡"]
    assert choose_direction(requested, opposite, stops, lambda n: None) == requested
