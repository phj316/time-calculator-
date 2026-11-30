# 그룹 방 (같이 보기) — main.py가 부르고, data·logic 계층을 이어 붙인다
#
# 방장이 술자리 장소(현재 위치 또는 장소 검색 좌표)로 방을 만들면, 장소에서 가장 가까운 역이 방 기본 출발역이 된다.
# 멤버는 닉네임·도착역만 넣고 들어오며, 원하면 본인 출발역만 바꿀 수 있다.
# 방을 볼 때마다 멤버별로 막차를 계산해 '먼저 일어나야 하는 사람'부터 보여 준다.
#   걷는 시간 = 술자리 장소 → 그 멤버 출발역 거리로 추정 (logic/geo.walk_minutes)
#   막차 계산 = route_service.find_last_route (단독 화면과 같은 계산, ODsay 경로는 캐시 재사용)

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import route_service
from data import station_repo, team_repo
from logic.geo import walk_minutes
from logic.reverse_calc import reverse_calc
from logic.status_judge import judge_status
from logic.team_sort import first_wake, sort_members
from logic.time_utils import service_day_end, to_hhmm, to_minutes

TRANSFER_BUFFER_MINUTES = 2   # 단독 화면과 같은 환승 여유
FALLBACK_WALK_MINUTES = 7     # 역 좌표가 없을 때
NEARBY_DEPARTURE_LIMIT = 5    # 출발역으로 고를 수 있는 술자리 근처 역 개수
NICKNAME_MAX = 12
GROUP_NAME_MAX = 20
ROOM_END_EXTRA_HOURS = 2   # 그룹은 운행일이 끝나는 새벽 4시에서 2시간 뒤, 다음 날 아침 6시에 끝난다 (모두 도착해도 6시까지는 그대로)
GROUP_ICONS = ("moon", "subway", "bus", "clock")   # 기본 그림 id. 화면(room-common.js GROUP_ICONS)과 같은 목록
# 직접 넣은 사진: 화면이 256px로 줄여 data URL(base64)로 보낸다. 형식·크기만 확인해서 그대로 저장
PHOTO_PATTERN = re.compile(r"data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}")
PHOTO_MAX_CHARS = 150_000   # 약 110KB. 256px JPEG는 보통 20~40KB


