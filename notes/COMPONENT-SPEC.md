# Megapolis 本地单机服务与工程组件规格书 (`COMPONENT-SPEC`)

版本：v1.7（Phase D Room 0/1 经典复原 + Room 0 全部 9 处 `#ПП` 2018 可点击入口/多阶段链恢复 + Room 0 中后期 7 大运营后端全量闭环与 54/54 单测）  
更新日期：2026-12-15  
产品范围基线：[`SINGLE-PLAYER-SUBSTITUTE-SPEC.md`](SINGLE-PLAYER-SUBSTITUTE-SPEC.md)  
实战避坑与经验沉淀：[`ENGINEERING-LESSONS.md`](ENGINEERING-LESSONS.md)

---

## 1. 系统拓扑与分层边界

```text
+-------------------------------------------------------------------+
| Android API 28 Emulator (Megapolis_X86_API28, ARM Native Bridge)  |
|   Megapolis_4.07_native_static_iap_signed.apk                     |
|     - 零 libaCity.so 玩法/内购补丁（仅 Java classes2.dex 离线桥）   |
|   - /sdcard/Android/data/com.socialquantum.acity/                 |
|       .108 预置包 → 网关更新至 city_items_2.bin.111              |
|       textures_2.plist.111 (PNG直拉版) + city_earth.dat.111       |
|       object_images.city@2x.zip.111 (含 Lua 407 兼容补丁)         |
|       font_zh.zip (stxihei.ttf + Code.strings.zh)                 |
|       preferences.txt (StaticObjects_Version=111, lang=6)         |
+---------------------------------+---------------------------------+
                                  |  adb reverse tcp:8765 -> tcp:8765
                                  |  HTTP/1.1 Keep-Alive (XML / 静态资源)
                                  v
+-------------------------------------------------------------------+
| Host Windows: rebuild/local_service/ (纯 Python 标准库 + SQLite)   |
|                                                                   |
|  [gateway.py]  HTTP/1.1 兼容网关、西里尔路径解码、静态与写透缓存     |
|       |                                                           |
|       +---> [legacy_xml.py]  4.07 XML 编解码 (barn/input_fill/    |
|       |                      buses2/military_orders/resources/    |
|       |                      unlocked_items/payments/friends/     |
|       |                      gifts/field bounds)                  |
|       +---> [domain.py]      LocalAuthority 薄门面 (286行)         |
|                 |-- [repository.py]  唯一 SQLite/锁/可重入事务层   |
|                 |-- [catalog.py]     只读 49,114 物品与全局配置表  |
|                 |-- [clock.py]       墙钟单调推进 & 惰性定时器结算 |
|                 |-- [handlers/]      命令注册表 (city/buildsite/   |
|                 |                    contract_flight/transport/   |
|                 |                    endgame/expand_room/payment/ |
|                 |                    social_gift/meta_ops)        |
|                 |-- [v1_api.py]      JSON v1 管理/前端 API 控制器  |
|                 +-- [models.py]      纯值对象、交通区域与 NPC 名册 |
|                                  ^                                |
|  [server.py]  JSON 管理/前端 API  | (共用同一 LocalAuthority 实例) |
|                                                                   |
|  [abba_adapter.py] 离线资产编译器：city_items_2/hierarchy/earth/Lua|
+-------------------------------------------------------------------+
```

**设计不变量**：
1. **单真值源与严格单向模块 DAG**：无论未来前端是 4.07 Android APK、桌面壳还是纯 Windows 原生前端，所有游戏经济、人口、时间倒计时、工地升阶、仓库库存与航班状态只由 `LocalAuthority` + SQLite 裁决；代码严格遵循无环分层：`models.py` ← `catalog.py` / `repository.py` ← `clock.py` ← `handlers/*` & `v1_api.py` ← `domain.py` ← `gateway.py` / `server.py`。
2. **单一事务与连接所有权**：`CityRepository`（`repository.py`）是唯一持有 SQLite 连接（`isolation_level=None`、WAL 模式、外键开启）、`RLock` 与可重入 `transaction()`（深度 0 `BEGIN`、嵌套自动 `SAVEPOINT`）的模块；仓库层之外**零裸 SQL**。
3. **纯标准库零第三方依赖**：`megapolis_local_service` 仅依赖 Python 3 标准库（`sqlite3`、`http.server`、`xml.etree.ElementTree`、`struct`、`zlib`、`zipfile`、`gzip`），开箱可跑。
4. **来源严格隔离**：原始冷备快照存于 `data/cdn_rev83782_snapshot/` 保持只读，所有 4.07 适配产物（`city_items_2_407.bin`、`textures_2_png.plist`、`object_images.city@2x.zip`、`font_zh.zip`）输出到 `data/rev83782-test-static-root/`，并统一标记为 `live-rev83782-sidechannel`。

---

## 2. 核心工程组件规格

