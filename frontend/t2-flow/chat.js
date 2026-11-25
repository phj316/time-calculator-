// 그룹 채팅 (index.html): 홈 왼쪽 위 💬 버튼, 또는 '종료된 그룹'을 누르면 열린다
//   진행 중인 그룹: 글·사진 보내기 + 3초마다 새 메시지 가져오기
//   종료된 그룹: 보기만 (보내는 칸 숨김). 서버가 끝난 뒤 30일 동안 기록을 남겨 둔다
// 서버: GET·POST /api/rooms/{code}/chat (이 폰에 저장된 멤버 토큰으로)

const CHAT_POLL_MS = 3000;
const CHAT_PHOTO_SIDE = 960;   // 사진은 긴 변을 960px로 줄여 보낸다 (서버 제한 약 450KB)

const chat = {
  code: null, me: null, lastId: 0, timer: null, ended: false, busy: false,
};

// 사진을 비율 그대로 긴 변 maxSide px JPEG로 (프로필용 photoToDataUrl은 정사각형으로 자르므로 따로)
function chatPhotoDataUrl(file, maxSide = CHAT_PHOTO_SIDE) {
  return new Promise((resolve, reject) => {
    if (!file || !/^image\//.test(file.type)) return reject(new Error('사진 파일만 보낼 수 있어'));
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, maxSide / Math.max(img.naturalWidth, img.naturalHeight));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(img.naturalWidth * scale);
      canvas.height = Math.round(img.naturalHeight * scale);
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL('image/jpeg', 0.8));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('이 사진은 못 읽었어. 다른 사진으로 해 줘')); };
    img.src = url;
  });
}

function openChat(code, { ended = false } = {}) {
  const me = loadMembership(code);
  if (!me) return;
  const info = storedRooms().find(r => r.code === code.toUpperCase()) || {};
  chat.code = code.toUpperCase();
  chat.me = me;
  chat.lastId = 0;
  chat.ended = ended;
  $('chat-title').textContent = info.groupName || info.placeLabel || '그룹';
  $('chat-list').textContent = '';
  $('chat-error').textContent = '';
  $('chat-form').hidden = ended;
  $('chat').hidden = false;
  document.body.classList.add('chat-open');
  history.pushState({ chat: chat.code }, '', location.href);   // 폰 뒤로 가기로 닫히게
  pollChat(true);
  clearInterval(chat.timer);
  chat.timer = setInterval(() => { if (!document.hidden) pollChat(); }, CHAT_POLL_MS);
  if (!ended) $('chat-input').focus({ preventScroll: true });
}

function closeChat({ fromHistory = false } = {}) {
  if ($('chat').hidden) return;
  clearInterval(chat.timer);
  chat.timer = null;
  chat.code = null;
  $('chat').hidden = true;
  document.body.classList.remove('chat-open');
  if (!fromHistory && history.state && history.state.chat) history.back();
}
$('chat-back').addEventListener('click', () => closeChat());
addEventListener('popstate', () => closeChat({ fromHistory: true }));

async function pollChat(first = false) {
  const code = chat.code;
  if (!code || chat.busy) return;
  chat.busy = true;
  try {
    const res = await api('/api/rooms/' + encodeURIComponent(code) + '/chat?' +
                          new URLSearchParams({ memberId: chat.me.memberId, after: chat.lastId }),
                          { token: chat.me.token, timeoutMs: 15000 });
    if (code !== chat.code) return;   // 그 사이 다른 채팅을 열었으면 버림
    $('chat-error').textContent = '';
    addMessages(res.messages, first);
    if (res.ended && !chat.ended) { chat.ended = true; $('chat-form').hidden = true; }
  } catch (err) {
    if (code !== chat.code) return;
    if (err.status === 404 || err.status === 403) { clearInterval(chat.timer); chat.timer = null; }
    $('chat-error').textContent = err.status === 404 ? '그룹이 없어졌어'
      : errorMessage(err, '채팅을 못 불러왔어');
  } finally {
    chat.busy = false;
  }
}

