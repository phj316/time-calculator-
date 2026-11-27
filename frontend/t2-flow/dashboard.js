// 메인 화면 (index.html): 아래 탭 3개
//   🚩 새 그룹  : 그룹 만들기 + 초대 코드
//   🏠 홈       : 지금 보고 있는 그룹 대시보드 (내 일어날 시각, 출발·도착, 멤버별 시각·일정)
//   👥 내 그룹  : 이 폰으로 들어간 그룹 목록 (⋯ 메뉴: 방 수정하기 / 삭제하기)
// 그룹이 여러 개면 위쪽 ‹ › 로 넘겨 본다. 보고 있던 그룹은 이 폰에 기억한다.

const REFRESH_MS = 20000;
const TRACK_MINUTES = 120;   // 일어날 시각 2시간 전부터 기차가 집 쪽으로 움직임
const TABS = ['new', 'home', 'groups'];
// 시연 모드: index.html?now=22:30 처럼 열면 그 시각 기준으로 보여 준다 (방 화면의 시연 모드와 같은 서버 기능)
const DEMO_NOW = /^\d{2}:\d{2}$/.test(new URLSearchParams(location.search).get('now') || '')
  ? new URLSearchParams(location.search).get('now') : null;

let current = null;          // 보고 있는 그룹 코드
let room = null;             // 서버에서 받은 그룹 정보
const expanded = new Set();  // 일정이 펼쳐진 멤버 id (새로고침해도 유지)

// ---------------------------------------------------------------- 시간 계산
// 지하철 하루는 새벽 4시에 끝나므로 00:00~03:59는 24시 이후로 센다 (서버 wakeUpMinutes와 같은 기준)
function toMin(hhmm) {
  const [h, m] = String(hhmm).split(':').map(Number);
  return (h < 4 ? h + 24 : h) * 60 + m;
}
const hhmm = mins => String(Math.floor(mins / 60) % 24).padStart(2, '0') + ':' + String(mins % 60).padStart(2, '0');

// 멤버 일정: 자리에서 일어나기 → 출발역으로 출발 → 구간마다 탑승 → 도착
function stepsOf(m) {
  const segs = (m.selectedRoute && m.selectedRoute.segments) || [];
  if (m.error || m.wakeUpMinutes == null || !segs.length) return [];
  const steps = [
    { t: m.wakeUpMinutes, label: '자리에서 일어나기' },
    { t: m.wakeUpMinutes + m.prepMinutes, label: m.departure + '역으로 출발' },
  ];
  segs.forEach((s, i) => steps.push({ t: toMin(s.depart), label: (i === 0 ? s.from + '역' : s.from + ' 환승') + ' ' + s.line + ' 탑승' }));
  steps.push({ t: toMin(segs[segs.length - 1].arrive), label: m.arrival + '역 도착' });
  return steps;
}

// ---------------------------------------------------------------- 그룹 고르기
function pickCurrent() {
  const rooms = myRooms();
  if (!rooms.length) return null;
  let saved = null;
  try { saved = localStorage.getItem(CURRENT_ROOM_KEY); } catch (e) { /* 무시 */ }
  return rooms.some(r => r.code === saved) ? saved : rooms[0].code;
}
function setCurrent(code) {
  current = code;
  room = null;
  try { localStorage.setItem(CURRENT_ROOM_KEY, code); } catch (e) { /* 무시 */ }
  expanded.clear();
  loadRoom();
}
function stepGroup(delta) {
  const rooms = myRooms();
  const i = rooms.findIndex(r => r.code === current);
  if (rooms.length > 1) setCurrent(rooms[(i + delta + rooms.length) % rooms.length].code);
}
$('prev-group').addEventListener('click', () => stepGroup(-1));
$('next-group').addEventListener('click', () => stepGroup(1));

