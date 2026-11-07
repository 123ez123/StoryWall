"""Local SenseVoice evaluation. Skips when the weights are not on this machine.

The reference text is the decode result published by sherpa-onnx for this exact
test_wavs/zh.wav, not an independent human transcript and not a general CER claim.
Blocking socket.create_connection inside the test is not a machine-wide offline proof.
A separate run may place this process in its own network namespace; that result is recorded
in the test report and is not a Mac unplugged-cable test.
"""

from __future__ import annotations

import os
import socket
import time
import wave
from pathlib import Path

import pytest

from app.services.segment import strip_sensevoice_tags
from app.services.transcribe import SenseVoiceTranscriber, model_status

REF = "开放时间早上9点至下午5点。"
REF_SOURCE = "https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html"
MODEL_DIR = Path(os.environ.get("STORYWALL_EVAL_MODEL_DIR", "/tmp/storywall-run/models"))
WAV = Path(os.environ.get("STORYWALL_EVAL_WAV", "/tmp/storywall-eval/zh.wav"))


def _ready() -> bool:
    status = model_status(MODEL_DIR)
    return bool(status["ready"] and WAV.is_file())


pytestmark = pytest.mark.skipif(not _ready(), reason="SenseVoice weights or zh.wav are not on this machine")


def _norm(text: str) -> str:
    cleaned, _tags = strip_sensevoice_tags(text)
    drop = set(" \t\r\n。！？，、；：""''（）()[]【】<>《》.,!?;:")
    return "".join(ch for ch in cleaned if ch not in drop)


def _cer(reference: str, hypothesis: str) -> float:
    ref = list(_norm(reference))
    hyp = list(_norm(hypothesis))
    if not ref:
        return 0.0 if not hyp else 1.0
    rows = len(ref) + 1
    cols = len(hyp) + 1
    distance = list(range(cols))
    for i in range(1, rows):
        previous = distance[0]
        distance[0] = i
        for j in range(1, cols):
            current = distance[j]
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            distance[j] = min(distance[j] + 1, distance[j - 1] + 1, previous + cost)
            previous = current
    return distance[-1] / len(ref)


