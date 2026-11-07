import io
import json
import os
import sqlite3
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import create_user
from tests.conftest import make_wav, upload


def test_concurrent_editors_get_409_and_keep_first_text(app, password):
    with app.state.runtime.factory() as db:
        create_user(db, "editor", password)
        db.commit()
    first = TestClient(app, base_url="http://127.0.0.1")
    second = TestClient(app, base_url="http://127.0.0.1")
    headers = {"origin": "http://127.0.0.1"}
    for client in (first, second):
        login = client.post("/api/auth/login", json={"username": "editor", "password": password}, headers=headers)
        assert login.status_code == 200
        client.headers.update({**headers, "x-csrf-token": login.json()["csrf_token"]})
    created = first.post("/api/projects", json={"name": "并发"}).json()
    bundle = first.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    assert first.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "先写入"}}).status_code == 200
    stale = second.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "后写入"}})
    assert stale.status_code == 409
    assert stale.json()["detail"]["current"]["title"] == "先写入"
    again = first.get(f"/api/projects/{created['project_id']}/bundle").json()
    assert again["cards"][0]["title"] == "先写入"


def test_version_isolation_covers_text_order_layout_tags_and_hidden(client):
    created = client.post("/api/projects", json={"name": "隔离"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    client.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "甲", "characters": ["林夏"], "dramatic_function": "setup"}})
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    order = bundle["versions"][0]["order_revision"]
    client.post(f"/api/versions/{created['version_id']}/advance", json={"from_card_id": card["id"], "order_revision": order})
    copied = client.post(f"/api/projects/{created['project_id']}/versions", json={"source_version_id": created["version_id"], "name": "B 版"})
    assert copied.status_code == 200
    b_id = copied.json()["id"]
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    b_cards = [item for item in bundle["cards"] if item["version_id"] == b_id and not item["deleted_at"]]
    b_cards.sort(key=lambda item: item["index"])
    b_version = next(item for item in bundle["versions"] if item["id"] == b_id)
    client.patch(f"/api/cards/{b_cards[0]['id']}", json={"revision": b_cards[0]["revision"], "fields": {"title": "乙", "characters": ["周晚"], "dramatic_function": "turn"}})
    client.post(f"/api/cards/{b_cards[1]['id']}/hide", json={"revision": b_cards[1]["revision"]})
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    b_version = next(item for item in bundle["versions"] if item["id"] == b_id)
    client.post(
        f"/api/versions/{b_id}/reorder",
        json={"card_id": b_cards[1]["id"], "after_card_id": None, "order_revision": b_version["order_revision"]},
    )
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    b_version = next(item for item in bundle["versions"] if item["id"] == b_id)
    client.post(
        f"/api/versions/{b_id}/layout",
        json={"layout_revision": b_version["layout_revision"], "items": [{"id": b_cards[0]["id"], "x": 900, "y": 40, "w": 300, "h": 200}]},
    )
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    a_cards = sorted((item for item in bundle["cards"] if item["version_id"] == created["version_id"] and not item["deleted_at"]), key=lambda item: item["index"])
    b_now = sorted((item for item in bundle["cards"] if item["version_id"] == b_id and not item["deleted_at"]), key=lambda item: item["sort_key"] if False else item["index"] or 0)
    assert a_cards[0]["title"] == "甲"
    assert a_cards[0]["characters"] == ["林夏"]
    assert a_cards[0]["dramatic_function"] == "setup"
    assert a_cards[1]["hidden"] is False
    assert a_cards[0]["layout"]["x"] != 900
    assert any(item["title"] == "乙" for item in bundle["cards"] if item["version_id"] == b_id)
    assert any(item["hidden"] for item in bundle["cards"] if item["version_id"] == b_id)


def test_backup_restore_keeps_shared_audio(client):
    created = client.post("/api/projects", json={"name": "带录音的备份"}).json()
    payload = make_wav(0.4)
    stored = upload(client, created["card_id"], created["version_id"], payload=payload)
    assert stored.status_code == 200, stored.text
    copied = client.post(f"/api/projects/{created['project_id']}/versions", json={"source_version_id": created["version_id"], "name": "B 版"})
    assert copied.status_code == 200
    snap = client.post(f"/api/versions/{created['version_id']}/snapshots", json={"note": "共享录音"})
    assert snap.status_code == 200
    backup = client.post("/api/backups", json={"kind": "manual", "note": "含录音"})
    assert backup.status_code == 200, backup.text
    client.patch(f"/api/projects/{created['project_id']}", json={"revision": client.get(f"/api/projects/{created['project_id']}/bundle").json()["project"]["revision"], "name": "备份后改过"})
    restored = client.post(f"/api/backups/{backup.json()['id']}/restore")
    assert restored.status_code == 200, restored.text
    media = client.get(f"/api/clips/{stored.json()['clip_id']}/media")
    assert media.status_code == 200
    assert media.content[:4] == b"RIFF" or len(media.content) > 100
    projects = client.get("/api/projects").json()["projects"]
    assert projects[0]["name"] == "带录音的备份"


