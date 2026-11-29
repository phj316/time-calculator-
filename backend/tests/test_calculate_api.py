# /api/calculate: 도착 목표 시각(arriveBy) 처리 — 더미 시간표(useDummy)로 API를 부르지 않고 확인
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from main import CalcRequest, calculate


def _calc(**kw):
    base = dict(departure="홍대입구", arrival="대화", walkMinutes=7, bufferMinutes=5, now="22:00", useDummy=True)
    return calculate(CalcRequest(**{**base, **kw}))


def test_without_target_keeps_last_train_only():
    res = _calc()
    assert [s["depart"] for s in res["selectedRoute"]["segments"]] == ["23:08", "23:36"]
    assert res["wakeUpTime"] == "22:56"
    assert res["target"] is None


def test_target_result_alongside_last_train():
    # 대화역 23:30까지: 22:28 경의중앙선 → 22:55 3호선(23:09 도착)
    res = _calc(arriveBy="23:30")
    assert res["wakeUpTime"] == "22:56"            # 진짜 막차 결과는 그대로
    t = res["target"]
    assert t["found"] is True and t["sameAsLastTrain"] is False
    segs = t["selectedRoute"]["segments"]
    assert [(s["depart"], s["arrive"]) for s in segs] == [("22:28", "22:50"), ("22:55", "23:09")]
    assert t["wakeUpTime"] == "22:16"              # 22:28 − 7 − 5
    assert t["totalMinutes"] == 7 + 5 + 41         # 22:28 → 23:09
    assert t["status"] == "OK"


def test_target_later_than_last_train_is_same():
    t = _calc(arriveBy="01:00")["target"]
    assert t["found"] is True and t["sameAsLastTrain"] is True


def test_target_too_early_not_found():
    assert _calc(arriveBy="22:30")["target"] == {"arriveBy": "22:30", "found": False}


def test_target_status_judged_separately():
    res = _calc(arriveBy="23:30", now="22:30")
    assert res["status"] == "OK"                   # 막차 기준 22:56 일어나기
    assert res["target"]["status"] == "MISSED"     # 목표 기준 22:16은 지남


@pytest.mark.parametrize("bad", ["2340", "25:00"])
def test_bad_target_format_rejected(bad):
    with pytest.raises((ValidationError, HTTPException)):
        _calc(arriveBy=bad)


def test_status_is_now_until_last_train_departs():
    # 더미: 일어날 시각 22:56, 막차 23:08 출발 (AC-4)
    assert _calc(now="23:00")["status"] == "NOW"
    assert _calc(now="23:08")["status"] == "MISSED"
