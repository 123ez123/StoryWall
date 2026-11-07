#!/usr/bin/env bash
# 在已登录的 macOS 用户会话里启动。只监听 127.0.0.1。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export STORYWALL_HOST="127.0.0.1"
export STORYWALL_PORT="${STORYWALL_PORT:-47231}"
export STORYWALL_ENV="${STORYWALL_ENV:-prod}"
cd "$ROOT/backend"
exec .venv/bin/python -m app.cli serve
