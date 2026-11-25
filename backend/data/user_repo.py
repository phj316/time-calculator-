# 계정 저장소 — 데이터 계층: 로그인 규칙(아이디 형식 등)은 auth_service가 정한다
#
# 회원(users)과 로그인 상태(sessions)를 SQLite 파일 하나에 저장한다 (파이썬 기본 sqlite3).
#   파일: backend/resources/users.db (git에 올리지 않음). 테스트는 set_db_path()로 임시 파일을 쓴다.
#
# 보안
#   - 비밀번호는 원문을 저장하지 않는다. 사람마다 다른 소금(salt)을 섞어 scrypt로 해시한 값만 저장한다.
#   - 로그인 토큰도 원문은 폰에만 있고, 서버에는 SHA-256 해시만 저장한다 (파일이 새어도 토큰으로 못 씀).
#   - 카카오로 가입한 계정은 비밀번호가 없다 (kakao_id로 찾는다).

import base64
import json
import hashlib
import hmac
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "resources" / "users.db"
SESSION_DAYS = 30           # 로그인 유지 기간
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1

_db_path = DEFAULT_DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    login_id      TEXT UNIQUE,          -- 아이디 (카카오 계정이면 NULL)
    password_hash TEXT,                 -- scrypt 해시 (카카오 계정이면 NULL)
    kakao_id      TEXT UNIQUE,          -- 카카오 회원번호 (아이디 계정이면 NULL)
    nickname      TEXT NOT NULL,
    avatar        TEXT NOT NULL DEFAULT '',   -- 기본 그림 id 또는 사진 data URL ('': 닉네임 첫 글자)
    home_station  TEXT NOT NULL DEFAULT '',   -- 집 근처 역 (그룹 목적지 기본값)
    favorites     TEXT NOT NULL DEFAULT '[]', -- 즐겨찾기 역 JSON: [{"station": "강남", "label": "회사"}, ...]
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
"""


class LoginIdTaken(Exception):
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
    # 예전에 만든 users.db에는 favorites 칸이 없다 → 없으면 추가
    if "favorites" not in {r["name"] for r in conn.execute("PRAGMA table_info(users)")}:
        conn.execute("ALTER TABLE users ADD COLUMN favorites TEXT NOT NULL DEFAULT '[]'")
    return conn


# ---------------------------------------------------------------- 비밀번호

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        _, n, r, p, salt, digest = stored.split("$")
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                                dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- 회원

def create_user(nickname: str, avatar: str, home_station: str, now: datetime,
                login_id: str | None = None, password: str | None = None, kakao_id: str | None = None) -> dict:
    """회원 만들기. 아이디 계정은 login_id+password, 카카오 계정은 kakao_id. 아이디가 겹치면 LoginIdTaken."""
    user_id = uuid.uuid4().hex[:16]
    password_hash = hash_password(password) if password is not None else None
    with closing(_connect()) as conn, conn:
        try:
            conn.execute(
                "INSERT INTO users (id, login_id, password_hash, kakao_id, nickname, avatar, home_station, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, login_id, password_hash, kakao_id, nickname, avatar, home_station, now.isoformat()))
        except sqlite3.IntegrityError as e:
            raise LoginIdTaken(login_id or kakao_id) from e
    return get_user(user_id)


def get_user(user_id: str) -> dict | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _public(row) if row else None


def find_by_login_id(login_id: str) -> tuple[dict, str] | None:
    """아이디로 찾기. 반환: (공개 정보, 비밀번호 해시) — 해시는 로그인 확인에만 쓴다."""
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE login_id = ?", (login_id,)).fetchone()
    return (_public(row), row["password_hash"]) if row else None


def find_by_kakao_id(kakao_id: str) -> dict | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE kakao_id = ?", (kakao_id,)).fetchone()
    return _public(row) if row else None


PROFILE_FIELDS = {"nickname": "nickname", "avatar": "avatar", "homeStation": "home_station", "favorites": "favorites"}


def update_profile(user_id: str, changes: dict) -> dict:
    unknown = set(changes) - set(PROFILE_FIELDS)
    if unknown:
        raise ValueError(f"바꿀 수 없는 항목: {sorted(unknown)}")
    with closing(_connect()) as conn, conn:
        for key, value in changes.items():
            if key == "favorites":
                value = json.dumps(value, ensure_ascii=False)
            conn.execute(f"UPDATE users SET {PROFILE_FIELDS[key]} = ? WHERE id = ?", (value, user_id))
    return get_user(user_id)


def _public(row: sqlite3.Row) -> dict:
    """화면에 돌려줄 정보 (비밀번호 해시·카카오 회원번호는 빼고)."""
    return {
        "id": row["id"], "loginId": row["login_id"], "nickname": row["nickname"], "avatar": row["avatar"],
        "homeStation": row["home_station"], "favorites": _favorites(row["favorites"]), "provider": "kakao" if row["kakao_id"] else "password",
    }


def _favorites(raw: str) -> list:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


# ---------------------------------------------------------------- 로그인 상태

def create_session(user_id: str, now: datetime) -> str:
    """로그인 토큰 만들기. 원문은 이때 한 번만 돌려주고 서버에는 해시만 저장한다."""
    token = secrets.token_urlsafe(32)
    with closing(_connect()) as conn, conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now.isoformat(),))
        conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                     (_token_hash(token), user_id, now.isoformat(), (now + timedelta(days=SESSION_DAYS)).isoformat()))
    return token


def user_for_token(token: str, now: datetime) -> dict | None:
    """토큰 → 회원. 없거나 기간이 지났으면 None."""
    if not token:
        return None
    with closing(_connect()) as conn:
        row = conn.execute("SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?",
                           (_token_hash(token), now.isoformat())).fetchone()
    return get_user(row["user_id"]) if row else None


def delete_session(token: str) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token or ""),))
