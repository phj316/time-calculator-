# 국가철도공단 역사정보 → stations_source.csv 변환 테스트 (엑셀 없이 행만 넣어 확인)
from scripts import convert_kric_stations as ck


def row(name, line):
    return {"역사명": name, "노선명": line}


def test_clean_name():
    assert ck.clean_name("대화역") == "대화"
    assert ck.clean_name("신창(순천향대)역") == "신창(순천향대)"
    assert ck.clean_name("수원역(분당)") == "수원"
    assert ck.clean_name("신촌(지하)") == "신촌"
    assert ck.clean_name("서울역(경의선)") == "서울역"
    assert ck.clean_name("서울역") == "서울역"
    assert ck.clean_name("역곡역") == "역곡"
    assert ck.clean_name("서울") == "서울역"            # 공항철도 표기
    assert ck.clean_name("이수") == "총신대입구(이수)"    # 7호선 표기


def test_operating_line_names_become_passenger_line_names():
    pairs, _ = ck.convert([row("대화역", "일산선"), row("구로역", "경부선"), row("오이도역", "안산과천선"),
                           row("부평역", "경인선"), row("수원역(분당)", "분당선")])
    assert pairs == [("대화", "3호선"), ("구로", "1호선"), ("오이도", "4호선"), ("부평", "1호선"), ("수원", "수인분당선")]


def test_gyeongwon_line_split():
    pairs, _ = ck.convert([row("옥수역", "경원선"), row("용산역", "경원선"), row("도봉산역", "경원선")])
    assert pairs == [("옥수", "경의중앙선"), ("용산", "1호선"), ("용산", "경의중앙선"), ("도봉산", "1호선")]


def test_non_metro_lines_are_dropped():
    pairs, skipped = ck.convert([row("서면", "부산 도시철도 1호선"), row("인천국제공항역", "자기부상철도"),
                                 row("반월당", "대구 도시철도 1호선"), row("어딘가", "처음보는선")])
    assert pairs == []
    assert skipped == {"처음보는선": 1}  # 모르는 노선은 빼고 알려 준다


def test_same_station_same_line_once():
    pairs, _ = ck.convert([row("주안역", "경인선"), row("주안역", "경인선")])
    assert pairs == [("주안", "1호선")]


def test_station_coords_by_name_and_line():
    rows = [{"역사명": "양평역", "노선명": "5호선", "역위도": "37.525614", "역경도": "126.886177"},
            {"역사명": "양평역", "노선명": "경의중앙선", "역위도": "37.492674", "역경도": "127.491858"},
            {"역사명": "어딘가역", "노선명": "1호선", "역위도": "", "역경도": ""},             # 좌표 없음
            {"역사명": "양원역", "노선명": "경원선", "역위도": "36.96", "역경도": "129.09"}]     # 수도권 밖 = 원본 오류
    coords = ck.station_coords(rows)
    assert coords[("양평", "5호선")] == (37.525614, 126.886177)
    assert coords[("양평", "경의중앙선")] == (37.492674, 127.491858)
    assert ("어딘가", "1호선") not in coords
    assert ("양원", "경원선") not in coords
