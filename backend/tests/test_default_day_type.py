# #8 입력 화면 기본 요일 API 테스트 (가짜 값 사용, 실제 공휴일 API 호출 없음)
import main
from data import timetable_repo


def test_default_day_type_returns_holiday_result(monkeypatch):
    fake = {"dayType": "HOLIDAY", "date": "2026-10-09", "holidayName": "한글날", "holidayChecked": True}
    monkeypatch.setattr(timetable_repo, "day_type_for", lambda now: fake)
    assert main.default_day_type() == fake


def test_default_day_type_route_is_registered():
    # 화면이 부르는 주소가 정적 파일 마운트에 가려지지 않고 API로 등록되어 있는지
    paths = [route.path for route in main.app.routes]
    assert "/api/default-day-type" in paths
    assert paths.index("/api/default-day-type") < paths.index("")