const chatTime = iso => { const d = new Date(iso); return isNaN(d) ? '' : String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
const chatDay = iso => { const d = new Date(iso); return isNaN(d) ? '' : (d.getMonth() + 1) + '월 ' + d.getDate() + '일'; };

function addMessages(messages, scrollToEnd) {
  if (!messages.length) return;
  const list = $('chat-list');
  const box = $('chat-scroll');
  const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  messages.forEach(m => {
    if (m.id <= chat.lastId) return;   // 보내자마자 넣은 메시지가 다시 오면 건너뜀
    chat.lastId = m.id;
    const prev = list.lastElementChild;
    const day = chatDay(m.createdAt);
    if (!prev || prev.dataset.day !== day) {   // 날짜가 바뀌면 날짜 줄
      const sep = document.createElement('li');
      sep.className = 'chat-day';
      sep.dataset.day = day;
      sep.textContent = day;
      list.appendChild(sep);
    }
    const mine = m.memberId === chat.me.memberId;
    const sameAsPrev = prev && prev.dataset.member === m.memberId && prev.dataset.day === day;
    const li = document.createElement('li');
    li.className = 'chat-msg' + (mine ? ' mine' : '') + (sameAsPrev ? ' cont' : '');
    li.dataset.member = m.memberId;
    li.dataset.day = day;
    if (!mine) {
      const pic = avatarNode(m.avatar, m.nickname, 'chat-pic');
      li.appendChild(pic);
    }
    const body = document.createElement('div');
    body.className = 'chat-body';
    if (!mine && !sameAsPrev) {
      const name = document.createElement('b');
      name.className = 'chat-name';
      name.textContent = m.nickname;
      body.appendChild(name);
    }
    const row = document.createElement('div');
    row.className = 'chat-row';
    const bubble = document.createElement('div');
    bubble.className = 'chat-bubble' + (m.photo && !m.text ? ' photo-only' : '');
    if (m.photo) {
      const img = document.createElement('img');
      img.className = 'chat-photo';
      img.src = m.photo;   // 서버가 형식을 확인한 data URL만 온다
      img.alt = m.nickname + '이(가) 보낸 사진';
      img.loading = 'lazy';
      img.addEventListener('click', () => showPhoto(m.photo, img.alt));
      img.addEventListener('load', () => { if (nearBottom || scrollToEnd) box.scrollTop = box.scrollHeight; });
      bubble.appendChild(img);
    }
    if (m.text) {
      const p = document.createElement('p');
      p.textContent = m.text;
      bubble.appendChild(p);
    }
    const time = document.createElement('small');
    time.className = 'chat-time';
    time.textContent = chatTime(m.createdAt);
    row.append(bubble, time);
    body.appendChild(row);
    li.appendChild(body);
    list.appendChild(li);
  });
  if (scrollToEnd || nearBottom) box.scrollTop = box.scrollHeight;
}

// 사진 크게 보기
function showPhoto(src, alt) {
  const dialog = document.createElement('dialog');
  dialog.className = 'app-dialog chat-viewer';
  const img = document.createElement('img');
  img.src = src;
  img.alt = alt;
  dialog.appendChild(img);
  dialog.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => dialog.remove());
  document.body.appendChild(dialog);
  dialog.showModal();
}

// ---------------------------------------------------------------- 보내기
const chatInput = $('chat-input');
const syncSend = () => { $('chat-send').disabled = !chatInput.value.trim(); };
chatInput.addEventListener('input', syncSend);

async function sendChat(body) {
  const code = chat.code;
  const res = await api('/api/rooms/' + encodeURIComponent(code) + '/chat',
                        { method: 'POST', body: { memberId: chat.me.memberId, ...body }, token: chat.me.token, timeoutMs: 30000 });
  if (code === chat.code) addMessages([res], true);
}
function chatSendError(err) {
  if (err.status === 409) { chat.ended = true; $('chat-form').hidden = true; }
  $('chat-error').textContent = errorMessage(err, '못 보냈어. 다시 해 줘');
}

$('chat-form').addEventListener('submit', async e => {
  e.preventDefault();
  const text = chatInput.value.trim();
  if (!text || !chat.code) return;
  $('chat-send').disabled = true;
  chatInput.value = '';
  try {
    await sendChat({ text });
  } catch (err) {
    chatInput.value = text;   // 못 보냈으면 쓴 글 되돌려 놓기
    chatSendError(err);
  }
  syncSend();
  chatInput.focus({ preventScroll: true });
});

$('chat-photo-btn').addEventListener('click', () => $('chat-photo').click());
$('chat-photo').addEventListener('change', async e => {
  const file = e.target.files && e.target.files[0];
  e.target.value = '';   // 같은 사진을 다시 골라도 change가 오게
  if (!file || !chat.code) return;
  $('chat-photo-btn').disabled = true;
  try {
    await sendChat({ photo: await chatPhotoDataUrl(file) });
  } catch (err) {
    if (err.status) chatSendError(err); else $('chat-error').textContent = err.message;
  } finally {
    $('chat-photo-btn').disabled = false;
  }
});
