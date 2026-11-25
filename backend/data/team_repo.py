# 그룹 방 저장소 — 데이터 계층: 계산 규칙을 모름
#
# 술자리 방(rooms)과 멤버(members)를 SQLite 파일 하나에 저장한다 (설치할 것 없음, 파이썬 기본 sqlite3).
#   파일: backend/resources/rooms.db (git에 올리지 않음). 테스트는 set_db_path()로 임시 파일을 쓴다.
#
# 방은 expires_at(다음 날 아침)에 끝난다. 끝난 방은 방 기능(보기·들어가기·수정)에서는 없는 방으로 보이지만,
# 채팅을 다시 볼 수 있게 ENDED_KEEP_DAYS일 동안 남겨 두었다가 지운다 (읽거나 만들 때 지움).
# 로그인이 없으므로 멤버마다 비밀 토큰을 주고, 수정할 때 토큰이 맞아야 본인 정보만 바꿀 수 있다.

import hmac
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "resources" / "rooms.db"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 헷갈리는 0·O·1·I 제외
CODE_LENGTH = 6
ENDED_KEEP_DAYS = 30   # 끝난 방(채팅 기록 포함)을 남겨 두는 날 수 (화면의 종료된 그룹 보관 기간과 같음)
CHAT_PAGE = 200        # 채팅을 한 번에 돌려주는 최대 개수 (최근 것부터)