### 2.1 `abba_adapter.py` —— 4.07 Named-Storage / Hierarchy 适配器与物品目录提取器

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/abba_adapter.py`](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py)
- **职责**：
  1. 修补 rev-83782 `city_items_2.bin`（`abba\x02`）相对 2018 4.07 的顶层（`72..148` 共 51 键）、嵌套容器（5 组子键）、`rk=10200` 全局配置段（交通配置 `10505..10508→10523..10526`、唯一收藏 `11356..11652`、Uber Telecom `11368..11379`、礼物无条件入库 `11114→{11115: 1}`、重建缺失的 `"beltway"` 环城高速配置以及五角大楼 `11239` 冷却时长/加速价目）及对象专项键（交通车辆/合同 `10509..11079`、铁路/环城/管道标签 `11112→11122`、GSM/收藏增益 `11367..11640`、环城枢纽 `11179/11180→11189/11190` 与未建 `beltway_*_back` 的 `profit_coef`）；对 `auto_creatable_building_place`、带前置依赖的 `building_place` 以及所有带 `key 753` 隐藏列表的对象注入 `key 10436 = 1`（`AND` 模式）；按超类及[精确对象名](../rebuild/local_service/src/megapolis_local_service/classic_407.py)隐藏 `2,288` 个后期商店条目并恢复 `18` 个经典条目；还原 67 段铁路（`rails`/`sleeper`）与 29 段单轨（`carrying_rail`/`monorail_support`）2018 经典建材；将 9 处 `#ПП` 大陆/海岸/失落海湾经典基建恢复为原生可点击 2018 `building_place`（清空线性锁、恢复双购卡与 2018 未建贴图、重连 5 条被删断的多阶段 `produce` 链）并禁用全部 7 处 2024/2026 施工大坑 `*_back`（另保留立交桥与 40 处环城 `*_back` 隐藏重连），以及禁用无 4.07 对应系统的后期点位（合计 74 处）；Phase D Scope B 进一步升级为从现存 `*_buildsite` 自动派生被删 `*_place` 与读取外部声明式配置，生成 `city_items_2_407.bin`，并提供 `patch_textures_plist_anchors()` 幂等修正 `iCity/textures_2_png.plist` 中 `water_system_place_v1` 遗留锚点（`(-89,181)→(-189,181)`）；
  2. 将 rev-83782 拆分出的 `drawings.yml` 与 `quests_updates.yml :: quests_goals_updates`（765 条，跳过 `can_start_events:`）合回 `city_hierarchy.yml`，注入 `use_new_quest_hints: true`、为 `hierarchy:` 注入 `HIERARCHY_407_COMPAT_ALIASES`（含 `residential_building_base→house_base`、`commercial_building_base→leisure_base`、`craft_line_material_base→materials`、`airport_plane_city_factory_base→metro_style_buildsite_factory` 并剥离 `board_orders_base→airport_terminal_stage1` 劫持）、重连 `zone_1/4/8/9` 解锁类并将 `room_2` 设为纯离线 33 级解锁，并在 `drawing` 段保结构地解包 `skins: default`、恢复原 `- forest:`/`- road:` 子层与补全 `auto_build_place`，生成 `city_hierarchy_407.yml`；另提供 `adapt_city_options_for_407()`（补回 `quest_goals_hints_templates:` 并重连环城/矿区 `require:`）生成 `city_options_407.yml` 与 `adapt_city_quests_for_407()` 生成 `city_quests_407.yml`；
  3. 解析 `abba\x02` 字符串表（`section_id = 500`）、1-based 共享 `drop_actions` 表（`root[620]`，`item[621] -> arr[idx - 1]`）、全局配置段（`spaceport_config` `11421`、`research_base_config` `11671`、`room_resources` `11135`、`action_costs` `10400` 以及幂等注入的五角大楼 `military_orders_config` `11239`：`11240=bin64(1800)`、`11260=i32(2)`）与全部对象段，导出供服务端 `CatalogRegistry` 使用的权威物品数值目录 `city_items_407_catalog.json`（`49,114` 条物品 + `configs`，含 `produce`、`materials`、`contracts`、`extended_variants`、航天港/科研基地/军工流水线/环城/GSM 电信/石油钻抽属性、巴士与火车车辆/合同参数、`expand` 参数及 `type_id`）；
  4. `adapt_object_images_zip_for_407(zip_path)`（CLI `--patch-object-images-zip`）：对 `object_images.city@2x.zip` 幂等注入三处 4.07 Lua 兼容补丁：① `scripts2/airport_new_plane.lua` 补本地 `get_table_size` 兜底；② `scripts2/craft_helicopter.lua` 为 `get_skins_manager()` 增加空值保护；③ `city_map_dlg.lua` 为 `build_zone()` 中 6 处未保护的 `framework:is_enable_map_warp_tool()` 增加存在性判断，修复世界地图半屏截断与外围房间热区缺失；
  5. `adapt_city_earth_for_407(src_dat, dst_dat)`：解包 rev-83782 全 7 房间 `30` 组地表覆盖层共 `85` 个 `variants.*.map` 为 4.07 期望的行数组，并确保字节长度非 `8192` 整倍数以规避 4.07 `read_stream_to_string()` 读取 bug。
- **二进制格式契约**：
  - 文件头 8 字节：`b"abba\x02\x00\x00\x00"`；
  - 容器 tag 高 2 位定义计数字宽：`0x40` = `u8`、`0x80` = `u16`、`0xC0` = `u32`；低 6 位为类型（`0x00` dict、标量 `0x01/0x02/0x09` 1B、`0x04/0x05/0x08` 4B、`0x06/0x10` 8B）；
  - 字符串池位于根节 `key = 500`（`subkey 1` = UTF-8 strings blob，`subkey 2` = `u32 LE` offset 数组，均为相对池起始偏移，无绝对文件偏移）。
