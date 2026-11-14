"""
T1 지하철 역 목록 데이터 정리 — stations.json 생성 스크립트

하는 일
  1. resources/stations_source.csv (역명, 노선) 를 읽는다
  2. 역마다 ODsay 역 검색 API(searchStation)를 호출해 노선별 ODsay 역 ID를 찾는다
     - 응답은 resources/odsay_cache/searchStation/ 에 저장해서 다시 부르지 않는다 (무료 호출량 절약)
  3. 같은 역명끼리 묶고, 검색용 이름(searchKey)과 줄임말(aliases)을 붙여
     resources/stations.json 으로 저장한다

stations.json 항목 모양 (화면·main.py가 쓰는 name/lines 형식을 그대로 유지, ID 숫자는 예시)
  {
    "name": "홍대입구",
    "lines": ["2호선", "공항철도", "경의중앙선"],
    "odsayIds": {"2호선": 239, "공항철도": 4206, "경의중앙선": 1263},
    "searchKey": "홍대입구",
    "aliases": ["홍대"],
    "coords": {"2호선": [37.557, 126.924], ...}   ← 노선별 [위도, 경도] (원본 CSV에 lat·lng 열이 있을 때)
  }

실행 방법 (backend 폴더에서)
  기본 (ODsay 호출 0번, 역 ID는 계산할 때 받음 — route_service._station_odsay_ids):
    python scripts/build_stations.py --source resources/전체역.csv --offline
    python scripts/check_stations.py   ← 완료 조건 검사
  ID까지 미리 다 받기 (역마다 ODsay 호출, 호출량 주의):
    1) backend/.env 파일에 ODSAY_API_KEY=발급받은키 를 적는다 (커밋 금지!)
    2) python scripts/build_stations.py --source resources/전체역.csv

옵션
  --source 경로   다른 CSV 사용 (예: 서울 열린데이터광장에서 받은 전체 역 목록)
  --offline       API를 부르지 않고 캐시에 있는 것만 사용
"""

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
RESOURCES = BACKEND_DIR / "resources"
DEFAULT_SOURCE = RESOURCES / "stations_source.csv"
OUTPUT = RESOURCES / "stations.json"
CACHE_DIR = RESOURCES / "odsay_cache" / "searchStation"
ODSAY_URL = "https://api.odsay.com/v1/api/searchStation"
TIMEOUT_SEC = 5  # T3와 같은 기준: 5초 안에 응답 없으면 실패
CITY_CODE_SEOUL_METRO = 1000  # 수도권 (data/odsay_client.py 와 같은 값)

# 화면/검색에서 쓸 줄임말. 시연·테스트에 쓰는 역 위주로 필요할 때 추가한다.
ALIASES = {
    "홍대입구": ["홍대"],
    "고속터미널": ["고터"],
    "김포공항": ["김포"],
}

# 데이터마다 노선 이름이 조금씩 달라서 하나로 맞춘다.
LINE_ALIASES = {
    "경의선": "경의중앙선",
    "중앙선": "경의중앙선",
    "경의·중앙선": "경의중앙선",
    "분당선": "수인분당선",
    "수인선": "수인분당선",
    "수인·분당선": "수인분당선",
    "수인.분당선": "수인분당선",  # ODsay 표기
    "공항철도1호선": "공항철도",
    "인천국제공항철도": "공항철도",
    "공항선": "공항철도",
    "신분당": "신분당선",
}


# ---------------------------------------------------------------- 이름 정리

def normalize_line(line: str) -> str:
    """'수도권 2호선', '02호선', '2' → '2호선' 처럼 노선 이름을 통일"""
    s = line.strip().replace(" ", "")
    s = re.sub(r"^(수도권|서울|서울지하철)", "", s)
    m = re.fullmatch(r"0?(\d)(호선)?", s)
    if m:
        return f"{m.group(1)}호선"
    return LINE_ALIASES.get(s, s)


def split_name(name: str):
    """'총신대입구(이수)' → ('총신대입구', ['이수']) : 괄호 안 이름은 줄임말로"""
    name = name.strip()
    extra = re.findall(r"\(([^)]*)\)", name)
    base = re.sub(r"\([^)]*\)", "", name).strip()
    return base, [e.strip() for e in extra if e.strip()]


def search_key(text: str) -> str:
    """검색 비교용: 공백·괄호·가운뎃점 제거, 끝의 '역' 제거 (검색어와 데이터에 똑같이 적용하므로 '서울역'→'서울'이어도 결과는 같음)"""
    s = re.sub(r"[\s()·.\-]", "", text)
    if s.endswith("역") and len(s) > 2:
        s = s[:-1]
    return s


# ---------------------------------------------------------------- 원본 CSV 읽기

def read_source(path: Path):
    """CSV에서 (역명, 노선) 목록을 읽는다. 열 이름이 달라도 '역명/역사명/name', '호선/노선/line'을 찾아 쓴다."""
    for enc in ("utf-8-sig", "cp949"):
        try:
            with open(path, encoding=enc, newline="") as f:
                rows = list(csv.DictReader(f))
            break
        except UnicodeDecodeError:
            continue
    else:
        sys.exit(f"[오류] {path} 인코딩을 읽을 수 없어요 (utf-8 또는 cp949로 저장해 주세요)")

    if not rows:
        sys.exit(f"[오류] {path} 에 데이터가 없어요")

    cols = rows[0].keys()
    name_col = next((c for c in cols if c.strip().lower() in ("name", "역명", "역사명", "전철역명")), None)
    line_col = next((c for c in cols if c.strip().lower() in ("line", "호선", "노선", "노선명", "호선명")), None)
    if not name_col or not line_col:
        sys.exit(f"[오류] 역명/노선 열을 못 찾았어요. 현재 열 이름: {list(cols)}")

    pairs, seen = [], set()
    for r in rows:
        name, line = (r[name_col] or "").strip(), (r[line_col] or "").strip()
        if not name or not line:
            continue
        key = (name, normalize_line(line))
        if key not in seen:
            seen.add(key)
            pairs.append(key)
    return pairs


