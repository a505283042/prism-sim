# PrismOS Python 系统模拟器

## Fairy 固定素材目录（S31 长期使用）

所有正常 Fairy 开发都统一使用：

```text
prism-sim/state/desktop/fakepod-s31/shared/sd/aster/themes/prism.fairy/
```

在 Animation Studio 中直接导出到上面的主题目录（以 manifest.json 位于 prism.fairy 根目录为准）。如果导出器要求 SD 根目录，选择 `prism-sim/state/desktop/fakepod-s31/shared/sd`。保留现有音乐、APP、KV，禁止不同开发阶段更换日常素材路径。

```powershell
py -3.13 desktop/fairy_assets.py --auto
py -3.13 desktop/main.py --profile fakepod-s31 --scene-runtime
```

首次迁移：工具只在唯一有效旧资源包时复制，保留原文件；已有合法固定包则直接使用。若有多个旧包或导出在其他地方，用 `--source "完整 prism.fairy 目录或 SD 根目录"` 显式导入。不覆盖现有目录、不生成测试方块。GUI 提供 Fairy/FLUX、切换主题和素材目录按钮，并查询实际已切换主题；错误显示到日志。

以下历史阶段中的 `--state` 命令只适用于独立回归测试，不用于日常运行。正常启动不加 `--state`，不同分支仍使用同一个固定目录。


从源码构建时，将 `prism-sim` 和 `PrismOS` 放在同一父目录（也可显式选择已支持的旧 Aster 源码）。便携包已包含桌面核心和运行依赖。

此入口使用 PySide6 原生窗口，不启动网页服务器或 WebView。Launcher、卡片动画、手势、下拉设置、Wi-Fi 设置页、启动画面和首次开机进度页直接编译固件 C/LVGL 源码，通过 `aster_device`、`aster_os`、`aster_services` 端口接入桌面。APP 继续由已有 Node/WASM 运行时执行，独立进程异常或超时后可返回桌面。APP 文本读取虚拟 SD 卡上的 CPFONT v4，与设备使用相同字形、整数宽度和基线。

## 安装与运行（Windows）

