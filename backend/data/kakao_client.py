# 카카오 로컬 API (장소 이름 → 좌표) — 데이터 계층: 계산 규칙을 모름
#
# "강남역 OO포차"처럼 술자리 장소 이름으로 좌표를 찾는다. 키는 backend/.env 의 KAKAO_REST_API_KEY.
# 키 발급: https://developers.kakao.com → 내 애플리케이션 → 앱 키의 'REST API 키'
#          (제품 설정 → 카카오맵 사용 설정을 켜야 함)
# 키는 화면(브라우저)에 보내지 않고 서버에서만 쓴다.

import requests

from data.env import get_key

KEYWORD_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
TIMEOUT_SECONDS = 5


def search_places(query: str, size: int = 5) -> dict:
    """장소 검색. 성공: {"ok": True, "places": [{"name", "address", "lat", "lng"}, ...]}
    실패: {"ok": False, "error": NO_KEY | TIMEOUT | API_ERROR, "message"}"""
    key = get_key("KAKAO_REST_API_KEY")
    if not key:
        return {"ok": False, "error": "NO_KEY", "message": "KAKAO_REST_API_KEY가 설정되지 않았습니다. backend/.env를 확인하세요."}

    params = {"query": query, "size": size, "sort": "accuracy"}
    try:
        resp = requests.get(KEYWORD_URL, params=params, headers={"Authorization": f"KakaoAK {key}"},
                            timeout=TIMEOUT_SECONDS)
        if resp.status_code in (401, 403):
            return {"ok": False, "error": "API_ERROR",
                    "message": f"카카오 키 인증 실패({resp.status_code}). REST API 키와 카카오맵 사용 설정을 확인하세요."}
        resp.raise_for_status()
        docs = resp.json().get("documents") or []
    except requests.Timeout:
        return {"ok": False, "error": "TIMEOUT", "message": f"{TIMEOUT_SECONDS}초 안에 응답이 없습니다."}
    except (requests.RequestException, ValueError) as e:
        return {"ok": False, "error": "API_ERROR", "message": f"장소 검색 실패: {e}"}

    return {"ok": True, "places": [parse_place(d) for d in docs]}


def parse_place(doc: dict) -> dict:
    """카카오 응답 한 건 → 화면에 넘길 형식. x가 경도, y가 위도."""
    return {
        "name": doc.get("place_name", ""),
        "address": doc.get("road_address_name") or doc.get("address_name") or "",
        "lat": float(doc["y"]),
        "lng": float(doc["x"]),
    }
