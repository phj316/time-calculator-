# #1 시간 유틸 — 로직 계층: UI·ODsay 응답 형식을 모름
#
# 막차는 자정을 넘기므로 하루를 04:00에 끊는 "운행일" 기준으로 분을 센다.
# 04:00 이전 시각은 다음 날로 보고 1440분을 더한다. (00:30 → 1470분)

MINUTES_PER_DAY = 24 * 60
SERVICE_DAY_START_HOUR = 4


def to_minutes(hhmm: str) -> int:
    """'HH:MM' → 운행일 기준 분. '23:12' → 1392, '00:30' → 1470"""
    hour_str, minute_str = hhmm.strip().split(":")
    hour, minute = int(hour_str), int(minute_str)
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError(f"잘못된 시각: {hhmm!r}")
    minutes = hour * 60 + minute
    if hour < SERVICE_DAY_START_HOUR:
        minutes += MINUTES_PER_DAY
    return minutes


def to_hhmm(minutes: int) -> str:
    """분 → 화면 표시용 'HH:MM'. 1470 → '00:30'"""
    minutes %= MINUTES_PER_DAY
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def service_day_end(now):
    """지금(datetime)이 속한 운행일이 끝나는 시각 = 다음 새벽 04:00. 23:00 → 내일 04:00, 01:00 → 오늘 04:00"""
    from datetime import timedelta

    end = now.replace(hour=SERVICE_DAY_START_HOUR, minute=0, second=0, microsecond=0)
    if now.hour >= SERVICE_DAY_START_HOUR:
        end += timedelta(days=1)
    return end
