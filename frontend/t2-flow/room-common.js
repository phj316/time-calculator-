// 그룹 방 화면(room-new.html, room.html) 공통 도우미
// - 서버 호출, 역 자동완성, 장소 찾기(현재 위치 → 안 되면 장소 검색), 내 방 정보 저장, 캘린더 알림 링크
// 사용자 입력(닉네임 등)은 항상 textContent로 넣는다 (innerHTML 금지)

const $ = id => document.getElementById(id);

// ----- 서버 호출 -----
async function api(path, { method = 'GET', body, token, timeoutMs = 15000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const headers = {};
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (token) headers['X-Member-Token'] = token;
    const res = await fetch(path, {
      method, headers, signal: controller.signal,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      const err = new Error('HTTP ' + res.status);
      err.status = res.status;
      err.detail = data && data.detail;
      throw err;
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}
const errorMessage = (err, fallback) =>
  (err && err.detail && err.detail.message) || (err && err.name === 'AbortError' ? '응답이 너무 늦어. 다시 해 줘' : fallback);

// ----- 모임 종류 (방 제목 앞 이모티콘) -----
// 서버(backend/main.py의 RoomCreateRequest.kind)와 id 목록을 맞춰야 함
const ROOM_KINDS = [
  { id: 'drink',  emoji: '🍻', label: '술' },
  { id: 'meal',   emoji: '🍚', label: '밥' },
  { id: 'cafe',   emoji: '☕', label: '카페' },
  { id: 'show',   emoji: '🎤', label: '공연' },
  { id: 'movie',  emoji: '🎬', label: '영화' },
  { id: 'game',   emoji: '🎮', label: '놀이' },
  { id: 'sports', emoji: '⚽', label: '운동' },
  { id: 'etc',    emoji: '🎉', label: '기타' },
];
// 종류 id → 이모티콘 (모르는 값이거나 예전 방이면 🍻)
const kindEmoji = id => (ROOM_KINDS.find(k => k.id === id) || ROOM_KINDS[0]).emoji;
// 화면에 보일 그룹 이름: 방장이 정한 모임 이름 → 없으면 모임 장소 이름
const groupTitle = r => (r && (r.name || r.placeLabel)) || '모임 방';

// ----- 내 방 정보 (로그인 대신 이 폰에 토큰 저장) -----
const memberKey = code => 'makcha-room:' + code.toUpperCase();
function loadMembership(code) {
  try { return JSON.parse(localStorage.getItem(memberKey(code)) || 'null'); } catch (e) { return null; }
}
function saveMembership(code, memberId, token, extra = {}) {
  try {
    const prev = JSON.parse(localStorage.getItem(memberKey(code)) || 'null') || {};
    localStorage.setItem(memberKey(code), JSON.stringify({ ...prev, ...extra, memberId, token, code: code.toUpperCase() }));
  } catch (e) { /* 저장이 안 되면 이번만 */ }
}
function forgetMembership(code) {
  try { localStorage.removeItem(memberKey(code)); } catch (e) { /* 무시 */ }
}
// 끝난 방으로 표시 (서버에서 방이 사라졌을 때). 지우지 않고 '종료된 그룹'에 회색으로 남김
function markRoomEnded(code) {
  try {
    const r = JSON.parse(localStorage.getItem(memberKey(code)) || 'null');
    if (r) localStorage.setItem(memberKey(code), JSON.stringify({ ...r, ended: true }));
  } catch (e) { /* 무시 */ }
}
// 이 폰으로 들어가 있는 방 (최근 순). 끝난 방도 ended: true로 같이 돌려줌
// 끝난 방 = 서버에서 사라졌다고 표시했거나(ended), 끝나는 시각(expiresAt, 다음 새벽 4시)이 지남
function myRooms() {
  const rooms = [];
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (!key || !key.startsWith('makcha-room:')) continue;
      const r = JSON.parse(localStorage.getItem(key) || 'null');
      if (!r) continue;
      const expired = !!r.expiresAt && new Date(r.expiresAt).getTime() <= Date.now();
      rooms.push({ code: r.code || key.slice('makcha-room:'.length), placeLabel: r.placeLabel, name: r.name, kind: r.kind,
                   nickname: r.nickname, seenAt: r.seenAt || 0, expiresAt: r.expiresAt,
                   memberId: r.memberId, token: r.token, ended: !!r.ended || expired });
    }
  } catch (e) { /* 저장소를 못 쓰면 빈 목록 */ }
  return rooms.sort((a, b) => b.seenAt - a.seenAt);
}
// 참여 중인(안 끝난) 방 목록을 ul에 그림 (없으면 container를 숨김)
function renderMyRooms(container, list) {
  const rooms = myRooms().filter(r => !r.ended);
  list.innerHTML = '';
  rooms.forEach(r => {
    const li = document.createElement('li');
    const a = document.createElement('a');
    a.className = 'my-room';
    a.href = 'room.html?code=' + encodeURIComponent(r.code);
    const b = document.createElement('b');
    b.textContent = kindEmoji(r.kind) + ' ' + groupTitle(r);
    const s = document.createElement('small');
    s.textContent = '코드 ' + r.code + (r.nickname ? ' · ' + r.nickname + '(으)로 참여 중' : '');
    a.append(b, s);
    li.appendChild(a);
    list.appendChild(li);
  });
  container.hidden = rooms.length === 0;
}

// ----- 역 자동완성 -----
// input 아래 ul.suggest 에 /api/stations 후보를 보여 주고, 고르면 onChoose(station) 호출
function stationField(input, list, hint, onChoose) {
  const field = { selected: null };
  let timer = null, no = 0, results = [];
  function close() { list.hidden = true; list.innerHTML = ''; results = []; }
  function setHint(text, error) { hint.textContent = text; hint.classList.toggle('error', !!error); }
  function choose(st) {
    field.selected = st;
    input.value = st.name;
    close();
    setHint('✓ ' + st.lines.join(' · '));
    if (onChoose) onChoose(st);
  }
  field.set = st => choose(st);
  input.addEventListener('input', () => {
    field.selected = null;
    if (onChoose) onChoose(null);
    setHint('');
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = input.value.trim();
      if (!q) { close(); return; }
      const my = ++no;
      try {
        const found = await api('/api/stations?q=' + encodeURIComponent(q));
        if (my !== no) return;
        results = found.slice(0, 8);
        list.innerHTML = '';
        results.forEach(st => {
          const li = document.createElement('li');
          const name = document.createElement('span');
          name.className = 'name';
          name.textContent = st.name;
          const lines = document.createElement('span');
          lines.className = 'lines';
          lines.textContent = st.lines.join(' · ');
          li.append(name, lines);
          li.addEventListener('mousedown', e => { e.preventDefault(); choose(st); });
          list.appendChild(li);
        });
        list.hidden = !results.length;
        if (!results.length) setHint('목록에 없는 역이야', true);
      } catch (e) {
        if (my === no) setHint('역 목록을 못 불러왔어', true);
      }
    }, 150);
  });
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); if (results[0]) choose(results[0]); }
    else if (e.key === 'Escape') close();
  });
  input.addEventListener('blur', () => setTimeout(close, 150));
  return field;
}

