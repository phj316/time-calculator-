// backend 계산 API 호출 (ODsay를 직접 부르지 않음)

const API_TIMEOUT_MS = 5000; // AC-5: 5초 안에 응답이 없으면 실패

async function fetchJson(url, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), API_TIMEOUT_MS);
  try {
    const res = await fetch(url, { ...options, signal: controller.signal });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

function searchStations(query) {
  return fetchJson(`/api/stations?q=${encodeURIComponent(query)}`);
}

function getDefaultDayType() {
  return fetchJson("/api/default-day-type");
}

function calculate(form) {
  return fetchJson("/api/calculate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(form),
  });
}