- **关键键位重映射表 (`REV83782_TO_407_TOP_KEY_MAP` + `REV83782_TO_407_NESTED_KEY_SPEC` + 交通键映射)**：
  - `1..70` 保持不变；`72..148` 整体前移 `-1`（其中 `134 → 131` 避免与 `135 → 134` 碰撞），同步重映射 5 组嵌套子键（`73→{74}`、`76→{77}`、`94→{93:{91,92}}`、`111→{112}`、`146→{147}`），不触碰 `12350` 等无关子树；
  - 全局交通配置段 `rk=10200`（经 `0x015c3fa8`/`0x015c2470`/`0x015c3810` 实证，幂等执行）：`10505..10508 → 10523..10526`（`+18`）、`10264..10279 → 10254..10269`（`-10`）、`10295 → 10285`、`10311 → 10301`、`11082 → 11084`（`+2`）、`11106..11111`/`11148`/`11152..11155`/`11286..11289`（`+10`）、`11346..11353`（`+20`）；
  - 交通车辆与生产/研究合同对象键（经 `0x0154cd4c`/`0x0154de7c` 实证）：`10509..10512 → 10527..10530`（`+18`）、`10538 → 10556`（`produce_barn_item`，支撑购车弹窗 `fill_buses`）、`10539..10542 → 10557..10560`（研究档位时长）、`10543..10546 → 10561..10564`、`10550 → 10568`、`11072 → 11074`（`+2`）、`11076..11079 → 11078..11081`（`+2`）；
  - 核心实机影响键：`75→74` + `76→{77}`→`75→{76}`（修复 `sqc_city_buildingplace_info::read_from` 异常中止）、`87→86`（`stage_length` 冷却毫秒）、`86→85`（`extra_exp`）、`82→81`（`shop_department`）、`90→89`（`type_id`）、`95→94`（`water_consume`）、`96→95`（`water_produce`）、`97→96`（`width`）、`111→{112}`→`110→{111}`（`features`）、`10505→10523`（恢复路线选择绿色 `选择` 按钮）、`10538→10556`（恢复购车弹窗 3 页列表）、以及注入 `10436 = 1`（防止锁定活动基建绕过 `key 75`/`626` 前置校验）。
- **公开接口与 CLI**：
  - `adapt_city_items_for_407(src_path, dst_path) -> dict`：返回扫描对象数、顶层/嵌套/交通配置重映射、`10436` 注入、隐藏后 4.07 商店物品与恢复经典商店物品统计；
  - `adapt_city_hierarchy_for_407(hierarchy_path, drawings_path, dst_path, *, quests_updates_path=None, enable_new_quest_hints=True) -> dict`：无损合并 `drawings.yml` 与 `quests_goals_updates` 并启用 `use_new_quest_hints: true` 生成 `city_hierarchy_407.yml`（`8,273,360` B）；
  - `adapt_city_options_for_407(src_path, dst_path) -> dict`：幂等注入 4.07 `quest_goals_hints_templates:` 生成 `city_options_407.yml`（`2,097,121` B）；
  - `adapt_city_quests_for_407(src_path, dst_path, *, catalog=None) -> dict`：幂等生成 2018 4.07 时代纯净版 `city_quests_407.yml`（`8,055,767` B，保留全部 `&` 锚点并规避 `8192` 整倍数流读 bug）；
  - `extract_catalog_from_abba2(city_items_path) -> dict[str, dict]`：导出完整物品数值表；
  - CLI：`python -m megapolis_local_service.abba_adapter <src_bin> <dst_bin> --export-catalog <catalog.json> --merge-hierarchy <city_hierarchy.yml> <drawings.yml> <city_hierarchy_407.yml> --quests-updates <quests_updates.yml> --adapt-city-options <city_options.yml> <city_options_407.yml> --adapt-city-quests <city_quests.yml> <city_quests_407.yml>`。

---

### 2.2 分层领域服务（`domain.py` + `models.py` / `catalog.py` / `repository.py` / `clock.py` / `handlers/` / `v1_api.py`）

- **模块职责切分**：

