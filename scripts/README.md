# 运行与运维脚本索引 (`scripts/`)

所有启动、停止、设备初始化与语言切换脚本统一收敛在此目录（兼容 Windows PowerShell 5.1）。

> **说明**：若本机 PowerShell 执行策略限制直接运行 `.ps1`，可在命令前加 `powershell -ExecutionPolicy Bypass -File .\scripts\<脚本名>.ps1 ...`。

| 脚本 | 用途 | 常用示例 |
|---|---|---|
| [`start_game.ps1`](start_game.ps1) | **一键开玩**：自动后台拉起纯离线网关 → 启动/复用 `Megapolis_X86_API28` 模拟器 → 映射 `adb reverse tcp:8765` → 启动 4.07 APK | `.\scripts\start_game.ps1` / `.\scripts\start_game.ps1 -Gpu host` / `.\scripts\start_game.ps1 -OnlineCdn` |
| [`stop_game.ps1`](stop_game.ps1) | **一键关闭**：强停游戏 → 优雅关闭模拟器 → 停止本地 `gateway` 进程 | `.\scripts\stop_game.ps1` / `.\scripts\stop_game.ps1 -KeepEmulator` |
| [`start_gateway.ps1`](start_gateway.ps1) | 单独启动本地兼容网关（默认纯离线，含端口占用与依赖资产预检） | `.\scripts\start_gateway.ps1` / `.\scripts\start_gateway.ps1 -OnlineCdn -Background` |
| [`seed_device.ps1`](seed_device.ps1) | 幂等预置模拟器 `.108` 静态资产、`city_items_2_407.bin`、`textures_2_png.plist`、`city_earth.dat`、`*.strings.108`、`font_zh.zip` 与 `preferences.txt` | `.\scripts\seed_device.ps1 -Lang zh -ClearEarthCache` |
| [`switch_language.ps1`](switch_language.ps1) | 查看或一键切换游戏语言（绕过俄区 APK 菜单缺失国旗按钮限制） | `.\scripts\switch_language.ps1 -Show` / `.\scripts\switch_language.ps1 -Lang en` |

## 环境初始化与底层工具（位于 `rebuild/`）

- 首次安装 D 盘 Android SDK 与创建 `Megapolis_X86_API28` AVD：[`rebuild/local_service/tools/setup_android.ps1`](../rebuild/local_service/tools/setup_android.ps1)
- CMake/NDK 原生底座配置：[`rebuild/native_layer/tools/configure_native.ps1`](../rebuild/native_layer/tools/configure_native.ps1)
- `abba\x02` 键位适配与目录导出：`python -m megapolis_local_service.abba_adapter`（详见 [`notes/COMPONENT-SPEC.md`](../notes/COMPONENT-SPEC.md)）
