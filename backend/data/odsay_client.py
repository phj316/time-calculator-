"""ODsay 지하철 경로 검색 연동 (#2)

출발역·도착역의 ODsay stationID를 넣으면 노선별 구간(leg) 목록과 환승 정보를 돌려준다.
호출이 실패하거나 5초 안에 응답이 없으면 예외 대신 ok=False 결과를 돌려준다.

반환 형식
---------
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
                "line": drive.get("laneName"),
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
    if use_cache and cache_file.exists():
        return parse_subway_path(json.loads(cache_file.read_text(encoding="utf-8")))

    key = _api_key()
    if not key:
        return _fail("API_ERROR", "ODSAY_API_KEY가 설정되지 않았습니다. backend/.env를 확인하세요.")

    params = {"apiKey": key, "CID": CID_SEOUL_METRO, "SID": start_id, "EID": end_id, "Sopt": sopt}
    try:
        resp = requests.get(f"{BASE_URL}/subwayPath", params=params, timeout=TIMEOUT_SECONDS)
        resp.raise_for_status()
        raw = resp.json()
    except requests.Timeout:
        return _fail("TIMEOUT", f"{TIMEOUT_SECONDS}초 안에 응답이 없습니다.")
    except (requests.RequestException, ValueError) as e:
        return _fail("API_ERROR", f"경로 검색 호출 실패: {e}")

    route = parse_subway_path(raw)
    if route["ok"] and use_cache:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return route
