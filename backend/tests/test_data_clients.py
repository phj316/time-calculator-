# timetable_repo 변환 테스트 (실제 API는 부르지 않음)
# ODsay 경로 검색(#2)은 test_odsay_client.py에서 확인한다
from data import timetable_repo


def test_timetable_time_and_line_normalizing():
    assert timetable_repo._hhmmss_to_hhmm("230800") == "23:08"
    assert timetable_repo._hhmmss_to_hhmm("241000") == "00:10"
    assert timetable_repo._same_line("서울 3호선", "3호선")
    assert not timetable_repo._same_line("서울 3호선", "경의중앙선")
    # 실제 시간표 API(2026-11-04)는 '경의중앙', ODsay는 '경의중앙선'
    assert timetable_repo._same_line("경의중앙", "경의중앙선")
    assert timetable_repo._same_line("서해선", "서해선")
    # 실제 시간표 API(2026-11-06)는 공항철도를 '공항'으로 준다
    assert timetable_repo._same_line("공항", "공항철도")
    assert not timetable_repo._same_line("공항", "김포골드라인")
    # 실제 시간표 API(2026-11-18)는 '수인분당', ODsay는 '수인.분당선'
    assert timetable_repo._same_line("수인분당", "수인.분당선")
    assert not timetable_repo._same_line("수인분당", "4호선")
    assert timetable_repo._hhmmss_to_hhmm("234830") == "23:48"  # 초 단위가 붙어 오는 경우
