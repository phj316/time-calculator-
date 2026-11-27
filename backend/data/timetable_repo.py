# #3 시간표 저장소 (공휴일 판정 포함) — 데이터 계층: 계산 규칙을 모름
#
# 공공데이터포털 "국토교통부_(TAGO)지하철정보" API로 역별·요일별·방향별 시간표를 가져온다.
# 1~9호선은 서울교통공사 열차운행시각표 CSV(오프라인)를 먼저 쓰고, 없으면 TAGO API로 넘어간다.
# 막차 고르기·환승 연결은 logic/reverse_calc.py, 중간 종착 열차 제외는 logic/train_filter.py 가 한다.
# 여기서는 받은 그대로 정리만 한다.
#
# 반환 형식: [{"depart": "23:08", "destination": "구파발"}, ...]   # 정렬은 logic에서
#
# 요일 구분: day_type_for(now) — 일요일·공휴일(특일 정보 API)이면 HOLIDAY, 새벽 4시 전은 전날 기준

import csv
import gzip
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

# 활용신청 상세 페이지의 End Point와 다르면 여기만 고친다
# 2026-11-04 확인: End Point는 SubwayInfo, 오퍼레이션 이름은 대문자 G로 시작 (소문자 get은 "서비스 없음" 코드 12)
SUBWAY_BASE_URL = "https://apis.data.go.kr/1613000/SubwayInfo"
HOLIDAY_URL = "https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo"
TIMEOUT_SECONDS = 5

DAY_TYPE_CODES = {"WEEKDAY": "01", "SATURDAY": "02", "HOLIDAY": "03"}

BACKEND = Path(__file__).resolve().parent.parent
CSV_PATH = BACKEND / "resources" / "timetable_seoul_1to9.csv.gz"   # scripts/build_timetable.py로 만든다
HOLIDAY_CACHE_DIR = BACKEND / "resources" / "holiday_cache"
CSV_DAY = {"WEEKDAY": "DAY", "SATURDAY": "SAT", "HOLIDAY": "END"}
SERVICE_DAY_START_HOUR = 4   # 지하철은 새벽 4시 전까지를 전날 운행으로 본다


class TimetableError(Exception):
    pass


# ================================================================ 구간 하나의 시간표 (T6에서 쓰는 입구)

def get_leg_departures(line: str, from_name: str, to_name: str, day_type: str, direction: str) -> list[dict]:
    """한 구간(갈아타지 않고 타는 구간)의 출발역 시간표.

    1~9호선이고 CSV에 두 역이 모두 있으면 CSV, 아니면 TAGO API.
    direction(U|D)은 TAGO를 쓸 때만 필요하다. ODsay 경로의 way_code 1 → "U", 2 → "D".
    도착역까지 가지 않는 열차도 섞여 있으므로 logic/train_filter.filter_trains로 걸러서 쓴다.
    """
    if day_type not in DAY_TYPE_CODES:
        raise ValueError(f"알 수 없는 요일 구분: {day_type}")
    line_no = _csv_line_no(line)
    if line_no and CSV_PATH.exists():
        trains = get_departures_csv(line_no, from_name, to_name, day_type)
        if trains is not None:
            return trains
    return get_departures(from_name, line, day_type, direction)


def uses_csv(line: str, from_name: str, to_name: str, day_type: str) -> bool:
    """get_leg_departures가 이 구간을 CSV(1~9호선)로 계산하는지. 아니면 TAGO."""
    line_no = _csv_line_no(line)
    if not line_no or not CSV_PATH.exists() or day_type not in CSV_DAY:
        return False
    by_station, _ = _load_csv(str(CSV_PATH))
    day = CSV_DAY[day_type]
    return all((line_no, day, _norm_station(n)) in by_station for n in (from_name, to_name))


# ================================================================ TAGO API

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
        if _same_station(item["subwayStationName"], station_name) and _same_line(item.get("subwayRouteName", ""), line):
            return item["subwayStationId"]
    raise TimetableError(f"시간표 역을 찾지 못함: {station_name} ({line})")


def _service_key() -> str | None:
    """공공데이터포털 일반 인증키 (TAGO·특일 정보 공통, 계정당 하나). 디코딩된 키를 넣는다."""
    key = os.environ.get("DATA_GO_KR_API_KEY") or os.environ.get("HOLIDAY_API_KEY")
    if key:
        return key
    try:
        from dotenv import load_dotenv

        load_dotenv(BACKEND / ".env")
    except ImportError:
        pass
    return os.environ.get("DATA_GO_KR_API_KEY") or os.environ.get("HOLIDAY_API_KEY")


