# 그룹 방: 저장소(data/team_repo) · 정렬(logic/team_sort) · 서비스/API (team_service, main) — 임시 DB, 막차 계산은 가짜
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

import route_service
from data import team_repo
from logic.team_sort import first_wake, sort_members
from logic.time_utils import service_day_end
from main import (MemberUpdateRequest, RoomCreateRequest, RoomJoinRequest, create_room, get_room, join_room,
                  update_member)

NOW = datetime(2026, 11, 15, 21, 0)
HONGDAE = (37.5563, 126.9236)   # 홍대입구역 바로 앞


@pytest.fixture(autouse=True)
def temp_db(tmp_path):
    team_repo.set_db_path(tmp_path / "rooms.db")
    yield
    team_repo.set_db_path(team_repo.DEFAULT_DB_PATH)


@pytest.fixture
def fake_routes(monkeypatch):
    """막차 가짜: 출발역·도착역마다 첫 열차 출발 시각을 정해 둔다. 없는 조합은 NO_CONNECTING_TRAIN."""
    table = {("홍대입구", "대화"): "23:26", ("홍대입구", "수원"): "22:50", ("합정", "대화"): "23:40"}
    calls = []

    def find(dep, arr, day, buffer=0, arrive_by=None):
        calls.append((dep, arr, day))
        depart = table.get((dep, arr))
        if depart is None:
            return route_service.RouteResult(error="NO_CONNECTING_TRAIN", message="없음")
        h, m = map(int, depart.split(":"))
        arrive = f"{(h + (m + 40) // 60) % 24:02d}:{(m + 40) % 60:02d}"
        seg = {"line": "2호선", "from": dep, "to": arr, "rideMinutes": 40, "depart": depart, "arrive": arrive}
        return route_service.RouteResult(route={"segments": [seg], "transfers": []})

    monkeypatch.setattr(route_service, "find_last_route", find)
    return calls


# ---------------------------------------------------------------- 운행일 끝 / 정렬

@pytest.mark.parametrize("now, end", [
    (datetime(2026, 11, 15, 21, 0), datetime(2026, 11, 16, 4, 0)),
    (datetime(2026, 11, 16, 1, 30), datetime(2026, 11, 16, 4, 0)),
    (datetime(2026, 11, 16, 4, 0), datetime(2026, 11, 17, 4, 0)),
])
def test_service_day_end(now, end):
    assert service_day_end(now) == end


def test_sort_members_earliest_first_errors_last():
    members = [
        {"id": "a", "wakeUpMinutes": 1400, "error": None},
        {"id": "b", "wakeUpMinutes": None, "error": "NO_CONNECTING_TRAIN"},
        {"id": "c", "wakeUpMinutes": 1350, "error": None},
        {"id": "d", "wakeUpMinutes": 1350, "error": None},   # 같으면 들어온 순서
    ]
    assert [m["id"] for m in sort_members(members)] == ["c", "d", "a", "b"]
    assert first_wake(members)["id"] == "c"
    assert first_wake([{"wakeUpMinutes": None, "error": "X"}]) is None


# ---------------------------------------------------------------- 저장소

def test_repo_create_join_and_read():
    code = team_repo.create_room("홍대 포차", *HONGDAE, "홍대입구", "WEEKDAY", service_day_end(NOW), NOW)
    assert len(code) == 6 and code.isupper()
    host = team_repo.add_member(code, "민석", "대화", 5, NOW, is_host=True)
    team_repo.add_member(code.lower(), "지훈", "수원", 10, NOW)   # 소문자 코드도 같은 방
    room = team_repo.get_room(code.lower(), NOW)
    assert room["hostMemberId"] == host["memberId"]
    assert [m["nickname"] for m in room["members"]] == ["민석", "지훈"]
    assert all("token" not in m for m in room["members"])        # 토큰은 밖으로 안 나감


