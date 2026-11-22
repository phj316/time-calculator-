import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 테스트는 늘 진짜 계산으로 (backend/.env에 FAKE_MODE=1이 있어도 가짜 모드 끄기)
import os
os.environ["FAKE_MODE"] = "0"
