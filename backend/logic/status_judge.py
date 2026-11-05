# #6 상태 판정 — 로직 계층: UI·ODsay 응답 형식을 모름
#
# 현재 시각 기준으로 일어날 시각까지 남은 시간을 보고 상태를 정한다.
#   지났음        → MISSED  (화면: "오늘 막차를 놓쳤습니다")
#   딱 그 시각    → NOW
#   10분 이내 남음 → SOON
#   그 외         → OK
#
# 시각은 time_utils.to_minutes의 운행일 기준 분이다 (04:00 전은 전날 밤으로 보고 1440을 더함).
# 그래서 일어날 시각 23:14에 현재 00:30(1470분)이면 '지났음'으로, 현재 10:00이면 새 운행일 낮이라 OK다.

OK = "OK"
SOON = "SOON"
NOW = "NOW"
MISSED = "MISSED"

SOON_MINUTES = 10  # 일어날 시각까지 이 시간(분) 이하로 남으면 SOON


def judge_status(wake_up_minutes: int, now_minutes: int, soon_minutes: int = SOON_MINUTES) -> str:
    """일어날 시각(분)과 현재 시각(분)으로 OK / SOON / NOW / MISSED 를 돌려준다. 1394, 1390 → SOON"""
    if soon_minutes < 0:
        raise ValueError(f"SOON 기준 시간은 0 이상이어야 함: {soon_minutes}")

    remaining = wake_up_minutes - now_minutes
    if remaining < 0:
        return MISSED
    if remaining == 0:
        return NOW
    if remaining <= soon_minutes:
        return SOON
    return OK
