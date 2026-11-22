// 지도 칸 (home.html #map): 지하철 노선도 그림을 확대·이동하며 보기
// - 그림 파일: img/subway-map.png (또는 .jpg / .svg) — 서울교통공사 노선도 원본을 넣으면 됨
//   ※ 저작권은 서울교통공사에 있음. 시연·발표용으로 출처를 밝혀 쓰고, 정식 출시 전에는 사용 허락을 받아야 함
// - Leaflet을 '그림 확대·이동 도구'로 씀 (두 손가락 확대, 끌어서 이동, 두 번 눌러 확대)
// - 아래 목록: 지금 보는 그룹(메인 칸과 같은 그룹)의 나와 팀원 이름 + 출발역. [이동하기] → 그 역으로 이동해 표시
//   역 위치표: img/subway-map-stations.json (노선도 PDF에서 글자 인식으로 뽑은 역 이름 위치)
// - 내 프로필: 노선도 위에 내 사진(없으면 이름 첫 글자)이 떠서, 막차 경로의 예상 시각에 맞춰 역에서 역으로 움직임
//   예) 강남 19:15 출발 → 교대 19:17 도착이면 19:16에는 두 역 한가운데
//   시연: 주소에 ?now=23:30 을 붙이면 그 시각부터 시계가 흐름 (home.html?now=23:30#map)

const MAP_FILES = ['img/subway-map.png', 'img/subway-map.jpg', 'img/subway-map.svg'];   // 이 순서로 찾음
const MAP_CREDIT = '출처: 서울교통공사';
const STATIONS_FILE = 'img/subway-map-stations.json';
const FOCUS_ZOOM_UP = 3;   // 이동할 때 '전체 보기'보다 이만큼 더 확대

let map = null;
let mapHeight = 0;          // 그림 높이 (그림 y → 지도 좌표로 바꿀 때 씀)
let fitZoom = 0;            // 그림 전체가 들어오는 확대 단계
let stationPos = null;      // 역 이름 → [x, y] (그림 위치)
let approxStations = [];    // 위치가 대략적인 역
let focusMarker = null;     // 지금 표시 중인 역 표시
let meMarker = null;        // 노선도 위 내 프로필
const ME_REFRESH_MS = 5000; // 내 위치 다시 계산

// 시연용 시계: ?now=HH:MM 이면 그 시각부터 흐름
const demoNow = new URLSearchParams(location.search).get('now');
const clockOffset = /^\d{2}:\d{2}$/.test(demoNow || '') ? toDate(demoNow, Date.now()).getTime() - Date.now() : 0;
const mapClock = () => Date.now() + clockOffset;

// home.html의 showTab()이 지도 칸을 열 때 부름
function showMapTab() {
  if (!window.L) {   // 확대·이동 도구(Leaflet)를 못 받아 옴 (인터넷 안 됨)
    showMapMessage('노선도를 불러오지 못했어요', '인터넷 연결을 확인해 주세요');
    return;
  }
  if (!map) loadMapImage(0);
  else setTimeout(() => map.invalidateSize(), 0);   // 숨겨져 있던 칸이 보이면 크기 다시 재기
  drawPeople();
}

// 그림 파일을 순서대로 찾아서, 있는 걸로 노선도를 띄움
function loadMapImage(i) {
  if (i >= MAP_FILES.length) {
    showMapMessage('노선도 파일을 넣어 주세요', 'frontend/t2-flow/img/subway-map.png 에 노선도 그림을 넣으면 여기에 보여요');
    return;
  }
  const img = new Image();
  img.onload = () => showMapImage(MAP_FILES[i], img.naturalWidth || 2000, img.naturalHeight || 2000);
  img.onerror = () => loadMapImage(i + 1);
  img.src = MAP_FILES[i];
}

