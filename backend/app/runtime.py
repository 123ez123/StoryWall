from __future__ import annotations

import shutil
import threading
from pathlib import Path

from app.config import Settings
from app.db import make_engine, make_session_factory


class Runtime:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.lock = threading.RLock()
        self.accepting = True
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.audio_dir.mkdir(parents=True, exist_ok=True)
        self.engine = make_engine(settings.db_path)
        self.factory = make_session_factory(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()

    def reopen(self) -> None:
        self.engine = make_engine(self.settings.db_path)
        self.factory = make_session_factory(self.engine)

    def swap_database(self, new_db: Path, staged_root: Path | None) -> None:
        """Replace the live database. Audio files are copied only from a staging directory we created."""
        with self.lock:
            self.accepting = False
            try:
                self.dispose()
                self._remove_sidecars(self.settings.db_path)
                if self.settings.db_path.exists():
                    self.settings.db_path.unlink()
                shutil.copy2(new_db, self.settings.db_path)
                if staged_root is not None:
                    audio_src = staged_root / "audio"
                    if audio_src.exists():
                        for path in audio_src.rglob("*"):
                            if not path.is_file():
                                continue
                            rel = path.relative_to(staged_root)
                            dest = self.settings.data_dir / rel
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(path, dest)
                self.reopen()
            finally:
                self.accepting = True

    @staticmethod
    def _remove_sidecars(db_path: Path) -> None:
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(db_path) + suffix)
            if sidecar.exists():
                sidecar.unlink()
