from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def test_health():
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_serves_frontend():
    res = client.get("/")
    assert res.status_code == 200
    assert "Bloomberg Alike" in res.text


def test_unknown_host_is_refused():
    # A web page using DNS rebinding reaches the server under its own domain name.
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200
    assert client.get("/", headers={"Host": "127.0.0.1:8000"}).status_code == 200


def test_cross_site_api_requests_are_refused():
    assert client.get("/api/health", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/health", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    assert client.get("/api/health", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    assert client.get("/api/health", headers={"Sec-Fetch-Site": "none"}).status_code == 200
    # A link from another site may still open the app itself.
    assert client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


def test_limits_below_one_are_refused():
    for path in ("/api/news?limit=0", "/api/news/AAPL?limit=-1", "/api/filings/AAPL?limit=-3",
                 "/api/insiders/AAPL?limit=0"):
        assert client.get(path).status_code == 422, path
