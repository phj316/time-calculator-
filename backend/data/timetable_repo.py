"""요일별 시간표 조회 (#3)

한 구간(같은 노선을 갈아타지 않고 타는 구간)에 대해 "출발역에서 타서 도착역까지 가는 열차" 목록과
"출발역에 서지만 도착역까지 가지 않는 열차(중간 종착)" 목록을 돌려준다.

데이터
------
- 1~9호선(코레일 직결 구간 포함): 서울교통공사 열차운행시각표 CSV
  → resources/timetable_seoul_1to9.csv.gz (scripts/build_timetable.py로 만든다)
  같은 열차코드가 출발역과 도착역에 모두 서는지 따라가므로 도착 시각이 정확하다.
- 그 밖의 노선(경의중앙선 등): ODsay 역 시간표
  출발 시각과 종착역만 있어서 도착 시각은 "출발 + ODsay 승차 시간"으로 추정한다(estimated=True).

시각은 모두 "분" 정수다(#1 규칙). 자정을 넘기면 1440 이상이다. 예) 24:28 → 1468

요일 구분
---------
day_type: "WEEKDAY" | "SATURDAY" | "HOLIDAY" (일요일·공휴일)
지하철은 새벽 4시 전까지를 전날 운행으로 보므로, 토요일 00:30에는 금요일 시간표를 쓴다.

leg_trains 반환 형식
--------------------
{
  "ok": True,
  "source": "CSV" | "ODSAY",
  "line": "3호선", "from": "대곡", "to": "대화", "day_type": "WEEKDAY",
  "trains": [   # 출발 시각 순
    {"train": "3422K", "depart": 1468, "arrive": 1481, "terminal": "대화", "estimated": False}, ...
  ],
  "excluded": [ # 출발역에 서지만 도착역까지 가지 않는 열차
    {"train": "3426K", "depart": 1438, "terminal": "구파발", "reason": "목적지 미도달"}, ...
  ],
}
실패: {"ok": False, "error": "STATION_NOT_FOUND" | "TIMEOUT" | "API_ERROR", "message": "..."}
"""
from __future__ import annotations

import csv
import gzip
import json
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import requests

from data import odsay_client

BACKEND = Path(__file__).resolve().parent.parent
CSV_PATH = BACKEND / "resources" / "timetable_seoul_1to9.csv.gz"
HOLIDAY_CACHE_DIR = BACKEND / "resources" / "holiday_cache"
HOLIDAY_URL = "https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo"

DAY_TYPES = ("WEEKDAY", "SATURDAY", "HOLIDAY")
CSV_DAY = {"WEEKDAY": "DAY", "SATURDAY": "SAT", "HOLIDAY": "END"}
ODSAY_DAY = {"WEEKDAY": "OrdList", "SATURDAY": "SatList", "HOLIDAY": "SunList"}
SERVICE_DAY_START_HOUR = 4   # 새벽 4시 전은 전날 운행
EXCLUDE_REASON = "목적지 미도달"


def _fail(error: str, message: str) -> dict:
    return {"ok": False, "error": error, "message": message}


def norm_station(name: str) -> str:
    """역 이름 비교용: 괄호 부분과 끝의 '역'을 뗀다. 예) '서울역' → '서울', '총신대입구(이수)' → '총신대입구'"""
    name = re.sub(r"\(.*?\)", "", name or "").strip()
    if len(name) > 2 and name.endswith("역"):
        name = name[:-1]
    return name


def csv_line_no(line_name: str) -> str | None:
    """'3호선', '수도권 3호선' → '3'. CSV에 없는 노선(경의중앙선 등)은 None."""
    m = re.fullmatch(r"(?:수도권\s*)?([1-9])호선", (line_name or "").strip())
    return m.group(1) if m else None


# ================================================================ 요일·공휴일

def operating_date(now: datetime) -> date:
    """지하철 운행 기준 날짜. 새벽 4시 전이면 전날이다."""
    return (now - timedelta(hours=SERVICE_DAY_START_HOUR)).date()


def _holiday_key() -> str | None:
    if not os.getenv("HOLIDAY_API_KEY"):
        try:
            from dotenv import load_dotenv

            load_dotenv(BACKEND / ".env")
        except ImportError:
            pass
    return os.getenv("HOLIDAY_API_KEY")


def parse_holidays(raw: dict) -> dict[date, str]:
    """특일 정보 응답 → {날짜: 공휴일 이름}. item이 하나면 목록이 아니라 객체 하나로 오는 점을 처리한다."""
    body = (raw.get("response") or {}).get("body") or {}
    items = body.get("items") or {}
    item = items.get("item", []) if isinstance(items, dict) else []
    if isinstance(item, dict):
        item = [item]
    result = {}
    for it in item:
        if it.get("isHoliday") == "Y":
            d = str(it["locdate"])
            result[date(int(d[:4]), int(d[4:6]), int(d[6:]))] = it.get("dateName", "")
    return result


