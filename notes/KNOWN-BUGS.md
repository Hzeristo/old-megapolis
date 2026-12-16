# 待修复 Bug 清单 (`KNOWN-BUGS`)

记录日期：2026-12-16（分支 `codex/native-patch`，基线 `HEAD = f73bbda` + 未提交的 100 单机好友 / 隐藏实验室 / 地块解锁条件接线 `rev 110`，当前 62/62 单测通过）

---

## P0 / 功能缺陷（用户实机验收上报）

### 1. 火车站任务系统失效 & 中央站/国际站交互异常
- **现象**：
  - 火车站的任务系统完全失效；
  - 中央火车站点击后界面缺少文字、按钮点击无逻辑、无法购买火车；
  - 国际火车站无法正常升级。
- **排查线索**：
  - 检查 `city_items_2_407.bin` 中火车/站点配置、`railroad_events` / `transport` 键位与 4.07 `libaCity.so` 预期结构是否偏移；
  - 检查 `items.city.zh.strings` 是否缺失中央站 UI 词条，以及 `city_hierarchy_407.yml` 站点/火车类定义；
  - 检查后端 `handlers/transport_ops.py`（或相关铁路/升级/购车处理器）及站点升级链。

### 2. 北扩两处立交桥出口道路贴图与连接异常
- **现象**：
  - Room 0 北部扩建对应的两个立交桥，其出口道路贴图及与周边道路的连接存在问题。
- **排查线索**：
  - 检查 `city_options_407.yml` `roads -> "0" -> segments` 中 `road_junction` / `transport_overpass` 周边 `free_road` 坐标及 `require` 依赖（例如 `L28708 [20,53]->[20,58]` 要求 `road_junction_project_stage3`、`L28713 [31,97]->[71,97]` 要求 `transport_overpass_project_stage4`、`L28719 [32,70]->[38,70]`、`L29220 [17,96]->[21,96]`）；
  - 检查 `drawings.yml` / `classic_407_room0_overlay.json` 对应立交桥与 `overpass_crossing*` / `stub*` 贴图及坐标对齐。

### 3. 环路基础设施建筑地基点击无建造逻辑（如拿非利国际贸易中心）
- **现象**：
  - 环路周边基础设施建筑（例如「拿非利国际贸易中心」的地基），点击后没有任何建造逻辑/弹窗，只是一个孤立的静态地基。
- **排查线索**：
  - 核查「拿非利国际贸易中心」及同批环路周边地标在 `city_items_2_407.bin` 中的 `*_place` / `*_buildsite` 定义（`type` 类、后 4.07 引擎类、`key 121` 任务锁、`create_object` 指向及 `beltway` 依赖）；
  - 顺带全量扫一遍环路/公路基础设施 `*_place`，避免同类地基遗漏。

### 4. 家具厂贴图丢失 & 玩法疑似仍为 2026 生产逻辑而非 2018–2019 合同制
- **现象**：
  - 家具厂地图贴图丢失；
  - 高度怀疑玩法仍沿用 2026（`rev-83782`）生产家居逻辑，而非 2018–2019 原版合同制逻辑。
- **排查线索**：
  - 检查 `drawings.yml` / `textures_2_png.plist` 中家具厂各阶段贴图名及 `skins:` 解包状态（注意别破坏此前已恢复的松树林/道路子层）；
  - 检查 `city_items_2_407.bin` 中家具厂对象的类定义、`contracts` 字段及 4.07 经典合同表，将 2026 生产工坊逻辑还原为 2018–2019 合同制。

### 5. 比耶别墅（`villa_be`）人口生产未正常落盘
- **现象**：
  - 比耶别墅的人口生产疑似没有正确落盘生效。
- **已有实测线索**（来自 `megapolis-live-verify.db` `legacy_cmd_log` 只读记录）：
  - 存档中 `8645432` `(44, 50)` 与 `8645456` `(46, 51)` 类型均为 `villa_be`；
  - 点击收割 `pick` 时，后端返回：`{"coins_gain": 0, "contract_id": null, "exp_gain": 100, "item_id": "8645456", "route_stops": 1, "status": "picked_generic"}`——走了 `picked_generic` 兜底分支，未触发住宅人口生产/增长与落盘逻辑。
  - 下次直接核查 `villa_be` 在 `city_items_407_catalog.json` 中的类定义/属性与 `handlers` 的 `pick` / `house` 判定分支。

### 6. 前后端一致性回滚（已完成事件/计时过几秒卡顿后回退）
- **现象**：
  - 游戏中已经完成的操作/计时事件，过几秒钟画面卡一下后状态回退到未完成前。
- **排查线索**：
  - 检查客户端周期心跳/批量提交与后端 `field_sync_required` / `needs_resync` 触发全量 `<field>` 下发的竞态（例如某个未识别或被拒命令返回 `needs_resync`、或 `logical_time` / `process_end_ms` / `session_epoch` 与客户端时钟不一致导致回滚）；
  - 结合 `legacy_cmd_log` 与网关日志排查回退前最近一次 `sync` / `batch` 返回体。

### 7. 地块扩建：水下隧道建设阶段进度 & 商业岛默认建筑时代核查
- **现象**：
  - 需核查水下隧道（解锁 Room 0 `size_x_4` 商业岛）的建设阶段进度配置，以及解锁后在岛上出现的默认建筑（当前 `ROOM_ZONE_UNLOCK_RULES` / `city_options_407.yml` 挂的是 `business_sculpture (57,1)`、`business_coast_park (57,4)`）究竟是 2026（`rev-83782`）改版还是 2018–2019 经典原版。
- **排查线索**：
  - 对照 Megapolis 2018 Wiki 与 `city_items_2_407.bin` / `city_options_407.yml` 中 `underwater_tunnel_*` 全部阶段及 `zone_road_objects -> "3" -> extra_objects`。

### 8. 主地块正下方游艇与游艇船坞时代纯度核查
- **现象**：
  - 主地块正下方的游艇与游艇船坞高度疑似属于 2026（`rev-83782`）后期新增内容，不属于 2018 经典时代。
- **排查线索**：
  - 检查 `city_options_407.yml` `see_road: yacht:` 及 `drawings.yml` / `auto_build_place` 中主城南侧海岸游艇与游艇船坞相关对象，确认年代后按 2018 口径屏蔽或还原。

### 9. 搁浅船只修好装上浮船坞后点击“移走”无效
- **现象**：
  - 搁浅船只修好并装载到浮船坞（贴图形态）之后，点击移走按钮不会自动移走/清除。
- **排查线索**：
  - 抓取点击“移走”按钮时客户端发出的具体命令（如 `delete` / `sell` / `move` / `finish` / `pick` 或专用动作），核查该对象在 `city_items_407_catalog.json` 中的类与阶段流转，以及后端对应 handler 是否漏掉删除/终态结算。

---

## 顺带记录的轻微残留

- **旧存档未进入外区初始起点校准**：`megapolis-live-verify.db` 中尚未进入（`seeded=0`）的 Room 2（旅游岛）和 Room 5（落基山脉）仍保留旧的初始 `9×9` 起点 `(41, 43)` / `(50, 40)`（官方 `rooms_coordinates` 为 `(41, 41)` / `(50, 41)`，差 1–2 格）；可在 `reconcile_room_zone_unlocks` 中对 `seeded=0` 且 `width == 9` 的外区自动校准一次。