// ----- 술자리 장소: 현재 위치 (https·localhost에서만) → 안 되면 장소 검색 -----
const canUseLocation = () => !!navigator.geolocation && window.isSecureContext;
function currentPosition() {
  return new Promise((resolve, reject) => navigator.geolocation.getCurrentPosition(
    pos => resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
    reject,
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 },
  ));
}
// 장소 검색 칸: 고르면 onChoose({name, address, lat, lng})
function placeField(input, list, onChoose, onError) {
  let timer = null, no = 0;
  function close() { list.hidden = true; list.innerHTML = ''; }
  input.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = input.value.trim();
      if (!q) { close(); return; }
      const my = ++no;
      try {
        const places = await api('/api/places?q=' + encodeURIComponent(q));
        if (my !== no) return;
        list.innerHTML = '';
        places.forEach(pl => {
          const li = document.createElement('li');
          const name = document.createElement('span');
          name.className = 'name';
          name.textContent = pl.name;
          const addr = document.createElement('span');
          addr.className = 'addr';
          addr.textContent = pl.address;
          li.append(name, addr);
          li.addEventListener('mousedown', e => { e.preventDefault(); input.value = pl.name; close(); onChoose(pl); });
          list.appendChild(li);
        });
        list.hidden = !places.length;
        if (!places.length) onError('그 이름의 장소를 못 찾았어');
      } catch (e) {
        if (my === no) { close(); onError(errorMessage(e, '장소 검색이 안 돼. 잠시 뒤에 다시 해 줘')); }
      }
    }, 300);
  });
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); const f = list.querySelector('li'); if (f) f.dispatchEvent(new MouseEvent('mousedown')); }
  });
  input.addEventListener('blur', () => setTimeout(close, 150));
}

// ----- 시각 -----
// "HH:MM"을 지금(clockNow)과 가장 가까운 실제 날짜로 (6시간 전 ~ 18시간 뒤)
function toDate(hhmm, clockNow) {
  const [h, m] = hhmm.split(':').map(Number);
  const now = new Date(clockNow);
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate(), h, m, 0);
  const HOUR = 3600000;
  if (d.getTime() < now.getTime() - 6 * HOUR) d.setDate(d.getDate() + 1);
  else if (d.getTime() > now.getTime() + 18 * HOUR) d.setDate(d.getDate() - 1);
  return d;
}
const fmt = d => String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');