function showMapImage(src, width, height) {
  $('map').textContent = '';
  // 그림 좌표(픽셀)를 그대로 쓰는 평면 지도. 그림 전체 = [[0, 0], [높이, 너비]]
  map = L.map('map', {
    crs: L.CRS.Simple, attributionControl: true, zoomSnap: 0.25, zoomDelta: 0.5,
    minZoom: -8, maxZoom: 4,   // 큰 그림을 화면에 맞추려면 0보다 작게 줄일 수 있어야 함 (아래에서 다시 정함)
    wheelPxPerZoomLevel: 120, maxBoundsViscosity: 0.8,
  });
  const bounds = [[0, 0], [height, width]];
  mapHeight = height;
  L.imageOverlay(src, bounds).addTo(map);
  map.attributionControl.setPrefix(false).addAttribution(MAP_CREDIT);
  map.setMaxBounds(L.latLngBounds(bounds).pad(0.1));

  // 처음엔 서울 시내 쪽(그림 가운데)을 화면 높이에 맞춰 보여 줌 → 글씨가 읽히는 크기
  setTimeout(() => {
    map.invalidateSize();
    map.fitBounds(bounds);
    const whole = map.getZoom();
    fitZoom = whole;
    map.setMinZoom(whole - 0.5);              // 그림 전체보다 너무 작게는 못 줄임
    map.setMaxZoom(whole + 4);                // 글씨가 깨지지 않을 만큼까지 확대
    map.setView([height / 2, width / 2], whole + 1);
    drawMe();
  }, 0);
}

function showMapMessage(title, desc) {
  const box = $('map');
  box.innerHTML = '';
  box.classList.add('map-message');
  const b = document.createElement('p');
  b.className = 'empty-title';
  b.textContent = title;
  const s = document.createElement('p');
  s.className = 'empty-desc';
  s.textContent = desc;
  box.append(b, s);
}

// ----- 나와 팀원 목록 -----
async function loadStationPos() {
  if (stationPos) return stationPos;
  try {
    const data = await fetch(STATIONS_FILE).then(r => r.json());
    stationPos = data.stations || {};
    approxStations = data.approx || [];
  } catch (e) { stationPos = {}; }
  return stationPos;
}

// 역 이름으로 위치 찾기 ('왕십리' ↔ '왕십리(성동구청)'처럼 괄호가 달라도 찾음)
function findStation(name) {
  if (!stationPos || !name) return null;
  if (stationPos[name]) return { name, at: stationPos[name] };
  const base = n => n.replace(/\(.*?\)/g, '').trim();
  const key = Object.keys(stationPos).find(k => base(k) === base(name));
  return key ? { name: key, at: stationPos[key] } : null;
}

async function drawPeople() {
  const list = $('map-people');
  list.innerHTML = '';
  if (!mainCode) { list.appendChild(peopleNote('그룹에 들어가면 나와 팀원의 출발역이 여기에 보여요')); return; }
  let room = mainRoom;
  if (!room || room.code !== mainCode) {
    try { room = await api('/api/rooms/' + encodeURIComponent(mainCode)); } catch (e) { return; }
  }
  await loadStationPos();
  const saved = mainRooms.find(r => r.code === mainCode) || {};
  // 나를 맨 위로, 나머지는 메인 칸과 같은 순서
  const members = [...room.members].sort((a, b) => (b.id === saved.memberId) - (a.id === saved.memberId));
  list.innerHTML = '';
  members.forEach(m => list.appendChild(personRow(m, m.id === saved.memberId)));
  myMember = members.find(m => m.id === saved.memberId) || null;
  drawMe();
}
let myMember = null;

function personRow(m, isMe) {
  const li = document.createElement('li');
  li.className = 'map-person-row' + (isMe ? ' me' : '');
  const dot = document.createElement('span');
  dot.className = 'map-person-dot';
  const photo = isMe && loadProfile().photo;
  if (photo) { const img = document.createElement('img'); img.src = photo; img.alt = ''; dot.appendChild(img); }
  else dot.textContent = Array.from(m.nickname)[0] || '?';
  const text = document.createElement('div');
  const b = document.createElement('b');
  b.textContent = m.nickname + (isMe ? ' (나)' : '');
  const small = document.createElement('small');
  small.textContent = '출발 ' + m.departure + '역';
  text.append(b, small);
  const go = document.createElement('button');
  go.type = 'button';
  go.className = 'chip map-go';
  go.textContent = '이동하기';
  const found = findStation(m.departure);
  if (!found) { go.disabled = true; go.title = '노선도에서 이 역을 못 찾았어요'; }
  go.addEventListener('click', () => {
    if (isMe && meMarker) { map.flyTo(meMarker.getLatLng(), fitZoom + FOCUS_ZOOM_UP, { duration: 0.6 }); $('map').scrollIntoView({ behavior: 'smooth', block: 'center' }); }
    else focusStation(found, m.nickname);
  });
  li.append(dot, text, go);
  return li;
}

