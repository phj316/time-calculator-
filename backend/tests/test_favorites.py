# 내 프로필: 즐겨찾기 역 (이름표 + 역) 저장 (임시 DB, 외부 API 호출 없음)
import sqlite3

import pytest
from fastapi import HTTPException

import auth_service
from data import user_repo
from main import ProfileUpdateRequest, SignupRequest, auth_me, signup, update_profile


@pytest.fixture(autouse=True)
def temp_db(tmp_path):
    user_repo.set_db_path(tmp_path / "users.db")
    auth_service._fails.clear()
    yield
    user_repo.set_db_path(user_repo.DEFAULT_DB_PATH)


@pytest.fixture
def token():
    res = signup(SignupRequest(loginId="jihyun_01", password="막차좋아1234", nickname="지현", homeStation="대화"))
    return "Bearer " + res["token"]


def _save(token, favorites):
    return update_profile(ProfileUpdateRequest(favorites=favorites), token)


def test_new_account_has_no_favorites(token):
    assert auth_me(token)["favorites"] == []


def test_save_favorites_with_labels(token):
    user = _save(token, [{"station": "강남", "label": "  회사 "}, {"station": "신촌"}])
    assert user["favorites"] == [{"station": "강남", "label": "회사"}, {"station": "신촌", "label": ""}]
    assert auth_me(token)["favorites"] == user["favorites"]          # 다시 불러와도 그대로
    assert user["nickname"] == "지현" and user["homeStation"] == "대화"   # 다른 정보는 안 바뀜
    assert _save(token, [])["favorites"] == []                         # 전부 지우기


@pytest.mark.parametrize("favorites", [
    [{"station": "없는역"}],
    [{"station": "강남"}, {"station": "강남", "label": "또"}],
    [{"station": "강남", "label": "열한글자이름표입니다아"}],
    [{"station": s} for s in ["강남", "신촌", "사당", "대화", "홍대입구", "합정", "망원", "이태원", "수원"]],
])
def test_bad_favorites_are_rejected(token, favorites):
    with pytest.raises(HTTPException) as e:
        _save(token, favorites)
    assert e.value.status_code == 422
    assert auth_me(token)["favorites"] == []


def test_old_users_db_gets_favorites_column(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:   # favorites 칸이 없던 예전 users.db
        conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY, login_id TEXT UNIQUE, password_hash TEXT,"
                     " kakao_id TEXT UNIQUE, nickname TEXT NOT NULL, avatar TEXT NOT NULL DEFAULT '',"
                     " home_station TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)")
        conn.execute("INSERT INTO users VALUES ('u1', 'old_one', NULL, NULL, '예전', '', '대화', '2026-11-01T00:00')")
    user_repo.set_db_path(path)
    assert user_repo.get_user("u1")["favorites"] == []
