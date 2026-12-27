# S31 同款模拟器场景后端（d.12s）

Windows / Linux `desktop/build_native.py --scene-runtime --fairy` 直接编译
固件的 `theme_scene_s31.c`。与原 `--scene-engine` 参考渲染器互斥。
原 UI Shell、FLUX 与旧 Fairy 兼容路径保留。

Windows (PowerShell):
```powershell
py -3.13 desktop/build_native.py --firmware ../PrismOS --wsl Ubuntu --scene-runtime --fairy
$state = "D:\ESP32\prism-sim\state\scene-runtime"
$sd = Join-Path $state "fakepod-s31\shared\sd"
py -3.13 ../PrismOS/tools/make_s31_scene_fixture.py --sd $sd
.\prism-desktop.cmd --state $state --scene-runtime --scene-minute 600
```
首次生成才运行 make_s31_scene_fixture；已有 prism.fairy 不覆盖。
真实 schema 2 导出放在相同 SD 目录下，完整背景、人宠、UI slot 保持在同一 Fairy 内。

工具栏：时间、搭档、模拟 PCM（关闭 /100 /65 /40 /10）、每读取分块的
SD 额外延迟（0..100ms）、场景诊断。压力组合也可通过 native 控制协议独立注入：
`SR pressure <pcm -1..100> <compressed -1..100>`，
`SR delay <0..100>`，`SR playing <-1..1>`，`SR ?`，`D <minute>`，
`V <slot> <variant>`，`M prism.scene`，`M flux`。
-1 代表相应模拟输入关闭 / 实际播放状态。
线程等待、QoS 水位策略、8 KiB 读分块、3 MiB 像素预算、双 bank、取消/join、
角色失败恢复与 S31 共用；native 文件锁、外部 malloc、合成后的同步显示属于 host 适配。
Qt 的 MP3/FLAC 后台音频不会因注入数值而被修改，不代表物理 96kHz 无卡顿验收。

```powershell
py -3.13 desktop/smoke_scene_runtime.py --core build/desktop-windows/aster-desktop-core.exe --firmware ../PrismOS
```
自动测试覆盖 critical PCM 挂载等待、切换等待/恢复、两槽独立选择、昼夜、APP hide/reopen、
FLUX 回收。Linux CI 保留旧 reference 测试，再构建并执行新的异步后端测试。
