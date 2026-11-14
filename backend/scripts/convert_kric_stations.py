"""
국가철도공단 '전국 도시철도 역사정보' 엑셀 → resources/stations_source.csv (수도권만, 승객이 아는 노선 이름으로)
열: name, line, lat, lng  (lat·lng는 그 노선 역사의 위도·경도. 위치로 출발역 찾기에 씀)

받는 곳: 공공데이터포털 '전국도시철도역사정보표준데이터' (https://www.data.go.kr/data/15013205/standard.do)
         → 철도산업정보센터(data.kric.go.kr)에서 xlsx 내려받기 (예: 전체_도시철도역사정보_20260630.xlsx)

실행 (backend 폴더에서):
  python scripts/convert_kric_stations.py 받은파일.xlsx
  python scripts/build_stations.py --offline      ← ODsay 호출 없이 stations.json 생성 (역 ID는 계산할 때 받음)
  python scripts/check_stations.py

이 데이터는 노선을 철도 운영상 이름으로 적는다 (대화역 → '일산선', 1호선 대부분 → '경부선'·'경원선'·'경인선').
화면에 보이는 이름과 ODsay 노선 이름에 맞추려고 아래 LINE_MAP 으로 바꾼다.
엑셀은 표준 라이브러리로 읽는다 (openpyxl 설치 불필요).
"""

import csv
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent.parent / "resources" / "stations_source.csv"

# 데이터의 노선명 → 승객이 아는 노선 이름 (None이면 수도권이 아니거나 운행하지 않아 뺀다)
LINE_MAP = {
    "1호선": "1호선", "경부선": "1호선", "경인선": "1호선", "장항선": "1호선",
    "경원선": "1호선",  # 용산~왕십리 구간은 아래 GYEONGWON_JUNGANG 에서 경의중앙선으로
    "2호선": "2호선",
    "3호선": "3호선", "일산선": "3호선",
    "4호선": "4호선", "안산과천선": "4호선", "진접선": "4호선",
    "5호선": "5호선", "6호선": "6호선",
    "7호선": "7호선", "도시철도 7호선": "7호선",
    "8호선": "8호선", "수도권 광역철도 8호선": "8호선",
    "서울 도시철도 9호선": "9호선", "수도권  도시철도 9호선": "9호선", "수도권 도시철도 9호선": "9호선",
    "경의중앙선": "경의중앙선",
    "분당선": "수인분당선", "수인선": "수인분당선",
    "신분당선": "신분당선",
    "인천국제공항선": "공항철도",
    "경춘선": "경춘선", "경강선": "경강선", "서해선": "서해선",
    "우이신설선": "우이신설선",
    "수도권 경량도시철도 신림선": "신림선",
    "인천지하철 1호선": "인천1호선", "인천지하철 2호선": "인천2호선",
    "김포도시철도": "김포골드라인",
    "에버라인": "에버라인",
    "의정부": "의정부경전철",
    "자기부상철도": None,  # 인천공항 자기부상열차: 운행 중단
}
NON_METRO = re.compile(r"부산|대구|광주|대전|대경선|동해선")  # 수도권 밖 노선

# 경원선 중 경의중앙선만 서는 역 (1호선은 서울역~청량리를 지하로 가므로 이 구간을 지나지 않음)
GYEONGWON_JUNGANG = {"이촌", "서빙고", "한남", "옥수", "응봉", "왕십리"}
# 경원선 중 1호선과 경의중앙선이 같이 서는 역
GYEONGWON_BOTH = {"용산"}

# 같은 역인데 노선마다 이름을 다르게 적은 것 (괄호 앞 이름 기준)
NAME_FIX = {
    "서울": "서울역",               # 공항철도만 '서울'로 적음
    "이수": "총신대입구(이수)",      # 7호선은 '이수', 4호선은 '총신대입구(이수)' — 같은 환승역
}

# 원본 좌표가 틀린 역 → 직접 넣은 좌표 (위도, 경도)
# 양원(경의중앙선, 서울 중랑구)에 경북 봉화 양원역 좌표가 들어 있음 (2026-06-30 데이터, 2026-11-15 확인)
COORD_FIX = {
    ("양원", "경의중앙선"): (37.606596, 127.107208),
}
METRO_LAT, METRO_LNG = (36.5, 38.5), (126.0, 128.0)  # 수도권 범위 (벗어나면 원본 오류로 봄)

# 괄호 안 이름 중 줄임말로 쓰면 안 되는 것 ('신촌(지하)', '서울역(경의선)', '수원역(분당)')
BAD_ALIASES = {"지하", "경의선", "분당"}


