from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config


def upgrade(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    backend = Path(__file__).resolve().parents[1]
    ini = backend / "alembic.ini"
    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
