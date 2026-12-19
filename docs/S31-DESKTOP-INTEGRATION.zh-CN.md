# S31 桌面集成（阶段 1：APP Host Profile）

基线：prism-sim GFX 验收分支 b92a6111df81752a2b58a48e827050668d9992c6。开发分支 work/s31-desktop-integration。

## 实施边界

- Python/Qt 桌面选择 fakepod-s31（460×460），虚拟卡目录独立，项目包选择 riscv 架构。
- Qt 通过现有 desktop-bridge / desktop-worker 传入命名 profile，不发送会覆盖 Host 完整设备配置的 deviceProfile。
- standalone CLI 与 Qt Picker 读取同一份 JSON 设备信息，GFX 事务预算仍由 Host 按 460×460 和两张 RGBA 画布计算。
- S31 实机此前空闲 PSRAM 14,662,584 bytes，已超过原 8 MiB 标注；本阶段按当前 16 MiB 板型修正容量元数据，不开启 PSRAM feature。若后续支持其他内存 SKU，应建立独立 board profile。
- 现有 P4/S3/custom 映射保留；新 Profile 不开启真实蓝牙、media-player、PSRAM allocator 等未实现能力。
- 原生 C/LVGL UI 核心仍沿用旧 Aster 构建/端口。PrismOS 新 UI Shell 的生命周期、输入与主题适配必须独立完成，不以本阶段 APP Host 通过替代原生 UI 通过。

## 测试

```sh
python -m unittest discover -s desktop -p test_profile_contract.py -v
npm test
npm run test:s31-acceptance
```

CI 在既有 SDK 示例构建后运行 S31 desktop bridge 测试：导入 2048 WASM 包、检查完整 S31 metadata 和 460×460 PNG、触摸、返回主页及 registry 持久化。Fixture 缺失时本地测试 skip，CI 已提供 fixture。

## 后续原生窗口验收（须实际执行）

1. 接入 PrismOS 公共 UI Shell：确认 CMake 源码、Shell port、主题注册与生命周期。
2. 构建 Windows 原生核心；通过 `aster-desktop.cmd --profile fakepod-s31 --app <含 WASM 的 AST>` 启动。
3. 启动 / 安装 / 触摸 / HOME / 虚拟 SD / 460×460 截图，切换 P4/S3 后验证卡隔离。
4. 单独核验字体、首开与商城来源，避免默认使用继承的旧发布源。

阶段 1 仅为桌面 APP Host 接入。真实 Qt 图形窗口和原生 PrismOS Shell 尚未验收。

## 阶段 2：原生 C/LVGL Shell 源码接入

- 原生 CMake 检测 PrismOS UI Shell，将 ui_shell、生命周期、输入、设置、状态与 theme_probe 纳入构建；继续使用 firmware 提供的 launcher 兼容入口。
- `desktop/build_native.py --firmware ../PrismOS` 支持显式选择固件；构建成功后记录源码路径，桌面资源和打包复用该路径。
- Native CI 固定 PrismOS `2dd965f33b3d99e836d4d263fe9ae5509dec4f8a`，独立构建 Linux C/LVGL 核心并试跑 460×460 帧生命周期。Windows Qt 实际窗口和主题交互仍须单独验收。

## 第 3 阶段：Qt 联合验收（2026-12-19）

经 CI 验证的代码提交：`44869ce02dfb4cc86320c4b66bd52c68a9176b2f`。

| 项目 | 结果 |
|---|---|
| 阶段 1 Python Profile 测试 | 3/3 PASS |
| 阶段 1 SDK/Host 主测试 | 147 PASS / 0 FAIL / 18 SKIP |
| Native Shell 构建 | PASS，固定 PrismOS commit 2dd965f |
| 460×460 native lifecycle | 7 frames / 84 tick ACK / 5 distinct frames |
| RISC-V WASM 2048 包构建 | PASS，219840 B，WASM 9455 B / AOT 0 |
| Qt offscreen 安装与启动 APP | PASS |
| 460×460 APP / Launcher 截图 | PASS |
| 触摸路由、HOME、重新启动 | PASS |
| S31/S3 虚拟卡隔离 | PASS |
| Windows 可见窗口 / EXE | PASS（第 4 阶段用户确认，见下文） |
| 真机硬件与性能 | 本阶段不验收 |

