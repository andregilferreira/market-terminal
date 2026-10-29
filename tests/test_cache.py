from backend import cache


def test_set_and_get():
    cache.set("k", {"a": [1, 2]}, 60)
    assert cache.get("k") == {"a": [1, 2]}


def test_missing_key():
    assert cache.get("nope") is None


def test_expired(monkeypatch):
    cache.set("k", 1, 60)
    real_time = cache.time.time
    monkeypatch.setattr(cache.time, "time", lambda: real_time() + 61)
    assert cache.get("k") is None


def test_forever(monkeypatch):
    cache.set("k", 1, cache.TTL_FOREVER)
    real_time = cache.time.time
    monkeypatch.setattr(cache.time, "time", lambda: real_time() + 10**9)
    assert cache.get("k") == 1


def test_remember_calls_fetch_once():
    calls = []

    def fetch():
        calls.append(1)
        return "value"

    assert cache.remember("k", 60, fetch) == "value"
    assert cache.remember("k", 60, fetch) == "value"
    assert len(calls) == 1


def test_expired_rows_are_purged(monkeypatch):
    monkeypatch.setattr(cache, "_last_purge", 0.0)
    cache.set("old", 1, 60)
    cache.set("kept", 2, cache.TTL_FOREVER)
    real_time = cache.time.time
    monkeypatch.setattr(cache.time, "time", lambda: real_time() + cache.PURGE_INTERVAL + 61)
    cache.set("new", 3, 60)
    with cache._connect() as conn:
        keys = {k for (k,) in conn.execute("SELECT key FROM cache")}
    assert keys == {"kept", "new"}
