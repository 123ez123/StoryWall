import pytest
from tests.conftest import upload

def test_reorder_alone_counts_as_version_difference(client):
    made = client.post("/api/projects", json={"name": "只换场序"}).json()
    pid, vid = made["project_id"], made["version_id"]
    original = client.get(f"/api/projects/{pid}/bundle").json()
    first = original["cards"][0]
    client.post(f"/api/versions/{vid}/cards", json={"after_card_id": first["id"], "order_revision": original["versions"][0]["order_revision"]})
    bid = client.post(f"/api/projects/{pid}/versions", json={"source_version_id": vid, "name": "B"}).json()["id"]
    bundle = client.get(f"/api/projects/{pid}/bundle").json()
    cards = sorted((c for c in bundle["cards"] if c["version_id"] == bid), key=lambda c: c["index"])
    version = next(v for v in bundle["versions"] if v["id"] == bid)
    client.post(f"/api/versions/{bid}/reorder", json={"card_id": cards[1]["id"], "after_card_id": None, "order_revision": version["order_revision"]})
    rows = client.get("/api/versions/compare", params={"left": vid, "right": bid}).json()["rows"]
    assert all(row["different"] and row["moved"] and not row["content_changed"] for row in rows)
    assert {(row["index_left"], row["index_right"]) for row in rows} == {(1, 2), (2, 1)}

@pytest.mark.parametrize("mode", ["append", "note", "replace"])
def test_locked_version_keeps_pending_result_until_user_decides(client, mode):
    client.app.state.settings.transcriber = "fixture"
    made = client.post("/api/projects", json={"name": "锁版后台识别"}).json()
    pid, vid = made["project_id"], made["version_id"]
    original = client.get(f"/api/projects/{pid}/bundle").json()["cards"][0]
    assert upload(client, original["id"], vid, mode=mode).status_code == 200
    client.patch(f"/api/versions/{vid}", json={"locked": True})
    assert client.post("/api/jobs/pump").status_code == 200
    bundle = client.get(f"/api/projects/{pid}/bundle").json()
    card, job = bundle["cards"][0], bundle["jobs"][0]
    assert card["revision"] == original["revision"]
    assert not card["transcripts"] and not card["notes"]
    assert job["status"] == "needs_decision" and job["result_text"]
    assert job["error_code"] == "version_locked"
    assert client.post(f"/api/jobs/{job['id']}/decide", json={"action": "append"}).json()["status"] == "needs_decision"
    client.patch(f"/api/versions/{vid}", json={"locked": False})
    assert client.post(f"/api/jobs/{job['id']}/decide", json={"action": "append"}).json()["status"] == "done"
    after = client.get(f"/api/projects/{pid}/bundle").json()
    assert len(after["cards"][0]["notes" if mode == "note" else "transcripts"]) == 1
    assert after["jobs"][0]["error_code"] == ""
    assert client.post(f"/api/jobs/{job['id']}/decide", json={"action": "append"}).status_code == 400