// 노선도에서 그 역으로 이동하고, 역 이름 위에 표시
function focusStation(found, who) {
  if (!map || !found) return;
  const latlng = [mapHeight - found.at[1], found.at[0]];   // 그림 y는 위에서부터, 지도는 아래에서부터
  map.flyTo(latlng, fitZoom + FOCUS_ZOOM_UP, { duration: 0.6 });
  if (focusMarker) focusMarker.remove();
  const el = document.createElement('div');
  el.className = 'map-focus';
  const tag = document.createElement('span');
  tag.textContent = who + ' · ' + found.name + (approxStations.includes(found.name) ? ' (대략적인 위치)' : '');
  el.appendChild(tag);
  focusMarker = L.marker(latlng, { icon: L.divIcon({ className: '', html: el, iconSize: [0, 0] }), interactive: false }).addTo(map);
  $('map').scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function peopleNote(text) {
  const li = document.createElement('li');
  li.className = 'map-people-note';
  li.textContent = text;
  return li;
}

// ----- 노선도 위 내 프로필 (예상 시각에 맞춰 움직임) -----
const toLatLng = at => [mapHeight - at[1], at[0]];   // 그림 [x, y] → 지도 좌표

// 지금 내가 어디쯤인지: {at: [x, y], text}  (위치표에 없는 역이 있으면 null)
function whereAmI(m, now) {
  const segs = (m && m.selectedRoute && m.selectedRoute.segments) || [];
  if (!segs.length) return null;
  const t = hhmm => toDate(hhmm, now).getTime();
  const posOf = name => (findStation(name) || {}).at;
  const MIN = 60000;
  const first = segs[0];
  const start = posOf((first.stops || [first.from])[0]);
  if (!start) return null;
  if (now < t(first.depart)) {
    const left = Math.ceil((t(first.depart) - now) / MIN);
    return { at: start, text: first.from + '역 · ' + first.depart + ' 출발' + (left <= 60 ? ' (' + left + '분 뒤)' : '') };
  }
  for (let i = 0; i < segs.length; i++) {
    const s = segs[i];
    const stops = s.stops && s.stops.length >= 2 ? s.stops : [s.from, s.to];
    const dep = t(s.depart), arr = t(s.arrive);
    if (now < dep) return { at: posOf(stops[0]) || start, text: s.from + ' 환승 · ' + s.depart + ' ' + s.line };
    if (now < arr) {
      // 역 사이 시간을 똑같이 나눠서, 지금 어느 두 역 사이 어디쯤인지
      const k = (now - dep) / (arr - dep) * (stops.length - 1);
      const i0 = Math.min(stops.length - 2, Math.floor(k));
      const a = posOf(stops[i0]), b = posOf(stops[i0 + 1]);
      const left = Math.ceil((arr - now) / MIN);
      const text = s.line + ' · ' + s.to.replace(/\(.*?\)/g, '') + '까지 ' + left + '분';
      if (!a || !b) return { at: a || b || start, text };
      const f = k - i0;
      return { at: [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f], text };
    }
  }
  const last = segs[segs.length - 1];
  const end = posOf(last.to) || posOf((last.stops || []).slice(-1)[0]);
  return end ? { at: end, text: last.to.replace(/\(.*?\)/g, '') + ' 도착 (' + last.arrive + ')' } : null;
}

function drawMe() {
  if (!map || !mapHeight) return;
  const where = myMember ? whereAmI(myMember, mapClock()) : null;
  if (!where) { if (meMarker) { meMarker.remove(); meMarker = null; } return; }
  const latlng = toLatLng(where.at);
  if (!meMarker) {
    meMarker = L.marker(latlng, { icon: L.divIcon({ className: '', html: meIcon(), iconSize: [0, 0] }), zIndexOffset: 1000, interactive: false }).addTo(map);
  } else {
    meMarker.setLatLng(latlng);
  }
  const label = meMarker.getElement() && meMarker.getElement().querySelector('.map-me-text');
  if (label) label.textContent = where.text;
}

function meIcon() {
  const el = document.createElement('div');
  el.className = 'map-me';
  const face = document.createElement('div');
  face.className = 'map-me-face';
  const photo = loadProfile().photo;
  if (photo) { const img = document.createElement('img'); img.src = photo; img.alt = ''; face.appendChild(img); }
  else face.textContent = Array.from((myMember && myMember.nickname) || '나')[0];
  const text = document.createElement('span');
  text.className = 'map-me-text';
  el.append(face, text);
  return el;
}

setInterval(() => { if (!$('panel-map').hidden) drawMe(); }, ME_REFRESH_MS);
