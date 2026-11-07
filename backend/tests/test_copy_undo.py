"""Copy undo must remove only the new card, and a stale revision must change nothing."""


def test_copy_can_be_trashed_and_restored_without_touching_the_source(client):
    created = client.post("/api/projects", json={"name": "复制撤销"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    source = bundle["cards"][0]
    renamed = client.patch(f"/api/cards/{source['id']}", json={"revision": source["revision"], "fields": {"title": "原句"}})
    assert renamed.status_code == 200, renamed.text
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    source = next(card for card in bundle["cards"] if card["id"] == source["id"])
    copied = client.post(f"/api/cards/{source['id']}/copy", json={"order_revision": bundle["versions"][0]["order_revision"]})
    assert copied.status_code == 200, copied.text
    clone = copied.json()
    assert clone["id"] != source["id"]
    assert clone["title"] == "原句"
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    source_after = next(card for card in bundle["cards"] if card["id"] == source["id"])
    assert source_after["title"] == "原句"
    assert source_after["revision"] == source["revision"]
    trashed = client.post(f"/api/cards/{clone['id']}/trash", json={"revision": clone["revision"], "order_revision": clone["order_revision"]})
    assert trashed.status_code == 200, trashed.text
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    assert next(card for card in bundle["cards"] if card["id"] == source["id"])["title"] == "原句"
    assert next(card for card in bundle["cards"] if card["id"] == clone["id"])["deleted_at"]
    restored = client.post(f"/api/cards/{clone['id']}/restore", json={"order_revision": trashed.json()["order_revision"]})
    assert restored.status_code == 200, restored.text
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    alive = [card for card in bundle["cards"] if not card["deleted_at"]]
    assert {card["id"] for card in alive} == {source["id"], clone["id"]}
    assert all(card["title"] == "原句" for card in alive)


def test_stale_copy_undo_keeps_both_cards(client):
    created = client.post("/api/projects", json={"name": "复制冲突"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    source = bundle["cards"][0]
    client.patch(f"/api/cards/{source['id']}", json={"revision": source["revision"], "fields": {"title": "原句"}})
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    copied = client.post(f"/api/cards/{source['id']}/copy", json={"order_revision": bundle["versions"][0]["order_revision"]})
    clone = copied.json()
    edited = client.patch(f"/api/cards/{clone['id']}", json={"revision": clone["revision"], "fields": {"title": "副本改过"}})
    assert edited.status_code == 200, edited.text
    rejected = client.post(f"/api/cards/{clone['id']}/trash", json={"revision": clone["revision"], "order_revision": clone["order_revision"]})
    assert rejected.status_code == 409, rejected.text
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    by_id = {card["id"]: card for card in bundle["cards"]}
    assert by_id[source["id"]]["title"] == "原句"
    assert by_id[source["id"]]["deleted_at"] is None
    assert by_id[clone["id"]]["title"] == "副本改过"
    assert by_id[clone["id"]]["deleted_at"] is None
