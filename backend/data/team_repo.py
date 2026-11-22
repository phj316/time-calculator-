# 그룹 방 저장소 — 데이터 계층: 계산 규칙을 모름
#
# 술자리 방(rooms)과 멤버(members)를 SQLite 파일 하나에 저장한다 (설치할 것 없음, 파이썬 기본 sqlite3).
#   파일: backend/resources/rooms.db (git에 올리지 않음). 테스트는 set_db_path()로 임시 파일을 쓴다.
#
# 방은 운행일이 끝나는 다음 새벽 04:00(expires_at)에 사라진다. 읽거나 만들 때 지난 방을 지운다.
# 로그인이 없으므로 멤버마다 비밀 토큰을 주고, 수정할 때 토큰이 맞아야 본인 정보만 바꿀 수 있다.

import hmac
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "resources" / "rooms.db"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 헷갈리는 0·O·1·I 제외
CODE_LENGTH = 6

_db_path = DEFAULT_DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    code              TEXT PRIMARY KEY,
    place_label       TEXT NOT NULL,
    kind              TEXT NOT NULL DEFAULT 'drink',  -- 모임 종류 (drink, meal, cafe …). 이모티콘은 화면에서 붙임
    name              TEXT,             -- 모임 이름 (방장이 정함). 없으면 화면에서 장소 이름을 씀
    lat               REAL NOT NULL,
    lng               REAL NOT NULL,
    default_departure TEXT NOT NULL,
    day_type          TEXT NOT NULL,
    host_member_id    TEXT,
    created_at        TEXT NOT NULL,
    expires_at        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    id           TEXT PRIMARY KEY,
    room_code    TEXT NOT NULL REFERENCES rooms(code) ON DELETE CASCADE,
    nickname     TEXT NOT NULL,
    arrival      TEXT NOT NULL,
    departure    TEXT,               -- NULL이면 방 기본 출발역
    prep_minutes INTEGER NOT NULL,
    token        TEXT NOT NULL,
    joined_at    TEXT NOT NULL,
    left_at      TEXT,               -- '나 먼저 갈게'를 누른 시각. NULL이면 아직 술자리에 있음
    arrival_check TEXT               -- 집 도착 확인: 'arrived'(도착 완료) / 'failed'(도착 실패) / NULL(아직)
);
CREATE INDEX IF NOT EXISTS members_room ON members(room_code);
"""


class RoomNotFound(Exception):
    pass


class NotYourMember(Exception):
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
    if "left_at" not in {r["name"] for r in conn.execute("PRAGMA table_info(members)")}:
        conn.execute("ALTER TABLE members ADD COLUMN left_at TEXT")
    # 예전 rooms.db에는 arrival_check(도착 확인) 칸이 없다 → 없으면 추가
    if "arrival_check" not in {r["name"] for r in conn.execute("PRAGMA table_info(members)")}:
        conn.execute("ALTER TABLE members ADD COLUMN arrival_check TEXT")
    # 예전 rooms.db에는 name(모임 이름) 칸이 없다 → 없으면 추가
    if "name" not in {r["name"] for r in conn.execute("PRAGMA table_info(rooms)")}:
        conn.execute("ALTER TABLE rooms ADD COLUMN name TEXT")
    # 예전 rooms.db에는 kind(모임 종류) 칸이 없다 → 없으면 추가 (예전 방은 모두 술자리)
    if "kind" not in {r["name"] for r in conn.execute("PRAGMA table_info(rooms)")}:
        conn.execute("ALTER TABLE rooms ADD COLUMN kind TEXT NOT NULL DEFAULT 'drink'")
    return conn


def create_room(place_label: str, lat: float, lng: float, default_departure: str, day_type: str,
                expires_at: datetime, now: datetime, kind: str = "drink", name: str | None = None) -> str:
    """방을 만들고 방 코드(예: K7Q2MD)를 돌려준다."""
    with closing(_connect()) as conn, conn:
        _purge_expired(conn, now)
        for _ in range(20):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            try:
                conn.execute(
                    "INSERT INTO rooms (code, place_label, name, kind, lat, lng, default_departure, day_type, created_at, expires_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (code, place_label, name, kind, lat, lng, default_departure, day_type, now.isoformat(),
                     expires_at.isoformat()))
                return code
            except sqlite3.IntegrityError:
                continue  # 코드가 겹치면 다시
    raise RuntimeError("방 코드를 만들지 못했습니다")


def add_member(code: str, nickname: str, arrival: str, prep_minutes: int, now: datetime,
               is_host: bool = False) -> dict:
    """멤버 추가. 반환: {"memberId", "token"} (토큰은 이때 한 번만 알려 준다)."""
    member_id, token = uuid.uuid4().hex[:12], secrets.token_urlsafe(24)
    with closing(_connect()) as conn, conn:
        code = _require_room(conn, code, now)["code"]  # 소문자로 입력해도 같은 방
        conn.execute(
            "INSERT INTO members (id, room_code, nickname, arrival, departure, prep_minutes, token, joined_at)"
            " VALUES (?, ?, ?, ?, NULL, ?, ?, ?)",
            (member_id, code, nickname, arrival, prep_minutes, token, now.isoformat()))
        if is_host:
            conn.execute("UPDATE rooms SET host_member_id = ? WHERE code = ?", (member_id, code))
    return {"memberId": member_id, "token": token}


def get_room(code: str, now: datetime) -> dict:
    """방 + 멤버 목록 (가입 순서). 토큰은 넣지 않는다. 없거나 지난 방이면 RoomNotFound."""
    with closing(_connect()) as conn, conn:
        room = _require_room(conn, code, now)
        rows = conn.execute(
            "SELECT id, nickname, arrival, departure, prep_minutes, joined_at, left_at, arrival_check FROM members"
            " WHERE room_code = ? ORDER BY joined_at, rowid", (room["code"],)).fetchall()
    return {
        "code": room["code"],
        "placeLabel": room["place_label"],
        "name": room["name"],
        "kind": room["kind"],
        "lat": room["lat"],
        "lng": room["lng"],
        "defaultDeparture": room["default_departure"],
        "dayType": room["day_type"],
        "hostMemberId": room["host_member_id"],
        "createdAt": room["created_at"],
        "expiresAt": room["expires_at"],
        "members": [{
            "id": r["id"], "nickname": r["nickname"], "arrival": r["arrival"], "departure": r["departure"],
            "prepMinutes": r["prep_minutes"], "joinedAt": r["joined_at"], "left": r["left_at"] is not None,
            "arrivalCheck": r["arrival_check"],
        } for r in rows],
    }


UPDATABLE = {"nickname": "nickname", "arrival": "arrival", "departure": "departure", "prepMinutes": "prep_minutes",
             "left": "left_at", "arrivalCheck": "arrival_check"}


def update_member(code: str, member_id: str, token: str, changes: dict, now: datetime) -> None:
    """본인 정보 수정. changes 키: nickname, arrival, departure(None이면 방 기본값으로), prepMinutes,
    left(True: 나 먼저 갈게 / False: 다시 있을래), arrivalCheck('arrived' / 'failed' / None: 지우기).
    토큰이 틀리거나 다른 방 멤버면 NotYourMember."""
    if "left" in changes:
        changes = {**changes, "left": now.isoformat() if changes["left"] else None}
    unknown = set(changes) - set(UPDATABLE)
    if unknown:
        raise ValueError(f"바꿀 수 없는 항목: {sorted(unknown)}")
    with closing(_connect()) as conn, conn:
        code = _require_room(conn, code, now)["code"]
        row = conn.execute("SELECT token FROM members WHERE id = ? AND room_code = ?", (member_id, code)).fetchone()
        if row is None or not hmac.compare_digest(row["token"], token or ""):
            raise NotYourMember(member_id)
        for key, value in changes.items():
            conn.execute(f"UPDATE members SET {UPDATABLE[key]} = ? WHERE id = ?", (value, member_id))


def _require_room(conn: sqlite3.Connection, code: str, now: datetime) -> sqlite3.Row:
    _purge_expired(conn, now)
    room = conn.execute("SELECT * FROM rooms WHERE code = ?", ((code or "").upper(),)).fetchone()
    if room is None:
        raise RoomNotFound(code)
    return room


def _purge_expired(conn: sqlite3.Connection, now: datetime) -> None:
    conn.execute("DELETE FROM rooms WHERE expires_at <= ?", (now.isoformat(),))