| 模块 | 行数 | 单一职责与生命周期边界 |
|---|---|---|
| [`models.py`](../rebuild/local_service/src/megapolis_local_service/models.py) | 407 | `ServiceError`、`CommandContext`、常驻 5 房间默认边界 `ROOM_DEFAULTS`、公交 8 大区域与车辆状态常量、军工流水线队列状态常量（`1=NEW, 2=WORK, 3=READY`）与 `parse_conveyor_queue`/`format_conveyor_queue`、五角大楼/仓库常量、30 位国际服 NPC 名册 `SOLO_NPC_ROSTER`、`safe_int`、`parse_complex_fill`/`format_complex_fill`（零依赖纯值层） |
| [`catalog.py`](../rebuild/local_service/src/megapolis_local_service/catalog.py) | 1,841 | `CatalogRegistry`：只读封装 v1 JSON 目录 + 4.07 49,114 条目录与 `global_configs`（航天港/科研基地任务与飞船、房间资源、五角大楼军备池与加速价目）+ 银行 SKU/扩地/交通/地铁 `extended_variants` + 流水线/环城/电信/区域火车站/钻油/抽油规格解析器 |
| [`repository.py`](../rebuild/local_service/src/megapolis_local_service/repository.py) | 2,104 | `CityRepository`：唯一 SQLite 连接、`RLock`、可重入 `transaction()`（`BEGIN` / `SAVEPOINT`）、原地 Schema 迁移、旧存档不兼容后 4.07 对象与老机场坐标幂等迁移、模板种子化与全量 CRUD（含 `room_states`、`objects`、`transport_*`、`profile_resources`、`military_orders`、`profiles.shed_capacity`、`gifts`、`npc_daily_gifts`、`payments_log`） |
| [`clock.py`](../rebuild/local_service/src/megapolis_local_service/clock.py) | 354 | `ClockAndTimerEngine`：单调墙钟推进与惰性倒计时结算（施工 `1→2/5`、住宅 `3→2`、商铺 `3/4→5`、合同/航班/单轨/地铁 `3→4`、军工流水线串行级联队列、抽油站完成入账 `petroleum_res`、公交/火车发车与维修、以及环城/GSM 电信/区域火车站/钻井站被动累积） |
| [`handlers/__init__.py`](../rebuild/local_service/src/megapolis_local_service/handlers/__init__.py) | 185 | `LegacyCommandRouter`：声明式命令注册表分发（含 `_dispatch_pick` 统一路由）、`(profile_id, session_epoch, cmd_id)` 幂等去重、透传 `payments` 并聚合 `needs_resync`/`field_sync_required`/`barn_sync_required`/`military_orders_sync_required` |
| [`handlers/city_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/city_ops.py) | 414 | `create`（含自动路由 `expand_base`、`unlock_room_base` 及即时购车合同直入 `<barn>`）/`mass_create`、`move`、`sell`、`clean`、`tick`/`mass_tick`、`pick`、`force_build` |
| [`handlers/buildsite_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/buildsite_ops.py) | 560 | 多阶段工地与仓库操作：`apply`、`apply_item_from_barn`/`apply_barn`、`apply_item`、`buy_all_materials`、`complete_build`/`replace`、`create_to_barn`/`sell_barn`、`receive_item_from_barn`/`move_from_barn`/`move_to_shed` |
| [`handlers/contract_flight_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/contract_flight_ops.py) | 392 | 工厂生产合同、飞机航班、单轨/地铁站台合同全周期（含 `<barn>` 零件消耗、转换器 `affect_items`、`put` 分发至流水线/发射台/抽油站、`force_contract` 路由至流水线） |
| [`handlers/transport_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/transport_ops.py) | 782 | 公交车站、区域与国际火车站/货运港、汽车厂与大巴设计院全套操作：`create_bus`（支持默认列车与 `bus_item_id`）、`bus_route`/`regional_route`/`transport_route`、`hire_bot`、`send_bus`（含 `trains_passengers` 等资源消耗）、`pick_bus`（含经验与房间资源产出）、`force_bus`、`repair_bus`、`sell_bus`、`put_object` |
| [`handlers/endgame_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/endgame_ops.py) | 1,344 | Room 0 中后期 7 大运营系统专属处理器：军工流水线（`put`/`pick`/`pick_and_sell`/`cancel`/`force`）、五角大楼军事行动（`military_get_orders`/`complete_order`/`cancel_order`/`skip_cooldown`）、航天港与科研基地发射及任务解锁、石油抽油站与 `force_pump`、环城/GSM/区域车站收集与 `multi_pick_object`、城市治理（`change_tax`/`upgrade_shed`/`upgrade_capacity`/`complete_collection`/`lock_resource`/`unlock_resource`/`force_resource_tick`） |
| [`handlers/expand_room_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/expand_room_ops.py) | 309 | 扩地与多房间：`apply_expand`（地契 `*_acts` + 绿钞 `*_real`）、`apply_unlock_room`、`handle_change_room`、`ensure_room_seeded`（首次进 Room 1/2/4/5 幂等种子化）与等级自动解锁检查 |
| [`handlers/payment_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/payment_ops.py) | 129 | 单机银行内购核验（`verify_purchase` / `check_android_balance`：幂等 `payments_log` 校验、按 SKU 入账钱币/城市币并产出 `<payments><payment status="ok\|duplicate\|failed"/>`）与 `buy_coins` |
| [`handlers/social_gift_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/social_gift_ops.py) | 418 | 30 位单机 NPC 每日随机赠礼（20 份/日，按 `wish_list` 加权并含 `act_of_expanding` 地契）、`apply_gift`（支持礼盒入库 `<barn>` 及工地 `来自礼物` 携带 `gift_id + item_id` 直接挂载材料并自动升阶）/`sell_gift`/`barn_gift`/`all_gifts_to_barn`/`send_gift`/`add_to_wishes`/`del_from_wishes`/`ask_material_gift` |
| [`handlers/meta_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/meta_ops.py) | 174 | `quest_list_accept`、`quest_accept`、`quest_inc_counter`、`quest_complete`、`set_quest_order`、`save_settings` |
| [`v1_api.py`](../rebuild/local_service/src/megapolis_local_service/v1_api.py) | 291 | JSON v1 API 控制器（与 4.07 legacy 协议解耦） |
| [`domain.py`](../rebuild/local_service/src/megapolis_local_service/domain.py) | 286 | `LocalAuthority` 薄门面（支持上下文管理器 `__enter__`/`__exit__`，组合全部子模块并提供 `open_legacy_session(profile_id, room_id=...)`、`ensure_profile`、`apply_legacy_batch`、`get_npc_visit_city`） |

- **SQLite 数据表规格**：

| 表名 | 主键 | 核心字段与职责 |
|---|---|---|
| `profiles` | `profile_id` | 玩家数值（`coins`, `gold`, `level`, `exp`, `population`, `max_population`, `tax`, `shed_capacity`, `respect`, `respect_level`）、当前房间（`active_room_id`）、时钟（`logical_time`）、版本号（`state_version`）、设置/解锁/心愿单（`settings_json`, `unlocked_items_json`, `wish_list_json`）、自增号（`next_object_id`, `next_barn_id`, `next_gift_id`）、会话代数（`session_epoch`, `last_cmd_id`） |
| `room_states` | `(profile_id, room_id)` | 常驻 5 房间（`0, 1, 2, 4, 5`）独立状态：`zero_x`/`zero_y`/`size_x`/`size_y`、`bounds_json`、`unlocked`、`seeded` |
| `objects` | `(profile_id, object_id)` | 建筑/道路/飞机/单轨/地铁/军工流水线/发射台/油井/抽油站实例，带 `room_id INTEGER NOT NULL DEFAULT 0` 与 `(profile_id, room_id)` 索引，严格按房间隔离存储 |
| `transport_sequences` | `(profile_id, kind)` | 交通车辆自增序号分配表（保障每辆巴士/火车实例 ID 稳定递增） |
| `transport_vehicles` | `(profile_id, kind, vehicle_id)` | 公交/区域与国际火车车队持久化表（`station_object_id`, `item_type`, `slot_index`, `state`, `route_friend_id`, `race`, `process_end_s`, `total_time_s`, `time_to_repair_s`, `reward_coins`, `reward_pop`, `extra_json`） |
| `profile_resources` | `(profile_id, resource_name)` | 房间与全局数值资源持久化表（`trains_passengers`, `drill_oil_res`, `petroleum_res`, `military_points` 等 205 种 `room_resources`，序列化为 `<country>` 直属整型属性） |
| `military_orders` | `(profile_id, slot_index)` | 五角大楼 9 槽军事行动板持久化表（`exp`, `military_points`, `mark`, `cooldown_until`, `name_index`, `models_json`, `tutorial`；活跃槽省略 `"t"`，冷却槽保留预生成 `models` 与 `t > 0`） |
| `inventory` | `(profile_id, item_type)` | 仓库材料与地契库存（`quantity`, `barn_id`, `updated_at`，含 `act_of_expanding` 等） |
| `gifts` | `(profile_id, gift_id)` | 待领取/出售的单机 NPC 赠礼队列（`from_user_id`, `from_name`, `item_type`, `quantity`, `created_at`） |
| `npc_daily_gifts` | `(profile_id, day_key, npc_id, kind)` | 每日赠礼/索要幂等发奖记录，保证同日重登不重复发奖、跨日刷新 |
| `payments_log` | `(profile_id, transaction_id)` | 单机银行内购流水与幂等防重表（`product_id`, `coins_delta`, `gold_delta`, `verified_at`） |
| `quests` | `(profile_id, quest_id)` | 任务状态（`status`, `counters_json`, `updated_at`） |
| `legacy_cmd_log` | `(profile_id, session_epoch, cmd_id)` | 4.07 命令幂等去重与审计日志（`command`, `uxtime`, `applied_at`, `result_json`） |
| `npc_relations` | `(profile_id, npc_id)` | 档案级独立 NPC 关系状态 |
| `command_log` | `(profile_id, command_id)` | JSON API 幂等去重表 |

- **核心状态机不变量**
  1. **档案种子化 (`seed_profile`)**：`apk_*` 档案首次创建时按 4.07 `assets/default_city.xml` 一次性种子化 54 个初始对象；非 `apk_` 单元测试档案保留原 2 对象基线。
  2. **墙钟惰性结算 (`ClockAndTimerEngine`)**：
     - 每次读取或执行命令前取 `max(logical_time, int(clock_source()))` 防时钟回拨；
     - 住宅 `state='3' → '2'`（恢复 `output_fill = population_increase`）；商铺 `state='3'/'4' → '5'`（可收金币/清理）；**合同工厂与飞机 `state='3' → '4'`**（可收货/落地收款 `pick`；`state='5'` 为过期报废态，触发 `clean` 复位至 `state='2'`）。
  3. **跨冷重启幂等与单事务会话 (`open_legacy_session`)**：`/get_user_stat` 在单事务内原子完成档案加载、递增 `session_epoch` 与时钟结算，避免多请求竞态。
  4. **临时地图对象引用**。[`handlers/object_refs.py`](../rebuild/local_service/src/megapolis_local_service/handlers/object_refs.py) 在分发前按命令区分地图对象、礼物、物品类型和车辆编号。创建结果记录房间、原始坐标与正式 ID。未显式提供负数 ID 时，按已观测的 4.07 规则 `-(1000000 + 1000*x + 2*y)` 推导临时引用。
     - 批内使用先前创建结果，跨批从同档同会话的 `legacy_cmd_log` 恢复。移动后仍以创建坐标识别，限定房间和命令顺序。已删除、无创建记录或多对象共用同一引用时，拒绝该条操作并请求全量同步。
     - 重发同一命令跳过已记录的操作，保留 `field_sync_required` 和 `needs_resync`，从当前状态生成地图。解析失败不会自动撤销同批其他命令。验收范围见 [Bug #6](KNOWN-BUGS.md#bug-6-plan)。
  5. **rev 111 内容过滤**。静态适配器与旧协议共享 [classic_407.py](../rebuild/local_service/src/megapolis_local_service/classic_407.py) 中的精确名单。固定地基禁用，商店目标隐藏。旧缓存发来的创建和仓库放置命令在扣费或消耗库存前被拒绝，混合批量创建仍保留其余合法对象的原始索引。XML 输出过滤地图、仓库和建筑仓库中的旧记录，SQLite 无需迁移。

---

### 2.3 `legacy_xml.py` —— 4.07 协议 XML 编解码器

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/legacy_xml.py`](../rebuild/local_service/src/megapolis_local_service/legacy_xml.py)（679 行）
- **公开函数与协议约束（全部经 `libaCity.so` 反汇编与 4.07 实机验证）**：
  - `login_to_xml(profile_id, server_time)`：生成 `/get_user_id` 响应，**严禁在根节点输出 `status` 属性**（`libaCity.so` `0x1bb1f7c..0x1bb1f94` 存在即判错）。
  - `city_to_xml(city, template_xml, *, type_id_resolver=None)`：
    - `<country>` 根节点：**严禁输出人工合成的 `room_information` JSON 属性**（`0x17581e0..0x1758a70` 存在即覆盖 `sqc_field_bounds`，导致 `商店→扩建` 空白与 `act_of_expanding` 报 `1041`）；动态边界严格通过 `<field zero_x zero_y size_x size_y bounds="...">` 传递；同时输出 `bus_region="NorthAmerica"`、`buses2="..."`（秒制 JSON，含精确原厂字段 `time_ro_repair`）、`train="..."`、`unlocked_items="..."`、`shed_capacity`、`owner_military_points`/`military_points` 以及全部直属整型房间资源属性（如 `trains_passengers`、`drill_oil_res`、`petroleum_res`），并附带 `<military_orders>[...]</military_orders>` 子节点（`0x013338b0`：活跃行动严格省略 `"t"`，冷却行动携带 `"t": rem_sec` 及预生成非空 `models`）；
    - `<barn>`（`0x1a25488`、`0x19d4280..0x19d4428`）：每次先清空模板子节点，按精确格式 `<{type_name} id="{barn_id}" quantity="{qty}" updated_at="{ts}"/>` 输出；
    - `<friends>`：输出 30 位单机 NPC `<friend>`，必须携带 `first_name`、`last_name=""`、`full_name`、`alias`、`respect_level="1"`、`active="true"`（否则退化显示 `"玩家"`），并附带 4 项直属布尔站点属性 `have_bus_station="true"`、`have_train_station="true"`、`have_international_port="true"`、`have_big_airport="true"`（`0x00c74de8` 解析）、`social_params` 以及严格限定在 8 大公交区域的 `bus_region` + 匹配 `regions_map` 的 `country_name`（避免 `0x015c46ec` 回落俄罗斯）；
    - `<gifts>`：`<available>` 子项必须携带 `quantity="1"` 与 `new="false"`（否则客户端判定可送礼物数为 `0`），`<received>` 输出当日 NPC 随机赠礼；
    - `<field>` `input_fill`（`0x148dbd6`、`0x14b9c9e`、`0x157bb02`）：通过 `type_id_resolver` 将 SQLite 可读 `material:count` 编码为 4.07 `atoi(key)` 要求的 **`{type_id}:{count},{type_id}:{count}`**；
    - `<field>` 活跃合同/航班（`0x148b1e4`、`0x148b5ec`、`0x14e960e`、`0x143e09e`、`0x14cabbc`）：将合同名解析为数字 `type_id`；`use_contract_attrs() == 1` 的工地/复杂工厂/客机/交通类仅输出 `contract_input`（`state='3'`）/ `contract_output`（`state='4'/'5'`）并保留材料 `input_fill`；而 `fill_contract_checker(type_name)` 命中的 16 个直属 `sqc_factory_base`（`use_contract_attrs() == 0`，如 `city_factory_base`/`factory_farm_city_factory_base`）同步输出 **`input_fill="{type_id}"`**（`state='3'`，清除 `output_fill` 防 `local_proc_tick` 报错）或 **`output_fill="{type_id}"`**（`state='4'/'5'`，清除 `input_fill` 防 `local_proc_pick contract_id incorrect (= 0)`），并在空闲 `state='2'` 时省略 `output_fill`；
    - `process_end`：将 `process_end_ms` 换算为**相对剩余毫秒** `process_end="<remaining_ms>"`（`<= 0` 时省略）。
  - `command_ack_to_xml(profile_id, server_time, *, city=None, include_field=False, include_barn=False, include_military_orders=False, template_xml=None, type_id_resolver=None, payments=None)`：
    - 正常提交返回轻量 `<country ... is_response_to_command="true"/>`（无 `<error>`、无 `<field>`）；
    - 按需附带 `<barn>`（`include_barn=True`）或 `<military_orders>`（`include_military_orders=True`）及最新房间资源属性；
    - 银行核验时附带 `<payments><payment transaction_id="..." status="ok|duplicate|failed"/></payments>`（4.07 映射为 `101..105`），不附带 `<field>`；
    - `include_field=True`（冷却违规纠偏 `needs_resync` 或新建对象/扩地/巴士变更同步 `field_sync_required`）时附带 `<field all="true">...</field>` 与最新 `<barn>` / `buses2`。
  - `social_friends_xml(...)` / `error_to_xml(...)`：单机 NPC 好友列表与结构化错误 XML。