class InvalidInput(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def create_room(nickname: str, arrival: str, prep_minutes: int, lat: float, lng: float, place_label: str,
                day_type: str, now: datetime, group_name: str = "", group_icon: str = "moon",
                avatar: str = "") -> dict:
    """방을 만들고 방장을 첫 멤버로 넣는다. 반환: {"code", "memberId", "token", "defaultDeparture"}
    group_name·group_icon: 방장이 정한 그룹 이름과 사진 (이름은 비워도 됨).
    group_icon·avatar: 기본 그림 id 또는 직접 넣은 사진(data URL). avatar가 비면 화면이 닉네임 첫 글자를 보여 준다."""
    nickname = check_nickname(nickname)
    check_station(arrival)
    group_name = (group_name or "").strip()
    if len(group_name) > GROUP_NAME_MAX:
        raise InvalidInput("GROUP_NAME_TOO_LONG", f"그룹 이름은 {GROUP_NAME_MAX}자까지 쓸 수 있습니다")
    group_icon = check_picture(group_icon or "moon", "UNKNOWN_GROUP_ICON", "고를 수 없는 그룹 이미지입니다")
    avatar = check_picture(avatar, "BAD_AVATAR", "쓸 수 없는 프로필 사진입니다", allow_empty=True)
    nearest = station_repo.nearest_stations(lat, lng, limit=1)
    if not nearest:
        raise InvalidInput("NO_STATION", "근처에 역이 없습니다")
    departure = nearest[0]["name"]
    code = team_repo.create_room(place_label.strip() or "술자리", lat, lng, departure, day_type,
                                 room_end(now), now, group_name=group_name, group_icon=group_icon)
    member = team_repo.add_member(code, nickname, arrival, prep_minutes, now, is_host=True, avatar=avatar)
    return {"code": code, **member, "defaultDeparture": departure}


def join_room(code: str, nickname: str, arrival: str, prep_minutes: int, now: datetime, avatar: str = "") -> dict:
    nickname = check_nickname(nickname)
    check_station(arrival)
    avatar = check_picture(avatar, "BAD_AVATAR", "쓸 수 없는 프로필 사진입니다", allow_empty=True)
    member = team_repo.add_member(code, nickname, arrival, prep_minutes, now, avatar=avatar)
    return {"code": code.upper(), **member}


def update_member(code: str, member_id: str, token: str, changes: dict, now: datetime) -> None:
    if "nickname" in changes:
        changes["nickname"] = check_nickname(changes["nickname"])
    for key in ("arrival", "departure"):
        if changes.get(key) is not None:
            check_station(changes[key])
    if changes.get("departure") is not None:
        check_nearby_departure(team_repo.get_room(code, now), changes["departure"])
    if "avatar" in changes:
        changes["avatar"] = check_picture(changes["avatar"], "BAD_AVATAR", "쓸 수 없는 프로필 사진입니다",
                                          allow_empty=True)
    # 도착하면 출발도 한 것 / 출발을 취소하면 도착도 취소
    if changes.get("arrived") is True:
        changes.setdefault("departed", True)
    if changes.get("departed") is False:
        changes["arrived"] = False
    team_repo.update_member(code, member_id, token, changes, now)


def update_room(code: str, member_id: str, token: str, group_name: str | None, group_icon: str | None,
                now: datetime) -> None:
    """방장이 그룹 이름·사진 바꾸기. None인 항목은 그대로 둔다."""
    changes = {}
    if group_name is not None:
        name = group_name.strip()
        if len(name) > GROUP_NAME_MAX:
            raise InvalidInput("GROUP_NAME_TOO_LONG", f"그룹 이름은 {GROUP_NAME_MAX}자까지 쓸 수 있습니다")
        changes["groupName"] = name
    if group_icon is not None:
        changes["groupIcon"] = check_picture(group_icon or "moon", "UNKNOWN_GROUP_ICON", "고를 수 없는 그룹 이미지입니다")
    if not changes:
        raise InvalidInput("NO_CHANGES", "바꿀 내용이 없습니다")
    team_repo.update_room(code, member_id, token, changes, now)


def delete_by_member(code: str, member_id: str, token: str, now: datetime) -> dict:
    """'삭제하기': 방장이면 방 전체 삭제, 멤버면 방에서 나가기. 반환: {"deleted": "room" | "member"}"""
    return {"deleted": team_repo.delete_by_member(code, member_id, token, now)}


CHAT_TEXT_MAX = 500
CHAT_PHOTO_MAX_CHARS = 600_000   # 약 450KB. 화면에서 긴 변 960px JPEG로 줄여 보내면 보통 100~250KB


def send_message(code: str, member_id: str, token: str, text: str, photo: str, now: datetime) -> dict:
    """채팅 보내기: 글이나 사진 중 하나는 있어야 한다."""
    text = (text or "").strip()
    photo = (photo or "").strip()
    if len(text) > CHAT_TEXT_MAX:
        raise InvalidInput("CHAT_TOO_LONG", f"메시지는 {CHAT_TEXT_MAX}자까지입니다")
    if photo:
        if len(photo) > CHAT_PHOTO_MAX_CHARS:
            raise InvalidInput("PHOTO_TOO_BIG", "사진이 너무 커요. 다른 사진으로 해 주세요")
        if not PHOTO_PATTERN.fullmatch(photo):
            raise InvalidInput("BAD_PHOTO", "사진 파일만 보낼 수 있어요")
    if not text and not photo:
        raise InvalidInput("EMPTY_MESSAGE", "보낼 내용이 없습니다")
    return team_repo.add_message(code, member_id, token, text, photo, now)


def chat_messages(code: str, member_id: str, token: str, after: int, now: datetime) -> dict:
    return team_repo.list_messages(code, member_id, token, max(0, after), now)


def room_view(code: str, now: datetime, now_minutes: int) -> dict:
    """방 정보 + 멤버별 계산 결과(먼저 일어날 순서). now_minutes는 상태 판정용 (시연 모드면 그 시각)."""
    room = team_repo.get_room(code, now)
    members = room.pop("members")

    pairs = {(m["departure"] or room["defaultDeparture"], m["arrival"]) for m in members}
    with ThreadPoolExecutor(max_workers=4) as pool:  # 처음 보는 역 조합은 ODsay를 부르므로 동시에
        routes = dict(zip(pairs, pool.map(lambda p: _last_route(*p, room["dayType"]), pairs)))

    results = [_member_result(m, room, routes, now_minutes) for m in members]
    ordered = sort_members(results)
    first = first_wake(ordered)
    return {
        **room,
        "now": to_hhmm(now_minutes),
        "members": ordered,
        "firstWake": {"memberId": first["id"], "nickname": first["nickname"], "wakeUpTime": first["wakeUpTime"]}
                     if first else None,
        "nearbyStations": nearby_departures(room),
    }


def nearby_departures(room: dict) -> list[dict]:
    """술자리 근처 역(골라도 되는 출발역 후보). 1.5km 안 최대 5개, 근처에 역이 없으면 가장 가까운 역 하나."""
    return station_repo.nearest_stations(room["lat"], room["lng"], limit=NEARBY_DEPARTURE_LIMIT)


def check_nearby_departure(room: dict, departure: str) -> None:
    """출발역은 술자리 근처 역이나 방 기본 출발역만 고를 수 있다.
    걷는 시간을 술자리 → 출발역 거리로 계산하므로, 먼 역(예: 홍대 술자리에서 건대입구)을 고르면
    걷는 시간이 몇 시간이 되어 일어날 시각이 엉뚱하게 나온다."""
    allowed = {s["name"] for s in nearby_departures(room)} | {room["defaultDeparture"]}
    if departure not in allowed:
        raise InvalidInput("DEPARTURE_TOO_FAR", "출발역은 술자리 근처 역 중에서만 고를 수 있어요")


def room_end(now: datetime) -> datetime:
    """그룹이 저절로 끝나는 시각: 다음 날 아침 6시 (23:00 → 내일 06:00, 01:00 → 오늘 06:00)."""
    return service_day_end(now) + timedelta(hours=ROOM_END_EXTRA_HOURS)


def _last_route(departure: str, arrival: str, day_type: str):
    if departure == arrival:
        return route_service.RouteResult(error="SAME_STATION", message="출발역과 도착역이 같습니다")
    return route_service.find_last_route(departure, arrival, day_type, TRANSFER_BUFFER_MINUTES)


def _member_result(m: dict, room: dict, routes: dict, now_minutes: int) -> dict:
    departure = m["departure"] or room["defaultDeparture"]
    distance = station_repo.distance_to_station(departure, room["lat"], room["lng"])
    walk = walk_minutes(distance) if distance is not None else FALLBACK_WALK_MINUTES
    base = {
        "id": m["id"], "nickname": m["nickname"], "avatar": m["avatar"], "arrival": m["arrival"], "departure": departure,
        "departureIsDefault": departure == room["defaultDeparture"], "isHost": m["id"] == room["hostMemberId"],
        "left": m["left"], "departed": m["departed"], "arrived": m["arrived"],
        "prepMinutes": m["prepMinutes"], "walkMinutes": walk,
        "distanceM": round(distance) if distance is not None else None,
        "wakeUpTime": None, "wakeUpMinutes": None, "status": None, "error": None, "errorMessage": None,
    }
    found = routes[(departure, m["arrival"])]
    if found.error:
        return {**base, "error": found.error, "errorMessage": found.message}
    segments = found.route["segments"]
    result = reverse_calc(segments, walk, m["prepMinutes"])
    return {
        **base,
        "wakeUpTime": to_hhmm(result.wake_up_minutes),
        "wakeUpMinutes": result.wake_up_minutes,
        # 막차가 떠난 뒤에만 MISSED (그 전에는 NOW: 홈 '막차를 놓쳤어!'·택시 카드가 너무 일찍 뜨지 않게)
        "status": judge_status(result.wake_up_minutes, now_minutes,
                               train_departure_minutes=to_minutes(segments[0]["depart"])),
        "lastTrain": segments[0]["depart"],
        "arrive": segments[-1]["arrive"],
        "totalMinutes": result.total_minutes,
        "selectedRoute": found.route,
    }


def check_nickname(nickname: str) -> str:
    name = (nickname or "").strip()
    if not name:
        raise InvalidInput("BAD_NICKNAME", "닉네임을 넣어 주세요")
    if len(name) > NICKNAME_MAX:
        raise InvalidInput("BAD_NICKNAME", f"닉네임은 {NICKNAME_MAX}자까지입니다")
    return name


def check_picture(value: str, error_code: str, message: str, allow_empty: bool = False) -> str:
    """그룹·프로필 사진 값 확인: 기본 그림 id 또는 직접 넣은 사진(data URL). allow_empty면 빈 값도 됨."""
    value = (value or "").strip()
    if (allow_empty and not value) or value in GROUP_ICONS:
        return value
    if value.startswith("data:image/"):
        if len(value) > PHOTO_MAX_CHARS:
            raise InvalidInput("PHOTO_TOO_BIG", "사진이 너무 커요. 다른 사진으로 해 주세요")
        if PHOTO_PATTERN.fullmatch(value):
            return value
    raise InvalidInput(error_code, message)


def check_station(name: str) -> None:
    if not station_repo.get_station(name):
        raise InvalidInput("UNKNOWN_STATION", f"역 목록에 없는 역: {name}")
