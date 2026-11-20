# 시간표 API(TAGO)와 ODsay의 노선·역 이름 표기 차이 (실제 응답에서 확인한 이름, API 호출 없음)
import pytest

from data import timetable_repo as tr


@pytest.mark.parametrize("tago, odsay", [
    ("서해선", "서해선(대곡-원시)"),     # ODsay는 괄호로 구간을 붙인다
    ("수인분당", "수인.분당선"),         # ODsay는 가운데 점
    ("수인분당", "수인·분당선"),
    ("경의중앙", "경의중앙선"),
    ("공항", "공항철도"),
    ("서울 3호선", "3호선"),
])
def test_same_line_ignores_notation(tago, odsay):
    assert tr._same_line(tago, odsay)


@pytest.mark.parametrize("tago, odsay", [
    ("서해선", "수인.분당선"),
    ("김포골드라인", "공항철도"),
    ("3호선", "4호선"),
])
def test_different_lines_stay_different(tago, odsay):
    assert not tr._same_line(tago, odsay)


@pytest.mark.parametrize("tago, name", [
    ("김포공항역", "김포공항"),   # 서해선 김포공항만 '역'이 붙어 온다
    ("김포공항", "김포공항"),
    ("서울역", "서울역"),
])
def test_same_station_ignores_trailing_station_word(tago, name):
    assert tr._same_station(tago, name)


def test_different_stations_stay_different():
    assert not tr._same_station("김포공항역", "김포")
    assert not tr._same_station("사리", "사당")


def test_find_station_id_with_tago_names(monkeypatch):
    # 실제 '김포공항' 검색 응답 모양 그대로: 서해선만 이름에 '역'이 붙어 있다
    items = [{"subwayStationId": "A", "subwayStationName": "김포공항", "subwayRouteName": "공항"},
             {"subwayStationId": "B", "subwayStationName": "김포공항", "subwayRouteName": "김포골드라인"},
             {"subwayStationId": "C", "subwayStationName": "김포공항역", "subwayRouteName": "서해선"},
             {"subwayStationId": "D", "subwayStationName": "김포공항", "subwayRouteName": "5호선"}]
    monkeypatch.setattr(tr, "_call", lambda op, **p: items)
    assert tr._find_station_id("김포공항", "서해선(대곡-원시)") == "C"
    assert tr._find_station_id("김포공항", "공항철도") == "A"
    assert tr._find_station_id("김포공항", "5호선") == "D"
