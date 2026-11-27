"""ODsay 지하철 경로 검색·역 시간표 연동 (#2, #3)

- find_route(start_id, end_id): 출발역·도착역의 ODsay stationID로 노선별 구간(leg)과 환승 정보를 돌려준다.
- get_timetable(station_id, way_code): 한 역·한 방향의 요일별 시간표 원본(JSON)을 돌려준다.
- search_station(name): 역 이름으로 ODsay 역 검색 원본(JSON)을 돌려준다 (역 ID를 계산할 때 받기).

호출이 실패하거나 5초 안에 응답이 없으면 예외 대신 ok=False 결과를 돌려준다.
같은 요청의 응답은 resources/odsay_cache/에 저장해 두고 다시 쓴다(무료 호출량 절약, 시연 대비).

find_route 반환 형식
--------------------
성공:
{
  "ok": True,
  "start": "홍대입구", "end": "대화",
  "total_minutes": 37,                  # ODsay 추정 총 소요 시간(환승 도보 포함)
  "legs": [                             # 실제로 열차를 타는 구간, 탑승 순서대로
    {
      "line": "경의중앙선", "lane_id": "104",
      "direction": "문산", "way_code": 1,
      "from": "홍대입구", "from_id": 1609,
      "to": "대곡", "to_id": 1618,
      "station_count": 8,
      "ride_minutes": 20,               # 이 구간 승차 시간(환승 도보 제외)
      "stations": ["홍대입구", "가좌", ..., "대곡"],
    },
    ...
  ],
  "transfers": [
    {"station": "대곡", "from_line": "경의중앙선", "to_line": "3호선", "walk_minutes": 4},
  ],
}
실패:
{"ok": False, "error": "TIMEOUT" | "API_ERROR" | "NO_ROUTE", "message": "..."}
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import requests

BASE_URL = "https://api.odsay.com/v1/api"
TIMEOUT_SECONDS = 5
CID_SEOUL_METRO = 1000  # 수도권

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "resources" / "odsay_cache"

# subwayPath는 인천 1·2호선도 laneName을 "1호선"·"2호선"으로만 준다 (laneID로만 구분, 2026-11-27 확인).
# 그대로 두면 서울 1·2호선 시간표로 계산되므로 laneID로 이름을 바로잡는다 (역 목록·시간표 API의 이름과 같게).
LANE_NAME_BY_ID = {"21": "인천1호선", "22": "인천2호선"}


def _fail(error: str, message: str) -> dict:
    return {"ok": False, "error": error, "message": message}


def _api_key() -> str | None:
    key = os.getenv("ODSAY_API_KEY")
    if key:
        return key
    try:  # .env는 backend 폴더에 있다
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    except ImportError:
        pass
    return os.getenv("ODSAY_API_KEY")


def _error_message(raw: dict) -> str | None:
    """ODsay 에러 응답에서 메시지를 꺼낸다. 에러가 아니면 None."""
    err = raw.get("error")
    if not err:
        return None
    if isinstance(err, list):
        err = err[0] if err else {}
    if isinstance(err, dict):
        return f"[{err.get('code', '?')}] {err.get('message') or err.get('msg') or err}"
    return str(err)


def _call(api: str, params: dict, cache_file: Path, use_cache: bool) -> dict:
    """ODsay API 한 번 호출. 성공하면 {"ok": True, "raw": 응답}, 실패하면 ok=False."""
    if use_cache and cache_file.exists():
        return {"ok": True, "raw": json.loads(cache_file.read_text(encoding="utf-8"))}

    key = _api_key()
    if not key:
        return _fail("API_ERROR", "ODSAY_API_KEY가 설정되지 않았습니다. backend/.env를 확인하세요.")

    try:
        resp = requests.get(f"{BASE_URL}/{api}", params={"apiKey": key, **params}, timeout=TIMEOUT_SECONDS)
        resp.raise_for_status()
        raw = resp.json()
    except requests.Timeout:
        return _fail("TIMEOUT", f"{TIMEOUT_SECONDS}초 안에 응답이 없습니다.")
    except (requests.RequestException, ValueError) as e:
        return _fail("API_ERROR", f"{api} 호출 실패: {e}")

    message = _error_message(raw)
    if message:
        return _fail("API_ERROR", message)

    if use_cache:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "raw": raw}


# ---------------------------------------------------------------- 경로 검색 (#2)

def parse_subway_path(raw: dict) -> dict:
    """subwayPath 응답(JSON)을 위 반환 형식으로 바꾼다. 네트워크와 무관하게 테스트할 수 있다."""
    message = _error_message(raw)
    if message:
        return _fail("API_ERROR", message)

    result = raw.get("result") or {}
    drives = (result.get("driveInfoSet") or {}).get("driveInfo") or []
    hops = (result.get("stationSet") or {}).get("stations") or []
    if not drives or not hops:
        return _fail("NO_ROUTE", "경로를 찾지 못했습니다.")

    exchanges = (result.get("exChangeInfoSet") or {}).get("exChangeInfo") or []
    walk_minutes = [math.ceil(ex.get("exWalkTime", 0) / 60) for ex in exchanges]

    if sum(d.get("stationCount", 0) for d in drives) != len(hops):
        return _fail("API_ERROR", "구간 수와 정거장 수가 맞지 않습니다.")

    legs, transfers = [], []
    idx, prev_cum = 0, 0  # prev_cum: 직전 구간이 끝난 시점의 누적 시간(분)
    for i, drive in enumerate(drives):
        n = drive["stationCount"]
        leg_hops = hops[idx : idx + n]
        idx += n

        end_cum = leg_hops[-1]["travelTime"]
        walk = walk_minutes[i - 1] if i > 0 and i - 1 < len(walk_minutes) else 0
        legs.append(
            {
                "line": LANE_NAME_BY_ID.get(str(drive.get("laneID")), drive.get("laneName")),
                "lane_id": str(drive.get("laneID")),
                "direction": drive.get("wayName"),
                "way_code": drive.get("wayCode"),
                "from": leg_hops[0]["startName"],
                "from_id": leg_hops[0]["startID"],
                "to": leg_hops[-1]["endName"],
                "to_id": leg_hops[-1]["endSID"],
                "station_count": n,
                # ODsay 누적 시간에는 환승 도보가 섞여 있어서 빼 준다
                "ride_minutes": max(end_cum - prev_cum - walk, 0),
                "stations": [leg_hops[0]["startName"]] + [h["endName"] for h in leg_hops],
            }
        )
        if i > 0:
            transfers.append(
                {
                    "station": leg_hops[0]["startName"],
                    "from_line": legs[i - 1]["line"],
                    "to_line": legs[i]["line"],
                    "walk_minutes": walk,
                }
            )
        prev_cum = end_cum

    return {
        "ok": True,
        "start": result.get("globalStartName"),
        "end": result.get("globalEndName"),
        "total_minutes": result.get("globalTravelTime"),
        "legs": legs,
        "transfers": transfers,
    }


def find_route(
    start_id: int,
    end_id: int,
    sopt: int = 1,
    *,
    use_cache: bool = True,
    cache_dir: Path | str = DEFAULT_CACHE_DIR,
) -> dict:
    """출발역·도착역 ODsay stationID로 지하철 경로를 찾는다.

    sopt: 1=최단거리, 2=최소환승
    use_cache: 같은 조합의 응답 파일이 있으면 API를 부르지 않고 그 파일을 쓴다.
    """
    cache_file = Path(cache_dir) / f"subwayPath_{start_id}_{end_id}_sopt{sopt}.json"
    params = {"CID": CID_SEOUL_METRO, "SID": start_id, "EID": end_id, "Sopt": sopt}
    res = _call("subwayPath", params, cache_file, use_cache)
    if not res["ok"]:
        return res
    route = parse_subway_path(res["raw"])
    if not route["ok"] and cache_file.exists():
        cache_file.unlink()  # 쓸 수 없는 응답은 캐시에 남기지 않는다
    return route


# ---------------------------------------------------------------- 역 검색 (역 ID를 계산할 때 받기)

def search_station(
    name: str,
    *,
    use_cache: bool = True,
    cache_dir: Path | str | None = None,
) -> dict:
    """역 이름으로 ODsay 지하철역을 찾는다. 역 목록(stations.json)에 ODsay ID가 없는 역을 처음 계산할 때 쓴다.

    성공: {"ok": True, "raw": searchStation 응답}
    응답은 odsay_cache/searchStation/<역이름>.json 에 저장한다
    (scripts/build_stations.py 와 같은 요청·같은 파일이라 서로 저장본을 같이 쓴다).
    역 ID 고르기는 scripts/build_stations.find_odsay_id 가 한다.
    """
    cache_file = search_station_cache_file(name, cache_dir)
    params = {"lang": 0, "stationName": name, "CID": CID_SEOUL_METRO, "stationClass": 2}
    return _call("searchStation", params, cache_file, use_cache)


def search_station_cache_file(name: str, cache_dir: Path | str | None = None) -> Path:
    return Path(cache_dir or DEFAULT_CACHE_DIR) / "searchStation" / f"{name}.json"


# ---------------------------------------------------------------- 역 시간표 (#3)

def get_timetable(
    station_id: int,
    way_code: int,
    *,
    use_cache: bool = True,
    cache_dir: Path | str = DEFAULT_CACHE_DIR,
) -> dict:
    """한 역·한 방향의 요일별 시간표 원본을 돌려준다. way_code: 1=상행, 2=하행 (경로 검색 결과의 way_code)

    성공: {"ok": True, "raw": subwayTimeTable 응답}
    해석은 timetable_repo.parse_odsay_timetable이 한다.
    """
    cache_file = Path(cache_dir) / f"timetable_{station_id}_way{way_code}.json"
    return _call("subwayTimeTable", {"stationID": station_id, "wayCode": way_code}, cache_file, use_cache)
