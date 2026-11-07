from fastapi.testclient import TestClient

from app.main import create_app
from app.security import create_user


def test_unauthenticated_apis_are_rejected(app):
    client = TestClient(app, base_url="http://127.0.0.1")
    headers = {"origin": "http://127.0.0.1"}
    for path in ("/api/projects", "/api/health", "/api/lexicon", "/api/system/diagnostics"):
        response = client.get(path, headers=headers)
        assert response.status_code == 401
        assert response.json()["detail"]["code"] == "unauthorized"


def test_login_and_csrf(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    bare = TestClient(client.app, base_url="http://127.0.0.1")
    bare.cookies.update(client.cookies)
    denied = bare.post("/api/projects", json={"name": "无令牌"}, headers={"origin": "http://127.0.0.1"})
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "csrf"


def test_origin_and_host_rejected(client):
    response = client.post("/api/projects", json={"name": "坏来源"}, headers={"origin": "https://evil.example", "x-csrf-token": client.headers["x-csrf-token"]})
    assert response.status_code == 403
    response = client.get("/api/projects", headers={"host": "evil.example", "origin": "http://127.0.0.1"})
    assert response.status_code == 400


def test_login_rate_limit(app, password):
    with app.state.runtime.factory() as db:
        create_user(db, "editor", password)
        db.commit()
    client = TestClient(app, base_url="http://127.0.0.1")
    headers = {"origin": "http://127.0.0.1"}
    for _ in range(5):
        response = client.post("/api/auth/login", json={"username": "editor", "password": "not-the-password"}, headers=headers)
        assert response.status_code == 401
    blocked = client.post("/api/auth/login", json={"username": "editor", "password": password}, headers=headers)
    assert blocked.status_code == 429


def test_logout(client):
    response = client.post("/api/auth/logout")
    assert response.status_code == 200
    again = client.get("/api/projects")
    assert again.status_code == 401


def test_loopback_guard():
    from app.config import assert_loopback_host
    import pytest

    with pytest.raises(SystemExit):
        assert_loopback_host("0.0.0.0")
    assert_loopback_host("127.0.0.1")