def test_repo_update_needs_token():
    code = team_repo.create_room("x", *HONGDAE, "홍대입구", "WEEKDAY", service_day_end(NOW), NOW)
    me = team_repo.add_member(code, "민석", "대화", 5, NOW)
    other = team_repo.add_member(code, "지훈", "수원", 5, NOW)
    with pytest.raises(team_repo.NotYourMember):
        team_repo.update_member(code, me["memberId"], other["token"], {"departure": "합정"}, NOW)
    team_repo.update_member(code, me["memberId"], me["token"], {"departure": "합정"}, NOW)
    assert team_repo.get_room(code, NOW)["members"][0]["departure"] == "합정"
    team_repo.update_member(code, me["memberId"], me["token"], {"departure": None}, NOW)  # 기본값으로
    assert team_repo.get_room(code, NOW)["members"][0]["departure"] is None
    with pytest.raises(ValueError):
        team_repo.update_member(code, me["memberId"], me["token"], {"token": "x"}, NOW)


def test_repo_room_expires_at_4am():
    code = team_repo.create_room("x", *HONGDAE, "홍대입구", "WEEKDAY", service_day_end(NOW), NOW)
    assert team_repo.get_room(code, datetime(2026, 11, 16, 3, 59))
    with pytest.raises(team_repo.RoomNotFound):
        team_repo.get_room(code, datetime(2026, 11, 16, 4, 0))
    with pytest.raises(team_repo.RoomNotFound):
        team_repo.add_member(code, "늦게옴", "대화", 5, datetime(2026, 11, 16, 5, 0))


def test_repo_unknown_room():
    with pytest.raises(team_repo.RoomNotFound):
        team_repo.get_room("ZZZZZZ", NOW)


# ---------------------------------------------------------------- API

def _create(**kw):
    base = dict(nickname="민석", arrival="대화", prepMinutes=5, lat=HONGDAE[0], lng=HONGDAE[1],
                placeLabel="홍대 포차", dayType="WEEKDAY")
    return create_room(RoomCreateRequest(**{**base, **kw}))


def test_create_room_picks_nearest_station(fake_routes):
    res = _create()
    assert res["defaultDeparture"] == "홍대입구"
    assert res["memberId"] and res["token"] and len(res["code"]) == 6


def test_room_view_members_sorted_with_results(fake_routes):
    room = _create()
    join_room(room["code"], RoomJoinRequest(nickname="지훈", arrival="수원", prepMinutes=10))
    view = get_room(room["code"], now="22:00")
    assert view["placeLabel"] == "홍대 포차" and view["defaultDeparture"] == "홍대입구"
    # 지훈(수원 22:50 − 도보 3 − 준비 10 = 22:37)이 민석(23:26 − 3 − 5 = 23:18)보다 먼저
    assert [(m["nickname"], m["wakeUpTime"]) for m in view["members"]] == [("지훈", "22:37"), ("민석", "23:18")]
    host = view["members"][1]
    assert host["isHost"] and host["departureIsDefault"] and host["walkMinutes"] == 3
    assert host["status"] == "OK" and host["lastTrain"] == "23:26"
    assert view["firstWake"]["nickname"] == "지훈"
    assert any(s["name"] == "합정" for s in view["nearbyStations"])
    assert all("token" not in m for m in view["members"])


def test_same_pair_calculated_once(fake_routes):
    room = _create()
    join_room(room["code"], RoomJoinRequest(nickname="친구", arrival="대화"))
    get_room(room["code"], now="22:00")
    assert fake_routes.count(("홍대입구", "대화", "WEEKDAY")) == 1


def test_change_own_departure(fake_routes):
    room = _create()
    update_member(room["code"], room["memberId"], MemberUpdateRequest(departure="합정"), x_member_token=room["token"])
    me = get_room(room["code"], now="22:00")["members"][0]
    assert me["departure"] == "합정" and me["departureIsDefault"] is False
    assert me["walkMinutes"] > 3              # 술자리 장소에서 합정까지 더 멀다
    assert me["lastTrain"] == "23:40"
    update_member(room["code"], room["memberId"], MemberUpdateRequest(useDefaultDeparture=True),
                  x_member_token=room["token"])
    assert get_room(room["code"], now="22:00")["members"][0]["departure"] == "홍대입구"


def test_cannot_change_others(fake_routes):
    room = _create()
    friend = join_room(room["code"], RoomJoinRequest(nickname="지훈", arrival="수원"))
    with pytest.raises(HTTPException) as e:
        update_member(room["code"], room["memberId"], MemberUpdateRequest(departure="합정"),
                      x_member_token=friend["token"])
    assert e.value.status_code == 403


