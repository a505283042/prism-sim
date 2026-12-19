# S31 系统媒体服务（阶段 5，第一版）

基线：`75dbe29e979bbfbce052ea1ed2647f7c59d8943e`（work/s31-app-dev-workflow）。开发分支：`work/s31-media-player`。真实 APP 验收使用 Prism APPs `b6e4f6b2c05d3c13728c1122800d9ae9247406b3` 的 HiFiPlayer 0.5.0-alpha.10，Prism SDK `cb12da0878bb51e969b0f6c587a7dbdba0082700`（ABI 4.5.0）。不修改 SDK 或固件接口。

## 架构

- **APP / WASM**：原有 `aster_player_get_info/control/bt_list` 三个导入，Player Info 800 字节、Request 272 字节；仅在 S31 Qt 的实际媒体后端启用时宣告 feature 23（media-player）。
- **Node Host**：验证版本、结构长度、控制请求、虚拟路径、实际文件及权限，返回 ABI 状态；不把宿主文件路径暴露给 WASM。使用请求 ID 隔离旧反馈，拒绝越权目录及不支持的操作。仅允许 `/music/` 和安装包 `/assets/` 中的 MP3/WAV/FLAC。
- **桌面 Bridge**：持有当前媒体状态快照，向 APP worker 转发反馈；APP 退出后继续接收并缓存，再次进入 APP 时带入当前状态。设备卡重新配置清空会话，旧配置 epoch 不生效。
- **Qt SystemMedia**：系统生命周期拥有独立 QMediaPlayer、QAudioOutput 和 PCM 解码缓冲，真实播放电脑上的音乐文件；暂停、恢复、停止、定位、播放进度、时长、基础元数据及解码错误反馈给 WASM。PCM 解码缓冲固定为 48 kHz 立体声 S16LE，录屏时交给桌面混音器；WAV/FLAC 源采样率、位宽和声道来自头部，MP3 采样率和声道来自帧头（源位宽未知时保持 0）。与游戏 BGM/SFX 分开，不随 APP HOME 停止。

报告 WAV、FLAC、system-output、AUTO_NEXT 与 QUEUE_MODE 五个 capability；仍不假报蓝牙或频谱。系统队列由 Qt SystemMedia 持有：支持顺序、全部循环、单曲循环、随机四种模式（`reserved[3]` 回报当前模式，`SET_QUEUE_MODE` 切换并持久化到设备卡 `system-media-queue`），`NEXT`/`PREVIOUS` 与曲目自然结束自动续播都走同一套队列；APP 在前台或返回桌面后均生效，重开 APP 时接续当前曲目与模式。播放列表优先读取 HiFiPlayer 校验通过的 HIF2 曲库，缺失时回退扫描 `shared/music`。音频实际输出能力受 Qt/FFmpeg 与 Windows 音频设备影响，不代表 S31 解码器或 DAC 能力。

## Windows 使用

先关闭旧模拟器。从已完成阶段 4 的环境运行：

```powershell
cd D:\ESP32\prism-sim
.\prism-desktop.cmd --wsl Ubuntu --build --app ..\prism-apps\HiFiPlayer
```

默认曲库为 `D:\ESP32\prism-sim\state\desktop\fakepod-s31\shared\music`，也可点工具栏“音乐 → 打开虚拟曲库目录”。拷贝音乐到这里（支持 APP 自身递归曲库扫描），同目录放同名 LRC 和封面。重新扫描由 HiFiPlayer 提供。启动时不自动播放，按播放键开始；HOME 后仍播放，工具栏可停止。使用 `--state <路径>` 可隔离测试卡。

首次安装、启动、封面及歌词渲染仍走真实 APP。现有 Windows 原生 Core 无须重编；SDK 编译生成独立模拟器 WASM 包。独立 Node CLI、确定性回放与其他设备 Profile 仍保持原先未实现 media-player 的契约。录屏时 SystemMedia 通过独立的 `QAudioBufferOutput` 输出 48 kHz 立体声 S16LE PCM，按系统媒体音量写入独立音轨，并与系统提示音、APP 音效及旧背景音乐一起混入 MP4 的 AAC 音轨；暂停和停止期间保留静音间隔，自动下一首会继续录制。

## 验收

- JS 单测：ABI layout、UTF-8 边界、暂停/恢复/定位、时效、请求顺序、权限与 symlink 隔离、真实 Host 能力门控。
- Qt CI：用 SDK 编译实际 HiFiPlayer，从隔离卡读入原创测试 WAV、96 kHz/24-bit FLAC、MP3 和 LRC，检查曲库索引、实际解码缓冲、时长/源格式、播放/暂停/定位/切歌、HOME 后继续推进、重开 APP 后状态可用、切换 S3 后停止。产物含截图和日志；还运行原有 2048 一键工作流和原生 Shell 回归。
- Windows 实际窗口：需要用户检验 MP3、WAV、FLAC、耳机/扬声器、歌词与封面显示、返回桌面和重开；其他蓝牙和硬件级功能另外验收。

## CI 实际验收记录（2026-12-19）

代码提交：`fb6ae5a76af1370f16708dacc998fab3dde9c9cf`。

| 验收项 | 结果 |
|---|---|
| Native PrismOS 460×460、原有 2048 一键编译及 Qt 验收 | PASS |
| HiFiPlayer 0.5.0-alpha.10，14 源文件实际 SDK 编译 | PASS：WASM 101679 bytes，AST 754380 bytes，AOT 0 |
| HiFiPlayer 三首曲库索引、WAV / FLAC / MP3 实际解码、96 kHz/24-bit FLAC 头信息 | PASS（Linux Qt / FFmpeg + PulseAudio null sink） |
| 播放、暂停、定位、连续切换、后台播放、重开后控制、S3 卡隔离 | PASS |
| Node 模拟器与 pinned SDK 单测 | 152 PASS，0 FAIL，18 SKIP（既有可选 fixture），新增媒体服务 5 tests 全通过 |

CI：[原生 Shell / 2048 / HiFiPlayer](https://github.com/a505283042/prism-sim/actions/runs/50472711220)，[Host / SDK](https://github.com/a505283042/prism-sim/actions/runs/50472711185)。真实 HiFiPlayer Qt 测试用时 11.238s（含 APP 编译），截图与日志随 CI artifact 上传。此验收验证真实音频解码缓冲及状态流，不等同于真实扬声器试听、专辑封面/动态歌词的视觉验收，也不证明实际 S31 在 96 kHz/24-bit 下的性能。

Windows 真实窗口、本机 Qt 音频设备、字体与音乐资源仍需用户按以上步骤单独验证。