// ---------------------------------------------------------------- 위쪽
function renderTop() {
  const rooms = myRooms();
  const info = rooms.find(r => r.code === current);
  const name = $('group-name');
  if (room || info) {
    name.textContent = (room && (room.groupName || room.placeLabel)) || (info && (info.groupName || info.placeLabel)) || '그룹';
    name.href = 'room.html?detail=1&code=' + encodeURIComponent(current);   // 그룹 이름을 누르면 방 화면 (초대하기·출발역 바꾸기 등)
  } else {
    name.textContent = '';   // 그룹이 없으면 위쪽 가운데는 비워 둔다 (앱 이름 안 보이게)
    name.removeAttribute('href');
  }
  const count = room ? room.members.length : 0;
  $('group-count').hidden = !count;
  $('group-count').textContent = '👤' + count;
  $('group-count').setAttribute('aria-label', '인원 ' + count + '명');
  $('prev-group').hidden = $('next-group').hidden = rooms.length < 2;

  // 💬 채팅: 보고 있는 그룹이 있을 때만 (자리는 그대로 두고 안 보이게만 해서 위쪽 배치가 안 흔들림)
  $('chat-btn').style.visibility = current && loadMembership(current) ? 'visible' : 'hidden';
}
$('chat-btn').addEventListener('click', () => { if (current) openChat(current); });

// ---------------------------------------------------------------- 🏠 대시보드
async function loadRoom() {
  renderTop();
  $('dash-error').textContent = '';
  if (!current) { room = null; $('dash').hidden = true; $('dash-empty').hidden = false; renderMap(); return; }
  $('dash-empty').hidden = true;
  try {
    room = await api('/api/rooms/' + encodeURIComponent(current) + (DEMO_NOW ? '?now=' + DEMO_NOW : ''), { timeoutMs: 30000 });
  } catch (err) {
    if (err.status === 404) {               // 끝났거나 지워진 그룹 → 진행 중 목록에서 빼고 다음 그룹
      forgetIfDeleted(current);             // 끝난 그룹은 '종료된 그룹'으로 남김
      current = pickCurrent();
      return loadRoom();
    }
    if (!room) $('dash-error').textContent = errorMessage(err, '그룹 정보를 못 불러왔어');
    return;
  }
  const me = loadMembership(current);
  const mine = me && room.members.find(m => m.id === me.memberId);
  if (me && mine) saveMembership(current, me.memberId, me.token, {
    placeLabel: room.placeLabel, groupName: room.groupName, groupIcon: room.groupIcon, createdAt: room.createdAt,
    nickname: mine.nickname, isHost: !!mine.isHost, expiresAt: room.expiresAt, seenAt: Date.now() });
  renderDash(mine);
  renderMap();   // 🗺 지도 탭이 열려 있으면 같이 새로 그림
}

