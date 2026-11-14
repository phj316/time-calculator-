# 🚇 막차시계

> 막차 시간을 거꾸로 계산해서, **술자리에서 언제 일어나야 하는지** 알려주는 서비스

출발역(술자리와 가장 가까운 역)과 도착역(집과 가장 가까운 역)을 고르면,
도착역까지 **실제로 가는** 마지막 열차 조합을 찾고 거기서 거꾸로 계산해 **일어날 시각**을 알려줍니다.

```
일어날 시각 = 막차 출발 시각 − 역까지 이동 시간 − 나갈 준비 시간
```

## 주요 기능

- **수도권 역 검색**: 650개 역. 일부만 입력해도 찾고("홍대" → 홍대입구), 줄임말도 됨("고터" → 고속터미널)
- **막차 역산**: 환승을 포함해 도착역까지 이어지는 가장 늦은 열차 조합을 찾고, 일어날 시각과 예상 소요 시간을 계산
- **위치로 출발역 찾기**: [내 위치로 찾기] 또는 술자리 장소 이름으로 근처 역을 찾고, 도착역을 골라 두면 근처 역마다 막차를 비교해 **가장 늦게 일어나도 되는 역**을 추천. 역까지 걷는 시간도 거리로 채워 줌. 다른 후보를 눌러 바꿀 수 있음
- **집 도착 목표 시각 (선택)**: "23:50까지"처럼 목표를 넣으면 그 시각까지 도착역에 닿는 가장 늦은 열차로 일어날 시각을 계산해 위에 보여 주고, 진짜 막차 결과는 아래에 같이 보여 줌. 비우면 지금처럼 막차 기준
- **중간 종착 열차 제외**: 도착역까지 가지 않는 열차(예: 병점행, 능곡행)는 빼고, 화면에 사유와 함께 표시
- **요일 자동 선택**: 오늘 날짜로 평일·토요일·휴일 시간표를 고름(공휴일 포함). 직접 바꿀 수도 있음
- **남은 시간 표시**: 여유 있음 / 곧 일어나야 함 / 지금 일어나기 / 막차 놓침
- **실패 안내**: 경로를 못 불러오면 [다시 시도] 버튼 표시

## 기술 스택

| 구분 | 사용 |
|---|---|
| 백엔드 | Python 3.10, FastAPI, Uvicorn |
| 프론트엔드 | HTML, CSS, JavaScript (빌드 도구 없음) |
| 경로 검색 | ODsay LAB API (지하철 경로, 역 검색) |
| 시간표 | 서울교통공사 1~9호선 열차운행시각표(CSV), 공공데이터포털 TAGO 지하철정보 API |
| 공휴일 | 공공데이터포털 한국천문연구원 특일 정보 API |
| 장소 검색 | 카카오 로컬 API (키워드로 장소 검색) |
| 역 목록·좌표 | 국가철도공단 전국 도시철도 역사정보 |
| 테스트 | pytest |

## 설치 및 실행

### 1. 받기

```powershell
git clone https://github.com/phj316/time-calculator-.git
cd time-calculator-
```

