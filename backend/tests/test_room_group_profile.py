# 그룹 방: 그룹 이름·사진, 멤버 프로필 사진 저장 (임시 DB, 외부 API 호출 없음)
import sqlite3
from datetime import datetime

import pytest
from fastapi import HTTPException

from data import team_repo
from logic.time_utils import service_day_end
from main import RoomCreateRequest, RoomJoinRequest, create_room, join_room

PHOTO = "data:image/jpeg;base64," + "QUJD" * 100   # 형식만 맞춘 작은 가짜 사진

NOW = datetime(2026, 11, 15, 21, 0)
HONGDAE = (37.5563, 126.9236)


@pytest.fixture(autouse=True)
def temp_db(tmp_path):
    team_repo.set_db_path(tmp_path / "rooms.db")
    yield
    team_repo.set_db_path(team_repo.DEFAULT_DB_PATH)


def _create(**kw):
    base = dict(nickname="민석", arrival="대화", prepMinutes=5, lat=HONGDAE[0], lng=HONGDAE[1],
                placeLabel="홍대 포차", dayType="WEEKDAY")
    return create_room(RoomCreateRequest(**{**base, **kw}))


def test_group_name_and_icon_are_saved():
    res = _create(groupName="  금요일 동기 모임  ", groupIcon="bus")
    room = team_repo.get_room(res["code"], NOW)
    assert room["groupName"] == "금요일 동기 모임"   # 앞뒤 공백은 지움
    assert room["groupIcon"] == "bus"
    assert room["placeLabel"] == "홍대 포차"


def test_group_defaults_when_not_given():
    # 예전 화면처럼 그룹 정보를 안 보내도 방이 만들어지고, 이름은 비고 이미지는 달
    room = team_repo.get_room(_create()["code"], NOW)
    assert room["groupName"] == "" and room["groupIcon"] == "moon"


def test_unknown_icon_is_rejected():
    with pytest.raises(HTTPException) as e:
        _create(groupIcon="rocket")
    assert e.value.status_code == 422 and e.value.detail["code"] == "UNKNOWN_GROUP_ICON"


def test_too_long_group_name_is_rejected():
    with pytest.raises(HTTPException) as e:
        _create(groupName="가" * 21)
    assert e.value.status_code == 422 and e.value.detail["code"] == "GROUP_NAME_TOO_LONG"


def test_group_photo_and_member_avatars_are_saved():
    res = _create(groupIcon=PHOTO, avatar="bus")
    join_room(res["code"], RoomJoinRequest(nickname="지훈", arrival="대화", avatar=PHOTO))
    join_room(res["code"], RoomJoinRequest(nickname="수아", arrival="대화"))   # 사진 안 고름
    room = team_repo.get_room(res["code"], NOW)
    assert room["groupIcon"] == PHOTO
    assert [(m["nickname"], m["avatar"]) for m in room["members"]] == [("민석", "bus"), ("지훈", PHOTO), ("수아", "")]


@pytest.mark.parametrize("bad", ["data:image/gif;base64,QUJD", "data:image/jpeg;base64,<script>",
                                 "javascript:alert(1)", "https://example.com/a.jpg"])
def test_bad_pictures_are_rejected(bad):
    with pytest.raises(HTTPException) as e:
        _create(avatar=bad)
    assert e.value.detail["code"] == "BAD_AVATAR"
    with pytest.raises(HTTPException) as e:
        _create(groupIcon=bad)
    assert e.value.detail["code"] == "UNKNOWN_GROUP_ICON"


def test_too_big_photo_is_rejected():
    with pytest.raises(HTTPException) as e:
        _create(avatar="data:image/jpeg;base64," + "A" * 160_000)
    assert e.value.status_code == 422 and e.value.detail["code"] == "PHOTO_TOO_BIG"


