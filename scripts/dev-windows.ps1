# 在 Windows 上启动开发用后端。公司浏览器访问的是家里 Mac，不是这台 Windows。
# 本脚本不请求管理员权限，不安装系统软件，不下载模型。
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$env:STORYWALL_HOST = "127.0.0.1"
if (-not $env:STORYWALL_PORT) { $env:STORYWALL_PORT = "47231" }
Set-Location (Join-Path $Root "backend")
if (-not (Test-Path ".venv")) {
  python -m venv .venv
  .\.venv\Scripts\pip install -r requirements.lock
}
Write-Host "先在这个终端执行: .\.venv\Scripts\python -m app.cli init-user"
Write-Host "然后执行: .\.venv\Scripts\python -m app.cli serve"
.\.venv\Scripts\python -m app.cli serve
