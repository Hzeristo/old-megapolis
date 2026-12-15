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
# 推荐：双击根目录桌面化一键壳（纯离线网关 + RTX 无头模拟器 + scrcpy 60 FPS + 鼠标滚轮缩放 + 关窗自动停服）
.\Play_Megapolis_407.bat

# 或命令行拉起纯离线网关 + Megapolis_X86_API28 模拟器 + adb reverse + 4.07 APK
powershell -ExecutionPolicy Bypass -File .\scripts\start_game.ps1 -Desktop

# 切换界面语言（zh / en / ru / ...）
powershell -ExecutionPolicy Bypass -File .\scripts\switch_language.ps1 -Lang zh

# 一键优雅关闭游戏、模拟器与网关
powershell -ExecutionPolicy Bypass -File .\scripts\stop_game.ps1
```

## 当前主线结论（2026-12-14 持续纯离线实机验收）

4.07 零 `libaCity.so` 改写全链路已全面闭环，详细进度见 [`HANDOFF.md`](HANDOFF.md)：

- **100% 离线资产冷备**：本地冷备国际服公开 CDN（`live-rev83782-sidechannel`）52/52 核心静态文件及 `textures.plist` 全量 **`217,359` 文件 / `13.90 GB`**（含全部 `647/647` 原生 `SQA\x01` `.nqm` 3D 模型、全房间地表覆盖层与 8 大商店页签，零外网零 404）；
- **单机权威后端与全玩法闭环**：Python 标准库 + SQLite 严格分层架构（46 项单元测试，含四层渲染与地表覆盖层契约守卫），完整覆盖真实墙钟倒计时、多阶段工地与材料仓库、经典工厂与航班合同、全 5 房间扩地持久化、免费银行直充、30 单机 NPC 每日赠礼与无条件入库、公交/单轨/地铁/大机场交通体系、GSM 通信与 42 枢纽环城高速（含环城地图弹窗）、2018 经典商店/任务线与成就跨重启持久化；
- **桌面壳与自动化工具**：RTX `-gpu host` + `scrcpy 5.0.1` + 鼠标滚轮缩放 + 零改 SO 全简体中文；配备离线符号索引 [`re_query.py`](rebuild/local_service/tools/re_query.py)、离线锚点合图校验 [`preview_layout.py`](rebuild/local_service/tools/preview_layout.py) 与 ADB 视觉验收工具 [`emu_ui.py`](rebuild/local_service/tools/emu_ui.py)；
- **当前进度**：Phase D Room 0 经典地标/树林与军事/科研/航天港三大终局综合体（含全 8 处基地地表覆盖层）已完成纯离线实机闭环，下一步顺延 Step 3（Room 1 采矿工业区）。

## 验收与强制工作流门禁

所有地图/静态资产/玩法改动必须依次通过 [`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md) §四定义的**四层渲染与数据契约门禁**（① 底图网格与瓦片冷备 → ② `scripts2/overlays.lua` 触发契约单测硬拦截 → ③ `auto_build_place`/`complex_objects`/贴图全链可达 → ④ 真实 APK 在隔离 API 28 模拟器的纯离线 `curr_console.log` 与 `screencap` 地面/建筑双重目检），严禁把单测通过或「仅建筑出图」等同于整区渲染合格，且严禁将现役 `live-rev83782-sidechannel` 资产冒充为 2018 冻结 `.108` 快照。
