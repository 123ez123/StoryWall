# 第三方许可

下面是开发机上实际安装的 Python 包元数据，以及前端 package.json 里的直接依赖。不是法律意见。

## Python

- alembic 1.20.1 — MIT
- annotated-doc 0.0.5 — MIT
- annotated-types 0.8.0 — MIT
- anyio 4.16.0 — MIT
- argon2-cffi 25.1.0 — MIT
- argon2-cffi-bindings 26.1.0 — MIT
- attrs 26.1.0 — MIT
- certifi 2026.10.23 — MPL-2.0
- cffi 2.1.1 — MIT-0
- click 8.5.0 — BSD-3-Clause
- fastapi 0.162.0 — MIT
- h11 0.16.0 — MIT
- httpcore 1.0.9 — BSD-3-Clause
- httptools 0.9.0 — MIT
- httpx 0.28.1 — BSD-3-Clause
- idna 3.20 — BSD-3-Clause
- iniconfig 2.3.1 — MIT
- jsonschema 4.26.0 — MIT
- jsonschema-specifications 2025.9.1 — MIT
- Mako 1.4.3 — MIT
- MarkupSafe 3.0.4 — BSD-3-Clause
- numpy 2.5.4 — BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0
- opentelemetry-api 1.45.2 — Apache-2.0
- packaging 26.3 — Apache-2.0 OR BSD-2-Clause
- pip 26.3 — MIT
- pluggy 1.7.0 — MIT
- pycparser 3.12 — BSD-3-Clause
- pydantic 2.14.3 — MIT
- pydantic-settings 2.16.2 — MIT
- pydantic_core 2.50.4 — MIT
- Pygments 2.21.0 — BSD-2-Clause
- pytest 9.2.0 — MIT
- python-dotenv 1.2.4 — BSD-3-Clause
- python-multipart 0.0.33 — Apache-2.0
- PyYAML 6.0.3 — MIT
- referencing 0.37.0 — MIT
- rpds-py 2026.9.1 — MIT
- sherpa-onnx-core 2.0.1 — Apache-2.0
- sherpa_onnx 2.0.1 — Apache licensed, as found in the LICENSE file
- SQLAlchemy 2.1.8 — MIT
- starlette 1.10.0 — BSD-3-Clause
- typing-inspection 0.4.5 — MIT
- typing_extensions 4.16.0 — PSF-2.0
- uvicorn 0.54.0 — BSD-3-Clause
- uvloop 0.23.0 — MIT License
- watchfiles 1.3.0 — MIT
- websockets 17.4 — BSD-3-Clause

## 前端直接依赖

- react / react-dom：MIT
- vite：MIT
- typescript：Apache-2.0
- tailwindcss：MIT
- @xyflow/react：MIT
- @radix-ui/*：MIT
- react-router-dom：MIT
- lucide-react：ISC
- playwright：Apache-2.0

## 模型和工具

- sherpa-onnx 运行时：Apache-2.0。https://github.com/k2-fsa/sherpa-onnx/blob/master/LICENSE
- SenseVoice 代码：MIT。模型权重不是 MIT，适用 FunASR 模型开源协议 1.1，全文在 licenses/FunASR-MODEL_LICENSE.txt。
- silero-vad 上游：MIT。sherpa 分发的 onnx 文件是否一致，正式交付前再复核。
- ffmpeg：不随仓库分发。本开发机的 Ubuntu 构建启用了 GPL。用户机器上的构建许可要单独看。
- 不使用 ten-vad。
