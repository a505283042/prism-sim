# P1.3.3.0c.3.5.4.1 — CanvasKit / Skia Native Allocation Attribution

## 目标

本阶段先定位 @napi-rs/canvas@0.1.100 在 FakePod S31 460×460 GFX 生命周期中的真实分配路径。只增加隔离诊断，不修改生产运行时的 Canvas / Surface / Frame 释放策略。

需要分别观察：

1. V8 / Node heap；
2. Node external-memory accounting；
3. Skia C++ raster backing store；
4. Native allocator 与进程 RSS / Linux anonymous resident pages。

RSS 增长、Node external 增长和 Skia 像素内存增长不是同一个指标。

## 已确认的上游调用链

本项目锁定 @napi-rs/canvas 版本为 0.1.100。该 tag 使用的 Skia submodule commit：

**fe2718df5f53a681087be6f0539045ca1b4b8c09**

### Canvas / Rust Context 创建

src/lib.rs：

- CanvasElement 持有 ClassInstance<CanvasRenderingContext2D>。
- 创建 Context 时调用 Context::new(width, height, ...)。
- create_context() 对 Node Env 调用 adjust_external_memory(width * height * 4)。
- width / height setter 通过 mem::replace 创建新 Context，并调整 external-memory 记账。
- width <= 0 会回退到 350；height <= 0 会回退到 150。

src/ctx.rs 的 Context::new() 同时创建：

- 一个 RGBA premultiplied Skia Surface；
- 一个 PageRecorder，内部有 PictureRecorder、layer / picture / snapshot 引用，以及按需创建的 RecordingSurface。

### PageRecorder 的像素读写路径

这条路径与 S31 的 RGB565 同步直接相关：

- getImageData → Context::get_image_data() → PageRecorder::get_pixels() → RecordingSurface::update()。RecordingSurface 会缓存一张用于增量回放的 Raster Surface，因此 getImageData 不只是临时读一个 JS 数组；每个 Context 可能因此额外持有一份像素 backing store。
- putImageData → Context::put_image_data() → PageRecorder::put_pixels()。它会将当前 recording 和像素写入分别 finish 成 SkPicture，再 push 到 layers；像素写入使用 snapshot=true，因此 SkPicture 会复制并持有像素内容。
- Context::flush() 会 playback_to()，并在 should_consolidate() 成立时创建 Surface image snapshot，再调用 consolidate_with_snapshot() 合并累积 layers。
- CanvasElement.drawImage() 的 source 为 CanvasElement 时，会先对 source Context 调用 flush()，然后才取得 source bitmap。

因此，反复 putImageData 而不触发 flush，可能让 PageRecorder layers 持续增长；反复 getImageData 则会使用持久的 RecordingSurface。当前模拟器的普通 GFX Begin（flags 不含 1）先 drawImage committed Canvas，再执行 syncIn；drawImage 对 source 的 flush 会先合并之前的 layers，随后本帧 putImageData 新增一层。flags 含 1 时跳过 drawImage，必须单独验证连续 syncIn 是否会积累 layers。

### Skia Raster Surface 与 backing store

调用顺序：

    CanvasElement::create_context()
      -> Context::new()
        -> Surface::new_rgba_premultiplied()
          -> skiac_surface_create_rgba_premultiplied()
            -> skiac_surface_create()
              -> SkSurfaces::Raster()
                -> SkMallocPixelRef::MakeAllocate()
                  -> sk_calloc_canfail()
                    -> sk_malloc_flags()
                      -> calloc()

Skia 子模块源码确认：

- SkSurface_Raster.cpp 的 SkSurfaces::Raster() 调用 SkMallocPixelRef::MakeAllocate()。
- SkMallocPixelRef.cpp 使用 sk_calloc_canfail() 分配像素缓冲区。
- SkMallocPixelRef.cpp 中 PixelRef destructor 调用 sk_free()。
- 当前 Skia Unix malloc port 的 SkMemory_malloc.cpp 将 sk_malloc_flags() 映射到标准 calloc() / malloc()，将 sk_free() 映射到标准 free()。

