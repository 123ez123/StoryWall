from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

ALLOWED_MIME = {
    "audio/webm",
    "video/webm",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/wav",
    "audio/wave",
    "audio/x-wav",
    "audio/mpeg",
    "audio/ogg",
    "application/octet-stream",
}


class AudioProcessError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def probe_audio(path: Path) -> dict:
    if not shutil.which("ffprobe"):
        raise AudioProcessError("ffmpeg_missing", "没有找到 ffprobe。请先安装 ffmpeg，安装脚本不会静默改系统。")
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=format_name,duration",
                "-show_streams",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AudioProcessError("probe_timeout", "读取音频信息超时") from exc
    if proc.returncode != 0:
        raise AudioProcessError("invalid_audio", "文件不是可读取的音频")
    try:
        payload = json.loads(proc.stdout.decode("utf-8", errors="replace") or "{}")
    except json.JSONDecodeError as exc:
        raise AudioProcessError("invalid_audio", "无法解析音频信息") from exc
    streams = payload.get("streams") or []
    audio_streams = [item for item in streams if item.get("codec_type") == "audio"]
    if not audio_streams:
        raise AudioProcessError("invalid_audio", "文件里没有音频流")
    duration = payload.get("format", {}).get("duration")
    try:
        duration_sec = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration_sec = None
    return {"duration_sec": duration_sec, "format": payload.get("format", {}).get("format_name", "")}


def normalize_wav(src: Path, dst: Path) -> None:
    if not shutil.which("ffmpeg"):
        raise AudioProcessError("ffmpeg_missing", "没有找到 ffmpeg。识别前需要把录音转成 16kHz 单声道 WAV。")
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(src),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-sample_fmt",
                "s16",
                "-vn",
                str(dst),
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AudioProcessError("normalize_timeout", "音频标准化超时") from exc
    if proc.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        raise AudioProcessError("normalize_failed", "音频标准化失败，原始文件已保留")


def mime_allowed(mime: str) -> bool:
    base = (mime or "").split(";")[0].strip().lower()
    return base in ALLOWED_MIME