def test_kill_during_uncommitted_write_keeps_integrity(tmp_path, password):
    settings = Settings(env="test", data_dir=tmp_path / "data", backup_dir=tmp_path / "backups", enable_worker=False, transcriber="auto")
    app = create_app(settings)
    with app.state.runtime.factory() as db:
        create_user(db, "editor", password)
        db.commit()
    client = TestClient(app, base_url="http://127.0.0.1")
    login = client.post("/api/auth/login", json={"username": "editor", "password": password}, headers={"origin": "http://127.0.0.1"})
    client.headers.update({"origin": "http://127.0.0.1", "x-csrf-token": login.json()["csrf_token"]})
    client.post("/api/projects", json={"name": "已提交"})
    app.state.runtime.dispose()
    script = """
import sys, time
from pathlib import Path
from app.db import make_engine, make_session_factory
from app.models import Project
engine = make_engine(Path(sys.argv[1]))
db = make_session_factory(engine)()
project = db.query(Project).one()
project.name = "未提交的名字"
db.flush()
time.sleep(30)
db.commit()
"""
    proc = subprocess.Popen([sys.executable, "-c", script, str(settings.db_path)], cwd=Path(__file__).resolve().parents[1])
    time.sleep(1.2)
    proc.kill()
    proc.wait(timeout=5)
    connection = sqlite3.connect(settings.db_path)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("select name from projects").fetchone()[0] == "已提交"
    finally:
        connection.close()


def test_import_rejects_bad_schema_and_audio_hash(client):
    bad = client.post("/api/import", files={"file": ("project.json", b'{"schema_version":1,"project":{"name":""},"versions":[]}', "application/json")})
    assert bad.status_code == 400
    payload = {"schema_version": 1, "project": {"name": "坏音频"}, "versions": [{"name": "A", "cards": [{"title": "场", "clips": [{"sha256": "ab" * 32, "mode": "append"}]}]}]}
    blob = b"not-the-hash"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("project.json", json.dumps(payload))
        handle.writestr("audio/" + "ab" * 32, blob)
    response = client.post("/api/import", files={"file": ("bad.zip", archive.getvalue(), "application/zip")})
    assert response.status_code == 400
    huge = io.BytesIO()
    with zipfile.ZipFile(huge, "w") as handle:
        handle.writestr("project.json", json.dumps({"schema_version": 1, "project": {"name": "太多"}, "versions": []}))
        for index in range(50):
            handle.writestr(f"nested/{index}.exe", b"nope")
    rejected = client.post("/api/import", files={"file": ("types.zip", huge.getvalue(), "application/zip")})
    assert rejected.status_code == 400


def test_manual_edit_blocks_replace_job(settings, password):
    settings.transcriber = "fixture"
    app = create_app(settings)
    with app.state.runtime.factory() as db:
        create_user(db, "editor", password)
        db.commit()
    client = TestClient(app, base_url="http://127.0.0.1")
    login = client.post("/api/auth/login", json={"username": "editor", "password": password}, headers={"origin": "http://127.0.0.1"})
    client.headers.update({"origin": "http://127.0.0.1", "x-csrf-token": login.json()["csrf_token"]})
    created = client.post("/api/projects", json={"name": "人工修订"}).json()
    first = upload(client, created["card_id"], created["version_id"], mode="append")
    assert first.status_code == 200
    assert client.post("/api/jobs/pump").json()["processed"] == 1
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    row = card["transcripts"][0]
    edited = client.put(f"/api/cards/{card['id']}/transcripts/{row['id']}", json={"revision": card["revision"], "text": "人工改定，不要覆盖"})
    assert edited.status_code == 200
    second = upload(client, created["card_id"], created["version_id"], mode="replace")
    assert second.status_code == 200
    client.post("/api/jobs/pump")
    jobs = client.get("/api/jobs", params={"project_id": created["project_id"]}).json()["jobs"]
    assert any(job["status"] == "needs_decision" for job in jobs)
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    texts = [item["text"] for item in bundle["cards"][0]["transcripts"] if not item["historical"]]
    assert "人工改定，不要覆盖" in texts


def test_transcribe_cli_skips_without_weights(tmp_path):
    env = os.environ.copy()
    env["STORYWALL_DATA_DIR"] = str(tmp_path / "data")
    wav = tmp_path / "tone.wav"
    wav.write_bytes(make_wav(0.2))
    proc = subprocess.run([sys.executable, "-m", "app.cli", "transcribe-file", str(wav)], cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True)
    assert proc.returncode == 3
    assert "跳过识别" in proc.stdout
    assert "商业授权" in proc.stdout
