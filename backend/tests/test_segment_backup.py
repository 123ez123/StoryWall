import io
import json
import zipfile

import numpy as np
import pytest

from app.services.segment import hard_split, stitch_parts, strip_sensevoice_tags
from tests.conftest import make_wav


def test_strip_sensevoice_tags_are_not_emotion():
    text, tags = strip_sensevoice_tags("<|zh|><|HAPPY|><|Speech|><|withitn|>他很生气")
    assert text == "他很生气"
    assert "<|HAPPY|>" in tags


def test_hard_split_uses_lowest_energy_and_overlap():
    rate = 16000
    total = int(40 * rate)
    samples = np.full(total, 0.2, dtype=np.float32)
    quiet = int(22 * rate)
    samples[quiet : quiet + int(0.4 * rate)] = 0.0
    spans = hard_split(samples, rate)
    assert len(spans) >= 2
    assert spans[0].forced is True
    cut = spans[0].end
    assert abs(cut - quiet) < int(1.5 * rate)
    assert spans[1].start < cut
    short = hard_split(np.zeros(rate, dtype=np.float32), rate)
    assert len(short) == 1
    assert short[0].forced is False


def test_stitch_drops_exact_overlap_and_flags_the_rest():
    text, warning = stitch_parts(["今天天气真好", "真好我们出门"])
    assert text == "今天天气真好我们出门"
    assert warning is False
    text, warning = stitch_parts(["aaaa", "bbbb"])
    assert text == "aaaabbbb"
    assert warning is True


def test_backup_restore_and_corrupt_rejection(client):
    created = client.post("/api/projects", json={"name": "备份前"}).json()
    backup = client.post("/api/backups", json={"kind": "manual", "note": "测试"})
    assert backup.status_code == 200, backup.text
    backup_id = backup.json()["id"]
    client.patch(f"/api/projects/{created['project_id']}", json={"revision": 1, "name": "备份后"})
    restored = client.post(f"/api/backups/{backup_id}/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json()["safety_backup"]
    projects = client.get("/api/projects").json()["projects"]
    assert projects[0]["name"] == "备份前"
    target = client.app.state.settings.backup_dir / "sets" / backup_id / "storywall.db"
    target.write_bytes(b"not a database")
    rejected = client.post(f"/api/backups/{backup_id}/validate")
    assert rejected.status_code == 400


def test_import_rejects_traversal_and_imports_clean_json(client):
    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as archive:
        info = zipfile.ZipInfo("../evil.txt")
        archive.writestr(info, "nope")
    response = client.post("/api/import", files={"file": ("evil.zip", evil.getvalue(), "application/zip")})
    assert response.status_code == 400
    link = io.BytesIO()
    with zipfile.ZipFile(link, "w") as archive:
        info = zipfile.ZipInfo("alias.txt")
        info.external_attr = 0o120777 << 16
        archive.writestr(info, "link")
    response = client.post("/api/import", files={"file": ("link.zip", link.getvalue(), "application/zip")})
    assert response.status_code == 400
    payload = {
        "schema_version": 1,
        "project": {"name": "导入的合成片", "description": ""},
        "versions": [
            {
                "name": "A 版",
                "cards": [
                    {"scene_key": "scene-1", "sort_key": 1024, "title": "导入场", "logline": "一句。", "characters": ["林夏"], "transcripts": [{"text": "他很开心", "order_index": 1}]}
                ],
            }
        ],
    }
    response = client.post("/api/import", files={"file": ("project.json", json.dumps(payload).encode(), "application/json")})
    assert response.status_code == 200, response.text
    projects = client.get("/api/projects").json()["projects"]
    assert any(item["name"] == "导入的合成片" for item in projects)
    original = client.post("/api/projects", json={"name": "不会被导入覆盖"}).json()
    assert original["project_id"] not in {response.json()["project_id"]}


def test_normalize_upload_is_wav(client):
    created = client.post("/api/projects", json={"name": "音频"}).json()
    from tests.conftest import upload

    response = upload(client, created["card_id"], created["version_id"], payload=make_wav(0.3, rate=44100))
    assert response.status_code == 200, response.text
    client.post("/api/jobs/pump")
    jobs = client.get("/api/jobs", params={"project_id": created["project_id"]}).json()["jobs"]
    assert jobs[0]["error_code"] == "model_not_installed"
    from pathlib import Path

    wavs = list(Path(client.app.state.settings.audio_dir).rglob("*.norm.wav"))
    assert wavs
    import wave

    with wave.open(str(wavs[0])) as handle:
        assert handle.getframerate() == 16000
        assert handle.getnchannels() == 1
