# P1.3.3.0c.3 — PrismOS / Prism Sim ABI 4.5.0 兼容性审计

> 日期：2026-12-05  
> 审计分支：`work/0c-sdk-path-binding`  
> Prism Sim HEAD：`9a6d1c78c7ef7cc1164e58b1828c6d2b53704471`  
> SDK 契约基线：`cb12da0878bb51e969b0f6c587a7dbdba0082700`（ABI 4.5.0）  
> PrismOS 当前开发计划：v0.5.2（本审计只记录兼容性，不改固件 ABI）

## 1. 审计结论

Prism Sim 已经是一个覆盖面较广的 ABI 4.5.0 WASM APP 主机模拟器，但它不是 PrismOS 固件的完整仿真，也不是 S31 硬件模拟器。其可用范围分为三类：

1. **可用于 APP 逻辑/接口回归**：基础显示与 GFX、触摸/按键、定时器/事件、应用沙箱文件系统、KV、IMU 输入回放、基础图片绘制、部分音效、可选主机网络。
2. **仅为可配置夹具或简化模型**：Wi-Fi、摄像头、音频输入、系统时间、字体、后台音频输出、设备身份/内存信息。
3. **当前明确不支持或与硬件语义不同**：系统媒体播放器/蓝牙媒体链路、压缩音频流 API、真实蓝牙、真实 Wi-Fi/射频、真实 SD/FAT/USB MSC、S31 LCD/DMA/PPA/PSRAM/实时音频行为。

**重要：** Prism Sim 的 ABI 导入表与 SDK 快照相符，不代表每项 API 都有真实后端。若导入符号存在但返回 `-ENOTSUP`（-3）或 `-ENODEV`（-16），APP 仍可能成功装载，但对应能力不可用。APP 应以 `aster_system_has_feature()` 和返回值为准。

## 2. ABI 基线与仓库身份

| 项目 | 本次核对值 |
|---|---|
| Prism Sim 工作分支 | `work/0c-sdk-path-binding` |
| Prism Sim 提交 | `9a6d1c78c7ef7cc1164e58b1828c6d2b53704471` |
| `src/sdk-compat.json` ABI | `4.5.0` |
| SDK 固定契约提交 | `cb12da0878bb51e969b0f6c587a7dbdba0082700` |
| SDK 契约文件 | `contract/api.json`、`contract/lock.json`、`include/aster/*.h` |
| 契约同步 | `contract/api.json` 导入名与模拟器快照一致；`contractHashes` 锁定公开头文件 |
| 执行模型 | 只执行 AST 包中的 WASM；AOT payload 被忽略，不执行 RISC-V/Xtensa AOT |

本次以 `src/sdk-compat.json` 中的 `sdkCommit` 为准，不用 SDK main 的较新 HEAD 替代固定契约。

## 3. 兼容性矩阵

状态定义：
- **已实现（可回归）**：有明确宿主实现及对应测试；仍不等于硬件时序/电气行为一致。
- **模拟/受限**：有替代模型、固定夹具或受限配置；只能验证 APP 分支和数据处理。
- **不支持**：符号可链接但明确返回不支持，或能力位不开放。
- **需补验**：代码存在，但尚无针对 PrismOS/S31 的专门验证。

