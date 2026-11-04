<!-- AI 사용 기록 -->


## 2026-11-03 오지현 — T1 지하철 역 목록 데이터 정리

- 도구: Claude
- 요청: T1 완료 조건(역명·노선·ODsay 역 ID JSON, 일부 입력 검색)에 맞는 데이터 생성 방법과 스크립트 작성
- 결과: `backend/scripts/build_stations.py`(CSV → ODsay searchStation → stations.json, 응답 캐시), `backend/scripts/check_stations.py`(완료 조건 검사), `backend/tests/test_build_stations.py`, 시험용 `backend/resources/stations_source.csv`
- 직접 확인할 것: 실제 ODsay 키로 실행해 `check_stations.py` 전부 통과하는지, ID를 못 찾은 역의 노선 이름 표기
