#!/usr/bin/env bash
# 诊断信息。不打印数据库正文、转写或密码。
set -u
echo "StoryWall 诊断"
uname -srm
python3 --version 2>/dev/null || true
ffmpeg -version 2>/dev/null | head -1 || echo "ffmpeg 缺失"
ffprobe -version 2>/dev/null | head -1 || true
if command -v lsof >/dev/null 2>&1; then
  lsof -nP -iTCP:47231 -sTCP:LISTEN || true
fi
df -h "$HOME" | awk 'NR==1 || NR==2'
echo "数据目录是否存在只报告有无，不列出录音文件名。"
