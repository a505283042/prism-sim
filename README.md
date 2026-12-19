# prism-sim（PrismOS 模拟器）

桌面系统模拟器通过 Python / PySide6 显示固件的 Launcher、下拉设置和首次开机界面，应用由独立进程执行 WASM。它可以安装应用及独立资源、保存虚拟 SD 卡、导出截图和带声音的 MP4。

## 启动系统

使用已发布的 Windows x64 SDK 时，`aster sim --profile osptek-p4 --app 项目目录` 会下载配套模拟器并打开已构建的项目。公开的 `sim-v1.0.0` 使用 ABI 4.3。要运行源码版，先按 [桌面构建说明](desktop/README.md) 准备原生核心和依赖，再从仓库运行：

```powershell
.\aster-desktop.cmd --profile osptek-p4
.\aster-desktop.cmd --profile fakepod-s31 --app 路径/应用.ast
.\aster-desktop.cmd --profile lckfb-s3 --app 路径/应用.ast --resources 路径/resources
```

桌面提供鱼鹰光电 P4C5（480×480）、立创实战派（240×320）、FakePod Nano Pro（460×460）和自定义尺寸。桌面 APP Host 与独立 WASM 主机共享 `fakepod-s31` 设备 Profile：`--profile fakepod-s31` 会选择 460×460，并向 APP 报告 S31/RISC-V 身份及已知板级容量。源码的 APP 契约是 ABI 4.5。板型与必需能力在启动时检查。系统播放器后端、经典蓝牙链路及真实硬件行为仍需实机验证；自定义分辨率只改变画布布局，不会自动切换设备身份或硬件能力。

S31 Profile 的 ABI 字段、未知值和能力边界见 [FakePod S31 设备 Profile 说明](docs/FAKEPOD-S31-DEVICE-PROFILE.zh-CN.md)。

## APP 开发（一键编译、安装、运行）

源码版在完成首次环境和原生核心构建后，可直接从 APP 源码调试：

```powershell
.\prism-desktop.cmd --wsl Ubuntu --build --app ..\prism-sdk\apps\game.2048
```

新 Windows 入口默认选择 FakePod Nano Pro（S31）；原 `aster-desktop.cmd` 和 ABI、APP ID 保持兼容。`--build` 通过相邻 Prism SDK 生成独立 WASM 包，不覆盖真机正式 `dist`。详细前提、外置资源和错误处理见 [S31 APP 开发工作流](docs/S31-APP-DEV-WORKFLOW.zh-CN.md)。

## S31 HiFiPlayer 调试

S31 Qt 桌面默认启用独立系统媒体服务，使用电脑的 Qt 音频后端真实播放本地 MP3/WAV/FLAC。把音乐（可含同名 LRC 和封面）放入 `state/desktop/fakepod-s31/shared/music/`，或在工具栏“音乐”中打开虚拟曲库目录。SDK APP 源码使用原有 ABI 4.5 的 `aster_player_*` 接口，无需改写 HiFiPlayer：

```powershell
.\prism-desktop.cmd --wsl Ubuntu --build --app ..\prism-apps\HiFiPlayer
```

HOME 后系统媒体继续播放当前曲目，并按系统队列模式自动续播，重新打开 APP 时接收当前播放状态；“音乐 → 停止后台音乐”可主动停止。系统队列支持顺序、全部循环、单曲循环、随机四种模式（`SET_QUEUE_MODE`/`reserved[3]`），模式持久化到设备卡 `system-media-queue`；`NEXT`/`PREVIOUS` 也由系统队列处理。切换设备/重新应用尺寸、关闭模拟器会停止。使用 `--no-media-player` 可关闭此服务；独立 Node/replay Host 不启用。无真实蓝牙设备、硬解、I2S 或频谱仿真，禁止用桌面性能代替真机。详情见 [S31 系统媒体服务](docs/S31-MEDIA-PLAYER.zh-CN.md)。

## 单独运行 APP

命令行主机需要 Node.js 22 及依赖。以下示例只执行包中的 WASM，并把第 120 帧写入 PNG，适合自动化验证：

```sh
npm ci
node src/cli.js app.ast --profile fakepod-s31 --headless --frames 120 --screenshot result.png
```
`--profile generic` 为默认配置；`--profile fakepod-s31` 使用 FakePod S31 的 460×460 显示配置。`--width`、`--height` 或 `--resolution` 可覆盖画布尺寸，但不会更改 profile 的板型身份。S31 profile 当前描述设备身份、显示参数和当前真机的 16 MiB PSRAM 容量元数据；未确认的 CPU 频率、核心数和内部 SRAM 保持为 0。模拟器不开放 PSRAM feature，也不模拟真实 PSRAM 分配。460×460 GFX frame staging 按已验收的 211600 pixels / 1692800 bytes 事务总预算运行。PrismOS 公共 UI Shell 已通过 Linux 原生 C/LVGL 与 Qt offscreen 联合验收（[记录](docs/S31-DESKTOP-INTEGRATION.zh-CN.md)）；Windows 本机 EXE / Qt 可见窗口及 2048 五项本机交互由用户确认通过；真机、完整主题交互与资源发布仍需独立验收。

`--state` 指定持久化存储；`--wifi` 提供虚拟 Wi-Fi 状态，`--network` 允许使用主机网络。[输入回放与诊断](docs/replay.md)

## 检查

```bash
npm test
npm run check-sdk -- <SDK目录>
```

可选集成测试把包路径放进环境变量后再执行 `npm test`：

- `ASTER_SIM_2048_AST`
- `ASTER_SIM_IMUCUBE_AST`
- `ASTER_SIM_BREAKOUT_AST`
- `ASTER_SIM_SCENE_SETTINGS_AST`
- `ASTER_SIM_SCENE_SPRITES_AST`

`ASTER_SIM_REQUIRE_PACKAGES=1` 时，缺包会失败。

## 再到设备

```text
aster build <应用目录> --target xtensa --aot
aster deploy <应用>.ast --target xtensa --port <串口> --run
```

回放和诊断见 [docs/replay.md](docs/replay.md)。`--help` 列出全部参数。

## 输入与音频

确定性回放的 touch 事件可指定 `slot`，省略时使用 slot 0。桌面配置决定可用触点数量。系统提示音、APP 音效和背景音乐可随屏幕录制。连续音效、暂停和恢复的实现边界见 [音频说明](docs/continuous-audio.md)。
