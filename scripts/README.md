# 运行与运维脚本索引 (`scripts/`)

所有启动、停止、设备初始化与语言切换脚本统一收敛在此目录（兼容 Windows PowerShell 5.1）。

> **说明**：若本机 PowerShell 执行策略限制直接运行 `.ps1`，可在命令前加 `powershell -ExecutionPolicy Bypass -File .\scripts\<脚本名>.ps1 ...`。

| 脚本 | 用途 | 常用示例 |
|---|---|---|
| [`../Play_Megapolis_407.bat`](../Play_Megapolis_407.bat) | **Windows 双击开玩（推荐）**：自动绕过 PowerShell 执行策略，调用 `start_game.ps1 -Desktop` 启动 RTX 硬件加速无头模拟器 + `scrcpy` 纯游戏窗口；关窗自动存档退出 | 双击 `Play_Megapolis_407.bat`（或传 `-Fullscreen` / `-Mute`） |
| [`start_game.ps1`](start_game.ps1) | **一键开玩**：自动后台拉起纯离线网关 → 启动/复用 `Megapolis_X86_API28`（默认 `-Gpu host`）→ 映射 `adb reverse tcp:8765` → 启动 4.07 APK；加 `-Desktop` 启用无头 + `scrcpy` 桌面窗口 | `.\scripts\start_game.ps1 -Desktop` / `-Fullscreen` / `-ReinstallApk` / `-KeepRunningOnExit` / `-Gpu swiftshader_indirect` |
| [`stop_game.ps1`](stop_game.ps1) | **一键关闭**：关闭 `scrcpy` 窗口 → 强停游戏 → 优雅关闭模拟器 → 停止本地 `gateway` 进程 | `.\scripts\stop_game.ps1` / `.\scripts\stop_game.ps1 -KeepEmulator` |
| [`start_gateway.ps1`](start_gateway.ps1) | 单独启动本地兼容网关（默认纯离线，含端口占用与依赖资产预检） | `.\scripts\start_gateway.ps1` / `.\scripts\start_gateway.ps1 -OnlineCdn -Background` |
| [`seed_device.ps1`](seed_device.ps1) | 幂等预置模拟器 `.108` 静态资产、`city_items_2_407.bin`、`textures_2_png.plist`、`city_earth.dat`、`*.strings.108`、`font_zh.zip` 与 `preferences.txt` | `.\scripts\seed_device.ps1 -Lang zh -ClearEarthCache` |
| [`switch_language.ps1`](switch_language.ps1) | 查看或一键切换游戏语言（绕过俄区 APK 菜单缺失国旗按钮限制） | `.\scripts\switch_language.ps1 -Show` / `.\scripts\switch_language.ps1 -Lang en` |

## 桌面窗口键鼠操作（`Play_Megapolis_407.bat` / `-Desktop`）

- **左键点击 / 拖拽**：点击建筑、按钮与平移城市地图
- **鼠标滚轮**：在光标处直接放大 / 缩小地图（由 `classes2.dex` 内 `ACountryView` 滚轮转双指缩放桥实现，零 `libaCity.so` 改动）
- **Ctrl + 左键拖拽**：`scrcpy` 原生双指连续缩放
- **右键**：Android 返回 / 关闭弹窗
- **关闭窗口**：自动强停游戏落盘、保存模拟器快照并关闭后台网关（传 `-KeepRunningOnExit` 可保持后台常驻以便秒开）

## 环境初始化与底层工具（位于 `rebuild/`）

- 首次安装 D 盘 Android SDK 与创建 `Megapolis_X86_API28` AVD：[`rebuild/local_service/tools/setup_android.ps1`](../rebuild/local_service/tools/setup_android.ps1)
- CMake/NDK 原生底座配置：[`rebuild/native_layer/tools/configure_native.ps1`](../rebuild/native_layer/tools/configure_native.ps1)
- `abba\x02` 键位适配与目录导出：`python -m megapolis_local_service.abba_adapter`（详见 [`notes/COMPONENT-SPEC.md`](../notes/COMPONENT-SPEC.md)）