### Surface 释放路径

    Rust Surface::drop()
      -> skiac_surface_destroy()
        -> SkSurface::unref()
          -> SkSurface / PixelRef refcount reaches zero
            -> PixelRef destructor
              -> sk_free()
                -> free()

**重要：** SkSurface::unref() 释放 Surface 引用，不代表 PixelRef 必然在同一时刻归零。Skia 的 Raster Image Snapshot 可以共享 PixelRef；只要 SkImage、SkPicture 或 PageRecorder 中仍有引用，像素 backing store 就仍然存活。

### mimalloc 与 Skia 的边界

上游 Cargo.toml / src/lib.rs 声明了 Rust #[global_allocator]：

    static ALLOC: mimalloc_safe::MiMalloc = mimalloc_safe::MiMalloc

它证明 Rust GlobalAlloc 使用 mimalloc；**不能单凭该声明推断 Skia C++ 的标准 calloc/free 也经过 mimalloc**。

Skia 的 SkMemory_malloc.cpp 使用标准 C allocator。实际打包的 Linux .node 文件还需要用 ELF 动态符号和依赖信息确认 malloc family 的解析情况。本阶段诊断会输出：

- Canvas native .node 文件路径、大小和 SHA-256；
- readelf -Ws 中 malloc / calloc / realloc / free / mi_* 相关符号；
- ldd 动态依赖；
- MIMALLOC_SHOW_STATS=1 的进程退出统计（若该构建实际输出）。

不能把 mimalloc 统计直接当成 Skia C++ 像素分配统计。

## 为什么 clearAllCache() 不是完整释放证明

本项目的 clearAllCache() 最终调用 SkGraphics::PurgeAllCaches()。在锁定的 Skia 源码中，它清理字体缓存、Skia ResourceCache 和 ImageFilter cache。

它不会强制释放仍由 Surface / SkImage / SkPicture / PageRecorder 引用的 PixelRef，也不等价于对系统 malloc arena 执行 trim。因此：

- purge 后 RSS 不下降，不足以证明 PixelRef 泄漏；
- purge 后 RSS 不下降，也不能证明 Surface 仍然存活；
- 必须同时检查对象引用生命周期、native allocator 统计和 RSS / smaps。

## 本阶段新增诊断

命令：

    npm run test:gfx-attribution

也会被完整的 npm test 自动执行。

十二种 ABI-valid 场景分别在独立 Node 子进程中运行，全部启用 --expose-gc，并在采样点之间等待 GC / FinalizationRegistry：

1. canvas-create-destroy：只创建、取得 Context 并销毁 Canvas；
2. canvas-fill-rect：增加 deferred fillRect；
3. canvas-draw-image：增加 Canvas-to-Canvas drawImage；
4. canvas-draw-image-encode：drawImage 后执行 PNG 编码；
5. canvas-get-image-data：在持久 Canvas 上重复 getImageData；
6. canvas-put-image-data-persistent：在持久 Canvas 上重复 putImageData，不主动 flush；
7. canvas-put-image-data-flush：每次 putImageData 后执行 PNG encode，触发 flush / layer consolidation；
8. frame-cancel-no-copy：S31 Frame Cancel，不复制 committed Canvas；
9. frame-cancel-copy：S31 Frame Cancel，包含 committed Canvas -> draft 的 drawImage；
10. frame-cancel-copy-sync565：flags=0 APP-owned surface，复制 Canvas 并启用 RGB565 syncIn；
11. frame-commit-copy-present：S31 Commit，包含 drawImage、Surface 替换、Screen present 和 PNG 编码；
12. frame-commit-copy-present-sync565：flags=0 APP-owned surface，在 Commit 场景中同时启用 RGB565 syncIn / syncOut。

每个子进程记录：

