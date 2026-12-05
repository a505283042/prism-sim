# P1.3.3.0c.3.5.3 — Native Canvas 所有权与释放路径审计

## 目标

本阶段不改变正式 GFX 释放策略。目标是把 Host 创建的 Native Canvas 全部纳入可追踪工厂，并用 WeakRef / FinalizationRegistry 验证 JavaScript Canvas wrapper 与 2D context wrapper 在各生命周期节点是否仍然可达。

本审计区分三个概念：

1. **逻辑引用释放**：Host、Surface、Frame 或 Bitmap 不再持有 Canvas。
2. **Native 析构路径（间接判断）**：JavaScript wrapper 被 GC 后，上游 N-API custom finalizer 应执行，Rust Context/Skia Surface 进入 Drop 路径。当前测试不能直接读取 N-API finalizer 或 Rust Drop 计数。
3. **进程内存归还**：Native allocator 将已释放页面归还给操作系统，体现为 RSS 下降。

WeakRef 可以验证 JavaScript wrapper 是否仍可达；FinalizationRegistry 记录 JavaScript finalization callback。结合上游源码只能间接推断 Native 析构路径，不能直接证明 Rust Drop 已执行或操作系统已收到内存。RSS 不下降也不能单独证明泄漏。

## 当前 Host 所有权图

~~~text
Host
├── screen ───────────────> Canvas ──> 2D Context
├── camera (optional) ────> Canvas ──> 2D Context
├── handles: Map
│   ├── surface ──────────> Canvas ──> 2D Context
│   └── bitmap ───────────> Canvas ──> 2D Context
└── gfxFrame (at most one)
    └── draft ────────────> Canvas ──> 2D Context
~~~

@napi-rs/canvas 内部还建立了反向 JavaScript 引用：Canvas 持有 ctx，2D Context 的 canvas 属性又指回 Canvas。因此 Canvas 与 Context 构成可被 V8 循环 GC 回收的对象环；只要环外仍有一个强引用，二者就仍然存活。

## Host 侧生命周期

| 对象 | 创建点 | 正常释放/转移点 | 需要注意 |
|---|---|---|---|
| Screen Canvas | Host constructor | Host.dispose() / Host 对象不再持有 screen | Host.stop() 保留 screen；worker finish 会在 stop 后读取 screen 生成最终截图 |
| Camera Canvas | 可选 camera 解码 | Host 对象不再持有 camera | Host.stop() 当前没有将 this.camera 置空 |
| Surface Canvas | aster_surface_create | aster_surface_destroy 或 Host.stop() 清空 handles | Surface handle 是强引用根 |
| GFX Draft Canvas | Frame Begin | Cancel、失败、Pause、Surface destroy、Stop | discardGfxFrame() 清空 draft.canvas 并清空 host.gfxFrame |
| Commit 后 Canvas | 原 GFX Draft | 所有权转移给 Surface | 旧 s.canvas 被新 Canvas 替换 |
| Bitmap Canvas | aster_gfx_bmp_load | aster_gfx_bmp_free 或 Host.stop 清空 handles | Bitmap handle 是强引用根 |
| Decode Source Canvas | decodeImage() | 解码函数返回后应可回收 | 临时中间 Canvas |
| Probe/Render Result Canvas | aster_img_probe / aster_img_render | API 调用返回后应可回收 | 不应存入长期 handle |

## @napi-rs/canvas@0.1.100 上游实现核对

项目锁定版本为 0.1.100。本阶段核对该版本上游源码：

