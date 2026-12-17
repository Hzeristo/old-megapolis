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

**有创建记录的临时对象引用已修复，rev 111 已屏蔽触发本地创建失败的后期建筑。正式 ID 加速扣费仍待单独核验。** 客户端在新对象取得正式 ID 前就能继续操作。原后端可能只提交创建，后续操作找不到对象却仍被记为已处理。创建触发的全量 `<field>` 会把较早的状态发回客户端。

修复前，12 月 13–16 日的 630 批 `check_and_perform` 中有 20 批包含负数 `item_id`，其中 15 批出现 `object_not_found`。45 条负数引用中有 21 条明确失败（含全部 16 条 `buy_all_materials`），另有 1 条 `move` 在回放中报告成功却未移动。日志无法统计画面回退次数。

<a id="bug-6-plan"></a>

#### 分步修复与验收（2026-12-16）

1. **已实施。** [4.07 批处理入口](../rebuild/local_service/src/megapolis_local_service/handlers/__init__.py) 使用[统一解析器](../rebuild/local_service/src/megapolis_local_service/handlers/object_refs.py)，移除按最新工地或飞机猜测目标的逻辑。买齐材料前校验阶段，去重解锁附带建筑，重试时恢复地图同步标志。未新增表或迁移旧档。
2. **已验证。** [回归测试](../rebuild/local_service/tests/test_object_refs.py) 覆盖错投、重试、重载与坐标复用等情形。抽取历史创建与引用序列，在隔离档补足库存并重建礼物后，39 条同批、3 条跨批引用均命中正确对象。另在独立 API 28 测试档中，建桥、买齐材料和完成任务同批提交，`-1044088` 命中 `8645319`，扣 12 绿钞。全量同步及客户端冷启动后仍为 `bridge`，余额 38。两次启动日志各出现 281 条 `storage_read_stl_t` 读取断言，原因未查。
3. **已复现缺少创建记录的三条加速请求。** 客户端先在本地放置对象，执行 `create` 时因 `Not enough infrastructure` 报错。失败的创建没有进入 HTTP 批次，画面仍显示施工，随后加速命令照常上报。解析器拒绝无来源引用并请求同步，无法阻止客户端先展示这次施工。

#### 后期内容与 #6 的关系（rev 111 已实施）

- **会话 27（修复前）**。API 28 测试档中复现了原批次 #172–174 的完整顺序和参数，即 `force_build(-1029178)`、`create(distribution_postal_point,30,93)`、`force_build(-1032186)`。客户端日志分别记录 `city_market (29,89)` 和 `postal_center (32,93)` 创建失败。同步后两座主建筑消失，余额从本地显示的 196 回到 200，只有配送点落库。其地基依赖 `postal_center`，旧后端接受了孤立的配送点。
- **会话 24**。用 `f73bbda` 适配器重建 rev 108 物品表。在可购买且共享动作表的 `create` 要求 `infrastructure` 的对象中，只有 [Lab](https://sqmegapolis.fandom.com/wiki/Lab)（`booster_lab`，2023 年）是 3×3。在空地 `(56,46)` 放置并加速它，复现 #2 `force_build(-1056092)`。原日志仅有 3×3 施工贴图及加速请求，建筑类型仍为高可信推断。rev 110 已隐藏该商店入口。
- **年代**。社区 Wiki 将 [City Market](https://sqmegapolis.fandom.com/wiki/City_Market) 和 [Mail Center](https://sqmegapolis.fandom.com/wiki/Mail_Center) 分别记为 2024-01-02 和 2024-10-02 引入。等级、售价、工期和资源要求与本地表吻合。[官方市场说明](https://social-quantum.helpshift.com/hc/en/11-megapolis/faq/2022-how-does-the-city-market-work/) 也列出 13 级、110,000 金币和 70 点基建，工期写作 18 小时，本地为 2 小时。[官方邮件中心说明](https://social-quantum.helpshift.com/hc/en/11-megapolis/faq/2081-mail-center-and-stamps-1726305002/) 确认配送点负责存放邮票。4.07 包内 `city_marketplace_util.lua` 提供玩家材料交易，2018 年的 [Leeds City Market](https://sqmegapolis.fandom.com/wiki/Update/05.14.2018) 则是另一座建筑 `leeds_city_market`。
- **对照实验**。只从共享动作组 2106 和 7205 移除 70 和 50 点基建要求，两个 `create` 均能上报，三座建筑冷启动后仍在。另观察到本地建造经验重复增加，及使用正式 ID 加速时客户端扣 3+1 绿钞、后端未扣、重启回到 200。原请求未携带 `gold`，[加速处理器](../rebuild/local_service/src/megapolis_local_service/handlers/city_ops.py) 缺省按 0 处理。应另用经典建筑核验定价。
- **已屏蔽**。rev 111 通过[共享名单](../rebuild/local_service/src/megapolis_local_service/classic_407.py)禁用城市市场、邮件中心、配套配送点和主城 [Mine](https://sqmegapolis.fandom.com/wiki/Mine) 的 4 个地基，同时隐藏这些建筑与 [Industrial Academy](https://sqmegapolis.fandom.com/wiki/Industrial_Academy) 的 5 个商店目标，延续实验室屏蔽。共 49,114 条目录记录，较 rev 110 仅以上 9 条变化。利兹市场和 Room 1 采石场未变。
- **验收**。隔离 API 28 旧缓存从 rev 110 自动升级到 111，原点位点击无建造弹窗。预置配送点在冷启动后仍保留于 SQLite，4.07 地图不可见。重放会话 24 和 27 的两个 HTTP 批次各两遍，返回全量同步，未新增配送点，金币、绿钞、经验均未变化。启动时仍有 281 条读取断言和一条陆军基地自动创建等级不足错误，未观察到这批建筑的基建资源错误。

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
