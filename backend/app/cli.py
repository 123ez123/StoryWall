"""Local administration. Passwords are read from the terminal, never from the repository."""

from __future__ import annotations

import argparse
import getpass
import sys

from app.config import assert_loopback_host, load_settings
from app.migrate import upgrade
from app.runtime import Runtime
from app.security import create_user, reset_password
from app.services.seed import ensure_seed


def _prompt_password(confirm: bool = True) -> str:
    first = getpass.getpass("密码（不会显示）: ")
    if confirm:
        second = getpass.getpass("再输入一次: ")
        if first != second:
            raise SystemExit("两次输入不一致")
    return first


def cmd_init_user(args: argparse.Namespace) -> None:
    settings = load_settings()
    upgrade(settings.db_path)
    runtime = Runtime(settings)
    db = runtime.factory()
    try:
        ensure_seed(db)
        username = args.username or input("用户名: ").strip()
        password = _prompt_password()
        create_user(db, username, password)
        db.commit()
    finally:
        db.close()
        runtime.dispose()
    print("账户已创建。密码没有写入文件。")


def cmd_reset_password(args: argparse.Namespace) -> None:
    settings = load_settings()
    upgrade(settings.db_path)
    runtime = Runtime(settings)
    db = runtime.factory()
    try:
        username = args.username or input("用户名: ").strip()
        password = _prompt_password()
        reset_password(db, username, password)
        db.commit()
    finally:
        db.close()
        runtime.dispose()
    print("密码已重置，所有设备上的登录会话已退出。")


def cmd_serve(_: argparse.Namespace) -> None:
    import uvicorn

    settings = load_settings()
    allow = sys.argv.count("--allow-non-loopback") > 0
    assert_loopback_host(settings.host, allow_non_loopback=allow)
    upgrade(settings.db_path)
    uvicorn.run("app.main:create_app", factory=True, host=settings.host, port=settings.port, log_level="info")


def cmd_download_model(args: argparse.Namespace) -> None:
    from pathlib import Path

    license_path = Path(__file__).resolve().parents[2] / "licenses" / "FunASR-MODEL_LICENSE.txt"
    text = license_path.read_text(encoding="utf-8") if license_path.exists() else ""
    print(text)
    print("\n来源：https://github.com/modelscope/FunASR/blob/main/MODEL_LICENSE")
    print("第 3 条写明「仅作为参考和学习使用」，与第 2.1 条的自由使用并列，商业范围尚未解决。")
    print("阅读记录只表示你读过这份协议，不表示 StoryWall 已经取得商业授权，也不是协议规定的下载门槛。")
    if args.i_accept_funasr_model_license:
        print("已看到阅读标记。它不触发下载，也不是商业授权。")
    print("本命令不拉取权重。请自行取得公开的 2024-07-17 int8 包，放到数据目录 models/ 下，并保留模型名称。不要用 2025-09-09 粤语微调包。")
    raise SystemExit(2)


def cmd_transcribe_file(args: argparse.Namespace) -> None:
    """Opt-in local file check. Does not download weights and does not call any network service."""
    from pathlib import Path

    from app.services.transcribe import ModelNotInstalled, SenseVoiceTranscriber, model_status

    settings = load_settings()
    status = model_status(settings.model_dir)
    print("engine", status["engine"])
    print("ready", status["ready"])
    print("commercial_use", status["commercial_use"])
    print("接受安装提示并不消除 FunASR 第 3 条的歧义，也不构成商业授权。")
    if not status["ready"]:
        print("模型文件不在本地，跳过识别。")
        raise SystemExit(3)
    try:
        result = SenseVoiceTranscriber(settings.model_dir).transcribe_wav(Path(args.wav))
    except ModelNotInstalled:
        print("模型文件不在本地，跳过识别。")
        raise SystemExit(3) from None
    print(result.get("text", ""))
    print("engine_used", result.get("engine"))


def main() -> None:
    parser = argparse.ArgumentParser(prog="storywall")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init-user")
    init.add_argument("--username")
    init.set_defaults(func=cmd_init_user)
    reset = sub.add_parser("reset-password")
    reset.add_argument("--username")
    reset.set_defaults(func=cmd_reset_password)
    serve = sub.add_parser("serve")
    serve.add_argument("--allow-non-loopback", action="store_true")
    serve.set_defaults(func=cmd_serve)
    download = sub.add_parser("download-model")
    download.add_argument("--i-accept-funasr-model-license", action="store_true")
    download.set_defaults(func=cmd_download_model)
    transcribe = sub.add_parser("transcribe-file")
    transcribe.add_argument("wav")
    transcribe.set_defaults(func=cmd_transcribe_file)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
