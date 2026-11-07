#!/usr/bin/env bash
# 在 Linux 开发机上同时启动后端和 Vite。不提权，不下载模型。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export STORYWALL_HOST="${STORYWALL_HOST:-127.0.0.1}"
export STORYWALL_PORT="${STORYWALL_PORT:-47231}"
export STORYWALL_DEV_PORT="${STORYWALL_DEV_PORT:-47283}"
cd "$ROOT/backend"
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.lock
fi
.venv/bin/python -m app.cli serve &
BACK=$!
cd "$ROOT/frontend"
npm install
npm run dev -- --host 127.0.0.1 --port "$STORYWALL_DEV_PORT"
kill "$BACK" || true
