# #2 ODsay API 클라이언트 — 데이터 계층: 계산 규칙을 모름
#
# 경로 구조(노선·환승역)는 거의 바뀌지 않으므로 역 쌍마다 한 번만 ODsay를 부르고
# resources/odsay_cache/<출발>_<도착>.json 에 저장해 둔다. 캐시가 있으면 API를 부르지 않는다.
#
# 반환 형식 (logic 계층이 받는 값):
#   {"ok": True, "route": {
#       "start": "홍대입구", "end": "대화", "travelMinutes": 42,
#       "segments": [{"line": "경의중앙선", "from": "홍대입구", "to": "대곡",
#                     "direction": "D", "wayName": "문산", "stationCount": 6, "rideMinutes": 22}, ...],
#       "transfers": [{"station": "대곡", "fromLine": "경의중앙선", "toLine": "3호선", "walkMinutes": 3}, ...]}}
#   {"ok": False, "error": "..."}   # 5초 안에 응답이 없거나 호출 실패

import json
import os
import re
import statistics
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ODSAY_BASE_URL = "https://api.odsay.com/v1/api"
CITY_CODE_SEOUL_METRO = 1000  # 수도권
TIMEOUT_SECONDS = 5
CACHE_DIR = Path(__file__).resolve().parent.parent / "resources" / "odsay_cache"

# ODsay driveInfo.wayCode → 상행(U)/하행(D). 공공데이터 시간표의 upDownTypeCode와 같은 값으로 맞춘다.
WAY_CODE_TO_DIRECTION = {1: "U", 2: "D"}


def search_route(start_name: str, end_name: str,
                 start_sid: int | None = None, end_sid: int | None = None) -> dict:
    """출발역·도착역 지하철 경로. 캐시 우선, 없으면 ODsay 1회 호출 후 저장."""
    cache_path = _cache_path(start_name, end_name)
    if cache_path.exists():
        return {"ok": True, "route": json.loads(cache_path.read_text(encoding="utf-8"))["route"]}

    try:
        start_sid = start_sid or _find_station_id(start_name)
        end_sid = end_sid or _find_station_id(end_name)
        raw = _call("subwayPath", CID=CITY_CODE_SEOUL_METRO, SID=start_sid, EID=end_sid, Sopt=1)
        route = _to_route(raw["result"])
    except (OdsayError, KeyError, IndexError, TypeError) as e:
        return {"ok": False, "error": str(e)}

    # 정규화 결과와 원본을 같이 저장: 변환 규칙을 고쳐도 API를 다시 부를 필요가 없다
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps({"route": route, "odsayRaw": raw}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"ok": True, "route": route}


class OdsayError(Exception):
    pass


def _cache_path(start_name: str, end_name: str) -> Path:
    safe = lambda s: re.sub(r'[\\/:*?"<>|\s]', "", s)
    return CACHE_DIR / f"{safe(start_name)}_{safe(end_name)}.json"


def _call(api: str, **params) -> dict:
    api_key = os.environ.get("ODSAY_API_KEY")
    if not api_key:
        raise OdsayError("ODSAY_API_KEY가 설정되지 않음")
    query = urllib.parse.urlencode({**params, "apiKey": api_key})
    try:
        with urllib.request.urlopen(f"{ODSAY_BASE_URL}/{api}?{query}", timeout=TIMEOUT_SECONDS) as res:
            body = json.loads(res.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise OdsayError(f"ODsay 호출 실패: {e}") from e
    if "error" in body:
        raise OdsayError(f"ODsay 오류 응답: {body['error']}")
    return body


def _find_station_id(name: str) -> int:
    """역 이름 → ODsay 지하철역 ID. stations.json(#7)에 ID가 채워지면 그쪽을 넘겨받아 호출을 줄인다."""
    raw = _call("searchStation", stationName=name, CID=CITY_CODE_SEOUL_METRO, stationClass=2)
    for station in raw["result"]["station"]:
        if station["stationName"] == name:
            return station["stationID"]
    raise OdsayError(f"ODsay에서 역을 찾지 못함: {name}")


def _to_route(result: dict) -> dict:
    """ODsay subwayPath 응답 → 앱 내부 경로 구조. ODsay 응답 형식은 이 함수만 안다."""
    drives = result["driveInfoSet"]["driveInfo"]
    exchanges = result.get("exChangeInfoSet", {}).get("exChangeInfo", [])
    stations = result["stationSet"]["stations"]

    # 경로 순서대로 역 이름과 출발역부터의 누적 소요 시간(분)
    names = [result["globalStartName"]] + [st["endName"] for st in stations]
    elapsed = [0] + [st["travelTime"] for st in stations]

    segments = []
    for i, drive in enumerate(drives):
        start = drive["startName"]
        end = exchanges[i]["exName"] if i < len(exchanges) else result["globalEndName"]
        segments.append({
            "line": _short_line_name(drive["laneName"]),
            "from": start,
            "to": end,
            "direction": WAY_CODE_TO_DIRECTION.get(drive["wayCode"]),
            "wayName": drive["wayName"],
            "stationCount": drive["stationCount"],
            "rideMinutes": _ride_minutes(names, elapsed, start, end, after_transfer=i > 0,
                                         transfer_walk_seconds=exchanges[i - 1].get("exWalkTime", 0) if i > 0 else 0),
        })

    transfers = [
        {
            "station": ex["exName"],
            "fromLine": segments[i]["line"],
            "toLine": segments[i + 1]["line"],
            # exWalkTime은 초 단위로 내려온다 (ODsay 문서 기준). 올림해서 분으로
            "walkMinutes": -(-int(ex.get("exWalkTime", 0)) // 60),
        }
        for i, ex in enumerate(exchanges)
    ]

    return {
        "start": result["globalStartName"],
        "end": result["globalEndName"],
        "travelMinutes": result["globalTravelTime"],
        "segments": segments,
        "transfers": transfers,
    }


def _ride_minutes(names: list[str], elapsed: list[int], start: str, end: str,
                  after_transfer: bool, transfer_walk_seconds: int) -> int:
    """구간 승차 시간(분). 환승 도보·대기는 빼고 열차에 타 있는 시간만 센다.

    ODsay 누적 시간은 환승 직후 첫 역 사이에 환승 도보·대기가 섞여 있다
    (예: 대곡→백석 20→28분, 실제 승차는 2분 남짓). 환승 연결은 logic의
    find_last_train_chain이 실제 시간표와 환승 도보로 따로 계산하므로, 여기서 빼지 않으면 두 번 센다.
    그래서 환승 뒤 구간의 첫 역 사이 시간은 같은 구간 나머지 역 사이 시간의 중앙값으로 바꾼다.
    """
    s, e = names.index(start), names.index(end, names.index(start))
    hops = [b - a for a, b in zip(elapsed[s:e], elapsed[s + 1:e + 1])]
    if after_transfer and hops:
        if len(hops) > 1:
            hops[0] = max(1, round(statistics.median(hops[1:])))
        else:  # 역 사이가 하나뿐이면 비교할 값이 없어 환승 도보만 뺀다
            hops[0] = max(1, hops[0] - -(-int(transfer_walk_seconds) // 60))
    return sum(hops)


def _short_line_name(lane_name: str) -> str:
    """'수도권 3호선' → '3호선'"""
    return re.sub(r"^(수도권|서울)\s*", "", lane_name)
