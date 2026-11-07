# StoryWall

给电影剪辑用的故事卡片工作台。数据留在你自己的电脑上。界面是中文。

它不做结构评分，也不调用在线大模型或云端语音。语音用本机的 sherpa-onnx SenseVoice Small int8，包名是 `sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17`。不要用 2025-09-09 粤语微调包。权重适用 FunASR 协议，不是 MIT。协议第 3 条和付费制作、对外分发的关系还没有最终确认。安装脚本里输入 `ACCEPT` 只是阅读记录，不是下载门槛，也不是商业授权。权重不随源码分发。

已在 Apple Silicon Mac 上安装运行本轮界面，使用 Chrome 验证。部署步骤见 `docs/部署说明.md`，服务命令在 backend 目录执行。

## 2026-11-07 本机更新

- 全景默认提供“拖排场序”，拖动到另一场前后自动保存叙事顺序，支持撤销、重做。另可切到“自由画布”整理位置。
- 卡片采用中性底色，情绪以顶部色线和小圆点表示。悬停会轻微倾斜，只有顶部色线泛光。
- 录入主区显示场名、录音和本场转写。摘要、颜色、备注和更多操作按需展开。默认点击开始、再点击结束。
- 只换序的版本差异标为“移动”。版本锁定期间完成的识别结果保留为待确认，解锁后再确认写入。
- 已完成 26 项后端测试、本机十场合成中文语音经浏览器录音入口的识别，以及拖排、撤销、版本切换和简洁录入页的浏览器验证。十场样本含错字，不能据此推算真人麦克风识别准确率。
- 本轮未全量重跑包内原有 Playwright 测试套件。部分旧用例按原先的“全景即自由画布、默认按住录音、所有字段展开”编写，需要配合新入口更新。
- 模型权重与本机工程数据单独保存。仓库包含源码、模型说明、许可文件和测试代码。

## 开发机（Linux）上运行

先进入解压后的程序目录。下面用 `~/StoryWall/app` 表示那个目录，里面要有 `backend` 和 `frontend`。

```bash
cd "$HOME/StoryWall/app/backend"
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock
.venv/bin/python -m app.cli init-user
cd "$HOME/StoryWall/app"
scripts/dev-linux.sh
```

`init-user` 会在终端里问用户名和密码，密码不回显。不设置 `STORYWALL_DATA_DIR` 时，Linux 的数据在 `~/.local/share/StoryWall`。

浏览器打开 http://127.0.0.1:47283 。服务只听 127.0.0.1:47231。按 Ctrl+C 停止。

安装依赖需要联网。模型放到本机之后，识别读本地文件。

## 测试

在已经按上面建好 `backend/.venv` 和前端依赖之后：

```bash
cd "$HOME/StoryWall/app/backend"
.venv/bin/python -m pytest
cd "$HOME/StoryWall/app/frontend"
npx playwright test
```

## 文档

- `docs/部署说明.md`：从空目录安装、放模型、启动和停止
- `docs/使用说明.md`
- `docs/架构说明.md`
- `docs/决策记录.md`
- `docs/已知问题.md`
- `docs/测试报告.md`
- `docs/Tailscale-Serve.md`：公司 Windows 只用浏览器，经家里 Mac 的 Tailscale Serve HTTPS 访问

公司电脑不要装这个服务，也不要使用 Funnel。
