from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.lexicon_data import DEFAULT_EMOTIONS, DEFAULT_NEGATIONS, FUNCTIONS, NEUTRAL, STATUSES
from app.models import (
    AudioFile,
    AudioRef,
    Card,
    CardCharacter,
    CardGroup,
    Character,
    Clip,
    Job,
    LexiconState,
    Note,
    Project,
    Snapshot,
    StructureVersion,
    Transcript,
)
from app.security import new_id, now_iso
from app.services.emotion import EmotionDef, first_sentence, suggest
from app.services.ordering import GAP, between, rebalance
from app.services.seed import _insert_lexicon, current_lexicon

IMPORTANCE_SIZE = {1: (220, 140), 2: (250, 164), 3: (280, 188), 4: (320, 220), 5: (380, 260)}


def touch_project(db: Session, project: Project) -> None:
    project.revision += 1
    project.updated_at = now_iso()


def get_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise AppError(404, "not_found", "没有这个电影项目")
    return project


def get_version(db: Session, version_id: str) -> StructureVersion:
    version = db.get(StructureVersion, version_id)
    if version is None:
        raise AppError(404, "not_found", "没有这个结构版本")
    return version


def get_card(db: Session, card_id: str) -> Card:
    card = db.get(Card, card_id)
    if card is None:
        raise AppError(404, "not_found", "没有这张卡片")
    return card


def ensure_editable(version: StructureVersion) -> None:
    if version.locked:
        raise AppError(423, "version_locked", "这个结构版本已锁定，只能查看、比较或复制")


def _conflict(message: str, current: dict) -> AppError:
    return AppError(409, "revision_conflict", message, {"current": current})


def active_cards(db: Session, version_id: str) -> list[Card]:
    rows = list(
        db.scalars(
            select(Card)
            .where(Card.version_id == version_id, Card.deleted_at.is_(None))
            .order_by(Card.sort_key, Card.created_at)
        )
    )
    return rows


def _place_for_new(index: int, importance: int = 3) -> tuple[float, float, float, float]:
    width, height = IMPORTANCE_SIZE.get(importance, IMPORTANCE_SIZE[3])
    column = (index - 1) % 5
    row = (index - 1) // 5
    return 48 + column * 320, 48 + row * 230, float(width), float(height)


def _characters(db: Session, card_id: str) -> list[str]:
    rows = db.execute(
        select(Character.name)
        .join(CardCharacter, CardCharacter.character_id == Character.id)
        .where(CardCharacter.card_id == card_id)
        .order_by(Character.name)
    ).all()
    return [row[0] for row in rows]


def card_brief(db: Session, card: Card, index: int | None = None) -> dict:
    return {
        "id": card.id,
        "version_id": card.version_id,
        "scene_key": card.scene_key,
        "sort_key": card.sort_key,
        "index": index,
        "script_no": card.script_no,
        "title": card.title,
        "logline": card.logline,
        "logline_source": card.logline_source,
        "emotion_key": card.emotion_key,
        "emotion_name": card.emotion_name or NEUTRAL["name"],
        "emotion_color_light": card.emotion_color_light or NEUTRAL["color_light"],
        "emotion_color_dark": card.emotion_color_dark or NEUTRAL["color_dark"],
        "emotion_source": card.emotion_source,
        "emotion_locked": card.emotion_locked,
        "emotion_ambiguous": card.emotion_ambiguous,
        "emotion_candidates": card.emotion_candidates or [],
        "emotion_hits": card.emotion_hits or [],
        "emotion_lexicon_version": card.emotion_lexicon_version,
        "dramatic_function": card.dramatic_function,
        "importance": card.importance,
        "status": card.status,
        "hidden": card.hidden,
        "deleted_at": card.deleted_at,
        "layout": {
            "x": card.layout_x,
            "y": card.layout_y,
            "w": card.layout_w,
            "h": card.layout_h,
            "group_id": card.group_id,
        },
        "revision": card.revision,
        "characters": _characters(db, card.id),
        "resolve": {
            "timeline_id": card.resolve_timeline_id,
            "clip_id": card.resolve_clip_id,
            "in_tc": card.resolve_in_tc,
            "out_tc": card.resolve_out_tc,
            "fps": card.resolve_fps,
            "marker_color": card.resolve_marker_color,
            "note": card.resolve_note,
            "external": card.resolve_external or {},
        },
        "updated_at": card.updated_at,
    }