def test_old_rooms_db_gets_group_columns(tmp_path):
    # 그룹 칸이 없던 예전 rooms.db에 있던 방도 그대로 열리고 기본값이 채워진다
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE rooms (code TEXT PRIMARY KEY, place_label TEXT NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL,
                default_departure TEXT NOT NULL, day_type TEXT NOT NULL, host_member_id TEXT,
                created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
            INSERT INTO rooms VALUES ('OLD234', '옛날 포차', 37.5, 126.9, '홍대입구', 'WEEKDAY', NULL,
                '2026-11-15T20:00:00', '2026-11-16T04:00:00');
            CREATE TABLE members (id TEXT PRIMARY KEY, room_code TEXT NOT NULL, nickname TEXT NOT NULL,
                arrival TEXT NOT NULL, departure TEXT, prep_minutes INTEGER NOT NULL, token TEXT NOT NULL,
                joined_at TEXT NOT NULL, left_at TEXT);
            INSERT INTO members VALUES ('m1', 'OLD234', '예전멤버', '대화', NULL, 5, 't', '2026-11-15T20:00:00', NULL);
        """)
    conn.close()
    team_repo.set_db_path(path)
    room = team_repo.get_room("OLD234", NOW)
    assert room["groupName"] == "" and room["groupIcon"] == "moon"
    assert room["members"][0]["avatar"] == ""
    # 새 방도 그 파일에 이어서 만들 수 있다
    code = team_repo.create_room("새 포차", *HONGDAE, "홍대입구", "WEEKDAY", service_day_end(NOW), NOW,
                                 group_name="새 모임", group_icon="clock")
    assert team_repo.get_room(code, NOW)["groupIcon"] == "clock"


# ---------------------------------------------------------------- 방 수정하기 · 삭제하기 (첫 화면 ⋯ 메뉴)

from main import MemberUpdateRequest, RoomUpdateRequest, delete_by_member, update_member, update_room


def _room_with_guest():
    host = _create(groupName="원래 이름")
    guest = join_room(host["code"], RoomJoinRequest(nickname="지훈", arrival="대화"))
    return host, guest


def test_host_can_edit_group_name_and_photo():
    host, _ = _room_with_guest()
    update_room(host["code"], RoomUpdateRequest(memberId=host["memberId"], groupName="새 이름", groupIcon=PHOTO),
                x_member_token=host["token"])
    room = team_repo.get_room(host["code"], NOW)
    assert room["groupName"] == "새 이름" and room["groupIcon"] == PHOTO


def test_guest_cannot_edit_group():
    host, guest = _room_with_guest()
    with pytest.raises(HTTPException) as e:
        update_room(host["code"], RoomUpdateRequest(memberId=guest["memberId"], groupName="내 맘대로"),
                    x_member_token=guest["token"])
    assert e.value.status_code == 403 and e.value.detail["code"] == "NOT_HOST"
    assert team_repo.get_room(host["code"], NOW)["groupName"] == "원래 이름"


def test_wrong_token_cannot_edit_group():
    host, _ = _room_with_guest()
    with pytest.raises(HTTPException) as e:
        update_room(host["code"], RoomUpdateRequest(memberId=host["memberId"], groupName="x"), x_member_token="틀림")
    assert e.value.detail["code"] == "NOT_YOUR_MEMBER"


def test_member_can_change_own_avatar():
    host, guest = _room_with_guest()
    update_member(host["code"], guest["memberId"], MemberUpdateRequest(avatar=PHOTO), x_member_token=guest["token"])
    members = {m["nickname"]: m["avatar"] for m in team_repo.get_room(host["code"], NOW)["members"]}
    assert members["지훈"] == PHOTO and members["민석"] == ""


def test_guest_delete_only_leaves_room():
    host, guest = _room_with_guest()
    assert delete_by_member(host["code"], guest["memberId"], x_member_token=guest["token"]) == {"deleted": "member"}
    assert [m["nickname"] for m in team_repo.get_room(host["code"], NOW)["members"]] == ["민석"]


def test_host_delete_removes_whole_room():
    host, _ = _room_with_guest()
    assert delete_by_member(host["code"], host["memberId"], x_member_token=host["token"]) == {"deleted": "room"}
    with pytest.raises(team_repo.RoomNotFound):
        team_repo.get_room(host["code"], NOW)


def test_delete_needs_right_token():
    host, guest = _room_with_guest()
    with pytest.raises(HTTPException) as e:
        delete_by_member(host["code"], host["memberId"], x_member_token=guest["token"])
    assert e.value.status_code == 403
    assert len(team_repo.get_room(host["code"], NOW)["members"]) == 2


# ---------------------------------------------------------------- 홈 [출발] · [도착] (다른 멤버에게 '가는 중' · '도착했어!')

def _flags(code, nickname):
    m = next(m for m in team_repo.get_room(code, NOW)["members"] if m["nickname"] == nickname)
    return m["departed"], m["arrived"]


def test_depart_then_arrive():
    host, guest = _room_with_guest()
    assert _flags(host["code"], "지훈") == (False, False)
    update_member(host["code"], guest["memberId"], MemberUpdateRequest(departed=True), x_member_token=guest["token"])
    assert _flags(host["code"], "지훈") == (True, False)
    update_member(host["code"], guest["memberId"], MemberUpdateRequest(arrived=True), x_member_token=guest["token"])
    assert _flags(host["code"], "지훈") == (True, True)
    assert _flags(host["code"], "민석") == (False, False)   # 다른 사람은 그대로


def test_arrive_sets_departed_and_cancel_departure_clears_arrival():
    host, guest = _room_with_guest()
    update_member(host["code"], guest["memberId"], MemberUpdateRequest(arrived=True), x_member_token=guest["token"])
    assert _flags(host["code"], "지훈") == (True, True)
    update_member(host["code"], guest["memberId"], MemberUpdateRequest(departed=False), x_member_token=guest["token"])
    assert _flags(host["code"], "지훈") == (False, False)


def test_only_self_can_mark_arrival():
    host, guest = _room_with_guest()
    with pytest.raises(HTTPException) as e:
        update_member(host["code"], guest["memberId"], MemberUpdateRequest(arrived=True), x_member_token=host["token"])
    assert e.value.status_code == 403
    assert _flags(host["code"], "지훈") == (False, False)


# ---------------------------------------------------------------- 그룹 종료: 모두 도착하면 / 다음 날 아침 6시

import route_service
import team_service


@pytest.fixture
def no_routes(monkeypatch):
    monkeypatch.setattr(route_service, "find_last_route",
                        lambda *a, **k: route_service.RouteResult(error="NO_CONNECTING_TRAIN", message="없음"))


def _view(code):
    return team_service.room_view(code, NOW, 21 * 60)


def test_room_stays_after_everyone_arrived(no_routes):
    # 모두 [도착]을 눌러도 그룹은 아침 6시까지 그대로 (모두 도착한 화면을 계속 볼 수 있게)
    host, guest = _room_with_guest()
    for who in (guest, host):
        update_member(host["code"], who["memberId"], MemberUpdateRequest(arrived=True), x_member_token=who["token"])
    view = _view(host["code"])
    assert "ended" not in view
    assert all(m["arrived"] for m in view["members"])
    assert team_repo.get_room(host["code"], NOW)["expiresAt"].endswith("T06:00:00")


@pytest.mark.parametrize("made, ends", [
    (datetime(2026, 11, 15, 21, 0), datetime(2026, 11, 16, 6, 0)),   # 밤 9시 모임 → 다음 날 아침 6시
    (datetime(2026, 11, 16, 1, 0), datetime(2026, 11, 16, 6, 0)),    # 새벽 1시에 만들어도 그날 아침 6시
])
def test_room_ends_next_morning_at_six(made, ends):
    assert team_service.room_end(made) == ends
    # 실제 방 만들기(지금 시각 기준)도 아침 6시에 끝나게 저장된다
    code = _create()["code"]
    assert team_repo.get_room(code, NOW)["expiresAt"].endswith("T06:00:00")
