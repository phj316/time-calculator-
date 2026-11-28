// 플랜 B 카드 그리기 (막차를 놓쳤을 때 A안 바로 택시 / B안 갈 수 있는 데까지 열차 + 택시)
// 결과 화면(result.html)과 홈 대시보드(index.html)가 같이 쓴다.
// 두 화면 모두 아래 id를 가진 카드를 둔다:
//   #plan-b-card (section.card.plan-b-card) > #plan-b-status, ul#plans, #plan-b-foot
// 계산은 서버(/api/plan-b)가 하고, 여기서는 받은 결과를 그리기만 한다.

const PlanBView = (() => {
  const el = id => document.getElementById(id);
  const won = n => '약 ' + Number(n).toLocaleString('ko-KR') + '원';
  const pct = r => Math.round(r * 100) + '%';

  function surchargeText(t) {
    const parts = [];
    if (t.nightRate) parts.push((t.region === 'SEOUL' ? '서울' : '경기') + ' 심야 할증 ' + pct(t.nightRate));
    if (t.outsideRate) parts.push('시계외 할증 ' + pct(t.outsideRate));
    return parts.length ? parts.join(' + ') : '할증 없음';
  }
  function taxiLine(t, fromLabel) {
    return (fromLabel || t.from) + ' → ' + t.to + ' · ' + t.distanceKm + 'km' +
      (t.durationMinutes != null ? ' · 약 ' + t.durationMinutes + '분' : '');
  }

  // A안·B안 한 칸: 머리(이름·요금) + 단계 목록 [[시각, 내용, 보조], ...]
  function planItem({ tag, title, fare, best, steps, extra }) {
    const li = document.createElement('li');
    li.className = 'plan' + (best ? ' best' : '');
    const head = document.createElement('div');
    head.className = 'plan-head';
    const name = document.createElement('div');
    name.className = 'plan-name';
    const tagEl = document.createElement('span');
    tagEl.className = 'plan-tag';
    tagEl.textContent = tag;
    const titleEl = document.createElement('b');
    titleEl.textContent = title;
    name.append(tagEl, titleEl);
    if (best) {
      const rec = document.createElement('span');
      rec.className = 'rec';
      rec.textContent = '추천';
      name.appendChild(rec);
    }
    const fareEl = document.createElement('span');
    fareEl.className = 'plan-fare';
    fareEl.textContent = fare;
    head.append(name, fareEl);
    li.appendChild(head);
    const ol = document.createElement('ol');
    ol.className = 'plan-steps';
    steps.forEach(([t, text, sub]) => {
      const step = document.createElement('li');
      const time = document.createElement('span');
      time.className = 't';
      time.textContent = t || '';
      const box = document.createElement('div');
      const b = document.createElement('b');
      b.textContent = text;
      box.appendChild(b);
      if (sub) {
        const small = document.createElement('small');
        small.textContent = sub;
        box.appendChild(small);
      }
      step.append(time, box);
      ol.appendChild(step);
    });
    li.appendChild(ol);
    if (extra) {
      const p = document.createElement('p');
      p.className = 'plan-extra';
      p.textContent = extra;
      li.appendChild(p);
    }
    return li;
  }

  // 계산 중 · 실패 문구 (A안·B안 목록 대신 한 줄)
  function status(text) {
    el('plan-b-card').hidden = false;
    el('plan-b-status').textContent = text;
    el('plan-b-status').hidden = false;
  }

  // 카드 비우고 숨기기
  function clear() {
    el('plan-b-card').hidden = true;
    el('plans').innerHTML = '';
    el('plan-b-foot').hidden = true;
  }

  // pb: /api/plan-b 응답
  // opts.originLabel: A안 택시 출발지 이름을 바꿔 보여 줄 때 (예: 그룹 홈은 '현재 위치' 대신 술자리 이름)
  function render(pb, opts = {}) {
    el('plan-b-card').hidden = false;
    el('plan-b-status').hidden = true;
    const list = el('plans');
    list.innerHTML = '';
    const a = pb.optionA, b = pb.optionB;
    const aFrom = a && a.origin === 'location' ? opts.originLabel : null;

    if (a && a.taxi) {
      list.appendChild(planItem({
        tag: 'A안', title: '지금 바로 택시', fare: won(a.taxi.fare), best: pb.cheaper === 'A' && !!b,
        steps: [[a.taxi.departTime, taxiLine(a.taxi, aFrom), surchargeText(a.taxi)]],
      }));
    }
    if (b) {
      const steps = b.rides.map(r => [r.depart,
        r.from + ' ' + r.line + (r.destination ? ' ' + r.destination + '행' : '') + ' 탑승',
        r.to + ' ' + r.arrive + ' 도착 · ' + r.rideMinutes + '분']);
      let fare = '열차로 도착!';
      let extra = '';
      if (b.reachesArrival) {
        extra = '아직 ' + pb.arrival + '까지 가는 열차가 있어! 서둘러 가 보자.';
      } else if (b.taxi) {
        steps.push([b.taxi.departTime, b.dropStation + '에서 내려 택시', taxiLine(b.taxi) + ' · ' + surchargeText(b.taxi)]);
        fare = '택시 ' + won(b.taxi.fare);
        if (pb.cheaper === 'B' && pb.saving > 0) extra = 'A안보다 ' + won(pb.saving) + ' 아낄 수 있어';
      }
      list.appendChild(planItem({
        tag: 'B안', title: b.reachesArrival ? '남은 열차로 끝까지' : b.dropStation + '까지 열차 + 택시',
        fare, best: pb.cheaper === 'B', steps, extra,
      }));
    } else {
      const li = document.createElement('li');
      li.className = 'plan-none';
      li.textContent = '지금은 ' + pb.arrival + ' 쪽으로 가는 열차가 하나도 없어. 택시를 타자.';
      list.appendChild(li);
    }

    const notes = ['택시비는 카카오 길찾기 거리로 계산한 예상 요금이야. 시간 요금은 빠져 있어서 실제와 조금 다를 수 있어.'];
    const taxis = [a && a.taxi, b && b.taxi].filter(Boolean);
    if (taxis.some(t => t.source === 'estimate')) notes.push('길찾기가 안 된 구간은 직선거리로 어림했어.');
    if (a && a.origin === 'station' && a.taxi) notes.push('위치 권한이 없어서 A안은 ' + a.taxi.from + '역에서 출발로 계산했어.');
    if (aFrom && a.taxi) notes.push('A안은 ' + aFrom + '에서 출발로 계산했어.');
    el('plan-b-foot').textContent = notes.join(' ');
    el('plan-b-foot').hidden = false;
  }

  // planItem·surchargeText·taxiLine·won은 홈 맨 아래 택시비 카드(taxi-plan.js)도 같이 쓴다
  return { render, status, clear, planItem, surchargeText, taxiLine, won };
})();
