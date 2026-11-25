// 🗺 지도 탭: 진행 중인 그룹의 실제 노선도 (dashboard.js의 room · current · toMin 을 같이 쓴다)
//
// 서버가 구간마다 지나는 역 전체와 실제 좌표(segments[].stops: {name, lat, lng})를 준다.
// 역을 실제 위도·경도 자리에 찍고, 지나는 역들을 따라 노선 색 선을 그린 뒤, 지금 시각에 맞춰 프로필을 띄운다.
//   탑승 전          → 출발역
//   열차 타는 중      → 그 구간의 지나는 역들 사이 (출발~도착 시각 비율만큼)
//   환승 기다리는 중  → 환승역
//   도착 시각 이후    → 도착역
//   [도착]을 누름     → 도착역 + 집 모양 테두리
// 이름은 출발·환승·도착역에만 적고, 중간 역은 작은 점으로만 찍는다 (글자가 겹치지 않게).

// 수도권 노선 색 (노선 이름에 이 글자가 들어 있으면 그 색)
const LINE_COLORS = [
  ['신분당', '#D4003B'], ['수인', '#FABE00'], ['분당', '#FABE00'], ['경의', '#77C4A3'], ['중앙', '#77C4A3'],
  ['공항', '#0090D2'], ['서해', '#8FC31F'], ['경춘', '#0C8E72'], ['경강', '#0054A6'], ['김포', '#A17E46'],
  ['신림', '#6789CA'], ['우이', '#B0CE18'], ['GTX', '#9A6292'], ['에버', '#56AD2D'], ['의정부', '#FDA600'],
  ['인천1', '#7CA8D5'], ['인천2', '#ED8B00'],
  ['1호선', '#0052A4'], ['2호선', '#00A84D'], ['3호선', '#EF7C1C'], ['4호선', '#00A5DE'], ['5호선', '#996CAC'],
  ['6호선', '#CD7C2F'], ['7호선', '#747F00'], ['8호선', '#E6186C'], ['9호선', '#BDB092'],
];
const lineColor = line => (LINE_COLORS.find(([k]) => String(line).includes(k)) || [null, '#8893AD'])[1];
// 그림에 적을 짧은 노선 이름: '수도권 2호선' → '2호선', '서해선(대곡-원시)' → '서해선', '수인.분당선' → '수인분당선'
const lineName = line => String(line).replace(/^수도권\s*/, '').replace(/\([^)]*\)/g, '').replace(/[.·]/g, '').trim();

const MAP_PAD = 56;           // 그림 가장자리 여백 (프로필 핀·도착한 집·역 이름이 잘리지 않게)
const SVG_NS = 'http://www.w3.org/2000/svg';
const PIN_GAP = 34;           // 같은 자리에 여러 명이면 이만큼 옆으로 벌림
const HOME_GAP = 46;          // 같은 역이 목적지인 사람이 여럿이면 집을 이만큼 옆으로 나란히
// 목적지 집 아이콘: 작은 집 윤곽선 (색은 CSS currentColor: 빈 집은 흐린 색, 도착하면 노랑)
const HOUSE_SVG = '<svg class="map-house" viewBox="0 0 48 48" aria-hidden="true">'
  + '<path d="M24 4 45 21V44H3V21Z" fill="var(--card)" stroke="currentColor" stroke-width="3.5" stroke-linejoin="round"/>'
  + '</svg>';

function svgEl(tag, attrs, text) {
  const el = document.createElementNS(SVG_NS, tag);
  Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
  if (text != null) el.textContent = text;
  return el;
}

// 멤버 경로: 구간마다 좌표가 있는 역만 (좌표가 없는 역은 건너뜀)
function routeOf(m) {
  const segs = (m.selectedRoute && m.selectedRoute.segments) || [];
  if (m.error || !segs.length) return null;
  const legs = segs.map(s => ({
    line: s.line, dep: toMin(s.depart), arr: toMin(s.arrive), depart: s.depart, arrive: s.arrive,
    stops: (s.stops || []).filter(p => p.lat != null && p.lng != null),
  }));
  return legs.every(l => l.stops.length >= 2) ? legs : null;
}

