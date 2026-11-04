"""서울교통공사 열차운행시각표 CSV(약 32MB)를 레포에 올릴 수 있는 작은 파일로 줄인다. (#3)

사용법 (backend 폴더에서):
    python scripts/build_timetable.py resources/raw/서울교통공사_서울_도시철도_열차운행시각표_20260901.csv

결과: resources/timetable_seoul_1to9.csv.gz
- 필요한 열만 남긴다: 호선, 역명, 요일, 방향, 열차코드, 도착(분), 출발(분), 종착역
- 시각은 "분" 정수로 바꾼다 (#1 규칙: 자정을 넘기면 24:00 = 1440분 이상)
  · 출발은 내림(23:48:30 → 23:48), 도착은 올림(24:40:30 → 24:41)
    → 실제보다 늦게 출발하거나 일찍 도착한다고 계산하지 않도록 안전한 쪽으로 반올림
원본 CSV(resources/raw/)는 .gitignore로 레포에 올리지 않는다.
"""
import csv
import gzip
import math
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "resources" / "timetable_seoul_1to9.csv.gz"
COLUMNS = ["line", "station", "day", "direction", "train", "arr", "dep", "terminal"]


def to_minutes(text: str, rounding) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    h, m, *s = (int(x) for x in text.split(":"))
    return str(rounding(h * 60 + m + (s[0] if s else 0) / 60))


def main(src: str) -> None:
    rows = 0
    with open(src, encoding="cp949", newline="") as f_in, gzip.open(
        OUT, "wt", encoding="utf-8", newline=""
    ) as f_out:
        reader = csv.DictReader(f_in)
        writer = csv.writer(f_out)
        writer.writerow(COLUMNS)
        for r in reader:
            writer.writerow([
                r["호선"].strip(),
                r["역사명"].strip(),
                r["주중주말"].strip(),          # DAY / SAT / END
                r["방향"].strip(),              # UP / DOWN / IN / OUT
                r["열차코드"].strip(),
                to_minutes(r["열차도착시간"], math.ceil),
                to_minutes(r["열차출발시간"], math.floor),
                r["도착역"].strip(),            # 이 열차의 종착역
            ])
            rows += 1
    print(f"{rows:,}행 → {OUT} ({OUT.stat().st_size / 1_000_000:.1f}MB)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("사용법: python scripts/build_timetable.py <원본 CSV 경로>")
    main(sys.argv[1])
