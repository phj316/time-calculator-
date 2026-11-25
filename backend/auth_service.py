# 로그인·회원가입 — main.py가 부르고, data(user_repo, kakao_auth)·team_service 검사 규칙을 이어 붙인다
#
# 계정은 두 종류: 아이디+비밀번호 / 카카오 로그인. 가입할 때 닉네임·프로필 사진·집 근처 역을 받아
# 그룹을 만들거나 들어갈 때 자동으로 채운다. 로그인하지 않아도 그룹 기능은 그대로 쓸 수 있다.

import re
import secrets
import threading
from datetime import datetime, timedelta

import team_service
from data import kakao_auth, user_repo

LOGIN_ID_PATTERN = re.compile(r"[a-z0-9_]{4,20}")
PASSWORD_MIN, PASSWORD_MAX = 8, 64
MAX_FAILS, LOCK_MINUTES = 5, 10          # 같은 아이디로 10분 안에 5번 틀리면 10분 동안 막기
KAKAO_STATE_MINUTES = 10                 # 카카오 로그인 화면에 다녀오는 데 주는 시간
KAKAO_DEFAULT_NICKNAME = "카카오친구"
FAVORITES_MAX = 8                        # 즐겨찾기 역 최대 개수
FAVORITE_LABEL_MAX = 10                  # 이름표 글자 수 (예: 회사, 학교, 여친집)

_lock = threading.Lock()
_fails: dict[str, list[datetime]] = {}   # 아이디 → 최근에 틀린 시각들 (서버 메모리)
_kakao_states: dict[str, datetime] = {}  # 카카오 로그인 요청마다 만든 확인용 값 → 만든 시각


class AuthError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.status = code, status


# ---------------------------------------------------------------- 아이디 + 비밀번호

def signup(login_id: str, password: str, nickname: str, avatar: str, home_station: str, now: datetime) -> dict:
    login_id = check_login_id(login_id)
    check_password(password, login_id)
    profile = check_profile(nickname, avatar, home_station)
    try:
        user = user_repo.create_user(**profile, now=now, login_id=login_id, password=password)
    except user_repo.LoginIdTaken:
        raise AuthError("LOGIN_ID_TAKEN", "이미 쓰고 있는 아이디예요", 409)
    return {"token": user_repo.create_session(user["id"], now), "user": user}


def login(login_id: str, password: str, now: datetime) -> dict:
    login_id = (login_id or "").strip().lower()
    with _lock:
        recent = [t for t in _fails.get(login_id, []) if now - t < timedelta(minutes=LOCK_MINUTES)]
        _fails[login_id] = recent
        if len(recent) >= MAX_FAILS:
            raise AuthError("TOO_MANY_ATTEMPTS", f"비밀번호를 여러 번 틀렸어요. {LOCK_MINUTES}분 뒤에 다시 해 주세요", 429)
    found = user_repo.find_by_login_id(login_id)
    if not found or not user_repo.verify_password(password or "", found[1]):
        with _lock:
            _fails.setdefault(login_id, []).append(now)
        # 아이디가 없는지 비밀번호가 틀렸는지 알려 주지 않는다 (남의 아이디 알아내기 방지)
        raise AuthError("LOGIN_FAILED", "아이디 또는 비밀번호가 맞지 않아요", 401)
    with _lock:
        _fails.pop(login_id, None)
    return {"token": user_repo.create_session(found[0]["id"], now), "user": found[0]}


# ---------------------------------------------------------------- 로그인 상태

def me(token: str, now: datetime) -> dict:
    user = user_repo.user_for_token(token, now)
    if not user:
        raise AuthError("NOT_LOGGED_IN", "로그인이 필요해요", 401)
    return user


def logout(token: str) -> None:
    user_repo.delete_session(token)


def update_profile(token: str, changes: dict, now: datetime) -> dict:
    user = me(token, now)
    checked = check_profile(changes.get("nickname", user["nickname"]), changes.get("avatar", user["avatar"]),
                            changes.get("homeStation", user["homeStation"]))
    fields = {"nickname": checked["nickname"], "avatar": checked["avatar"], "homeStation": checked["home_station"]}
    if "favorites" in changes:
        fields["favorites"] = check_favorites(changes["favorites"])
    return user_repo.update_profile(user["id"], fields)


