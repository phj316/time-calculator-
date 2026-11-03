// 입력 화면 동작
const form = document.getElementById('route-form');
const fromInput = document.getElementById('from');
const toInput = document.getElementById('to');
const calcBtn = document.getElementById('calc-btn');

// 결과 화면에서 뒤로 왔을 때, 전에 쓴 값을 다시 채워 넣기
const params = new URLSearchParams(location.search);
fromInput.value = params.get('from') || '';
toInput.value = params.get('to') || '';

// 두 칸 모두 글자가 있을 때만 버튼 켜기 (공백만 있으면 빈 칸으로 봄)
function updateButton() {
  const filled = fromInput.value.trim() !== '' && toInput.value.trim() !== '';
  calcBtn.disabled = !filled;
}

fromInput.addEventListener('input', updateButton);
toInput.addEventListener('input', updateButton);
updateButton();

// 계산하기 → 결과 화면으로 값 넘기기
form.addEventListener('submit', function (event) {
  event.preventDefault();
  if (calcBtn.disabled) return;
  const query = new URLSearchParams({
    from: fromInput.value.trim(),
    to: toInput.value.trim(),
  });
  location.href = 'result.html?' + query.toString();
});
