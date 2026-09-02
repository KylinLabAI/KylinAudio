# tools/ — 本地构建

本目录包含 KylinASR 的本地构建脚本 `build.py`，用于在开发机上生成与 CI
逐字节一致的 release-shaped 产物，无需推送 `test-*` tag 或依赖 GitHub
runner 即可完成构建、测试与 E2E 验收。

> 本文件由 `app-ci-workflow-creator`（Stage J, J-0）在生成 `tools/build.py`
> 后同步生成，与构建脚本一起提交。修改 `tools/build.py` 的 CLI/参数/矩阵时，
> 必须同步更新本文件。

> **命名约定（重要）：** `build.py` 的 `APP_NAME`（产物前缀）为 `kylin_asr`，
> 无空白单一 token。

## GPU（CUDA）构建（D2）

`--gpu` 为 Linux/Windows 专用选项，等价于
`cargo build --release -p kylin-asr-core --features cuda`（启用 whisper.cpp CUDA
后端）。macOS 主机不支持 CUDA，`--gpu` 会直接报错退出；默认（不带 `--gpu`）
构建命令与 CI 完全一致，不受影响。

## 一致性约定（重要）

`build.py` 中的构建命令**必须**与以下 workflow 中的构建步骤保持完全一致：

- `.github/workflows/ci.yml`（`build-test-package` job）
- `.github/workflows/release.yml`（build job）

约束：
- 构建参数固定为 release-shaped：`cargo build --release`（与 CI 完全一致的架构
  pinning、优化参数等，见 ci.yml / release.yml 的实际命令）
- 目标矩阵（`TARGETS`）必须与 CI 的 `strategy.matrix` 一致
- 修改任一文件中的构建命令时，必须同步修改另外两处
- 默认输出目录 `<repo>/out/` 已在 `.gitignore` 中忽略；`build.py` 与
  本文件作为开发工具提交

## 平台矩阵

| 目标 | 平台 | 产物 |
|------|------|------|
| `linux-x64` | Linux x64 | `kylin_asr-linux-x64.zip` |
| `darwin-x64` | macOS x64 (Intel) | `kylin_asr-darwin-x64.zip` |
| `darwin-arm64` | macOS arm64 (Apple Silicon) | `kylin_asr-darwin-arm64.zip` |
| `windows-x64` | Windows x64 | `kylin_asr-windows-x64.zip` |

每个 zip 内含 `lib/`（原生 `kylin_asr` 动态/静态库）与 `include/`（`kylin_asr.h` 头文件）。

## 用法

```bash
# 查看目标矩阵与当前宿主
python tools/build.py --list

# 构建宿主原生目标（macOS 上为全部 darwin 目标）
python tools/build.py

# 构建全部矩阵目标（需先安装对应 rust target）
python tools/build.py --all

# 按 OS / 架构过滤
python tools/build.py --os darwin --arch arm64
python tools/build.py --os linux --os windows

# 指定版本（默认优先级：--version > KYLIN_ASR_VERSION 环境变量 > kylin_asr.version > git describe > "dev"）
python tools/build.py --version v0.1.0 --all

# 构建 + 单元测试
python tools/build.py --test

# 构建 + 集成测试
python tools/build.py --integration

# 构建 + E2E 核心冒烟（暂存原生库并运行 wrappers/python E2E）
python tools/build.py --e2e

# 一键验收：构建宿主目标 + 单测 + E2E
python tools/build.py --test --e2e

# 自定义输出目录 / 跳过 SHA256 校验和
python tools/build.py --all --out-dir dist
python tools/build.py --no-checksums

# GPU（CUDA）后端（D2）——仅 Linux/Windows，需 CUDA 工具链
python tools/build.py --gpu
```

## 产物

默认输出到 `<repo>/out/`：

```
out/
kylin_asr-linux-x64.zip        (+ kylin_asr-linux-x64.zip.sha256)
kylin_asr-darwin-x64.zip       (+ .sha256)
kylin_asr-darwin-arm64.zip     (+ .sha256)
kylin_asr-windows-x64.zip      (+ .sha256)
```

每次构建会为每个产物生成对应的 `.sha256` 校验和文件（可用 `--no-checksums`
跳过）。`--e2e` 会把宿主原生库暂存到 `dist/packages/lib|include` 并运行
`wrappers/python/tests/test_e2e.py`——与 CI `e2e-core` job 的验收契约一致。

## 环境要求

- Python 3.8+（仅标准库，无需 pip 安装任何依赖）
- `cargo` 在 `$PATH` 上（版本要求见脚本 CONFIG）