def read_coords(path: Path) -> dict[tuple[str, str], list[float]]:
    """원본 CSV에 lat·lng 열이 있으면 (역명, 노선) → [위도, 경도]. 열이 없으면 빈 dict.
    같은 이름이 다른 곳에 있을 수 있어서(5호선 양평 / 경의중앙선 양평) 노선별로 따로 둔다."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    coords = {}
    for r in rows:
        try:
            lat, lng = float(r.get("lat") or ""), float(r.get("lng") or "")
        except ValueError:
            continue
        coords[((r.get("name") or "").strip(), normalize_line(r.get("line") or ""))] = [lat, lng]
    return coords


# ---------------------------------------------------------------- ODsay 호출 (+캐시)

def load_env():
    """backend/.env 의 KEY=VALUE 를 환경변수로 읽는다 (별도 라이브러리 없이)"""
    env_file = BACKEND_DIR / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in raw and not raw.strip().startswith("#"):
                k, v = raw.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def search_station(name: str, api_key, offline: bool):
    """역 이름으로 ODsay 지하철역 검색. 캐시가 있으면 캐시 사용. 실패하면 None."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"{name}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    if offline or not api_key:
        return None

    params = urllib.parse.urlencode({
        "lang": 0, "stationName": name, "CID": CITY_CODE_SEOUL_METRO,
        "stationClass": 2, "apiKey": api_key,
    })
    try:
        with urllib.request.urlopen(f"{ODSAY_URL}?{params}", timeout=TIMEOUT_SEC) as res:
            data = json.loads(res.read().decode("utf-8"))
    except Exception as e:  # 타임아웃, 네트워크 오류 등
        print(f"  [실패] {name}: {e}")
        return None

    if "error" in data:  # 키 오류, 호출량 초과 등은 캐시에 저장하지 않음
        print(f"  [API 오류] {name}: {data['error']}")
        return None

    cache_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    time.sleep(0.1)  # 너무 빠르게 연속 호출하지 않기
    return data


def find_odsay_id(response, name: str, line: str):
    """검색 결과에서 역 이름과 노선이 모두 맞는 역의 ID를 고른다."""
    if not response:
        return None
    stations = (response.get("result") or {}).get("station") or []
    want_name = search_key(split_name(name)[0])
    for st in stations:
        st_name = search_key(split_name(str(st.get("stationName", "")))[0])
        st_line = normalize_line(str(st.get("laneName", "")))
        if st_name == want_name and st_line == line:
            return int(st["stationID"])
    return None


# ---------------------------------------------------------------- 실행

def build(source: Path, offline: bool):
    load_env()
    api_key = os.environ.get("ODSAY_API_KEY")
    if not api_key and not offline:
        print("[안내] ODSAY_API_KEY가 없어서 캐시에 있는 역만 ID를 채워요. backend/.env 를 확인해 주세요.\n")

    pairs = read_source(source)
    coords = read_coords(source)
    print(f"원본: {source.name} — 역·노선 {len(pairs)}개, 좌표 {len(coords)}개\n")

    grouped = {}   # 역명 → 항목
    missing = []   # ID를 못 찾은 (역, 노선)
    for name, line in pairs:
        base, extra = split_name(name)
        item = grouped.setdefault(base, {
            "name": base,
            "lines": [],
            "odsayIds": {},
            "searchKey": search_key(base),
            "aliases": [],
        })
        for a in extra + ALIASES.get(base, []):
            if a not in item["aliases"]:
                item["aliases"].append(a)

        odsay_id = find_odsay_id(search_station(base, api_key, offline), name, line)
        if odsay_id is None:
            missing.append(f"{base} {line}")
        item["lines"].append(line)
        item["odsayIds"][line] = odsay_id
        if (name, line) in coords:
            item.setdefault("coords", {})[line] = coords[(name, line)]

    stations = sorted(grouped.values(), key=lambda s: s["name"])
    OUTPUT.write_text(json.dumps(stations, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"저장: {OUTPUT.relative_to(BACKEND_DIR)} — 역 {len(stations)}개, 노선 {len(pairs)}개")
    if missing and offline:
        # 역 ID는 계산할 때 받는 방식이라(route_service._station_odsay_ids) 비어 있어도 된다
        print(f"\n[안내] ODsay ID가 비어 있는 노선 {len(missing)}개 - 그 역을 처음 계산할 때 ODsay 역 검색으로 받아요.")
    elif missing:
        print(f"\n[확인 필요] ODsay ID를 못 찾은 {len(missing)}개 (odsayIds 값이 null):")
        for m in missing:
            print("  -", m)
        print("  → 역 이름 표기나 노선 이름이 ODsay와 다른지 캐시 파일을 열어 확인해 주세요.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="T1: stations.json 생성")
    p.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    p.add_argument("--offline", action="store_true")
    args = p.parse_args()
    build(args.source, args.offline)
