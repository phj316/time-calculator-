# 캘린더 알림 파일(.ics) — logic/calendar_ics.py, /api/alarm.ics
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from logic.calendar_ics import build_ics, escape_text, fold_line
from main import alarm_ics

NOW = datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc)


def _ics(**kw):
    base = dict(uid="abc@makcha", start_utc="20261115T141400Z", end_utc="20261115T142600Z",
                title="막차시계: 일어날 시간", description="홍대입구 → 대화\n23:26 경의중앙선",
                alarm_minutes_before=[10, 0], now=NOW)
    return build_ics(**{**base, **kw})


def _unfold(text):
    return text.replace("\r\n ", "")


def test_event_and_alarms():
    text = _ics()
    assert text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    body = _unfold(text)
    assert "DTSTART:20261115T141400Z\r\n" in body
    assert "DTEND:20261115T142600Z\r\n" in body
    assert "DTSTAMP:20261115T120000Z\r\n" in body
    assert "SUMMARY:막차시계: 일어날 시간\r\n" in body
    assert "DESCRIPTION:홍대입구 → 대화\\n23:26 경의중앙선\r\n" in body
    assert body.count("BEGIN:VALARM") == 2
    assert "TRIGGER:-PT10M\r\n" in body and "TRIGGER:PT0M\r\n" in body


def test_every_line_within_75_bytes():
    text = _ics(description="아주 긴 설명 " * 30)
    for line in text.split("\r\n"):
        assert len(line.encode("utf-8")) <= 75
    assert "아주 긴 설명 " * 30 in _unfold(text).replace("\\n", "\n")


@pytest.mark.parametrize("bad", ["2026-11-15T14:14", "20261115T141400", "x"])
def test_bad_time_rejected(bad):
    with pytest.raises(ValueError):
        _ics(start_utc=bad)


def test_end_before_start_rejected():
    with pytest.raises(ValueError):
        _ics(start_utc="20261115T150000Z", end_utc="20261115T140000Z")


def test_escape_and_fold():
    assert escape_text("a,b;c\\d\ne") == "a\\,b\\;c\\\\d\\ne"
    assert fold_line("a" * 80) == "a" * 75 + "\r\n " + "a" * 5
    folded = fold_line("가" * 30)   # 한글 3바이트: 25글자(75바이트) + 나머지
    assert folded.split("\r\n ")[0] == "가" * 25


def test_alarm_api_returns_calendar_file():
    res = alarm_ics(start="20261115T141400Z", end="20261115T142600Z", title="막차시계: 일어날 시간",
                    detail="홍대입구 → 대화", url="http://172.30.1.32:8000/t2-flow/result.html")
    assert res.media_type.startswith("text/calendar")
    assert "makcha-alarm.ics" in res.headers["content-disposition"]
    text = res.body.decode("utf-8")
    assert "BEGIN:VEVENT" in text and text.count("BEGIN:VALARM") == 2
    assert "URL:http://172.30.1.32:8000" in _unfold(text)


def test_alarm_api_same_event_same_uid():
    a = alarm_ics(start="20261115T141400Z", end="20261115T142600Z", title="x", detail="", url=None)
    b = alarm_ics(start="20261115T141400Z", end="20261115T142600Z", title="x", detail="", url=None)
    uid = [line for line in a.body.decode().split("\r\n") if line.startswith("UID:")]
    assert uid and uid[0] in b.body.decode()   # 두 번 추가해도 캘린더가 같은 일정으로 봄


def test_alarm_api_drops_non_http_url():
    res = alarm_ics(start="20261115T141400Z", end="20261115T142600Z", title="x", detail="", url="javascript:x")
    assert "URL:" not in res.body.decode()


def test_alarm_api_rejects_end_before_start():
    with pytest.raises(HTTPException) as e:
        alarm_ics(start="20261115T150000Z", end="20261115T140000Z", title="x", detail="", url=None)
    assert e.value.status_code == 422
