// 결과 화면 동작
const params = new URLSearchParams(location.search);
const from = (params.get('from') || '').trim();
const to = (params.get('to') || '').trim();
const routeText = document.getElementById('route');

// 글자 조각 하나를 만들어 붙이는 도우미 (textContent라서 입력값이 그대로 글자로만 나옴)
function addPart(text, className) {
  const span = document.createElement('span');
  span.textContent = text;
  if (className) span.className = className;
  routeText.appendChild(span);
}

if (from && to) {
  addPart(from);
  addPart(' → ', 'arrow');
  addPart(to);
} else {
  addPart('입력된 역이 없어요.', 'empty');
}

// 뒤로가기: 입력 화면으로 돌아가면서 입력했던 값 유지
const query = new URLSearchParams({ from: from, to: to });
document.getElementById('back').href = 'input.html?' + query.toString();
