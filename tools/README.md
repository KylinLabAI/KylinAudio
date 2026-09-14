# tools/ — 本地构建

本目录包含 KylinASR 的本地构建脚本 `build.py`，用于在开发机上生成与 CI
逐字节一致的 release-shaped 产物，无需推送 `test-*` tag 或依赖 GitHub
runner 即可完成构建、测试与 E2E 验收。

> 本文件由 `app-ci-workflow-creator`（Stage J, J-0）在生成 `tools/build.py`
> 后同步生成，与构建脚本一起提交。修改 `tools/build.py` 的 CLI/参数/矩阵时，
> 必须同步更新本文件。

> **命名约定（重要）：** `build.py` 的 `APP_NAME`（仓库二进制前缀）为 `kylin_asr`；
> `ARTIFACT_NAME`（产物/产品名，对应 KylinArtifacts 的 `--product`）为 `kylinasr`。
> 两者均为无空白单一 token。

## GPU（CUDA）构建（D2）

`--gpu` 为 Linux/Windows 专用选项，等价于
`cargo build --release --target <triple> -p kylin-asr-core --features cuda`（启用 whisper.cpp CUDA
后端）。macOS 主机不支持 CUDA，`--gpu` 会直接报错退出；默认（不带 `--gpu`）
构建命令与 CI 完全一致，不受影响。

## 一致性约定（重要）

`build.py` 中的构建命令**必须**与以下 workflow 中的构建步骤保持完全一致：

- `.github/workflows/ci.yml`（`build-test-package` job）
- `.github/workflows/release.yml`（build job）

约束：
- 构建参数固定为 release-shaped：`cargo build --release --target <triple>`（每个目标取其 Rust target triple，见上方矩阵；与 CI 完全一致的架构
  pinning、优化参数等，见 ci.yml / release.yml 的实际命令）
- 目标矩阵（`TARGETS`）是 CI `strategy.matrix` 的**超集**：包含全部 CI 平台，并额外纳入移动端目标（iOS / android / ohos），以便单一宿主在本地选择构建；CI 仍按 runner 各构建一个 OS。缺失工具链/SDK 的目标会在构建时**警告并跳过**，仅当所选目标全部不可构建时才报错退出
- 修改任一文件中的构建命令时，必须同步修改另外两处
- 默认输出目录 `<repo>/out/` 已在 `.gitignore` 中忽略；`build.py` 与
  本文件作为开发工具提交

## iOS 部署目标（iOS deployment target）

`aarch64-apple-ios` 目标在链接时会固定注入 `IPHONEOS_DEPLOYMENT_TARGET`
（取值来自 `xcrun --sdk iphoneos --show-sdk-version`）。whisper.cpp 的 C++
产物按 SDK 默认部署目标编译，而 rustc 默认按 iOS 10.0 链接，两者不一致会导致
`___chkstk_darwin: symbol(s) not found` / "was built for newer 'iOS' version
... than being linked"。注入该环境变量后，macOS 宿主即可本地构建 iOS 切片。
未安装 iPhoneOS SDK 时脚本不注入该变量，行为与之前一致。

## 平台矩阵

| 目标 | 平台 | 产物 |
|------|------|------|
| `linux-x64` | Linux x64 | `kylinasr-<version>-linux-x64.zip` |
| `darwin-x64` | macOS x64 (Intel) | `kylinasr-<version>-darwin-x64.zip` |
| `darwin-arm64` | macOS arm64 (Apple Silicon) | `kylinasr-<version>-darwin-arm64.zip` |
| `ios-arm64` | iOS arm64 (goos=darwin) | `kylinasr-<version>-ios-arm64.zip` |
| `android-arm64` | Android arm64 | `kylinasr-<version>-android-arm64.zip` |
| `windows-x64` | Windows x64 | `kylinasr-<version>-windows-x64.zip` |
| `ohos-arm64` | OpenHarmony arm64 | `kylinasr-<version>-ohos-arm64.zip` |

说明：KylinASR 是原生 Rust SDK（`CROSS_COMPILABLE=False`），仅宿主 OS 可在本地构建；iOS/android/ohos/linux/windows 行是能力超集，供发布/预发布本地构建按宿主选择（`--os`）。`ios` 与 macOS 共用 `goos=darwin`，故 `--os darwin` 同时覆盖 macOS 与 iOS。跨 OS 目标在缺失对应工具链/SDK 时会被跳过。

每个 zip 内含 `lib/`（原生 `kylin_asr` 动态/静态库）与 `include/`（`kylin_asr.h` 头文件）。

## 用法

```bash
# 查看目标矩阵与当前宿主
python tools/build.py --list

# 构建宿主原生目标（macOS 上为全部 darwin 目标，含 ios-arm64）
python tools/build.py

# 构建全部矩阵目标（需先安装对应 rust target）
python tools/build.py --all

# 按 OS / 架构过滤
python tools/build.py --os darwin --arch arm64
python tools/build.py --os linux --os windows
python tools/build.py --os darwin --os android --os linux   # macOS 宿主的发布/预发布目标集
python tools/build.py --os windows --os ohos                # Windows 宿主的目标集
# 显式过滤若无任何匹配目标，脚本报错退出（不会静默回退为全矩阵）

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
kylinasr-<version>-linux-x64.zip        (+ kylinasr-<version>-linux-x64.zip.sha256)
kylinasr-<version>-darwin-x64.zip       (+ .sha256)
kylinasr-<version>-darwin-arm64.zip     (+ .sha256)
kylinasr-<version>-ios-arm64.zip        (+ .sha256)
kylinasr-<version>-android-arm64.zip    (+ .sha256)
kylinasr-<version>-windows-x64.zip      (+ .sha256)
kylinasr-<version>-ohos-arm64.zip       (+ .sha256)
```

每次构建会为每个产物生成对应的 `.sha256` 校验和文件（可用 `--no-checksums`
跳过）。`--e2e` 会把宿主原生库暂存到 `dist/packages/lib|include` 并运行
`wrappers/python/tests/test_e2e.py`——与 CI `e2e-core` job 的验收契约一致。

## 环境要求

- Python 3.8+（仅标准库，无需 pip 安装任何依赖）
- `cargo` 在 `$PATH` 上（版本要求见脚本 CONFIG）
