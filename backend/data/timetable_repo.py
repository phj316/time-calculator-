# #3 시간표 저장소 (공휴일 판정 포함) — 데이터 계층: 계산 규칙을 모름
#
# 공공데이터포털 "국토교통부_(TAGO)지하철정보" API로 역별·요일별·방향별 시간표를 가져온다.
# 막차 고르기·환승 연결은 logic/reverse_calc.py 가 한다. 여기서는 받은 그대로 정리만 한다.
#
# 반환 형식: [{"depart": "23:08", "destination": "구파발"}, ...]   # API 순서 그대로, 정렬은 logic에서
#
# TODO(#3): 오늘이 공휴일이면 HOLIDAY를 기본 선택 (HOLIDAY_API_KEY, 특일 정보 API)

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from data.env import get_key

# 활용신청 상세 페이지의 End Point와 다르면 여기만 고친다
# 2026-11-04 확인: End Point는 SubwayInfo, 오퍼레이션 이름은 대문자 G로 시작 (소문자 get은 "서비스 없음" 코드 12)
SUBWAY_BASE_URL = "https://apis.data.go.kr/1613000/SubwayInfo"
TIMEOUT_SECONDS = 5

DAY_TYPE_CODES = {"WEEKDAY": "01", "SATURDAY": "02", "HOLIDAY": "03"}


class TimetableError(Exception):
    pass


def get_departures(station_name: str, line: str, day_type: str, direction: str) -> list[dict]:
    """역·노선·요일(WEEKDAY|SATURDAY|HOLIDAY)·방향(U|D)의 출발 시각 목록."""
    if day_type not in DAY_TYPE_CODES:
        raise ValueError(f"알 수 없는 요일 구분: {day_type}")
    if direction not in ("U", "D"):
        raise ValueError(f"알 수 없는 방향: {direction}")

    station_id = _find_station_id(station_name, line)
    items = _call(
        "GetSubwaySttnAcctoSchdulList",
        subwayStationId=station_id,
        dailyTypeCode=DAY_TYPE_CODES[day_type],
        upDownTypeCode=direction,
        numOfRows=1000,
    )
    return [
        {"depart": _hhmmss_to_hhmm(item["depTime"]), "destination": item.get("endSubwayStationNm")}
        for item in items
        if item.get("depTime") and item["depTime"] != "0"
    ]


def _find_station_id(station_name: str, line: str) -> str:
    """역 이름 + 노선 → TAGO 지하철역 ID (ODsay 역 ID와 다른 체계). 환승역은 노선마다 ID가 다르다."""
    items = _call("GetKwrdFndSubwaySttnList", subwayStationName=station_name, numOfRows=50)
    for item in items:
        if item["subwayStationName"] == station_name and _same_line(item.get("subwayRouteName", ""), line):
            return item["subwayStationId"]
    raise TimetableError(f"시간표 역을 찾지 못함: {station_name} ({line})")


def _call(operation: str, **params) -> list[dict]:
    service_key = get_key("DATA_GO_KR_API_KEY")
    if not service_key:
        raise TimetableError("DATA_GO_KR_API_KEY가 설정되지 않음 (backend/.env 확인)")
    # 디코딩된 일반 인증키를 넣어야 한다 (urlencode가 한 번 인코딩함)
    query = urllib.parse.urlencode({**params, "serviceKey": service_key, "_type": "json"})
    try:
        with urllib.request.urlopen(f"{SUBWAY_BASE_URL}/{operation}?{query}", timeout=TIMEOUT_SECONDS) as res:
            body = json.loads(res.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise TimetableError(f"시간표 API 호출 실패: {e}") from e

    response = body.get("response", {})
    code = response.get("header", {}).get("resultCode")
    if code != "00":
        raise TimetableError(f"시간표 API 오류 응답: {response.get('header')}")

    # 결과가 0건이면 items가 "", 1건이면 item이 dict로 온다
    items = response.get("body", {}).get("items") or {}
    item = items.get("item", [])
    return item if isinstance(item, list) else [item]


def _same_line(route_name: str, line: str) -> bool:
    """'서울 3호선' / '3호선', '경의중앙' / '경의중앙선'처럼 표기 차이를 무시하고 비교
    (시간표 API는 '경의중앙', ODsay는 '경의중앙선'으로 준다)"""
    strip = lambda s: re.sub(r"선$", "", re.sub(r"^(수도권|서울)\s*|\s", "", s))
    return strip(route_name) == strip(line)


def _hhmmss_to_hhmm(value: str) -> str:
    """'230800' → '23:08'. 자정 넘은 열차가 '241000'처럼 오면 '00:10'으로 맞춘다."""
    value = str(value).zfill(6)
    hour, minute = int(value[:2]) % 24, int(value[2:4])
    return f"{hour:02d}:{minute:02d}"
