from __future__ import annotations

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.db import Base


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class UserSession(Base):
    __tablename__ = "user_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    user_agent: Mapped[str] = mapped_column(String(300), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ip: Mapped[str] = mapped_column(String(64), index=True)
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    attempted_at: Mapped[str] = mapped_column(String(40), nullable=False)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class Character(Base):
    __tablename__ = "characters"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_character_name"),)


class StructureVersion(Base):
    __tablename__ = "structure_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    order_revision: Mapped[int] = mapped_column(Integer, default=1)
    layout_revision: Mapped[int] = mapped_column(Integer, default=1)
    copied_from_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    restored_from_snapshot_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_auto_snapshot_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_daily_snapshot_on: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class CardGroup(Base):
    __tablename__ = "card_groups"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("structure_versions.id"), index=True)
    name: Mapped[str] = mapped_column(String(120), default="分组")
    x: Mapped[float] = mapped_column(Float, default=0)
    y: Mapped[float] = mapped_column(Float, default=0)
    w: Mapped[float] = mapped_column(Float, default=640)
    h: Mapped[float] = mapped_column(Float, default=480)
    revision: Mapped[int] = mapped_column(Integer, default=1)


class Card(Base):
    __tablename__ = "cards"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("structure_versions.id"), index=True)
    scene_key: Mapped[str] = mapped_column(String(36), nullable=False)
    sort_key: Mapped[int] = mapped_column(Integer, nullable=False)
    script_no: Mapped[str] = mapped_column(String(40), default="")
    title: Mapped[str] = mapped_column(String(200), default="")
    logline: Mapped[str] = mapped_column(Text, default="")
    logline_source: Mapped[str] = mapped_column(String(16), default="auto")
    emotion_key: Mapped[str] = mapped_column(String(40), default="")
    emotion_name: Mapped[str] = mapped_column(String(40), default="")
    emotion_color_light: Mapped[str] = mapped_column(String(16), default="")
    emotion_color_dark: Mapped[str] = mapped_column(String(16), default="")
    emotion_source: Mapped[str] = mapped_column(String(16), default="auto")
    emotion_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    emotion_ambiguous: Mapped[bool] = mapped_column(Boolean, default=False)
    emotion_candidates: Mapped[list] = mapped_column(JSON, default=list)
    emotion_hits: Mapped[list] = mapped_column(JSON, default=list)
    emotion_lexicon_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dramatic_function: Mapped[str] = mapped_column(String(32), default="normal")
    importance: Mapped[int] = mapped_column(Integer, default=3)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    deleted_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    trash_left_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    trash_right_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    trash_sort_key: Mapped[int | None] = mapped_column(Integer, nullable=True)
    layout_x: Mapped[float] = mapped_column(Float, default=0)
    layout_y: Mapped[float] = mapped_column(Float, default=0)
    layout_w: Mapped[float] = mapped_column(Float, default=280)
    layout_h: Mapped[float] = mapped_column(Float, default=188)
    group_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)
    resolve_timeline_id: Mapped[str] = mapped_column(String(80), default="")
    resolve_clip_id: Mapped[str] = mapped_column(String(80), default="")
    resolve_in_tc: Mapped[str] = mapped_column(String(32), default="")
    resolve_out_tc: Mapped[str] = mapped_column(String(32), default="")
    resolve_fps: Mapped[str] = mapped_column(String(16), default="")
    resolve_marker_color: Mapped[str] = mapped_column(String(32), default="")
    resolve_note: Mapped[str] = mapped_column(Text, default="")
    resolve_external: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (
        UniqueConstraint("version_id", "scene_key", name="uq_version_scene"),
        Index("ix_cards_version_sort", "version_id", "sort_key"),
    )


class CardCharacter(Base):
    __tablename__ = "card_characters"
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id"), primary_key=True)
    character_id: Mapped[str] = mapped_column(ForeignKey("characters.id"), primary_key=True)


class Transcript(Base):
    __tablename__ = "transcripts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id"), index=True)
    clip_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")
    manually_edited: Mapped[bool] = mapped_column(Boolean, default=False)
    historical: Mapped[bool] = mapped_column(Boolean, default=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    stitch_warning: Mapped[bool] = mapped_column(Boolean, default=False)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id"), index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(16), default="typed")
    clip_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class AudioFile(Base):
    __tablename__ = "audio_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    rel_path: Mapped[str] = mapped_column(String(300), nullable=False)
    normalized_rel_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    mime: Mapped[str] = mapped_column(String(80), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class AudioRef(Base):
    __tablename__ = "audio_refs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    audio_id: Mapped[str] = mapped_column(ForeignKey("audio_files.id"), index=True)
    ref_type: Mapped[str] = mapped_column(String(32), nullable=False)
    ref_id: Mapped[str] = mapped_column(String(36), nullable=False)
    __table_args__ = (UniqueConstraint("audio_id", "ref_type", "ref_id", name="uq_audio_ref"),)


class Clip(Base):
    __tablename__ = "clips"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    audio_id: Mapped[str] = mapped_column(ForeignKey("audio_files.id"), index=True)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.id"), index=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("structure_versions.id"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    base_revision: Mapped[int] = mapped_column(Integer, default=1)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime: Mapped[str] = mapped_column(String(80), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    trashed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clip_id: Mapped[str] = mapped_column(ForeignKey("clips.id"), unique=True)
    card_id: Mapped[str] = mapped_column(String(36), index=True)
    version_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    base_revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), index=True, default="queued")
    error_code: Mapped[str] = mapped_column(String(64), default="")
    error_message: Mapped[str] = mapped_column(String(300), default="")
    result_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)
    started_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class LexiconVersion(Base):
    __tablename__ = "lexicon_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class LexiconState(Base):
    __tablename__ = "lexicon_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    current_version_id: Mapped[int] = mapped_column(Integer, nullable=False)


class EmotionEntry(Base):
    __tablename__ = "emotion_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lexicon_version_id: Mapped[int] = mapped_column(ForeignKey("lexicon_versions.id"), index=True)
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    color_light: Mapped[str] = mapped_column(String(16), nullable=False)
    color_dark: Mapped[str] = mapped_column(String(16), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    keywords: Mapped[list] = mapped_column(JSON, default=list)


class NegationEntry(Base):
    __tablename__ = "negation_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lexicon_version_id: Mapped[int] = mapped_column(ForeignKey("lexicon_versions.id"), index=True)
    word: Mapped[str] = mapped_column(String(20), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Snapshot(Base):
    __tablename__ = "snapshots"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    version_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(160), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(16), default="manual")
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class BackupRecord(Base):
    __tablename__ = "backup_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    rel_dir: Mapped[str] = mapped_column(String(300), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    db_sha256: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(String(200), default="")


class CommandLog(Base):
    __tablename__ = "command_log"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class AppMeta(Base):
    __tablename__ = "app_meta"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
