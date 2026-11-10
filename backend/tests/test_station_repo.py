# #7 역 검색 테스트 (실제 resources/stations.json 사용, API 호출 없음)
import main
from data import station_repo


def names(query):
    return [s["name"] for s in station_repo.search_stations(query)]


def test_partial_name_finds_station():
    # #7 완료 조건: 이름 일부로 후보가 나온다
    assert "홍대입구" in names("홍대")
    assert names("대화") == ["대화"]


def test_suffix_and_spaces_are_ignored():
    assert names("홍대입구역") == ["홍대입구"]
    assert names("홍대 입구") == ["홍대입구"]
    assert names("서울역")[0] == "서울역"  # 서울대입구·서울숲 등도 나오지만 서울역이 맨 앞


def test_alias_finds_station():
    assert names("고터") == ["고속터미널"]


def test_unknown_or_empty_query_returns_nothing():
    # #7 완료 조건: 목록에 없는 역은 후보로 나오지 않는다
    assert names("없는역이름") == []
    assert names("") == []
    assert names("   ") == []


def test_prefix_match_comes_first():
    # 이름이 '대'로 시작하는 역(가나다순)이 먼저, 이름 중간에 '대'가 있는 역(예: 홍대입구)은 뒤에
    found = names("대")
    starts = [n for n in found if n.startswith("대")]
    assert found[:len(starts)] == sorted(starts)
    assert {"대곡", "대화"} <= set(starts)
    assert "홍대입구" in found[len(starts):]


def test_result_keeps_screen_format():
    # 화면(StationSearch)은 name·lines만 쓴다
    assert station_repo.search_stations("대화") == [{"name": "대화", "lines": ["3호선"]}]


def test_odsay_id_per_line():
    assert station_repo.get_odsay_id("강남", "2호선") == 222
    assert station_repo.get_odsay_id("강남", "신분당선") == 1910
    assert station_repo.get_odsay_id("강남", "3호선") is None
    assert station_repo.get_odsay_id("없는역", "2호선") is None


def test_api_stations_uses_repo():
    assert main.search_stations("홍대")[0]["name"] == "홍대입구"
    assert main.search_stations("") == []
