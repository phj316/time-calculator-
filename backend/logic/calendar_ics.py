# 캘린더 알림 파일(.ics) 만들기 — 로직 계층: UI·HTTP 형식을 모름
#
# 일어날 시각에 폰 캘린더 알림이 오도록 일정 하나(VEVENT)와 알림(VALARM)을 담은 iCalendar 텍스트를 만든다.
# 아이폰 사파리는 이 파일을 열면 "캘린더에 추가" 화면을 띄우고, 삼성 캘린더는 파일을 열어 저장한다.
# 시각은 UTC("20261115T141400Z")로 받아 그대로 쓴다 (기기 시간대와 상관없이 같은 순간).
#
# 형식: RFC 5545. 줄 끝은 CRLF, 75바이트가 넘는 줄은 접는다, 글자 안의 \ ; , 줄바꿈은 이스케이프.

import re
from datetime import datetime, timezone

UTC_PATTERN = re.compile(r"^\d{8}T\d{6}Z$")
PRODID = "-//makcha-clock//calendar-alarm//KO"


def build_ics(uid: str, start_utc: str, end_utc: str, title: str, description: str = "",
              alarm_minutes_before: list[int] | None = None, url: str | None = None,
              now: datetime | None = None) -> str:
    """일정 하나짜리 .ics 텍스트.

    start_utc·end_utc: "YYYYMMDDTHHMMSSZ" (UTC)
    alarm_minutes_before: 시작 몇 분 전에 알릴지. [10, 0] → 10분 전, 정시
    """
    for value in (start_utc, end_utc):
        if not UTC_PATTERN.match(value):
            raise ValueError(f"UTC 시각 형식이 아님 (예: 20261115T141400Z): {value!r}")
    if end_utc < start_utc:
        raise ValueError(f"끝이 시작보다 빠름: {start_utc} ~ {end_utc}")

    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{escape_text(uid)}",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{start_utc}",
        f"DTEND:{end_utc}",
        f"SUMMARY:{escape_text(title)}",
    ]
    if description:
        lines.append(f"DESCRIPTION:{escape_text(description)}")
    if url:
        lines.append(f"URL:{url}")
    for minutes in alarm_minutes_before or []:
        if minutes < 0:
            raise ValueError(f"알림은 시작 전(0분 이상)이어야 함: {minutes}")
        lines += [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{escape_text(title)}",
            f"TRIGGER:-PT{minutes}M" if minutes else "TRIGGER:PT0M",
            "END:VALARM",
        ]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "".join(fold_line(line) + "\r\n" for line in lines)


def escape_text(text: str) -> str:
    """iCalendar TEXT 값 이스케이프: \\ ; , 줄바꿈"""
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def fold_line(line: str, limit: int = 75) -> str:
    """75바이트(UTF-8)가 넘는 줄을 'CRLF + 공백'으로 접는다. 한글이 중간에 잘리지 않게 글자 단위로 자른다."""
    parts, current, size = [], "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        max_size = limit if not parts else limit - 1  # 이어지는 줄은 맨 앞 공백 1바이트
        if size + n > max_size:
            parts.append(current)
            current, size = "", 0
        current += ch
        size += n
    parts.append(current)
    return "\r\n ".join(parts)