| API / 能力 | Prism Sim 现状 | 状态 | 对 PrismOS/S31 的差异与限制 |
|---|---|---|---|
| ABI / System Info | ABI 版本、feature bits、platform/board/soc/arch 由主机 profile 填充 | 模拟/受限 | 默认身份为 simulator / aster.simulator / portable-wasm；不是 S31 实测信息 |
| Display Info | 单显示器；宽高、逻辑尺寸、方向、60Hz、RGB565 信息 | 模拟/受限 | 默认 CLI 240×320；自定义分辨率只改变画布布局，不代表 CO5300、QSPI、TE 或实际刷新率 |
| Surface | create/acquire/present/flush；RGB565；scale-fit；panel-canvas 的近似实现 | 已实现（可回归） | 无真实 LCD DMA、PPA、cache flush、双缓冲交接和显示故障模型 |
| GFX | 0–7、9–12 绘图命令；图片句柄；文本；帧事务 begin/draw/end/cancel | 已实现（可回归） | Canvas 绘制不等同固件 C rasterizer；异步字体 pending 固定返回 0 |
| GFX 帧事务尺寸 | 非 P4 profile 的帧事务面积上限 153600 px；P4 230400 px | 需补验 | S31 460×460=211600 px，按当前非 P4 分支会超过 153600 px 上限；这是明确的 0c.4 前置缺口 |
| Touch | 触摸事件、稳定 slot、坐标映射、快照轮询；默认最多 2 点，可配置 1–5 点 | 已实现（可回归） | 浏览器多指输入和回放可测；没有 S31 触控控制器、噪声、采样率/中断时序模型 |
| Keys | 原始 key code edge event 与 held-key polling | 已实现（可回归） | 浏览器键盘映射不等于设备实体按键/电源键/HOME 手势 |
| Mouse | feature bit 默认开放 | 模拟/受限 | 没有独立 mouse ABI；需避免将 mouse feature 误解为硬件鼠标完整支持 |
| Timer / Event | one-shot/repeat timer、FRAME/TIMER/TOUCH/KEY/SYS 事件 | 已实现（可回归） | 使用 Node/performance 时钟或 replay clock，不模拟 RTOS 调度抖动 |
| IMU | accel+gyro；输入夹具/回放；10ms sample cache；sequence/timestamp | 已实现（可回归） | 可验证算法和事件响应；不模拟 S31 传感器方向、噪声、ODR、I2C 故障 |
| Camera | `--camera` 加载静态图像，提供尺寸和 RGB565 帧 | 模拟/受限 | 非实时摄像头；没有帧率、曝光、传感器控制、摄像头 DMA |
| Firmware Fonts | 可传入 CPFONT root，解析 CPFONT v4 字形、指标和位图 | 模拟/受限 | 未提供 CPFONT 时退回主机字体；不同 OS 字体回退会造成视觉差异；字体文件加载/缓存与固件 SD 路径不完全等价 |
| Image Decode | BMP/PNG/JPEG 解码，限制 16 MiB、最大 4096×4096 | 模拟/受限 | `aster_img_probe` 当前走完整 decode，不是 SDK 文档中的 header-only probe；`aster_img_render` 实现 V1，不覆盖设备 JPEG cover V2 快速路径 |
| App FS | /assets 只读；/data、/cache、/music、/sd 虚拟路径；权限检查；MemoryFS 或 `--state` 磁盘状态 | 已实现（可回归） | 不模拟真实 FATFS、SD 卡拔插、写保护、磨损、掉电一致性、USB MSC ownership |
| KV | per-APP KV 文件存储；原子临时文件 rename 的近似实现 | 已实现（可回归） | 默认 MemoryFS；`--state` 是主机磁盘，不等于 S31 TF/FATFS 持久化故障行为 |
| Audio Output / BGM | `start_file` 支持 WAV/MP3 入口；消息交给浏览器 Web Audio；pause/resume/seek/stop/volume/state | 模拟/受限 | 主机解码/播放路径，不等于 S31 I2S/DAC/蓝牙输出、欠载与实时优先级 |
| Audio Effects | WAV PCM16 效果；最多 4 handles；play_ex、loop、pitch/gain ramp、stop fade | 模拟/受限 | 有确定性 source-frame 时间模型和 Web Audio 输出；不证明设备混音器、PSRAM 占用或实时性 |
| Audio Input / Record | 仅提供 `--pcm-input` 静态 PCM 夹具 | 模拟/受限 | 不采集真实麦克风/ADC，也不模拟阻塞录音的硬件行为 |
| Audio Stream ABI 3.10 | 五个 stream imports 返回 -16；feature 18 不默认开放 | 不支持 | 无 32KiB ring、decoder window、underrun/buffering 状态机 |
| Wi-Fi | `--wifi` 开启模拟扫描/连接；固定 AP、RSSI、IP 状态 | 模拟/受限 | 不连真实 AP；连接操作即时成功，不模拟认证、DHCP、掉线、漫游或射频 |
| TCP/UDP/HTTP/HTTPS/MQTT/WS | `--network` 开启 Node 主机网络；要求 `net` 权限；有预算/队列/状态 | 模拟/受限 | 可验证协议逻辑及错误处理；网络环境、TLS 根证书、DNS、延迟和吞吐由主机决定；不等同设备网络栈 |
| Bluetooth | Bluetooth feature bit 不开放 | 不支持 | 无 BLE、A2DP Sink/Source、AVRCP、Classic scan/connect |
| System Media Player | player get_info/control/bt_list imports 明确返回 -3；feature 23 不开放 | 不支持 | HiFiPlayer 的设备级媒体服务、跨 APP 持续会话、蓝牙输出/频谱均无法在当前模拟器验证 |
| App Manager | catalog list/count/start/install/uninstall 的主机模拟 | 模拟/受限 | 安装/切换依赖提供的 package catalog；不等同 PrismOS 商城安装事务及固件 appmgr |
| PSRAM / Hardware Memory | 不开放 feature 13；WASM linear memory/主机 allocation diagnostics | 不支持（硬件层） | 可测 WASM heap 限制，不可据此推断 S31 内部 RAM/PSRAM、碎片、DMA 可用内存 |
| RTC / Time | 系统时间结构；普通运行取主机时间，replay 可固定 epoch | 模拟/受限 | 无设备 RTC 电池、时区配置和时钟校准误差模型 |