- [CanvasElement 与 Context 互相引用、尺寸 setter](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/src/lib.rs#L99-L177)
  - CanvasElement 保存 ClassInstance<CanvasRenderingContext2D>。
  - Context 的 canvas 属性反向引用 Canvas。
  - width 小于等于 0 会被改为 350；height 小于等于 0 会被改为 150。
  - width/height setter 会用新的 Context::new(...) 替换旧 Context，并调整 external-memory 记账。
- [Canvas Context 的 custom finalizer](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/src/ctx.rs#L1539-L1549)
  - Context finalizer 对应的 Rust 对象终结时，调用 adjust_external_memory 减去当前尺寸对应的 RGBA 字节数。
- [Skia Surface 的 Rust Drop](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/src/sk.rs#L2290-L2305)
  - Surface::drop() 调用 skiac_surface_destroy；SVG Surface 还单独销毁其 Canvas。
- [Canvas 公共 TypeScript API](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/index.d.ts#L807-L847)
  - Canvas API 有 width、height、getContext、编码和导出方法；没有公开的 dispose() / destroy() 方法。
- [Native allocator](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/src/lib.rs#L36-L37)
  - 该版本使用 mimalloc 作为 Rust GlobalAlloc；这不等于 Skia C++ 的 calloc/free 一定经过 mimalloc。
- [Skia Raster backing store 与标准 C allocator 归因](NATIVE-ALLOCATOR-ATTRIBUTION.zh-CN.md)
  - 已沿 SkSurfaces::Raster → SkMallocPixelRef → sk_calloc_canfail → calloc，以及 PixelRef destructor → sk_free → free 核对上游源码；Linux CI 实际 .node 的 ELF 符号已确认解析到 GLIBC calloc/free。
- [clearAllCache 实现](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/src/lib.rs#L1057-L1060) 与 [Skia C++ 实现](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/skia-c/skia_c.cpp#L110-L112)
  - clearAllCache() 调用 SkGraphics::PurgeAllCaches()。它清理 Skia 全局字体、ResourceCache 和 ImageFilter cache，不会强制释放仍被 Surface / SkImage / SkPicture / PageRecorder 引用的 PixelRef，也不等价于 GLIBC malloc_trim。

### 对此前 Reset 实验的更正

canvas.width = 0; canvas.height = 0; 不是释放 API。上游 setter 将尺寸分别归一化为 350×150，并重建 Context。它可能释放旧 Surface，但会立即建立新的 backing store；若旧 Context 仍被外部引用，旧 Surface 也可能继续存活。

因此，Reset 实验不能被解释为“显式释放成功”，也不能将该操作加入生产清理路径。

## 本阶段新增的诊断能力

Host 增加统一的可选 canvasFactory(width, height, owner) 注入点。默认仍直接调用原来的 createCanvas(width, height)，不改变生产默认行为。

已纳入追踪的 owner：

- screen
- surface
- gfx-frame
- surface-flush-temp
- image-decode-source
- image-decode-result

现有 gfxCanvasFactory 失败注入点继续保留，优先级不变。

诊断器对 Canvas 和其 2D Context 分别保存 WeakRef，并用 FinalizationRegistry 记录 wrapper 终结回调。它覆盖：

1. Begin → Cancel：Draft 是否从 Host.gfxFrame 释放。
2. Begin → Commit：Draft 是否转移给 Surface，旧 Surface Canvas 是否失去根引用。
3. Surface destroy：活动 Draft 和已提交 Canvas 是否均可回收。
4. Bitmap load/free：解码中间 Canvas 是否释放，Bitmap handle 是否正确持有/释放结果 Canvas。
5. Image probe/render：临时解码 Canvas 是否在 API 返回后可回收。
6. Host.stop：活动 Draft 和 handles 中的 Surface 是否释放；Screen 是否仍被 Host.screen 持有。
7. 显式清空 Host.screen 后，Screen Canvas/Context wrapper 是否可回收。

测试最后会调用一次 clearAllCache() 并记录 RSS、HeapUsed、External、ArrayBuffers 前后值。该步骤只用于区分 Skia cache 与对象引用问题，不是生产释放策略。

## 运行

~~~bash
npm run test:gfx-ownership
npm run test:gfx-diagnostics
npm test
~~~

## 判读原则

- **WeakRef 仍存活**：说明 Canvas 或 Context wrapper 仍有强引用根，先追查 Host/handle/frame/外部 context 引用。
- **WeakRef 已清除，FinalizationRegistry 有回调**：说明 JavaScript wrapper 已终结；结合 @napi-rs/canvas custom finalizer 与 Rust Surface::drop() 源码，可以推断 Native 析构路径应被触发，但测试没有直接观测 Rust Drop。
- **wrapper 已终结，但 RSS 不下降**：不能直接判为泄漏；需要结合 external-memory 记账、Skia cache purge、GLIBC mallinfo2 / malloc_trim，以及 PixelRef 释放计数继续分析。
- **Host.stop 后 screen 仍存活**：当前 Host.screen 是明确的强引用根；这不等于 Stop 后必然泄漏，但若 Host 实例会长期保留，就需要在后续生命周期设计中明确是否应释放 screen/camera。
- **所有 WeakRef 都已清除，但 RSS 仍线性增长**：应区分 Rust mimalloc、Skia C++ GLIBC malloc family、PageRecorder layers / RecordingSurface，以及 GLIBC arena resident-page retention，而不是继续增加 JavaScript null 赋值。

## 本阶段 CI 结果（2026-12-05）

GitHub Actions 在 Node.js 22 / @napi-rs/canvas 0.1.100 下通过所有审计断言：

- 跟踪 Canvas：19 个；对应 Context wrapper：19 个。
- FinalizationRegistry：19 个 Canvas callback、19 个 Context callback 均已观察到。
- 独立 Canvas/Context 对象环可以被 GC 回收。
- Camera decode：中间 Canvas 可回收；结果 Canvas 由 Host.camera 持有。
- Surface flush：临时 staging Canvas/Context 可回收。
- Cancel：Draft Canvas/Context 均不可达；Surface 和 Screen 仍可达。
- Commit：旧 Surface Canvas/Context 均不可达；提交后的 Draft Canvas 仍由 Surface 持有。
- Surface destroy：活动 Draft 和已提交 Canvas 均可回收。
- Bitmap load/free：解码中间 Canvas 可回收；结果 Canvas 在 handle 存活时保留，free 后可回收。
- Image probe/render：源 Canvas 与结果 Canvas 均可回收。
- Host.stop：活动 Draft、Surface 和 Bitmap handles 均可回收；Camera 和 Screen 仍分别由 Host.camera / Host.screen 持有。显式清空这两个字段后，二者均可回收。

本次单进程审计的内存快照：

| 指标 | 创建前 | 所有审计对象回收后 | Skia cache purge 后 |
|---|---:|---:|---:|
| RSS | 80.8 MiB | 88.0 MiB | 88.0 MiB |
| HeapUsed | 6.55 MiB | 6.22 MiB | 6.22 MiB |
| External | 2.04 MiB | 2.70 MiB | 2.70 MiB |
| ArrayBuffers | 18.5 KiB | 18.4 KiB | 18.4 KiB |

External 增量约 0.66 MiB，与测试创建的 10 页 WebAssembly.Memory（640 KiB）量级相符；不能将其直接归因于 Canvas。所有 19 个 Canvas wrapper 与 19 个 Context wrapper 均收到 FinalizationRegistry callback，但 RSS 在 clearAllCache() 后没有下降。

**本阶段结论：没有发现被 Host / Frame / Surface / Bitmap / Image API 强引用而无法回收的 Canvas wrapper。** 上游 custom finalizer 与 Rust Surface::drop() 路径应在 wrapper 终结后运行，但测试并未直接观测 Rust Drop。单次小规模审计中仍有约 7.3 MiB RSS 保留；Skia cache purge 未改变该值。此前 200 次压力测试中的大幅 RSS 增长已发现测试 GC / event-loop drain 会显著影响读数。Linux CI 的 Skia pixel backing store 符号解析到 GLIBC calloc/free；mimalloc 是 Rust GlobalAlloc，不能与 Skia C++ allocator 混为一谈。PageRecorder 的 putImageData layer 与 flush consolidation 也已单独验证。剩余 RSS 保留需要继续从 GLIBC allocator arena、Skia PixelRef / RecordingSurface 生命周期分开验证。


### 0c.3.5.4.1 分配来源归因（2026-12-05）

- Linux CI 的 `skia.linux-x64-gnu.node` 导入 `calloc/free/malloc/realloc@GLIBC`；Skia Raster backing store 由 `SkMallocPixelRef` 经标准 C allocator 分配和释放。Rust `GlobalAlloc` 的 mimalloc 与 Skia C++ pixel store 必须分开统计。
- 12 个 ABI-valid 隔离场景均通过强制 GC 和 FinalizationRegistry drain；所有 Canvas / Context WeakRef 最终不可达。
- 持久 Canvas 连续 `putImageData()` 且不 flush 会持续增加 PageRecorder layers；每次写入后 flush / consolidate 后，RSS 增长进入平台。
- S31 no-copy flags=1 只会授予全屏 surface；该分支 acquire 后 ptr 保持 0，因此 `syncIn(s)` 是 no-op，不会写入 RGB565 / PageRecorder layer。flags=0 APP-owned surface acquire 后才可能有非零 ptr；Begin 先 drawImage committed Canvas，flush source Context，再执行 `syncIn(s)`，下一帧 drawImage 会合并前一层，增长保持有界。曾经的 flags=1 + 非零 ptr 测试组合不符合当前 ABI，已从 ABI-valid 场景中移除。
- 200 次显式 GC 压力测试的 External Memory 回到约 3.13 MiB；RSS 仍高于 warm-up 基线。
- 0c.3.5.4.2 使用 N-API GLIBC probe 读取 `mallinfo2()` 并调用 `malloc_trim(0)`：四种 ABI-valid 场景的 `uordblks` 在所有 wrapper finalization 后均回到测试前约 ±10 KB，`fordblks` 显著增加；trim 后 RSS 下降约 3.57–24.57 MiB。`clearAllCache()` 对 RSS 几乎无影响。
- 这强烈支持残留 RSS 主要是 GLIBC 已释放但仍保留的 arena 页面，而不是仍然 live 的 Canvas / Skia backing store。`mallinfo2` 是聚合统计，不是逐 PixelRef 指针级 free trace。
- 以上结果记录在 [Native allocator attribution](NATIVE-ALLOCATOR-ATTRIBUTION.zh-CN.md)。0c.3.5.4.1 与 0c.3.5.4.2 已完成；下一步为 0c.3.5.4.3：检查 trim 后仍存在的残留与 Skia cache / GLIBC arena 边界。

## 本阶段边界

本阶段只验证对象所有权和可达性，不修改 discardGfxFrame()、Commit 或 Host.stop() 的正式释放策略；不把 RSS 下降设为单次测试硬性断言；不将 clearAllCache() 当作常规 APP 生命周期操作。
