from __future__ import annotations

import os
import platform
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def default_data_dir() -> Path:
    home = Path.home()
    system = platform.system()
    if system == "Darwin":
        return home / "Library" / "Application Support" / "StoryWall"
    if system == "Windows":
        appdata = os.environ.get("APPDATA")
        return Path(appdata) / "StoryWall" if appdata else home / "AppData" / "Roaming" / "StoryWall"
    return home / ".local" / "share" / "StoryWall"


def default_backup_dir() -> Path:
    return Path.home() / "StoryWall-Backups"


class Settings(BaseSettings):
    """Runtime settings. Does not read a .env file, so secrets are not pulled in implicitly."""

    model_config = SettingsConfigDict(env_prefix="STORYWALL_", extra="ignore")

    env: str = "dev"
    data_dir: Path = Field(default_factory=default_data_dir)
    backup_dir: Path = Field(default_factory=default_backup_dir)
    host: str = "127.0.0.1"
    port: int = 47231
    dev_port: int = 47283
    cookie_secure: str = "auto"
    allowed_hosts: str = "127.0.0.1,localhost"
    extra_origins: str = ""
    enable_worker: bool = True
    transcriber: str = "auto"
    job_delay_ms: int = 0
    session_days: int = 30
    upload_max_bytes: int = 25 * 1024 * 1024
    clip_max_seconds: float = 190.0
    import_max_bytes: int = 5 * 1024 * 1024 * 1024
    import_max_files: int = 20000
    low_disk_block_bytes: int = 2 * 1024 * 1024 * 1024
    low_disk_warn_bytes: int = 5 * 1024 * 1024 * 1024
    static_dir: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "storywall.db"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"

    @property
    def model_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def allowed_host_set(self) -> set[str]:
        hosts = {h.strip() for h in self.allowed_hosts.split(",") if h.strip()}
        hosts.update({"127.0.0.1", "localhost"})
        if self.env == "test":
            hosts.add("testserver")
        return hosts

    @property
    def allowed_origin_set(self) -> set[str]:
        origins: set[str] = set()
        ports = {self.port, self.dev_port, 47231, 47283}
        for host in ("127.0.0.1", "localhost"):
            for port in ports:
                origins.add(f"http://{host}:{port}")
                origins.add(f"https://{host}:{port}")
        if self.env == "test":
            origins.add("http://testserver")
            origins.add("http://127.0.0.1")
        for item in self.extra_origins.split(","):
            item = item.strip().rstrip("/")
            if item:
                origins.add(item)
        return origins


def load_settings() -> Settings:
    return Settings()


def assert_loopback_host(host: str, allow_non_loopback: bool = False) -> None:
    if host in {"127.0.0.1", "localhost", "::1"}:
        return
    if allow_non_loopback:
        return
    raise SystemExit(
        f"拒绝监听 {host}。StoryWall 默认只绑定 127.0.0.1。"
        "远程访问请由用户自行用 Tailscale Serve 反代到本机，不要把服务直接暴露到局域网或公网。"
    )