def check_favorites(items) -> list:
    """즐겨찾기 역 검사: 역 목록에 있는 역만, 같은 역은 한 번만, 최대 FAVORITES_MAX개. 이름표는 비워도 됨."""
    if not isinstance(items, list):
        raise AuthError("BAD_FAVORITES", "즐겨찾기 형식이 맞지 않아요")
    if len(items) > FAVORITES_MAX:
        raise AuthError("TOO_MANY_FAVORITES", f"즐겨찾기는 {FAVORITES_MAX}개까지예요")
    result, seen = [], set()
    for item in items:
        station = str((item or {}).get("station") or "").strip()
        label = str((item or {}).get("label") or "").strip()
        if len(label) > FAVORITE_LABEL_MAX:
            raise AuthError("BAD_FAVORITE_LABEL", f"이름표는 {FAVORITE_LABEL_MAX}자까지예요")
        try:
            team_service.check_station(station)
        except team_service.InvalidInput as e:
            raise AuthError(e.code, str(e))
        if station in seen:
            raise AuthError("DUPLICATE_FAVORITE", f"이미 즐겨찾기한 역이에요: {station}")
        seen.add(station)
        result.append({"station": station, "label": label})
    return result


# ---------------------------------------------------------------- 카카오 로그인

def kakao_ready() -> bool:
    return bool(kakao_auth.rest_key())


def kakao_start(redirect_uri: str, now: datetime) -> str:
    """카카오 로그인 화면 주소. state는 돌아왔을 때 우리가 보낸 요청이 맞는지 확인하는 값 (다른 사이트 위장 방지)."""
    state = secrets.token_urlsafe(16)
    with _lock:
        for s, t in list(_kakao_states.items()):
            if now - t > timedelta(minutes=KAKAO_STATE_MINUTES):
                del _kakao_states[s]
        _kakao_states[state] = now
    return kakao_auth.authorize_url(redirect_uri, state)


def kakao_finish(code: str, state: str, redirect_uri: str, now: datetime) -> dict:
    """카카오에서 돌아왔을 때: 확인값 검사 → 토큰 교환 → 회원번호로 찾거나 새로 가입 → 우리 로그인 토큰."""
    with _lock:
        made = _kakao_states.pop(state or "", None)
    if made is None or now - made > timedelta(minutes=KAKAO_STATE_MINUTES):
        raise AuthError("KAKAO_STATE", "카카오 로그인 요청이 만료됐어요. 다시 해 주세요", 400)
    try:
        profile = kakao_auth.fetch_profile(kakao_auth.exchange_code(code, redirect_uri))
    except kakao_auth.KakaoAuthError as e:
        raise AuthError("KAKAO_FAILED", str(e), 502)
    user = user_repo.find_by_kakao_id(profile["kakaoId"])
    is_new = user is None
    if is_new:
        nickname = (profile["nickname"] or KAKAO_DEFAULT_NICKNAME).strip()[:team_service.NICKNAME_MAX] or KAKAO_DEFAULT_NICKNAME
        user = user_repo.create_user(nickname, "", "", now, kakao_id=profile["kakaoId"])
    return {"token": user_repo.create_session(user["id"], now), "user": user, "isNew": is_new}


# ---------------------------------------------------------------- 입력 검사

def check_login_id(login_id: str) -> str:
    login_id = (login_id or "").strip().lower()
    if not LOGIN_ID_PATTERN.fullmatch(login_id):
        raise AuthError("BAD_LOGIN_ID", "아이디는 영어 소문자·숫자·밑줄(_)로 4~20자예요")
    return login_id


def check_password(password: str, login_id: str) -> None:
    password = password or ""
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise AuthError("BAD_PASSWORD", f"비밀번호는 {PASSWORD_MIN}~{PASSWORD_MAX}자예요")
    if password.lower() == login_id:
        raise AuthError("BAD_PASSWORD", "비밀번호를 아이디와 다르게 해 주세요")


def check_profile(nickname: str, avatar: str, home_station: str) -> dict:
    """닉네임·사진·집 근처 역 검사 (그룹 방과 같은 규칙). 닉네임·집 근처 역은 필수, 사진은 선택('': 닉네임 첫 글자)."""
    home_station = (home_station or "").strip()
    if not home_station:
        raise AuthError("HOME_STATION_REQUIRED", "집 근처 역을 골라 주세요")
    try:
        nickname = team_service.check_nickname(nickname)
        avatar = team_service.check_picture(avatar, "BAD_AVATAR", "쓸 수 없는 프로필 사진입니다", allow_empty=True)
        team_service.check_station(home_station)
    except team_service.InvalidInput as e:
        raise AuthError(e.code, str(e))
    return {"nickname": nickname, "avatar": avatar, "home_station": home_station}