- RSS、heapUsed、external、arrayBuffers；
- V8 external / malloced memory；
- Linux /proc/self/status 与 /proc/self/smaps_rollup（可用时）；
- Canvas / Context WeakRef 可达性和 FinalizationRegistry 回调数量；
- native .node 二进制信息、ELF allocator 符号和动态依赖；
- mimalloc 退出统计（若该构建支持输出）。

这些测试不把 RSS 下降作为硬性断言，也不把 allocator 保留直接标记为泄漏。重点是比较 no-copy 与 drawImage、drawImage 与 encode、Cancel 与 Commit 的差异。

## 既有 Reset 实验的解释

不能将：

    canvas.width = 0;
    canvas.height = 0;

称为零尺寸释放。上游 setter 将这两个值分别转换为 350 和 150，并通过新建 Context 替换旧 Context。它会缩小 backing store 并使旧 Context 进入析构路径，但新 Canvas 仍有 350×150 Surface。

## CI 实测结果（2026-12-05，Run #86）

GitHub Actions：Ubuntu 24.04、Node.js 22.20.0、@napi-rs/canvas 0.1.100。

### Native binary / allocator 证据

- 文件：skia.linux-x64-gnu.node
- 大小：33,393,024 bytes
- SHA-256：059a0873c1114a8a59195f6c4bc76eab9c4e928251003cd501b59bc8aaaf3fa0
- ELF undefined symbols：calloc@GLIBC_2.2.5、free@GLIBC_2.2.5、malloc@GLIBC_2.2.5、realloc@GLIBC_2.2.5
- ldd：依赖 libc.so.6；没有独立 mimalloc shared library。

**本次 Ubuntu native binary 的 Skia C allocator 符号解析到 GLIBC malloc family。** mimalloc 仍作为 Rust GlobalAlloc 使用，但不是该二进制 Skia raster pixel backing store 的直接分配器证据。

MIMALLOC_SHOW_STATS=1 确实输出 mimalloc 统计：reserved / committed 各显示 1.0 GiB，process peak RSS 约 117.2 MiB。该统计属于 mimalloc heap / address-space 记账，不是 Skia C++ calloc 的分配量，也不能把 1.0 GiB 解释成 1.0 GiB 实际驻留内存。

### 12 个 ABI-valid 隔离场景

Run #86 最初执行了 13 个场景；后续 ABI 审计确认其中 flags=1 且 ptr 非零的人工构造组合不可达，已移除。当前保留 12 个 ABI-valid 场景，Run #109 的 12/12 均通过。所有场景都启用 --expose-gc 并等待 FinalizationRegistry；Canvas / Context wrapper 最终均不可达。

下表 RSS delta 是 afterWarmup 到 afterGc 的变化，单位 MiB。它是 Ubuntu 24.04 / Node 22.20.0 runner 的单次观测值，不是跨平台性能指标。

| 场景 | 循环 | RSS delta | 观察 |
|---|---:|---:|---|
| canvas-create-destroy | 80 | +8.75 | Canvas / Context 全部 finalization 后 RSS 仍保留 |
| canvas-fill-rect | 80 | +12.30 | 约 20 次后进入平台 |
| canvas-draw-image | 60 | +16.08 | 约 20 次后进入平台 |
| canvas-draw-image-encode | 30 | +7.38 | 前 5 次后进入平台 |
| canvas-get-image-data | 30 | +0.71 | RecordingSurface 建立后复用 |
| canvas-put-image-data-persistent | 30 | +21.80 | 每 5 次约增加 4 MiB，持续线性增长 |
| canvas-put-image-data-flush | 30 | +1.63 | 每次写入后 flush / consolidate，保持平台 |
| frame-cancel-no-copy | 30 | +4.13 | 不启用 RGB565 syncIn |
| frame-cancel-copy | 30 | +8.00 | 普通 Canvas copy 路径 |
| frame-cancel-copy-sync565 | 30 | +8.33 | flags=0 的 source drawImage flush 将 layers 控制在有界范围 |
| frame-commit-copy-present | 20 | +9.63 | Commit / present 的固定 warm-up 后进入平台 |
| frame-commit-copy-present-sync565 | 20 | +15.66 | 加入 RGB565 syncIn / syncOut 后进入平台 |

