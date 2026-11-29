// 그룹 방 화면(room-new.html, room.html) 공통 도우미
// - 서버 호출, 역 자동완성, 장소 찾기(현재 위치 → 안 되면 장소 검색), 내 방 정보 저장, 캘린더 알림 링크
// 사용자 입력(닉네임 등)은 항상 textContent로 넣는다 (innerHTML 금지)

const $ = id => document.getElementById(id);

// ----- 화면 모드 (다크 / 화이트) -----
// 저장된 모드는 각 페이지 <head>의 짧은 스크립트가 그리기 전에 먼저 적용한다 (번쩍임 방지)
const THEME_KEY = 'makcha-theme';
const THEME_BAR = { dark: '#111A2E', light: '#F3F5FA' };  // 폰 상단 바 색
const currentTheme = () => document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
function setTheme(theme) {
  if (theme === 'light') document.documentElement.dataset.theme = 'light';
  else delete document.documentElement.dataset.theme;
  try { localStorage.setItem(THEME_KEY, theme); } catch (e) { /* 저장이 안 되면 이번만 */ }
  const bar = document.querySelector('meta[name="theme-color"]');
  if (bar) bar.content = THEME_BAR[theme];
}
// ☀️/🌙 버튼: 지금이 다크면 해(→ 화이트로), 화이트면 달(→ 다크로)
function themeToggle(btn) {
  const SUN = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4.5"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/></svg>';
  const MOON = '<svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/></svg>';
  function render() {
    const light = currentTheme() === 'light';
    btn.innerHTML = light ? MOON : SUN;  // 고정 SVG
    const label = light ? '다크 모드로 바꾸기' : '화이트 모드로 바꾸기';
    btn.setAttribute('aria-label', label);
    btn.title = label;
  }
  btn.addEventListener('click', () => { setTheme(currentTheme() === 'light' ? 'dark' : 'light'); render(); });
  render();
}

