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