// 지금 시각의 위치 → {lat, lng, arrived, riding}
function positionOf(m, legs, now) {
  const end = legs[legs.length - 1].stops.slice(-1)[0];
  if (m.arrived) return { ...end, arrived: true };
  for (const leg of legs) {
    if (now < leg.dep) return { ...leg.stops[0] };                       // 출발역 · 환승역에서 기다리는 중
    if (now < leg.arr) {                                                 // 타고 가는 중: 지나는 역들 사이
      const f = (now - leg.dep) / Math.max(1, leg.arr - leg.dep) * (leg.stops.length - 1);
      const k = Math.min(leg.stops.length - 2, Math.floor(f));
      const a = leg.stops[k], b = leg.stops[k + 1], t = f - k;
      return { lat: a.lat + (b.lat - a.lat) * t, lng: a.lng + (b.lng - a.lng) * t, riding: true };
    }
  }
  return { ...end };
}

function renderMap() {
  const panel = $('tab-new');
  if (!panel || panel.hidden) return;
  const box = $('route-map');
  const rows = room ? room.members.filter(m => !m.left).map(m => ({ m, legs: routeOf(m) })).filter(r => r.legs) : [];
  $('map-empty').hidden = rows.length > 0;
  box.hidden = rows.length === 0;
  if (!rows.length) return;

  // 실제 좌표 → 화면 좌표 (경도는 위도에 맞춰 줄여서 모양이 찌그러지지 않게)
  const pts = rows.flatMap(r => r.legs.flatMap(l => l.stops));
  const lat0 = pts.reduce((s, p) => s + p.lat, 0) / pts.length;
  const kx = Math.cos(lat0 * Math.PI / 180);
  const xs = pts.map(p => p.lng * kx), ys = pts.map(p => -p.lat);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const spanX = Math.max(maxX - minX, 0.01), spanY = Math.max(maxY - minY, 0.01);
  // 지도 칸의 좌우 안쪽 여백은 빼고 실제로 보이는 너비만큼 그린다
  const wrap = box.parentElement, cs = getComputedStyle(wrap);
  const W = Math.max(300, (wrap.clientWidth || 400) - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight));
  const H = Math.round(Math.min(560, Math.max(320, (W - 2 * MAP_PAD) * spanY / spanX + 2 * MAP_PAD)));
  const scale = Math.min((W - 2 * MAP_PAD) / spanX, (H - 2 * MAP_PAD) / spanY);
  const offX = (W - spanX * scale) / 2, offY = (H - spanY * scale) / 2;
  const P = p => [offX + (p.lng * kx - minX) * scale, offY + (-p.lat - minY) * scale];

  box.textContent = '';
  box.style.width = W + 'px';
  const HB = H + 34;   // 아래쪽 여백 조금 더: 도착한 집 아래 이름표가 잘리지 않게
  box.style.height = HB + 'px';
  const svg = svgEl('svg', { width: W, height: HB, viewBox: `0 0 ${W} ${HB}`, class: 'map-svg', 'aria-hidden': 'true' });
  box.appendChild(svg);

  // 1) 노선 선: 지나는 역들을 실제 위치대로 이음
  const linePlaced = new Set();
  rows.forEach(({ legs }) => legs.forEach(leg => {
    const xy = leg.stops.map(P);
    svg.appendChild(svgEl('polyline', { points: xy.map(p => p.join(',')).join(' '), stroke: lineColor(leg.line), class: 'map-line' }));
    const key = lineName(leg.line);
    if (!linePlaced.has(key)) {   // 노선 이름은 노선마다 한 번, 선 가운데쯤에
      linePlaced.add(key);
      const [mx, my] = xy[Math.floor(xy.length / 2)];
      svg.appendChild(svgEl('text', { x: mx + 8, y: my - 8, fill: lineColor(leg.line), class: 'map-line-name' }, key));
    }
  }));

  // 2) 역 점: 중간 역은 작게, 출발·환승·도착역은 크게 + 이름 (같은 역은 한 번만)
  const keyStations = new Map(), midStations = new Map();
  rows.forEach(({ legs }) => legs.forEach((leg, i) => leg.stops.forEach((s, k) => {
    // 이름을 적는 역은 출발역과 목적지뿐. 환승역은 지나는 역처럼 작은 점으로만 (노선 이름으로 충분)
    const isKey = (i === 0 && k === 0) || (i === legs.length - 1 && k === leg.stops.length - 1);
    const kind = isKey ? 'key' : 'mid';
    if (isKey) {
      const prev = keyStations.get(s.name);
      const dest = i === legs.length - 1 && k === leg.stops.length - 1;
      if (!prev || dest) keyStations.set(s.name, { ...s, kind, dest, color: lineColor(leg.line) });
    } else if (!keyStations.has(s.name)) midStations.set(s.name, { ...s, color: lineColor(leg.line) });
  })));
  midStations.forEach((s, name) => {
    if (keyStations.has(name)) return;
    const [x, y] = P(s);
    svg.appendChild(svgEl('circle', { cx: x, cy: y, r: 3.2, stroke: s.color, class: 'map-stop' }));
  });
  keyStations.forEach(s => {
    const [x, y] = P(s);
    svg.appendChild(svgEl('circle', { cx: x, cy: y, r: s.kind === 'transfer' ? 8 : 7, stroke: s.color, class: 'map-station' + (s.kind === 'transfer' ? ' transfer' : '') }));
    // 목적지 역 이름은 집 위쪽에 (집 아래 '도착!'과 겹치지 않게), 출발역 이름은 아래에
    svg.appendChild(svgEl('text', { x, y: s.dest ? y - 34 : y + 22, 'text-anchor': 'middle', class: 'map-station-name' }, s.name));
  });

  // 3) 집: 멤버마다 목적지 역 그 자리에 작은 집 윤곽선 (같은 역이면 옆으로 나란히)
  //    도착 전에는 빈 집, [도착]을 누르면 그 집 안에 프로필이 들어간다
  const now = toMin(room.now);
  const me = loadMembership(current);
  const homes = rows.map(({ m, legs }) => {
    const stops = legs[legs.length - 1].stops;
    const [x, y] = P(stops[stops.length - 1]);
    return { m, x, y };
  });
  spread(homes, HOME_GAP);
  homes.forEach(h => {   // 그림 밖으로 나가지 않게 가장자리 안쪽으로
    h.x = Math.min(W - 26, Math.max(26, h.x));
    h.y = Math.min(H - 10, Math.max(40, h.y));
  });

  // 4) 프로필 핀: [출발]을 누른 사람만 지도에 뜬다. 도착한 사람은 자기 집 안, 아니면 지금 시각의 위치 (같은 자리면 옆으로 벌림)
  const pins = rows.map(({ m, legs }, i) => {
    if (!m.departed && !m.arrived) return null;   // 아직 출발 안 함 → 지도에 안 보임
    const pos = positionOf(m, legs, now);
    if (pos.arrived) return { m, pos, x: homes[i].x, y: homes[i].y, home: true };
    const [x, y] = P(pos);
    return { m, pos, x, y };
  }).filter(Boolean);
  spread(pins.filter(p => !p.home), PIN_GAP);

  // 빈 집 (아직 도착 안 한 사람): 집 윤곽선만
  homes.forEach(h => {
    if (h.m.arrived) return;
    const house = document.createElement('div');
    house.className = 'map-home';
    house.style.left = h.x + 'px';
    house.style.top = h.y + 'px';
    house.setAttribute('aria-label', h.m.nickname + '의 집 (' + h.m.arrival + ')');
    house.innerHTML = HOUSE_SVG;
    box.appendChild(house);
  });

  pins.forEach(({ m, pos, x, y, home }) => {
    const pin = document.createElement('div');
    pin.className = 'map-pin' + (me && m.id === me.memberId ? ' me' : '') + (home ? ' arrived' : '') + (pos.riding ? ' riding' : '');
    pin.style.left = x + 'px';
    pin.style.top = y + 'px';
    const label = document.createElement('span');
    label.className = 'map-pin-name';
    if (home) {   // 도착: 집 창문에 프로필, 지붕에 이름, 집 아래에 '도착!'
      label.textContent = '도착!';
      label.classList.add('arrived-tag');
      pin.append(label, houseFace(m.nickname, avatarNode(m.avatar, m.nickname, 'small')));
    } else {
      label.textContent = m.nickname;
      const face = document.createElement('span');
      face.className = 'map-pin-face';
      face.appendChild(avatarNode(m.avatar, m.nickname, 'small'));
      pin.append(label, face);
    }
    pin.setAttribute('aria-label', m.nickname + (home ? ' · ' + m.arrival + '역 도착' : pos.riding ? ' · 열차 타는 중' : ''));
    box.appendChild(pin);
  });
}

// 도착한 집: 집 윤곽선 안에 프로필
function houseFace(name, avatar) {
  const face = document.createElement('span');
  face.className = 'map-pin-face';
  face.insertAdjacentHTML('beforeend', HOUSE_SVG);
  if (avatar) face.appendChild(avatar);
  return face;
}

// 화면에서 서로 가까운 것끼리 묶어 옆으로 나란히 벌림
function spread(items, gap) {
  const groups = [];
  items.forEach(p => {
    const g = groups.find(g => Math.hypot(g[0].x - p.x, g[0].y - p.y) < 20);
    if (g) g.push(p); else groups.push([p]);
  });
  groups.forEach(g => g.forEach((p, i) => { p.x += (i - (g.length - 1) / 2) * gap; }));
}

