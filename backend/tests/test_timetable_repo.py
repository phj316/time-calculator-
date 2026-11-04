"""#3 요일별 시간표 조회 테스트

- CSV: resources/timetable_seoul_1to9.csv.gz (실제 2026-09-01 시각표)
- ODsay 시간표·공휴일: tests/fixtures에 저장한 실제 응답 (API를 부르지 않는다)
"""
import json
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from data import timetable_repo as tr  # noqa: E402
from data.odsay_client import parse_subway_path  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def hm(minutes):
    """1468 → '24:28' (테스트 메시지 읽기용)"""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def t(text):
    """'24:28' → 1468"""
    h, m = text.split(":")
    return int(h) * 60 + int(m)


@pytest.fixture
def holiday_cache(tmp_path):
    for name in ("holiday_202610.json", "holiday_202612.json"):
        shutil.copy(FIXTURES / name, tmp_path / name)
    return tmp_path


@pytest.fixture
def odsay_cache(tmp_path):
    shutil.copy(FIXTURES / "timetable_1609_way1.json", tmp_path / "timetable_1609_way1.json")
    return tmp_path


@pytest.fixture
def route():
    raw = json.loads((FIXTURES / "subwayPath_239_310_sopt1.json").read_text(encoding="utf-8"))
    return parse_subway_path(raw)   # 홍대입구 -경의중앙선-> 대곡 -3호선-> 대화


# ================================================================ 요일·공휴일

@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 11, 3, 22, 0), "WEEKDAY"),     # 화요일
    (datetime(2026, 11, 7, 22, 0), "SATURDAY"),    # 토요일
    (datetime(2026, 11, 8, 22, 0), "HOLIDAY"),     # 일요일
    (datetime(2026, 10, 9, 22, 0), "HOLIDAY"),     # 한글날(금)
    (datetime(2026, 10, 5, 22, 0), "HOLIDAY"),     # 대체공휴일(월)
    (datetime(2026, 12, 25, 22, 0), "HOLIDAY"),    # 성탄절 — 공휴일이 한 달에 하나뿐인 응답
])
def test_요일_구분(now, expected, holiday_cache):
    assert tr.day_type_for(now, cache_dir=holiday_cache)["day_type"] == expected


def test_공휴일이면_이름도_알려줌(holiday_cache):
    res = tr.day_type_for(datetime(2026, 10, 9, 22, 0), cache_dir=holiday_cache)
    assert res["holiday_name"] == "한글날" and res["holiday_checked"] is True


def test_새벽은_전날_시간표(holiday_cache):
    # 토요일 00:30은 금요일 운행 → 평일, 한글날 다음날(토) 00:30은 한글날 운행 → 휴일
    assert tr.day_type_for(datetime(2026, 11, 7, 0, 30), cache_dir=holiday_cache)["day_type"] == "WEEKDAY"
    assert tr.day_type_for(datetime(2026, 10, 10, 0, 30), cache_dir=holiday_cache)["day_type"] == "HOLIDAY"
    assert tr.operating_date(datetime(2026, 11, 7, 3, 59)) == date(2026, 11, 6)
    assert tr.operating_date(datetime(2026, 11, 7, 4, 0)) == date(2026, 11, 7)


def test_공휴일_API_실패해도_요일로_판정(monkeypatch, tmp_path):
    monkeypatch.delenv("HOLIDAY_API_KEY", raising=False)
    monkeypatch.setattr(tr, "_holiday_key", lambda: None)
    res = tr.day_type_for(datetime(2026, 11, 7, 22, 0), cache_dir=tmp_path)
    assert res["day_type"] == "SATURDAY" and res["holiday_checked"] is False


# ================================================================ CSV (1~9호선)

def test_요일마다_다른_시간표():
    """완료 조건: WEEKDAY / SATURDAY / HOLIDAY를 넘기면 각각 다른 시간표가 반환된다."""
    last = {}
    for day in tr.DAY_TYPES:
        res = tr.csv_leg_trains("3", "대곡", "대화", day)
        last[day] = res["trains"][-1]["depart"]
    assert hm(last["WEEKDAY"]) == "24:28"
    assert hm(last["SATURDAY"]) == "23:47"
    assert hm(last["HOLIDAY"]) == "23:47"
    assert len(tr.csv_leg_trains("3", "대곡", "대화", "WEEKDAY")["trains"]) != \
        len(tr.csv_leg_trains("3", "대곡", "대화", "SATURDAY")["trains"])


