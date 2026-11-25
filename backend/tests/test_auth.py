# 로그인·회원가입: 아이디+비밀번호, 카카오 로그인(카카오 서버는 가짜), 로그인 상태 — 임시 DB
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException

import auth_service
from data import kakao_auth, user_repo
from main import (LoginRequest, ProfileUpdateRequest, SignupRequest, auth_me, login, logout, signup,
                  update_profile)

NOW = datetime(2026, 11, 18, 21, 0)
PHOTO = "data:image/jpeg;base64," + "QUJD" * 100


@pytest.fixture(autouse=True)
def temp_db(tmp_path):
    user_repo.set_db_path(tmp_path / "users.db")
    auth_service._fails.clear()
    auth_service._kakao_states.clear()
    yield
    user_repo.set_db_path(user_repo.DEFAULT_DB_PATH)


def _signup(**kw):
    base = dict(loginId="jihyun_01", password="막차좋아1234", nickname="지현", avatar="bus", homeStation="대화")
    return signup(SignupRequest(**{**base, **kw}))


def bearer(token):
    return "Bearer " + token


# ---------------------------------------------------------------- 가입

def test_signup_returns_token_and_profile():
    res = _signup(loginId="  JiHyun_01 ")
    assert res["token"]
    assert res["user"] == {"id": res["user"]["id"], "loginId": "jihyun_01", "nickname": "지현", "avatar": "bus",
                           "homeStation": "대화", "favorites": [], "provider": "password"}
    assert auth_me(bearer(res["token"]))["nickname"] == "지현"


def test_password_is_not_stored_as_is():
    _signup()
    _, stored = user_repo.find_by_login_id("jihyun_01")
    assert "막차좋아1234" not in stored and stored.startswith("scrypt$")


def test_duplicate_login_id_rejected():
    _signup()
    with pytest.raises(HTTPException) as e:
        _signup(nickname="다른사람")
    assert e.value.status_code == 409 and e.value.detail["code"] == "LOGIN_ID_TAKEN"


@pytest.mark.parametrize("kw, code", [
    (dict(loginId="ab"), "BAD_LOGIN_ID"),
    (dict(loginId="한글아이디"), "BAD_LOGIN_ID"),
    (dict(password="short"), "BAD_PASSWORD"),
    (dict(loginId="sameword1", password="SAMEWORD1"), "BAD_PASSWORD"),
    (dict(nickname="   "), "BAD_NICKNAME"),
    (dict(homeStation="없는역"), "UNKNOWN_STATION"),
    (dict(avatar="javascript:alert(1)"), "BAD_AVATAR"),
])
def test_signup_validation(kw, code):
    with pytest.raises(HTTPException) as e:
        _signup(**kw)
    assert e.value.status_code == 422 and e.value.detail["code"] == code


def test_avatar_is_optional():
    assert _signup(avatar="")["user"]["avatar"] == ""   # 화면에서는 닉네임 첫 글자로 보임


@pytest.mark.parametrize("kw, code", [
    (dict(homeStation=""), "HOME_STATION_REQUIRED"),
    (dict(homeStation="   "), "HOME_STATION_REQUIRED"),
])
def test_all_profile_fields_required(kw, code):
    with pytest.raises(HTTPException) as e:
        _signup(**kw)
    assert e.value.status_code == 422 and e.value.detail["code"] == code
    assert user_repo.find_by_login_id("jihyun_01") is None   # 계정이 만들어지지 않음


def test_profile_edit_cannot_clear_required_fields():
    token = _signup()["token"]
    with pytest.raises(HTTPException) as e:
        update_profile(ProfileUpdateRequest(homeStation=""), bearer(token))
    assert e.value.detail["code"] == "HOME_STATION_REQUIRED"
    assert update_profile(ProfileUpdateRequest(avatar=""), bearer(token))["avatar"] == ""   # 사진은 지워도 됨


# ---------------------------------------------------------------- 로그인 · 로그아웃

def test_login_success_and_wrong_password_same_message():
    _signup()
    assert login(LoginRequest(loginId="JIHYUN_01", password="막차좋아1234"))["user"]["nickname"] == "지현"
    with pytest.raises(HTTPException) as wrong_pw:
        login(LoginRequest(loginId="jihyun_01", password="틀린비밀번호12"))
    with pytest.raises(HTTPException) as no_user:
        login(LoginRequest(loginId="nobody_here", password="막차좋아1234"))
    # 아이디가 없는지 비밀번호가 틀렸는지 구분되지 않아야 한다
    assert wrong_pw.value.status_code == no_user.value.status_code == 401
    assert wrong_pw.value.detail == no_user.value.detail