def _duration(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / handle.getframerate()


def test_short_clip_matches_published_demo_text():
    transcriber = SenseVoiceTranscriber(MODEL_DIR)
    blocked = {"calls": 0}

    def _refuse(*_args, **_kwargs):
        blocked["calls"] += 1
        raise AssertionError("inference tried to open a network connection")

    original = socket.create_connection
    socket.create_connection = _refuse
    started = time.perf_counter()
    try:
        result = transcriber.transcribe_wav(WAV)
    finally:
        socket.create_connection = original
    elapsed = time.perf_counter() - started
    text = result["text"]
    score = _cer(REF, text)
    assert blocked["calls"] == 0
    assert _duration(WAV) < 25
    assert result["engine"] == "sherpa-onnx-sense-voice"
    assert score <= 0.15, (text, score)
    Path("/tmp/storywall-logs").mkdir(exist_ok=True)
    Path("/tmp/storywall-logs/sensevoice-short.txt").write_text(
        "\n".join(
            [
                f"reference_source: {REF_SOURCE}",
                f"reference: {REF}",
                f"hypothesis: {text}",
                f"normalized_reference: {_norm(REF)}",
                f"normalized_hypothesis: {_norm(text)}",
                "cer_rule: levenshtein over characters after removing whitespace and punctuation; denominator is normalized reference length",
                f"cer: {score}",
                f"duration_sec: {_duration(WAV)}",
                f"elapsed_sec: {elapsed}",
                f"vad_engine: {result.get('vad_engine')}",
                f"forced_split: {result.get('forced_split')}",
                "network_create_connection_calls: 0",
            ]
        ),
        encoding="utf-8",
    )


def test_repeated_clip_crosses_hard_split(tmp_path: Path):
    import numpy as np

    with wave.open(str(WAV), "rb") as source:
        rate = source.getframerate()
        samples = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(np.float32)
    piece = samples[int(0.9 * rate) : int(4.8 * rate)]
    overlap = int(0.15 * rate)
    audio = piece.copy()
    for _ in range(9):
        nxt = piece.copy()
        fade = np.linspace(1.0, 0.0, overlap, dtype=np.float32)
        nxt[:overlap] = audio[-overlap:] * fade + nxt[:overlap] * (1.0 - fade)
        audio = np.concatenate([audio[:-overlap], nxt])
    path = tmp_path / "long.wav"
    with wave.open(str(path), "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(np.clip(audio, -32767, 32767).astype("<i2").tobytes())
    transcriber = SenseVoiceTranscriber(MODEL_DIR)
    started = time.perf_counter()
    result = transcriber.transcribe_wav(path)
    elapsed = time.perf_counter() - started
    assert _duration(path) > 25
    assert result["forced_split"] is True
    assert len(result.get("segments") or []) >= 2
    Path("/tmp/storywall-logs/sensevoice-long.txt").write_text(
        "\n".join(
            [
                "construction: interior of zh.wav cross-faded and repeated until longer than 25s. The audio itself repeats the same phrase, so repeated text in the hypothesis is not evidence of an extra stitch duplicate. No independent transcript of this constructed file, so this run only checks forced segmentation and the stitch warning. It is not a long-audio accuracy score.",
                f"hypothesis: {result['text']}",
                f"duration_sec: {_duration(path)}",
                f"elapsed_sec: {elapsed}",
                f"segments: {result.get('segments')}",
                f"stitch_warning: {result.get('stitch_warning')}",
                f"vad_engine: {result.get('vad_engine')}",
                f"forced_split: {result.get('forced_split')}",
            ]
        ),
        encoding="utf-8",
    )


def test_upload_writes_the_real_transcript_onto_the_bound_card(tmp_path: Path, password: str):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app
    from app.security import create_user
    from tests.conftest import upload

    data = tmp_path / "data"
    models = data / "models"
    models.mkdir(parents=True)
    (models / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17").symlink_to(
        MODEL_DIR / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
    )
    (models / "silero_vad.onnx").symlink_to(MODEL_DIR / "silero_vad.onnx")
    app = create_app(Settings(env="test", data_dir=data, backup_dir=tmp_path / "backups", enable_worker=False, transcriber="auto"))
    with app.state.runtime.factory() as db:
        create_user(db, "editor", password)
        db.commit()
    client = TestClient(app, base_url="http://127.0.0.1")
    login = client.post("/api/auth/login", json={"username": "editor", "password": password}, headers={"origin": "http://127.0.0.1"})
    client.headers.update({"origin": "http://127.0.0.1", "x-csrf-token": login.json()["csrf_token"]})
    created = client.post("/api/projects", json={"name": "真实音频"}).json()
    other = client.post(
        f"/api/versions/{created['version_id']}/advance",
        json={"from_card_id": created["card_id"], "order_revision": 1},
    )
    # the first card is still empty, so give it text before advancing if needed
    if other.status_code != 200:
        client.patch(f"/api/cards/{created['card_id']}", json={"revision": 1, "fields": {"title": "绑定场"}})
        bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
        other = client.post(
            f"/api/versions/{created['version_id']}/advance",
            json={"from_card_id": created["card_id"], "order_revision": bundle["versions"][0]["order_revision"]},
        )
    assert other.status_code == 200
    stored = upload(client, created["card_id"], created["version_id"], payload=WAV.read_bytes())
    assert stored.status_code == 200, stored.text
    started = time.perf_counter()
    pumped = client.post("/api/jobs/pump")
    elapsed = time.perf_counter() - started
    assert pumped.status_code == 200
    bundle = client.get(f"/api/projects/{created['project_id']}/bundle").json()
    bound = next(card for card in bundle["cards"] if card["id"] == created["card_id"])
    other_card = next(card for card in bundle["cards"] if card["id"] != created["card_id"] and not card["deleted_at"])
    text = "\n".join(row["text"] for row in bound["transcripts"])
    assert _cer(REF, text) <= 0.15, text
    assert other_card["transcripts"] == []
    Path("/tmp/storywall-logs/sensevoice-upload.txt").write_text(
        f"bound_card: {created['card_id']}\nhypothesis: {text}\nelapsed_sec: {elapsed}\njob: {pumped.json()}\n",
        encoding="utf-8",
    )