---

### 2.4 `gateway.py` —— HTTP/1.1 兼容网关与静态资产服务

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/gateway.py`](../rebuild/local_service/src/megapolis_local_service/gateway.py)（769 行）
- **传输层规格**：
  - `GatewayHandler.protocol_version = "HTTP/1.1"`、`timeout = 30.0`，响应头固定 `Connection: keep-alive` + `Accept-Ranges: bytes`（支持 `206 Partial Content` / `416`）。
  - 按 MIME 条件 `gzip`：仅对 `>= 1024 B` 且非压缩格式（排除 `zip`/`png`/`jpeg`/`mp3`/`ogg`）启用有上限（64 项 FIFO）的内存缓存 gzip，避免无界内存增长。
  - 默认 `ThreadingHTTPServer(request_queue_size=64, daemon_threads=True)`。
- **路由矩阵**：

| 路径 | 方法 | 行为 |
|---|---|---|
| `/health` | GET | 返回服务健康 JSON（含 `legacy_gateway: true`） |
| `/v1/profiles`, `/v1/profiles/{id}/city`, `/v1/command` | GET/POST | 透传 JSON 管理 API（与 `server.py` 一致） |
| `/revision.xml`, `/revision.txt`, `/revisions.xml`, `/revisions2.xml` | GET | 返回带完整 11 国 `<localizations>` 的 `revision_info` XML |
| `/apps_ios.yml`, `/def_apps_ios.yml`, `/config/apps_ios.yml` | GET | 返回经 `localize_server_config()` 改写为本地端点的 YAML |
| `/get_user_id`, `/authorize_login`, `/find_user_id` | GET/POST | 创建/加载档案并返回 `login_to_xml` |
| `/get_user_stat`, `/get_info`, `/country` | GET/POST | 优先读取 `view_room_id` 再回退 `room_id`（`change_room=1` 是切房布尔标志而非目标房间 ID）；支持访问 30 位单机 NPC 城市或打开玩家会话（`open_legacy_session(profile_id, room_id=...)`），返回对应房间 `city_to_xml` |
| `/check_and_perform`, `/process`, `/verify_purchase`, `/mobile_payments` | POST | 解析 `cached[i][*]` **以及**同请求中可能附带的顶层 `command`（支持 4.07 银行 `check_android_balance` 与五角大楼 `cached[0]=military_cancel_order` + 顶层 `military_get_orders` 混合请求），提交 `apply_legacy_batch()` 并返回 `command_ack_to_xml(..., include_barn=..., include_military_orders=..., payments=...)` |
| `/sync_friends`, `/friends`, `/get_friends` | GET/POST | 返回 30 位单机 NPC 的 `social_friends_xml` |
| `/set_android_push_token`, `/track_*`, `/metrics`, `/log` | GET/POST | 返回空 `<response/>`（本地吸收不阻塞） |
| `/iCity/*` 及静态文件 | GET | 先经 `decode_request_path()` 正确还原拉丁误解码 UTF-8 / 百分号编码的西里尔路径；查找顺序：`static_root`（对 `city_items_2.bin` / `city_hierarchy.yml` / `city_options.yml` / `city_quests.yml` / `city_earth.dat` / `iCity/textures_2.plist` 自动优先提供 `*_407` / `textures_2_png.plist` 适配产物）→ `cdn_cache_dir`（已冷备全量 `217,359` 文件 / `13.90 GB`）→（若开启 `--cdn-upstream`）URL-quoted 远程写透拉取（严格仅对 `.zip` 执行 `SQA\x01→PKZIP` 转封装；`.nqm` 与 `.sqf` 保留原生字节）并原子落盘缓存 → `/iCity/*` 未命中直接返回 HTTP 404（禁止回落空 `<dict/>` 污染客户端缓存），其余旧配置接口由 `static_fixture` 兜底 |

- **关键 CLI 参数**：`--host`、`--port`、`--db`、`--static-root`、`--server-config`、`--config-endpoint`、`--revision`、`--legacy-catalog`、`--cdn-cache-dir`、`--cdn-upstream`（留空即为纯离线模式）、`--log`、`--static-audit-log`、`--static-dump-dir`。

---

### 2.5 `server.py`、运维脚本与工具链分层

| 类别 | 组件路径 | 状态 | 职责说明 |
|---|---|---|---|
| JSON API 服务 | `rebuild/local_service/src/megapolis_local_service/server.py` | 现役 | 面向未来独立 Windows/Web 前端与自动化调试的纯 JSON HTTP 服务 |
| 运维启动脚本 | `Play_Megapolis_407.bat` + `scripts/{start_game,stop_game,start_gateway,seed_device,switch_language}.ps1` | 现役主线 | 双击 PC 桌面化壳（RTX `-gpu host` 无头模拟器 + `scrcpy 5.0.1` D3D11VA 窗口 + 关窗自动存档回收）、启停、设备预置与切语言入口（见 [`scripts/README.md`](../scripts/README.md)） |
| 资产离线预缓存 | `rebuild/local_service/tools/precache_assets.py` | 现役主线 | 解析 `textures.plist`（217,394 条）、`city_items_2_407.bin`（`key 6`/`69` 传递链）与 `drawings.yml`（`:NNNN`、`complex_objects`、`custom_images`、`*_no_ff`），支持 `core-infra` / `all-nqm` / `earth-airport` / `earth-overlays` / `all-room0` / **`all-plist`**（已完成全部 `217,359` 文件 / `13.90 GB` 全量冷备）、`os.walk` 快速增量扫描、4 次重试、`--failed-log` 与 `--connect-ips`（直连 CloudFront 边缘并保持完整 TLS SNI & 证书校验），仅对 `.zip` 执行 `SQA\x01→PKZIP`（`.nqm`/`.sqf` 保持原生） |
| 环境/打包工具 | `rebuild/local_service/tools/{setup_android.ps1,repack_apk.py,offline_iap/}` | 现役 | AVD 初始化（`Megapolis_X86_API28` API 28 x86）与 4.07 APK 最小配置重打包（`--offline-iap` 在 `classes2.dex` 替换 `PaymentSystemGP_R3` 单机内购桥与 `ACountryView` 鼠标滚轮缩放桥，并支持 `--min-zoom` / `--min-zoom-ratio` 在 `assets/init.lua` 调整 `get_zoom_data` 缩小下限（默认 `0.14` / `0.85`），生成 `Megapolis_4.07_native_static_iap_signed.apk`，零 `libaCity.so` 改动） |
| 逆向分析与符号查询工具 | `rebuild/local_service/tools/{re_query.py,native_symbols_407.json,dump_native_binary.py,analyze_native_xrefs.py}` | 现役主线 | `re_query.py`（纯 stdlib + NDK LLVM）~2s 构建 `analysis/runtime/libaCity_407_index.db` 全量离线索引（90,196 函数、11,063 已 demangle RTTI 类、8,385 虚表 / 209,831 槽位、35,107 字符串、181,816 PIC 引用），与 git 追踪的 `native_symbols_407.json` 联动，支持 `str`/`class`/`sym`/`xref`/`func`/`disasm` 及 `annotate` 持久沉淀 |
| 模拟器 UI 自动化与验证工具 | `rebuild/local_service/tools/emu_ui.py` | 现役主线 | 纯 stdlib + Windows `gdiplus.dll` 加速的 ADB 视觉验收工具：支持 `--grid` 100px/200px 标尺图、`[350..1550]×[240..820]` 安全区硬校验防 HUD 吞触、`pan` 等距方向换算、`double-tap` 气泡穿透、前后帧像素差 `NO-OP` 告警与 1920×1080 常用 UI 预设坐标 |
| 原生重建底座 | `rebuild/native_layer/` | 储备/实验 | NDK 21.4 + CMake 3.22 原生 C++ 重建与二进制 patch 登记簿（4.07 主线零改 SO，无需启用历史诊断 patch） |
| 历史诊断脚本 | `rebuild/local_service/tools/{build_named_storage_probe.py,find_static_payloads.py}` | 历史归档 | 2026-10-06 无真实资源时期用于探测 `abba\x02` 语法与本地 payload 的一次性脚本，保留备查 |

---

## 3. 测试与验收基线

1. **自动化回归测试（`python -m unittest discover -s tests -v`）**：
   - [`tests/test_authority.py`](../rebuild/local_service/tests/test_authority.py)（5 项）：档案种子、建造/生产/收取与幂等、本地时钟防回拨、NPC 档案隔离、快照落盘。
   - [`tests/test_emu_ui.py`](../rebuild/local_service/tests/test_emu_ui.py)（5 项）：`emu_ui.py` 网格标尺、安全区护栏、等距平移向量与帧差分类。
   - [`tests/test_legacy_sync.py`](../rebuild/local_service/tests/test_legacy_sync.py) 覆盖 4.07 协议状态机、多房间与中后期 7 大运营系统、`abba_adapter` 适配与 Pass-2 幂等性、`GatewayHandler` 端到端 HTTP 路由，以及纯通用引擎不变式守卫（`% 8192 != 0`、`city_earth_407.dat` 解包与 `flora` 缓存、`scripts2/overlays.lua` 动态覆盖、Room 0/1 依赖图可达与类工厂/材料/动画 `.plist` 一致性）。
   - [`tests/test_object_refs.py`](../rebuild/local_service/tests/test_object_refs.py) 覆盖 4.07 地图对象引用、跨批重载、阶段校验、坐标复用与目标歧义。
2. **实机验收原则（详见 [`ENGINEERING-LESSONS.md`](ENGINEERING-LESSONS.md) §四）**：
   - 新机制、视觉/坐标改动或阶段性收口须在隔离 API 28 模拟器（scratch 副本 DB，严禁触碰真实存档）上以**纯离线模式（未传 `--cdn-upstream`）**运行 4.07 APK，核对 `curr_console.log`、零 `/iCity/` 404 及实机截图目检，并在结束后回收全部后台进程。