def fetch_holidays(year: int, month: int, *, use_cache: bool = True,
                   cache_dir: Path | str = HOLIDAY_CACHE_DIR) -> dict:
    """한 달치 공휴일. 성공: {"ok": True, "holidays": {date: 이름}}"""
    cache_file = Path(cache_dir) / f"holiday_{year}{month:02d}.json"
    if use_cache and cache_file.exists():
        return {"ok": True, "holidays": parse_holidays(json.loads(cache_file.read_text(encoding="utf-8")))}

    key = _holiday_key()
    if not key:
        return _fail("API_ERROR", "HOLIDAY_API_KEY가 설정되지 않았습니다. backend/.env를 확인하세요.")
    params = {"serviceKey": key, "solYear": str(year), "solMonth": f"{month:02d}",
              "_type": "json", "numOfRows": 50}
    try:
        resp = requests.get(HOLIDAY_URL, params=params, timeout=5)
        resp.raise_for_status()
        raw = resp.json()
    except requests.Timeout:
        return _fail("TIMEOUT", "공휴일 API가 5초 안에 응답하지 않았습니다.")
    except (requests.RequestException, ValueError) as e:
        return _fail("API_ERROR", f"공휴일 API 호출 실패: {e}")

    header = (raw.get("response") or {}).get("header") or {}
    if header.get("resultCode") != "00":
        return _fail("API_ERROR", f"공휴일 API 오류: {header.get('resultMsg', raw)}")

    if use_cache:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "holidays": parse_holidays(raw)}


def day_type_for(now: datetime, **holiday_kwargs) -> dict:
    """지금 시각에 쓸 시간표 요일 구분을 정한다. 화면의 '요일 구분' 기본값으로 쓴다.

    반환: {"day_type": "HOLIDAY", "date": date(2026,10,9), "holiday_name": "한글날", "holiday_checked": True}
    공휴일 API가 실패하면 요일만으로 정하고 holiday_checked=False로 알려 준다(사용자가 화면에서 고칠 수 있음).
    """
    d = operating_date(now)
    res = fetch_holidays(d.year, d.month, **holiday_kwargs)
    name = res["holidays"].get(d) if res["ok"] else None

    if name or d.weekday() == 6:
        day_type = "HOLIDAY"
    elif d.weekday() == 5:
        day_type = "SATURDAY"
    else:
        day_type = "WEEKDAY"
    return {"day_type": day_type, "date": d, "holiday_name": name, "holiday_checked": res["ok"]}


# ================================================================ CSV 시간표 (1~9호선)

@lru_cache(maxsize=1)
def _load_csv(path: str = str(CSV_PATH)):
    """CSV를 한 번만 읽어 두 가지 색인을 만든다.
    by_station[(호선, 요일, 역)] = [(열차, 출발, 방향, 종착), ...]
    by_train[(호선, 요일, 열차)]  = [(역, 도착, 출발), ...]  (시각 순)
    """
    by_station, by_train = defaultdict(list), defaultdict(list)
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            arr = int(r["arr"]) if r["arr"] else None
            dep = int(r["dep"]) if r["dep"] else None
            st = norm_station(r["station"])
            by_station[(r["line"], r["day"], st)].append((r["train"], dep, r["direction"], r["terminal"]))
            by_train[(r["line"], r["day"], r["train"])].append((st, arr, dep))
    for stops in by_train.values():
        stops.sort(key=lambda s: s[1] if s[1] is not None else s[2])
    return by_station, by_train


