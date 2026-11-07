from app.lexicon_data import DEFAULT_EMOTIONS, DEFAULT_NEGATIONS
from app.services.emotion import EmotionDef, suggest


def lexicon():
    emotions = [
        EmotionDef(item["key"], item["name"], item["priority"], item["order"], tuple(item["keywords"]), item["color_light"], item["color_dark"])
        for item in DEFAULT_EMOTIONS
    ]
    return emotions, list(DEFAULT_NEGATIONS)


def test_keyword_examples():
    emotions, negations = lexicon()
    assert suggest("他很生气", emotions, negations)["primary"] == "anger"
    assert suggest("她痛哭了很久", emotions, negations)["primary"] == "sadness"
    assert suggest("今天很开心", emotions, negations)["primary"] == "joy"
    assert suggest("没有对白", emotions, negations)["primary"] == ""


def test_negation_and_multiple_candidates():
    emotions, negations = lexicon()
    unhappy = suggest("他看起来不开心", emotions, negations)
    assert unhappy["primary"] == ""
    assert any(item["keyword"] == "开心" and item["voided"] for item in unhappy["voided"])
    fear = suggest("她没有害怕", emotions, negations)
    assert fear["primary"] == ""
    mixed = suggest("又开心又紧张", emotions, negations)
    assert mixed["ambiguous"] is True
    assert [item["key"] for item in mixed["candidates"]] == ["joy", "tension"]
    repeated = suggest("生气生气害怕", emotions, negations)
    assert repeated["candidates"][0]["key"] == "anger"
    assert repeated["candidates"][0]["count"] == 2


def test_longest_keyword_wins():
    emotions = [
        EmotionDef("joy", "快乐", 2, 2, ("开心",), "#ffffff", "#000000"),
        EmotionDef("sadness", "悲伤", 1, 1, ("不开心",), "#ffffff", "#000000"),
    ]
    result = suggest("他不开心", emotions, ["不", "没"])
    assert result["primary"] == "sadness"
    assert result["hits"][0]["keyword"] == "不开心"


def test_manual_emotion_survives_reapply(client):
    created = client.post("/api/projects", json={"name": "情绪试片"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    saved = client.put(
        f"/api/cards/{card['id']}/transcripts/missing",
        json={"revision": card["revision"], "text": "他很生气"},
    )
    assert saved.status_code == 404
    from app.security import new_id
    from app.models import Transcript
    from app.security import now_iso

    with client.app.state.runtime.factory() as db:
        db.add(Transcript(id=new_id(), card_id=card["id"], text="他很生气", manually_edited=False, historical=False, order_index=1, meta={}, created_at=now_iso(), updated_at=now_iso()))
        db.commit()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    card = bundle["cards"][0]
    edited = client.put(f"/api/cards/{card['id']}/transcripts/{card['transcripts'][0]['id']}", json={"revision": card["revision"], "text": "他很生气"})
    assert edited.status_code == 200
    assert edited.json()["emotion_key"] == "anger"
    manual = client.patch(f"/api/cards/{card['id']}", json={"revision": edited.json()["revision"], "fields": {"emotion_key": "calm"}})
    assert manual.status_code == 200
    assert manual.json()["emotion_locked"] is True
    preview = client.post(f"/api/versions/{created['version_id']}/emotion/preview")
    assert preview.json()["skipped_locked"] >= 1
    applied = client.post(f"/api/versions/{created['version_id']}/emotion/apply")
    assert applied.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    assert bundle["cards"][0]["emotion_key"] == "calm"
    assert bundle["cards"][0]["emotion_source"] == "manual"


def test_lexicon_save_does_not_touch_existing_cards(client):
    created = client.post("/api/projects", json={"name": "词典"}).json()
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    old_version = bundle["lexicon"]["version"]
    emotions = bundle["lexicon"]["emotions"]
    emotions[0]["keywords"] = emotions[0]["keywords"] + ["新词"]
    saved = client.put("/api/lexicon", json={"emotions": emotions, "negations": bundle["lexicon"]["negations"], "note": "加词"})
    assert saved.status_code == 200
    assert saved.json()["version"] != old_version
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    assert bundle["cards"][0]["emotion_lexicon_version"] in (None, old_version)
