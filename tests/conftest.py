import pytest

from backend import config


@pytest.fixture(autouse=True)
def temp_cache(tmp_path, monkeypatch):
    """Give every test its own empty cache database."""
    monkeypatch.setattr(config, "CACHE_PATH", str(tmp_path / "cache.sqlite3"))


@pytest.fixture(autouse=True)
def allow_test_host(monkeypatch):
    """TestClient sends Host: testserver."""
    monkeypatch.setattr(config, "ALLOWED_HOSTS", [*config.ALLOWED_HOSTS, "testserver"])
