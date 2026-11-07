"""Batch atomicity and a real process restart of the same database."""

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import create_user
from tests.conftest import upload


def _two_cards(client: TestClient):
    created = client.post("/api/projects", json={"name": "批量原子"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    version = bundle["versions"][0]
    first = bundle["cards"][0]
    renamed = client.patch(f"/api/cards/{first['id']}", json={"revision": first["revision"], "fields": {"title": "甲"}})
    assert renamed.status_code == 200, renamed.text
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    version = bundle["versions"][0]
    first = next(card for card in bundle["cards"] if card["id"] == first["id"])
    second = client.post(
        f"/api/versions/{version['id']}/cards",
        json={"after_card_id": first["id"], "order_revision": version["order_revision"]},
    )
    assert second.status_code == 200, second.text
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    version = bundle["versions"][0]
    cards = {card["id"]: card for card in bundle["cards"] if not card["deleted_at"]}
    return created["project_id"], version, cards[first["id"]], cards[second.json()["id"]]


def test_stale_batch_revision_changes_nothing(client):
    project_id, version, first, second = _two_cards(client)
    rejected = client.post(
        f"/api/versions/{version['id']}/batch",
        json={
            "order_revision": version["order_revision"],
            "op": "set_fields",
            "cards": [
                {"id": first["id"], "revision": first["revision"]},
                {"id": second["id"], "revision": second["revision"] - 1},
            ],
            "fields": {"status": "confirmed", "title": "不该写入"},
        },
    )
    assert rejected.status_code == 409, rejected.text
    bundle = client.get(f"/api/projects/{project_id}/bundle").json()
    by_id = {card["id"]: card for card in bundle["cards"]}
    assert by_id[first["id"]]["title"] == "甲"
    assert by_id[first["id"]]["status"] == "draft"
    assert by_id[second["id"]]["title"] == ""
    assert by_id[second["id"]]["status"] == "draft"


def test_batch_failure_after_first_card_rolls_back(client):
    project_id, version, first, second = _two_cards(client)
    rejected = client.post(
        f"/api/versions/{version['id']}/batch",
        json={
            "order_revision": version["order_revision"],
            "op": "set_each",
            "cards": [
                {"id": first["id"], "revision": first["revision"], "fields": {"title": "改了甲", "status": "confirmed"}},
                {"id": second["id"], "revision": second["revision"], "fields": {"status": "not-a-status"}},
            ],
        },
    )
    assert rejected.status_code == 400, rejected.text
    bundle = client.get(f"/api/projects/{project_id}/bundle").json()
    by_id = {card["id"]: card for card in bundle["cards"]}
    assert by_id[first["id"]]["title"] == "甲"
    assert by_id[first["id"]]["status"] == "draft"
    assert by_id[second["id"]]["status"] == "draft"


def test_batch_fields_hide_trash_and_restore(client):
    project_id, version, first, second = _two_cards(client)
    applied = client.post(
        f"/api/versions/{version['id']}/batch",
        json={
            "order_revision": version["order_revision"],
            "op": "set_fields",
            "cards": [
                {"id": first["id"], "revision": first["revision"]},
                {"id": second["id"], "revision": second["revision"]},
            ],
            "fields": {"emotion_key": "joy", "dramatic_function": "turn", "characters": ["林剪"]},
        },
    )
    assert applied.status_code == 200, applied.text
    bundle = client.get(f"/api/projects/{project_id}/bundle").json()
    version = bundle["versions"][0]
    rows = [card for card in bundle["cards"] if card["id"] in {first["id"], second["id"]}]
    assert all(card["emotion_key"] == "joy" and card["dramatic_function"] == "turn" and card["characters"] == ["林剪"] for card in rows)
    hidden = client.post(
        f"/api/versions/{version['id']}/batch",
        json={
            "order_revision": version["order_revision"],
            "op": "hide",
            "cards": [{"id": card["id"], "revision": card["revision"]} for card in rows],
        },
    )
    assert hidden.status_code == 200, hidden.text
    bundle = client.get(f"/api/projects/{project_id}/bundle").json()
    assert all(card["hidden"] for card in bundle["cards"] if card["id"] in {first["id"], second["id"]})
    version = bundle["versions"][0]
    rows = [card for card in bundle["cards"] if card["id"] in {first["id"], second["id"]}]
    shown = client.post(
        f"/api/versions/{version['id']}/batch",
        json={
            "order_revision": version["order_revision"],
            "op": "unhide",
            "cards": [{"id": card["id"], "revision": card["revision"]} for card in rows],
        },
    )
    assert shown.status_code == 200, shown.text
    bundle = client.get(f"/api/projects/{project_id}/bundle").json()
    version = bundle["versions"][0]
    rows = [card for card in bundle["cards"] if card["id"] in {first["id"], second["id"]}]
    trashed = client.post(
        f"/api/versions/{version['id']}/batch",
        json={
            "order_revision": version["order_revision"],
            "op": "trash",
            "cards": [{"id": card["id"], "revision": card["revision"]} for card in rows],
        },
    )
    assert trashed.status_code == 200, trashed.text
    bundle = client.get(f"/api/projects/{project_id}/bundle").json()
    assert all(card["deleted_at"] for card in bundle["cards"] if card["id"] in {first["id"], second["id"]})
    version = bundle["versions"][0]
    rows = [card for card in bundle["cards"] if card["id"] in {first["id"], second["id"]}]
    restored = client.post(
        f"/api/versions/{version['id']}/batch",
        json={
            "order_revision": version["order_revision"],
            "op": "restore",
            "cards": [{"id": card["id"], "revision": card["revision"]} for card in rows],
        },
    )
    assert restored.status_code == 200, restored.text
    bundle = client.get(f"/api/projects/{project_id}/bundle").json()
    alive = [card for card in bundle["cards"] if card["id"] in {first["id"], second["id"]} and not card["deleted_at"]]
    assert len(alive) == 2
    assert [card["index"] for card in sorted(alive, key=lambda card: card["index"])] == [1, 2]


def test_restart_keeps_project_version_card_layout_and_audio(tmp_path, password):
    settings = Settings(env="test", data_dir=tmp_path / "data", backup_dir=tmp_path / "backups", enable_worker=False, transcriber="auto")
    app = create_app(settings)
    with app.state.runtime.factory() as db:
        create_user(db, "editor", password)
        db.commit()
    client = TestClient(app, base_url="http://127.0.0.1")
    login = client.post("/api/auth/login", json={"username": "editor", "password": password}, headers={"origin": "http://127.0.0.1"})
    client.headers.update({"origin": "http://127.0.0.1", "x-csrf-token": login.json()["csrf_token"]})
    created = client.post("/api/projects", json={"name": "重启后还在"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    version_id = bundle["versions"][0]["id"]
    patched = client.patch(
        f"/api/cards/{card['id']}",
        json={"revision": card["revision"], "fields": {"title": "开场", "characters": ["林剪"], "dramatic_function": "setup"}},
    )
    assert patched.status_code == 200, patched.text
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = next(item for item in bundle["cards"] if item["id"] == card["id"])
    moved = client.post(
        f"/api/versions/{version_id}/layout",
        json={"layout_revision": bundle["versions"][0]["layout_revision"], "items": [{"id": card["id"], "x": 120, "y": 80, "w": 360, "h": 200}]},
    )
    assert moved.status_code == 200, moved.text
    stored = upload(client, card["id"], version_id, revision=card["revision"])
    assert stored.status_code == 200, stored.text
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    sha = next(item for item in bundle["cards"] if item["id"] == card["id"])["clips"][0]["sha256"]
    app.state.runtime.dispose()

    restarted = create_app(settings)
    try:
        again = TestClient(restarted, base_url="http://127.0.0.1")
        login = again.post("/api/auth/login", json={"username": "editor", "password": password}, headers={"origin": "http://127.0.0.1"})
        assert login.status_code == 200
        again.headers.update({"origin": "http://127.0.0.1", "x-csrf-token": login.json()["csrf_token"]})
        bundle = again.get(f"/api/projects/{created['project_id']}/bundle").json()
        assert bundle["project"]["name"] == "重启后还在"
        assert bundle["versions"][0]["id"] == version_id
        found = next(item for item in bundle["cards"] if item["id"] == card["id"])
        assert found["title"] == "开场"
        assert found["characters"] == ["林剪"]
        assert found["dramatic_function"] == "setup"
        assert found["layout"] == {"x": 120, "y": 80, "w": 360, "h": 200, "group_id": None}
        assert found["clips"][0]["sha256"] == sha
        audio = settings.audio_dir / sha[:2] / f"{sha}.wav"
        assert audio.is_file()
    finally:
        restarted.state.runtime.dispose()