def test_too_many_wrong_passwords_locks_for_a_while():
    _signup()
    for _ in range(auth_service.MAX_FAILS):
        with pytest.raises(auth_service.AuthError):
            auth_service.login("jihyun_01", "틀린비밀번호12", NOW)
    with pytest.raises(auth_service.AuthError) as e:   # 맞는 비밀번호여도 잠시 막힘
        auth_service.login("jihyun_01", "막차좋아1234", NOW)
    assert e.value.code == "TOO_MANY_ATTEMPTS"
    later = NOW + timedelta(minutes=auth_service.LOCK_MINUTES + 1)
    assert auth_service.login("jihyun_01", "막차좋아1234", later)["user"]["loginId"] == "jihyun_01"


def test_logout_and_bad_tokens():
    token = _signup()["token"]
    logout(bearer(token))
    for header in (bearer(token), "", "Bearer 아무거나", "Basic abc"):
        with pytest.raises(HTTPException) as e:
            auth_me(header)
        assert e.value.status_code == 401


def test_session_expires():
    token = user_repo.create_session(_signup()["user"]["id"], NOW)
    assert user_repo.user_for_token(token, NOW + timedelta(days=user_repo.SESSION_DAYS - 1))
    assert user_repo.user_for_token(token, NOW + timedelta(days=user_repo.SESSION_DAYS + 1)) is None


def test_update_profile():
    token = _signup()["token"]
    user = update_profile(ProfileUpdateRequest(nickname="지현2", avatar=PHOTO, homeStation="신도림"), bearer(token))
    assert (user["nickname"], user["avatar"], user["homeStation"]) == ("지현2", PHOTO, "신도림")
    with pytest.raises(HTTPException) as e:
        update_profile(ProfileUpdateRequest(homeStation="없는역"), bearer(token))
    assert e.value.detail["code"] == "UNKNOWN_STATION"


# ---------------------------------------------------------------- 카카오 로그인 (카카오 서버 대신 가짜)

@pytest.fixture
def fake_kakao(monkeypatch):
    monkeypatch.setattr(kakao_auth, "rest_key", lambda: "test-rest-key")
    calls = {}

    def exchange(code, redirect_uri):
        calls["exchange"] = (code, redirect_uri)
        return "kakao-access-token"

    monkeypatch.setattr(kakao_auth, "exchange_code", exchange)
    monkeypatch.setattr(kakao_auth, "fetch_profile", lambda token: {"kakaoId": "987654", "nickname": "카카오지현"})
    return calls


def _state_from(url):
    q = parse_qs(urlparse(url).query)
    assert q["client_id"] == ["test-rest-key"] and q["response_type"] == ["code"]
    return q["state"][0]


def test_kakao_first_login_creates_user_then_reuses_it(fake_kakao):
    uri = "http://localhost:8000/api/auth/kakao/callback"
    first = auth_service.kakao_finish("code1", _state_from(auth_service.kakao_start(uri, NOW)), uri, NOW)
    assert first["isNew"] and first["user"]["nickname"] == "카카오지현" and first["user"]["provider"] == "kakao"
    assert fake_kakao["exchange"] == ("code1", uri)
    again = auth_service.kakao_finish("code2", _state_from(auth_service.kakao_start(uri, NOW)), uri, NOW)
    assert not again["isNew"] and again["user"]["id"] == first["user"]["id"]


def test_kakao_state_must_match_and_be_used_once(fake_kakao):
    uri = "http://localhost:8000/api/auth/kakao/callback"
    with pytest.raises(auth_service.AuthError) as e:
        auth_service.kakao_finish("code", "위조한값", uri, NOW)
    assert e.value.code == "KAKAO_STATE"
    state = _state_from(auth_service.kakao_start(uri, NOW))
    auth_service.kakao_finish("code", state, uri, NOW)
    with pytest.raises(auth_service.AuthError):
        auth_service.kakao_finish("code", state, uri, NOW)   # 같은 값 두 번은 안 됨


def test_kakao_state_expires(fake_kakao):
    uri = "http://localhost:8000/api/auth/kakao/callback"
    state = _state_from(auth_service.kakao_start(uri, NOW))
    with pytest.raises(auth_service.AuthError) as e:
        auth_service.kakao_finish("code", state, uri, NOW + timedelta(minutes=auth_service.KAKAO_STATE_MINUTES + 1))
    assert e.value.code == "KAKAO_STATE"


def test_kakao_error_is_reported(fake_kakao, monkeypatch):
    def broken(code, uri):
        raise kakao_auth.KakaoAuthError("카카오 토큰 오류: invalid_grant")
    monkeypatch.setattr(kakao_auth, "exchange_code", broken)
    uri = "http://localhost:8000/api/auth/kakao/callback"
    with pytest.raises(auth_service.AuthError) as e:
        auth_service.kakao_finish("bad", _state_from(auth_service.kakao_start(uri, NOW)), uri, NOW)
    assert e.value.code == "KAKAO_FAILED"
