// 메인 칸 (home.html #main): 참여 중인 그룹 하나를 크게 보여 줌
// - 윗줄: 내 정보 / ‹ 그룹명 › · 인원 / 설정  (내 정보·설정은 아직 기능 없음)
// - 내가 일어날 시각 + 선로 위 기차가 집으로 다가감
// - 멤버: 먼저 일어날 사람부터. 1등은 왕관 + '오늘의 막차 요정~'. ▽ 누르면 그 사람 일정
// 사용자 입력(닉네임·장소)은 항상 textContent로 넣는다 (innerHTML 금지)

const MAIN_ROOM_KEY = 'makcha-main-room';   // 메인 칸에서 보고 있던 그룹 코드 (껐다 켜도 그대로)
const TRACK_MINUTES = 120;                  // 일어날 시각 2시간 전부터 기차가 출발점에서 움직이기 시작
const REFRESH_MS = 20000;                   // 20초마다 새로 불러오기

let mainRooms = [];        // 참여 중인 그룹 목록 (home.html의 renderAll이 넘겨 줌)
let mainCode = null;       // 지금 보고 있는 그룹 코드
let mainRoom = null;       // 서버에서 받은 방 정보
let refreshTimer = null;
const openMembers = new Set();  // 펼쳐 둔 멤버 (새로 그려도 펼친 채로)

// home.html의 renderAll()이 부름
function showMainGroup(active) {
  mainRooms = active;
  const hasGroup = active.length > 0;
  $('group-view').hidden = !hasGroup;
  $('no-group').hidden = hasGroup;
  $('gv-prev').hidden = $('gv-next').hidden = active.length < 2;
  $('gv-name-btn').disabled = active.length < 2;
  $('gv-count').hidden = true;
  clearInterval(refreshTimer);
  if (!hasGroup) {
    mainCode = null;
    $('gv-name').textContent = '막차시계';
    return;
  }
  // 전에 보던 그룹이 아직 있으면 그대로, 아니면 가장 최근 그룹
  let saved = null;
  try { saved = localStorage.getItem(MAIN_ROOM_KEY); } catch (e) { /* 무시 */ }
  const keep = active.find(r => r.code === (mainCode || saved));
  selectGroup((keep || active[0]).code);

  // 그룹이 2개 이상이면, 앱을 켜고 처음 메인에 왔을 때 한 번 물어봄
  let asked = false;
  try { asked = sessionStorage.getItem(PICKED_KEY) === '1'; } catch (e) { /* 무시 */ }
  if (active.length >= 2 && !asked && location.hash.slice(1) !== 'group' && location.hash.slice(1) !== 'map') openPicker();
}

// ----- 어느 그룹을 볼까요? 창 -----
const PICKED_KEY = 'makcha-group-picked';   // 이번에 앱을 켠 동안 이미 골랐는지 (앱을 다시 켜면 다시 물어봄)

function openPicker() {
  const list = $('picker-list');
  list.innerHTML = '';
  mainRooms.forEach(r => {
    const li = document.createElement('li');
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'picker-item' + (r.code === mainCode ? ' current' : '');
    const name = document.createElement('b');
    name.textContent = kindEmoji(r.kind) + ' ' + groupTitle(r);
    const sub = document.createElement('small');
    sub.textContent = '코드 ' + r.code + (r.nickname ? ' · ' + r.nickname + '(으)로 참여' : '');
    b.append(name, sub);
    b.addEventListener('click', () => { selectGroup(r.code); closePicker(); });
    li.appendChild(b);
    list.appendChild(li);
  });
  $('picker').hidden = false;
  const first = list.querySelector('.current') || list.querySelector('button');
  if (first) first.focus();
}

function closePicker() {
  $('picker').hidden = true;
  try { sessionStorage.setItem(PICKED_KEY, '1'); } catch (e) { /* 무시 */ }
}

