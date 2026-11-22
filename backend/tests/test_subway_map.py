# 노선도 데이터: 가까운 역끼리 잇고 지선·순환선은 손으로 고친 결과가 실제 노선과 맞는지
import collections

from data.subway_map import subway_map


def _line(name):
    return next(l for l in subway_map()["lines"] if l["name"] == name)


def _degree(line):
    return collections.Counter(n for e in _line(line)["edges"] for n in e)


def _linked(line, a, b):
    return sorted([a, b]) in _line(line)["edges"]


def test_line2_is_loop_with_two_branches():
    deg = _degree("2호선")
    assert sorted(n for n, d in deg.items() if d == 1) == ["신설동", "신정네거리"]   # 지선 끝 두 곳만 끝
    assert sorted(n for n, d in deg.items() if d >= 3) == ["성수", "신도림"]        # 지선이 갈라지는 곳
    assert _linked("2호선", "홍대입구", "신촌") and _linked("2호선", "당산", "합정")


def test_line1_branches():
    assert _linked("1호선", "구로", "가산디지털단지")
    assert _linked("1호선", "금천구청", "광명")
    assert _linked("1호선", "병점", "서동탄") and _linked("1호선", "병점", "세마")


def test_simple_lines_are_one_straight_chain():
    for name in ["3호선", "7호선", "신분당선", "의정부경전철"]:
        deg = _degree(name)
        assert sum(d == 1 for d in deg.values()) == 2, name
        assert max(deg.values()) == 2, name


def test_stations_have_coords_and_lines():
    st = {s["name"]: s for s in subway_map()["stations"]}
    assert {"2호선", "공항철도", "경의중앙선"} <= set(st["홍대입구"]["lines"])
    assert 37.5 < st["홍대입구"]["lat"] < 37.6


def test_each_line_has_its_own_station_position():
    # 2호선 신촌과 경의중앙선 신촌은 다른 곳에 있는 역
    a = _line("2호선")["coords"]["신촌"]
    b = _line("경의중앙선")["coords"]["신촌"]
    assert a != b


def test_fake_route_follows_lines():
    import fake_mode
    r = fake_mode.fake_last_route("강남", "교대", 2)
    seg = r["segments"][0]
    assert seg["line"] == "2호선" and seg["stops"][0] == "강남" and seg["stops"][-1].startswith("교대")
    # 역 하나 = 2분
    from logic.time_utils import to_minutes
    assert to_minutes(seg["arrive"]) - to_minutes(seg["depart"]) == 2
    # 갈아타는 길: 구간이 이어지고(앞 구간 끝 역 = 다음 구간 첫 역), 도착이 출발보다 늦음
    r = fake_mode.fake_last_route("홍대입구", "노원", 2)
    segs = r["segments"]
    assert len(segs) >= 2
    for a, b in zip(segs, segs[1:]):
        assert a["stops"][-1] == b["stops"][0]
        assert to_minutes(b["depart"]) >= to_minutes(a["arrive"])
    # 목록에 없는 역은 한 번에 가는 가짜선
    assert fake_mode.fake_last_route("홍대입구", "아무역", 2)["segments"][0]["line"] == fake_mode.FAKE_LINE
