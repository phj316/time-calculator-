// 구간 타임라인 (#9)

function RouteTimeline({ route, excluded }) {
  return (
    <div>
      <ul className="timeline">
        {route.segments.map((seg, i) => (
          <li key={i}>
            <strong>{seg.depart}</strong> {seg.from} → <strong>{seg.arrive}</strong> {seg.to}
            <div className="muted">
              {seg.line}
              {i < route.segments.length - 1 && ` · ${seg.to}에서 환승`}
            </div>
          </li>
        ))}
      </ul>
      {excluded.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <div className="muted">제외된 열차</div>
          <ul className="timeline">
            {excluded.map((t, i) => (
              <li key={i} className="muted">
                {t.line} {t.depart} {t.destination}행 — {t.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