$('gv-name-btn').addEventListener('click', openPicker);
// 바깥(어두운 부분)을 누르거나 Esc → 지금 그룹 그대로 닫기
$('picker').addEventListener('click', e => { if (e.target === $('picker')) closePicker(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('picker').hidden) closePicker(); });

function selectGroup(code) {
  if (code !== mainCode) { openMembers.clear(); mainRoom = null; }
  mainCode = code;
  try { localStorage.setItem(MAIN_ROOM_KEY, code); } catch (e) { /* 무시 */ }
  const r = mainRooms.find(x => x.code === code);
  $('gv-name').textContent = groupTitle(r);
  if (!mainRoom) {
    $('gv-time').textContent = '--:--';
    $('gv-members').innerHTML = '';
    $('gv-note').textContent = '불러오는 중…';
  }
  loadMainRoom();
  clearInterval(refreshTimer);
  refreshTimer = setInterval(loadMainRoom, REFRESH_MS);
}

// ‹ › : 그룹이 여러 개일 때 넘겨 보기
function moveGroup(step) {
  const i = mainRooms.findIndex(r => r.code === mainCode);
  const next = mainRooms[(i + step + mainRooms.length) % mainRooms.length];
  if (next) selectGroup(next.code);
}
$('gv-prev').addEventListener('click', () => moveGroup(-1));

// 왼쪽 위 '내 정보' 버튼: 프로필 사진을 정해 두었으면 사진으로
(function showMyPhoto() {
  const photo = loadProfile().photo;
  if (!photo) return;
  const img = document.createElement('img');
  img.src = photo;
  img.alt = '';
  $('btn-me').innerHTML = '';
  $('btn-me').appendChild(img);
})();
$('gv-next').addEventListener('click', () => moveGroup(1));

async function loadMainRoom() {
  const code = mainCode;
  if (!code) return;
  try {
    const room = await api('/api/rooms/' + encodeURIComponent(code), { timeoutMs: 30000 });
    if (code !== mainCode) return;   // 그사이 다른 그룹으로 넘김
    mainRoom = room;
    drawMainRoom();
  } catch (e) {
    if (code !== mainCode) return;
    if (e.status === 404) {          // 방이 끝남 → 종료된 그룹으로 옮기고 다시 그림
      markRoomEnded(code);
      renderAll();
      return;
    }
    if (!mainRoom) $('gv-note').textContent = '그룹 정보를 못 불러왔어요. 서버가 켜져 있는지 확인해 주세요';
  }
}

function drawMainRoom() {
  const room = mainRoom;
  const saved = mainRooms.find(r => r.code === mainCode) || {};
  const me = room.members.find(m => m.id === saved.memberId);

  $('gv-name').textContent = groupTitle(room);
  $('gv-count').hidden = false;
  $('gv-count-num').textContent = room.members.filter(m => !m.left).length;

  // 내 시각
  $('gv-time').textContent = (me && me.wakeUpTime) || '--:--';
  drawTrack(me);

  // 멤버 목록
  const list = $('gv-members');
  list.innerHTML = '';
  const firstId = room.firstWake && room.firstWake.memberId;
  room.members.forEach(m => list.appendChild(memberItem(m, m.id === firstId, me && m.id === me.id)));
  $('gv-note').textContent = '20초마다 새로 불러와요';
}

// 선로 위 기차: 일어날 시각이 가까울수록 오른쪽 집에 가까워짐
function drawTrack(me) {
  const train = $('gv-train');
  if (!me || !me.wakeUpTime) {
    train.style.left = '0%';
    $('gv-left').textContent = me && me.errorMessage ? '막차를 못 찾았어요' : '';
    return;
  }
  const left = Math.round((toDate(me.wakeUpTime, Date.now()) - Date.now()) / 60000);  // 남은 분
  const progress = Math.min(1, Math.max(0, 1 - left / TRACK_MINUTES));
  train.style.left = 'calc(' + (progress * 100) + '% - ' + (progress * 82) + 'px)';  // 기차·집 너비만큼 빼기
  $('gv-left').textContent = left > 0 ? '일어날 때까지 ' + duration(left) : '일어날 시간이 지났어요!';
}