### 2. 가상환경 만들고 패키지 설치

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
```

### 3. API 키 넣기

`backend\.env.example`을 복사해 `backend\.env`를 만들고 키를 채웁니다. **`.env`는 커밋하지 마세요.**

```powershell
copy backend\.env.example backend\.env
```

| 키 | 용도 | 발급 |
|---|---|---|
| `ODSAY_API_KEY` | 지하철 경로 검색, 역 검색 | [ODsay LAB](https://lab.odsay.com) |
| `DATA_GO_KR_API_KEY` | 시간표(TAGO), 공휴일 판정 | [공공데이터포털](https://www.data.go.kr) |
| `HOLIDAY_API_KEY` | 공휴일 판정 (비우면 `DATA_GO_KR_API_KEY` 사용) | 공공데이터포털 |
| `KAKAO_REST_API_KEY` | 장소 이름으로 출발역 찾기 (비우면 장소 검색만 안 됨) | [카카오 개발자](https://developers.kakao.com) |
| `ODSAY_CACHE_ONLY` | `1`이면 ODsay를 부르지 않고 저장된 경로만 사용 | - |

> ⚠️ **ODsay 키는 등록된 IP에서만 동작합니다.**
> `ApiKeyAuthFailed` 오류가 나면 ODsay LAB의 애플리케이션 설정에서 **내 공인 IP**를 추가하세요.
> 와이파이를 바꾸면 IP도 바뀔 수 있습니다.

> 💡 **키가 없어도 실행해 볼 수 있습니다.**
> 저장된 경로(`backend/resources/odsay_cache`)는 키 없이 계산됩니다.
> 예: 홍대입구 → 대화, 왕십리 → 김포공항, 신도림 → 고속터미널, 천안 → 서울역

### 4. 서버 실행

```powershell
.venv\Scripts\python -m uvicorn main:app --app-dir backend --reload
```

처음 켤 때 시간표 파일을 읽느라 5초쯤 걸립니다. `Application startup complete.`가 뜨면 준비된 것입니다.

### 5. 접속해서 계산해 보기

브라우저에서 **http://localhost:8000** 에 접속합니다.

1. [시작하기]
2. 출발역 `홍대입구`, 도착역 `대화`를 입력하고 목록에서 고르기
3. [계산하기]
4. 일어날 시각, 탑승할 열차, 대곡 환승, 못 타는 열차(능곡행)가 표시되면 성공

> 백엔드(.py) 파일을 고친 뒤 반영이 안 되면 서버를 껐다(Ctrl+C) 다시 켜세요.

## 시연 모드

입력 화면 아래 **[시연 모드]** 를 펼치면 발표·테스트용 기능을 쓸 수 있습니다.

| 기능 | 설명 |
|---|---|
| 지금 시각 정하기 | 현재 시각을 바꿔서 계산. 예: 막차보다 늦은 시각을 넣으면 "오늘 막차를 놓쳤어" 화면 확인 |
| 경로 조회 실패 흉내 | 실패 화면과 [다시 시도] 확인. 다시 시도하면 정상으로 계산됨 |
| 예시 시간표로 계산 | API 없이 더미 시간표(홍대입구 → 대화)로 계산 |

## 테스트

```powershell
.venv\Scripts\python -m pytest backend\tests -q
```

## 역 목록 갱신

역 목록(`backend/resources/stations.json`)은 국가철도공단 데이터로 만듭니다.
ODsay 역 ID는 그 역을 처음 계산할 때 받아서 저장하므로, 목록을 만들 때는 API를 부르지 않습니다.

1. [공공데이터포털 전국도시철도역사정보표준데이터](https://www.data.go.kr/data/15013205/standard.do)에서 xlsx 받기
2. backend 폴더에서 실행:

```powershell
cd backend
..\.venv\Scripts\python scripts\convert_kric_stations.py 받은파일.xlsx
..\.venv\Scripts\python scripts\build_stations.py --offline
..\.venv\Scripts\python scripts\check_stations.py
```

## 폴더 구조

```
time-calculator-/
├── backend/
│   ├── main.py              # API 라우트, 시연 모드 처리, 화면 제공
│   ├── route_service.py     # 역 → 경로 → 시간표 → 막차 조합 (전체 흐름)
│   ├── logic/               # 계산 규칙 (역산, 종착 열차 제외, 상태 판정, 시간 변환)
│   ├── data/                # 외부 데이터 (역 목록, ODsay, 시간표·공휴일)
│   ├── resources/           # 역 목록, 시간표 CSV, API 응답 저장본
│   ├── scripts/             # 역 목록·시간표 생성 스크립트
│   └── tests/
├── frontend/
│   └── t2-flow/             # 화면 (메인, 입력, 결과)
└── docs/                    # 주차별 팀 활동지
```

## 팀 xia

| 이름 | 역할 |
|---|---|
| 박현준 | ODsay 경로 검색 연동, 요일별 시간표 조회, 실행 패키지 정리 |
| 손민석 | 시간 변환, 막차 역산·예상 소요 시간 계산, 종착 열차 제외, 통합 테스트 |
| 오지현 | 지하철 역 목록·검색, 입력 화면, 구간 타임라인 |
| 이주현 | 화면 흐름, 상태 판정, 결과 화면, 실패 경로 표시 |
