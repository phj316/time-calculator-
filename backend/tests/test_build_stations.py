# T1 stations.json 생성 스크립트 테스트 (실제 API는 부르지 않음)
from scripts import build_stations as bs

FAKE_SEARCH = {"result": {"station": [
    {"stationName": "대화", "stationID": 101, "laneName": "수도권 3호선"},
    {"stationName": "대화동", "stationID": 999, "laneName": "수도권 3호선"},
]}}


def test_normalize_line():
    assert bs.normalize_line("수도권 3호선") == "3호선"
    assert bs.normalize_line("02호선") == "2호선"
    assert bs.normalize_line("수도권 경의중앙선") == "경의중앙선"
    assert bs.normalize_line("분당선") == "수인분당선"


def test_split_name_and_search_key():
    assert bs.split_name("총신대입구(이수)") == ("총신대입구", ["이수"])
    assert bs.search_key("홍대입구역") == "홍대입구"
    assert bs.search_key("홍대 입구") == "홍대입구"


def test_find_odsay_id_needs_exact_name_and_line():
    assert bs.find_odsay_id(FAKE_SEARCH, "대화", "3호선") == 101   # '대화동'은 고르지 않음
    assert bs.find_odsay_id(FAKE_SEARCH, "대화", "2호선") is None  # 노선이 다르면 없음
    assert bs.find_odsay_id(None, "대화", "3호선") is None         # API 실패


def test_build_groups_lines_and_keeps_screen_format(tmp_path, monkeypatch):
    src = tmp_path / "src.csv"
    src.write_text("name,line\n대화,3호선\n홍대입구,2호선\n홍대입구,공항철도\n", encoding="utf-8")
    out = tmp_path / "stations.json"
    fake = {
        "대화": FAKE_SEARCH,
        "홍대입구": {"result": {"station": [
            {"stationName": "홍대입구", "stationID": 201, "laneName": "수도권 2호선"},
        ]}},
    }
    monkeypatch.setattr(bs, "OUTPUT", out)
    monkeypatch.setattr(bs, "BACKEND_DIR", tmp_path)
    monkeypatch.setattr(bs, "search_station", lambda name, key, offline: fake.get(name))

    bs.build(src, offline=True)

    import json
    data = {s["name"]: s for s in json.loads(out.read_text(encoding="utf-8"))}
    assert data["홍대입구"]["lines"] == ["2호선", "공항철도"]          # 화면이 쓰는 형식 그대로
    assert data["홍대입구"]["odsayIds"] == {"2호선": 201, "공항철도": None}
    assert data["홍대입구"]["aliases"] == ["홍대"]
    assert data["대화"]["odsayIds"] == {"3호선": 101}