def read_xlsx(path: Path) -> list[dict]:
    """첫 번째 시트를 [{열이름: 값}, ...] 으로 읽는다."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{ns}si"):
            shared.append("".join(t.text or "" for t in si.iter(f"{ns}t")))
    sheet = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))[0]

    rows = []
    for row in ET.fromstring(z.read(sheet)).iter(f"{ns}row"):
        cells = {}
        for c in row.iter(f"{ns}c"):
            col = 0
            for ch in re.match(r"[A-Z]+", c.get("r")).group():
                col = col * 26 + ord(ch) - 64
            v = c.find(f"{ns}v")
            if c.get("t") == "s" and v is not None:
                cells[col] = shared[int(v.text)]
            elif c.get("t") == "inlineStr":
                cells[col] = "".join(t.text or "" for t in c.iter(f"{ns}t"))
            else:
                cells[col] = v.text if v is not None else ""
        if cells:
            rows.append([cells.get(i, "") for i in range(1, max(cells) + 1)])
    header = [h.strip() for h in rows[0]]
    return [dict(zip(header, r)) for r in rows[1:]]


def clean_name(raw: str) -> str:
    """'대화역' → '대화', '신창(순천향대)역' → '신창(순천향대)', '수원역(분당)' → '수원', '신촌(지하)' → '신촌'.
    '서울역'은 역 이름 자체라 그대로."""
    name = raw.strip()
    for bad in BAD_ALIASES:
        name = name.replace(f"({bad})", "")
    if name.endswith("역") and name != "서울역":
        name = name[:-1]
    base, paren = re.match(r"([^(]*)(.*)", name).groups()  # 괄호 앞 이름 끝의 '역'도 뗀다
    base = base.strip()
    if base.endswith("역") and base != "서울역":
        base = base[:-1]
    if base in NAME_FIX:
        return NAME_FIX[base]
    return (base + paren).strip()


def base_name(name: str) -> str:
    return re.sub(r"\([^)]*\)", "", name).strip()


def convert(rows: list[dict]) -> tuple[list[tuple[str, str]], dict]:
    pairs, seen, skipped = [], set(), {}
    for r in rows:
        line_raw = (r.get("노선명") or "").strip()
        if NON_METRO.search(line_raw):
            continue
        if line_raw not in LINE_MAP:
            skipped[line_raw] = skipped.get(line_raw, 0) + 1
            continue
        line = LINE_MAP[line_raw]
        if line is None:
            continue
        name = clean_name(r.get("역사명") or "")
        if not name:
            continue

        lines = [line]
        if line_raw == "경원선":
            if base_name(name) in GYEONGWON_JUNGANG:
                lines = ["경의중앙선"]
            elif base_name(name) in GYEONGWON_BOTH:
                lines = ["1호선", "경의중앙선"]

        for ln in lines:
            key = (base_name(name), ln)
            if key not in seen:
                seen.add(key)
                pairs.append((name, ln))
    return pairs, skipped


def station_coords(rows: list[dict]) -> dict[tuple[str, str], tuple[float, float]]:
    """(역 이름(괄호 앞), 데이터 노선명) → (위도, 경도). 같은 이름이 다른 곳에 있을 수 있어서
    (예: 5호선 양평 / 경의중앙선 양평) 역 이름만이 아니라 노선까지 묶어서 기억한다. 좌표가 없거나 이상하면 뺀다."""
    coords = {}
    for r in rows:
        try:
            lat, lng = float(r.get("역위도") or ""), float(r.get("역경도") or "")
        except ValueError:
            continue
        if not (METRO_LAT[0] < lat < METRO_LAT[1] and METRO_LNG[0] < lng < METRO_LNG[1]):
            continue  # 수도권 밖 좌표: 원본 오류 (필요하면 COORD_FIX 에 직접 넣는다)
        key = (base_name(clean_name(r.get("역사명") or "")), (r.get("노선명") or "").strip())
        coords.setdefault(key, (round(lat, 6), round(lng, 6)))
    return coords


def coords_for(name: str, line: str, rows_coords: dict, line_raws: dict) -> tuple[float, float] | None:
    """변환된 (역, 승객용 노선)의 좌표. 그 노선이 된 원래 노선명들 중 좌표가 있는 것을 쓴다."""
    for raw in line_raws.get(line, []):
        found = rows_coords.get((base_name(name), raw))
        if found:
            return found
    return None


def main():
    if len(sys.argv) < 2:
        sys.exit("사용법: python scripts/convert_kric_stations.py 받은파일.xlsx")
    rows = read_xlsx(Path(sys.argv[1]))
    pairs, skipped = convert(rows)
    coords = station_coords(rows)
    line_raws = {}  # 승객용 노선 → 원래 노선명들 (경원선은 경의중앙선이 되기도 함)
    for raw, line in LINE_MAP.items():
        if line:
            line_raws.setdefault(line, []).append(raw)
    line_raws["경의중앙선"].append("경원선")

    no_coords = []
    with open(OUTPUT, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "line", "lat", "lng"])
        for name, line in pairs:
            found = COORD_FIX.get((base_name(name), line)) or coords_for(name, line, coords, line_raws)
            if not found:
                no_coords.append(f"{name} {line}")
            w.writerow([name, line, *(found or ("", ""))])

    print(f"원본 {len(rows)}행 → 수도권 역·노선 {len(pairs)}개, 역 {len({base_name(n) for n, _ in pairs})}개")
    print(f"저장: {OUTPUT}")
    if skipped:
        print("[확인 필요] LINE_MAP 에 없는 노선 (뺐음):", ", ".join(f"{k}({v})" for k, v in skipped.items()))
    if no_coords:
        print(f"[확인 필요] 좌표가 없는 역 {len(no_coords)}개:", ", ".join(no_coords))


if __name__ == "__main__":
    main()
