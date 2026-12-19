# FakePod S31 设备 Profile

## 使用方式

独立 WASM APP 主机：

```powershell
node src/cli.js app.ast --profile fakepod-s31
node src/cli.js app.ast --profile fakepod-s31 --headless --frames 120 --diagnostics out/s31.json
```

`--profile fakepod-s31` 选择设备身份与默认 460×460 画布。显式 `--width`、`--height` 或 `--resolution` 只覆盖画布尺寸，不改变 profile 的板型身份。未指定 profile 时保持旧默认 `generic`（240×320）。

## ABI 可见身份

| 字段 | 当前值 | 依据/说明 |
|---|---|---|
| platform | `esp-idf` | PrismOS 固件平台 |
| board | `fakepod-s31` | 项目板型标识 |
| soc | `esp32-s31` | 沿用项目目标名称，不改写成 ESP32-S3 |
| cpu_arch | `3`（RISC-V） | 0a 阶段 RISC-V AST/AOT 部署目标 |
| cpu_freq_hz | `0` | 未固定权威板级值 |
| cpu_count | `0` | 未固定权威板级值 |
| ram_internal | `0` | 未固定权威板级值 |
| ram_external | 16 MiB | 当前 S31 实机内存日志显示空闲 PSRAM 超过 14 MB；修正先前 N16R8 元数据 |
| flash_size | 16 MiB | 保留现有板级元数据，实机完整配置待再次核验 |

PSRAM 容量作为设备信息返回，不代表模拟器实现了 PSRAM allocator。feature bit 13（PSRAM）仍关闭；本 profile 不模拟物理 PSRAM、DMA-capable heap、碎片或实时内存压力。

## Display ABI

| 字段 | 值 |
|---|---|
| app width / height | 460 × 460 |
| native pixel format | RGB565（`0x1002`） |
| supported formats | RGB565 |
| dpi_x100 | 0（未知） |
| nominal refresh_rate | 60 Hz |
| orientation | portrait code（ABI 没有 square 枚举） |
| controller | CO5300（profile 元数据） |
| interface | QSPI（profile 元数据） |
| QSPI clock | 80 MHz（profile 元数据） |
| TE | 59.86 Hz（profile 元数据） |

ABI display info 不包含 controller、QSPI clock 或 TE 字段，因此后三项只出现在模拟器 ready metadata，不伪装成 ABI 字段。60 Hz 是名义显示刷新值；TE 频率和真实 LCD/DMA/扫描时序不由主机画布模拟。

## 输入与能力

- touch feature 开放；当前模拟输入 fixture 提供 2 个触点。真实触控 IC 的最大触点数、采样率和噪声尚未由本 profile 固定。
- display、filesystem、framebuffer feature 开放。
- audio-out/audio-effects 在默认音频启用时按现有主机音频后端开放；`--no-audio` 会关闭。
- Wi-Fi 仅在 `--wifi` 时开放，且是模拟连接状态；`--network` 代表主机网络，不代表设备 Wi-Fi 射频。
- Bluetooth、media-player、audio-stream、PSRAM、camera、RTC、accelerometer、gyroscope 等不因 S31 身份而自动开放；需要独立的可验证后端后再加 feature。

## Surface flags 与 RGB565 backing-store

当前 Host ABI 的合法组合：

- 全屏 460×460 surface 请求 no-copy flag（bit 0）时，Host 才会授予 flags=1；该分支不分配 RGB565 ptr，\`aster_surface_acquire()\` 返回 ptr=0。
- APP-owned surface 使用 flags=0；调用 \`aster_surface_acquire()\` 时，Host 分配 RGB565 backing-store，并返回非零 ptr。
- 部分尺寸 surface 即使请求 flags=1，也不会获得 no-copy flag；Host 将其作为 flags=0 APP-owned surface 处理。

因此，当前 ABI 不会产生 flags=1 且 ptr 非零的 surface。S31 full-panel no-copy 路径不会执行 RGB565 syncIn；不能把人为构造的 flags=1 + ptr 非零测试当作真实设备路径。

## 当前 GFX 预算

`frameMaxPixels=211600`，事务总预算 1692800 bytes（两张 RGBA 画布），保持既有 S31 Host 460×460 事务验收逻辑不变，不是设备物理 RAM 预算。

## 变更原则

1. profile 只放已确认的身份/能力；未知 CPU 频率、核心数和内部 SRAM 用 0 表示。
2. 设备物理容量元数据与模拟器实际可用能力分开；feature bit 只在有对应模拟后端时开放。
3. standalone CLI 与桌面 Qt APP Host 共享 `src/fakepod-s31-profile.json`，Qt 通过 `profile` ID 启动 WASM Host；这并不代表原生 PrismOS Shell 或硬件模拟已实现。
4. 自定义分辨率不等于切换设备 profile。
5. 主机测试通过不替代固件构建和 S31 真机验收。
