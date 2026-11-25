# 지도 탭용: 경로 구간마다 지나는 역과 실제 좌표 (역 목록 stations.json 사용, API 호출 없음)
import pytest

import route_service
from data import station_repo


@pytest.mark.parametrize("odsay, key", [
    ("수도권 공항철도", "공항철도"), ("서해선(대곡-원시)", "서해선"), ("수인.분당선", "수인분당선"), ("수도권 2호선", "2호선"),
])
def test_line_key_matches_station_list_names(odsay, key):
    assert route_service._line_key(odsay) == key


def test_stop_uses_that_lines_platform_coordinates():
    # 홍대입구는 노선마다 승강장 좌표가 다르다 → 탄 노선의 좌표를 쓴다
    coords = station_repo.get_station("홍대입구")["coords"]
    assert route_service._stop("홍대입구", "수도권 공항철도") == {"name": "홍대입구", "lat": coords["공항철도"][0], "lng": coords["공항철도"][1]}
    assert route_service._stop("홍대입구", "수도권 2호선")["lat"] == coords["2호선"][0]


def test_stop_without_coordinates():
    assert route_service._stop("없는역이름", "2호선") == {"name": "없는역이름", "lat": None, "lng": None}


# ---------------------------------------------------------------- 최단거리로 열차가 안 이어지면 최소환승 경로로 다시

def test_falls_back_to_fewest_transfers(monkeypatch):
    calls = []

    def fake(dep, arr, day, buf, arrive_by, sopt):
        calls.append(sopt)
        if sopt == 1:   # 예: GTX-A처럼 시간표가 없는 노선이 낀 최단거리 경로
            return route_service.RouteResult(error="NO_CONNECTING_TRAIN", message="없음")
        return route_service.RouteResult(route={"segments": [{"line": "3호선"}], "transfers": []})

    monkeypatch.setattr(route_service, "_find_last_route", fake)
    r = route_service.find_last_route("당곡", "대화", "WEEKDAY", 2)
    assert calls == [1, 2] and not r.error and r.route["segments"][0]["line"] == "3호선"


def test_other_errors_do_not_retry(monkeypatch):
    calls = []

    def fake(*a, sopt):
        calls.append(sopt)
        return route_service.RouteResult(error="ROUTE_FAILED", message="키 오류")

    monkeypatch.setattr(route_service, "_find_last_route", fake)
    assert route_service.find_last_route("당곡", "대화", "WEEKDAY").error == "ROUTE_FAILED"
    assert calls == [1]