function renderDash(mine) {
  renderTop();
  $('dash').hidden = false;
  const now = toMin(room.now);

  // 내 일어날 시각 · 출발 · 도착 · 기차 위치
  // 일어날 시각이 지났으면 (서버 판정 MISSED) 큰 시각 대신 '막차를 놓쳤어!'
  // 출발했거나 도착했으면 시각이 지나도 놓친 게 아님
  const missed = !!mine && mine.status === 'MISSED' && !mine.departed;
  $('my-time').textContent = missed ? '막차를 놓쳤어!' : (mine && mine.wakeUpTime) || '--:--';
  $('my-time-label').textContent = missed ? '일어나야 할 시간 ' + mine.wakeUpTime : '일어나야 할 시간';
  const left = mine && mine.wakeUpMinutes != null ? mine.wakeUpMinutes - now : TRACK_MINUTES;
  // 도착했으면 기차는 집 앞에
  const pct = mine && mine.arrived ? 1 : Math.min(1, Math.max(0, (TRACK_MINUTES - left) / TRACK_MINUTES));
  $('dash-train').style.left = 'calc((100% - 92px) * ' + pct.toFixed(3) + ')';
  $('my-time').classList.toggle('soon', !!mine && left <= 10 && left > 0);
  $('my-time').classList.toggle('missed', missed);
  updatePlanB(mine, missed);

  // 멤버: 일어날 시각이 빠른 사람이 맨 위, 늦은 사람이 맨 아래 (막차를 못 찾은 사람·먼저 간 사람은 맨 아래)
  const rank = m => m.left ? 2 : m.wakeUpMinutes == null ? 1 : 0;
  const members = [...room.members].sort((a, b) => rank(a) - rank(b) || (a.wakeUpMinutes || 0) - (b.wakeUpMinutes || 0));
  const list = $('members');
  list.textContent = '';
  // 가장 먼저 일어나야 하는 사람 (지금 시각과 상관없이, 이미 지난 사람도 포함해 가장 빠른 사람): ⏰ 배지
  const firstUp = members.find(m => !m.left && m.wakeUpMinutes != null);
  members.forEach(m => {
    const li = document.createElement('li');
    li.className = 'dash-member' + (mine && m.id === mine.id ? ' me' : '') + (m.left ? ' left' : '')
      + (m.status === 'MISSED' && !m.left ? ' missed' : '');   // 시간이 지난 사람: 줄을 살짝 흐리게 (출발·도착했어도)
    const row = document.createElement('div');
    row.className = 'dash-member-row';

    const pic = document.createElement('div');
    const isFirst = firstUp && m.id === firstUp.id;
    pic.className = 'dash-pic' + (isFirst ? ' first' : '');
    pic.appendChild(avatarNode(m.avatar, m.nickname));
    if (isFirst) {
      const alarm = document.createElement('span');
      alarm.className = 'first-badge';
      alarm.textContent = '⏰';
      alarm.setAttribute('role', 'img');
      alarm.setAttribute('aria-label', '가장 먼저 일어나야 해');
      pic.appendChild(alarm);
    }

    const main = document.createElement('div');
    main.className = 'dash-member-main';
    // 한 줄: 닉네임 (방장 이름표) + 출발역 → 도착역 (작고 흐리게)
    // 다음 줄: 일어날 시각 + (내 줄에만) [출발] [도착] 버튼
    const isMine = !!mine && m.id === mine.id;
    const line1 = document.createElement('div');
    line1.className = 'dash-member-name';
    const nm = document.createElement('b');
    nm.textContent = m.nickname;
    if (m.isHost) {   // 방장: 이름 옆 작은 노란 이름표 (방 화면과 같은 표시)
      const tag = document.createElement('span');
      tag.className = 'host-badge';
      tag.textContent = '방장';
      nm.appendChild(tag);
    }
    const route = document.createElement('small');
    route.textContent = m.error ? '막차를 못 찾았어' : m.departure + ' → ' + m.arrival;
    line1.append(nm, route);
    const line2 = document.createElement('div');
    line2.className = 'dash-member-time';
    const t = document.createElement('b');
    t.textContent = m.wakeUpTime || '--:--';
    if (m.status && !m.departed) t.className = m.status.toLowerCase();   // 출발·도착한 사람은 놓침 색 없이
    line2.appendChild(t);
    if (isMine) line2.append(tripButton(m, 'departed', '출발'), tripButton(m, 'arrived', '도착'));
    main.append(line1, line2);
    row.append(pic, main);

    // 다른 사람 줄 오른쪽: 그 사람이 [출발]·[도착]을 눌렀으면 '가는 중' / '도착했어!'
    if (!isMine && (m.arrived || m.departed)) {
      const trip = document.createElement('span');
      trip.className = 'trip-status ' + (m.arrived ? 'arrived' : 'going');
      trip.textContent = m.arrived ? '🏠 도착했어!' : '🚃 가는 중';
      row.appendChild(trip);
    }

    // ▽ 일정 펼치기: 내 줄에만
    const steps = isMine ? stepsOf(m) : [];
    if (steps.length) {
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'dash-toggle';
      const open = expanded.has(m.id);
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', m.nickname + ' 일정 ' + (open ? '접기' : '펼치기'));
      toggle.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';
      toggle.addEventListener('click', () => {
        if (expanded.has(m.id)) expanded.delete(m.id); else expanded.add(m.id);
        renderDash(mine);
      });
      row.appendChild(toggle);
    }
    li.appendChild(row);

    if (steps.length && expanded.has(m.id)) {
      const ol = document.createElement('ol');
      ol.className = 'dash-steps';
      steps.forEach((s, i) => {
        const step = document.createElement('li');
        step.className = (s.t <= now ? 'done' : '') + (i === steps.length - 1 ? ' last' : '');
        const label = document.createElement('span');
        label.textContent = s.label;
        const time = document.createElement('b');
        time.textContent = hhmm(s.t);
        step.append(label, time);
        ol.appendChild(step);
      });
      li.appendChild(ol);
    }
    list.appendChild(li);
  });
}

