# 카카오 로그인 (OAuth) — 데이터 계층: 카카오 서버와 주고받기만 한다
#
# 흐름: 카카오 로그인 화면(authorize_url) → 카카오가 우리 callback 주소로 code를 붙여 돌려보냄
#       → code를 access token으로 바꿈(exchange_code) → 그 토큰으로 회원번호·닉네임 받기(fetch_profile)
#
# 필요한 설정 (developers.kakao.com → 내 애플리케이션)
#   - 키: backend/.env 의 KAKAO_REST_API_KEY (장소 검색과 같은 REST API 키)
#   - 카카오 로그인 사용 설정 ON, Redirect URI에 http://localhost:8000/api/auth/kakao/callback 등록
#   - (선택) 보안 → Client Secret을 켰다면 backend/.env 의 KAKAO_CLIENT_SECRET 에 넣기

import urllib.parse

import requests

from data.env import get_key

AUTHORIZE_URL = "https://kauth.kakao.com/oauth/authorize"
TOKEN_URL = "https://kauth.kakao.com/oauth/token"
PROFILE_URL = "https://kapi.kakao.com/v2/user/me"
TIMEOUT_SECONDS = 5


class KakaoAuthError(Exception):
    pass


def rest_key() -> str | None:
    return get_key("KAKAO_REST_API_KEY")


def authorize_url(redirect_uri: str, state: str) -> str:
    return AUTHORIZE_URL + "?" + urllib.parse.urlencode({
        "client_id": rest_key() or "", "redirect_uri": redirect_uri, "response_type": "code", "state": state})


def exchange_code(code: str, redirect_uri: str) -> str:
    """인가 코드 → access token."""
    data = {"grant_type": "authorization_code", "client_id": rest_key() or "", "redirect_uri": redirect_uri, "code": code}
    secret = get_key("KAKAO_CLIENT_SECRET")
    if secret:
        data["client_secret"] = secret
    try:
        resp = requests.post(TOKEN_URL, data=data, timeout=TIMEOUT_SECONDS)
        body = resp.json()
    except (requests.RequestException, ValueError) as e:
        raise KakaoAuthError(f"카카오 토큰 요청 실패: {e}") from e
    if resp.status_code != 200 or "access_token" not in body:
        raise KakaoAuthError(f"카카오 토큰 오류: {body.get('error')} {body.get('error_description', '')}".strip())
    return body["access_token"]


def fetch_profile(access_token: str) -> dict:
    """access token → {"kakaoId": "123", "nickname": "지현"(동의 안 했으면 None)}"""
    try:
        resp = requests.get(PROFILE_URL, headers={"Authorization": f"Bearer {access_token}"}, timeout=TIMEOUT_SECONDS)
        body = resp.json()
    except (requests.RequestException, ValueError) as e:
        raise KakaoAuthError(f"카카오 회원 정보 요청 실패: {e}") from e
    if resp.status_code != 200 or "id" not in body:
        raise KakaoAuthError(f"카카오 회원 정보 오류: {body.get('msg', resp.status_code)}")
    account = body.get("kakao_account") or {}
    nickname = (account.get("profile") or {}).get("nickname") or (body.get("properties") or {}).get("nickname")
    return {"kakaoId": str(body["id"]), "nickname": nickname}