def create_project(db: Session, name: str, description: str = "", project_id: str | None = None) -> dict:
    cleaned = (name or "").strip()
    if not cleaned or len(cleaned) > 200:
        raise AppError(400, "invalid_name", "请填写电影名称")
    project = Project(
        id=project_id or new_id(),
        name=cleaned,
        description=(description or "").strip(),
        revision=1,
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    db.add(project)
    db.flush()
    version = StructureVersion(
        id=new_id(),
        project_id=project.id,
        name="A 版",
        description="原始叙事顺序",
        locked=False,
        order_revision=1,
        layout_revision=1,
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    db.add(version)
    db.flush()
    card = _new_card(db, version, after=None, scene_key=None)
    db.flush()
    return {"project_id": project.id, "version_id": version.id, "card_id": card.id}


def update_project(db: Session, project_id: str, revision: int, name: str | None, description: str | None) -> dict:
    project = get_project(db, project_id)
    if project.revision != revision:
        raise _conflict("项目信息已经更新", {"id": project.id, "revision": project.revision, "name": project.name})
    if name is not None:
        cleaned = name.strip()
        if not cleaned:
            raise AppError(400, "invalid_name", "电影名称不能为空")
        project.name = cleaned
    if description is not None:
        project.description = description.strip()
    touch_project(db, project)
    return {"id": project.id, "name": project.name, "description": project.description, "revision": project.revision}


def _new_card(db: Session, version: StructureVersion, after: str | None, scene_key: str | None, **fields) -> Card:
    cards = active_cards(db, version.id)
    left = None
    right = None
    if after is None:
        right = cards[0].sort_key if cards else None
    else:
        found = False
        for index, card in enumerate(cards):
            if card.id == after:
                left = card.sort_key
                right = cards[index + 1].sort_key if index + 1 < len(cards) else None
                found = True
                break
        if not found:
            raise AppError(400, "bad_position", "插入位置不存在")
    key = between(left, right)
    if key is None:
        ordered = [card.sort_key for card in cards]
        new_keys = rebalance(ordered)
        for card, sort_key in zip(cards, new_keys):
            card.sort_key = sort_key
        db.flush()
        return _new_card(db, version, after, scene_key, **fields)
    importance = int(fields.get("importance") or 3)
    x, y, width, height = _place_for_new(len(cards) + 1, importance)
    card = Card(
        id=fields.get("id") or new_id(),
        version_id=version.id,
        scene_key=scene_key or new_id(),
        sort_key=key,
        script_no=fields.get("script_no") or "",
        title=fields.get("title") or "",
        logline=fields.get("logline") or "",
        logline_source=fields.get("logline_source") or "auto",
        dramatic_function=fields.get("dramatic_function") or "normal",
        importance=importance,
        status=fields.get("status") or "draft",
        layout_x=fields.get("layout_x", x),
        layout_y=fields.get("layout_y", y),
        layout_w=fields.get("layout_w", width),
        layout_h=fields.get("layout_h", height),
        revision=1,
        created_at=now_iso(),
        updated_at=now_iso(),
        emotion_name=NEUTRAL["name"],
        emotion_color_light=NEUTRAL["color_light"],
        emotion_color_dark=NEUTRAL["color_dark"],
    )
    _validate_card_enums(card)
    db.add(card)
    version.order_revision += 1
    version.updated_at = now_iso()
    return card


def create_card(db: Session, version_id: str, after_card_id: str | None, card_id: str | None = None, order_revision: int | None = None) -> Card:
    version = get_version(db, version_id)
    ensure_editable(version)
    if order_revision is not None and version.order_revision != order_revision:
        raise _conflict("叙事顺序已经变化", {"order_revision": version.order_revision})
    _before_edit(db, version, "edit")
    if card_id and db.get(Card, card_id):
        return db.get(Card, card_id)
    project = get_project(db, version.project_id)
    card = _new_card(db, version, after_card_id, None, id=card_id)
    touch_project(db, project)
    db.flush()
    return card


def advance_card(db: Session, version_id: str, from_card_id: str, order_revision: int) -> Card:
    version = get_version(db, version_id)
    ensure_editable(version)
    card = get_card(db, from_card_id)
    if card.version_id != version.id or card.deleted_at is not None:
        raise AppError(400, "bad_card", "不能从这张卡片进入下一场")
    if version.order_revision != order_revision:
        raise _conflict("叙事顺序已经变化", {"order_revision": version.order_revision})
    if _card_empty(db, card):
        raise AppError(400, "empty_card", "本场还是空的")
    return create_card(db, version_id, from_card_id, None, order_revision)


def _card_empty(db: Session, card: Card) -> bool:
    if (card.title or "").strip() or (card.logline or "").strip():
        return False
    text = db.scalar(select(func.count(Transcript.id)).where(Transcript.card_id == card.id, Transcript.text != ""))
    if text:
        return False
    notes = db.scalar(select(func.count(Note.id)).where(Note.card_id == card.id, Note.text != ""))
    if notes:
        return False
    clips = db.scalar(select(func.count(Clip.id)).where(Clip.card_id == card.id))
    return not clips


def update_card(db: Session, card_id: str, revision: int, payload: dict) -> Card:
    card = get_card(db, card_id)
    version = get_version(db, card.version_id)
    ensure_editable(version)
    if card.revision != revision:
        raise _conflict("这张卡片已经有更新", card_brief(db, card, _index_of(db, card)))
    _before_edit(db, version, "edit")
    if "title" in payload:
        card.title = str(payload["title"] or "")[:200]
    if "script_no" in payload:
        card.script_no = str(payload["script_no"] or "")[:40]
    if "logline" in payload:
        card.logline = str(payload["logline"] or "")
        card.logline_source = "manual"
    if "dramatic_function" in payload:
        card.dramatic_function = str(payload["dramatic_function"])
    if "importance" in payload:
        card.importance = int(payload["importance"])
        width, height = IMPORTANCE_SIZE.get(card.importance, IMPORTANCE_SIZE[3])
        card.layout_w = float(width)
        card.layout_h = float(height)
    if "status" in payload:
        card.status = str(payload["status"])
    if "characters" in payload:
        _set_characters(db, version.project_id, card, list(payload["characters"] or []))
    if "emotion_key" in payload:
        _set_manual_emotion(db, card, str(payload["emotion_key"] or ""))
    if "resolve" in payload and isinstance(payload["resolve"], dict):
        resolve = payload["resolve"]
        for src, dest in (
            ("timeline_id", "resolve_timeline_id"),
            ("clip_id", "resolve_clip_id"),
            ("in_tc", "resolve_in_tc"),
            ("out_tc", "resolve_out_tc"),
            ("fps", "resolve_fps"),
            ("marker_color", "resolve_marker_color"),
            ("note", "resolve_note"),
        ):
            if src in resolve:
                setattr(card, dest, str(resolve[src] or "")[:200])
        if "external" in resolve and isinstance(resolve["external"], dict):
            card.resolve_external = resolve["external"]
    _validate_card_enums(card)
    card.revision += 1
    card.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    db.flush()
    return card


def _validate_card_enums(card: Card) -> None:
    if card.dramatic_function not in FUNCTIONS:
        raise AppError(400, "bad_function", "戏剧功能不在可选范围内")
    if card.status not in STATUSES:
        raise AppError(400, "bad_status", "卡片状态不在可选范围内")
    if card.importance < 1 or card.importance > 5:
        raise AppError(400, "bad_importance", "重要程度是 1 到 5")


def _set_characters(db: Session, project_id: str, card: Card, names: list[str]) -> None:
    cleaned: list[str] = []
    for name in names:
        text = str(name).strip()
        if text and text not in cleaned and len(text) <= 80:
            cleaned.append(text)
    db.query(CardCharacter).filter(CardCharacter.card_id == card.id).delete()
    for name in cleaned:
        character = db.scalar(select(Character).where(Character.project_id == project_id, Character.name == name))
        if character is None:
            character = Character(id=new_id(), project_id=project_id, name=name)
            db.add(character)
            db.flush()
        db.add(CardCharacter(card_id=card.id, character_id=character.id))


def _set_manual_emotion(db: Session, card: Card, key: str) -> None:
    if key == "":
        card.emotion_key = ""
        card.emotion_name = NEUTRAL["name"]
        card.emotion_color_light = NEUTRAL["color_light"]
        card.emotion_color_dark = NEUTRAL["color_dark"]
    else:
        _version, emotions, _neg = current_lexicon(db)
        match = next((item for item in emotions if item.key == key), None)
        if match is None:
            raise AppError(400, "bad_emotion", "没有这个情绪类别")
        card.emotion_key = match.key
        card.emotion_name = match.name
        card.emotion_color_light = match.color_light
        card.emotion_color_dark = match.color_dark
    card.emotion_source = "manual"
    card.emotion_locked = True
    card.emotion_ambiguous = False


def unlock_emotion(db: Session, card_id: str, revision: int) -> Card:
    card = get_card(db, card_id)
    version = get_version(db, card.version_id)
    ensure_editable(version)
    if card.revision != revision:
        raise _conflict("这张卡片已经有更新", card_brief(db, card, _index_of(db, card)))
    card.emotion_locked = False
    card.emotion_source = "auto"
    _apply_auto_emotion(db, card)
    card.revision += 1
    card.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    return card


def edit_transcript(db: Session, card_id: str, transcript_id: str, revision: int, text: str) -> Card:
    card = get_card(db, card_id)
    version = get_version(db, card.version_id)
    ensure_editable(version)
    if card.revision != revision:
        raise _conflict("这张卡片已经有更新", card_brief(db, card, _index_of(db, card)))
    row = db.get(Transcript, transcript_id)
    if row is None or row.card_id != card.id:
        raise AppError(404, "not_found", "没有这条转写")
    _before_edit(db, version, "edit")
    row.text = text or ""
    row.manually_edited = True
    row.updated_at = now_iso()
    _refresh_derived_text(db, card)
    card.revision += 1
    card.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    return card


def add_note(db: Session, card_id: str, revision: int, text: str, source: str = "typed", clip_id: str | None = None) -> Note:
    card = get_card(db, card_id)
    version = get_version(db, card.version_id)
    ensure_editable(version)
    if card.revision != revision:
        raise _conflict("这张卡片已经有更新", card_brief(db, card, _index_of(db, card)))
    if source not in {"typed", "voice"}:
        raise AppError(400, "bad_source", "备注来源只能是打字或语音")
    note = Note(id=new_id(), card_id=card.id, text=text or "", source=source, clip_id=clip_id, created_at=now_iso())
    db.add(note)
    card.revision += 1
    card.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    db.flush()
    return note


def delete_note(db: Session, note_id: str, revision: int) -> Card:
    note = db.get(Note, note_id)
    if note is None:
        raise AppError(404, "not_found", "没有这条备注")
    card = get_card(db, note.card_id)
    version = get_version(db, card.version_id)
    ensure_editable(version)
    if card.revision != revision:
        raise _conflict("这张卡片已经有更新", card_brief(db, card, _index_of(db, card)))
    db.delete(note)
    card.revision += 1
    card.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    return card


def reorder_card(db: Session, version_id: str, card_id: str, after_card_id: str | None, order_revision: int) -> None:
    version = get_version(db, version_id)
    ensure_editable(version)
    if version.order_revision != order_revision:
        raise _conflict("叙事顺序已经变化", {"order_revision": version.order_revision})
    card = get_card(db, card_id)
    if card.version_id != version.id or card.deleted_at is not None:
        raise AppError(400, "bad_card", "不能给这张卡片排序")
    _before_edit(db, version, "edit")
    cards = [item for item in active_cards(db, version.id) if item.id != card.id]
    left = None
    right = None
    if after_card_id is None:
        right = cards[0].sort_key if cards else None
    else:
        found = False
        for index, item in enumerate(cards):
            if item.id == after_card_id:
                left = item.sort_key
                right = cards[index + 1].sort_key if index + 1 < len(cards) else None
                found = True
                break
        if not found:
            raise AppError(400, "bad_position", "排序位置不存在")
    key = between(left, right)
    if key is None:
        sequence = cards.copy()
        insert_at = 0 if after_card_id is None else next(i for i, item in enumerate(sequence) if item.id == after_card_id) + 1
        sequence.insert(insert_at, card)
        for item, sort_key in zip(sequence, rebalance([0] * len(sequence))):
            item.sort_key = sort_key
    else:
        card.sort_key = key
    version.order_revision += 1
    version.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))