const duration = min => (min >= 60 ? Math.floor(min / 60) + '시간 ' : '') + (min % 60) + '분';

// 멤버 한 줄 (<details>: 누르면 일정이 펼쳐짐)
function memberItem(m, isFirst, isMe) {
  const li = document.createElement('li');
  const item = document.createElement('details');
  item.className = 'gv-member' + (isMe ? ' me' : '') + (m.left ? ' left' : '');
  item.open = openMembers.has(m.id);
  item.addEventListener('toggle', () => { if (item.open) openMembers.add(m.id); else openMembers.delete(m.id); });

  const summary = document.createElement('summary');

  // 동그란 프로필 (닉네임 첫 글자). 1등은 왕관
  const avatar = document.createElement('span');
  avatar.className = 'gv-avatar' + (isFirst ? ' first' : '');
  const photo = isMe && loadProfile().photo;   // 내 줄은 프로필 사진 (다른 사람 사진은 아직 서버에 없음)
  if (photo) {
    const img = document.createElement('img');
    img.src = photo;
    img.alt = '';
    avatar.appendChild(img);
  } else {
    avatar.textContent = Array.from(m.nickname)[0] || '?';
  }
  if (isFirst) {
    const crown = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    crown.setAttribute('class', 'gv-crown');
    crown.setAttribute('viewBox', '0 0 24 16');
    crown.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', 'M2 14 L3 4 L8 9 L12 2 L16 9 L21 4 L22 14 Z');
    crown.appendChild(path);
    avatar.appendChild(crown);
  }

  const text = document.createElement('div');
  text.className = 'gv-member-text';
  const line1 = document.createElement('div');
  line1.className = 'gv-member-name';
  const name = document.createElement('b');
  name.textContent = m.nickname;
  line1.appendChild(name);
  if (isMe) line1.appendChild(tag('나'));
  if (isFirst) {
    const fairy = document.createElement('span');
    fairy.className = 'gv-fairy';
    fairy.textContent = '· 오늘의 막차 요정~';
    line1.appendChild(fairy);
  }
  const line2 = document.createElement('div');
  line2.className = 'gv-member-time';
  const time = document.createElement('b');
  const where = document.createElement('span');
  if (m.left) { time.textContent = '먼저 갔어요'; }
  else if (m.wakeUpTime) { time.textContent = m.wakeUpTime; where.textContent = m.arrival + '까지'; }
  else { time.textContent = '계산 못 함'; where.textContent = m.arrival + '까지'; }
  line2.append(time, where);
  text.append(line1, line2);

  const chevron = document.createElement('span');
  chevron.className = 'gv-chevron';
  chevron.setAttribute('aria-hidden', 'true');
  chevron.textContent = '▽';

  summary.append(avatar, text, chevron);
  const stamp = arrivalStamp(m.arrivalCheck);
  if (stamp) summary.appendChild(stamp);
  item.append(summary, memberPlan(m, isMe));
  li.appendChild(item);
  return li;
}

function tag(text) {
  const t = document.createElement('span');
  t.className = 'member-tag';
  t.textContent = text;
  return t;
}

