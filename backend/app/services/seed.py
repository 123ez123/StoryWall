from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.lexicon_data import DEFAULT_EMOTIONS, DEFAULT_NEGATIONS
from app.models import EmotionEntry, LexiconState, LexiconVersion, NegationEntry
from app.security import now_iso


def ensure_seed(db: Session) -> None:
    state = db.get(LexiconState, 1)
    if state is not None:
        return
    version = _insert_lexicon(db, DEFAULT_EMOTIONS, DEFAULT_NEGATIONS, "默认词典")
    db.add(LexiconState(id=1, current_version_id=version.id))
    db.flush()


def _insert_lexicon(db: Session, emotions: list[dict], negations: list[str], note: str) -> LexiconVersion:
    version = LexiconVersion(note=note, created_at=now_iso())
    db.add(version)
    db.flush()
    for index, emotion in enumerate(emotions, start=1):
        db.add(
            EmotionEntry(
                lexicon_version_id=version.id,
                key=emotion["key"],
                name=emotion["name"],
                color_light=emotion["color_light"],
                color_dark=emotion["color_dark"],
                priority=int(emotion["priority"]),
                sort_order=int(emotion.get("order", index)),
                keywords=list(emotion["keywords"]),
            )
        )
    for index, word in enumerate(negations):
        db.add(NegationEntry(lexicon_version_id=version.id, word=word, sort_order=index))
    db.flush()
    return version


def current_lexicon(db: Session) -> tuple[int, list[EmotionEntry], list[str]]:
    state = db.get(LexiconState, 1)
    if state is None:
        ensure_seed(db)
        state = db.get(LexiconState, 1)
    assert state is not None
    emotions = list(
        db.scalars(
            select(EmotionEntry)
            .where(EmotionEntry.lexicon_version_id == state.current_version_id)
            .order_by(EmotionEntry.sort_order)
        )
    )
    negations = list(
        db.scalars(
            select(NegationEntry.word)
            .where(NegationEntry.lexicon_version_id == state.current_version_id)
            .order_by(NegationEntry.sort_order)
        )
    )
    return state.current_version_id, emotions, negations