// ---------------------------------------------------------------- 🚕 플랜 B
// 내가 막차를 놓쳤으면 (출발·먼저 감·막차 못 찾음은 제외) 큰 시각 아래에 A안·B안 택시비 카드.
// 대시보드는 20초마다 새로 불러오지만 택시비(카카오 API)는 처음 한 번, 그 뒤로는 5분마다만 다시 계산한다.
// A안 택시는 술자리 장소에서 출발로 본다 (폰은 http라 현재 위치를 못 쓰고, 그룹에 장소 좌표가 있음).
const PLAN_B_REFRESH_MS = 5 * 60 * 1000;
const planB = { key: null, at: 0, busy: false };
function updatePlanB(mine, missed) {
  if (!missed || mine.left || mine.error) {
    planB.key = null;
    PlanBView.clear();
    return;
  }
  const key = [current, mine.departure, mine.arrival, mine.walkMinutes, room.dayType].join('|');
  const fresh = key !== planB.key;   // 그룹을 넘겼거나 출발역·목적지가 바뀜 → 처음부터
  if (planB.busy || (!fresh && Date.now() - planB.at < PLAN_B_REFRESH_MS)) return;
  planB.key = key;
  planB.at = Date.now();
  planB.busy = true;
  if (fresh) { PlanBView.clear(); PlanBView.status('택시비 계산 중…'); }
  const placeLabel = room.placeLabel || '술자리';
  const body = { departure: mine.departure, arrival: mine.arrival, dayType: room.dayType,
                 walkMinutes: mine.walkMinutes, lat: room.lat, lng: room.lng };
  if (DEMO_NOW) body.now = room.now;   // 시연 모드: 화면과 같은 시각 기준
  api('/api/plan-b', { method: 'POST', body, timeoutMs: 15000 })
    .then(pb => { if (planB.key === key) PlanBView.render(pb, { originLabel: placeLabel }); })
    .catch(() => {
      if (planB.key !== key) return;
      planB.at = 0;   // 다음 새로고침(20초 뒤)에 다시 시도
      if (fresh) PlanBView.status('택시비를 계산하지 못했어. 잠시 뒤에 다시 해 줘.');
    })
    .finally(() => { planB.busy = false; });
}

// [출발] · [도착]: 내 줄에만. 누르면 켜지고, 한 번 더 누르면 취소 (도착하면 출발도 같이, 출발 취소하면 도착도 같이)
function tripButton(mine, key, label) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'trip-btn ' + key;
  b.textContent = label;
  b.setAttribute('aria-pressed', String(!!mine[key]));
  b.addEventListener('click', async () => {
    const me = loadMembership(current);
    if (!me) return;
    b.disabled = true;
    try {
      await api('/api/rooms/' + encodeURIComponent(current) + '/members/' + encodeURIComponent(me.memberId),
                { method: 'PATCH', body: { [key]: !mine[key] }, token: me.token });
      await loadRoom();
    } catch (err) {
      b.disabled = false;
      await showDialog({ title: '못 바꿨어', message: errorMessage(err, '잠깐 뒤에 다시 해 줘'), art: 'oops' });
    }
  });
  return b;
}

// ---------------------------------------------------------------- 👥 내 그룹 목록
// 진행 중 · 종료된 그룹 두 칸은 그룹이 없어도 항상 보인다 (그룹 만들기는 오른쪽 아래 +)
function renderGroups() {
  renderMyRooms($('my-rooms'), $('my-room-list'));
  renderMyRooms($('ended-rooms'), $('ended-room-list'), { ended: true });
  $('my-rooms').hidden = false;
  $('ended-rooms').hidden = false;
}
// 목록에서 그룹을 누르면 그 그룹 대시보드로 (⋯ 메뉴는 그대로)
$('my-room-list').addEventListener('click', e => {
  const a = e.target.closest('a.my-room');
  if (!a) return;
  e.preventDefault();
  setCurrent(new URL(a.href).searchParams.get('code'));
  showTab('home');
});

// 종료된 그룹을 누르면 그날 채팅 다시 보기
$('ended-room-list').addEventListener('click', e => {
  const item = e.target.closest('.my-room[data-code]');
  if (item) openChat(item.dataset.code, { ended: true });
});
$('ended-room-list').addEventListener('keydown', e => {
  const item = e.target.closest('.my-room[data-code]');
  if (item && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openChat(item.dataset.code, { ended: true }); }
});

