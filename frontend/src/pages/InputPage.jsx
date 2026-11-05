// 입력 화면 (#8)

// 공휴일 판정은 서버(/api/default-day-type)가 한다. 이 함수는 응답 전과 호출 실패 때 쓰는 요일 기준 값.
function defaultDayType(date = new Date()) {
  const day = date.getDay();
  if (day === 0) return "HOLIDAY";
  if (day === 6) return "SATURDAY";
  return "WEEKDAY";
}

function InputPage({ initial, onSubmit }) {
  const [departure, setDeparture] = React.useState(initial ? initial.departureStation : null);
  const [arrival, setArrival] = React.useState(initial ? initial.arrivalStation : null);
  const [dayType, setDayType] = React.useState(initial ? initial.dayType : defaultDayType());
  const [walkMinutes, setWalkMinutes] = React.useState(initial ? initial.walkMinutes : 7);
  const [bufferMinutes, setBufferMinutes] = React.useState(initial ? initial.bufferMinutes : 5);
  const [demoNow, setDemoNow] = React.useState(initial ? initial.now || "" : "");
  const [simulateFailure, setSimulateFailure] = React.useState(initial ? initial.simulateFailure : false);

  const dayTypeTouched = React.useRef(false); // 사용자가 직접 고른 요일은 서버 응답으로 덮어쓰지 않는다

  // 처음 열릴 때만 서버에 묻는다. 결과 화면에서 돌아오면(initial 있음) 고른 값을 유지한다.
  React.useEffect(() => {
    if (initial) return;
    let cancelled = false;
    getDefaultDayType()
      .then((res) => { if (!cancelled && !dayTypeTouched.current) setDayType(res.dayType); })
      .catch(() => {}); // 실패하면 defaultDayType() 값을 그대로 쓴다
    return () => { cancelled = true; };
  }, []);

  function chooseDayType(e) {
    dayTypeTouched.current = true;
    setDayType(e.target.value);
  }

  const canSubmit = departure && arrival;

  function submit() {
    onSubmit({
      departure: departure.name,
      arrival: arrival.name,
      departureStation: departure,
      arrivalStation: arrival,
      dayType,
      walkMinutes: Number(walkMinutes) || 0,
      bufferMinutes: Number(bufferMinutes) || 0,
      now: demoNow || null,
      simulateFailure,
    });
  }

  return (
    <main>
      <h1>막차연산알림</h1>
      <div className="card">
        <StationSearch label="출발역 (술자리와 가장 가까운 역)" value={departure} onChange={setDeparture} />
        <StationSearch label="도착역 (집과 가장 가까운 역)" value={arrival} onChange={setArrival} />

        <label>요일 구분</label>
        <select value={dayType} onChange={chooseDayType}>
          <option value="WEEKDAY">평일</option>
          <option value="SATURDAY">토요일</option>
          <option value="HOLIDAY">휴일</option>
        </select>

        <div className="row">
          <div>
            <label>출발역까지 도보 (분)</label>
            <input type="number" min="0" value={walkMinutes} onChange={(e) => setWalkMinutes(e.target.value)} />
          </div>
          <div>
            <label>여유 시간 (분)</label>
            <input type="number" min="0" value={bufferMinutes} onChange={(e) => setBufferMinutes(e.target.value)} />
          </div>
        </div>

        <button disabled={!canSubmit} onClick={submit}>계산하기</button>
      </div>

      <div className="card demo">
        <div className="muted">시연 모드 (개발·발표용)</div>
        <label>현재 시각 지정 (비우면 실제 시각)</label>
        <input type="time" value={demoNow} onChange={(e) => setDemoNow(e.target.value)} />
        <label className="check">
          <input type="checkbox" checked={simulateFailure} onChange={(e) => setSimulateFailure(e.target.checked)} />
          경로 조회 실패 흉내 (AC-5)
        </label>
      </div>
    </main>
  );
}