// 펼치면 보이는 일정: 일어나기 → 역으로 걷기 → 열차(환승) → 도착. 지난 단계는 줄 긋기
function memberPlan(m, isMe) {
  const box = document.createElement('div');
  box.className = 'gv-plan';
  if (isMe) box.appendChild(arrivalButtons(m));
  if (!m.wakeUpTime || !m.selectedRoute) {
    const p = document.createElement('p');
    p.className = 'gv-plan-empty';
    p.textContent = m.errorMessage || '아직 일정이 없어요';
    box.insertBefore(p, box.firstChild);
    return box;
  }
  const segs = m.selectedRoute.segments;
  const steps = [
    { time: m.wakeUpTime, text: '자리에서 일어나기', sub: '준비 ' + m.prepMinutes + '분' },
    { time: addMinutes(m.wakeUpTime, m.prepMinutes), text: m.departure + '역으로 걸어가기', sub: '걸어서 ' + m.walkMinutes + '분' },
  ];
  segs.forEach((s, i) => steps.push({
    time: s.depart,
    text: i === 0 ? s.line + ' 타기' : s.from + '에서 ' + s.line + '(으)로 갈아타기',
    sub: s.from + ' → ' + s.to,
  }));
  steps.push({ time: segs[segs.length - 1].arrive, text: m.arrival + ' 도착', sub: '' });

  const ol = document.createElement('ol');
  ol.className = 'gv-steps';
  const now = Date.now();
  steps.forEach(st => {
    const li = document.createElement('li');
    if (toDate(st.time, now).getTime() <= now) li.className = 'done';   // 이미 지난 단계
    const body = document.createElement('div');
    const b = document.createElement('b');
    b.textContent = st.text;
    body.appendChild(b);
    if (st.sub) {
      const small = document.createElement('small');
      small.textContent = st.sub;
      body.appendChild(small);
    }
    const t = document.createElement('span');
    t.className = 'gv-step-time';
    t.textContent = st.time;
    li.append(body, t);
    ol.appendChild(li);
  });
  box.insertBefore(ol, box.firstChild);   // 일정이 위, 내 도착 확인 버튼이 아래
  return box;
}

// ----- 집 도착 확인 도장 -----
const STAMPS = { arrived: '도착 완료', failed: '도착 실패' };

// 카드 위에 대각선으로 찍히는 도장 (없으면 null)
function arrivalStamp(check) {
  if (!STAMPS[check]) return null;
  const el = document.createElement('span');
  el.className = 'stamp ' + check;
  el.textContent = STAMPS[check];
  return el;
}

// 내 줄을 펼치면 보이는 버튼: [도착 완료] [도착 실패] (누른 걸 다시 누르면 지움)
// 나중에 '도착했나요? 예/아니오' 알림도 같은 setArrivalCheck()를 부르면 됨
function arrivalButtons(m) {
  const row = document.createElement('div');
  row.className = 'arrival-row';
  const label = document.createElement('span');
  label.textContent = '집에 도착했나요?';
  row.appendChild(label);
  [['arrived', '도착 완료'], ['failed', '도착 실패']].forEach(([value, text]) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'arrival-btn ' + value + (m.arrivalCheck === value ? ' on' : '');
    b.textContent = text;
    b.setAttribute('aria-pressed', String(m.arrivalCheck === value));
    b.addEventListener('click', () => setArrivalCheck(m.arrivalCheck === value ? 'none' : value));
    row.appendChild(b);
  });
  return row;
}

async function setArrivalCheck(value) {
  const saved = mainRooms.find(r => r.code === mainCode);
  if (!saved || !saved.memberId || !saved.token) return;
  try {
    await api('/api/rooms/' + encodeURIComponent(mainCode) + '/members/' + encodeURIComponent(saved.memberId),
              { method: 'PATCH', body: { arrivalCheck: value }, token: saved.token });
    loadMainRoom();
  } catch (e) {
    $('gv-note').textContent = '도착 확인을 저장하지 못했어요. 다시 눌러 주세요';
  }
}

// "23:30" + 5분 → "23:35" (24시 넘으면 00:xx)
function addMinutes(hhmm, add) {
  const [h, m] = hhmm.split(':').map(Number);
  const total = (h * 60 + m + add) % (24 * 60);
  return String(Math.floor(total / 60)).padStart(2, '0') + ':' + String(total % 60).padStart(2, '0');
}

// 기차 위치·지난 단계는 서버를 안 불러도 1분마다 다시 그림
setInterval(() => { if (mainRoom) drawMainRoom(); }, 60000);