链接：[阶段 1 CI](https://github.com/a505283042/prism-sim/actions/runs/50466844164)；
[原生 Shell CI](https://github.com/a505283042/prism-sim/actions/runs/50467170156)；
[Qt 联合验收 CI（含截图产物）](https://github.com/a505283042/prism-sim/actions/runs/50467417059)。

首轮 Qt CI 因缺少 Linux libEGL.so.1 未运行窗口测试，补充 Linux Qt 运行库依赖后联合验收通过。CI 的 Linux Qt 无声卡环境提示与 Windows 音频功能未验证；npm audit 已报告一项高危依赖问题，属于独立后续处理，不在此阶段更改锁文件。

## Windows 本地快速验证

使用实际 WSL 注册名称（`wsl -l -v`）；首次需要在 WSL 安装 CMake、MinGW，Windows 安装 Node.js 和 PySide6。建议以与 CI 一致的 PrismOS commit（或已核验的兼容版本）构建，避免改动其他工作分支。

```powershell
cd D:\ESP32\prism-sim
git fetch origin
git switch --track origin/work/s31-desktop-integration
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r desktop/requirements.txt
npm.cmd ci
.\.venv\Scripts\python.exe desktop/build_native.py --firmware ..\PrismOS --wsl Ubuntu-22.04
.\aster-desktop.cmd --profile fakepod-s31
```

如果本地分支已存在，使用 `git switch work/s31-desktop-integration` 后 `git pull --ff-only`；如 WSL 名称不同，替换 `Ubuntu-22.04`。带本地 WASM APP 运行：`aster-desktop.cmd --profile fakepod-s31 --app <AST 或已构建工程目录>`，不自动执行 SDK build。建议先运行带 `--app` 的模式以跳过首开联网准备，独立 Prism 发布源尚未启用。

仍需补验：系统主题切换、字体/图像一致性、首开资源和独立发布源、HiFi 虚拟 media-player。模拟器不等同 S31 实机。

## 第 4 阶段：Windows S31 本机验收（2026-12-19）

用户本机 Windows 11 + WSL2 Ubuntu、MinGW GCC 13-posix、CMake 4.2.3、Python 3.13/PySide6 6.10.1、FNM Node 22.23.5；交叉编译完成 `Built target aster-desktop-core`。用户提供截图确认 FakePod Nano Pro Profile 460×460、首开欢迎界面与 2048 WASM 游戏正常显示，随后明确确认五项本机测试全部通过。

| 项目 | 状态 |
|---|---|
| Windows 原生 EXE 编译、Qt 启动 | PASS（编译输出、截图） |
| 2048 WASM APP 安装并启动 | PASS（用户截图） |
| 上下左右鼠标拖动游戏 | PASS（用户确认） |
| BGM 与 SFX 播放 | PASS（用户确认） |
| 返回 FLUX 主页 | PASS（用户确认） |
| 桌面再次启动同一个 APP | PASS（用户确认） |
| 保存游戏截图 | PASS（用户确认） |

验收基线分支提交 `481bbed91462ec154ebbd19f2ff9c5064e666ff5`（代码 `44869ce02dfb4cc86320c4b66bd52c68a9176b2f`）。本机精确固件提交、截图文件 SHA256 和完整日志没有独立采集；本表是用户验收记录，不扩大为完整系统主题、真机性能或音频硬件的通过结论。

下一阶段：独立的 APP 开发工作流，保留 ABI、安装包标识、真机正式发布产物与已验收桌面链路；建立一键编译、安装和运行，统一模拟器外层品牌。虚拟媒体后端另做专题。
