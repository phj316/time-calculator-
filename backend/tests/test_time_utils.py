# time_utils 테스트
import pytest

from logic.time_utils import to_hhmm, to_minutes


def test_evening_time_to_minutes():
    assert to_minutes("23:12") == 1392


def test_after_midnight_counts_as_next_day():
    assert to_minutes("00:30") == 1470


def test_next_day_minutes_display_as_clock_time():
    assert to_hhmm(1470) == "00:30"


def test_round_trip():
    for hhmm in ["22:56", "23:08", "23:59", "00:00", "01:15", "05:30"]:
        assert to_hhmm(to_minutes(hhmm)) == hhmm


def test_ordering_across_midnight():
    assert to_minutes("23:50") < to_minutes("00:10")


@pytest.mark.parametrize("bad", ["24:00", "12:60", "abc", "1230"])
def test_invalid_input_raises(bad):
    with pytest.raises(ValueError):
        to_minutes(bad)
