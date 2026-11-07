#!/usr/bin/env bash
# macOS 安装检查。默认不使用 sudo，不静默安装 Homebrew，不下载模型，不配置 Tailscale。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
echo "StoryWall 安装检查（不会改系统、不会提权）"
echo "目标目录建议："
echo "  程序  ~/StoryWall/app"
echo "  数据  ~/Library/Application Support/StoryWall"
echo "  备份  ~/StoryWall-Backups"
echo
missing=0
for cmd in python3 ffmpeg ffprobe; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "缺少 $cmd。"
    missing=1
  else
    echo "已找到 $cmd: $(command -v "$cmd")"
  fi
done
if ! command -v node >/dev/null 2>&1; then
  echo "缺少 node。请自行安装 Node.js 当前 LTS，本脚本不会调用 Homebrew。"
  missing=1
fi
if [[ "$missing" -eq 1 ]]; then
  echo
  echo "请先按上面的提示自行安装缺失项，再重新运行本脚本。"
  echo "若要安装 ffmpeg，请你自己确认该构建是 LGPL 还是 GPL。本仓库不附带 ffmpeg 二进制。"
  exit 1
fi
echo
echo "----- FunASR 模型协议（供阅读）-----"
sed -n '1,120p' "$ROOT/licenses/FunASR-MODEL_LICENSE.txt"
echo
echo "2.1 允许在遵守协议时使用、复制、修改和分享。2.2 要求署名并保留模型名。"
echo "第 3 条是责任和风险承担，里面有「参考和学习」的措辞，和第 2.1 条放在一起。"
echo "协议没有规定必须先在安装器里点击，才能下载公开模型。"
echo "这里的确认只是本安装器的阅读记录，不是协议规定的下载门槛，更不是商业授权证明。"
echo "付费制作和对外分发仍未获权利人最终确认。本脚本不捆绑、不自动下载权重。"
echo "输入 ACCEPT 表示你读过上面的提醒。不输入也可以继续安装程序本身。"
read -r answer || true
if [[ "${answer:-}" == "ACCEPT" ]]; then
  echo "已记下阅读。请自行取得 sherpa-onnx SenseVoice 2024-07-17 int8，放到数据目录 models/ 并核对 SHA-256。不要用 2025-09-09 粤语微调包。"
else
  echo "未输入 ACCEPT。程序安装不受影响。权重仍不由本脚本下载。"
fi
APP="${HOME}/StoryWall/app"
mkdir -p "$APP" "${HOME}/Library/Application Support/StoryWall" "${HOME}/StoryWall-Backups"
echo "目录已创建。把本仓库内容复制到 $APP 后，在该目录执行："
echo "  python3 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements.lock"
echo "  cd frontend && npm install && npm run build"
echo "  cd ../backend && .venv/bin/python -m app.cli init-user"
echo "  .venv/bin/python -m app.cli serve"
echo "自启动请看 scripts/com.storywall.plist，使用用户级 LaunchAgent，不要用 LaunchDaemon。"