// ---------------------------------------------------------------- 🚩 초대 코드
const CODE_LENGTH = 6;  // 방 코드 길이 (backend team_repo.CODE_LENGTH와 같음)
// 초대 코드 칸: 홈(그룹이 없을 때)과 지도 탭에 하나씩. 6자리를 다 넣으면 → 버튼이 파래진다
function codeForm(formId, inputId, goId) {
  const value = () => $(inputId).value.trim().toUpperCase();
  $(inputId).addEventListener('input', () => { $(goId).disabled = value().length !== CODE_LENGTH; });
  $(formId).addEventListener('submit', e => {
    e.preventDefault();
    const c = value();
    if (c.length === CODE_LENGTH) location.href = 'room.html?code=' + encodeURIComponent(c);
    else $(inputId).focus();
  });
}
codeForm('home-code-form', 'home-code-input', 'home-code-go');

// ---------------------------------------------------------------- ⚙️ 설정 (화면 모드 · 내 프로필 · 로그아웃)
// 내 프로필은 여기서만 들어간다 (홈 왼쪽 위 자리는 💬 채팅)
$('settings-btn').addEventListener('click', openSettings);
function openSettings() {
  const login = loadAuth();
  const dialog = document.createElement('dialog');
  dialog.className = 'app-dialog sheet';
  dialog.setAttribute('aria-label', '설정');
  const box = document.createElement('div');
  box.className = 'sheet-box';
  const item = (text, onClick, cls) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'sheet-item' + (cls ? ' ' + cls : '');
    b.textContent = text;
    b.addEventListener('click', () => { dialog.close(); onClick(); });
    box.appendChild(b);
  };
  item(currentTheme() === 'light' ? '🌙 다크 모드' : '☀️ 화이트 모드',
       () => setTheme(currentTheme() === 'light' ? 'dark' : 'light'));
  if (login && login.user) {
    item('👤 내 프로필', () => { location.href = 'signup.html?mode=edit'; });
    item('🚪 로그아웃', logout, 'danger');
  } else {
    item('🔑 로그인', () => { location.href = 'login.html'; });
  }
  item('닫기', () => {}, 'muted');
  dialog.appendChild(box);
  dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
  dialog.addEventListener('close', () => dialog.remove());
  document.body.appendChild(dialog);
  dialog.showModal();
  box.firstChild.focus();
}
async function logout() {
  if (!await showDialog({ title: '로그아웃할까?', confirmText: '로그아웃', cancelText: '취소', art: 'sad' })) return;
  try { await api('/api/auth/logout', { method: 'POST', auth: true }); } catch (e) { /* 서버가 안 돼도 폰에서는 로그아웃 */ }
  clearAuth();
  location.replace('start.html');
}

// ---------------------------------------------------------------- 탭
function showTab(name) {
  if (!TABS.includes(name)) name = 'home';
  TABS.forEach(t => { $('tab-' + t).hidden = t !== name; });
  $('fab-new').hidden = name !== 'groups';
  document.querySelectorAll('.tab').forEach(b => {
    if (b.dataset.tab === name) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  });
  history.replaceState(null, '', location.search + '#' + name);   // ?now= 시연 모드는 유지
  closeRoomMenus();
  if (name === 'groups') renderGroups();
  if (name === 'new') { if (current) loadRoom(); else renderMap(); }   // 🗺 지도
  if (name === 'home') {
    const pick = pickCurrent();
    if (pick !== current) setCurrent(pick); else if (current) loadRoom(); else loadRoom();
  }
}
document.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => showTab(b.dataset.tab)));
document.querySelectorAll('[data-go]').forEach(b => b.addEventListener('click', () => showTab(b.dataset.go)));

// ---------------------------------------------------------------- 시작
current = pickCurrent();
refreshMe().then(renderTop);
const first = location.hash.slice(1);
showTab(TABS.includes(first) ? first : 'home');   // 기본 화면은 언제나 홈 (그룹이 없어도 홈에서 만들기·초대 코드)
setInterval(() => { if (!document.hidden && (!$('tab-home').hidden || !$('tab-new').hidden) && current) loadRoom(); }, REFRESH_MS);
addEventListener('resize', () => renderMap());
