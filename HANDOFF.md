# Megapolis 4.07 项目交接总览 (`HANDOFF`)

更新日期：2026-12-16（分支 `codex/native-patch`）

## 目标与红线

基于只读 `rev-83782` 离线冷备 + Python 3.14 标准库 / SQLite 权威后端，**零 `libaCity.so` 二进制改写**复原纯离线可玩的 2016–2018 经典《Megapolis》（主线客户端 `4.07.22480`，`com.socialquantum.acity`），同时为后续纯 Windows 原生前端保留统一后端边界。

---

## 当前已完成基线（全部经纯离线 API 28 模拟器实机验收）

1. **全量纯离线静态资产与桌面一键壳**
   - 只读源快照存于 `rebuild/local_service/data/cdn_rev83782_snapshot/`（`52/52` 文件），全量贴图与模型冷备于 `data/cdn_rev83782_asset_cache/iCity/`（**`217,359` 文件 / `13.90 GB`**，含 `647/647` 原生 `SQA\x01` `.nqm` 模型、全房间地表瓦片与全部 8 大商店页签）。
   - 全部 4.07 适配产物落盘 `data/rev83782-test-static-root/`（`city_items_2_407.bin`、`city_hierarchy_407.yml`、`city_options_407.yml`、`city_quests_407.yml`、`city_earth_407.dat`、`textures_2_png.plist`、`object_images.city@2x.zip`、`font_zh.zip`）。
   - [`Play_Megapolis_407.bat`](Play_Megapolis_407.bat) + [`scripts/start_game.ps1`](scripts/start_game.ps1)：一键启动纯离线网关、RTX `-gpu host` 无头模拟器与 `scrcpy 5.0.1` 桌面窗口（鼠标滚轮缩放、`init.lua` 最小缩放 `0.14`、零改 SO 全简体中文、启动前 `.108` MD5 自动增量推送、关窗自动回收）。

2. **单机权威后端与全玩法闭环**
   - 严格无环分层架构（见 [`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md)）：`models` ← `catalog` / `repository` ← `clock` ← `handlers/*` & `v1_api` ← `domain` ← `gateway` / `server`。
   - **单机化与基础玩法**：免费银行直充（`classes2.dex` `PaymentSystemGP_R3`）、原版绿钞/地契扩地（隐藏好友邀请）、全 5 个常驻房间（Room 0/1/2/4/5）独立持久化与全屏 HD 世界地图、30 位英文网名风格单机 NPC（[`content/npc_roster.json`](rebuild/local_service/content/npc_roster.json)）每日赠礼与无条件入库、`<quests>` 成就/等级持久化与任务直达跳转。
   - **交通与中后期运营后端**：国际大机场航班、公交车站 8 大区域/购车/派发/汽车厂/大巴设计院、单轨与地铁 `extended_variants`、区域/国际火车与 `hire_bot`、环城高速（含环城地图弹窗）与 GSM/Uber Telecom 被动收款及 `multi_pick_object`、航天港与科研基地三段式制造发射、军工流水线 3 态队列与五角大楼 9 槽军事行动（含 30 分钟冷却与 2 绿钞加速）、石油钻井/抽油管网、税收/仓库升级/收藏。

3. **Room 0 & Room 1 2018 时代纯度、建材与三代贴图统一**
   - **商店与任务纯化**：rev 111 适配器屏蔽 2,288 个商店条目并恢复 18 个经典条目。按[统一名单](rebuild/local_service/src/megapolis_local_service/classic_407.py)屏蔽城市市场、邮件中心、配送点、工业学院、主城矿场及实验室。旧档记录保留，4.07 同步时隐藏。`city_quests_407.yml` 保留全部 YAML 锚点并屏蔽 2024 改版与崩溃任务、复活 2016–2018 主线与经典老机场链。
   - **Room 0 全量经典地标与终局综合体**：外置声明配置 [`content/classic_407_room0_overlay.json`](rebuild/local_service/src/megapolis_local_service/content/classic_407_room0_overlay.json) + 自动几何派生 + 通用 `skins:` 解包；清除全部 9 处 `#ПП` 改版大坑；恢复北部老机场并完成 0 像素对齐（`airport_terminal_stage1 (41, 74)` / `airport_back (38, 72)` / `airport_road (39, 70)`，含旧档自动迁移）、西部家具厂松树林、84 处静态锁定/被动地标、5 处孤儿地标（清零 `key 121` 任务锁）、直升机场、历史研究所及军事/科研/航天港三大综合体（434 处经典链 + 全 8 处基地 `scripts2/overlays.lua` 地表覆盖层）。
   - **Room 1 采矿工业区**：40 座经典地标全量重连（Lv.28 解锁）、阶段对齐 `complex_objects` 克隆及经典铁路还原。
   - **2018 经典建材与 2019 三代贴图统一**：75 组 / 214 对象后 2020 通用三件套（`blueprint`/`rebar`/`concrete_truck`）全部还原为 2014–2018 Megapolis Wiki 实证经典材料并净化单机赠礼池；37 处开局建筑、水塔/电站全家族（清除 `*2025` 单朝向覆盖并恢复双朝向烟囱/蒸汽动画）及商店遗漏项统一至 2019 经典三代贴图。

---

## 常驻研发工具与验证基线

- **工具**：[`tools/re_query.py`](rebuild/local_service/tools/re_query.py)（`libaCity.so` 离线索引 + `native_symbols_407.json`）、[`tools/preview_layout.py`](rebuild/local_service/tools/preview_layout.py)（`textures_2.plist` 0 像素离线合图）、[`tools/emu_ui.py`](rebuild/local_service/tools/emu_ui.py)（ADB 坐标网格、安全区防吞触与 `NO-OP` 帧差检测）、[`tools/precache_assets.py`](rebuild/local_service/tools/precache_assets.py)。
- **验证**。在 `rebuild/local_service` 下设置 `$env:PYTHONPATH = "src"` 后运行 `python -m unittest discover -s tests -v`（2026-12-16 通过 78 项）。新机制、视觉和坐标改动需用隔离 API 28 模拟器纯离线目检，勿操作玩家真存档 `data/megapolis-live-verify.db`，结束后回收后台进程。

---

## 后续可选方向

- Room 2（旅游岛）/ Room 4（拉斯梅加斯）/ Room 5（落基山脉）按需巡检收口，或深化 Room 1 矿区运营后端；
- 整包迁移至 `E:` 盘纯离线运行；
- （远期）复用同一 SQLite 权威后端与全量离线 PNG/`textures_2_png.plist` 评估纯 Windows 原生等距渲染前端。

---

## 文档地图

- [待修复 Bug 清单](notes/KNOWN-BUGS.md) · [#6 对象引用修复与验收](notes/KNOWN-BUGS.md#bug-6-plan)
- 启动与运维脚本：[`scripts/README.md`](scripts/README.md)
- 工程组件规格书：[`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md)
- 工程守则与避坑速查：[`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md)
- 静态资源来源与 `SQA\x01` 格式参考：[`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md)
- Named-storage 二进制参考：[`notes/NAMED-STORAGE-RECOVERY.md`](notes/NAMED-STORAGE-RECOVERY.md)
- 单机替代层产品规格：[`notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md`](notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md)