def save_layout(db: Session, version_id: str, layout_revision: int, items: list[dict], groups: list[dict] | None = None) -> int:
    version = get_version(db, version_id)
    ensure_editable(version)
    if version.layout_revision != layout_revision:
        raise _conflict("画布布局已经变化", {"layout_revision": version.layout_revision})
    _before_edit(db, version, "edit")
    for item in items:
        card = get_card(db, item["id"])
        if card.version_id != version.id:
            raise AppError(400, "bad_card", "卡片不属于这个版本")
        card.layout_x = float(item["x"])
        card.layout_y = float(item["y"])
        card.layout_w = min(720.0, max(160.0, float(item["w"])))
        card.layout_h = min(560.0, max(110.0, float(item["h"])))
        if "group_id" in item:
            card.group_id = item["group_id"] or None
        card.updated_at = now_iso()
    for group in groups or []:
        row = db.get(CardGroup, group["id"])
        if row is None or row.version_id != version.id:
            raise AppError(400, "bad_group", "分组不存在")
        row.x = float(group["x"])
        row.y = float(group["y"])
        row.w = float(group["w"])
        row.h = float(group["h"])
        if "name" in group:
            row.name = str(group["name"] or "分组")[:120]
        row.revision += 1
    version.layout_revision += 1
    version.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    return version.layout_revision


def set_hidden(db: Session, card_id: str, revision: int, hidden: bool) -> Card:
    card = get_card(db, card_id)
    version = get_version(db, card.version_id)
    ensure_editable(version)
    if card.revision != revision:
        raise _conflict("这张卡片已经有更新", card_brief(db, card, _index_of(db, card)))
    _before_edit(db, version, "edit")
    card.hidden = hidden
    card.revision += 1
    card.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    return card


def trash_card(db: Session, card_id: str, revision: int, order_revision: int) -> Card:
    card = get_card(db, card_id)
    version = get_version(db, card.version_id)
    ensure_editable(version)
    if card.deleted_at is not None:
        return card
    if card.revision != revision or version.order_revision != order_revision:
        raise _conflict("卡片或顺序已经变化", card_brief(db, card, _index_of(db, card)))
    _before_edit(db, version, "edit")
    cards = active_cards(db, version.id)
    left_id = None
    right_id = None
    for index, item in enumerate(cards):
        if item.id == card.id:
            left_id = cards[index - 1].id if index > 0 else None
            right_id = cards[index + 1].id if index + 1 < len(cards) else None
            break
    card.trash_left_id = left_id
    card.trash_right_id = right_id
    card.trash_sort_key = card.sort_key
    card.deleted_at = now_iso()
    card.sort_key = -abs(card.sort_key) - GAP
    card.revision += 1
    card.updated_at = now_iso()
    version.order_revision += 1
    version.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    return card


def restore_card(db: Session, card_id: str, order_revision: int) -> Card:
    card = get_card(db, card_id)
    version = get_version(db, card.version_id)
    ensure_editable(version)
    if card.deleted_at is None:
        return card
    if version.order_revision != order_revision:
        raise _conflict("叙事顺序已经变化", {"order_revision": version.order_revision})
    _before_edit(db, version, "edit")
    cards = active_cards(db, version.id)
    ids = [item.id for item in cards]
    left = card.trash_left_id if card.trash_left_id in ids else None
    right = card.trash_right_id if card.trash_right_id in ids else None
    after = None
    place_before = False
    if left and right:
        left_index = ids.index(left)
        if left_index + 1 < len(ids) and ids[left_index + 1] == right:
            after = left
        elif left:
            after = left
    elif left:
        after = left
    elif right:
        place_before = True
    if place_before and right:
        right_index = ids.index(right)
        after = ids[right_index - 1] if right_index > 0 else None
        if right_index == 0:
            after = None
            key = between(None, cards[0].sort_key if cards else None)
            if key is None:
                cards.insert(0, card)
                for item, sort_key in zip(cards, rebalance([0] * len(cards))):
                    item.sort_key = sort_key
            else:
                card.sort_key = key
            _finish_restore(db, version, card)
            return card
    if after is None and not place_before and cards and not left and not right:
        after = cards[-1].id
    if after is None and cards and left is None and right is None:
        after = cards[-1].id
    left_key = None
    right_key = None
    if after is None:
        right_key = cards[0].sort_key if cards else None
    else:
        for index, item in enumerate(cards):
            if item.id == after:
                left_key = item.sort_key
                right_key = cards[index + 1].sort_key if index + 1 < len(cards) else None
                break
    key = between(left_key, right_key)
    if key is None:
        sequence = cards.copy()
        insert_at = 0 if after is None else ids.index(after) + 1
        sequence.insert(insert_at, card)
        for item, sort_key in zip(sequence, rebalance([0] * len(sequence))):
            item.sort_key = sort_key
    else:
        card.sort_key = key
    _finish_restore(db, version, card)
    return card


def _finish_restore(db: Session, version: StructureVersion, card: Card) -> None:
    card.deleted_at = None
    card.trash_left_id = None
    card.trash_right_id = None
    card.revision += 1
    card.updated_at = now_iso()
    version.order_revision += 1
    version.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))


def purge_card(db: Session, card_id: str, confirm: bool, settings) -> dict:
    if not confirm:
        raise AppError(400, "confirm_required", "永久删除需要确认")
    card = get_card(db, card_id)
    version = get_version(db, card.version_id)
    ensure_editable(version)
    if card.deleted_at is None:
        raise AppError(400, "not_in_trash", "只有回收站里的卡片可以永久删除")
    _before_edit(db, version, "edit")
    kept_audio = []
    clips = list(db.scalars(select(Clip).where(Clip.card_id == card.id)))
    clip_ids = [clip.id for clip in clips]
    for clip in clips:
        _drop_ref(db, clip.audio_id, "clip", clip.id)
        remaining = db.scalar(select(func.count(AudioRef.id)).where(AudioRef.audio_id == clip.audio_id))
        if remaining:
            kept_audio.append(clip.audio_id)
    if clip_ids:
        db.query(Job).filter(Job.clip_id.in_(clip_ids)).delete(synchronize_session=False)
        db.query(Clip).filter(Clip.id.in_(clip_ids)).delete(synchronize_session=False)
    db.query(Transcript).filter(Transcript.card_id == card.id).delete(synchronize_session=False)
    db.query(Note).filter(Note.card_id == card.id).delete(synchronize_session=False)
    db.query(CardCharacter).filter(CardCharacter.card_id == card.id).delete(synchronize_session=False)
    db.flush()
    db.delete(card)
    removed = gc_audio(db, settings)
    version.order_revision += 1
    touch_project(db, get_project(db, version.project_id))
    return {"purged": card_id, "audio_still_used": kept_audio, "audio_removed": removed}


