# status_judge 테스트 — #6 완료 조건: 지났으면 MISSED, 같으면 NOW, 10분 이내 SOON, 그 외 OK
import pytest

from logic.status_judge import MISSED, NOW, OK, SOON, judge_status
from logic.time_utils import to_minutes


@pytest.mark.parametrize("now, expected", [
    ("23:15", MISSED),  # 1분 지남
    ("23:14", NOW),     # 같음
    ("23:13", SOON),    # 1분 남음
    ("23:04", SOON),    # 10분 남음 (경계값 포함)
    ("23:03", OK),      # 11분 남음
    ("21:00", OK),
])
def test_boundaries_around_wake_up(now, expected):
    assert judge_status(to_minutes("23:14"), to_minutes(now)) == expected


@pytest.mark.parametrize("wake, now, expected", [
    ("23:14", "00:30", MISSED),  # 자정 넘어 확인 → 이미 지남
    ("23:14", "03:59", MISSED),  # 새벽 4시 전까지는 같은 운행일
    ("23:14", "04:00", OK),      # 4시부터는 새 운행일 → 오늘 밤 막차 기준
    ("23:14", "10:00", OK),
    ("00:05", "23:50", OK),      # 일어날 시각이 자정 이후: 15분 남음
    ("00:05", "23:58", SOON),    # 7분 남음
    ("00:05", "00:05", NOW),
    ("00:05", "00:06", MISSED),
])
def test_across_midnight(wake, now, expected):
    assert judge_status(to_minutes(wake), to_minutes(now)) == expected


def test_custom_soon_minutes():
    assert judge_status(to_minutes("23:14"), to_minutes("23:00"), soon_minutes=15) == SOON
    assert judge_status(to_minutes("23:14"), to_minutes("23:13"), soon_minutes=0) == OK


def test_negative_soon_minutes_raises():
    with pytest.raises(ValueError):
        judge_status(1394, 1390, soon_minutes=-1)
