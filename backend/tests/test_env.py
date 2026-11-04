# data.env: backend/.env 읽기 (실제 .env 대신 임시 파일로 확인)
from data import env


def test_get_key_reads_env_file(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("TEST_ONLY_KEY=abc123\nTEST_EMPTY_KEY=\n", encoding="utf-8")
    monkeypatch.setattr(env, "ENV_PATH", f)
    monkeypatch.delenv("TEST_ONLY_KEY", raising=False)
    monkeypatch.delenv("TEST_EMPTY_KEY", raising=False)

    assert env.get_key("TEST_ONLY_KEY") == "abc123"
    assert env.get_key("TEST_EMPTY_KEY") is None  # 빈 값은 없는 것으로 본다
    monkeypatch.delenv("TEST_ONLY_KEY")


def test_environment_variable_wins_over_env_file(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("TEST_ONLY_KEY=from_file\n", encoding="utf-8")
    monkeypatch.setattr(env, "ENV_PATH", f)
    monkeypatch.setenv("TEST_ONLY_KEY", "from_env")

    assert env.get_key("TEST_ONLY_KEY") == "from_env"
