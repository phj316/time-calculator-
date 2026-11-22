# 막차시계 iOS 앱 (시연용)

웹 화면(`frontend/t2-flow`)을 [Capacitor](https://capacitorjs.com)로 감싼 아이폰 앱.
앱을 열면 **켜져 있는 서버의 화면을 그대로 띄운다** → 화면을 고쳐도 앱을 다시 만들 필요 없음 (새로고침만).

> 시연용. 앱스토어 출시용 설정이 아님 (http 접속을 모두 허용해 둠).

## 준비 (처음 한 번)
- Xcode 설치 (완료)
- 시뮬레이터로 볼 거면: Xcode → Settings → Components → **iOS** 다운로드 (몇 GB, 시간 걸림)
- 이 폴더에서 `npm install`

## 1. 서버 켜기
앱은 서버 화면을 띄우는 것뿐이라 **서버가 먼저 켜져 있어야** 한다.
```bash
cd ~/last-train/time-calculator-
.venv/bin/python -m uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
```

## 2. 앱이 열 주소 정하기 (`capacitor.config.json`의 `server.url`)
| 어디서 볼 거야? | 주소 |
|---|---|
| 맥의 시뮬레이터 | `http://localhost:8000/t2-flow/index.html` (기본값) |
| 진짜 아이폰 (맥과 같은 와이파이) | `http://맥IP:8000/t2-flow/index.html` — 맥 IP는 `ipconfig getifaddr en0` |
| 진짜 아이폰 (어디서나) | 무료 터널 주소 `https://….trycloudflare.com/t2-flow/index.html` |

주소를 바꾼 뒤에는 꼭: `npm run sync`

## 3. Xcode로 열고 실행
```bash
npm run open
```
1. 위쪽 기기 선택에서 시뮬레이터(iPhone …) 또는 케이블로 연결한 내 아이폰을 고른다
2. ▶ 버튼

### 진짜 아이폰에 깔 때 (무료 애플 계정)
1. 왼쪽 App → Signing & Capabilities → Team에서 내 애플 계정 고르기 (없으면 Add Account)
2. Bundle Identifier가 겹친다고 하면 `com.makchasigye.demo` 뒤에 아무 글자나 붙이기 (예: `.jh`)
3. 아이폰: 설정 → 개인정보 보호 및 보안 → **개발자 모드** 켜기 (재시동됨)
4. 처음 열 때 막히면: 설정 → 일반 → VPN 및 기기 관리 → 내 계정 → 신뢰
5. **무료 계정은 7일 뒤 앱이 안 열림** → 맥에 연결하고 ▶ 다시 누르면 7일 연장

## 폴더
```
mobile/
├── capacitor.config.json   # 앱 이름, 열 주소
├── package.json            # npm run sync / npm run open
└── ios/                    # Xcode 프로젝트 (Info.plist에 위치 권한 문구, http 허용)
```
