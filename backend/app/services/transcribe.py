from __future__ import annotations

from pathlib import Path

import numpy as np

from app.services.segment import Span, hard_split, read_pcm16_mono, stitch_parts, strip_sensevoice_tags


class ModelNotInstalled(Exception):
    code = "model_not_installed"
    message = "本地 SenseVoice 模型文件不在数据目录里。识别不会改用云端。安装器里的阅读确认不是下载门槛，也不是商业授权。"


class TranscriptionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def model_paths(model_dir: Path) -> dict[str, Path]:
    root = model_dir / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
    return {
        "root": root,
        "model": root / "model.int8.onnx",
        "tokens": root / "tokens.txt",
        "vad": model_dir / "silero_vad.onnx",
    }


def model_status(model_dir: Path) -> dict:
    paths = model_paths(model_dir)
    ready = paths["model"].is_file() and paths["tokens"].is_file()
    vad_ready = paths["vad"].is_file()
    return {
        "engine": "sherpa-onnx SenseVoice int8 2024-07-17",
        "ready": ready,
        "vad_ready": vad_ready,
        "reason": "" if ready else "model_not_installed",
        "license": "FunASR Model Open Source License 1.1",
        "commercial_use": "unresolved",
        "attribution": "SenseVoice / FunASR / Alibaba Group；模型名 SenseVoiceSmall 的 sherpa-onnx 2024-07-17 int8 转换包",
    }


def segment_samples(samples: np.ndarray, sample_rate: int, vad_path: Path | None) -> tuple[list[Span], str]:
    spans: list[tuple[int, int]] | None = None
    engine = "hard_split_only"
    if vad_path is not None and vad_path.is_file():
        try:
            spans = _silero_spans(samples, sample_rate, vad_path)
            engine = "silero"
        except Exception as exc:
            raise TranscriptionError("vad_failed", "VAD 切分失败，原始音频已保留") from exc
    split = hard_split(samples, sample_rate, spans)
    return split, engine


def _silero_spans(samples: np.ndarray, sample_rate: int, vad_path: Path) -> list[tuple[int, int]]:
    import sherpa_onnx

    config = sherpa_onnx.VadModelConfig()
    config.sample_rate = sample_rate
    config.provider = "cpu"
    config.silero_vad.model = str(vad_path)
    config.silero_vad.threshold = 0.5
    config.silero_vad.min_silence_duration = 0.4
    config.silero_vad.min_speech_duration = 0.25
    # Keep sherpa from cutting at its own 20s default. StoryWall applies the 25s hard limit with overlap.
    config.silero_vad.max_speech_duration = 3600
    window = int(config.silero_vad.window_size or 512)
    detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=180)
    for offset in range(0, int(samples.shape[0]), window):
        detector.accept_waveform(samples[offset : offset + window])
    detector.flush()
    found: list[tuple[int, int]] = []
    while not detector.empty():
        front = detector.front
        start = int(getattr(front, "start", 0))
        chunk = np.asarray(front.samples)
        found.append((start, start + int(chunk.shape[0])))
        detector.pop()
    return found


class SenseVoiceTranscriber:
    def __init__(self, model_dir: Path):
        self.model_dir = model_dir
        self._recognizer = None

    def transcribe_wav(self, wav_path: Path) -> dict:
        status = model_status(self.model_dir)
        if not status["ready"]:
            raise ModelNotInstalled()
        samples, rate = read_pcm16_mono(wav_path)
        if rate != 16000:
            raise TranscriptionError("bad_wav", "标准化后的音频不是 16kHz")
        spans, engine = segment_samples(samples, rate, model_paths(self.model_dir)["vad"])
        recognizer = self._load()
        parts: list[str] = []
        tag_dump: list[str] = []
        forced = False
        for span in spans:
            piece = samples[span.start : span.end]
            stream = recognizer.create_stream()
            stream.accept_waveform(16000, piece)
            recognizer.decode_stream(stream)
            raw = stream.result.text or ""
            cleaned, tags = strip_sensevoice_tags(raw)
            parts.append(cleaned)
            tag_dump.extend(tags)
            forced = forced or span.forced
        text, warning = stitch_parts(parts)
        return {
            "text": text,
            "engine": "sherpa-onnx-sense-voice",
            "language": "zh",
            "itn": True,
            "vad_engine": engine,
            "stitch_warning": warning,
            "forced_split": forced,
            "segments": [{"start": span.start, "end": span.end, "forced": span.forced} for span in spans],
            "sensevoice_tags": tag_dump,
            "note": "SenseVoice 的语种、情绪和事件标签只作调试元数据，不参与卡片情绪。",
        }

    def _load(self):
        if self._recognizer is not None:
            return self._recognizer
        import sherpa_onnx

        paths = model_paths(self.model_dir)
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(paths["model"]),
            tokens=str(paths["tokens"]),
            num_threads=2,
            language="zh",
            use_itn=True,
            provider="cpu",
            debug=False,
        )
        return self._recognizer


class FixtureTranscriber:
    """Test double. Never used unless STORYWALL_ENV=test and transcriber=fixture."""

    def transcribe_wav(self, wav_path: Path) -> dict:
        samples, rate = read_pcm16_mono(wav_path)
        spans, engine = segment_samples(samples, rate, None)
        parts = []
        for index, span in enumerate(spans):
            parts.append(f"测试夹具第{index + 1}段。这不是语音识别。")
        text, warning = stitch_parts(parts)
        return {
            "text": text,
            "engine": "fixture",
            "language": "zh",
            "itn": False,
            "vad_engine": engine,
            "stitch_warning": warning,
            "forced_split": any(span.forced for span in spans),
            "segments": [{"start": span.start, "end": span.end, "forced": span.forced} for span in spans],
            "sensevoice_tags": [],
            "note": "测试夹具，不是 SenseVoice 转写。",
        }


def build_transcriber(settings):
    if settings.transcriber == "fixture":
        if settings.env != "test":
            raise RuntimeError("fixture transcriber is refused outside test env")
        return FixtureTranscriber()
    return SenseVoiceTranscriber(settings.model_dir)
