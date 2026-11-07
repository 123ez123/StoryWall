import hashlib

from app.models import AudioRef, Snapshot
from app.services.store import gc_audio
from tests.conftest import make_wav, upload


def test_version_copy_is_isolated_and_compares_by_scene_key(client):
    created = client.post("/api/projects", json={"name": "AB"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    client.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "原始", "logline": "第一句。"}})
    copied = client.post(f"/api/projects/{created['project_id']}/versions", json={"source_version_id": created["version_id"], "name": "B 版"})
    assert copied.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    b_id = copied.json()["id"]
    b_card = next(item for item in bundle["cards"] if item["version_id"] == b_id)
    assert b_card["scene_key"] == card["scene_key"]
    assert b_card["id"] != card["id"]
    edited = client.patch(f"/api/cards/{b_card['id']}", json={"revision": b_card["revision"], "fields": {"title": "实验", "logline": "改过的句子。"}})
    assert edited.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    a_card = next(item for item in bundle["cards"] if item["id"] == card["id"])
    assert a_card["title"] == "原始"
    assert a_card["logline"] == "第一句。"
    b_version = next(item for item in bundle["versions"] if item["id"] == b_id)
    client.post(f"/api/versions/{b_id}/reorder", json={"card_id": b_card["id"], "after_card_id": None, "order_revision": b_version["order_revision"]})
    compared = client.get("/api/versions/compare", params={"left": created["version_id"], "right": b_id})
    assert compared.status_code == 200
    row = compared.json()["rows"][0]
    assert row["scene_key"] == card["scene_key"]
    assert row["fields"]["title"]["different"] is True
    locked = client.patch(f"/api/versions/{created['version_id']}", json={"locked": True})
    assert locked.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    a_card = next(item for item in bundle["cards"] if item["id"] == card["id"])
    blocked = client.patch(f"/api/cards/{card['id']}", json={"revision": a_card["revision"], "fields": {"title": "不该成功"}})
    assert blocked.status_code == 423


def test_shared_audio_is_not_deleted_while_referenced(client):
    created = client.post("/api/projects", json={"name": "录音引用"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    payload = make_wav(0.5)
    uploaded = upload(client, card["id"], created["version_id"], payload=payload)
    assert uploaded.status_code == 200, uploaded.text
    copied = client.post(f"/api/projects/{created['project_id']}/versions", json={"source_version_id": created["version_id"], "name": "B 版"})
    assert copied.status_code == 200
    snap = client.post(f"/api/versions/{created['version_id']}/snapshots", json={"note": "手动"})
    assert snap.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    b_card = next(item for item in bundle["cards"] if item["version_id"] == copied.json()["id"])
    trashed = client.post(
        f"/api/cards/{b_card['id']}/trash",
        json={"revision": b_card["revision"], "order_revision": next(item["order_revision"] for item in bundle["versions"] if item["id"] == copied.json()["id"])},
    )
    assert trashed.status_code == 200
    purged = client.post(f"/api/cards/{b_card['id']}/purge", json={"confirm": True})
    assert purged.status_code == 200
    media = client.get(f"/api/clips/{uploaded.json()['clip_id']}/media")
    assert media.status_code == 200
    sha = hashlib.sha256(payload).hexdigest()
    path = client.app.state.settings.data_dir / "audio" / sha[:2] / f"{sha}.wav"
    assert path.exists()
    with client.app.state.runtime.factory() as db:
        refs = list(db.query(AudioRef).all())
        assert refs
        for row in list(db.query(Snapshot).all()):
            db.delete(row)
        db.query(AudioRef).filter(AudioRef.ref_type == "snapshot").delete()
        db.commit()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    a_card = next(item for item in bundle["cards"] if item["id"] == card["id"])
    client.post(
        f"/api/cards/{a_card['id']}/trash",
        json={"revision": a_card["revision"], "order_revision": next(item["order_revision"] for item in bundle["versions"] if item["id"] == created["version_id"])},
    )
    purged_a = client.post(f"/api/cards/{a_card['id']}/purge", json={"confirm": True})
    assert purged_a.status_code == 200, purged_a.text
    with client.app.state.runtime.factory() as db:
        for row in list(db.query(Snapshot).all()):
            db.delete(row)
        db.query(AudioRef).filter(AudioRef.ref_type == "snapshot").delete(synchronize_session=False)
        removed = gc_audio(db, client.app.state.settings)
        from app.services.store import unlink_pending

        db.commit()
        unlink_pending(db)
        assert removed or not path.exists()
    assert not path.exists()


def test_job_binding_and_model_missing(client):
    created = client.post("/api/projects", json={"name": "绑定"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    client.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "第一场"}})
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    order_revision = bundle["versions"][0]["order_revision"]
    second = client.post(f"/api/versions/{created['version_id']}/advance", json={"from_card_id": card["id"], "order_revision": order_revision}).json()
    uploaded = upload(client, card["id"], created["version_id"])
    assert uploaded.status_code == 200
    again = upload(client, card["id"], created["version_id"], clip_id=uploaded.json()["clip_id"])
    assert again.status_code == 200
    assert again.json()["idempotent"] is True
    assert again.json()["job_id"] == uploaded.json()["job_id"]
    pumped = client.post("/api/jobs/pump")
    assert pumped.status_code == 200
    jobs = client.get("/api/jobs", params={"project_id": created["project_id"]}).json()["jobs"]
    assert jobs[0]["card_id"] == card["id"]
    assert jobs[0]["status"] == "failed"
    assert jobs[0]["error_code"] == "model_not_installed"
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    second_row = next(item for item in bundle["cards"] if item["id"] == second["id"])
    assert second_row["transcripts"] == []
    assert jobs[0]["version_id"] == created["version_id"]


def test_fixture_result_stays_on_bound_card(settings, password):
    settings.transcriber = "fixture"
    app = __import__("app.main", fromlist=["create_app"]).create_app(settings)
    from app.security import create_user
    from fastapi.testclient import TestClient

    with app.state.runtime.factory() as db:
        create_user(db, "editor", password)
        db.commit()
    client = TestClient(app, base_url="http://127.0.0.1")
    login = client.post("/api/auth/login", json={"username": "editor", "password": password}, headers={"origin": "http://127.0.0.1"})
    client.headers.update({"origin": "http://127.0.0.1", "x-csrf-token": login.json()["csrf_token"]})
    created = client.post("/api/projects", json={"name": "夹具"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    client.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "绑定场"}})
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    second = client.post(
        f"/api/versions/{created['version_id']}/advance",
        json={"from_card_id": card["id"], "order_revision": bundle["versions"][0]["order_revision"]},
    ).json()
    uploaded = upload(client, card["id"], created["version_id"])
    assert uploaded.status_code == 200, uploaded.text
    client.post(f"/api/cards/{card['id']}/trash", json={"revision": client.get(f"/api/projects/{created['project_id']}/bundle").json()["cards"][0]["revision"] if False else next(item["revision"] for item in client.get(f"/api/projects/{created['project_id']}/bundle").json()["cards"] if item["id"]==card["id"]), "order_revision": client.get(f"/api/projects/{created['project_id']}/bundle").json()["versions"][0]["order_revision"]})
    client.post("/api/jobs/pump")
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    bound = next(item for item in bundle["cards"] if item["id"] == card["id"])
    other = next(item for item in bundle["cards"] if item["id"] == second["id"])
    assert bound["deleted_at"]
    assert any("测试夹具" in row["text"] for row in bound["transcripts"])
    assert other["transcripts"] == []
    assert "不是语音识别" in bound["transcripts"][0]["text"]
