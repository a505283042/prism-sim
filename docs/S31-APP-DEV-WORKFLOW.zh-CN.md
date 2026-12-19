# S31 APP 开发工作流（阶段 4）

基线：Windows 本机验收记录提交 `56ffdfca48604545acd1d8151198ee625498baa4`，分支 `work/s31-desktop-integration`。本阶段独立分支 `work/s31-app-dev-workflow`，不改变已验收的固件、SDK ABI 4.5、APP ID 和设备 Profile。

## 目标

- 桌面宿主对外名称统一为 PrismOS；新增默认 S31 的 `prism-desktop.cmd`，保留旧入口、虚拟卡目录和兼容接口。
- 让已有 APP 源码直接经过 Prism SDK → WASM AST → 模拟器安装 → 启动，无需手工寻找安装包。
- WASM 开发产物与真机 AOT 产物隔离；编译失败停止启动、清除临时构建目录，不误运行旧版。

## Windows（已安装原生模拟器、WSL 和 SDK）

关闭旧模拟器。在 PowerShell：

```powershell
cd D:\ESP32\prism-sim
.\prism-desktop.cmd --wsl Ubuntu --build --app ..\prism-sdk\apps\game.2048
```

SDK 需有 `tools/build.py` 和可执行的 WASM 编译工具链；Windows 仅通过 WSL 调用 SDK。指定 `--sdk ..\prism-sdk` 可显式覆盖相邻 SDK 的默认选择。APP 参数为包含 `app.toml` 的工程目录，支持绝对路径、空格和中文路径。已编译安装包继续使用 `--app <包.ast>`（不带 --build）；外置资源使用 `--resources <资源根目录>`。本阶段没有加入自动重载或 GUI 编译按钮。

输出结构（S31）：

```
APP/
  app.toml
  ...
  dist/riscv/<id>.ast                  # 正式设备产物，不修改
  build/prism-sim/dist/riscv/<id>.ast  # 本地模拟器开发包
```

编译使用 `--no-aot --target riscv`，仅用于桌面 WASM 调试。SDK 会运行 verify_ast，成功的包通过临时目录原子发布。不生成真机 AOT，不使用正式签名密钥，不自动烧录。外置资源不自动生成。本地调试仍沿用已有安装事务与虚拟 SD 卡，更新保留存档。

## 验收

自动化：`python -m unittest discover -s desktop -p test_app_build.py -v`；原生 CI 固定固件和 SDK 基线，复制 SDK 的 2048 工程（带空格路径），用 --build 实际编译，核对正式 AOT 路径的哨兵内容不变，启动 Qt 460×460、保存截图、触摸、HOME、重新打开、跨板型卡隔离。旧 AST 入口仍兼容。Windows 命令调用也有模拟单元测试。

Windows 本机需要单独验证：

1. 新入口显示 PrismOS，旧入口仍可启动。
2. 从源码编译 2048，自动安装启动；尺寸 460×460。
3. 修改并重新编译后运行新版；原正式 dist 包不变。
4. 编译失败输出具体错误，且不启动旧包。
5. HOME / 重新进入 / 截图正常，旧卡数据保留。

边界：宿主 UI 命名调整不修改固件内部原有 Aster 文案；音乐虚拟服务、真实蓝牙、真机内存及性能仍属于后续独立阶段。不能以电脑性能替代 S31 实机验收。

## 自动化验收实录（2026-12-19）

代码基准：`3f7176e40bffe060bd201e8158d31089a3dafc20`。

| 检查 | 实际结果 |
|---|---|
| 构建流程 Python 单元测试 | 7 PASS |
| 固件路径选择 | 1 PASS |
| Linux 原生 Shell | PASS：7 张 460×460 帧，84 次 tick 确认，5 张不同图像 |
| 实际 SDK 的 2048 工程（路径含空格）→ --build → Qt | PASS：WASM 9455 bytes，SDK 验包通过，正式 dist 哨兵不变，Qt 生命周期/截图/卡隔离通过 |
| Simulator and pinned SDK | 147 PASS，0 FAIL，18 SKIP（既有可选 fixture） |

CI：[原生桌面](https://github.com/a505283042/prism-sim/actions/runs/50471136897) / [模拟器和 SDK](https://github.com/a505283042/prism-sim/actions/runs/50471136891)，均 success。

本阶段实际 Windows + WSL 的新一键入口仍待本机验收；WSL 路径传递、错误处理和中文路径采用模拟单元测试，Linux 端实际 SDK/Qt 测试不能代替 Windows 可见窗口测试。