def copy_card(db: Session, card_id: str, order_revision: int) -> Card:
    source = get_card(db, card_id)
    version = get_version(db, source.version_id)
    ensure_editable(version)
    if version.order_revision != order_revision:
        raise _conflict("叙事顺序已经变化", {"order_revision": version.order_revision})
    _before_edit(db, version, "edit")
    project = get_project(db, version.project_id)
    clone = _new_card(
        db,
        version,
        source.id if source.deleted_at is None else None,
        None,
        title=source.title,
        script_no=source.script_no,
        logline=source.logline,
        logline_source=source.logline_source,
        dramatic_function=source.dramatic_function,
        importance=source.importance,
        status=source.status,
        layout_x=source.layout_x + 28,
        layout_y=source.layout_y + 28,
        layout_w=source.layout_w,
        layout_h=source.layout_h,
    )
    clone.hidden = source.hidden
    clone.emotion_key = source.emotion_key
    clone.emotion_name = source.emotion_name
    clone.emotion_color_light = source.emotion_color_light
    clone.emotion_color_dark = source.emotion_color_dark
    clone.emotion_source = source.emotion_source
    clone.emotion_locked = source.emotion_locked
    clone.emotion_ambiguous = source.emotion_ambiguous
    clone.emotion_candidates = list(source.emotion_candidates or [])
    clone.emotion_hits = list(source.emotion_hits or [])
    clone.emotion_lexicon_version = source.emotion_lexicon_version
    _set_characters(db, project.id, clone, _characters(db, source.id))
    clip_map: dict[str, str] = {}
    for clip in db.scalars(select(Clip).where(Clip.card_id == source.id)):
        new_clip = Clip(
            id=new_id(),
            audio_id=clip.audio_id,
            card_id=clone.id,
            version_id=version.id,
            project_id=project.id,
            mode=clip.mode,
            base_revision=1,
            sha256=clip.sha256,
            mime=clip.mime,
            size_bytes=clip.size_bytes,
            duration_sec=clip.duration_sec,
            state=clip.state,
            created_at=now_iso(),
        )
        db.add(new_clip)
        clip_map[clip.id] = new_clip.id
        _add_ref(db, clip.audio_id, "clip", new_clip.id)
    for row in db.scalars(select(Transcript).where(Transcript.card_id == source.id)):
        db.add(
            Transcript(
                id=new_id(),
                card_id=clone.id,
                clip_id=clip_map.get(row.clip_id) if row.clip_id else None,
                text=row.text,
                manually_edited=row.manually_edited,
                historical=row.historical,
                order_index=row.order_index,
                stitch_warning=row.stitch_warning,
                meta=dict(row.meta or {}),
                created_at=now_iso(),
                updated_at=now_iso(),
            )
        )
    for note in db.scalars(select(Note).where(Note.card_id == source.id)):
        db.add(Note(id=new_id(), card_id=clone.id, text=note.text, source=note.source, clip_id=clip_map.get(note.clip_id) if note.clip_id else None, created_at=now_iso()))
    touch_project(db, project)
    db.flush()
    return clone


def batch_update(db: Session, version_id: str, body: dict) -> dict:
    version = get_version(db, version_id)
    ensure_editable(version)
    if version.order_revision != int(body["order_revision"]):
        raise _conflict("叙事顺序已经变化", {"order_revision": version.order_revision})
    op = body.get("op")
    rows = body.get("cards") or []
    if not rows:
        raise AppError(400, "empty_batch", "没有选中卡片")
    loaded: list[Card] = []
    for item in rows:
        card = get_card(db, item["id"])
        if card.version_id != version.id:
            raise AppError(400, "bad_card", "卡片不属于这个版本")
        if card.revision != int(item["revision"]):
            raise _conflict("有卡片已经更新，这一批没有写入", card_brief(db, card, _index_of(db, card)))
        loaded.append(card)
    _before_edit(db, version, "before_batch")
    if op == "set_fields":
        shared = dict(body.get("fields") or {})
        for card in loaded:
            update_card(db, card.id, card.revision, shared)
    elif op == "set_each":
        by_id = {item["id"]: item.get("fields") or {} for item in rows}
        for card in loaded:
            update_card(db, card.id, card.revision, dict(by_id.get(card.id) or {}))
    elif op == "hide":
        for card in loaded:
            set_hidden(db, card.id, card.revision, True)
    elif op == "unhide":
        for card in loaded:
            set_hidden(db, card.id, card.revision, False)
    elif op == "trash":
        for card in loaded:
            if card.deleted_at is None:
                trash_card(db, card.id, card.revision, version.order_revision)
    elif op == "restore":
        for card in reversed(loaded):
            if card.deleted_at is not None:
                restore_card(db, card.id, version.order_revision)
    else:
        raise AppError(400, "bad_batch", "不支持的批量操作")
    return {
        "ok": True,
        "count": len(loaded),
        "order_revision": version.order_revision,
        "cards": [{"id": card.id, "revision": card.revision} for card in loaded],
    }


def create_group(db: Session, version_id: str, name: str, x: float, y: float, w: float, h: float, layout_revision: int) -> CardGroup:
    version = get_version(db, version_id)
    ensure_editable(version)
    if version.layout_revision != layout_revision:
        raise _conflict("画布布局已经变化", {"layout_revision": version.layout_revision})
    group = CardGroup(id=new_id(), version_id=version.id, name=(name or "分组")[:120], x=x, y=y, w=w, h=h, revision=1)
    db.add(group)
    version.layout_revision += 1
    version.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    db.flush()
    return group


def delete_group(db: Session, group_id: str, layout_revision: int) -> None:
    group = db.get(CardGroup, group_id)
    if group is None:
        raise AppError(404, "not_found", "没有这个分组")
    version = get_version(db, group.version_id)
    ensure_editable(version)
    if version.layout_revision != layout_revision:
        raise _conflict("画布布局已经变化", {"layout_revision": version.layout_revision})
    for card in db.scalars(select(Card).where(Card.group_id == group.id)):
        card.group_id = None
    db.delete(group)
    version.layout_revision += 1
    touch_project(db, get_project(db, version.project_id))