## 4. 当前最重要的差异 / 缺口

### 4.1 S31 460×460 图形事务会撞到非 P4 面积上限

`src/graphics.js` 中 frame begin 限制为：
- profile SOC 为 `esp32p4`：最多 230400 pixels；
- 其他 SOC：最多 153600 pixels。

S31 面板画布面积为 460×460 = 211600 pixels。因此，即使通过 CLI 设置 460×460，自身 frame transaction 仍会被当前非 P4 上限拒绝。不要仅修改 profile 的 SOC 字符串伪装 P4；应新增明确的 `fakepod-s31` profile/能力字段，并由该 profile 设定经 PrismOS 设计确认的 staging 上限/内存预算。

### 4.2 媒体播放器和蓝牙没有模拟后端

`aster_player_get_info`、`aster_player_control`、`aster_player_bt_list` 明确返回 -3；feature 23 不开放。Bluetooth feature 8 也不开放。不能把网页音频播放或 APP 音效测试描述为媒体播放器/A2DP/AVRCP 兼容性验证。

### 4.3 连续压缩音频流没有实现

五个 `aster_audio_stream_*` import 当前统一返回 -16，feature 18 不开放。已有 audio effects 连续播放测试只覆盖效果声源时间轴，不等同 MP3 stream ring-buffer/decoder 生命周期测试。

### 4.4 图像 API 不是固件常数内存实现

模拟器使用主机内存解码完整 BMP/PNG/JPEG，单文件上限 16 MiB、最大 4096×4096。SDK `img.h` 描述的固件路径是从 sandbox 流式解码；而当前 probe 也会完整解码。此处只可用于图片格式/显示逻辑验证，不可用来评估固件内存峰值或 4K 图像性能。

### 4.5 字体视觉一致性依赖外部 CPFONT

提供 firmware font root 时，模拟器可读取 CPFONT v4；未提供时会用主机 Canvas 字体。即使两者都能显示文本，缺字、字距、baseline、抗锯齿和 fallback 仍可能不同。正式兼容回归应显式提供与 PrismOS 固件同一来源/哈希的 CPFONT 文件，并单独核对两套 HiFi 动态歌词字体（paper-serif / paper-bold 属 APP 私有字体资源，不等同系统 CPFONT）。

### 4.6 存储模拟不能覆盖 SD/FAT/USB MSC 安全

MemoryFS 和主机 `--state` 仅验证 APP sandbox API。它无法验证 S31 的 FATFS、USB MSC 挂载/卸载、文件系统并发访问、拔卡/掉电或 CHKDSK 事件。此类问题必须在固件/真机层验收。

## 5. S31 460×460 profile 当前状态

P1.3.3.0c.3.2 已在 standalone WASM host 中建立 `fakepod-s31` profile，CLI 使用 `--profile fakepod-s31` 选择，默认画布 460×460。配置与未知值说明见 [FakePod S31 设备 Profile](FAKEPOD-S31-DEVICE-PROFILE.zh-CN.md)。

当前已写入 profile 并可通过 ABI 查询：
- platform=`esp-idf`、board=`fakepod-s31`、soc=`esp32-s31`、arch=3（RISC-V）。
- N16R8 容量元数据：flash=16 MiB、external RAM=8 MiB。
- 未确认的 CPU 频率、核心数、internal SRAM、DPI 维持 0，不用猜测值填充。
- 显示尺寸 460×460、RGB565、nominal refresh=60 Hz；CO5300、QSPI 80 MHz、TE 59.86 Hz 仅作为模拟器 profile metadata，不属于 ABI display struct 字段。
- Touch 以 2 点作为模拟输入 fixture，不宣称物理触控 IC 上限。PSRAM feature 仍关闭；容量元数据不代表主机有 PSRAM allocator。
- 当前 GFX frame staging 仍为 153600 pixels；460×460（211600 pixels）完整 frame transaction 仍被拒绝，留待 0c.3.3 完成有依据的预算后调整。