建议 Python 3.12、Node.js 22+、WSL Ubuntu（默认发行版名为 Ubuntu-22.04，可用 `--wsl` 指定实际注册名称），以及相邻的完整固件仓库（含 LVGL）。首次构建使用 WSL CMake 和 MinGW；构建后的界面核心是 Windows 原生 EXE。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r desktop/requirements.txt
npm ci
wsl -d Ubuntu-22.04 -- sudo apt-get install cmake gcc-mingw-w64-x86-64-posix ffmpeg
.venv\Scripts\python.exe desktop/build_native.py
.\aster-desktop.cmd
```

完成上述构建后可双击 `aster-desktop.cmd`。FFmpeg 用于录屏：优先采用 Windows PATH 中的版本，否则使用 WSL FFmpeg。Node.js 构建时复制到忽略目录 `.tools/desktop/`；也可以用环境变量 `ASTER_SIM_NODE` 指定路径。

## 设备与虚拟 SD 卡

- FakePod S31：460×460、RISC-V、CO5300、虚拟加速度计与陀螺仪。
- P4：480×480、RISC-V 商城目录、最多五触点。
- lckfb：240×320、Xtensa 商城目录、最多两触点。APP 声明横屏时自动交换宽高，退出后恢复桌面方向。
- FakePod Nano Pro：460×460、RISC-V、两触点模拟夹具。Qt APP 子进程通过命名 Profile 复用 standalone S31 Host 的身份、能力和 GFX 预算。原生核心已接入 PrismOS 公共 UI Shell，并通过 Linux Qt offscreen 联合验收；Windows 可见窗口及 2048 APP 本机交互已由用户确认通过。
- 可修改宽高后点“应用尺寸”，范围 240..1280；倍数 1×/2×/3×只影响窗口显示。准备完某个设备后，也可保留其设备配置修改尺寸来检查布局。

每个配置的卡独立保存在 `state/desktop/{osptek-p4,lckfb-s3,fakepod-s31,custom}`，包含已安装程序、资源、存档、KV 和字体。支持 `--state <目录>` 隔离演示数据。安装使用独立目录保存新一代程序和资源，再原子替换注册表；更新保留应用数据。

空卡显示真实首次开机 UI。点“开始设置”后，在桌面输入资源服务器地址，默认源与 CA 读取固件 `config/distribution.json`。模拟器使用电脑网络；屏幕热点和二维码是模拟信息，不会创建电脑无线热点。下载支持断点续传、长度/SHA-256 检查和校验成功后替换文件；字体与商城完成后进入 Launcher。`--seed-local` 是开发捷径，复制本地固件字体并导入 APPS 已编译商城，不进行首次下载。

“安装 APP”可导入包含 WASM 的 `.ast`，并可指定配套外部资源目录；商城可以通过真实 HTTP(S) 下载。P4/lckfb/S31 配置上报对应 board/arch，使商城选取对应硬件目录；桌面执行包中的 WASM，忽略硬件 AOT。纯 AOT 包无法在桌面运行。

本地导入会显示独立的安装进度窗口：检查包、读取资源、复制程序与资源、提交结果；显示百分比、已复制大小、当前文件和用时。成功后保留“安装成功”结果，可点“打开应用”或“完成”；失败显示具体错误，失败的新版本不会覆盖之前的注册表。

## 一键编译、安装、运行（S31 开发）

在已通过原生桌面验收的 Windows 环境中，从 `prism-sim` 根目录运行：

```powershell
.\prism-desktop.cmd --wsl Ubuntu --build --app ..\prism-sdk\apps\game.2048
```

`prism-desktop.cmd` 默认 S31；也可指定其他 `--profile`。WSL 发行版名须使用本机实际名称。SDK 默认选择相邻 `prism-sdk`，路径优先级：`--sdk <路径>` → `ASTER_SDK` → 兼容别名 `PRISM_SDK` → 相邻 `prism-sdk`。原生固件构建使用 `--firmware` → `ASTER_FIRMWARE` → 兼容别名 `PRISM_FIRMWARE` → 相邻 `PrismOS`。不隐式回退旧仓库。SDK 需已配置 Python/WASM 工具链；WSL 优先使用 SDK 的 `.venv-linux/bin/python`。源码变化后退出旧窗口、再次执行同一条命令。独立 WASM 产物放在 APP 工程的 `build/prism-sim/dist/<target>/<id>.ast`；不会覆盖正式 AOT 包，也不部署到设备。编译失败则停止，不启动旧包。内嵌资源由 SDK 打包，外置资源仍用 `--resources <包含 assets 的目录>` 明确指定。

完整流程参见 [S31 APP 开发工作流](../docs/S31-APP-DEV-WORKFLOW.zh-CN.md)。

## 命令行快速调试

可以从任意工作目录执行启动脚本。传入已编译工程目录时，根据 `--profile` 查找 `dist/riscv/<id>.ast` 或 `dist/xtensa/<id>.ast`，并自动导入旁边的 `resources` 目录；成功后直接运行 APP：

```powershell
& 'G:\proj\aster\aster-sim\aster-desktop.cmd' --profile p4 --app 'G:\proj\aster\aster-apps\GoldMiner'
& 'G:\proj\aster\aster-sim\aster-desktop.cmd' --profile lckfb --app 'G:\proj\aster\aster-apps\GoldMiner'
```

也可以明确指定安装包和资源根目录（选到包含 `assets` 的那层）：

```powershell
& 'G:\proj\aster\aster-sim\aster-desktop.cmd' --profile p4 --app 'G:\proj\aster\aster-apps\GoldMiner\dist\riscv\aster.goldminer.ast' --resources 'G:\proj\aster\aster-apps\GoldMiner\dist\riscv\resources'
```

在 APP 工程当前目录，可写 `--app .`；仅含内嵌资源的包不需要 `--resources`。不带 `--build` 的此命令使用已有构建产物，不自动调用 SDK 编译；修改源码后先重新编译，再执行同一命令会安装新产物。程序和资源会持久保存，更新保留存档。`--app` 调试模式会直接准备本地字体、跳过首次联网准备；不指定 `--app` 则保持正常首次开机流程。需要隔离调试数据时添加 `--state <目录>`。

## S31 HiFiPlayer 调试

S31 Qt 桌面默认启用独立系统媒体服务，使用电脑的 Qt 音频后端真实播放本地 MP3/WAV/FLAC。把音乐（可含同名 LRC 和封面）放入 `state/desktop/fakepod-s31/shared/music/`，或在工具栏“音乐”中打开虚拟曲库目录。SDK APP 源码使用原有 ABI 4.5 的 `aster_player_*` 接口，无需改写 HiFiPlayer：

```powershell
.\prism-desktop.cmd --wsl Ubuntu --build --app ..\prism-apps\HiFiPlayer
```

HOME 后系统媒体继续播放当前曲目，并按系统队列模式自动续播，重新打开 APP 时接收当前播放状态；“音乐 → 停止后台音乐”可主动停止。系统队列支持顺序、全部循环、单曲循环、随机四种模式（`SET_QUEUE_MODE`/`reserved[3]`），模式持久化到设备卡 `system-media-queue`；`NEXT`/`PREVIOUS` 也由系统队列处理。切换设备/重新应用尺寸、关闭模拟器会停止。界面与工具栏跟随系统 DPI 缩放，模拟器画面按物理像素整数倍（1×/2×/3×）最近邻渲染，避免 150% 等非整数系统缩放下发虚。使用 `--no-media-player` 可关闭此服务；独立 Node/replay Host 不启用。无真实蓝牙设备、硬解、I2S 或频谱仿真，禁止用桌面性能代替真机。详情见 [S31 系统媒体服务](../docs/S31-MEDIA-PLAYER.zh-CN.md)。

## 操作和导出

鼠标模拟单指；Windows 触屏提供多指事件。松手、失焦时释放触点。Launcher 的滑动、拉开应用和下拉设置沿用固件手势逻辑。工具栏“虚拟 IMU”可实时调整三轴加速度（m/s²）和角速度（°/s），并触发一次摇动样本序列或恢复水平；样本通过现有 sensor 输入消息注入运行中的 APP，`aster_imu_read`、`aster_accel_read`、`aster_gyro_read` 可读取。工具栏“主页”或 Escape 可退出 APP；“日志”显示运行错误和 APP 输出。

“截图”导出原始屏幕分辨率 PNG；“录屏”导出 30 FPS H.264 + AAC 立体声 MP4，仅录制屏幕内容，不含工具栏。快捷键 Ctrl+Shift+S / Ctrl+Shift+R。音轨包含模拟器内的系统提示音、APP 音效、旧背景音乐以及系统媒体服务（HiFiPlayer）播放的本地音乐；系统媒体 PCM 由 Qt 转为 48 kHz 立体声 S16LE 后与其余音轨混合，遵循系统音量、暂停、跳转和自动下一首；不会采集麦克风或电脑其他程序的声音。没有声音输出设备时也可录制内部音频。

音频按视频使用的单调时钟写入临时 PCM 文件，空闲时补静音，内存不随录像时长增长。结束后后台合成为 48 kHz / 192 kbps AAC，界面显示“正在导出…”，完成后替换目标 MP4；失败保留临时目录供恢复。切换尺寸前应结束录像；APP 改变屏幕方向时自动结束当前片段。推荐偶数宽高，以满足 YUV420 编码要求。

## 验证和边界

```powershell
node --test test/*.test.js
.venv\Scripts\python.exe -m unittest discover -s desktop -p "test_*.py" -v
```

窗口集成测试在 Qt offscreen 环境启动真实 EXE 和 APP 子进程，验证 P4/lckfb 卡隔离、TouchTest 第五触点、返回桌面、自定义尺寸、PNG 和 MP4 导出。音频测试同时播放背景音乐和原生混音器音效，验证重采样、暂停/恢复、导出 AAC 音轨、两路测试频率以及音画时长；还检查静音间隔、音量和时间轴。产物在 `build/desktop-artifacts/`。首次下载测试验证续传、损坏拒绝和 HTTPS 降级拒绝。

这是系统 UI 与 APP 行为模拟器，不是 ESP32 CPU/内核模拟器。电脑 FPS、内存和下载速度不能代表实机；Wi-Fi、相机及引脚时序也不属于硬件仿真。虚拟 IMU 提供可重复的软件传感器输入，不模拟真实 MEMS 噪声、采样抖动、姿态融合或物理运动。Wi-Fi 页展示虚拟状态，真实请求使用电脑网络；音频输出设备和系统字体之外的自带位图、解码结果也可能存在平台差异。安装事务使用桌面文件系统，本地导入的进度和结果使用 Qt 窗口，商城内发起的安装阶段仍显示在工具栏状态栏，尚未复用实机的完整安装详情页。首次开机下载页则复用实机 UI。

2026-11-14：配套接口固件已分别在 P4/IDF、lckfb/Zephyr 烧录，自检和 OBS 商城目录加载通过，用户确认两块板的画面、文字和触摸正常。


板型配置使用 `--profile fakepod-s31`（FakePod Nano Pro，ESP32-S31，CO5300，460×460）、`--profile osptek-p4`（鱼鹰光电 P4C5，ST7102，480×480）与 `--profile lckfb-s3`（立创 ESP32-S3 实战派，240×320）。旧 `p4`、`lckfb` 参数仍是这些具体板型的兼容别名，不能用于代表同芯片的新板。
共享 Launcher 的可选电源接口由桌面后端链接；桌面尚未实现的电源/蓝牙能力不对界面宣称支持。

## P1.4.1a：外部桌面布局（开发预览）

需使用与本分支配套的 PrismOS 源码提交 `c590f0ee4f226a25a2aa19b758d04db6e88b5445` 或其仅更新工作区锁与文档的后续提交。默认构建不启用预览，也不影响原有 FLUX/Probe 主题。Windows PowerShell（仓库根目录）：

```powershell
.\.venv\Scripts\python.exe desktop/build_native.py --wsl Ubuntu --firmware ..\PrismOS --external-theme-poc
$state = Join-Path $PWD 'state\p1-4-1a'
$theme = Join-Path $state 'fakepod-s31\shared\sd\aster\themes\prism.preview\desktop'
New-Item -ItemType Directory -Force $theme | Out-Null
Copy-Item .\desktop\fixtures\external-theme\layout.json (Join-Path $theme 'layout.json')
.\prism-desktop.cmd --wsl Ubuntu --profile fakepod-s31 --state $state --theme-poc
```

预览模式使用本地固件系统字体，无需先安装商城。安装一个现有 WASM APP，再用列表启动、主页返回。外部布局采用 schema 1 的受限 JSON，支持时钟、分页 APP 列表、返回 FLUX 和可选标题、颜色及组件顺序；仅为 460×460 预览。重新启动或重新挂载主题读取布局；无效、缺失文件回退 FLUX。预览文件仅是本机开发夹具，不是生产主题安装包，不运行脚本，不包含字体，也未接入商城或物理设备。Linux CI 使用真实 LVGL 核心测试文件驱动布局、点击启动事件、H/R 前后台交接、持久化及失败回退。


### P1.4.2d.1：统一 UI 场景引擎（Windows / native host）

本分支 scene-engine 构建只有通用 `prism.scene` 数据引擎和 FLUX 启动/救援，不使用旧 Storybook schema 1 或 preview/layout.json。物理固件的已有主题暂保留，直到真机门通过。可用相同 renderer 切换不同的 schema 2 主题 ID，无须每个主题编译不同 C 代码。菜单按钮、位置、配色由 manifest.ui 定义，真实系统操作仍在 UI owner。旧 Storybook 包需要重新制作为分层 schema 2 资源；正式原画尚未完成。

Windows PowerShell（在 prism-sim 仓库根目录；独立虚拟 SD）：

```powershell
.\.venv\Scripts\python.exe desktop/build_native.py --firmware ..\PrismOS --wsl Ubuntu --scene-engine
$state = Join-Path $PWD 'state\p1-4-2d1'
$sd = Join-Path $state 'fakepod-s31\shared\sd'
.\.venv\Scripts\python.exe desktop/make_scene_engine_fixture.py --sd $sd --firmware ..\PrismOS --id prism.scene-test
.\prism-desktop.cmd --wsl Ubuntu --profile fakepod-s31 --state $state --scene-theme prism.scene-test --scene-cache-mib 1 --scene-minute 600
```

这个 fixture 是彩色几何诊断块，不是最终正式主题，不覆盖已有目录。可再生成 `--id prism.scene-test-b --variant b`，以 `--scene-theme prism.scene-test-b` 启动，验证不同主题数据、同一引擎。使用 `--scene-theme prism.storybook` 选择以后制作的手绘主题；`--storybook` 只作为命令行简写，不接受旧资源。每次启动指定资源 ID；shell 路由 KV 不是具体资源 ID，后续完善通用主题管理器。下拉天气/五时段，音乐预览、动画冻结、主题缓存按钮显示实际 native resident/peak。缓存 1/2/3 MiB，默认 2 MiB；文件长度、遮挡、峰值及数据身份严格检查。在同一引擎中试验景物、云、天体、人物、雨伞、雾等数据层，不做全屏压暗。雨雪程序粒子保留，雾由独立素材定义。未知/旧/缺文件/超预算回退 FLUX，不涉及真机、生产发布、网络天气。

详见相邻 PrismOS 的 docs/SCENE_ENGINE.zh-CN.md。独立的旧外部布局试验构建参数仍仅用于此前阶段，不属于本次正式引擎的格式。


### P1.4.2d.3 角色、遮罩、光照预览

使用 `--scene-engine` 构建，`--scene-theme prism.actor-test` 启动。先以独立 state 生成纯色诊断素材，不覆盖 Storybook（真实美术需另外制作）：

```powershell
cd D:\ESP32\prism-sim
$state = Join-Path $PWD 'state\p1-4-2d3'
$sd = Join-Path $state 'fakepod-s31\shared\sd'
.\.venv\Scripts\python.exe desktop/build_native.py --firmware ..\PrismOS --wsl Ubuntu --scene-engine
.\.venv\Scripts\python.exe desktop/make_scene_engine_fixture.py --firmware ..\PrismOS --sd $sd --id prism.actor-test --variant actors
.\prism-desktop.cmd --wsl Ubuntu --profile fakepod-s31 --state $state --scene-theme prism.actor-test --scene-minute 600
```

工具栏“角色”选择人物/动物编号，动画开关控制淡出淡入与位移；主题缓存查看实际峰值，时段可预览局部混色、遮挡及夜灯。素材生成器不覆盖已有主题目录，重复生成请另选 state。原生测试 `smoke_scene_engine.py` 加入遮罩、角色 Alpha/独立切换、缓存和 APP 返回检查。本轮不包含独立角色包安装器、Scene Studio 新导出器或正式原画。


### P1.4.2d.4 轻量级 2D 合成后端

保持 schema 2 资源不变，使用 `--scene-renderer 2d` 选择实验合成器。默认 `lvgl` 作为对照。建议首次使用 2 MiB，实际峰值可通过“主题缓存”查询；2D 输出画布额外占 423200 B，已明确计入预算。未着色的精灵直接使用 packed RGB565A8。工具栏“重绘统计”显示最近场景合成矩形/像素、累计全屏合成次数和有效更新次数，不等于实际 LCD 刷新吞吐。

```powershell
cd D:\ESP32\prism-sim
.\.venv\Scripts\python.exe desktop/build_native.py --firmware ..\PrismOS --wsl Ubuntu --scene-engine
$state = Join-Path $PWD 'state\p1-4-2d4'
$sd = Join-Path $state 'fakepod-s31\shared\sd'
.\.venv\Scripts\python.exe desktop/make_scene_engine_fixture.py --firmware ..\PrismOS --sd $sd --id prism.actor-test --variant actors
.\prism-desktop.cmd --wsl Ubuntu --profile fakepod-s31 --state $state --scene-theme prism.actor-test --scene-renderer 2d --scene-cache-mib 2 --scene-minute 600
```

测试资源不覆盖正式 Storybook。首次生成后可以直接重复启动；如需重生成，使用新 state。该阶段不需要更新已有用户手绘 PNG 或角色清单，也不烧录 S31。真机条带输出及硬件加速后续验证。



### P1.4.2d.5 — 长动画与资源驻留

使用同名 d.5 firmware/simulator 分支（schema 2 保持不变），建议 `--scene-renderer 2d --scene-cache-mib 2`。主题目录没有固定总容量门；清单与文件仍严格预检。1–2 帧整载，3–1024 帧使用每图层两个 bank，按当前帧 seek，成功后发布，非活动资源不驻留；2D 未着色帧 packed 3B/pixel，参考 renderer/着色层 expanded 4B/pixel。缓存统计是实际 resident/peak，不是磁盘文件总长。预算继续保留 16KiB scratch、最高 3MiB；2D 额外画布计入。原生 smoke 增加 60/120 帧两天气资源、实际像素变化、缓存不随文件帧数增长、hide/remount、截短非活动文件拒绝。同步 UI owner 需求读仍有 I/O 延迟风险，未完成异步预取或 S31/QoS 实测。

### P1.4.2d.7 路径与远近缩放（诊断）

同名 firmware/simulator 分支，使用 `--scene-renderer 2d`。独立 state，不覆盖已有 Storybook 素材。以下诊断为彩色矩形（不是手绘鸟）；用于检查进出屏、逐帧动作、变大小、遮挡与局部刷新。正式鸟素材由 Scene Studio 后续编辑器或手写 schema 2 track 导入。

```powershell
$state = Join-Path $PWD 'state\p1-4-2d7'
$sd = Join-Path $state 'fakepod-s31\shared\sd'
.\.venv\Scripts\python.exe desktop/build_native.py --firmware ..\PrismOS --wsl Ubuntu --scene-engine
.\.venv\Scripts\python.exe desktop/make_scene_engine_fixture.py --firmware ..\PrismOS --sd $sd --id prism.path-test --variant paths
.\prism-desktop.cmd --wsl Ubuntu --profile fakepod-s31 --state $state --scene-theme prism.path-test --scene-renderer 2d --scene-cache-mib 2 --scene-minute 600 --scene-weather clear
```

路径有 2–8 组位置/比例/透明度关键帧、锚点；实际图像每帧仍来自源文件，不保存缩放后的副本。仅 native Prism2D 支持；LVGL 对照后端回退。真实 S31、音频并发及功耗尚未验收。

### P1.4.2d.9 可配置场景时间轴
原生 core 需与 PrismOS d.9 同一版本重新构建。可沿用 `--scene-minute 600`，
例如 `450`（上午）、`810`（午后）、`660`（正午）、`1170`（夜晚）。
时间轴读取主题清单，预览分钟只覆盖时钟，不改变系统时间。不同时间段可指向同一个
RGB565 文件，仍可独立配置 sprite 显隐、前景着色和日夜文字。静态背景一次仅驻留一张。
诊断夹具：`python desktop/make_scene_engine_fixture.py --sd <isolated-sd> --id prism.timeline-test --variant timeline`。
时间下拉框从当前主题的 timeline 读取时段起点（09 个默认时段有中文名），旧五时段主题仍使用原预设。点击「时间」拖动 0–1439 分钟，实时发送 D 预览，取消恢复原选择；真实时间选项仍可恢复系统时钟。


### d.10：四张天气底图

使用 d.10 PrismOS 源码重新构建 `desktop/build_native.py --firmware ../PrismOS --scene-engine`。Scene Studio v0.7 导出 sky.rain.day / sky.rain.night / sky.snow.day / sky.snow.night。沿用 `--scene-minute`、`--scene-weather rain|snow` 和 d.9 时间/天气预览控件。600/1320 分钟分别测试白天/夜晚，天气恢复 clear 即返回正常时间底图。天气背景不占 sprite 槽、不增加第二份底图缓存。native CI 新增 LVGL 和 2D 的天气实际像素切换、未激活天气文件缺失拒绝及缓存检查；Windows/S31 需实测。

## P1.4.2d.11 统一运行基线

`py -3.13 desktop/build_native.py --firmware ../PrismOS --scene-engine --fairy --wsl Ubuntu` 同一 native core 同时编译 scene schema 2 和原 Fairy 实验。`F prism.<id>` 选择 schema 2 数据根，`M prism.scene` 进入，`M fairy` 切换旧 Fairy；`FA stats` / `FA day` / `FA night` 查询和控制 Fairy，单 Fairy 构建仍兼容原 F 命令。Probe 不再编译。原私有 SD 资源不需覆盖。`desktop/smoke_unified_runtime.py` 验证直接切换、缓存独占与回收；native PASS 不是 S31 实机性能证据。
