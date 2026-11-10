"""#2 ODsay 경로 검색 테스트 — 실제 API를 부르지 않고 저장한 응답(fixtures)으로 확인한다."""
import json
import sys
from pathlib import Path

import pytest
import requests

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from data import odsay_client  # noqa: E402
from data.odsay_client import find_route, parse_subway_path  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


# ---------- 완료 조건 1: 환승역과 구간(노선·출발역·도착역·소요 시간)이 담긴 경로 ----------

def test_홍대입구_대화_구간과_환승():
    route = parse_subway_path(load("subwayPath_239_310_sopt1.json"))

    assert route["ok"] is True
    assert route["start"] == "홍대입구" and route["end"] == "대화"
    assert route["total_minutes"] == 37

    first, second = route["legs"]
    assert (first["line"], first["from"], first["to"]) == ("경의중앙선", "홍대입구", "대곡")
    assert (second["line"], second["from"], second["to"]) == ("3호선", "대곡", "대화")
    assert first["direction"] == "문산" and second["direction"] == "대화"
    assert first["ride_minutes"] == 20
    assert second["ride_minutes"] == 13          # 37 - 20 - 환승 도보 4
    assert second["stations"] == ["대곡", "백석", "마두", "정발산", "주엽", "대화"]

    assert route["transfers"] == [
        {"station": "대곡", "from_line": "경의중앙선", "to_line": "3호선", "walk_minutes": 4}
    ]


def test_환승_없는_경로():
    raw = {"result": {
        "globalStartName": "합정", "globalEndName": "홍대입구", "globalTravelTime": 2,
        "driveInfoSet": {"driveInfo": [{"laneID": "2", "laneName": "2호선", "startName": "합정",
                                        "stationCount": 1, "wayCode": 1, "wayName": "홍대입구"}]},
        "stationSet": {"stations": [{"startID": 238, "startName": "합정", "endSID": 239,
                                     "endName": "홍대입구", "travelTime": 2}]},
    }}
    route = parse_subway_path(raw)
    assert route["ok"] and route["transfers"] == []
    assert route["legs"][0]["ride_minutes"] == 2


# ---------- 완료 조건 2: 실패하면 예외 대신 실패 결과 ----------

def test_API_에러_응답():
    raw = {"error": [{"code": "500", "message": "[ApiKeyAuthFailed] ApiKey authentication failed."}]}
    route = parse_subway_path(raw)
    assert route == {"ok": False, "error": "API_ERROR",
                     "message": "[500] [ApiKeyAuthFailed] ApiKey authentication failed."}


def test_경로_없음():
    assert parse_subway_path({"result": {}})["error"] == "NO_ROUTE"


def test_5초_타임아웃(monkeypatch, tmp_path):
    monkeypatch.setenv("ODSAY_API_KEY", "dummy")

    def slow(*args, **kwargs):
        assert kwargs["timeout"] == 5
        raise requests.Timeout()

    monkeypatch.setattr(odsay_client.requests, "get", slow)
    route = find_route(239, 310, cache_dir=tmp_path)
    assert route["ok"] is False and route["error"] == "TIMEOUT"


def test_네트워크_오류(monkeypatch, tmp_path):
    monkeypatch.setenv("ODSAY_API_KEY", "dummy")

    def down(*args, **kwargs):
        raise requests.ConnectionError("network down")

    monkeypatch.setattr(odsay_client.requests, "get", down)
    assert find_route(239, 310, cache_dir=tmp_path)["error"] == "API_ERROR"


# ---------- 캐시: 같은 조합은 API를 다시 부르지 않음 ----------

def test_캐시가_있으면_API를_부르지_않음(monkeypatch, tmp_path):
    (tmp_path / "subwayPath_239_310_sopt1.json").write_text(
        (FIXTURES / "subwayPath_239_310_sopt1.json").read_text(encoding="utf-8"), encoding="utf-8")

    def must_not_call(*args, **kwargs):
        pytest.fail("캐시가 있는데 API를 호출했습니다")

    monkeypatch.setattr(odsay_client.requests, "get", must_not_call)
    assert find_route(239, 310, cache_dir=tmp_path)["ok"] is True


def test_성공하면_캐시에_저장(monkeypatch, tmp_path):
    monkeypatch.setenv("ODSAY_API_KEY", "dummy")
    raw = load("subwayPath_239_310_sopt1.json")

    class Resp:
        def raise_for_status(self): pass
        def json(self): return raw

    monkeypatch.setattr(odsay_client.requests, "get", lambda *a, **k: Resp())
    assert find_route(239, 310, cache_dir=tmp_path)["ok"] is True
    assert (tmp_path / "subwayPath_239_310_sopt1.json").exists()


def test_역_검색_결과를_역이름으로_저장하고_다시_씀(monkeypatch, tmp_path):
    monkeypatch.setenv("ODSAY_API_KEY", "dummy")
    raw = {"result": {"station": [{"stationName": "대화", "stationID": 310, "laneName": "수도권 3호선"}]}}
    calls = []

    class Resp:
        def raise_for_status(self): pass
        def json(self): return raw

    monkeypatch.setattr(odsay_client.requests, "get", lambda url, params, timeout: calls.append(params) or Resp())
    assert odsay_client.search_station("대화", cache_dir=tmp_path)["raw"] == raw
    assert (tmp_path / "searchStation" / "대화.json").exists()  # scripts/build_stations.py 와 같은 저장 위치
    assert calls[0]["stationName"] == "대화" and calls[0]["CID"] == 1000

    assert odsay_client.search_station("대화", cache_dir=tmp_path)["ok"] is True
    assert len(calls) == 1  # 두 번째는 저장본