// ----- 캘린더 알림 (result.html 과 같은 방식) -----
function detectDevice() {
  const ua = navigator.userAgent;
  if (/iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return 'ios';
  if (/SamsungBrowser/.test(ua) || /Android.*SM-[A-Z0-9]/.test(ua)) return 'samsung';
  if (/Android/.test(ua)) return 'android';
  return 'pc';
}
const utcStamp = d => d.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
// start·end: 실제 시각(Date). 반환: {main: {text, href, blank}, alt: {...} | null, hint}
function alarmLinks({ device, start, end, wakeTime, detail, pageUrl }) {
  const title = '🚃 막차시계: 일어날 시간';
  const ics = { href: '/api/alarm.ics?' + new URLSearchParams({ start: utcStamp(start), end: utcStamp(end), title, detail, url: pageUrl }), blank: false };
  const gcal = { href: 'https://calendar.google.com/calendar/render?' + new URLSearchParams({
    action: 'TEMPLATE', text: title, dates: utcStamp(start) + '/' + utcStamp(end), details: detail + '\n' + pageUrl }), blank: true };
  const main = '⏰ ' + wakeTime + '에 알림 받기';
  return {
    ios: { main: { text: main, ...ics }, alt: null, hint: '캘린더에 [추가]하면 10분 전과 ' + wakeTime + '에 알림이 와.' },
    samsung: { main: { text: main, ...ics }, alt: { text: '구글 캘린더 쓰면 여기로', ...gcal }, hint: '받은 파일을 열어 캘린더에 [저장]해 줘.' },
    android: { main: { text: main, ...gcal }, alt: { text: '다른 캘린더 앱으로 추가 (파일)', ...ics }, hint: '구글 캘린더에서 [저장]만 누르면 돼.' },
    pc: { main: { text: '구글 캘린더에 알림 추가', ...gcal }, alt: { text: '캘린더 파일 받기', ...ics }, hint: '폰에서 열면 폰 캘린더에 바로 넣을 수 있어.' },
  }[device];
}
function setLink(a, { text, href, blank }) {
  a.textContent = text;
  a.href = href;
  if (blank) { a.target = '_blank'; a.rel = 'noopener'; } else { a.removeAttribute('target'); a.removeAttribute('rel'); }
}

// ----- 내 프로필 (profile.html에서 설정, 이 폰에만 저장) -----
// 저장 모양: { name: '도윤', photo: 'data:image/jpeg;base64,...' 또는 '', stations: [{name, lines, fav}] }
// stations = 즐겨찾기 칸의 역 목록, fav가 true인 역 = 즐겨찾기 (그룹 만들기·들어가기에서 버튼으로 뜸)
// loadProfile()은 편하게 쓰라고 favorites(즐겨찾기만 골라낸 목록)도 같이 돌려줌
const PROFILE_KEY = 'makcha-profile';
function loadProfile() {
  try {
    const p = JSON.parse(localStorage.getItem(PROFILE_KEY) || 'null') || {};
    // 예전 저장 모양(favorites만 있음)이면 모두 ★ 켠 역으로 옮김
    const stations = Array.isArray(p.stations) ? p.stations
      : Array.isArray(p.favorites) ? p.favorites.map(f => ({ name: f.name, lines: f.lines, fav: true })) : [];
    return { name: p.name || '', photo: p.photo || '', stations, favorites: stations.filter(st => st.fav) };
  } catch (e) { return { name: '', photo: '', stations: [], favorites: [] }; }
}
// 저장 성공하면 true (사진이 너무 커서 저장 공간이 모자라면 false)
function saveProfile(p) {
  try {
    localStorage.setItem(PROFILE_KEY, JSON.stringify({ name: p.name, photo: p.photo, stations: p.stations }));
    return true;
  } catch (e) { return false; }
}

// 그룹 만들기·들어가기 화면: 닉네임 칸을 내 이름으로 채우고, 도착역 칸 아래에 즐겨찾기 역 버튼을 붙임
// stationFieldObj = stationField()가 돌려준 값, onChange = 버튼 상태 다시 계산하는 함수
function applyProfile(nicknameInput, arrivalInput, stationFieldObj, onChange) {
  const p = loadProfile();
  if (p.name && !nicknameInput.value) nicknameInput.value = p.name;
  if (p.favorites.length) {
    const box = document.createElement('div');
    box.className = 'fav-chips';
    const label = document.createElement('span');
    label.className = 'fav-chips-label';
    label.textContent = '★ 즐겨찾기';
    box.appendChild(label);
    p.favorites.forEach(st => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'fav-chip';
      b.textContent = st.name;
      b.addEventListener('click', () => stationFieldObj.set(st));
      box.appendChild(b);
    });
    arrivalInput.closest('.field').appendChild(box);
  }
  if (onChange) onChange();
}
