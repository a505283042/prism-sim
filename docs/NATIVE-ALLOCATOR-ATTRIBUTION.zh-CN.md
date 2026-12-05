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

十三种场景分别在独立 Node 子进程中运行，全部启用 --expose-gc，并在采样点之间等待 GC / FinalizationRegistry：

1. canvas-create-destroy：只创建、取得 Context 并销毁 Canvas；
2. canvas-fill-rect：增加 deferred fillRect；
3. canvas-draw-image：增加 Canvas-to-Canvas drawImage；
4. canvas-draw-image-encode：drawImage 后执行 PNG 编码；
5. canvas-get-image-data：在持久 Canvas 上重复 getImageData；
6. canvas-put-image-data-persistent：在持久 Canvas 上重复 putImageData，不主动 flush；
7. canvas-put-image-data-flush：每次 putImageData 后执行 PNG encode，触发 flush / layer consolidation；
8. frame-cancel-no-copy：S31 Frame Cancel，不复制 committed Canvas；
9. frame-cancel-copy：S31 Frame Cancel，包含 committed Canvas -> draft 的 drawImage；
10. frame-cancel-no-copy-sync565：不复制 Canvas，但启用 RGB565 syncIn；
11. frame-cancel-copy-sync565：复制 Canvas，并启用 RGB565 syncIn；
12. frame-commit-copy-present：S31 Commit，包含 drawImage、Surface 替换、Screen present 和 PNG 编码；
13. frame-commit-copy-present-sync565：在 Commit 场景中同时启用 RGB565 syncIn / syncOut。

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

## 本阶段边界与验收

本阶段只建立可重复的分配归因数据，不修改：

- discardGfxFrame()；
- Commit / Cancel 所有权转移；
- Host.stop()；
- Canvas 的生产释放策略。

验收需要：

- 七种场景都在独立进程完成；
- 所有跟踪 Canvas / Context wrapper 在最终 GC 后均不可达；
- 输出真实 native binary 与 ELF allocator 证据（Linux CI）；
- 输出按场景分组的 memory / smaps 样本；
- 不把 memory growth 的原因提前归结为 mimalloc、Skia cache 或 Native leak。

后续 0c.3.5.4.2 再根据本阶段数据，针对 PixelRef / SkImage snapshot / PageRecorder 生命周期和 allocator page retention 设计更窄的实验。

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
