from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

TAG_RE = re.compile(r"<\|[^|>]*\|>")
HARD_MAX_SEC = 25.0
HARD_SEARCH_FROM_SEC = 20.0
OVERLAP_SEC = 0.5
FRAME_SEC = 0.02


@dataclass
class Span:
    start: int
    end: int
    forced: bool


def strip_sensevoice_tags(text: str) -> tuple[str, list[str]]:
    tags = TAG_RE.findall(text or "")
    cleaned = TAG_RE.sub("", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned, tags


def stitch_parts(parts: list[str], max_window: int = 16) -> tuple[str, bool]:
    """Drop a repeated overlap. If no shared edge is found, keep both and flag it."""
    warning = False
    acc = ""
    for part in parts:
        piece = (part or "").strip()
        if not piece:
            continue
        if not acc:
            acc = piece
            continue
        overlap = _edge_overlap(acc, piece, max_window)
        if overlap:
            acc = acc + piece[overlap:]
        else:
            acc = acc + piece
            warning = True
    return acc, warning


def _edge_overlap(left: str, right: str, max_window: int) -> int:
    limit = min(len(left), len(right), max_window)
    for size in range(limit, 0, -1):
        if left[-size:] == right[:size]:
            return size
    return 0


def hard_split(samples: np.ndarray, sample_rate: int, spans: list[tuple[int, int]] | None = None) -> list[Span]:
    """Split long regions at the lowest-energy point between 20s and 25s, then overlap 0.5s."""
    total = int(samples.shape[0])
    if total <= 0:
        return []
    source = list(spans) if spans else [(0, total)]
    max_len = int(HARD_MAX_SEC * sample_rate)
    search_from = int(HARD_SEARCH_FROM_SEC * sample_rate)
    overlap = int(OVERLAP_SEC * sample_rate)
    output: list[Span] = []
    for start, end in source:
        start = max(0, int(start))
        end = min(total, int(end))
        cursor = start
        forced_open = False
        while end - cursor > max_len:
            window_lo = cursor + search_from
            window_hi = min(cursor + max_len, end - 1)
            if window_hi <= window_lo:
                window_lo = cursor + max(1, (end - cursor) // 2)
                window_hi = min(end - 1, window_lo + sample_rate)
            cut = _lowest_energy(samples, window_lo, window_hi, sample_rate)
            cut = min(max(cut, cursor + 1), end - 1)
            output.append(Span(cursor, cut, True))
            nxt = max(cursor + 1, cut - overlap)
            cursor = nxt
            forced_open = True
        if end > cursor:
            output.append(Span(cursor, end, forced_open))
    return [span for span in output if span.end > span.start]


def _lowest_energy(samples: np.ndarray, lo: int, hi: int, sample_rate: int) -> int:
    frame = max(1, int(FRAME_SEC * sample_rate))
    best_at = lo
    best_value = None
    pos = lo
    while pos < hi:
        nxt = min(hi, pos + frame)
        chunk = samples[pos:nxt]
        value = float(np.mean(chunk * chunk)) if chunk.size else 0.0
        if best_value is None or value < best_value:
            best_value = value
            best_at = pos
        pos = nxt
    return best_at


def read_pcm16_mono(path) -> tuple[np.ndarray, int]:
    import wave

    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        rate = handle.getframerate()
        width = handle.getsampwidth()
        frames = handle.readframes(handle.getnframes())
    if width != 2:
        raise ValueError("expected 16-bit wav")
    data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, rate