def test_구파발행은_중간_종착으로_제외():
    """을지로3가 → 대화 평일: 대화행 막차 23:48 이후 열차는 모두 구파발·독립문 종착"""
    res = tr.csv_leg_trains("3", "을지로3가", "대화", "WEEKDAY")
    last = res["trains"][-1]
    assert (last["train"], hm(last["depart"]), hm(last["arrive"])) == ("3422K", "23:48", "24:41")
    assert last["terminal"] == "대화" and last["estimated"] is False

    after = [e for e in res["excluded"] if e["depart"] > last["depart"]]
    assert [(hm(e["depart"]), e["terminal"]) for e in after] == [
        ("23:57", "구파발"), ("24:07", "구파발"), ("24:19", "구파발"), ("24:36", "구파발"), ("24:52", "독립문"),
    ]
    assert all(e["reason"] == "목적지 미도달" for e in res["excluded"])
    # 반대 방향(수서·오금 쪽) 열차는 제외 목록에 넣지 않는다
    assert all(e["terminal"] not in ("수서", "오금", "도곡", "약수") for e in res["excluded"])


def test_순환선_2호선():
    res = tr.csv_leg_trains("2", "홍대입구", "을지로3가", "WEEKDAY")
    late = [x for x in res["trains"] if x["arrive"] <= t("23:44")]
    assert (late[-1]["train"], hm(late[-1]["depart"]), hm(late[-1]["arrive"])) == ("2488", "23:31", "23:44")
    # 한 바퀴 돌아가는 열차는 들어 있지 않다
    assert all(x["arrive"] - x["depart"] <= 30 for x in res["trains"])


def test_코레일_직결_구간도_CSV에_있음():
    # 4호선 안산선: 금정 → 한대앞
    res = tr.csv_leg_trains("4", "금정", "한대앞", "WEEKDAY")
    assert res["trains"] and all(x["arrive"] > x["depart"] for x in res["trains"])


def test_없는_역():
    assert tr.csv_leg_trains("3", "대곡", "강남", "WEEKDAY")["error"] == "STATION_NOT_FOUND"


# ================================================================ ODsay 시간표 (경의중앙선)

def test_경의중앙선_능곡행_제외(route, odsay_cache):
    leg = route["legs"][0]                       # 홍대입구 → 대곡, 경의중앙선
    res = tr.leg_trains(leg, "WEEKDAY", odsay_cache_dir=odsay_cache)

    assert res["ok"] and res["source"] == "ODSAY"
    last = res["trains"][-1]
    assert (hm(last["depart"]), last["terminal"], hm(last["arrive"])) == ("23:26", "문산", "23:46")
    assert last["estimated"] is True

    assert [(hm(e["depart"]), e["terminal"]) for e in res["excluded"]] == [
        ("17:22", "수색"), ("23:50", "능곡"), ("24:02", "능곡"),
    ]
    # 일산행은 대곡을 지나므로 탈 수 있는 열차
    assert any(x["terminal"] == "일산" for x in res["trains"])


def test_경의중앙선_토요일(route, odsay_cache):
    res = tr.leg_trains(route["legs"][0], "SATURDAY", odsay_cache_dir=odsay_cache)
    assert hm(res["trains"][-1]["depart"]) == "23:27"
    assert [hm(e["depart"]) for e in res["excluded"]] == ["23:54", "24:09"]


def test_3호선_구간은_CSV로(route):
    leg = route["legs"][1]                       # 대곡 → 대화, 3호선
    res = tr.leg_trains(leg, "WEEKDAY")
    assert res["source"] == "CSV"
    assert hm(res["trains"][-1]["depart"]) == "24:28"


def test_ODsay_시간표_실패는_그대로_전달(route, monkeypatch, tmp_path):
    monkeypatch.setattr(tr.odsay_client, "get_timetable",
                        lambda *a, **k: {"ok": False, "error": "TIMEOUT", "message": "5초"})
    res = tr.leg_trains(route["legs"][0], "WEEKDAY", odsay_cache_dir=tmp_path)
    assert res == {"ok": False, "error": "TIMEOUT", "message": "5초"}


def test_잘못된_요일():
    with pytest.raises(ValueError):
        tr.leg_trains({"line": "3호선", "from": "대곡", "to": "대화"}, "SUNDAY")


# ================================================================ 이름 맞추기

@pytest.mark.parametrize("name, expected", [
    ("서울역", "서울"), ("서울", "서울"), ("총신대입구(이수)", "총신대입구"), ("대화", "대화"),
])
def test_역이름_정규화(name, expected):
    assert tr.norm_station(name) == expected


@pytest.mark.parametrize("line, expected", [
    ("3호선", "3"), ("수도권 2호선", "2"), ("경의중앙선", None), ("수도권 공항철도", None),
])
def test_CSV_노선_판별(line, expected):
    assert tr.csv_line_no(line) == expected