// ----- 서버 호출 -----
// auth: true면 로그인 토큰을 Authorization 헤더로 보낸다
async function api(path, { method = 'GET', body, token, auth = false, timeoutMs = 15000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const headers = {};
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (token) headers['X-Member-Token'] = token;
    const login = auth && loadAuth();
    if (login && login.token) headers['Authorization'] = 'Bearer ' + login.token;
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

// ----- 로그인 상태 (토큰과 내 정보는 이 폰에 저장. 로그인 안 해도 그룹 기능은 그대로) -----
const AUTH_KEY = 'makcha-auth';
function loadAuth() {
  try { return JSON.parse(localStorage.getItem(AUTH_KEY) || 'null'); } catch (e) { return null; }
}
function saveAuth(token, user) {
  try { localStorage.setItem(AUTH_KEY, JSON.stringify({ token, user })); } catch (e) { /* 저장이 안 되면 이번만 */ }
}
function clearAuth() {
  try { localStorage.removeItem(AUTH_KEY); } catch (e) { /* 무시 */ }
}
// 서버에 내 정보를 다시 물어 저장해 둔 정보를 새로 고친다. 토큰이 만료됐으면 로그아웃 상태로
async function refreshMe() {
  const login = loadAuth();
  if (!login || !login.token) return null;
  try {
    const user = await api('/api/auth/me', { auth: true });
    saveAuth(login.token, user);
    return user;
  } catch (err) {
    if (err.status === 401) { clearAuth(); return null; }
    return login.user;   // 서버가 잠깐 안 되면 저장해 둔 정보로
  }
}
// 그룹 만들기·들어가기 화면에서 로그인한 사람의 닉네임·사진·집 근처 역을 미리 채운다 (이미 적은 값은 그대로)
async function fillMyProfile({ nickname, picker, arrival }) {
  const login = loadAuth();
  const user = login && login.user;
  if (!user) return;
  if (nickname && !nickname.value.trim()) { nickname.value = user.nickname; nickname.dispatchEvent(new Event('input')); }
  if (picker && user.avatar && !picker.value) picker.set(user.avatar);
  if (arrival && user.homeStation && !arrival.selected) {
    const station = await lookupStation(user.homeStation);
    if (!arrival.selected) arrival.set(station);
  }
}
// 역 이름 → 역 정보(노선 포함). 못 찾으면 이름만
async function lookupStation(name) {
  try {
    const found = await api('/api/stations?q=' + encodeURIComponent(name));
    return found.find(s => s.name === name) || { name, lines: [] };
  } catch (e) {
    return { name, lines: [] };   // 노선 표시만 빠짐
  }
}

// ----- 즐겨찾기 역: 역 입력칸 아래 동그란 버튼 (로그인한 사람의 집 근처 역 + 내 프로필의 즐겨찾기 역) -----
// 누르면 그 역이 바로 채워지고, 지금 고른 역의 버튼은 파랗게 켜진다
function favoriteStations() {
  const login = loadAuth();
  const user = login && login.user;
  if (!user) return [];
  const items = user.homeStation ? [{ station: user.homeStation, label: '집' }] : [];
  (user.favorites || []).forEach(f => { if (!items.some(i => i.station === f.station)) items.push(f); });
  return items;
}
function favoriteChips(field, input) {
  const items = favoriteStations();
  if (!items.length) return;
  const box = document.createElement('div');
  box.className = 'fav-chips';
  box.setAttribute('role', 'group');
  box.setAttribute('aria-label', '즐겨찾기 역');
  const buttons = items.map(f => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'fav-chip';
    if (f.label) {
      const tag = document.createElement('b');
      tag.textContent = f.label;
      b.appendChild(tag);
    }
    b.appendChild(document.createTextNode(f.station));
    b.addEventListener('click', async () => field.set(await lookupStation(f.station)));
    box.appendChild(b);
    return [b, f.station];
  });
  const sync = () => buttons.forEach(([b, name]) =>
    b.setAttribute('aria-pressed', String(!!field.selected && field.selected.name === name)));
  field.watch(sync);
  sync();
  (input.closest('.station-field') || input.parentNode).appendChild(box);
}

// ----- 앱 안 팝업 (브라우저 기본 confirm/alert/prompt 대신, 나중에 앱으로 바꿔도 그대로) -----
// 맨 위 달 캐릭터: sad(지우기·나가기) / happy(완료) / oops(실패)
const DIALOG_ART = {
  sad: `<svg viewBox="0 0 64 64" aria-hidden="true">
    <circle cx="32" cy="34" r="20" fill="#FFD45C"/><circle cx="24" cy="25" r="3" fill="#F2BC3A"/>
    <path d="M21 34 Q25 31 29 34 M35 34 Q39 31 43 34" fill="none" stroke="#1F2A44" stroke-width="2.6" stroke-linecap="round"/>
    <ellipse cx="20.5" cy="40" rx="3.2" ry="2" fill="#FFB6C6"/><ellipse cx="43.5" cy="40" rx="3.2" ry="2" fill="#FFB6C6"/>
    <path d="M27.5 44.5 Q32 40.5 36.5 44.5" fill="none" stroke="#1F2A44" stroke-width="2.4" stroke-linecap="round"/>
    <path d="M44 37 q3 5 0 7 q-3 -2 0 -7z" fill="#8FD3FF"/>
  </svg>`,
  happy: `<svg viewBox="0 0 64 64" aria-hidden="true">
    <path d="M52 8 l1.6 3.6 3.6 1.6 -3.6 1.6 -1.6 3.6 -1.6 -3.6 -3.6 -1.6 3.6 -1.6z" fill="#FFD45C"/>
    <circle cx="32" cy="34" r="20" fill="#FFD45C"/><circle cx="24" cy="25" r="3" fill="#F2BC3A"/>
    <path d="M21 35 Q25 30 29 35 M35 35 Q39 30 43 35" fill="none" stroke="#1F2A44" stroke-width="2.6" stroke-linecap="round"/>
    <ellipse cx="20.5" cy="40" rx="3.2" ry="2" fill="#FFB6C6"/><ellipse cx="43.5" cy="40" rx="3.2" ry="2" fill="#FFB6C6"/>
    <path d="M27 41 Q32 47 37 41" fill="none" stroke="#1F2A44" stroke-width="2.4" stroke-linecap="round"/>
  </svg>`,
  oops: `<svg viewBox="0 0 64 64" aria-hidden="true">
    <circle cx="32" cy="34" r="20" fill="#FFD45C"/><circle cx="24" cy="25" r="3" fill="#F2BC3A"/>
    <path d="M21 31 L27 35 L21 39 M43 31 L37 35 L43 39" fill="none" stroke="#1F2A44" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
    <ellipse cx="20" cy="43" rx="3" ry="1.8" fill="#FFB6C6"/><ellipse cx="44" cy="43" rx="3" ry="1.8" fill="#FFB6C6"/>
    <ellipse cx="32" cy="44" rx="3" ry="3.4" fill="#1F2A44"/>
    <path d="M50 14 q2 4 0 6 q-2 -2 0 -6z" fill="#8FD3FF"/>
  </svg>`,
};
// 반환: Promise<boolean> (확인 = true, 취소·Esc·바깥 누르기 = false)
// copyText가 있으면 팝업 안에 길게 눌러 복사할 수 있는 글 칸을 보여 준다
function showDialog({ title, message = '', confirmText = '알겠어', cancelText = null, danger = false,
                      art = 'happy', copyText = null } = {}) {
  return new Promise(resolve => {
    const opener = document.activeElement;
    const dialog = document.createElement('dialog');
    dialog.className = 'app-dialog' + (danger ? ' danger' : '');
    const box = document.createElement('div');
    box.className = 'app-dialog-box';
    const pic = document.createElement('div');
    pic.className = 'app-dialog-art';
    pic.innerHTML = DIALOG_ART[art] || DIALOG_ART.happy;  // 고정 SVG
    const h = document.createElement('h2');
    h.className = 'app-dialog-title';
    h.id = 'app-dialog-title-' + Date.now();
    h.textContent = title;
    dialog.setAttribute('aria-labelledby', h.id);
    const p = document.createElement('p');
    p.className = 'app-dialog-msg';
    p.textContent = message;
    box.append(pic, h);
    if (message) box.appendChild(p);
    if (copyText) {
      const field = document.createElement('input');
      field.className = 'app-dialog-copy';
      field.readOnly = true;
      field.value = copyText;
      field.setAttribute('aria-label', '복사할 내용');
      field.addEventListener('focus', () => field.select());
      box.appendChild(field);
    }
    const actions = document.createElement('div');
    actions.className = 'app-dialog-actions';
    let result = false;
    const ok = document.createElement('button');
    ok.type = 'button';
    ok.className = 'btn ' + (danger ? 'danger' : 'primary');
    ok.textContent = confirmText;
    ok.addEventListener('click', () => { result = true; dialog.close(); });
    if (cancelText) {
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.className = 'btn line';
      cancel.textContent = cancelText;
      cancel.addEventListener('click', () => dialog.close());
      actions.appendChild(cancel);
    }
    actions.appendChild(ok);
    box.appendChild(actions);
    dialog.appendChild(box);
    // 팝업 바깥(어두운 부분)을 누르면 취소
    dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
    dialog.addEventListener('close', () => {
      dialog.remove();
      if (opener && opener.focus && document.contains(opener)) opener.focus();
      resolve(result);
    });
    document.body.appendChild(dialog);
    dialog.showModal();
    // 지우기처럼 되돌릴 수 없는 일은 '취소'에 먼저 초점 (실수로 Enter 눌러도 안전)
    (danger && cancelText ? actions.firstChild : ok).focus();
  });
}

// ----- 그룹 이미지 (방장이 방 만들 때 고름) -----
// 서버 team_service.GROUP_ICONS와 같은 id. 첫 화면 기차 그림과 같은 색·표정으로 그린 고정 SVG라 innerHTML로 넣어도 된다.
const FACE = '#1F2A44', CHEEK = '#FFB6C6';
const GROUP_ICONS = {
  moon: { label: '달', svg: `<svg viewBox="0 0 64 64" aria-hidden="true">
    <rect width="64" height="64" rx="18" fill="#33307A"/>
    <path d="M51 9 l1.6 3.6 3.6 1.6 -3.6 1.6 -1.6 3.6 -1.6 -3.6 -3.6 -1.6 3.6 -1.6z" fill="#FFD45C"/>
    <circle cx="12" cy="14" r="1.8" fill="#FFE9A8"/><circle cx="54" cy="50" r="1.6" fill="#FFE9A8"/>
    <circle cx="31" cy="35" r="18" fill="#FFD45C"/>
    <circle cx="23" cy="25" r="3.2" fill="#F2BC3A"/><circle cx="41" cy="45" r="2.4" fill="#F2BC3A"/>
    <circle cx="25" cy="35" r="2.6" fill="${FACE}"/><circle cx="37" cy="35" r="2.6" fill="${FACE}"/>
    <ellipse cx="20.5" cy="40.5" rx="3.2" ry="2" fill="${CHEEK}"/><ellipse cx="41.5" cy="40.5" rx="3.2" ry="2" fill="${CHEEK}"/>
    <path d="M27.5 40.5 Q31 44 34.5 40.5" fill="none" stroke="${FACE}" stroke-width="2.4" stroke-linecap="round"/>
  </svg>` },
  subway: { label: '지하철', svg: `<svg viewBox="0 0 64 64" aria-hidden="true">
    <rect width="64" height="64" rx="18" fill="#1D3A86"/>
    <rect x="27" y="7" width="10" height="7" rx="3.5" fill="#2A50B0"/>
    <rect x="13" y="11" width="38" height="40" rx="13" fill="#3D6CE0"/>
    <rect x="18" y="17" width="28" height="19" rx="7" fill="#FFF3C4"/>
    <circle cx="26" cy="25.5" r="2.3" fill="${FACE}"/><circle cx="38" cy="25.5" r="2.3" fill="${FACE}"/>
    <ellipse cx="22" cy="30.5" rx="2.6" ry="1.6" fill="${CHEEK}"/><ellipse cx="42" cy="30.5" rx="2.6" ry="1.6" fill="${CHEEK}"/>
    <path d="M29 30 Q32 33 35 30" fill="none" stroke="${FACE}" stroke-width="2.2" stroke-linecap="round"/>
    <rect x="13" y="39" width="38" height="3" fill="#2A50B0"/>
    <circle cx="20" cy="45.5" r="2.6" fill="#FFD45C"/><circle cx="44" cy="45.5" r="2.6" fill="#FFD45C"/>
    <rect x="18" y="49" width="8" height="5" rx="2.5" fill="#0A1120"/><rect x="38" y="49" width="8" height="5" rx="2.5" fill="#0A1120"/>
    <rect x="9" y="54" width="46" height="3" rx="1.5" fill="#5A73B8"/>
  </svg>` },
  bus: { label: '심야버스', svg: `<svg viewBox="0 0 64 64" aria-hidden="true">
    <rect width="64" height="64" rx="18" fill="#1E5E4E"/>
    <rect x="22" y="8" width="20" height="7" rx="3.5" fill="#FFD45C"/>
    <rect x="9" y="13" width="46" height="35" rx="10" fill="#4CC38A"/>
    <rect x="14" y="18" width="36" height="16" rx="6" fill="#FFF3C4"/>
    <circle cx="26" cy="25.5" r="2.3" fill="${FACE}"/><circle cx="38" cy="25.5" r="2.3" fill="${FACE}"/>
    <ellipse cx="21" cy="30" rx="2.6" ry="1.6" fill="${CHEEK}"/><ellipse cx="43" cy="30" rx="2.6" ry="1.6" fill="${CHEEK}"/>
    <path d="M29 29.5 Q32 32.5 35 29.5" fill="none" stroke="${FACE}" stroke-width="2.2" stroke-linecap="round"/>
    <rect x="9" y="37" width="46" height="3" fill="#2E9C6A"/>
    <circle cx="15.5" cy="43" r="2.4" fill="#FFD45C"/><circle cx="48.5" cy="43" r="2.4" fill="#FFD45C"/>
    <circle cx="20" cy="49" r="5" fill="#0A1120"/><circle cx="20" cy="49" r="2" fill="#7C8BAA"/>
    <circle cx="44" cy="49" r="5" fill="#0A1120"/><circle cx="44" cy="49" r="2" fill="#7C8BAA"/>
  </svg>` },
  clock: { label: '알람시계', svg: `<svg viewBox="0 0 64 64" aria-hidden="true">
    <rect width="64" height="64" rx="18" fill="#4A2F7A"/>
    <circle cx="17" cy="17" r="7" fill="#FF8FA3"/><circle cx="47" cy="17" r="7" fill="#FF8FA3"/>
    <path d="M21 50 L16 57 M43 50 L48 57" stroke="#FF8FA3" stroke-width="4" stroke-linecap="round"/>
    <circle cx="32" cy="35" r="19" fill="#FF8FA3"/>
    <circle cx="32" cy="35" r="14.5" fill="#FFF3C4"/>
    <path d="M32 35 V25.5 M32 35 L38.5 38" stroke="${FACE}" stroke-width="2.6" stroke-linecap="round"/>
    <circle cx="32" cy="35" r="2" fill="${FACE}"/>
    <ellipse cx="23" cy="40.5" rx="2.8" ry="1.7" fill="${CHEEK}"/><ellipse cx="41" cy="40.5" rx="2.8" ry="1.7" fill="${CHEEK}"/>
    <path d="M28.5 43.5 Q32 46.5 35.5 43.5" fill="none" stroke="${FACE}" stroke-width="2.2" stroke-linecap="round"/>
  </svg>` },
};
const DEFAULT_GROUP_ICON = 'moon';

// ----- 그룹·프로필 사진 -----
// 값: 기본 그림 id(GROUP_ICONS) / 직접 넣은 사진 data URL / '' (닉네임 첫 글자)
const isPhoto = v => typeof v === 'string' && /^data:image\/(jpeg|png|webp);base64,/.test(v);
function setAvatar(el, value, fallbackText) {
  el.textContent = '';
  if (isPhoto(value)) {
    const img = document.createElement('img');
    img.src = value;   // 서버가 형식을 확인한 data URL만 온다
    img.alt = '';
    el.appendChild(img);
  } else if (GROUP_ICONS[value]) {
    el.innerHTML = GROUP_ICONS[value].svg;  // 고정 SVG
  } else {
    const s = document.createElement('span');
    s.className = 'avatar-initial';
    s.textContent = (fallbackText || '').trim().charAt(0) || '?';
    el.appendChild(s);
  }
}
function avatarNode(value, fallbackText, cls) {
  const el = document.createElement('span');
  el.className = 'avatar ' + (cls || '');
  el.setAttribute('aria-hidden', 'true');
  setAvatar(el, value, fallbackText);
  return el;
}

// 고른 사진을 가운데 정사각형으로 잘라 256px JPEG data URL로 (서버에 보내기 좋은 크기, 보통 20~40KB)
function photoToDataUrl(file, size = 256) {
  return new Promise((resolve, reject) => {
    if (!file || !/^image\//.test(file.type)) return reject(new Error('사진 파일만 넣을 수 있어'));
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const side = Math.min(img.naturalWidth, img.naturalHeight);
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = size;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#FFFFFF';  // 투명한 PNG도 JPEG로 바꿀 때 검게 안 나오게
      ctx.fillRect(0, 0, size, size);
      ctx.drawImage(img, (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, 0, 0, size, size);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL('image/jpeg', 0.85));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('이 사진은 못 읽었어. 다른 사진으로 해 줘')); };
    img.src = url;
  });
}

