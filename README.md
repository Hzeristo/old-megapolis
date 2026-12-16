# Megapolis old-client research

这是一个面向本地复刻的研究仓库，目标是将 2016–2018 老版本《Megapolis》（以 4.07 为主线）完整接入本地离线权威后端，实现零 `libaCity.so` 改写的纯离线单机可玩体验，并为后续 Windows 原生前端保留统一架构边界。

## 仓库结构与文档导航

| 目录 / 文档 | 职责 |
|---|---|
| [`HANDOFF.md`](HANDOFF.md) | **当前进度总览与文档索引**（进入仓库首选阅读） |
| [`scripts/README.md`](scripts/README.md) | **统一启动与运维脚本**（一键开玩、关停、网关、设备预置、切语言） |
| [`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md) | **已编码工程组件规格书**（`abba_adapter` / `domain` / `legacy_xml` / `gateway` / Schema / 路由） |
| [`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md) | **4.07 工程守则与避坑速查**（二进制/协议红线、模拟器/ADB/PS 5.1 要点） |
| [`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md) | 公开 CDN 冷备来源、`SQA\x01` 归档布局与历史归档排查结论 |
| [`notes/NAMED-STORAGE-RECOVERY.md`](notes/NAMED-STORAGE-RECOVERY.md) | `abba\x01/\x02/\x03` 二进制格式与反汇编锚点参考 |
| [`notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md`](notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md) | 单机本地替代层产品范围与长期目标规格 |
| [`rebuild/local_service/`](rebuild/local_service/README.md) | Python 标准库 + SQLite 本地权威服务、4.07 兼容网关、单元测试与工具链 |
| [`rebuild/native_layer/`](rebuild/native_layer/README.md) | CMake / NDK 原生重建储备底座与历史 patch 登记簿 |
| `analysis/apk-dump/` | 人工整理的审阅摘要；原始 APK、大体积解包与本地数据按 `.gitignore` 管理 |

## 快速启动（纯离线）

```powershell
# 推荐：双击根目录桌面化一键壳（纯离线网关 + RTX 无头模拟器 + scrcpy 60 FPS + 鼠标滚轮缩放 + 关窗自动停服）
.\Play_Megapolis_407.bat

# 或命令行拉起纯离线网关 + Megapolis_X86_API28 模拟器 + adb reverse + 4.07 APK
powershell -ExecutionPolicy Bypass -File .\scripts\start_game.ps1 -Desktop

# 切换界面语言（zh / en / ru / ...）
powershell -ExecutionPolicy Bypass -File .\scripts\switch_language.ps1 -Lang zh

# 一键优雅关闭游戏、模拟器与网关
powershell -ExecutionPolicy Bypass -File .\scripts\stop_game.ps1
```

## 当前主线状态（2026-12-15）

4.07 零 `libaCity.so` 改写纯离线全链路已闭环，详细清单见 [`HANDOFF.md`](HANDOFF.md)：

- **100% 离线冷备**：`cdn_rev83782_snapshot`（52/52 核心静态文件）+ `cdn_rev83782_asset_cache/iCity` 全量 **`217,359` 文件 / `13.90 GB`**（含 `647/647` 原生 `SQA\x01` `.nqm` 模型、全房间地表覆盖层与全商店页签）。
- **单机权威后端与核心玩法**：Python 标准库 + SQLite 分层后端（55 项单测），完整覆盖墙钟倒计时、多阶段工地与材料仓库、全 5 房间扩地持久化、免费银行直充、30 单机 NPC 每日赠礼与无条件入库、大机场/公交/单轨/地铁/铁路/环城/GSM、航天港/科研基地/军工流水线/五角大楼/石油管网。
- **2018 经典内容与视觉统一**：商店/任务线 2018 纯化、Room 0 全量经典地标与三大终局综合体 + Room 1 采矿工业区复原、75 组 / 214 对象 2018 经典建材还原、北部老机场 0 像素对齐、以及开局建筑与水电设施 2019 三代贴图统一。
- **验收原则**：单测只守卫通用引擎不变式（不堆脆弱快照），视觉/空间/新机制改动经 `preview_layout.py` 与隔离模拟器纯离线实机目检（严禁触碰玩家真存档 `megapolis-live-verify.db`，不得将 `live-rev83782-sidechannel` 冒充为 2018 冻结 `.108` 快照）。
