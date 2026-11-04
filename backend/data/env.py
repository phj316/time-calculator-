# API 키 읽기 — backend/.env 의 값을 환경변수로 올린다
#
# 키 이름은 backend/.env.example 참고. 이미 환경변수에 있는 값은 덮어쓰지 않는다
# (배포 환경이나 테스트에서 직접 넣은 값이 우선).

import os
from pathlib import Path

from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def load_env() -> None:
    """backend/.env 를 읽는다. 파일이 없으면 아무 일도 하지 않는다."""
    load_dotenv(ENV_PATH, override=False)


def get_key(name: str) -> str | None:
    """환경변수에서 키를 찾고, 없으면 backend/.env 를 읽은 뒤 다시 찾는다. 빈 값은 None."""
    if not os.environ.get(name):
        load_env()
    return os.environ.get(name) or None