_db_path = DEFAULT_DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    code              TEXT PRIMARY KEY,
    place_label       TEXT NOT NULL,
    lat               REAL NOT NULL,
    lng               REAL NOT NULL,
    default_departure TEXT NOT NULL,
    day_type          TEXT NOT NULL,
    host_member_id    TEXT,
    group_name        TEXT NOT NULL DEFAULT '',   -- 방장이 정한 그룹 이름 (비우면 화면에서 장소 이름을 씀)
    group_icon        TEXT NOT NULL DEFAULT 'moon', -- 그룹 사진: 기본 그림 id(moon·subway·bus·clock) 또는 사진 data URL
    created_at        TEXT NOT NULL,
    expires_at        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    id           TEXT PRIMARY KEY,
    room_code    TEXT NOT NULL REFERENCES rooms(code) ON DELETE CASCADE,
    nickname     TEXT NOT NULL,
    avatar       TEXT NOT NULL DEFAULT '',   -- 프로필 사진: 기본 그림 id 또는 사진 data URL. 비면 닉네임 첫 글자
    arrival      TEXT NOT NULL,
    departure    TEXT,               -- NULL이면 방 기본 출발역
    prep_minutes INTEGER NOT NULL,
    token        TEXT NOT NULL,
    joined_at    TEXT NOT NULL,
    left_at      TEXT,               -- '나 먼저 갈게'를 누른 시각. NULL이면 아직 술자리에 있음
    departed_at  TEXT,               -- 홈 [출발]을 누른 시각 (자리에서 일어나 가는 중). NULL이면 아직
    arrived_at   TEXT                -- 홈 [도착]을 누른 시각 (집에 도착). NULL이면 아직
);
CREATE INDEX IF NOT EXISTS members_room ON members(room_code);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    room_code  TEXT NOT NULL REFERENCES rooms(code) ON DELETE CASCADE,
    member_id  TEXT NOT NULL,        -- 보낸 멤버 (방에서 나가도 메시지는 남음)
    nickname   TEXT NOT NULL,        -- 보낼 때 닉네임 (나간 멤버도 이름이 보이게)
    text       TEXT NOT NULL DEFAULT '',
    photo      TEXT NOT NULL DEFAULT '',   -- 사진 data URL (없으면 '')
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_room ON messages(room_code, id);
"""


class RoomNotFound(Exception):
    pass


class NotYourMember(Exception):
    pass


class RoomEnded(Exception):
    """끝난 방에 채팅을 보내려 할 때 (끝난 방 채팅은 보기만 된다)."""
    pass


class NotHost(Exception):
    """방장만 할 수 있는 일(그룹 정보 수정)을 다른 멤버가 하려 할 때."""
    pass


def set_db_path(path: str | Path) -> None:
    """저장 파일 바꾸기 (테스트용)."""
    global _db_path
    _db_path = Path(path)


def _connect() -> sqlite3.Connection:
    _db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_db_path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    # 예전에 만든 rooms.db에는 left_at 칸이 없다 → 있으면 그대로, 없으면 추가
    member_cols = {r["name"] for r in conn.execute("PRAGMA table_info(members)")}
    if "left_at" not in member_cols:
        conn.execute("ALTER TABLE members ADD COLUMN left_at TEXT")
    if "avatar" not in member_cols:
        conn.execute("ALTER TABLE members ADD COLUMN avatar TEXT NOT NULL DEFAULT ''")
    for col in ("departed_at", "arrived_at"):   # 출발·도착 표시도 예전 rooms.db에는 없다
        if col not in member_cols:
            conn.execute(f"ALTER TABLE members ADD COLUMN {col} TEXT")
    # 그룹 이름·이미지도 예전 rooms.db에는 없다 → 같은 방식으로 추가
    room_cols = {r["name"] for r in conn.execute("PRAGMA table_info(rooms)")}
    if "group_name" not in room_cols:
        conn.execute("ALTER TABLE rooms ADD COLUMN group_name TEXT NOT NULL DEFAULT ''")
    if "group_icon" not in room_cols:
        conn.execute("ALTER TABLE rooms ADD COLUMN group_icon TEXT NOT NULL DEFAULT 'moon'")
    return conn


def create_room(place_label: str, lat: float, lng: float, default_departure: str, day_type: str,
                expires_at: datetime, now: datetime, group_name: str = "", group_icon: str = "moon") -> str:
    """방을 만들고 방 코드(예: K7Q2MD)를 돌려준다."""
    with closing(_connect()) as conn, conn:
        _purge_expired(conn, now)
        for _ in range(20):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            try:
                conn.execute(
                    "INSERT INTO rooms (code, place_label, lat, lng, default_departure, day_type, group_name, group_icon,"
                    " created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (code, place_label, lat, lng, default_departure, day_type, group_name, group_icon,
                     now.isoformat(), expires_at.isoformat()))
                return code
            except sqlite3.IntegrityError:
                continue  # 코드가 겹치면 다시
    raise RuntimeError("방 코드를 만들지 못했습니다")


def add_member(code: str, nickname: str, arrival: str, prep_minutes: int, now: datetime,
               is_host: bool = False, avatar: str = "") -> dict:
    """멤버 추가. 반환: {"memberId", "token"} (토큰은 이때 한 번만 알려 준다)."""
    member_id, token = uuid.uuid4().hex[:12], secrets.token_urlsafe(24)
    with closing(_connect()) as conn, conn:
        code = _require_room(conn, code, now)["code"]  # 소문자로 입력해도 같은 방
        conn.execute(
            "INSERT INTO members (id, room_code, nickname, avatar, arrival, departure, prep_minutes, token, joined_at)"
            " VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?)",
            (member_id, code, nickname, avatar, arrival, prep_minutes, token, now.isoformat()))
        if is_host:
            conn.execute("UPDATE rooms SET host_member_id = ? WHERE code = ?", (member_id, code))
    return {"memberId": member_id, "token": token}


def get_room(code: str, now: datetime) -> dict:
    """방 + 멤버 목록 (가입 순서). 토큰은 넣지 않는다. 없거나 지난 방이면 RoomNotFound."""
    with closing(_connect()) as conn, conn:
        room = _require_room(conn, code, now)
        rows = conn.execute(
            "SELECT id, nickname, avatar, arrival, departure, prep_minutes, joined_at, left_at, departed_at, arrived_at"
            " FROM members"
            " WHERE room_code = ? ORDER BY joined_at, rowid", (room["code"],)).fetchall()
    return {
        "code": room["code"],
        "placeLabel": room["place_label"],
        "groupName": room["group_name"],
        "groupIcon": room["group_icon"],
        "lat": room["lat"],
        "lng": room["lng"],
        "defaultDeparture": room["default_departure"],
        "dayType": room["day_type"],
        "hostMemberId": room["host_member_id"],
        "createdAt": room["created_at"],
        "expiresAt": room["expires_at"],
        "members": [{
            "id": r["id"], "nickname": r["nickname"], "avatar": r["avatar"], "arrival": r["arrival"],
            "departure": r["departure"],
            "prepMinutes": r["prep_minutes"], "joinedAt": r["joined_at"], "left": r["left_at"] is not None,
            "departed": r["departed_at"] is not None, "arrived": r["arrived_at"] is not None,
        } for r in rows],
    }


UPDATABLE = {"nickname": "nickname", "arrival": "arrival", "departure": "departure", "prepMinutes": "prep_minutes",
             "left": "left_at", "avatar": "avatar", "departed": "departed_at", "arrived": "arrived_at"}


def update_member(code: str, member_id: str, token: str, changes: dict, now: datetime) -> None:
    """본인 정보 수정. changes 키: nickname, arrival, departure(None이면 방 기본값으로), prepMinutes,
    left(True: 나 먼저 갈게 / False: 다시 있을래). 토큰이 틀리거나 다른 방 멤버면 NotYourMember."""
    # 켜고 끄는 표시(먼저 감·출발·도착)는 True면 지금 시각, False면 지우기
    changes = {k: (now.isoformat() if v else None) if k in ("left", "departed", "arrived") else v
               for k, v in changes.items()}
    unknown = set(changes) - set(UPDATABLE)
    if unknown:
        raise ValueError(f"바꿀 수 없는 항목: {sorted(unknown)}")
    with closing(_connect()) as conn, conn:
        code = _require_room(conn, code, now)["code"]
        _check_member(conn, code, member_id, token)
        for key, value in changes.items():
            conn.execute(f"UPDATE members SET {UPDATABLE[key]} = ? WHERE id = ?", (value, member_id))


ROOM_UPDATABLE = {"groupName": "group_name", "groupIcon": "group_icon"}


def update_room(code: str, member_id: str, token: str, changes: dict, now: datetime) -> None:
    """그룹 이름·사진 수정. 방장(토큰 확인)만 된다. 다른 멤버면 NotHost, 토큰이 틀리면 NotYourMember."""
    unknown = set(changes) - set(ROOM_UPDATABLE)
    if unknown:
        raise ValueError(f"바꿀 수 없는 항목: {sorted(unknown)}")
    with closing(_connect()) as conn, conn:
        room = _require_room(conn, code, now)
        _check_member(conn, room["code"], member_id, token)
        if room["host_member_id"] != member_id:
            raise NotHost(member_id)
        for key, value in changes.items():
            conn.execute(f"UPDATE rooms SET {ROOM_UPDATABLE[key]} = ? WHERE code = ?", (value, room["code"]))


def delete_by_member(code: str, member_id: str, token: str, now: datetime) -> str:
    """'삭제하기': 방장이면 방 전체를 지우고 "room", 다른 멤버면 그 멤버만 방에서 빼고 "member"를 돌려준다."""
    with closing(_connect()) as conn, conn:
        room = _require_room(conn, code, now)
        _check_member(conn, room["code"], member_id, token)
        if room["host_member_id"] == member_id:
            conn.execute("DELETE FROM members WHERE room_code = ?", (room["code"],))
            conn.execute("DELETE FROM rooms WHERE code = ?", (room["code"],))
            return "room"
        conn.execute("DELETE FROM members WHERE id = ?", (member_id,))
        return "member"


def _check_member(conn: sqlite3.Connection, code: str, member_id: str, token: str) -> None:
    """이 방의 멤버이고 토큰이 맞는지. 아니면 NotYourMember."""
    row = conn.execute("SELECT token FROM members WHERE id = ? AND room_code = ?", (member_id, code)).fetchone()
    # 바이트로 비교: 문자열끼리 비교하면 한글 같은 글자가 섞인 토큰에서 TypeError(500)가 난다
    if row is None or not hmac.compare_digest(row["token"].encode(), (token or "").encode()):
        raise NotYourMember(member_id)


# ---------------------------------------------------------------- 채팅
def add_message(code: str, member_id: str, token: str, text: str, photo: str, now: datetime) -> dict:
    """채팅 보내기 (그 방 멤버만, 진행 중인 방만). 반환: 저장한 메시지."""
    with closing(_connect()) as conn, conn:
        room = _require_room(conn, code, now, allow_ended=True)
        _check_member(conn, room["code"], member_id, token)
        if room["expires_at"] <= now.isoformat():
            raise RoomEnded(code)
        nickname = conn.execute("SELECT nickname FROM members WHERE id = ?", (member_id,)).fetchone()["nickname"]
        cur = conn.execute(
            "INSERT INTO messages (room_code, member_id, nickname, text, photo, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (room["code"], member_id, nickname, text, photo, now.isoformat()))
        row = conn.execute(_MESSAGE_SELECT + " WHERE m.id = ?", (cur.lastrowid,)).fetchone()
    return _message(row)


def list_messages(code: str, member_id: str, token: str, after: int, now: datetime) -> dict:
    """채팅 읽기 (그 방 멤버만). 끝난 방도 ENDED_KEEP_DAYS 동안은 읽을 수 있다.
    after: 이 id보다 새 메시지만 (0이면 최근 CHAT_PAGE개). 반환: {"messages": [...], "ended": bool}"""
    with closing(_connect()) as conn, conn:
        room = _require_room(conn, code, now, allow_ended=True)
        _check_member(conn, room["code"], member_id, token)
        rows = conn.execute(_MESSAGE_SELECT + " WHERE m.room_code = ? AND m.id > ? ORDER BY m.id DESC LIMIT ?",
                            (room["code"], after, CHAT_PAGE)).fetchall()
    return {"messages": [_message(r) for r in reversed(rows)], "ended": room["expires_at"] <= now.isoformat()}


# 프로필 사진은 지금 멤버 정보에서 가져온다 (나간 멤버면 빈 값 → 닉네임 첫 글자)
_MESSAGE_SELECT = ("SELECT m.id, m.member_id, m.nickname, m.text, m.photo, m.created_at, COALESCE(u.avatar, '') AS avatar"
                   " FROM messages m LEFT JOIN members u ON u.id = m.member_id")


def _message(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "memberId": r["member_id"], "nickname": r["nickname"], "avatar": r["avatar"],
            "text": r["text"], "photo": r["photo"], "createdAt": r["created_at"]}


def _require_room(conn: sqlite3.Connection, code: str, now: datetime, allow_ended: bool = False) -> sqlite3.Row:
    """방 찾기. 없거나 끝난 방이면 RoomNotFound (allow_ended면 끝난 방도 돌려줌: 채팅 다시 보기용)."""
    _purge_expired(conn, now)
    room = conn.execute("SELECT * FROM rooms WHERE code = ?", ((code or "").upper(),)).fetchone()
    if room is None or (not allow_ended and room["expires_at"] <= now.isoformat()):
        raise RoomNotFound(code)
    return room


def _purge_expired(conn: sqlite3.Connection, now: datetime) -> None:
    """끝난 지 ENDED_KEEP_DAYS일이 지난 방을 지운다 (멤버·채팅도 같이 지워짐)."""
    cutoff = (now - timedelta(days=ENDED_KEEP_DAYS)).isoformat()
    conn.execute("DELETE FROM rooms WHERE expires_at <= ?", (cutoff,))
