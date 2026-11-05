// 결과 화면 (#11)

const STATUS_LABEL = {
  OK: "여유 있음",
  SOON: "곧 일어나야 함",
  NOW: "지금 일어나세요",
  MISSED: "막차 놓침",
};

function ResultPage({ form, onBack }) {
  const [state, setState] = React.useState({ loading: true, result: null, error: false });

  function load(isRetry = false) {
    // 다시 시도할 때 이전 결과가 남지 않도록 비운다 (AC-5)
    setState({ loading: true, result: null, error: false });
    // 시연 모드 '실패 흉내'는 첫 요청에만 적용한다. 다시 시도하면 실제 장애가 풀린 것처럼 정상 계산된다
    calculate(isRetry ? { ...form, simulateFailure: false } : form)
      .then((result) => setState({ loading: false, result, error: false }))
      .catch(() => setState({ loading: false, result: null, error: true }));
  }

  React.useEffect(() => load(), []);

  const { loading, result, error } = state;

  return (
    <main>
      <h1>{form.departure} → {form.arrival}</h1>

      {loading && <div className="card muted">계산 중…</div>}

      {error && (
        <div className="card">
          <p className="error">경로를 불러오지 못했습니다. 다시 시도해 주세요</p>
          <button onClick={() => load(true)}>다시 시도</button>
        </div>
      )}

      {result && result.isDummy && (
        <div className="banner">더미 경로입니다 (ODsay 연동 전). 시각 계산만 입력값을 반영합니다.</div>
      )}

      {result && result.status === "MISSED" && (
        <div className="card">
          <span className="status MISSED">MISSED</span>
          <p className="error">오늘 막차를 놓쳤습니다</p>
          <div className="muted">기준 시각 {result.now}</div>
        </div>
      )}

      {result && result.status !== "MISSED" && (
        <div className="card">
          <span className={`status ${result.status}`}>{STATUS_LABEL[result.status]}</span>
          <div className="muted" style={{ marginTop: 8 }}>역으로 출발해야 할 시각</div>
          <div className="big">{result.wakeUpTime}</div>
          <div>예상 소요 시간 <strong>{result.totalMinutes}분</strong></div>
          <div className="muted">기준 시각 {result.now}</div>
        </div>
      )}

      {result && (
        <div className="card">
          <div className="muted" style={{ marginBottom: 8 }}>탑승 열차</div>
          <RouteTimeline route={result.selectedRoute} excluded={result.excludedTrains} />
        </div>
      )}

      <button className="secondary" onClick={onBack}>입력 다시 하기</button>
    </main>
  );
}
