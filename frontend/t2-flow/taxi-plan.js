// 홈 맨 아래 택시 카드 두 개 (index.html). 둘 다 접혀 있고 ▽를 누르면 펼쳐진다
//   🚕 택시비: 내가 막차를 놓쳤을 때만. 접힌 상태에서 추천 방법을 보여 주고, 펼치면 방법 목록
//       A안 바로 택시 / B안 남은 열차 + 택시 (결과 화면과 같은 서버 기능 POST /api/plan-b,
//       카드 한 칸 그리기는 결과 화면과 같은 plan-b-view.js의 PlanBView.planItem)
//       C안 택시 같이 타기 (아래 카드에 내가 들어 있을 때)
//       추천 = 내가 낼 택시비가 가장 적은 방법 (열차로 끝까지 가면 0원)
//   🚕 택시 같이 타기: 내릴 곳이 역 1~2개 차이인 사람끼리 (GET /api/rooms/{code}/taxi-share)
//       이것도 내가 막차를 놓쳤을 때만 (막차가 남아 있는데 택시를 권하지 않게, 카카오 호출도 그때만)
// 홈은 20초마다 새로 그리므로, 같은 조건이면 TAXI_REFRESH_MS 동안 받아 둔 결과를 다시 쓴다

const TAXI_REFRESH_MS = 120000;
const taxiCache = { key: null, at: 0, data: null, loading: null };
const shareCache = { key: null, at: 0, data: null, loading: null };
let taxiMine = null;   // 지금 홈에 그린 내 멤버 정보
let taxiMissed = false;   // 내가 막차를 놓쳤는지 (두 카드 모두 이때만 보인다)

const taxiWon = PlanBView.won;
const plainWon = n => Number(n).toLocaleString('ko-KR') + '원';
const taxiSurcharge = PlanBView.surchargeText;
let taxiPlace = '술자리';   // A안 택시 출발 이름 (그룹 술자리 장소)

// ---------------------------------------------------------------- 접고 펼치기
function foldCard(toggleId, bodyId) {
  $(toggleId).addEventListener('click', () => {
    const open = $(toggleId).getAttribute('aria-expanded') !== 'true';
    $(toggleId).setAttribute('aria-expanded', String(open));
    $(bodyId).hidden = !open;
  });
}
foldCard('taxi-toggle', 'taxi-body');
foldCard('share-toggle', 'share-body');

// ---------------------------------------------------------------- 서버에서 받아 오기
// 홈을 그릴 때마다 부른다. room: 서버 그룹 정보, mine: 내 멤버 결과, demoNow: 시연 시각(없으면 null)
function renderTaxiPlan(room, mine, demoNow) {
  taxiMine = mine;
  taxiPlace = room.placeLabel || '술자리';
  const missed = !!mine && mine.status === 'MISSED' && !mine.departed && !mine.left;
  taxiMissed = missed;
  $('taxi-card').hidden = !missed;
  if (missed) {
    const key = [room.code, mine.departure, mine.arrival, room.dayType, demoNow || ''].join('|');
    fetchCached(taxiCache, key, () => api('/api/plan-b', { method: 'POST', timeoutMs: 30000, body: {
      departure: mine.departure, arrival: mine.arrival, dayType: room.dayType,
      walkMinutes: mine.walkMinutes, transferBufferMinutes: 2,
      lat: room.lat, lng: room.lng,                 // A안 택시는 술자리 장소에서 출발
      ...(demoNow ? { now: demoNow } : {}),
    } }));
  }
  // 같이 타기는 그룹 전원 대상 (먼저 감·출발·도착을 누른 사람이 바뀌면 다시 계산). 내가 놓쳤을 때만 받는다
  if (missed) {
    const people = room.members.map(m => m.id + (m.left || m.departed || m.arrived ? '-' : '+')).join(',');
    fetchCached(shareCache, [room.code, demoNow || '', people].join('|'), () =>
      api('/api/rooms/' + encodeURIComponent(room.code) + '/taxi-share' + (demoNow ? '?now=' + demoNow : ''), { timeoutMs: 40000 }));
  }
  drawTaxi();
}

function fetchCached(cache, key, load) {
  if (cache.key === key && cache.data && Date.now() - cache.at < TAXI_REFRESH_MS) return;
  if (cache.key !== key) cache.data = null;
  if (cache.loading === key) return;
  cache.key = key;
  cache.loading = key;
  load().then(data => {
    if (cache.key !== key) return;                // 그 사이 다른 그룹으로 넘어갔으면 버림
    Object.assign(cache, { at: Date.now(), data, error: null });
    drawTaxi();
  }).catch(err => {
    if (cache.key === key && !cache.data) { cache.error = err; drawTaxi(); }
  }).finally(() => { if (cache.loading === key) cache.loading = null; });
}