def test_member_without_route_listed_last(fake_routes):
    room = _create()
    join_room(room["code"], RoomJoinRequest(nickname="먼곳", arrival="소요산"))
    view = get_room(room["code"], now="22:00")
    assert view["members"][-1]["nickname"] == "먼곳"
    assert view["members"][-1]["error"] == "NO_CONNECTING_TRAIN"


def test_same_station_is_error(fake_routes):
    room = _create(arrival="홍대입구")
    me = get_room(room["code"], now="22:00")["members"][0]
    assert me["error"] == "SAME_STATION"


@pytest.mark.parametrize("kw, code", [
    (dict(arrival="없는역"), "UNKNOWN_STATION"),
    (dict(nickname="   "), "BAD_NICKNAME"),
    (dict(nickname="열세글자가넘는아주긴닉네임"), "BAD_NICKNAME"),
])
def test_create_validation(fake_routes, kw, code):
    with pytest.raises(HTTPException) as e:
        _create(**kw)
    assert e.value.status_code == 422 and e.value.detail["code"] == code


def test_unknown_room_404(fake_routes):
    with pytest.raises(HTTPException) as e:
        get_room("ZZZZZZ", now=None)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        join_room("ZZZZZZ", RoomJoinRequest(nickname="a", arrival="대화"))
    assert e.value.status_code == 404


def test_update_without_changes_rejected(fake_routes):
    room = _create()
    with pytest.raises(HTTPException) as e:
        update_member(room["code"], room["memberId"], MemberUpdateRequest(), x_member_token=room["token"])
    assert e.value.status_code == 422


# ---------------------------------------------------------------- 시간 지난 사람 · 나 먼저 갈게

def test_sort_groups_active_failed_passed_left():
    members = [
        {"id": "left", "wakeUpMinutes": 1300, "status": "OK", "error": None, "left": True},
        {"id": "passed", "wakeUpMinutes": 1310, "status": "MISSED", "error": None, "left": False},
        {"id": "late", "wakeUpMinutes": 1400, "status": "OK", "error": None, "left": False},
        {"id": "fail", "wakeUpMinutes": None, "status": None, "error": "NO_CONNECTING_TRAIN", "left": False},
        {"id": "soon", "wakeUpMinutes": 1380, "status": "SOON", "error": None, "left": False},
    ]
    assert [m["id"] for m in sort_members(members)] == ["soon", "late", "fail", "passed", "left"]
    # 가장 먼저 일어날 사람은 남은 사람 중에서만 (먼저 간 사람·시간 지난 사람 제외)
    assert first_wake(members)["id"] == "soon"


def test_first_wake_none_when_everyone_gone():
    assert first_wake([{"wakeUpMinutes": 1300, "status": "MISSED", "error": None, "left": False},
                       {"wakeUpMinutes": 1350, "status": "OK", "error": None, "left": True}]) is None


def test_leave_and_come_back(fake_routes):
    room = _create()
    friend = join_room(room["code"], RoomJoinRequest(nickname="지훈", arrival="수원", prepMinutes=10))
    # 지훈(22:37)이 먼저인데, 먼저 가면 맨 아래로 + '가장 먼저 일어날 사람'은 민석
    update_member(room["code"], friend["memberId"], MemberUpdateRequest(left=True), x_member_token=friend["token"])
    view = get_room(room["code"], now="22:00")
    assert [(m["nickname"], m["left"]) for m in view["members"]] == [("민석", False), ("지훈", True)]
    assert view["firstWake"]["nickname"] == "민석"
    update_member(room["code"], friend["memberId"], MemberUpdateRequest(left=False), x_member_token=friend["token"])
    view = get_room(room["code"], now="22:00")
    assert view["members"][0]["nickname"] == "지훈" and view["firstWake"]["nickname"] == "지훈"