def csv_leg_trains(line_no: str, from_name: str, to_name: str, day_type: str,
                   *, csv_path: Path | str = CSV_PATH) -> dict:
    by_station, by_train = _load_csv(str(csv_path))
    day = CSV_DAY[day_type]
    f, t = norm_station(from_name), norm_station(to_name)
    if (line_no, day, f) not in by_station or (line_no, day, t) not in by_station:
        missing = from_name if (line_no, day, f) not in by_station else to_name
        return _fail("STATION_NOT_FOUND", f"{line_no}호선 시간표에 '{missing}'역이 없습니다.")

    reach, miss = [], []
    for train, dep, direction, terminal in by_station[(line_no, day, f)]:
        if dep is None:          # 이 역이 종착인 열차
            continue
        arrive = None
        for st, arr, dep2 in by_train[(line_no, day, train)]:
            when = arr if arr is not None else dep2
            if st == t and when is not None and when > dep:
                arrive = when      # 출발역 다음에 처음 나오는 도착역 (순환선은 같은 역을 두 번 지난다)
                break
        if arrive is not None:
            reach.append({"train": train, "depart": dep, "arrive": arrive, "terminal": terminal,
                          "direction": direction})
        else:
            miss.append({"train": train, "depart": dep, "terminal": terminal, "direction": direction})

    if not reach:
        return {"trains": [], "excluded": []}

    # 순환선에서 반대 방향으로 한 바퀴 돌아가는 열차는 빼고(가장 짧은 승차 시간의 1.5배+5분 초과),
    # 도착역 방향 열차 중 도착역까지 안 가는 열차만 '중간 종착'으로 본다.
    shortest = min(r["arrive"] - r["depart"] for r in reach)
    reach = [r for r in reach if r["arrive"] - r["depart"] <= shortest * 1.5 + 5]
    directions = {r["direction"] for r in reach}
    excluded = [
        {"train": m["train"], "depart": m["depart"], "terminal": m["terminal"], "reason": EXCLUDE_REASON}
        for m in miss if m["direction"] in directions
    ]
    trains = [
        {"train": r["train"], "depart": r["depart"], "arrive": r["arrive"], "terminal": r["terminal"],
         "estimated": False}
        for r in reach
    ]
    return {"trains": sorted(trains, key=lambda x: x["depart"]),
            "excluded": sorted(excluded, key=lambda x: x["depart"])}


# ================================================================ ODsay 시간표 (그 밖의 노선)

_ENTRY = re.compile(r"(\d{1,2})\(([^)]*)\)")


def parse_odsay_timetable(raw: dict, way_code: int, day_type: str, stations: list[str],
                          ride_minutes: int) -> dict:
    """ODsay subwayTimeTable 응답을 한 구간의 열차 목록으로 바꾼다.

    stations: 이 구간에서 지나는 역 이름(출발역 … 도착역). 종착역이 이 사이에 있으면 도착역까지 안 가는 열차다.
    """
    result = raw.get("result") or {}
    day_list = result.get(ODSAY_DAY[day_type]) or {}
    way = day_list.get("up" if way_code == 1 else "down") or {}
    middle = {norm_station(s) for s in stations[1:-1]}
    origin = norm_station(stations[0])

    trains, excluded = [], []
    for hour in way.get("time", []):
        h = int(hour["Idx"])
        for mm, terminal in _ENTRY.findall(hour.get("list", "")):
            depart = h * 60 + int(mm)
            term = norm_station(terminal)
            if term == origin:
                continue
            if term in middle:
                excluded.append({"train": None, "depart": depart, "terminal": terminal, "reason": EXCLUDE_REASON})
            else:
                trains.append({"train": None, "depart": depart, "arrive": depart + ride_minutes,
                               "terminal": terminal, "estimated": True})
    return {"trains": sorted(trains, key=lambda x: x["depart"]),
            "excluded": sorted(excluded, key=lambda x: x["depart"])}


# ================================================================ 한 구간 조회 (T6에서 쓰는 입구)

def leg_trains(leg: dict, day_type: str, *, csv_path: Path | str = CSV_PATH,
               odsay_cache_dir: Path | str = odsay_client.DEFAULT_CACHE_DIR,
               use_cache: bool = True) -> dict:
    """odsay_client.find_route()의 legs 원소 하나를 받아 그 구간의 열차 목록을 돌려준다.

    1~9호선이고 CSV에 두 역이 모두 있으면 CSV, 아니면 ODsay 시간표를 쓴다.
    """
    if day_type not in DAY_TYPES:
        raise ValueError(f"day_type은 {DAY_TYPES} 중 하나여야 합니다: {day_type}")
    base = {"line": leg["line"], "from": leg["from"], "to": leg["to"], "day_type": day_type}

    line_no = csv_line_no(leg["line"])
    if line_no:
        res = csv_leg_trains(line_no, leg["from"], leg["to"], day_type, csv_path=csv_path)
        if "trains" in res:
            return {"ok": True, "source": "CSV", **base, **res}
        # CSV에 역이 없으면 ODsay로 넘어간다

    tt = odsay_client.get_timetable(leg["from_id"], leg["way_code"],
                                    use_cache=use_cache, cache_dir=odsay_cache_dir)
    if not tt["ok"]:
        return tt
    res = parse_odsay_timetable(tt["raw"], leg["way_code"], day_type, leg["stations"], leg["ride_minutes"])
    return {"ok": True, "source": "ODSAY", **base, **res}
