# #3 시간표 저장소 테스트 — CSV 시간표·요일 판정 (실제 API는 부르지 않음)
# TAGO 변환 함수는 test_data_clients.py에서 확인한다
import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from data import timetable_repo as tr

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def holiday_cache(tmp_path):
    for name in ("holiday_202610.json", "holiday_202612.json"):
        shutil.copy(FIXTURES / name, tmp_path / name)
    return tmp_path


# ================================================================ 요일·공휴일

@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 11, 3, 22, 0), "WEEKDAY"),     # 화요일
    (datetime(2026, 11, 7, 22, 0), "SATURDAY"),    # 토요일
    (datetime(2026, 11, 8, 22, 0), "HOLIDAY"),     # 일요일
    (datetime(2026, 10, 9, 22, 0), "HOLIDAY"),     # 한글날(금)
    (datetime(2026, 10, 5, 22, 0), "HOLIDAY"),     # 대체공휴일(월)
    (datetime(2026, 12, 25, 22, 0), "HOLIDAY"),    # 성탄절 — 한 달에 하나뿐이라 item이 dict로 오는 응답
])
def test_요일_구분(now, expected, holiday_cache):
    assert tr.day_type_for(now, holiday_cache)["dayType"] == expected


def test_공휴일이면_이름도_알려줌(holiday_cache):
    res = tr.day_type_for(datetime(2026, 10, 9, 22, 0), holiday_cache)
    assert res == {"dayType": "HOLIDAY", "date": "2026-10-09", "holidayName": "한글날", "holidayChecked": True}


def test_새벽은_전날_시간표(holiday_cache):
    # 토요일 00:30은 금요일 운행 → 평일 / 한글날 다음날(토) 00:30은 한글날 운행 → 휴일
    assert tr.day_type_for(datetime(2026, 11, 7, 0, 30), holiday_cache)["dayType"] == "WEEKDAY"
    assert tr.day_type_for(datetime(2026, 10, 10, 0, 30), holiday_cache)["dayType"] == "HOLIDAY"
    assert str(tr.operating_date(datetime(2026, 11, 7, 3, 59))) == "2026-11-06"
    assert str(tr.operating_date(datetime(2026, 11, 7, 4, 0))) == "2026-11-07"


def test_공휴일_API_실패해도_요일로_판정(monkeypatch, tmp_path):
    def fail(*a, **k):
        raise tr.TimetableError("키 없음")

    monkeypatch.setattr(tr, "fetch_holidays", fail)
    res = tr.day_type_for(datetime(2026, 11, 7, 22, 0), tmp_path)
    assert res["dayType"] == "SATURDAY" and res["holidayChecked"] is False


# ================================================================ CSV 시간표 (1~9호선)

def last(trains, destination=None):
    return [t for t in trains if destination is None or t["destination"] == destination][-1]["depart"]


def test_요일마다_다른_시간표():
    """완료 조건: WEEKDAY / SATURDAY / HOLIDAY를 넘기면 각각 다른 시간표가 반환된다."""
    weekday = tr.get_departures_csv("3", "대곡", "대화", "WEEKDAY")
    saturday = tr.get_departures_csv("3", "대곡", "대화", "SATURDAY")
    holiday = tr.get_departures_csv("3", "대곡", "대화", "HOLIDAY")
    assert last(weekday, "대화") == "00:28"
    assert last(saturday, "대화") == "23:47"
    assert last(holiday, "대화") == "23:47"
    assert weekday != saturday


def test_형식은_TAGO와_같음():
    trains = tr.get_departures_csv("3", "을지로3가", "대화", "WEEKDAY")
    assert set(trains[0]) == {"depart", "destination"}
    assert all(len(t["depart"]) == 5 and t["depart"][2] == ":" for t in trains)


def test_중간_종착_열차도_같이_넘김():
    """구파발행은 train_filter가 '목적지 미도달'로 거를 수 있게 그대로 넘긴다. 반대 방향 열차는 넣지 않는다."""
    trains = tr.get_departures_csv("3", "을지로3가", "대화", "WEEKDAY")
    tail = [(t["depart"], t["destination"]) for t in trains[-6:]]
    assert tail == [("23:48", "대화"), ("23:57", "구파발"), ("00:07", "구파발"),
                    ("00:19", "구파발"), ("00:36", "구파발"), ("00:52", "독립문")]
    assert not any(t["destination"] in ("수서", "오금", "도곡", "약수") for t in trains)


def test_순환선_2호선_한_방향만():
    trains = tr.get_departures_csv("2", "홍대입구", "을지로3가", "WEEKDAY")
    assert ("23:31", "성수") in [(t["depart"], t["destination"]) for t in trains]
    # 홍대입구에서 외선·내선이 모두 섞이면 하루 열차 수가 두 배 가까이 된다
    both = tr._load_csv()[0][("2", "DAY", "홍대입구")]
    assert len(trains) < len([x for x in both if x[1] is not None]) * 0.7


def test_코레일_직결_구간도_CSV에_있음():
    assert tr.get_departures_csv("4", "금정", "한대앞", "WEEKDAY")


def test_CSV에_없는_역은_None():
    assert tr.get_departures_csv("3", "대곡", "강남", "WEEKDAY") is None


# ================================================================ 구간 입구: CSV 먼저, 없으면 TAGO

def test_1to9호선은_CSV(monkeypatch):
    def must_not_call(*a, **k):
        pytest.fail("CSV에 있는 구간인데 TAGO를 불렀습니다")

    monkeypatch.setattr(tr, "get_departures", must_not_call)
    trains = tr.get_leg_departures("3호선", "대곡", "대화", "WEEKDAY", "U")
    assert last(trains, "대화") == "00:28"


def test_경의중앙선은_TAGO(monkeypatch):
    calls = []
    monkeypatch.setattr(tr, "get_departures", lambda *a: calls.append(a) or [{"depart": "23:26", "destination": "문산"}])
    trains = tr.get_leg_departures("경의중앙선", "홍대입구", "대곡", "WEEKDAY", "U")
    assert calls == [("홍대입구", "경의중앙선", "WEEKDAY", "U")]
    assert trains == [{"depart": "23:26", "destination": "문산"}]


def test_CSV에_역이_없으면_TAGO(monkeypatch):
    calls = []
    monkeypatch.setattr(tr, "get_departures", lambda *a: calls.append(a) or [])
    tr.get_leg_departures("3호선", "대곡", "강남", "WEEKDAY", "D")
    assert calls == [("대곡", "3호선", "WEEKDAY", "D")]


def test_TAGO_실패는_TimetableError(monkeypatch):
    monkeypatch.setattr(tr, "_service_key", lambda: None)
    with pytest.raises(tr.TimetableError):
        tr.get_leg_departures("경의중앙선", "홍대입구", "대곡", "WEEKDAY", "U")


def test_잘못된_요일():
    with pytest.raises(ValueError):
        tr.get_leg_departures("3호선", "대곡", "대화", "SUNDAY", "U")


@pytest.mark.parametrize("line, expected", [
    ("3호선", "3"), ("서울 3호선", "3"), ("수도권 2호선", "2"), ("경의중앙선", None), ("수도권 공항철도", None),
])
def test_CSV_노선_판별(line, expected):
    assert tr._csv_line_no(line) == expected