// ---------------------------------------------------------------- 그리기
function drawTaxi() {
  drawShare();
  if ($('taxi-card').hidden) return;
  const pb = taxiCache.data;
  const list = $('taxi-plans');
  list.textContent = '';
  if (!pb) {
    $('taxi-sum').textContent = taxiCache.error ? errorMessage(taxiCache.error, '계산하지 못했어') : '계산 중…';
    return;
  }
  const options = taxiOptions(pb, myShareRide());
  const best = options.reduce((m, o) => (o.cost != null && (!m || o.cost < m.cost) ? o : m), null);
  if (best) best.best = options.length > 1;
  $('taxi-sum').textContent = best ? (options.length > 1 ? '추천 · ' : '') + best.tag + ' ' + best.fare : '';
  options.forEach(o => list.appendChild(PlanBView.planItem(o)));
}

// 방법 목록: [{tag, title, fare, cost(비교용 원), steps, extra}]
function taxiOptions(pb, ride) {
  const options = [];
  const a = pb.optionA, b = pb.optionB;
  if (a && a.taxi) {
    options.push({ tag: 'A안', title: '지금 바로 택시', fare: taxiWon(a.taxi.fare), cost: a.taxi.fare,
                   steps: [[a.taxi.departTime, PlanBView.taxiLine(a.taxi, taxiPlace), taxiSurcharge(a.taxi)]] });
  }
  if (b) {
    const steps = b.rides.map(r => [r.depart,
      r.from + ' ' + r.line + (r.destination ? ' ' + r.destination + '행' : '') + ' 탑승',
      r.to + ' ' + r.arrive + ' 도착 · ' + r.rideMinutes + '분']);
    let fare = '열차로 도착!', cost = 0;
    if (!b.reachesArrival) {
      if (!b.taxi) cost = null;
      else {
        steps.push([b.taxi.departTime, b.dropStation + '에서 내려 택시', PlanBView.taxiLine(b.taxi) + ' · ' + taxiSurcharge(b.taxi)]);
        fare = '택시 ' + taxiWon(b.taxi.fare);
        cost = b.taxi.fare;
      }
    }
    if (cost != null) {
      options.push({ tag: 'B안', title: b.reachesArrival ? '남은 열차로 끝까지' : b.dropStation + '까지 열차 + 택시',
                     fare, cost, steps });
    }
  }
  if (ride) {
    const me = ride.riders.find(r => r.id === taxiMine.id);
    const others = ride.riders.filter(r => r.id !== taxiMine.id).map(r => r.nickname);
    options.push({ tag: 'C안', title: others.join('·') + '와 같이 택시', fare: taxiWon(me.share), cost: me.share,
                   steps: [[pb.now, ride.stops.join(' → '), '함께 ' + taxiWon(ride.total) + ' · 탄 구간만큼 나누기']],
                   // 같은 화면의 A안(바로 택시)과 비교 (A안이 없으면 서버가 계산한 혼자 탈 때 요금)
                   extra: '혼자 타는 것보다 ' + taxiWon(Math.max(0, (a && a.taxi ? a.taxi.fare : me.solo) - me.share)) + ' 아낄 수 있어' });
  }
  return options;
}

function myShareRide() {
  const data = shareCache.data;
  if (!data || !taxiMine) return null;
  return data.groups.find(g => g.riders.some(r => r.id === taxiMine.id)) || null;
}

// 🚕 택시 같이 타기 카드: 묶음이 있을 때만
function drawShare() {
  const data = shareCache.data;
  const groups = (data && data.groups) || [];
  $('share-card').hidden = !taxiMissed || !groups.length;
  const mineIn = groups.flatMap(g => g.riders).find(r => taxiMine && r.id === taxiMine.id);
  $('share-sum').textContent = mineIn ? '나 ' + taxiWon(mineIn.share) : '';
  const list = $('share-groups');
  list.textContent = '';
  groups.forEach(g => {
    const li = document.createElement('li');
    li.className = 'share-group';
    const head = document.createElement('div');
    head.className = 'share-head';
    const route = document.createElement('b');
    route.textContent = g.stops.join(' → ');
    const total = document.createElement('span');
    total.className = 'share-total';
    total.textContent = taxiWon(g.total);
    head.append(route, total);
    const sub = document.createElement('small');
    sub.className = 'share-sub';
    sub.textContent = g.distanceKm + 'km · ' + taxiSurcharge(g);
    li.append(head, sub);

    const riders = document.createElement('ol');
    riders.className = 'share-riders';
    g.riders.forEach(r => {
      const row = document.createElement('li');
      row.className = 'share-rider' + (taxiMine && r.id === taxiMine.id ? ' me' : '');
      const pic = avatarNode(r.avatar, r.nickname, 'tiny');
      const who = document.createElement('div');
      who.className = 'share-who';
      const nm = document.createElement('b');
      nm.textContent = r.nickname;
      const st = document.createElement('small');
      st.textContent = r.arrival;
      who.append(nm, st);
      const pay = document.createElement('div');
      pay.className = 'share-pay';
      const share = document.createElement('b');
      share.textContent = plainWon(r.share);
      const solo = document.createElement('small');
      const was = document.createElement('s');
      was.textContent = plainWon(r.solo);
      const save = document.createElement('em');
      save.textContent = '−' + Number(r.saving).toLocaleString('ko-KR');
      solo.append(was, ' ', save);
      pay.append(share, solo);
      row.append(pic, who, pay);
      riders.appendChild(row);
    });
    li.appendChild(riders);
    list.appendChild(li);
  });
}
