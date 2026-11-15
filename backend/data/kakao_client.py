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


# ---------------------------------------------------------------- 플랜 B 택시비: 지역 판별·자동차 길찾기
# 같은 REST API 키를 쓴다. 길찾기는 카카오모빌리티 API (하루 10,000건 무료, 2026-11-15 확인)
# 길찾기 결과는 저장하지 않는다 (카카오모빌리티 정책: 임시 캐싱으로 호출을 대신하면 안 됨)

REGION_URL = "https://dapi.kakao.com/v2/local/geo/coord2regioncode.json"
DIRECTIONS_URL = "https://apis-navi.kakaomobility.com/v1/directions"


def region_of(lat: float, lng: float) -> dict:
    """좌표 → 행정구역. 성공: {"ok": True, "sido": "경기도", "sigungu": "고양시 덕양구"}
    실패: {"ok": False, "error": NO_KEY | TIMEOUT | API_ERROR, "message"}"""
    res = _get(REGION_URL, {"x": lng, "y": lat})
    if not res["ok"]:
        return res
    return parse_region(res["body"])


def parse_region(body: dict) -> dict:
    docs = body.get("documents") or []
    # B(법정동)를 먼저, 없으면 H(행정동)
    doc = next((d for d in docs if d.get("region_type") == "B"), docs[0] if docs else None)
    if not doc:
        return {"ok": False, "error": "API_ERROR", "message": "행정구역을 찾지 못했습니다."}
    return {"ok": True, "sido": doc.get("region_1depth_name", ""), "sigungu": doc.get("region_2depth_name", "")}


def directions(origin: tuple[float, float], destination: tuple[float, float]) -> dict:
    """자동차 길찾기. origin·destination은 (위도, 경도).
    성공: {"ok": True, "distanceM": 19131, "durationSec": 1278, "kakaoTaxiFare": 18600}"""
    params = {
        "origin": f"{origin[1]},{origin[0]}",            # 카카오는 경도,위도 순서
        "destination": f"{destination[1]},{destination[0]}",
        "summary": "true",
    }
    res = _get(DIRECTIONS_URL, params)
    if not res["ok"]:
        return res
    return parse_directions(res["body"])


def parse_directions(body: dict) -> dict:
    routes = body.get("routes") or []
    if not routes:
        return {"ok": False, "error": "API_ERROR", "message": body.get("msg") or "길찾기 결과가 없습니다."}
    route = routes[0]
    if route.get("result_code") != 0:
        return {"ok": False, "error": "NO_ROUTE",
                "message": f"[{route.get('result_code')}] {route.get('result_msg', '')}"}
    summary = route.get("summary") or {}
    return {
        "ok": True,
        "distanceM": int(summary.get("distance", 0)),
        "durationSec": int(summary.get("duration", 0)),
        "kakaoTaxiFare": (summary.get("fare") or {}).get("taxi"),
    }


def _get(url: str, params: dict) -> dict:
    key = get_key("KAKAO_REST_API_KEY")
    if not key:
        return {"ok": False, "error": "NO_KEY", "message": "KAKAO_REST_API_KEY가 설정되지 않았습니다. backend/.env를 확인하세요."}
    try:
        resp = requests.get(url, params=params, headers={"Authorization": f"KakaoAK {key}"}, timeout=TIMEOUT_SECONDS)
        if resp.status_code in (401, 403):
            return {"ok": False, "error": "API_ERROR",
                    "message": f"카카오 키 인증 실패({resp.status_code}): {resp.text[:120]}"}
        resp.raise_for_status()
        return {"ok": True, "body": resp.json()}
    except requests.Timeout:
        return {"ok": False, "error": "TIMEOUT", "message": f"{TIMEOUT_SECONDS}초 안에 응답이 없습니다."}
    except (requests.RequestException, ValueError) as e:
        return {"ok": False, "error": "API_ERROR", "message": f"카카오 호출 실패: {e}"}