边界：
- 此 profile 当前只接入 `src/cli.js` standalone WASM host。桌面 Python/Qt launcher 的 profile 是另一条启动路径，尚未接入 fakepod-s31。
- `--resolution` / `--width` / `--height` 只覆盖画布尺寸，不改变 board/soc/arch/feature identity。
- 不模拟 CO5300/QSPI/TE 实际电气行为、LCD DMA/PPA、PSRAM 物理分配或实时触摸时序。
- CI 通过只代表主机测试通过，不代表 S31 固件构建或真机验收。


## 6. 建议执行顺序（0c.3 审计之后）

| 顺序 | 工作项 | 建议范围 | 完成标准 |
|---|---|---|---|
| 0c.3.1 | 固定 ABI 4.5.0 差异清单 | 将本文件作为审计基准；每项注明可模拟/夹具/硬件专属 | 不把 stub 当作实现 |
| 0c.3.2 | 明确 S31 profile contract | board=`fakepod-s31`、soc/arch/尺寸/方向/feature map/触点数/内存参数 | profile 字段来自 PrismOS 板级配置或明确标注待确认 |
| 0c.3.3 | 460×460 GFX frame staging 预算 | 重新设计面积上限，不能按屏幕面积简单放大而忽略 host/PSRAM/guest 预算 | 460×460 transaction 有测试；预算和拒绝边界可解释 |
| 0c.3.4 | 加强字体/图像一致性 | 固定 CPFONT 测试资源；测试 CPFONT、PNG/JPEG/BMP；标注 V2 cover path 缺失 | 视觉差异和解码语义有测试 |
| 0c.3.5 | 设备专属能力标注 | player/BT/audio-stream/PSRAM/real Wi-Fi/SD 以 unsupported 或 fixture 显示 | feature bits 与实际后端一致 |
| 0c.3.6 | 建立分层验收矩阵 | WASM host tests / S31 firmware build / S31 hardware acceptance 分开报告 | 不用主机 PASS 替代实机 PASS |

## 7. 本阶段明确不做

- 不实现真实蓝牙、A2DP/AVRCP 或系统媒体播放器；
- 不模拟 S31 LCD DMA/PPA/TE、PSRAM 物理内存、I2S 实时性；
- 不把主机文件系统当作 SD/FATFS/USB MSC 的正确性证明；
- 不改 ABI 4.5.0，不添加新的 aster_* import；
- 不通过伪装为 P4 profile 绕过 S31 staging 内存预算；
- 不将 HiFiPlayer 动态歌词私有字体与系统 CPFONT 混为一谈。

## 8. 参考源码与测试

**Prism Sim（本分支）**
- `src/sdk-compat.json`：ABI、SDK commit、imports、头文件哈希与字体 metrics。
- `src/host.js`：system/display/input/surface/GFX/IMU/camera/time/appmgr imports、feature flags、profile 默认值及 WASM 生命周期。
- `src/graphics.js`：RGB565、BMP/PNG/JPEG、GFX commands、frame transaction 与面积限制。
- `src/peripherals.js`：audio effects、background audio、Wi-Fi stub。
- `src/storage.js` / `src/memory-fs.js`：sandbox FS、KV、MemoryFS。
- `src/network.js` / `src/net.js` / `src/http.js` / `src/mqtt.js` / `src/ws.js`：可选主机网络。
- `src/firmware-fonts.js`：CPFONT v4 字形读取。
- `test/gfx-frame.test.js`、`test/fonts.test.js`、`test/multitouch.test.js`、`test/imu.test.js`、`test/memory-storage.test.js`、`test/audio.test.js`、`test/continuous-audio.test.js`、`test/network.test.js`、`test/http.test.js`。

**Prism SDK（固定契约提交）**
- `contract/api.json`、`contract/lock.json`；
- `include/aster/display.h`、`surface.h`、`gfx.h`、`input.h`、`imu.h`、`img.h`、`fs.h`、`kv.h`、`audio.h`、`audio_stream.h`、`player.h`、`system.h`、`event.h`。

**PrismOS**
- `docs/DEVELOPMENT_PLAN.zh-CN.md` 第 13 章：仓库职责、0c 阶段边界和跨仓库验收原则。

---
本审计是代码静态审查与现有主机测试证据整理，不代表本轮已执行完整本地 `npm test`，也不代表 S31 真机验收。