def copy_version(db: Session, project_id: str, source_id: str, name: str, description: str = "") -> StructureVersion:
    project = get_project(db, project_id)
    source = get_version(db, source_id)
    if source.project_id != project.id:
        raise AppError(400, "bad_version", "版本不属于这个项目")
    _before_edit(db, source, "before_copy")
    version = StructureVersion(
        id=new_id(),
        project_id=project.id,
        name=(name or "副本").strip()[:120],
        description=(description or "").strip(),
        locked=False,
        order_revision=1,
        layout_revision=1,
        copied_from_id=source.id,
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    db.add(version)
    db.flush()
    _copy_version_content(db, source, version)
    touch_project(db, project)
    return version


def _copy_version_content(db: Session, source: StructureVersion, version: StructureVersion) -> None:
    group_map: dict[str, str] = {}
    for group in db.scalars(select(CardGroup).where(CardGroup.version_id == source.id)):
        gid = new_id()
        group_map[group.id] = gid
        db.add(CardGroup(id=gid, version_id=version.id, name=group.name, x=group.x, y=group.y, w=group.w, h=group.h, revision=1))
    for card in db.scalars(select(Card).where(Card.version_id == source.id)):
        clone = Card(
            id=new_id(),
            version_id=version.id,
            scene_key=card.scene_key,
            sort_key=card.sort_key,
            script_no=card.script_no,
            title=card.title,
            logline=card.logline,
            logline_source=card.logline_source,
            emotion_key=card.emotion_key,
            emotion_name=card.emotion_name,
            emotion_color_light=card.emotion_color_light,
            emotion_color_dark=card.emotion_color_dark,
            emotion_source=card.emotion_source,
            emotion_locked=card.emotion_locked,
            emotion_ambiguous=card.emotion_ambiguous,
            emotion_candidates=list(card.emotion_candidates or []),
            emotion_hits=list(card.emotion_hits or []),
            emotion_lexicon_version=card.emotion_lexicon_version,
            dramatic_function=card.dramatic_function,
            importance=card.importance,
            status=card.status,
            hidden=card.hidden,
            deleted_at=card.deleted_at,
            trash_left_id=None,
            trash_right_id=None,
            trash_sort_key=card.trash_sort_key,
            layout_x=card.layout_x,
            layout_y=card.layout_y,
            layout_w=card.layout_w,
            layout_h=card.layout_h,
            group_id=group_map.get(card.group_id) if card.group_id else None,
            revision=1,
            created_at=now_iso(),
            updated_at=now_iso(),
            resolve_timeline_id=card.resolve_timeline_id,
            resolve_clip_id=card.resolve_clip_id,
            resolve_in_tc=card.resolve_in_tc,
            resolve_out_tc=card.resolve_out_tc,
            resolve_fps=card.resolve_fps,
            resolve_marker_color=card.resolve_marker_color,
            resolve_note=card.resolve_note,
            resolve_external=dict(card.resolve_external or {}),
        )
        db.add(clone)
        db.flush()
        _set_characters(db, version.project_id, clone, _characters(db, card.id))
        clip_map: dict[str, str] = {}
        for clip in db.scalars(select(Clip).where(Clip.card_id == card.id)):
            new_clip_id = new_id()
            clip_map[clip.id] = new_clip_id
            db.add(
                Clip(
                    id=new_clip_id,
                    audio_id=clip.audio_id,
                    card_id=clone.id,
                    version_id=version.id,
                    project_id=version.project_id,
                    mode=clip.mode,
                    base_revision=clip.base_revision,
                    sha256=clip.sha256,
                    mime=clip.mime,
                    size_bytes=clip.size_bytes,
                    duration_sec=clip.duration_sec,
                    state=clip.state,
                    created_at=now_iso(),
                    trashed_at=clip.trashed_at,
                )
            )
            _add_ref(db, clip.audio_id, "clip", new_clip_id)
        for row in db.scalars(select(Transcript).where(Transcript.card_id == card.id)):
            db.add(
                Transcript(
                    id=new_id(),
                    card_id=clone.id,
                    clip_id=clip_map.get(row.clip_id) if row.clip_id else None,
                    text=row.text,
                    manually_edited=row.manually_edited,
                    historical=row.historical,
                    order_index=row.order_index,
                    stitch_warning=row.stitch_warning,
                    meta=dict(row.meta or {}),
                    created_at=now_iso(),
                    updated_at=now_iso(),
                )
            )
        for note in db.scalars(select(Note).where(Note.card_id == card.id)):
            db.add(
                Note(
                    id=new_id(),
                    card_id=clone.id,
                    text=note.text,
                    source=note.source,
                    clip_id=clip_map.get(note.clip_id) if note.clip_id else None,
                    created_at=now_iso(),
                )
            )
    db.flush()


def set_version_meta(db: Session, version_id: str, name: str | None, description: str | None, locked: bool | None) -> StructureVersion:
    version = get_version(db, version_id)
    if name is not None:
        cleaned = name.strip()
        if not cleaned:
            raise AppError(400, "invalid_name", "版本名称不能为空")
        version.name = cleaned[:120]
    if description is not None:
        version.description = description
    if locked is not None:
        version.locked = bool(locked)
    version.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    return version


def _before_edit(db: Session, version: StructureVersion, reason: str) -> None:
    now = datetime.now(timezone.utc)
    forced = reason in {"before_batch", "before_lexicon", "before_copy"}
    daily = version.last_daily_snapshot_on != now.date().isoformat()
    last = None
    if version.last_auto_snapshot_at:
        last = datetime.fromisoformat(version.last_auto_snapshot_at)
    stale = last is None or now - last >= timedelta(minutes=30)
    if forced or daily or stale:
        create_snapshot(db, version.id, kind="auto", note=reason, _nested=True)
        version.last_auto_snapshot_at = now.isoformat()
        version.last_daily_snapshot_on = now.date().isoformat()


def create_snapshot(db: Session, version_id: str, kind: str, note: str, _nested: bool = False) -> Snapshot:
    version = get_version(db, version_id)
    payload = _version_payload(db, version)
    snap = Snapshot(
        id=new_id(),
        project_id=version.project_id,
        version_id=version.id,
        name=f"{version.name} {now_iso()[5:16].replace('T', ' ')}",
        note=note or "",
        kind=kind,
        payload=payload,
        created_at=now_iso(),
    )
    db.add(snap)
    db.flush()
    for audio_id in payload.get("audio_ids") or []:
        _add_ref(db, audio_id, "snapshot", snap.id)
    if not _nested:
        touch_project(db, get_project(db, version.project_id))
    return snap


def _version_payload(db: Session, version: StructureVersion) -> dict:
    groups = [
        {"id": group.id, "name": group.name, "x": group.x, "y": group.y, "w": group.w, "h": group.h}
        for group in db.scalars(select(CardGroup).where(CardGroup.version_id == version.id))
    ]
    cards_out = []
    audio_ids: set[str] = set()
    for card in db.scalars(select(Card).where(Card.version_id == version.id)):
        clips = []
        for clip in db.scalars(select(Clip).where(Clip.card_id == card.id)):
            audio_ids.add(clip.audio_id)
            clips.append(
                {
                    "audio_id": clip.audio_id,
                    "sha256": clip.sha256,
                    "mode": clip.mode,
                    "state": clip.state,
                    "mime": clip.mime,
                    "size_bytes": clip.size_bytes,
                    "duration_sec": clip.duration_sec,
                    "base_revision": clip.base_revision,
                }
            )
        transcripts = [
            {
                "text": row.text,
                "manually_edited": row.manually_edited,
                "historical": row.historical,
                "order_index": row.order_index,
                "stitch_warning": row.stitch_warning,
                "meta": row.meta or {},
                "clip_sha": next((clip["sha256"] for clip in clips if False), None),
            }
            for row in db.scalars(select(Transcript).where(Transcript.card_id == card.id))
        ]
        notes = [
            {"text": note.text, "source": note.source}
            for note in db.scalars(select(Note).where(Note.card_id == card.id))
        ]
        data = card_brief(db, card)
        data["transcripts"] = transcripts
        data["notes"] = notes
        data["clips"] = clips
        data["sort_key"] = card.sort_key
        data["deleted_at"] = card.deleted_at
        cards_out.append(data)
    return {
        "schema": 1,
        "version": {"name": version.name, "description": version.description},
        "groups": groups,
        "cards": cards_out,
        "audio_ids": sorted(audio_ids),
    }


def restore_snapshot(db: Session, snapshot_id: str, name: str | None) -> StructureVersion:
    snap = db.get(Snapshot, snapshot_id)
    if snap is None:
        raise AppError(404, "not_found", "没有这份快照")
    project = get_project(db, snap.project_id)
    payload = snap.payload
    version = StructureVersion(
        id=new_id(),
        project_id=project.id,
        name=(name or f"{payload['version']['name']}（恢复自 {snap.created_at[5:16].replace('T', ' ')}）")[:120],
        description=f"由快照恢复，不覆盖原版本。{snap.note or ''}"[:500],
        locked=False,
        order_revision=1,
        layout_revision=1,
        restored_from_snapshot_id=snap.id,
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    db.add(version)
    db.flush()
    group_map: dict[str, str] = {}
    for group in payload.get("groups") or []:
        gid = new_id()
        group_map[group["id"]] = gid
        db.add(CardGroup(id=gid, version_id=version.id, name=group["name"], x=group["x"], y=group["y"], w=group["w"], h=group["h"], revision=1))
    for raw in payload.get("cards") or []:
        card = Card(
            id=new_id(),
            version_id=version.id,
            scene_key=raw["scene_key"],
            sort_key=int(raw["sort_key"]),
            script_no=raw.get("script_no") or "",
            title=raw.get("title") or "",
            logline=raw.get("logline") or "",
            logline_source=raw.get("logline_source") or "auto",
            emotion_key=raw.get("emotion_key") or "",
            emotion_name=raw.get("emotion_name") or NEUTRAL["name"],
            emotion_color_light=raw.get("emotion_color_light") or NEUTRAL["color_light"],
            emotion_color_dark=raw.get("emotion_color_dark") or NEUTRAL["color_dark"],
            emotion_source=raw.get("emotion_source") or "auto",
            emotion_locked=bool(raw.get("emotion_locked")),
            emotion_ambiguous=bool(raw.get("emotion_ambiguous")),
            emotion_candidates=list(raw.get("emotion_candidates") or []),
            emotion_hits=list(raw.get("emotion_hits") or []),
            emotion_lexicon_version=raw.get("emotion_lexicon_version"),
            dramatic_function=raw.get("dramatic_function") or "normal",
            importance=int(raw.get("importance") or 3),
            status=raw.get("status") or "draft",
            hidden=bool(raw.get("hidden")),
            deleted_at=raw.get("deleted_at"),
            layout_x=float(raw.get("layout", {}).get("x") or 0),
            layout_y=float(raw.get("layout", {}).get("y") or 0),
            layout_w=float(raw.get("layout", {}).get("w") or 280),
            layout_h=float(raw.get("layout", {}).get("h") or 188),
            group_id=group_map.get((raw.get("layout") or {}).get("group_id")),
            revision=1,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        resolve = raw.get("resolve") or {}
        card.resolve_timeline_id = resolve.get("timeline_id") or ""
        card.resolve_clip_id = resolve.get("clip_id") or ""
        card.resolve_in_tc = resolve.get("in_tc") or ""
        card.resolve_out_tc = resolve.get("out_tc") or ""
        card.resolve_fps = resolve.get("fps") or ""
        card.resolve_marker_color = resolve.get("marker_color") or ""
        card.resolve_note = resolve.get("note") or ""
        card.resolve_external = resolve.get("external") or {}
        db.add(card)
        db.flush()
        _set_characters(db, project.id, card, list(raw.get("characters") or []))
        for clip in raw.get("clips") or []:
            audio = db.get(AudioFile, clip["audio_id"])
            if audio is None:
                audio = db.scalar(select(AudioFile).where(AudioFile.sha256 == clip["sha256"]))
            if audio is None:
                raise AppError(409, "missing_audio", "快照引用的录音已经不在库里，已停止恢复")
            new_clip = Clip(
                id=new_id(),
                audio_id=audio.id,
                card_id=card.id,
                version_id=version.id,
                project_id=project.id,
                mode=clip.get("mode") or "append",
                base_revision=1,
                sha256=audio.sha256,
                mime=clip.get("mime") or audio.mime,
                size_bytes=int(clip.get("size_bytes") or audio.size_bytes),
                duration_sec=clip.get("duration_sec"),
                state=clip.get("state") or "active",
                created_at=now_iso(),
            )
            db.add(new_clip)
            _add_ref(db, audio.id, "clip", new_clip.id)
        for row in raw.get("transcripts") or []:
            db.add(
                Transcript(
                    id=new_id(),
                    card_id=card.id,
                    text=row.get("text") or "",
                    manually_edited=bool(row.get("manually_edited")),
                    historical=bool(row.get("historical")),
                    order_index=int(row.get("order_index") or 0),
                    stitch_warning=bool(row.get("stitch_warning")),
                    meta=row.get("meta") or {},
                    created_at=now_iso(),
                    updated_at=now_iso(),
                )
            )
        for note in raw.get("notes") or []:
            db.add(Note(id=new_id(), card_id=card.id, text=note.get("text") or "", source=note.get("source") or "typed", created_at=now_iso()))
    touch_project(db, project)
    return version


def prune_auto_snapshots(db: Session, settings, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    autos = list(db.scalars(select(Snapshot).where(Snapshot.kind == "auto")))
    keep: set[str] = set()
    older: list[Snapshot] = []
    for snap in autos:
        created = datetime.fromisoformat(snap.created_at)
        if now - created <= timedelta(days=30):
            keep.add(snap.id)
        else:
            older.append(snap)
    weekly: dict[str, Snapshot] = {}
    for snap in older:
        created = datetime.fromisoformat(snap.created_at)
        week = created.strftime("%G-W%V")
        current = weekly.get(week)
        if current is None or snap.created_at > current.created_at:
            weekly[week] = snap
    keep.update(item.id for item in weekly.values())
    removed = 0
    for snap in autos:
        if snap.id in keep:
            continue
        db.query(AudioRef).filter(AudioRef.ref_type == "snapshot", AudioRef.ref_id == snap.id).delete()
        db.delete(snap)
        removed += 1
    if removed:
        gc_audio(db, settings)
    return removed


def preview_emotion(db: Session, version_id: str) -> dict:
    version = get_version(db, version_id)
    lexicon_id, emotions, negations = current_lexicon(db)
    change = 0
    skipped = 0
    for card in db.scalars(select(Card).where(Card.version_id == version.id)):
        if card.emotion_locked or card.emotion_source == "manual":
            skipped += 1
            continue
        result = _suggestion_for_card(db, card, emotions, negations)
        if result["primary"] != (card.emotion_key or "") or bool(result["ambiguous"]) != bool(card.emotion_ambiguous):
            change += 1
    return {"will_change": change, "skipped_locked": skipped, "lexicon_version": lexicon_id}


def apply_emotion(db: Session, version_id: str) -> dict:
    version = get_version(db, version_id)
    ensure_editable(version)
    _before_edit(db, version, "before_lexicon")
    lexicon_id, emotions, negations = current_lexicon(db)
    changed = 0
    skipped = 0
    for card in db.scalars(select(Card).where(Card.version_id == version.id)):
        if card.emotion_locked or card.emotion_source == "manual":
            skipped += 1
            continue
        before = card.emotion_key
        _write_suggestion(card, _suggestion_for_card(db, card, emotions, negations), lexicon_id, emotions)
        if card.emotion_key != before:
            changed += 1
        card.revision += 1
        card.updated_at = now_iso()
    touch_project(db, get_project(db, version.project_id))
    return {"changed": changed, "skipped_locked": skipped, "lexicon_version": lexicon_id}


def save_lexicon(db: Session, emotions: list[dict], negations: list[str], note: str) -> int:
    if not emotions:
        raise AppError(400, "empty_lexicon", "至少保留一个情绪类别")
    normalized = []
    seen = set()
    for index, emotion in enumerate(emotions, start=1):
        key = str(emotion.get("key") or "").strip()
        name = str(emotion.get("name") or "").strip()
        if not key or not name or key in seen:
            raise AppError(400, "bad_lexicon", "情绪类别需要唯一的键和名称")
        seen.add(key)
        color_light = str(emotion.get("color_light") or "")
        color_dark = str(emotion.get("color_dark") or "")
        if not _color(color_light) or not _color(color_dark):
            raise AppError(400, "bad_color", "颜色使用 #rrggbb")
        keywords = [str(word).strip() for word in emotion.get("keywords") or [] if str(word).strip()]
        normalized.append(
            {
                "key": key[:40],
                "name": name[:40],
                "priority": int(emotion.get("priority") or index),
                "order": index,
                "color_light": color_light,
                "color_dark": color_dark,
                "keywords": keywords,
            }
        )
    words = [str(word).strip() for word in negations if str(word).strip()]
    version = _insert_lexicon(db, normalized, words, note or "手动保存")
    state = db.get(LexiconState, 1)
    assert state is not None
    state.current_version_id = version.id
    return version.id


def reset_lexicon(db: Session) -> int:
    version = _insert_lexicon(db, DEFAULT_EMOTIONS, DEFAULT_NEGATIONS, "恢复默认")
    state = db.get(LexiconState, 1)
    assert state is not None
    state.current_version_id = version.id
    return version.id


def _color(value: str) -> bool:
    if len(value) != 7 or not value.startswith("#"):
        return False
    try:
        int(value[1:], 16)
    except ValueError:
        return False
    return True


def _suggestion_for_card(db: Session, card: Card, emotions, negations) -> dict:
    parts = [
        row.text
        for row in db.scalars(
            select(Transcript).where(Transcript.card_id == card.id, Transcript.historical.is_(False)).order_by(Transcript.order_index)
        )
    ]
    if card.logline:
        parts.append(card.logline)
    defs = [
        EmotionDef(item.key, item.name, item.priority, item.sort_order, tuple(item.keywords or []), item.color_light, item.color_dark)
        for item in emotions
    ]
    return suggest("\n".join(parts), defs, list(negations))


def _write_suggestion(card: Card, result: dict, lexicon_id: int, emotions) -> None:
    card.emotion_lexicon_version = lexicon_id
    card.emotion_candidates = result["candidates"]
    card.emotion_hits = result["hits"]
    card.emotion_ambiguous = result["ambiguous"]
    card.emotion_source = "auto"
    card.emotion_locked = False
    if result["primary"]:
        match = next(item for item in emotions if item.key == result["primary"])
        card.emotion_key = match.key
        card.emotion_name = match.name
        card.emotion_color_light = match.color_light
        card.emotion_color_dark = match.color_dark
    else:
        card.emotion_key = ""
        card.emotion_name = NEUTRAL["name"]
        card.emotion_color_light = NEUTRAL["color_light"]
        card.emotion_color_dark = NEUTRAL["color_dark"]


def _apply_auto_emotion(db: Session, card: Card) -> None:
    if card.emotion_locked or card.emotion_source == "manual":
        return
    lexicon_id, emotions, negations = current_lexicon(db)
    _write_suggestion(card, _suggestion_for_card(db, card, emotions, negations), lexicon_id, emotions)


def _refresh_derived_text(db: Session, card: Card) -> None:
    rows = list(
        db.scalars(
            select(Transcript)
            .where(Transcript.card_id == card.id, Transcript.historical.is_(False))
            .order_by(Transcript.order_index, Transcript.created_at)
        )
    )
    if card.logline_source == "auto":
        card.logline = first_sentence("\n".join(row.text for row in rows))
    _apply_auto_emotion(db, card)
    if rows and card.status == "draft":
        card.status = "recorded"


def apply_transcript_result(db: Session, job: Job, text: str, meta: dict, force: str | None = None) -> None:
    card = db.get(Card, job.card_id)
    if card is None or card.version_id != job.version_id:
        job.status = "failed"
        job.error_code = "binding_mismatch"
        job.error_message = "卡片绑定失效，结果没有写到其他卡片"
        job.finished_at = now_iso()
        job.updated_at = now_iso()
        return
    version = get_version(db, card.version_id)
    # 识别在事务之外执行，结束时版本可能已被锁定。结果留在任务里，等待解锁后确认。
    if version.locked:
        job.status = "needs_decision"
        job.error_code = "version_locked"
        job.error_message = "录音所属版本已锁定，识别结果已保留。解锁后可确认写入。"
        job.result_text = text
        job.result_meta = meta
        job.updated_at = now_iso()
        job.finished_at = now_iso()
        return
    job.error_code = ""
    job.error_message = ""
    manual = list(
        db.scalars(select(Transcript).where(Transcript.card_id == card.id, Transcript.historical.is_(False), Transcript.manually_edited.is_(True)))
    )
    mode = force or job.mode
    if job.mode == "replace" and manual and force is None:
        job.status = "needs_decision"
        job.result_text = text
        job.result_meta = meta
        job.updated_at = now_iso()
        job.finished_at = now_iso()
        return
    if mode == "note":
        db.add(Note(id=new_id(), card_id=card.id, text=text, source="voice", clip_id=job.clip_id, created_at=now_iso()))
    else:
        if mode == "replace":
            for row in db.scalars(select(Transcript).where(Transcript.card_id == card.id, Transcript.historical.is_(False))):
                row.historical = True
                row.updated_at = now_iso()
            for clip in db.scalars(select(Clip).where(Clip.card_id == card.id, Clip.id != job.clip_id, Clip.state == "active")):
                clip.state = "historical"
        order_index = int(db.scalar(select(func.max(Transcript.order_index)).where(Transcript.card_id == card.id)) or 0) + 1
        db.add(
            Transcript(
                id=new_id(),
                card_id=card.id,
                clip_id=job.clip_id,
                text=text,
                manually_edited=False,
                historical=False,
                order_index=order_index,
                stitch_warning=bool(meta.get("stitch_warning")),
                meta={k: meta[k] for k in meta if k != "text"},
                created_at=now_iso(),
                updated_at=now_iso(),
            )
        )
        _refresh_derived_text(db, card)
    card.revision += 1
    card.updated_at = now_iso()
    if not version.locked:
        version.updated_at = now_iso()
    touch_project(db, get_project(db, job.project_id))
    job.status = "done"
    job.result_text = None
    job.result_meta = {k: meta[k] for k in meta if k not in {"text"}}
    job.error_code = ""
    job.error_message = ""
    job.finished_at = now_iso()
    job.updated_at = now_iso()


def _add_ref(db: Session, audio_id: str, ref_type: str, ref_id: str) -> None:
    exists = db.scalar(
        select(AudioRef).where(AudioRef.audio_id == audio_id, AudioRef.ref_type == ref_type, AudioRef.ref_id == ref_id)
    )
    if exists is None:
        db.add(AudioRef(audio_id=audio_id, ref_type=ref_type, ref_id=ref_id))


def _drop_ref(db: Session, audio_id: str, ref_type: str, ref_id: str) -> None:
    db.query(AudioRef).filter(AudioRef.audio_id == audio_id, AudioRef.ref_type == ref_type, AudioRef.ref_id == ref_id).delete()


def gc_audio(db: Session, settings) -> list[str]:
    """Drop unreferenced rows now. Files are removed only after the transaction commits."""
    removed = []
    pending = db.info.setdefault("pending_unlinks", [])
    root = settings.audio_dir.resolve()
    for audio in list(db.scalars(select(AudioFile))):
        count = db.scalar(select(func.count(AudioRef.id)).where(AudioRef.audio_id == audio.id)) or 0
        if count:
            continue
        for rel in (audio.rel_path, audio.normalized_rel_path):
            if not rel:
                continue
            path = (settings.data_dir / rel).resolve()
            if root in path.parents:
                pending.append(path)
        db.delete(audio)
        removed.append(audio.id)
    return removed


def unlink_pending(db: Session) -> None:
    for path in db.info.get("pending_unlinks") or []:
        try:
            if path.exists():
                path.unlink()
        except OSError:
            continue
    db.info["pending_unlinks"] = []


def consistency_report(db: Session, settings) -> dict:
    missing = []
    for audio in db.scalars(select(AudioFile)):
        path = settings.data_dir / audio.rel_path
        if not path.exists():
            missing.append({"audio_id": audio.id, "sha256": audio.sha256})
    referenced = {audio.rel_path for audio in db.scalars(select(AudioFile))}
    referenced.update(audio.normalized_rel_path for audio in db.scalars(select(AudioFile)) if audio.normalized_rel_path)
    orphans = []
    if settings.audio_dir.exists():
        for path in settings.audio_dir.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(settings.data_dir).as_posix()
            if rel not in referenced:
                orphans.append(rel)
    unreferenced_rows = []
    for audio in db.scalars(select(AudioFile)):
        count = db.scalar(select(func.count(AudioRef.id)).where(AudioRef.audio_id == audio.id)) or 0
        if count == 0:
            unreferenced_rows.append(audio.id)
    return {"missing_files": missing, "orphan_files": orphans, "unreferenced_rows": unreferenced_rows}


def delete_orphan_files(db: Session, settings, confirm: bool) -> dict:
    if not confirm:
        raise AppError(400, "confirm_required", "删除孤立文件需要确认")
    report = consistency_report(db, settings)
    removed = []
    root = settings.audio_dir.resolve()
    for rel in report["orphan_files"]:
        path = (settings.data_dir / rel).resolve()
        if root in path.parents and path.is_file():
            path.unlink()
            removed.append(rel)
    return {"removed": removed}


def _index_of(db: Session, card: Card) -> int | None:
    if card.deleted_at is not None:
        return None
    cards = active_cards(db, card.version_id)
    for index, item in enumerate(cards, start=1):
        if item.id == card.id:
            return index
    return None


def bundle(db: Session, project_id: str, settings) -> dict:
    project = get_project(db, project_id)
    versions = list(db.scalars(select(StructureVersion).where(StructureVersion.project_id == project.id).order_by(StructureVersion.created_at)))
    version_ids = [item.id for item in versions]
    characters = [{"id": row.id, "name": row.name} for row in db.scalars(select(Character).where(Character.project_id == project.id).order_by(Character.name))]
    groups = [
        {"id": group.id, "version_id": group.version_id, "name": group.name, "x": group.x, "y": group.y, "w": group.w, "h": group.h, "revision": group.revision}
        for group in db.scalars(select(CardGroup).where(CardGroup.version_id.in_(version_ids)))
    ] if version_ids else []
    cards_out = []
    if version_ids:
        all_cards = list(db.scalars(select(Card).where(Card.version_id.in_(version_ids))))
        by_version: dict[str, list[Card]] = {}
        for card in all_cards:
            by_version.setdefault(card.version_id, []).append(card)
        index_map: dict[str, int] = {}
        for items in by_version.values():
            active = sorted((card for card in items if card.deleted_at is None), key=lambda card: (card.sort_key, card.created_at))
            for index, card in enumerate(active, start=1):
                index_map[card.id] = index
        card_ids = [card.id for card in all_cards]
        transcripts: dict[str, list] = {}
        for row in db.scalars(select(Transcript).where(Transcript.card_id.in_(card_ids)).order_by(Transcript.order_index)):
            transcripts.setdefault(row.card_id, []).append(
                {
                    "id": row.id,
                    "clip_id": row.clip_id,
                    "text": row.text,
                    "manually_edited": row.manually_edited,
                    "historical": row.historical,
                    "stitch_warning": row.stitch_warning,
                    "meta": row.meta or {},
                    "created_at": row.created_at,
                }
            )
        notes: dict[str, list] = {}
        for note in db.scalars(select(Note).where(Note.card_id.in_(card_ids)).order_by(Note.created_at)):
            notes.setdefault(note.card_id, []).append(
                {"id": note.id, "text": note.text, "source": note.source, "clip_id": note.clip_id, "created_at": note.created_at}
            )
        clips: dict[str, list] = {}
        jobs = {job.clip_id: job for job in db.scalars(select(Job).where(Job.project_id == project.id))}
        for clip in db.scalars(select(Clip).where(Clip.card_id.in_(card_ids)).order_by(Clip.created_at)):
            job = jobs.get(clip.id)
            clips.setdefault(clip.card_id, []).append(
                {
                    "id": clip.id,
                    "mode": clip.mode,
                    "sha256": clip.sha256,
                    "duration_sec": clip.duration_sec,
                    "state": clip.state,
                    "mime": clip.mime,
                    "job_id": job.id if job else None,
                    "job_status": job.status if job else None,
                    "created_at": clip.created_at,
                }
            )
        for card in all_cards:
            data = card_brief(db, card, index_map.get(card.id))
            data["transcripts"] = transcripts.get(card.id, [])
            data["notes"] = notes.get(card.id, [])
            data["clips"] = clips.get(card.id, [])
            cards_out.append(data)
    jobs_out = []
    for job in db.scalars(select(Job).where(Job.project_id == project.id).order_by(Job.created_at)):
        jobs_out.append(
            {
                "id": job.id,
                "clip_id": job.clip_id,
                "card_id": job.card_id,
                "version_id": job.version_id,
                "mode": job.mode,
                "status": job.status,
                "error_code": job.error_code,
                "error_message": job.error_message,
                "result_text": job.result_text if job.status == "needs_decision" else None,
                "result_meta": job.result_meta or {},
                "created_at": job.created_at,
            }
        )
    from app.services.transcribe import model_status

    lexicon_id, emotions, negations = current_lexicon(db)
    usage = shutil.disk_usage(settings.data_dir)
    return {
        "project": {
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "revision": project.revision,
            "created_at": project.created_at,
            "updated_at": project.updated_at,
        },
        "versions": [
            {
                "id": item.id,
                "name": item.name,
                "description": item.description,
                "locked": item.locked,
                "order_revision": item.order_revision,
                "layout_revision": item.layout_revision,
                "copied_from_id": item.copied_from_id,
                "restored_from_snapshot_id": item.restored_from_snapshot_id,
                "created_at": item.created_at,
            }
            for item in versions
        ],
        "characters": characters,
        "groups": groups,
        "cards": cards_out,
        "jobs": jobs_out,
        "lexicon": {
            "version": lexicon_id,
            "negations": negations,
            "emotions": [
                {
                    "key": item.key,
                    "name": item.name,
                    "priority": item.priority,
                    "order": item.sort_order,
                    "color_light": item.color_light,
                    "color_dark": item.color_dark,
                    "keywords": item.keywords,
                }
                for item in emotions
            ],
            "neutral": NEUTRAL,
        },
        "disk": {
            "free_bytes": usage.free,
            "warn": usage.free < settings.low_disk_warn_bytes,
            "block": usage.free < settings.low_disk_block_bytes,
        },
        "model": model_status(settings.model_dir),
        "labels": {"functions": FUNCTIONS, "statuses": STATUSES},
    }


def changes(db: Session, project_id: str) -> dict:
    project = get_project(db, project_id)
    versions = list(db.scalars(select(StructureVersion).where(StructureVersion.project_id == project.id)))
    lexicon_id = db.scalar(select(LexiconState.current_version_id).where(LexiconState.id == 1))
    return {
        "project_revision": project.revision,
        "updated_at": project.updated_at,
        "lexicon_version": lexicon_id,
        "versions": [
            {"id": item.id, "order_revision": item.order_revision, "layout_revision": item.layout_revision, "updated_at": item.updated_at, "locked": item.locked}
            for item in versions
        ],
    }


def compare_versions(db: Session, left_id: str, right_id: str) -> dict:
    left = get_version(db, left_id)
    right = get_version(db, right_id)
    if left.project_id != right.project_id:
        raise AppError(400, "bad_compare", "只能比较同一部电影里的版本")

    def collect(version: StructureVersion) -> dict[str, dict]:
        cards = list(db.scalars(select(Card).where(Card.version_id == version.id)))
        active = sorted((card for card in cards if card.deleted_at is None), key=lambda card: card.sort_key)
        indexes = {card.id: index for index, card in enumerate(active, start=1)}
        out = {}
        for card in cards:
            texts = [
                row.text
                for row in db.scalars(
                    select(Transcript).where(Transcript.card_id == card.id, Transcript.historical.is_(False)).order_by(Transcript.order_index)
                )
            ]
            out[card.scene_key] = {
                "card": card,
                "index": indexes.get(card.id),
                "characters": _characters(db, card.id),
                "transcript": "\n".join(texts),
            }
        return out

    left_map = collect(left)
    right_map = collect(right)
    rows = []
    for key in sorted(set(left_map) | set(right_map), key=lambda item: ((left_map.get(item) or {}).get("index") or 10**6, (right_map.get(item) or {}).get("index") or 10**6)):
        a = left_map.get(key)
        b = right_map.get(key)
        def val(bucket, field):
            if not bucket or bucket["card"].deleted_at is not None:
                return None
            if field == "characters":
                return bucket["characters"]
            if field == "transcript":
                return bucket["transcript"]
            if field == "hidden":
                return bucket["card"].hidden
            return getattr(bucket["card"], field)

        fields = {}
        different = False
        for field in ("title", "logline", "emotion_key", "dramatic_function", "importance", "status", "script_no", "hidden", "characters", "transcript"):
            lv = val(a, field)
            rv = val(b, field)
            changed = lv != rv
            different = different or changed
            fields[field] = {"left": lv, "right": rv, "different": changed}
        in_left = bool(a and a["card"].deleted_at is None)
        in_right = bool(b and b["card"].deleted_at is None)
        if in_left != in_right:
            different = True
        content_changed = different
        moved = bool(in_left and in_right and a["index"] != b["index"])
        rows.append(
            {
                "moved": moved,
                "content_changed": content_changed,
                "scene_key": key,
                "in_left": in_left,
                "in_right": in_right,
                "in_trash_left": bool(a and a["card"].deleted_at),
                "in_trash_right": bool(b and b["card"].deleted_at),
                "index_left": a["index"] if a else None,
                "index_right": b["index"] if b else None,
                "hidden_left": bool(a and a["card"].hidden and a["card"].deleted_at is None) if a else False,
                "hidden_right": bool(b and b["card"].hidden and b["card"].deleted_at is None) if b else False,
                "different": different or moved,
                "fields": fields,
            }
        )
    return {"left": {"id": left.id, "name": left.name}, "right": {"id": right.id, "name": right.name}, "rows": rows}


def list_projects(db: Session) -> list[dict]:
    rows = []
    for project in db.scalars(select(Project).order_by(Project.updated_at.desc())):
        count = db.scalar(
            select(func.count(Card.id))
            .join(StructureVersion, StructureVersion.id == Card.version_id)
            .where(StructureVersion.project_id == project.id, Card.deleted_at.is_(None), StructureVersion.name == "A 版")
        )
        rows.append(
            {
                "id": project.id,
                "name": project.name,
                "description": project.description,
                "revision": project.revision,
                "updated_at": project.updated_at,
                "card_count": int(count or 0),
            }
        )
    return rows


def dump_debug_counts(db: Session) -> str:
    return json.dumps({"projects": db.scalar(select(func.count(Project.id)))})
