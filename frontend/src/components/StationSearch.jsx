// 역 검색 입력칸 (#7, #8)
// 목록에서 고른 역만 value가 된다. 타이핑만 하고 고르지 않으면 null.

function StationSearch({ label, value, onChange }) {
  const [query, setQuery] = React.useState(value ? value.name : "");
  const [results, setResults] = React.useState([]);

  React.useEffect(() => {
    if (!query.trim() || (value && value.name === query)) {
      setResults([]);
      return;
    }
    let cancelled = false;
    searchStations(query)
      .then((list) => { if (!cancelled) setResults(list); })
      .catch(() => { if (!cancelled) setResults([]); });
    return () => { cancelled = true; };
  }, [query]);

  function handleType(e) {
    setQuery(e.target.value);
    if (value) onChange(null);
  }

  function choose(station) {
    onChange(station);
    setQuery(station.name);
    setResults([]);
  }

  return (
    <div>
      <label>{label}</label>
      <input value={query} onChange={handleType} placeholder="역 이름 일부 입력 (예: 홍대)" />
      {results.length > 0 && (
        <ul className="suggest">
          {results.map((s) => (
            <li key={s.name} onClick={() => choose(s)}>
              {s.name} <span className="muted">{s.lines.join(" · ")}</span>
            </li>
          ))}
        </ul>
      )}
      {value && <div className="chosen">✓ {value.name} ({value.lines.join(" · ")})</div>}
    </div>
  );
}