最有价值的对照是：

- 持久 Canvas 连续 30 次 putImageData、没有 flush：RSS 增加约 21.80 MiB，接近每次 460×460 RGBA snapshot 的大小。
- 同样的 putImageData 每次后执行 toBuffer（触发 Context::flush / PageRecorder consolidation）：RSS 只增加约 1.63 MiB。
- S31 Frame Begin 的实际顺序是：创建 draft → flags 不含 1 时将 committed Canvas drawImage 到 draft → 调用 \`host.syncIn(s)\`。注意 \`syncIn\` 接收的是原始 committed surface \`s\`，不是 draft。
- \`aster_surface_create()\` 只会在“flags 含 1 且 surface 尺寸等于 profile 全屏尺寸”时授予 no-copy flag；该分支的 \`aster_surface_acquire()\` 不分配 RGB565 ptr，因此 \`syncIn(s)\` 是 no-op。
- 普通 APP-owned surface 的有效组合是 flags=0；若 acquire 成功则获得非零 RGB565 ptr。此时 Frame Begin 先 drawImage committed Canvas（flush source Context），再执行 syncIn(s)；下一帧 drawImage 会合并上一帧留下的 PageRecorder layer，增长保持有界。
- 之前的 \`frame-cancel-no-copy-sync565\` 测试曾手工构造 flags=1 且 ptr 非零的组合；该组合无法通过当前 ABI 的 create/acquire 路径产生，现已从 ABI-valid 场景矩阵移除。它的 +27.61 MiB 结果不代表真实 S31 profile 行为。

因此，真实 S31 full-panel no-copy 路径不会执行 RGB565 syncIn；真实 APP-owned RGB565 路径则有 source drawImage flush。独立的 persistent \`putImageData()\` 无 flush 场景仍证明 PageRecorder 在缺少 flush 的通用 Canvas 用法下会累积 snapshots，但不能将其误判为当前 S31 no-copy surface 的实际行为。

### 对此前 200 次压力结果的重新判读

完整 npm test 的普通 Node 测试进程没有启用 --expose-gc。修正为每若干帧 yield 后，200 次压力测试结果为：

| 模式 | RSS before | afterWarmup | afterStress | External before → afterStress |
|---|---:|---:|---:|---:|
| npm test（无显式 GC） | 83.25 MiB | 124.29 MiB | 227.16 MiB | 3.13 → 10.40 MiB |
| npm run test:gfx-memory（显式 GC） | 83.61 MiB | 103.36 MiB | 119.76 MiB | 3.13 → 3.13 MiB |

两种模式都执行 200 次 Frame Cancel / Commit，eventLoopYields=57。无 yield 的旧版本曾观察到约 717 MiB。

显式 GC 版本仍比启动基线高约 34.6 MiB RSS，但 External 在压力结束后回到基线；普通 npm test 因未启用显式 GC，External 也明显累积。这说明 finalizer / GC 时序对旧压力结果影响很大。剩余 RSS 不能直接认定为泄漏，仍需继续区分 GLIBC allocator arena retention、Skia 缓存和真实未释放对象。

这也解释了为什么本阶段的隔离实验必须在独立子进程中使用 --expose-gc，并等待 FinalizationRegistry 完成。Run #86 中显式 GC 专项测试 2/2 通过，完整套件 138 passed、0 failed、18 skipped。强制 GC 后，普通 flags=0 帧路径在几十次循环内进入平台；没有复现持续按帧线性增长。

### 本阶段归因结论

1. Skia Raster pixel backing store 走 Skia PixelRef → sk_calloc_canfail → GLIBC calloc；释放路径为 PixelRef destructor → free。
2. PageRecorder 的 putImageData 会复制像素并保留 SkPicture layer；getImageData 会使用持久 RecordingSurface。
3. Context::flush 会回放并合并 layers；Canvas-to-Canvas drawImage 会先 flush source Context。
4. 当前 ABI 的 flags=1 full-panel no-copy surface 必然 ptr=0，因此 syncIn(s) 不会写 RGB565 / PageRecorder layer；flags=0 APP-owned surface 才能 acquire 非零 ptr，并通过下一帧 drawImage flush source Context。
5. 人工构造的 flags=1 + 非零 ptr 场景不属于真实 S31 路径，其 +27.61 MiB RSS 数据已从 ABI-valid 结论中剔除。
6. RSS 在 wrapper 全部 finalization 后仍高于 warm-up 基线；0c.3.5.4.2 的 mallinfo2 / malloc_trim 已确认大部分残留来自 GLIBC free-arena page retention，而不是 live Canvas backing store。下一阶段只需检查 trim 后仍无法解释的残留。

## 0c.3.5.4.2 — Native backing-store release / GLIBC arena verification

### 方法

新增 \`test/native-glibc-probe.c\`，在测试运行时编译为轻量 N-API addon。它直接在同一个 Node 进程中调用 GLIBC：

- \`mallinfo2()\`：记录 \`arena\`、\`uordblks\`（当前分配中的字节）、\`fordblks\`（GLIBC arena 中空闲字节）和 \`keepcost\`；
- \`malloc_trim(0)\`：尝试将可归还的空闲页释放给操作系统；
- 同时读取 \`/proc/self/status\` 中的 VmRSS / RssAnon。

此方案不使用 LD_PRELOAD、不替换 malloc/calloc/free，也不改动 Canvas/Skia 的分配器。测试场景在所有 Canvas / Context wrapper Finalization、GC 和 Skia cache purge 后，先读取 GLIBC heap，再调用 malloc_trim，并再次读取。

命令：

    npm run test:gfx-release

### Run #109 实测数据

GitHub Actions Run #109：Ubuntu 24.04、Node.js 22.20.0。专项测试 6/6 通过；所有四个场景 Canvas / Context WeakRef 均为 0。

| 场景 | GLIBC uordblks before (bytes) | after GC (bytes) | after GC 的 fordblks (bytes) | malloc_trim 释放 RSS |
|---|---:|---:|---:|---:|
| canvas-create-destroy | 2,848,784 | 2,859,168 | 10,329,952 | 8.47 MiB |
| canvas-put-image-data-persistent | 2,853,696 | 2,846,240 | 27,300,320 | 24.57 MiB |
| canvas-put-image-data-flush | 2,849,408 | 2,846,448 | 5,243,152 | 3.57 MiB |
| frame-cancel-no-copy（flags=1、ptr=0） | 2,845,456 | 2,849,232 | 6,170,160 | 4.41 MiB |

四种场景的 \`malloc_trim(0)\` 返回值均为 1。

### 关键观察

1. 所有 Canvas / Context wrapper 已 finalization 后，GLIBC \`uordblks\` 与创建场景前相比仅变化约 -7.5 KB 至 +10.4 KB；没有留下与 460×460 RGBA backing store 或连续 PageRecorder snapshots 同量级的 GLIBC live allocation。
2. 与此同时，\`fordblks\` 大幅增加，说明这些分配已经回到 GLIBC allocator 的可复用空闲空间，但 arena 仍持有这些页。
3. \`clearAllCache()\` 对四个场景的 RSS 几乎没有影响（变化 0–12 KiB）；随后 \`malloc_trim(0)\` 将 RSS 分别降低约 8.47、24.57、3.57 和 4.41 MiB。
4. \`putImageData\` 无 flush 场景先产生大量 PageRecorder snapshot 分配；Context finalization 后 GLIBC live bytes 回到基线，约 24.57 MiB 的 RSS 再由 malloc_trim 归还。
5. ABI-valid 的 frame-cancel-no-copy（flags=1、ptr=0）在 wrapper finalization 后回到 GLIBC live-byte 基线；trim 释放约 4.41 MiB RSS。

**结论（证据范围）：** 结合 Skia 源码中的 PixelRef calloc/free 路径、Canvas/Context finalization、GLIBC \`uordblks/fordblks\` 变化，以及 malloc_trim 后 RSS 显著下降，当前证据强烈支持：大部分残留 RSS 是 GLIBC allocator 保留的空闲 arena 页面，而不是仍被引用的 Canvas/Skia backing store。

这仍是 GLIBC 聚合统计，不是对每一个 846,400-byte PixelRef 指针的逐笔 free trace；不能据此声称已直接观测每一次 Rust Drop 或每一个 PixelRef destructor。若需要逐指针证明，需构建带 Skia 自身 instrumentation 的 native binary，而不是继续用进程 RSS 推断。

### CI 总结果

Run #109：

- 显式 GC S31 memory stress：2/2 通过；
- GLIBC backing-store release probe：6/6 通过；
- 完整 \`npm test\`：146 passed、0 failed、18 skipped；
- SDK 检查、四个 XTENSA AOT 示例构建均通过。

### 下一步

0c.3.5.4.1 的分配来源归因与 0c.3.5.4.2 的 backing-store / GLIBC release 验证均已完成。S31 surface flags / ptr 合法组合也已由 ABI 源码和新增测试确认：flags=1 full-panel no-copy 必然 ptr=0；flags=0 APP-owned surface 才能 acquire RGB565 ptr。下一步 0c.3.5.4.3 聚焦 trim 后仍无法解释的残留与 Skia cache / GLIBC arena 边界，随后再做 0c.3.5.4.4 长循环稳定性验证。

## 本阶段边界与验收

本阶段只建立可重复的分配归因数据，不修改：

- discardGfxFrame()；
- Commit / Cancel 所有权转移；
- Host.stop()；
- Canvas 的生产释放策略。

验收需要：

- 十二种 ABI-valid 场景都在独立进程完成；
- 所有跟踪 Canvas / Context wrapper 在最终 GC 后均不可达；
- 输出真实 native binary 与 ELF allocator 证据（Linux CI）；
- 输出按场景分组的 memory / smaps 样本；
- 不把 memory growth 的原因提前归结为 mimalloc、Skia cache 或 Native leak。

0c.3.5.4.1 分配来源归因与 0c.3.5.4.2 GLIBC backing-store release 验证已完成；下一阶段进入 0c.3.5.4.3，核对实际 S31 profile flags / ptr 组合及剩余 cache / allocator 边界。

## 上游源码

- [Canvas 0.1.100 Cargo.toml](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/Cargo.toml)
- [CanvasElement / Context wrapper](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/src/lib.rs)
- [Rust Context::new / flush](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/src/ctx.rs)
- [Rust Surface Drop](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/src/sk.rs)
- [C++ Skia Surface create / destroy / cache purge](https://github.com/Brooooooklyn/canvas/blob/v0.1.100/skia-c/skia_c.cpp)
- [Skia Raster Surface](https://github.com/google/skia/blob/fe2718df5f53a681087be6f0539045ca1b4b8c09/src/image/SkSurface_Raster.cpp)
- [Skia PixelRef allocation / destruction](https://github.com/google/skia/blob/fe2718df5f53a681087be6f0539045ca1b4b8c09/src/core/SkMallocPixelRef.cpp)
- [Skia standard malloc port](https://github.com/google/skia/blob/fe2718df5f53a681087be6f0539045ca1b4b8c09/src/ports/SkMemory_malloc.cpp)
- [Skia PurgeAllCaches](https://github.com/google/skia/blob/fe2718df5f53a681087be6f0539045ca1b4b8c09/src/core/SkGraphics.cpp)