def _call(operation: str, **params) -> list[dict]:
    service_key = _service_key()
    if not service_key:
        raise TimetableError("DATA_GO_KR_API_KEY가 설정되지 않음")
    # 디코딩된 일반 인증키를 넣어야 한다 (urlencode가 한 번 인코딩함)
    query = urllib.parse.urlencode({**params, "serviceKey": service_key, "_type": "json"})
    body = _get_json(f"{SUBWAY_BASE_URL}/{operation}?{query}")
    return _items(body, "시간표")


def _get_json(url: str) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as res:
            return json.loads(res.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise TimetableError(f"API 호출 실패: {e}") from e


def _items(body: dict, what: str) -> list[dict]:
    response = body.get("response", {})
    code = response.get("header", {}).get("resultCode")
    if code != "00":
        raise TimetableError(f"{what} API 오류 응답: {response.get('header')}")

    # 결과가 0건이면 items가 "", 1건이면 item이 dict로 온다
    items = response.get("body", {}).get("items") or {}
    item = items.get("item", [])
    return item if isinstance(item, list) else [item]


def _same_line(route_name: str, line: str) -> bool:
    """'서울 3호선' / '3호선', '경의중앙' / '경의중앙선', '공항' / '공항철도'처럼 표기 차이를 무시하고 비교
    (시간표 API는 '경의중앙'·'공항'·'수인분당'·'서해선'·'의정부',
     ODsay는 '경의중앙선'·'공항철도'·'수인.분당선'·'서해선(대곡-원시)'·'의정부경전철'로 준다)
    괄호 안 구간 설명, 가운데 점(. ·), 띄어쓰기, 끝의 '선'·'철도'·'경전철'을 빼고 비교한다."""
    strip = lambda s: re.sub(r"(경전철|선|철도)$", "", re.sub(r"^(수도권|서울)\s*|\s|\([^)]*\)|[.·]", "", s))
    return strip(route_name) == strip(line)


def _same_station(api_name: str, name: str) -> bool:
    """'김포공항역' / '김포공항', '전대.에버랜드' / '전대·에버랜드'처럼 끝의 '역', 괄호 설명, 가운데 점을 빼고 비교
    (시간표 API가 노선마다 다르게 적음)"""
    def strip(s: str) -> str:
        s = re.sub(r"\([^)]*\)|\s|[.·]", "", s)
        return s[:-1] if s.endswith("역") and len(s) > 2 else s
    return strip(api_name) == strip(name)


def _hhmmss_to_hhmm(value: str) -> str:
    """'230800' → '23:08'. 자정 넘은 열차가 '241000'처럼 오면 '00:10'으로 맞춘다."""
    value = str(value).zfill(6)
    hour, minute = int(value[:2]) % 24, int(value[2:4])
    return f"{hour:02d}:{minute:02d}"


# ================================================================ CSV 시간표 (1~9호선, 오프라인)

def _csv_line_no(line: str) -> str | None:
    """'3호선', '서울 3호선', '수도권 3호선' → '3'. CSV에 없는 노선(경의중앙선 등)은 None."""
    m = re.fullmatch(r"(?:수도권|서울)?\s*([1-9])호선", (line or "").strip())
    return m.group(1) if m else None


def _norm_station(name: str) -> str:
    """역 이름 비교용: 괄호 부분, 가운데 점, 끝의 '역'을 뗀다. '서울역' → '서울', '총신대입구(이수)' → '총신대입구',
    '전대·에버랜드' / '전대.에버랜드' → '전대에버랜드'"""
    name = re.sub(r"\(.*?\)|[.·]", "", name or "").strip()
    return name[:-1] if len(name) > 2 and name.endswith("역") else name


def _minutes_to_hhmm(minutes: int) -> str:
    """1468 → '00:28' (TAGO와 같은 표기: 자정 넘으면 00시부터)"""
    return f"{(minutes // 60) % 24:02d}:{minutes % 60:02d}"


@lru_cache(maxsize=1)
def _load_csv(path: str = str(CSV_PATH)):
    """CSV를 한 번만 읽어 두 가지 색인을 만든다. 시각은 분(자정 넘으면 1440 이상).
    by_station[(호선, 요일, 역)] = [(열차, 출발, 방향, 종착), ...]
    by_train[(호선, 요일, 열차)]  = [(역, 도착, 출발), ...]  (시각 순)
    """
    by_station, by_train = defaultdict(list), defaultdict(list)
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            arr = int(r["arr"]) if r["arr"] else None
            dep = int(r["dep"]) if r["dep"] else None
            st = _norm_station(r["station"])
            by_station[(r["line"], r["day"], st)].append((r["train"], dep, r["direction"], r["terminal"]))
            by_train[(r["line"], r["day"], r["train"])].append((st, arr, dep))
    for stops in by_train.values():
        stops.sort(key=lambda s: s[1] if s[1] is not None else s[2])
    return by_station, by_train


def get_departures_csv(line_no: str, from_name: str, to_name: str, day_type: str,
                       csv_path: Path | str = CSV_PATH) -> list[dict] | None:
    """CSV로 from → to 방향 열차의 출발 시각 목록. 두 역 중 하나라도 CSV에 없으면 None(→ TAGO로).

    방향은 '실제로 to에 도착하는 열차'의 방향으로 정하고, 그 방향 열차는 to까지 안 가더라도 모두 돌려준다.
    (못 가는 열차는 train_filter가 '목적지 미도달'로 걸러서 화면에 보여 준다)
    """
    by_station, by_train = _load_csv(str(csv_path))
    day = CSV_DAY[day_type]
    f, t = _norm_station(from_name), _norm_station(to_name)
    if (line_no, day, f) not in by_station or (line_no, day, t) not in by_station:
        return None

    departures, rides = [], []
    for train, dep, direction, terminal in by_station[(line_no, day, f)]:
        if dep is None:          # 이 역이 종착인 열차
            continue
        departures.append((dep, direction, terminal))
        for st, arr, dep2 in by_train[(line_no, day, train)]:
            when = arr if arr is not None else dep2
            if st == t and when is not None and when > dep:   # 출발 뒤 처음 나오는 도착역 (순환선 대비)
                rides.append((when - dep, direction))
                break
    if not rides:
        return []

    # 순환선(2·6호선)에서 반대로 한 바퀴 도는 방향은 빼고, 가장 짧게 가는 방향만 남긴다
    shortest = min(r for r, _ in rides)
    directions = {d for r, d in rides if r <= shortest * 1.5 + 5}
    return [
        {"depart": _minutes_to_hhmm(dep), "destination": terminal}
        for dep, direction, terminal in sorted(departures)
        if direction in directions
    ]


# ================================================================ 요일·공휴일

def operating_date(now: datetime) -> date:
    """지하철 운행 기준 날짜. 새벽 4시 전이면 전날이다 (토요일 00:30 → 금요일 막차 시간대)."""
    return (now - timedelta(hours=SERVICE_DAY_START_HOUR)).date()


def parse_holidays(body: dict) -> dict[date, str]:
    """특일 정보 응답 → {날짜: 공휴일 이름}"""
    result = {}
    for it in _items(body, "공휴일"):
        if it.get("isHoliday") == "Y":
            d = str(it["locdate"])
            result[date(int(d[:4]), int(d[4:6]), int(d[6:]))] = it.get("dateName", "")
    return result


def fetch_holidays(year: int, month: int, cache_dir: Path | str = HOLIDAY_CACHE_DIR) -> dict[date, str]:
    """한 달치 공휴일. 받은 달은 resources/holiday_cache/에 저장해 두고 다시 쓴다."""
    cache_file = Path(cache_dir) / f"holiday_{year}{month:02d}.json"
    if cache_file.exists():
        return parse_holidays(json.loads(cache_file.read_text(encoding="utf-8")))

    service_key = _service_key()
    if not service_key:
        raise TimetableError("DATA_GO_KR_API_KEY가 설정되지 않음")
    query = urllib.parse.urlencode({"serviceKey": service_key, "solYear": str(year),
                                    "solMonth": f"{month:02d}", "_type": "json", "numOfRows": 50})
    body = _get_json(f"{HOLIDAY_URL}?{query}")
    holidays = parse_holidays(body)   # 오류 응답이면 여기서 TimetableError
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return holidays


def day_type_for(now: datetime, cache_dir: Path | str = HOLIDAY_CACHE_DIR) -> dict:
    """지금 시각에 쓸 요일 구분. 화면 '요일 구분'의 기본값으로 쓴다.

    반환: {"dayType": "HOLIDAY", "date": "2026-10-09", "holidayName": "한글날", "holidayChecked": True}
    공휴일 API가 실패하면 요일만으로 정하고 holidayChecked=False (사용자가 화면에서 고칠 수 있음).
    """
    d = operating_date(now)
    try:
        name = fetch_holidays(d.year, d.month, cache_dir).get(d)
        checked = True
    except TimetableError:
        name, checked = None, False

    if name or d.weekday() == 6:
        day_type = "HOLIDAY"
    elif d.weekday() == 5:
        day_type = "SATURDAY"
    else:
        day_type = "WEEKDAY"
    return {"dayType": day_type, "date": d.isoformat(), "holidayName": name, "holidayChecked": checked}
