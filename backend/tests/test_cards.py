def _ids(client):
    created = client.post("/api/projects", json={"name": "合成故事"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    return created, bundle


def test_create_project_persists(client, app):
    created, bundle = _ids(client)
    assert bundle["project"]["name"] == "合成故事"
    assert len(bundle["cards"]) == 1
    app.state.runtime.dispose()
    app.state.runtime.reopen()
    again = client.get("/api/projects").json()
    assert again["projects"][0]["id"] == created["project_id"]


def test_fifty_cards_insert_and_uuids(client):
    created, bundle = _ids(client)
    version = created["version_id"]
    order_revision = bundle["versions"][0]["order_revision"]
    current = bundle["cards"][0]["id"]
    ids = [current]
    for index in range(2, 51):
        response = client.post(
            f"/api/versions/{version}/advance",
            json={"from_card_id": current, "order_revision": order_revision},
        )
        assert response.status_code == 400
        patched = client.patch(f"/api/cards/{current}", json={"revision": 1 if index == 2 else response.json().get("detail", {}).get("current", {}).get("revision", 1), "fields": {"title": f"第{index-1}场"}})
        # revision may already have moved; read the card and patch with its revision
        bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
        card = next(item for item in bundle["cards"] if item["id"] == current)
        patched = client.patch(f"/api/cards/{current}", json={"revision": card["revision"], "fields": {"title": f"第{index-1}场"}})
        assert patched.status_code == 200, patched.text
        order_revision = client.get(f"/api/projects/{created['project_id']}/bundle").json()["versions"][0]["order_revision"]
        advanced = client.post(f"/api/versions/{version}/advance", json={"from_card_id": current, "order_revision": order_revision})
        assert advanced.status_code == 200, advanced.text
        current = advanced.json()["id"]
        ids.append(current)
        order_revision = client.get(f"/api/projects/{created['project_id']}/bundle").json()["versions"][0]["order_revision"]
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    active = [card for card in bundle["cards"] if card["deleted_at"] is None]
    active.sort(key=lambda card: card["index"])
    assert [card["index"] for card in active] == list(range(1, 51))
    assert len({card["id"] for card in active}) == 50
    before = {card["id"]: card["scene_key"] for card in active}
    twelfth = active[11]["id"]
    order_revision = bundle["versions"][0]["order_revision"]
    inserted = client.post(f"/api/versions/{version}/cards", json={"after_card_id": twelfth, "order_revision": order_revision})
    assert inserted.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    active = sorted((card for card in bundle["cards"] if not card["deleted_at"]), key=lambda card: card["index"])
    assert active[12]["id"] == inserted.json()["id"]
    assert active[11]["id"] == twelfth
    assert active[13]["index"] == 14
    for card in active:
        if card["id"] in before:
            assert card["scene_key"] == before[card["id"]]
    empty = client.post(f"/api/versions/{version}/advance", json={"from_card_id": inserted.json()["id"], "order_revision": bundle["versions"][0]["order_revision"]})
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "empty_card"


def test_reorder_does_not_follow_layout(client):
    created, bundle = _ids(client)
    version = created["version_id"]
    card = bundle["cards"][0]
    renamed = client.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "开场"}})
    assert renamed.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    order_revision = bundle["versions"][0]["order_revision"]
    second = client.post(f"/api/versions/{version}/advance", json={"from_card_id": card["id"], "order_revision": order_revision}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    version_row = bundle["versions"][0]
    moved = client.post(
        f"/api/versions/{version}/layout",
        json={"layout_revision": version_row["layout_revision"], "items": [{"id": card["id"], "x": 800, "y": 40, "w": 280, "h": 180}]},
    )
    assert moved.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    first = next(item for item in bundle["cards"] if item["id"] == card["id"])
    assert first["index"] == 1
    assert first["layout"]["x"] == 800
    reordered = client.post(
        f"/api/versions/{version}/reorder",
        json={"card_id": second["id"], "after_card_id": None, "order_revision": bundle["versions"][0]["order_revision"]},
    )
    assert reordered.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    assert next(item for item in bundle["cards"] if item["id"] == second["id"])["index"] == 1
    assert next(item for item in bundle["cards"] if item["id"] == card["id"])["layout"]["x"] == 800


def test_hide_trash_restore_purge(client):
    created, bundle = _ids(client)
    version = created["version_id"]
    first = bundle["cards"][0]
    client.patch(f"/api/cards/{first['id']}", json={"revision": first["revision"], "fields": {"title": "第一场"}})
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    order_revision = bundle["versions"][0]["order_revision"]
    second = client.post(f"/api/versions/{version}/advance", json={"from_card_id": first["id"], "order_revision": order_revision}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    second_row = next(item for item in bundle["cards"] if item["id"] == second["id"])
    client.patch(f"/api/cards/{second['id']}", json={"revision": second_row["revision"], "fields": {"title": "第二场"}})
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    order_revision = bundle["versions"][0]["order_revision"]
    third = client.post(f"/api/versions/{version}/advance", json={"from_card_id": second["id"], "order_revision": order_revision}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    third_row = next(item for item in bundle["cards"] if item["id"] == third["id"])
    client.patch(f"/api/cards/{third['id']}", json={"revision": third_row["revision"], "fields": {"title": "第三场"}})
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    row = next(item for item in bundle["cards"] if item["id"] == second["id"])
    hidden = client.post(f"/api/cards/{second['id']}/hide", json={"revision": row["revision"]})
    assert hidden.status_code == 200
    assert hidden.json()["hidden"] is True
    assert hidden.json()["index"] == 2
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    row = next(item for item in bundle["cards"] if item["id"] == second["id"])
    trashed = client.post(f"/api/cards/{second['id']}/trash", json={"revision": row["revision"], "order_revision": bundle["versions"][0]["order_revision"]})
    assert trashed.status_code == 200
    assert trashed.json()["deleted_at"]
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    visible = sorted((item for item in bundle["cards"] if not item["deleted_at"]), key=lambda item: item["index"])
    assert [item["title"] for item in visible] == ["第一场", "第三场"]
    restored = client.post(f"/api/cards/{second['id']}/restore", json={"order_revision": bundle["versions"][0]["order_revision"]})
    assert restored.status_code == 200
    assert restored.json()["index"] == 2
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    row = next(item for item in bundle["cards"] if item["id"] == second["id"])
    client.post(f"/api/cards/{second['id']}/trash", json={"revision": row["revision"], "order_revision": bundle["versions"][0]["order_revision"]})
    denied = client.post(f"/api/cards/{second['id']}/purge", json={"confirm": False})
    assert denied.status_code == 400
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    purged = client.post(f"/api/cards/{second['id']}/purge", json={"confirm": True})
    assert purged.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    assert all(item["id"] != second["id"] for item in bundle["cards"])


def test_revision_conflict_does_not_overwrite(client):
    created, bundle = _ids(client)
    card = bundle["cards"][0]
    first = client.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "甲"}})
    assert first.status_code == 200
    stale = client.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "乙"}})
    assert stale.status_code == 409
    assert stale.json()["detail"]["current"]["title"] == "甲"
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    assert bundle["cards"][0]["title"] == "甲"


def test_batch_is_atomic(client):
    created, bundle = _ids(client)
    card = bundle["cards"][0]
    client.patch(f"/api/cards/{card['id']}", json={"revision": card["revision"], "fields": {"title": "已有"}})
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    version = bundle["versions"][0]
    row = bundle["cards"][0]
    response = client.post(
        f"/api/versions/{version['id']}/batch",
        json={"order_revision": version["order_revision"], "op": "set_fields", "cards": [{"id": row["id"], "revision": 1}], "fields": {"title": "不该写入"}},
    )
    assert response.status_code == 409
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    assert bundle["cards"][0]["title"] == "已有"
