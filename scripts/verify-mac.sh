#!/usr/bin/env bash
# 只读检查。不改 Tailscale，不执行 funnel，不提权。
# 在 Linux 上运行只会说明「这不是 Mac」，不能当作 T30 通过。
set -u
echo "StoryWall Mac 验证（只读）"
echo "系统: $(uname -srm)"
if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "结果: 当前不是 macOS。Apple Silicon、16GB、LaunchAgent、Safari、离线识别都还没在目标机器上验证。"
  exit 0
fi
echo "--- 依赖 ---"
python3 --version || true
ffmpeg -version | head -1 || echo "没有 ffmpeg"
node --version || true
echo "--- 监听 ---"
lsof -nP -iTCP:47231 -sTCP:LISTEN || echo "47231 没有进程"
echo "--- 模型目录 ---"
ls -la "$HOME/Library/Application Support/StoryWall/models" 2>/dev/null || echo "模型目录不存在"
echo "--- LaunchAgent ---"
launchctl print "gui/$(id -u)/com.storywall" 2>/dev/null || echo "用户级 LaunchAgent 未加载"
echo "--- Tailscale Serve / Funnel（只读）---"
if ! command -v tailscale >/dev/null 2>&1; then
  echo "未安装 tailscale。本脚本不会安装它。"
else
  tailscale serve status || true
  if tailscale funnel status 2>/dev/null | grep -E "47231|Funnel on" ; then
    echo "请人工确认 StoryWall 端口没有被 Funnel 发布。本脚本不会关闭其他服务，也不会修改 tailnet。"
  else
    echo "没有看到针对本机检查输出的 Funnel 发布记录。仍以你自己的 tailscale funnel status 为准。"
  fi
fi
echo "完成。本输出不是「已部署到家里的 Mac」。"
