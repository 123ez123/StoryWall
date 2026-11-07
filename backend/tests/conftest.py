from __future__ import annotations

import io
import secrets
import wave

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import create_user


@pytest.fixture()
def settings(tmp_path):
    return Settings(
        env="test",
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        enable_worker=False,
        transcriber="auto",
        host="127.0.0.1",
    )


@pytest.fixture()
def app(settings):
    return create_app(settings)


@pytest.fixture()
def password():
    return secrets.token_urlsafe(18)


@pytest.fixture()
def client(app, password):
    with app.state.runtime.factory() as db:
        create_user(db, "editor", password)
        db.commit()
    test_client = TestClient(app, base_url="http://127.0.0.1")
    response = test_client.post("/api/auth/login", json={"username": "editor", "password": password}, headers={"origin": "http://127.0.0.1"})
    assert response.status_code == 200, response.text
    csrf = response.json()["csrf_token"]
    test_client.headers.update({"origin": "http://127.0.0.1", "x-csrf-token": csrf})
    test_client.password = password
    return test_client


def make_wav(seconds: float = 0.4, rate: int = 16000, freq: float = 440.0) -> bytes:
    import math

    frames = int(seconds * rate)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        chunk = bytearray()
        for i in range(frames):
            value = int(8000 * math.sin(2 * math.pi * freq * (i / rate)))
            chunk += int(value).to_bytes(2, "little", signed=True)
        handle.writeframes(bytes(chunk))
    return buffer.getvalue()


def upload(client: TestClient, card_id: str, version_id: str, mode: str = "append", revision: int = 1, payload: bytes | None = None, clip_id: str | None = None):
    import hashlib

    data = payload if payload is not None else make_wav()
    sha = hashlib.sha256(data).hexdigest()
    clip = clip_id or secrets.token_hex(16)
    response = client.post(
        "/api/clips/upload",
        data={"clip_id": clip, "card_id": card_id, "version_id": version_id, "mode": mode, "base_revision": str(revision), "sha256": sha, "mime": "audio/wav"},
        files={"file": ("take.wav", data, "audio/wav")},
    )
    return response
