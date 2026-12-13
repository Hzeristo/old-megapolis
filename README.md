# Megapolis old-client research

这是一个面向本地复刻的研究仓库，目标是将 2016–2018 老版本《Megapolis》（以 4.07 为主线）完整接入本地离线权威后端，实现原汁原味的单机可玩体验，并为后续 Windows 桌面化 / 原生前端保留统一架构边界。

## 仓库结构与文档导航

| 目录 / 文档 | 职责 |
|---|---|
| [`HANDOFF.md`](HANDOFF.md) | **当前进度总览与下一阶段主线**（进入仓库首选阅读） |
| [`scripts/README.md`](scripts/README.md) | **统一启动与运维脚本**（一键开玩、关停、网关、设备预置、切语言） |
| [`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md) | **已编码工程组件正式规格书**（`abba_adapter` / `domain` / `legacy_xml` / `gateway` / `server` / Schema / 路由 / 测试矩阵） |
| [`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md) | **工程实战经验与避坑手册**（跨版本键偏移、水面锯齿、零改 SO 汉化、`adb reverse` 大文件截断、PowerShell 5.1 / NDK 坑点） |
| [`notes/APK-INTEGRATION-STATUS.md`](notes/APK-INTEGRATION-STATUS.md) | 4.07 APK 实机接入状态与验收日志/截图清单 |
| [`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md) | 公开 CDN 冷备镜像审计与 `SQA\x01` 归档格式实证 |
| [`notes/NAMED-STORAGE-RECOVERY.md`](notes/NAMED-STORAGE-RECOVERY.md) | `abba\x01/\x02/\x03` 二进制格式与反汇编锚点参考 |
| [`notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md`](notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md) | 单机本地替代层产品范围与长期目标规格 |
| [`rebuild/local_service/`](rebuild/local_service/README.md) | Python 标准库 + SQLite 本地权威服务、4.07 兼容网关、单元测试与打包/分析工具 |
| [`rebuild/native_layer/`](rebuild/native_layer/README.md) | CMake / NDK 原生重建储备底座与历史 patch 登记簿 |
| `analysis/apk-dump/` | 人工整理的审阅摘要；原始 APK、大体积解包与本地数据按 `.gitignore` 管理 |

## 快速启动（纯离线）

```powershell
# 一键拉起纯离线网关 + Megapolis_X86_API28 模拟器 + adb reverse + 4.07 APK
powershell -ExecutionPolicy Bypass -File .\scripts\start_game.ps1

# 切换界面语言（zh / en / ru / ...）
powershell -ExecutionPolicy Bypass -File .\scripts\switch_language.ps1 -Lang zh

# 一键优雅关闭游戏、模拟器与网关
powershell -ExecutionPolicy Bypass -File .\scripts\stop_game.ps1
```

## 当前主线结论（2026-12-12 已纯离线实机验收）

4.07 零 native 逻辑绕过实机全链路已全面闭环：本地已冷备国际服公开 CDN（`live-rev83782-sidechannel`）52/52 核心静态文件及主城周边 392 张海岸瓦片；经 `abba_adapter.py` 修复 `city_items_2.bin` `+1` 键偏移、`textures_2_png.plist` 直拉 PNG、配套 `city_earth.dat` 修复水面 128×128 阶梯锯齿、`HTTP/1.1 Keep-Alive` 修复 `adb reverse` 大文件截断、高优先级 `font_zh.zip`（含 `stxihei.ttf` + `Code.strings.zh`）实现零改 SO 100% 简体中文，以及 `domain.py` + `POST /check_and_perform` 实现真实墙钟倒计时防刷与跨冷重启 SQLite 存档（9/9 单元测试通过）。下一阶段聚焦 **Windows 桌面化/原生操作体验** 与更多建造/生产玩法实机覆盖。

## 验收规则

真实 APK 在隔离 Android 模拟器中的纯离线运行日志（`curr_console.log`）与实机截图（`screencap`）是唯一功能验收依据；单元测试与接口检查仅用于开发期回归定位，且严禁将现役 `live-rev83782-sidechannel` 资产冒充为 2018 冻结 `.108` 快照。