def test_arrival_check_stamp(fake_routes):
    """집 도착 확인: 도착 완료 / 도착 실패를 본인만 찍고, none으로 지울 수 있다."""
    room = _create()
    friend = join_room(room["code"], RoomJoinRequest(nickname="지훈", arrival="수원", prepMinutes=10))
    view = get_room(room["code"], now="22:00")
    assert all(m["arrivalCheck"] is None for m in view["members"])

    update_member(room["code"], friend["memberId"], MemberUpdateRequest(arrivalCheck="arrived"),
                  x_member_token=friend["token"])
    update_member(room["code"], room["memberId"], MemberUpdateRequest(arrivalCheck="failed"),
                  x_member_token=room["token"])
    checks = {m["nickname"]: m["arrivalCheck"] for m in get_room(room["code"], now="22:00")["members"]}
    assert checks == {"지훈": "arrived", "민석": "failed"}

    update_member(room["code"], friend["memberId"], MemberUpdateRequest(arrivalCheck="none"),
                  x_member_token=friend["token"])
    checks = {m["nickname"]: m["arrivalCheck"] for m in get_room(room["code"], now="22:00")["members"]}
    assert checks["지훈"] is None

    # 남의 도장은 못 찍음
    with pytest.raises(HTTPException) as e:
        update_member(room["code"], friend["memberId"], MemberUpdateRequest(arrivalCheck="arrived"),
                      x_member_token=room["token"])
    assert e.value.status_code in (403, 404)


def test_room_name_is_saved_separately_from_place(fake_routes):
    req = RoomCreateRequest(nickname="민석", arrival="대화", lat=37.5571, lng=126.9245,
                            placeLabel="홍대 삼거리포차", name="  금요일 동기 모임 ", kind="drink")
    room = create_room(req)
    view = get_room(room["code"], now="22:00")
    assert view["name"] == "금요일 동기 모임" and view["placeLabel"] == "홍대 삼거리포차"
    # 이름을 안 정하면 None (화면에서 장소 이름을 씀)
    other = create_room(RoomCreateRequest(nickname="민석", arrival="대화", lat=37.5571, lng=126.9245))
    assert get_room(other["code"], now="22:00")["name"] is None


def test_passed_member_goes_down(fake_routes):
    room = _create()
    join_room(room["code"], RoomJoinRequest(nickname="지훈", arrival="수원", prepMinutes=10))
    view = get_room(room["code"], now="22:50")      # 지훈 22:37 지남, 민석 23:18 남음
    assert [(m["nickname"], m["status"]) for m in view["members"]] == [("민석", "OK"), ("지훈", "MISSED")]
    assert view["firstWake"]["nickname"] == "민석"


def test_old_db_without_left_column_is_upgraded(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE rooms (code TEXT PRIMARY KEY, place_label TEXT NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL,
            default_departure TEXT NOT NULL, day_type TEXT NOT NULL, host_member_id TEXT,
            created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
        CREATE TABLE members (id TEXT PRIMARY KEY, room_code TEXT NOT NULL, nickname TEXT NOT NULL,
            arrival TEXT NOT NULL, departure TEXT, prep_minutes INTEGER NOT NULL, token TEXT NOT NULL,
            joined_at TEXT NOT NULL);
        INSERT INTO rooms VALUES ('OLDROM', 'x', 37.55, 126.92, '홍대입구', 'WEEKDAY', NULL,
            '2026-11-15T21:00:00', '2026-11-16T04:00:00');
        INSERT INTO members VALUES ('m1', 'OLDROM', '민석', '대화', NULL, 5, 't', '2026-11-15T21:00:00');
    """)
    conn.commit()
    conn.close()
    team_repo.set_db_path(path)
    assert team_repo.get_room("OLDROM", NOW)["members"][0]["left"] is False
    assert team_repo.get_room("OLDROM", NOW)["kind"] == "drink"  # kind 칸이 없던 예전 방은 술자리


def test_room_kind_saved_and_default(fake_routes):
    assert get_room(_create()["code"], now="22:00")["kind"] == "drink"           # 안 고르면 술자리
    assert get_room(_create(kind="cafe")["code"], now="22:00")["kind"] == "cafe"


def test_room_kind_unknown_rejected():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        RoomCreateRequest(nickname="민석", arrival="대화", lat=HONGDAE[0], lng=HONGDAE[1], kind="<script>")
