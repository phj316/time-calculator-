# 그룹 채팅: 글·사진 보내기, 멤버만 읽기, 끝난 그룹도 계속 채팅 (기록은 자동으로 안 지움) (임시 DB, 외부 API 호출 없음)
from datetime import datetime, timedelta

import pytest

import team_service
from data import team_repo
from logic.time_utils import service_day_end

PHOTO = "data:image/jpeg;base64," + "QUJD" * 100
NOW = datetime(2026, 11, 15, 21, 0)
HONGDAE = (37.5563, 126.9236)


@pytest.fixture(autouse=True)
def temp_db(tmp_path):
    team_repo.set_db_path(tmp_path / "rooms.db")
    yield
    team_repo.set_db_path(team_repo.DEFAULT_DB_PATH)


@pytest.fixture
def room():
    ends = service_day_end(NOW) + timedelta(hours=2)   # 다음 날 06:00
    code = team_repo.create_room("홍대 포차", *HONGDAE, "홍대입구", "WEEKDAY", ends, NOW)
    host = team_repo.add_member(code, "민석", "대화", 5, NOW, is_host=True)
    friend = team_repo.add_member(code, "하은", "사당", 5, NOW)
    return code, host, friend, ends


def _send(code, m, text="", photo="", now=NOW):
    return team_service.send_message(code, m["memberId"], m["token"], text, photo, now)


def test_send_and_read_messages(room):
    code, host, friend, _ = room
    first = _send(code, host, "  나 23시에 일어나야 돼  ")
    _send(code, friend, photo=PHOTO)
    got = team_service.chat_messages(code, friend["memberId"], friend["token"], 0, NOW)
    assert got["ended"] is False
    assert [(m["nickname"], m["text"], bool(m["photo"])) for m in got["messages"]] == [
        ("민석", "나 23시에 일어나야 돼", False), ("하은", "", True)]
    # after: 그 id보다 새 메시지만
    newer = team_service.chat_messages(code, host["memberId"], host["token"], first["id"], NOW)
    assert [m["nickname"] for m in newer["messages"]] == ["하은"]


def test_empty_too_long_or_bad_photo_is_rejected(room):
    code, host, _, _ = room
    for kw in ({"text": "   "}, {"text": "가" * 501}, {"photo": "data:text/html;base64,AAAA"}):
        with pytest.raises(team_service.InvalidInput):
            _send(code, host, **kw)


def test_only_members_with_token(room):
    code, host, friend, _ = room
    with pytest.raises(team_repo.NotYourMember):
        team_service.chat_messages(code, host["memberId"], friend["token"], 0, NOW)
    with pytest.raises(team_repo.NotYourMember):
        team_service.send_message(code, host["memberId"], "틀린토큰", "hi", "", NOW)


def test_ended_group_chat_keeps_working(room):
    code, host, friend, ends = room
    _send(code, host, "잘 들어가!")
    later = ends + timedelta(hours=1)
    # 방 기능에서는 끝난 방
    with pytest.raises(team_repo.RoomNotFound):
        team_repo.get_room(code, later)
    # 채팅은 계속 보고, 글·사진도 보낼 수 있음
    _send(code, friend, "사진 올려 줄게", now=later)
    _send(code, friend, photo=PHOTO, now=later)
    got = team_service.chat_messages(code, host["memberId"], host["token"], 0, later)
    assert got["ended"] is True
    assert [m["text"] for m in got["messages"]] == ["잘 들어가!", "사진 올려 줄게", ""] and got["messages"][2]["photo"]
    # 1년이 지나도 기록이 그대로 남아 있음 (자동 삭제 없음)
    year_later = ends + timedelta(days=365)
    kept = team_service.chat_messages(code, friend["memberId"], friend["token"], 0, year_later)
    assert len(kept["messages"]) == 3 and kept["messages"][2]["photo"]


def test_host_deleting_group_deletes_chat(room):
    code, host, friend, _ = room
    _send(code, friend, "안녕")
    team_repo.delete_by_member(code, host["memberId"], host["token"], NOW)
    with pytest.raises(team_repo.RoomNotFound):
        team_service.chat_messages(code, friend["memberId"], friend["token"], 0, NOW)
