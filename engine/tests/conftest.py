import pytest


@pytest.fixture(autouse=True)
def isolate_user_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("ENGINE_CACHE_DIR", str(tmp_path / "literature"))
