# P1.3.3.0c.3.5 — S31 Acceptance Test

## 目标与验收边界

本套验收将三种证据分开记录：

1. **Host 自动化验收**：验证 Prism-Sim 的 fakepod-s31 profile、Surface ABI、Frame Begin / Commit / Cancel、事务记账和 Canvas / Context 生命周期。
2. **S31 真机 APP 验收**：由 RISC-V AOT acceptance APP 在实际 ESP32-S31 上执行 1,000 次 Frame 事务。
3. **真机内存恢复与画面验收**：使用固件的 \`aster ui mem\` 记录 PSRAM / Internal Heap，人工检查画面并记录结果。

Host CI 通过不代表真机验收通过。没有设备日志、内存快照和视觉检查记录时，硬件状态必须保持 \`NOT_RUN\` / \`PENDING\`。

## 当前固件契约审计（2026-12-05）

审计基于 PrismOS \`main\`，提交 \`f31b58fbb82f9616030ce943cc07d573481cf930\`：

- \`systems/espidf/components/aster_runtime/graphics.c\` 的 Surface create 明确将 \`ASTER_SURFACE_F_PANEL_CANVAS\` 作为 hint，并回退到普通 Guest RGB565 buffer。当前 S31 真机预期为 \`flags=0\`、\`ptr!=NULL\`。这与 Prism-Sim 对完整 460×460 Surface 授予 no-copy 的模拟路径不同，是已知实现差异，不是测试错误。
- 同一文件的 Frame Begin 调用 \`aster_frame_start_bounded(..., 480u * 480u)\`，因此当前 S31 固件的运行时上限为 230,400 pixels，460×460（211,600 pixels）在范围内。
- SDK \`include/aster/gfx.h\` 中的 \`ASTER_GFX_FRAME_MAX_PIXELS=153600\` 是通用头文件常量；S31 ESP-IDF 实现传入了板级 480×480 上限。APP 必须以运行时调用结果为准，不能把该通用宏误认为 S31 固件实际限制。
- 固件已有 \`aster ui mem\` 命令。UI owner 会输出 \`THEME HEAP internal_free/internal_min/internal_largest\` 和 \`psram_free/psram_min/psram_largest\` 等快照。比较测试前后时，以 current free 和 largest block 判断恢复；\`*_min\` 是启动以来的历史低水位，测试后降低是预期现象。

## A. Host 自动化验收

运行：

    npm ci
    npm run test:s31-acceptance

该脚本使用 \`--expose-gc\`，分别测试：

| Surface 路径 | 循环 | Commit | Cancel | 预期 Surface |
|---|---:|---:|---:|---|
| Full-panel no-copy（模拟器能力） | 500 | 250 | 250 | flags=1，ptr=0 |
| APP-owned RGB565 | 500 | 250 | 250 | flags=0，ptr 非零 |
| **合计** | **1,000** | **500** | **500** | |

每个循环都执行 Begin，并在 Commit / Cancel 前提交一次全屏 CLEAR 命令。Cancel 使用红色 draft，成功 Commit 使用蓝色画面；最后检查屏幕仍保持蓝色，证明最后一次取消的 draft 没有发布。

硬性断言：

- profile 为 460×460，Frame pixel / byte budget 与 profile 一致；
- 两种 Surface 的 flags / ptr 组合符合 Host ABI；
- 1,000 次 Begin 后均恰好释放事务；
- \`gfxFrameActiveBytes=0\`，峰值不超过单个 460×460 RGBA draft；
- Guest linear memory 不增长；
- Commit 数与屏幕 present 数一致，Cancel 不增加 present；
- Surface destroy 后 Guest RGB565 allocation 和 handle 清零；
- Host / Screen / Surface / draft Canvas 与 Context wrapper 最终均可回收。

RSS / External Memory 只记录，不把 RSS 必须立即下降作为断言，因为 Native allocator 可以保留已释放页面。

### Host acceptance 首轮结果

GitHub Actions [Run #117](https://github.com/a505283042/prism-sim/actions/runs/47517459548) 已通过：

- 总计 1,000 次 Frame 事务：500 Commit、500 Cancel；
- panel-no-copy：500 次，flags=1 / ptr=0；
- APP-owned RGB565：500 次，flags=0 / ptr 非零；
- 两种路径均为 500 allocations / 500 releases，active frame bytes 最终为 0，peak 为 846,400 bytes；
- 每种路径均完成 250 次 present；最后一次红色 Cancel draft 未发布，屏幕仍保持上一次蓝色 Commit 像素；
- 每种路径跟踪 502 组 Canvas / Context wrapper（Screen、Surface 和 500 个 draft），最终 WeakRef 全部不可达。

这是 Linux Host 自动化结果，不是 S31 真机数据。测试记录了 RSS / External Memory 趋势，但不以 RSS 即时下降作为通过条件。

## B. S31 真机验收 APP

SDK 仓库新增 \`apps/s31-gfx-acceptance\`。APP 请求 panel-canvas hint，但按当前固件契约必须取得普通 Guest RGB565 buffer；随后执行 1,000 次 Frame 事务，500 次 Commit、500 次 Cancel，每 100 次输出进度。

在 prism-sdk 仓库的 \`work/s31-gfx-acceptance\` 分支执行：

    python tools/s31_gfx_acceptance.py prepare --out artifacts/s31-gfx-acceptance/run-01

这一步构建 RISC-V AOT APP、复制 package、记录 SHA-256，并生成尚未宣称真机通过的准备报告。然后先执行 \`aster ui mem\` 记录测试前的 Internal / PSRAM 数据，再使用实际设备端口替换 \`COMx\`：

    python tools/s31_gfx_acceptance.py deploy --run-dir artifacts/s31-gfx-acceptance/run-01 --port COMx --console COMx

APP 结束后再次执行 \`aster ui mem\`。最后将两次读数和人工视觉结果写回报告，例如：

    python tools/s31_gfx_acceptance.py report --run-dir artifacts/s31-gfx-acceptance/run-01 --psram-free-before N --psram-free-after N --psram-largest-before N --psram-largest-after N --internal-free-before N --internal-free-after N --internal-largest-before N --internal-largest-after N --memory-result PASS --visual-result PASS

成功日志应包含：

    S31_GFX_ACCEPTANCE_BEGIN board=fakepod-s31 width=460 height=460 flags=0 ptr_nonnull=1
    S31_GFX_ACCEPTANCE_PROGRESS cycles=100 ...
    ...
    S31_GFX_ACCEPTANCE_DONE cycles=1000 commits=500 cancels=500 errors=0

若 Surface 不是 460×460、没有非空 RGB565 pointer、Frame Begin / Commit / Cancel 返回错误、APP reset 或 watchdog，均判失败。APP 完成后应正常退出并销毁 Surface；固件在 Surface destroy 时释放 Frame PSRAM staging cache。

## C. 真机内存恢复验收

在停止音乐 / 蓝牙播放、关闭其它压力任务且 UI 空闲的条件下：

1. 串口控制台执行 \`aster ui mem\`，等待 \`THEME HEAP\` 输出，记录测试前的 Internal / PSRAM current free、largest block 和 allocated blocks。
2. 安装并运行 S31 GFX Acceptance APP。
3. APP 输出 \`S31_GFX_ACCEPTANCE_DONE\` 并退出后，再执行一次 \`aster ui mem\`。
4. 比较测试前后 current free、largest block、allocated blocks。记录历史 \`*_min\`，但不要要求它恢复到测试前值。
5. 保存完整串口日志、固件 commit、SDK commit、APP package SHA-256、板卡标识和测试日期。

初次运行只建立基线，不预设任意 PSRAM 回收阈值。若 current free / largest block 没有恢复到可解释范围，重复测试并排除 UI、音频、网络和字体缓存等后台变化后再判定。不能仅凭一次 free-byte 差值认定泄漏。

## D. 视觉与长期稳定性检查

真机 APP 运行期间检查：

- 全屏 CLEAR 与图形更新无黑屏、残影、错色、撕裂；
- Cancel 不应把未提交的 draft 显示到屏幕；
- Commit 后画面正常更新；
- 连续运行 1,000 次无卡死、重启、WDT 或明显异常发热。

本阶段的 1,000 次事务是阶段验收，不替代后续更长时间的 0c.3.5.4.4 soak test。

## 验收记录模板

| 项目 | 状态 | 证据 |
|---|---|---|
| Host S31 acceptance | PASS | [GitHub Actions Run #117](https://github.com/a505283042/prism-sim/actions/runs/47517459548) |
| S31 APP RISC-V AOT build | PASS | [SDK CI Run #24](https://github.com/a505283042/prism-sdk/actions/runs/47518121539) + uploaded AOT artifact |
| 真机安装 / 启动 | NOT_RUN | deploy log |
| 1,000 次 Frame 事务 | NOT_RUN | S31_GFX_ACCEPTANCE_DONE |
| PSRAM / Internal Heap 恢复 | NOT_RUN | 两次 \`aster ui mem\` 输出 |
| 画面质量 | NOT_RUN | 操作者记录 / 照片 |
| 长期 soak test | NOT_RUN | 后续 0c.3.5.4.4 |

**总体验收规则：** Host CI、真机 APP 事务、真机内存恢复和视觉检查必须分别有证据。任何未运行项目不得标记 PASS。