// 동그란 사진 + ✏️ 버튼. 누르면 panel에 기본 그림 4개와 [사진 넣기]가 펼쳐진다.
// wrap: 사진이 들어갈 빈 div, panel: 펼칠 빈 div(hidden). fallback(): 사진이 비었을 때 보일 글자
function avatarPicker(wrap, panel, { initial = '', label = '사진', fallback = () => '', onChange = () => {} } = {}) {
  let value = initial;
  const preview = avatarNode(value, fallback(), 'big');
  const edit = document.createElement('button');
  edit.type = 'button';
  edit.className = 'avatar-edit';
  edit.setAttribute('aria-label', label + ' 바꾸기');
  edit.setAttribute('aria-expanded', 'false');
  edit.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/></svg>';
  wrap.classList.add('avatar-wrap');
  wrap.append(preview, edit);

  const grid = document.createElement('div');
  grid.className = 'avatar-options';
  const hint = document.createElement('p');
  hint.className = 'hint error';
  hint.setAttribute('role', 'alert');
  Object.entries(GROUP_ICONS).forEach(([id, icon]) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'avatar-option';
    b.dataset.value = id;
    b.innerHTML = icon.svg;  // 고정 SVG. 그림 아래 글자는 없이, 이름은 화면 읽기 도구용으로만
    b.setAttribute('aria-label', icon.label);
    b.title = icon.label;
    b.addEventListener('click', () => choose(id));
    grid.appendChild(b);
  });
  // 직접 사진 넣기: 갤러리·카메라에서 고르기
  const upload = document.createElement('label');
  upload.className = 'avatar-option upload';
  upload.innerHTML = '<span class="upload-plus" aria-hidden="true">📷</span>';
  upload.title = '사진 넣기';
  const ut = document.createElement('span');
  ut.className = 'sr-only';
  ut.textContent = '사진 넣기';
  const file = document.createElement('input');
  file.type = 'file';
  file.accept = 'image/*';
  file.className = 'sr-only';
  file.addEventListener('change', async () => {
    hint.textContent = '';
    try { choose(await photoToDataUrl(file.files[0])); }
    catch (e) { hint.textContent = e.message; }
    file.value = '';
  });
  upload.append(ut, file);
  grid.appendChild(upload);
  panel.classList.add('avatar-panel');
  panel.append(grid, hint);

  function open(on) {
    panel.hidden = !on;
    edit.setAttribute('aria-expanded', String(on));
  }
  function mark() {
    grid.querySelectorAll('.avatar-option').forEach(b => {
      const on = b.dataset.value ? b.dataset.value === value : isPhoto(value);
      b.classList.toggle('on', on);
      if (b.dataset.value) b.setAttribute('aria-pressed', String(on));
    });
  }
  function choose(v) {
    value = v;
    setAvatar(preview, value, fallback());
    mark();
    open(false);
    onChange(value);
  }
  edit.addEventListener('click', () => open(panel.hidden));
  preview.addEventListener('click', () => open(panel.hidden));
  mark();
  return {
    get value() { return value; },
    refresh() { setAvatar(preview, value, fallback()); },  // 닉네임이 바뀌면 첫 글자 다시 그리기
    set(v) { value = v || ''; setAvatar(preview, value, fallback()); mark(); },  // 밖에서 값 넣기 (내 프로필 채우기)
  };
}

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
// 홈 대시보드에서 보고 있는 그룹. 방을 만들거나 들어가면 그 그룹을 골라 두고 홈으로 간다
const CURRENT_ROOM_KEY = 'makcha-current-room';
function openRoomHome(code, { replace = false } = {}) {
  try { localStorage.setItem(CURRENT_ROOM_KEY, code.toUpperCase()); } catch (e) { /* 무시 */ }
  if (replace) location.replace('index.html#home'); else location.href = 'index.html#home';
}
// 이 폰으로 들어가 있는 방 (끝난 방은 빼고 최근 순). 브라우저를 껐다 켜도 첫 화면에서 돌아갈 수 있게
// 이 폰에 저장된 그룹 전부. 끝난 그룹(다음 날 아침 6시 지남)도 '종료된 그룹'으로 계속 남겨 둔다 (⋯ → 목록에서 지우기로만 빠짐)
function storedRooms() {
  const rooms = [];
  const now = Date.now();
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (!key || !key.startsWith('makcha-room:')) continue;
      const r = JSON.parse(localStorage.getItem(key) || 'null');
      if (!r) continue;
      const ends = r.expiresAt ? new Date(r.expiresAt).getTime() : NaN;
      rooms.push({ code: r.code || key.slice('makcha-room:'.length), placeLabel: r.placeLabel, nickname: r.nickname,
                   groupName: r.groupName, groupIcon: r.groupIcon, isHost: r.isHost,
                   memberId: r.memberId, token: r.token, seenAt: r.seenAt || 0,
                   expiresAt: r.expiresAt, createdAt: r.createdAt, ended: !!ends && ends <= now });
    }
  } catch (e) { /* 저장소를 못 쓰면 빈 목록 */ }
  return rooms;
}
// 진행 중인 그룹 (최근에 본 순)
function myRooms() {
  return storedRooms().filter(r => !r.ended).sort((a, b) => b.seenAt - a.seenAt);
}
// 종료된 그룹 (최근에 끝난 순)
function endedRooms() {
  return storedRooms().filter(r => r.ended).sort((a, b) => new Date(b.expiresAt) - new Date(a.expiresAt));
}
// 모임 날짜: 그룹을 만든 날 (예전에 저장된 그룹은 끝나는 시각에서 7시간 빼서 짐작)
// 새벽 4시 전에 만든 그룹은 전날 밤 모임으로 본다
function meetDate(r) {
  const base = r.createdAt ? new Date(r.createdAt).getTime() : new Date(r.expiresAt).getTime() - 7 * 3600000;
  const d = new Date(base - 4 * 3600000 * (r.createdAt && new Date(r.createdAt).getHours() < 4 ? 1 : 0));
  return (d.getMonth() + 1) + '월 ' + d.getDate() + '일';
}
// 그룹 목록을 ul에 그림 (없으면 container를 숨김). ⋯ 메뉴: 진행 중이면 방 수정하기 / 삭제하기, 종료됐으면 목록에서 지우기
// ended: true면 종료된 그룹 (서버에서 이미 지워져서 들어갈 수 없음)
function renderMyRooms(container, list, { ended = false } = {}) {
  const rooms = ended ? endedRooms() : myRooms();
  const rerender = () => renderMyRooms(container, list, { ended });
  list.innerHTML = '';
  rooms.forEach(r => {
    const li = document.createElement('li');
    li.className = 'my-room-item' + (ended ? ' ended' : '');
    const a = document.createElement(ended ? 'div' : 'a');
    a.className = 'my-room has-icon';
    if (!ended) a.href = 'room.html?code=' + encodeURIComponent(r.code);
    const icon = avatarNode(r.groupIcon || DEFAULT_GROUP_ICON, r.groupName || r.placeLabel, 'small');
    const text = document.createElement('div');
    const b = document.createElement('b');
    b.textContent = r.groupName || r.placeLabel || '술자리 방';
    const s = document.createElement('small');
    s.textContent = ended ? meetDate(r) + ' 모임' + (r.nickname ? ' · ' + r.nickname : '')
                          : '코드 ' + r.code + (r.nickname ? ' · ' + r.nickname + '(으)로 참여 중' : '');
    text.append(b, s);
    a.append(icon, text);

    // ⋯ 메뉴
    const more = document.createElement('button');
    more.type = 'button';
    more.className = 'my-room-more';
    more.textContent = '⋯';
    more.setAttribute('aria-label', b.textContent + ' 메뉴');
    more.setAttribute('aria-haspopup', 'menu');
    more.setAttribute('aria-expanded', 'false');
    const menu = document.createElement('div');
    menu.className = 'my-room-menu';
    menu.setAttribute('role', 'menu');
    menu.hidden = true;
    if (ended) {
      const delItem = menuItem('🗑️ 목록에서 지우기', () => forgetEndedRoom(r, rerender));
      delItem.classList.add('danger');
      menu.append(delItem);
    } else {
      const editItem = menuItem('✏️ 방 수정하기', () => { location.href = 'room-edit.html?code=' + encodeURIComponent(r.code); });
      const delItem = menuItem('🗑️ 삭제하기', () => deleteMyRoom(r, container, list));
      delItem.classList.add('danger');
      menu.append(editItem, delItem);
    }
    more.addEventListener('click', e => {
      e.stopPropagation();
      const open = menu.hidden;
      closeRoomMenus();
      menu.hidden = !open;
      more.setAttribute('aria-expanded', String(open));
    });
    // 종료된 그룹: 오른쪽 💬 → 그 그룹 채팅 (index.html chat.js). 끝난 뒤에도 계속 보고 보낼 수 있다
    let chatBtn = null;
    if (ended) {
      chatBtn = document.createElement('button');
      chatBtn.type = 'button';
      chatBtn.className = 'my-room-chat';
      chatBtn.dataset.code = r.code;
      chatBtn.setAttribute('aria-label', b.textContent + ' 채팅');
      chatBtn.innerHTML = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 11.5c0 4.1-3.6 7.5-8 7.5-1.2 0-2.3-.2-3.3-.6L4 20l1.3-3.7C4.5 15 4 13.3 4 11.5 4 7.4 7.6 4 12 4s8 3.4 8 7.5z"/></svg>';
    }
    li.append(...[a, chatBtn, more, menu].filter(Boolean));
    list.appendChild(li);
  });
  container.hidden = rooms.length === 0;
}
function menuItem(text, onClick) {
  const b = document.createElement('button');
  b.type = 'button';
  b.setAttribute('role', 'menuitem');
  b.textContent = text;
  b.addEventListener('click', () => { closeRoomMenus(); onClick(); });
  return b;
}
function closeRoomMenus() {
  document.querySelectorAll('.my-room-menu').forEach(m => { m.hidden = true; });
  document.querySelectorAll('.my-room-more').forEach(b => b.setAttribute('aria-expanded', 'false'));
}
document.addEventListener('click', e => { if (!e.target.closest('.my-room-menu')) closeRoomMenus(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeRoomMenus(); });

// 종료된 그룹 '목록에서 지우기': 서버에는 이미 없으므로 이 폰 목록에서만 지운다
async function forgetEndedRoom(r, rerender) {
  const name = r.groupName || r.placeLabel || '이 그룹';
  if (!await showDialog({ title: "'" + name + "'을 목록에서 지울까?", confirmText: '지우기', cancelText: '취소',
                          danger: true, art: 'sad' })) return;
  forgetMembership(r.code);
  rerender();
}
// 서버에서 방을 못 찾았을 때(404): 끝난 시각이 지났으면 '종료된 그룹'으로 남기고, 아니면(방장이 삭제 등) 목록에서 지운다
function forgetIfDeleted(code) {
  const r = loadMembership(code);
  const ended = r && r.expiresAt && new Date(r.expiresAt).getTime() <= Date.now();
  if (!ended) forgetMembership(code);
}

// '삭제하기': 방장이면 방 전체 삭제(모두에게서 사라짐), 멤버면 그 방에서 나가기. 지우기 전에 한 번 묻는다
async function deleteMyRoom(r, container, list) {
  const name = r.groupName || r.placeLabel || '이 방';
  const ask = r.isHost === true
    ? { title: "'" + name + "' 방을 삭제할까?", message: '방장이라서 친구들 화면에서도 방이 사라져.', confirmText: '삭제하기' }
    : r.isHost === false
    ? { title: "'" + name + "' 방에서 나갈까?", message: '방에서 내 정보가 지워지고 목록에서도 사라져.', confirmText: '나가기' }
    : { title: "'" + name + "' 방을 삭제할까?", message: '방장이면 모두에게서 방이 사라지고, 아니면 나만 방에서 나가.', confirmText: '삭제하기' };
  if (!await showDialog({ ...ask, cancelText: '취소', danger: true, art: 'sad' })) return;
  if (r.memberId && r.token) {
    try {
      await api('/api/rooms/' + encodeURIComponent(r.code) + '/members/' + encodeURIComponent(r.memberId),
                { method: 'DELETE', token: r.token });
    } catch (err) {
      // 404: 이미 없는 방, 403: 이 폰 정보가 그 방과 안 맞음 → 이 폰 목록에서만 지운다
      if (err.status !== 404 && err.status !== 403) {
        await showDialog({ title: '삭제하지 못했어', message: errorMessage(err, '잠깐 뒤에 다시 해 줘'), art: 'oops' });
        return;
      }
    }
  }
  forgetMembership(r.code);
  renderMyRooms(container, list);
}

// ----- 역 자동완성 -----
// input 아래 ul.suggest 에 /api/stations 후보를 보여 주고, 고르면 onChoose(station) 호출
function stationField(input, list, hint, onChoose) {
  const watchers = [];   // 고른 역이 바뀔 때 알려 줄 곳 (즐겨찾기 버튼 켜기·끄기)
  const field = { selected: null, watch: fn => watchers.push(fn) };
  const changed = () => watchers.forEach(fn => fn(field.selected));
  let timer = null, no = 0, results = [];
  function close() { list.hidden = true; list.innerHTML = ''; results = []; }
  function setHint(text, error) { hint.textContent = text; hint.classList.toggle('error', !!error); }
  function choose(st) {
    field.selected = st;
    input.value = st.name;
    close();
    setHint(st.lines.length ? '✓ ' + st.lines.join(' · ') : '✓');
    if (onChoose) onChoose(st);
    changed();
  }
  field.set = st => choose(st);
  input.addEventListener('input', () => {
    field.selected = null;
    if (onChoose) onChoose(null);
    changed();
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
