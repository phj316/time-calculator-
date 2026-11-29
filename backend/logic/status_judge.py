# #6 상태 판정 — 로직 계층: UI·ODsay 응답 형식을 모름
#
# 현재 시각 기준으로 일어날 시각까지 남은 시간을 보고 상태를 정한다.
#   막차가 떠남    → MISSED  (화면: "오늘 막차를 놓쳤어")  ← AC-4: 막차 출발 시각이 지났으면
#   일어날 시각은 지났지만 막차는 아직 → NOW (화면: "지금 일어나!", 준비를 건너뛰고 바로 나가면 탈 수 있음)
#   딱 그 시각    → NOW
#   10분 이내 남음 → SOON
#   그 외         → OK
# 막차 출발 시각을 넘기지 않으면 예전처럼 일어날 시각이 지나면 MISSED다.
# (결과 화면 result.html도 막차가 떠날 때까지는 '지금 일어나!', 떠난 뒤에 '놓쳤어'로 같은 기준을 쓴다)
#
# 시각은 time_utils.to_minutes의 운행일 기준 분이다 (04:00 전은 전날 밤으로 보고 1440을 더함).
# 그래서 일어날 시각 23:14에 현재 00:30(1470분)이면 '지났음'으로, 현재 10:00이면 새 운행일 낮이라 OK다.

OK = "OK"
SOON = "SOON"
NOW = "NOW"
MISSED = "MISSED"

SOON_MINUTES = 10  # 일어날 시각까지 이 시간(분) 이하로 남으면 SOON


def judge_status(wake_up_minutes: int, now_minutes: int, soon_minutes: int = SOON_MINUTES,
                 train_departure_minutes: int | None = None) -> str:
    """일어날 시각(분)과 현재 시각(분)으로 OK / SOON / NOW / MISSED 를 돌려준다. 1394, 1390 → SOON
    train_departure_minutes(첫 열차 출발, 운행일 기준 분)를 주면 막차가 떠난 뒤에만 MISSED, 그 전에는 NOW."""
    if soon_minutes < 0:
        raise ValueError(f"SOON 기준 시간은 0 이상이어야 함: {soon_minutes}")

    if train_departure_minutes is not None and now_minutes >= train_departure_minutes:
        return MISSED
    remaining = wake_up_minutes - now_minutes
    if remaining < 0:
        return MISSED if train_departure_minutes is None else NOW
    if remaining == 0:
        return NOW
    if remaining <= soon_minutes:
        return SOON
    return OK
