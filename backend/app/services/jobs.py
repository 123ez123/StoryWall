from __future__ import annotations

import threading
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AudioFile, Clip, Job
from app.security import now_iso
from app.services.audio import AudioProcessError, normalize_wav, probe_audio
from app.services.store import apply_transcript_result
from app.services.transcribe import ModelNotInstalled, TranscriptionError, build_transcriber


def requeue_interrupted(db: Session) -> None:
    for job in db.scalars(select(Job).where(Job.status == "running")):
        job.status = "queued"
        job.updated_at = now_iso()


def process_available(factory, settings, stop: threading.Event | None = None, limit: int | None = None) -> int:
    handled = 0
    transcriber = build_transcriber(settings)
    while stop is None or not stop.is_set():
        db = factory()
        job_id = None
        try:
            job = db.scalar(select(Job).where(Job.status == "queued").order_by(Job.created_at).limit(1))
            if job is None:
                db.rollback()
                return handled
            job.status = "running"
            job.started_at = now_iso()
            job.updated_at = now_iso()
            job_id = job.id
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        _run_one(factory, settings, transcriber, job_id)
        handled += 1
        if limit is not None and handled >= limit:
            return handled
    return handled


def _run_one(factory, settings, transcriber, job_id: str) -> None:
    if settings.env == "test" and settings.job_delay_ms > 0:
        time.sleep(settings.job_delay_ms / 1000)
    db = factory()
    try:
        job = db.get(Job, job_id)
        clip = db.get(Clip, job.clip_id) if job else None
        audio = db.get(AudioFile, clip.audio_id) if clip else None
        if job is None or clip is None or audio is None:
            if job is not None:
                _fail(job, "missing_audio", "找不到这段录音")
                db.commit()
            return
        started = time.monotonic()
        try:
            src = settings.data_dir / audio.rel_path
            wav_rel = f"audio/{audio.sha256[:2]}/{audio.sha256}.norm.wav"
            wav_path = settings.data_dir / wav_rel
            if not wav_path.exists():
                normalize_wav(src, wav_path)
                probed = probe_audio(wav_path)
                audio.normalized_rel_path = wav_rel
                if audio.duration_sec is None:
                    audio.duration_sec = probed.get("duration_sec")
            duration = audio.duration_sec or 1
            result = transcriber.transcribe_wav(wav_path)
            elapsed = time.monotonic() - started
            budget = max(60.0, float(duration) * 5.0)
            if elapsed > budget:
                _fail(job, "timeout", "识别超时，录音已保留，可以重试")
            else:
                apply_transcript_result(db, job, result.get("text") or "", result)
        except ModelNotInstalled as exc:
            _fail(job, exc.code, exc.message)
        except (AudioProcessError, TranscriptionError) as exc:
            _fail(job, exc.code, exc.message)
        except Exception:
            _fail(job, "transcribe_failed", "本地识别失败，录音已保留，可以重试")
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _fail(job: Job, code: str, message: str) -> None:
    job.status = "failed"
    job.error_code = code
    job.error_message = message[:300]
    job.finished_at = now_iso()
    job.updated_at = now_iso()


def worker_loop(factory, settings, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            count = process_available(factory, settings, stop, limit=1)
        except Exception:
            count = 0
        if count == 0:
            stop.wait(0.4)
