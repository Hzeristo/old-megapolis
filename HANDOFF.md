# Megapolis old-client handoff

更新日期：2026-12-15（分支 `codex/native-patch`，已完成 Phase D Step 3 Room 1 采矿工业区全量还原 + **Room 0 中后期 7 大运营后端全量闭环（含五角大楼冷却计时与加速价目注入）** + **Room 0 全部 9 处 `#ПП` 改版大坑清除** + **Room 0 建造入口 9 不变式可达性与材料纯度门禁沉淀（全图遗漏经典建筑零遗漏收口 + 75 组 / 214 对象 2018 Wiki 经典建材表全量还原与单机 NPC 赠礼池净化）**，**56/56 单测与纯离线 L4 实机验收通过**）

## 目标

复原 Social Quantum《Megapolis》2016～2018 老版本（以 4.07.22480 为主线），坚持**零 `libaCity.so` 二进制改写**，通过本地静态资产适配器 + Python/SQLite 权威服务端实现原汁原味的纯离线单机可玩版本（并为后续 Windows 原生前端留出统一后端）。

> **历史路线归档（一句话）**：早期围绕俄区旧域名直连、APKPure 18.0.0 Play PairIP 侧信道及无资源时期的单字节/合成探针三路线（2026-10-05～06）均已淘汰归档；2026-12-14 再次复核全网 53 个 SQ 子域、Archive.org（确认仅 2012 v1.6 IPA 内置旧 YAML，v2.80+ 全为 CDN 下发）、Wayback 与 4PDA 后确认公网免登录范围内无 2016–2019 `city_items_2.bin`/`drawings.yml` 快照，现役 `live-rev83782-sidechannel` + 4.07 适配层仍为唯一完整底座（详见 [`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md)）。

---

## 当前已闭环里程碑（全部经 API 28 纯离线模拟器 + 实机截图验收）

### 1. 静态冷备与全量离线资产（`13.90 GB`，可整包迁移至 `E:` 盘）
- 原始冷备只读存于 `.gitignore` 下的 `rebuild/local_service/data/cdn_rev83782_snapshot/`（`52/52` 核心静态文件、`48/48` `revision.xml` MD5 校验通过）。
- [`tools/precache_assets.py`](rebuild/local_service/tools/precache_assets.py)（`--scopes all-plist`）已完成 `textures.plist` 全量可下载贴图与 3D 模型离线冷备：**`217,359` 文件 / `13.90 GB`**（含 `647/647` 原生 `SQA\x01` `.nqm` 模型、全房间地表瓦片与全部 8 个商店页签；仅 37 条上游永久 403 废弃项记于 `data/precache_all_failed.json`）。
- 全部 4.07 适配产物输出至 `data/rev83782-test-static-root/`（`city_items_2_407.bin`、`city_hierarchy_407.yml`、`city_options_407.yml`、`city_quests_407.yml`、`city_earth_407.dat`、`textures_2_png.plist`、`object_images.city@2x.zip`、`font_zh.zip`），由 `gateway.py` 与 `scripts/start_game.ps1`（MD5 自动增量校验）优先下发。

### 2. 权威单机后端、Phase A 单机化与 Phase B/C 核心玩法
- **严格无环分层架构**（见 [`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md)）：`models.py` ← `catalog.py` / `repository.py`（唯一 SQLite 连接、锁与可重入 `BEGIN`/`SAVEPOINT` 事务）← `clock.py`（墙钟防回拨与惰性结算）← `handlers/{city,buildsite,contract_flight,transport,endgame,expand_room,payment,social_gift,meta}_ops.py` & `v1_api.py` ← `domain.py` ← `gateway.py` / `server.py`。
- **Phase A 单机化**：绿钞/地契原版扩地（隐藏好友邀请卡）、全 5 个常驻房间（Room 0/1/2/4/5）独立持久化与全屏 HD 世界地图、零改 SO 免费银行直充（`classes2.dex` Java `PaymentSystemGP_R3` + `/process?command=check_android_balance`）、30 位国际服英文网名风格单机 NPC（[`content/npc_roster.json`](rebuild/local_service/content/npc_roster.json)）每日赠礼与无条件直接入库（`11114→{11115: 1}` + `barn_gift` / `all_gifts_to_barn`）。
- **Phase B & C 施工与大交通闭环**：多阶段工地、`<barn>` 材料挂载与自动升阶、`apply_gift` 礼盒直挂、经典生产建筑（`input_fill`/`output_fill`）与复杂工厂/客机（`contract_input`/`contract_output`）合同分流、国际大机场买飞机/升阶/航班派遣/混凝土停机坪、公交车站 8 大区域/购车/派发/汽车厂/大巴设计院、单轨列车与地铁站台 `extended_variants` 合同。
- **桌面壳与研发工具链**：[`Play_Megapolis_407.bat`](Play_Megapolis_407.bat) + [`scripts/start_game.ps1`](scripts/start_game.ps1)（RTX 5060 `-gpu host` + `scrcpy 5.0.1` + Java 鼠标滚轮缩放桥 + `init.lua` 最小缩放 `0.14` + 零改 SO 全简体中文）；常驻工具 [`tools/re_query.py`](rebuild/local_service/tools/re_query.py)（4.07 `libaCity.so` 离线索引 + `native_symbols_407.json`）与 [`tools/emu_ui.py`](rebuild/local_service/tools/emu_ui.py)（ADB 网格标尺、安全区防吞触、自动 `NO-OP` 帧差检测）。

### 3. 2018 时代纯度与经典基础设施修复（2026-12-13～14，提交 `af1844c`..`1342abd`）
- **商店与任务线纯净化**：隐藏 2,460 个后 4.07 引擎类商店绿布占位，恢复 17 个经典 Lv.1–Lv.9 建筑；`city_quests_407.yml` 在保留全部 YAML 锚点下屏蔽 707 个 2024 改版/`goal_rewards` 崩溃/教程/促销任务，复活 14 条 Lv.1–Lv.8 经典主线与 12 步经典老机场链；完整持久化 `<quests>`、原生 35 级经验表与任务直达跳转按钮（`quests_goals_updates` + `use_new_quest_hints` + `quest_goals_hints_templates`）。
- **消除「下一版本可用」、清除全图 2024/2026 `#ПП` 大坑并恢复 2018 可点击入口与多阶段链**：全量排查 Room 0 全部 `*_back`（`moutain_decor_base`）与 `auto_creatable_building_place` 后，将全部 **9 处 `#ПП` 改版基建**（`#ПП Энергия города` 7 处水电地标：水力发电厂、供水系统、水处理站、东海岸抽水站、太阳能电站、潮汐电站、海水淡化厂 + `#ПП Lost Bay` 海上堡垒与迷失海湾）由被迫线性锁死的 `auto_creatable_building_place` 还原为原生 2018 可点击 `building_place`（`level=1`、清空线性前置、恢复金币 + 绿钞 `_real` 双购卡与 `shop_available/visible`、克隆 4 处经典 `complex_objects` 含大坝瀑布动画与海岛/海岸底层）；彻底禁用全部 7 处 2024/2026 施工大坑 `*_back`（`room=99, lv=99999`，合计 70 处禁用；保留原版 2018 样式的立交桥与 40 处环城 `*_back` 隐藏重连）、在 `textures_2_png.plist` 幂等修正 `water_system_place_v1` 遗留锚点（`(-89,181)→(-189,181)` 使 `(36,47)` 零重叠且购买瞬间自动消失）、重连 5 条被 rev-83782 砍断的 2018 多阶段 `produce` 链（`hps`/`water_system`/`wwtp`/`tidal_power_station`/`desalination_plant`）并补齐 3 条高速/环城成就 `qtags`；禁用 `craft_materials_shed` / `train_platform` / `truck_station` / 20 段后 2020 环城路段 / `airport_new_place`。
- **网络基建（GSM）、铁路/单轨经济与环城高速全链**：
  - 修复 Uber Telecom / GSM 信号塔与唯一收藏配置键偏移（`11356..11652`），修复世界地图快捷跳转栏（强制国际版全量按钮列表）；
  - 修复铁路/单轨 `key 11112→11122` 与 `craft_line_material_base → materials` 继承，并把 67 段铁路 + 29 段单轨施工材料还原为 2018 经典 `rails`（铁轨）/ `sleeper`（枕木）与 `carrying_rail` / `monorail_support`；
  - 将 `road_junction`、`transport_overpass` 与全部 42 座环城高速枢纽/桥梁/隧道重连回 2018 经典链，并重建 `rk=10200` 全局 `"beltway"` 交通配置、枢纽 `11179/11180→11189/11190` 键偏移与 `profit_coef`，环城地图弹窗 10 区域/10 枢纽/10 路线全实机验收通过。

---

### 4. Phase D —— Room 0 全量经典地标与终局综合体 + Room 1 采矿工业区收口（2026-12-14～15 均已闭环）

已从“手搓坐标字典/覆盖 YAML”重构为**声明式外部配置 + 自动几何派生 + 离线 PNG 锚点合图校验**架构，并完成 Room 0 Scope B 全部经典地标、**军事基地 + 科研基地 + 航天港**三大终局综合体全链路与地表覆盖层恢复，以及 **Step 3 Room 1 采矿工业区**全量还原（**47/47 单元测试通过 + 纯离线模拟器 L1–L4 验收通过**）：

1. **数据驱动引擎与离线 0 像素校验器**：
   - 新增 [`rebuild/local_service/tools/preview_layout.py`](rebuild/local_service/tools/preview_layout.py)：完整解析 `textures_2.plist`（`207,064` 条 `abba\x03` 锚点 `key 19` / 尺寸 `key 20`），按 4.07 `@2x` 等距步长（`+x=(+50,+25)`、`+y=(+50,-25)`）离线合成 PNG，实证与实机渲染 **0.0 px 误差**；
   - 全部非派生 Room-0 经典声明外置至 [`content/classic_407_room0_overlay.json`](rebuild/local_service/src/megapolis_local_service/content/classic_407_room0_overlay.json)，[`abba_adapter.py`](rebuild/local_service/src/megapolis_local_service/abba_adapter.py) 删除 222 行冗余硬编码并在 Pass 0 自动从 `targets[0]` 派生全部 48 个合成 `*_place` 的 `x/y/width/height/offset_x/offset_y/image`（实测 48/48 零误差）；
   - 离线求解并实机验证北部老机场唯一 0 像素精确解：`airport_back (38, 71)` + `airport_terminal_stage1 (41, 72)`（含 `road_links` `road_west: y=-4` 及 `repository.py` `(37,78)/(37,72)->(41,72)` 幂等迁移）+ `airport_road (39, 68)`（6 个路缘缺口与城市动脉 T 字口 0 像素贴合）；
   - 西部家具厂三栋工坊恢复完整松树林与道路拼接：`first/second_furniture_workshop_place` 使用 `*_place_v1` + `*_buildsite_bg`（规避 `*_place_bg`/`*_stage1_bg` +7 格旧锚点 bug，并以 `local_layer: -1` 确保木屋严格位于背景前方）+ `painting_workshop_place`（`place_v1` + `place_bg` + `painting_workshop_road` 0 像素衔接公路），同时修复 `stage1` 升级后的 `_bg`/`_road` 偏移且避免误激活落入河道的废弃 `sawmill_forest_place (32, 40)`。
2. **Room 0 Scope B 批量收口与 `skins:` 通用解包**：
   - 通用 `skins: default: subitems:` 解包器自动解包全量 7 处 `skins:` 块（含 `postal_center`、`distribution_postal_point`、`city_market`，并还原为 2018 经典贴图，Pass-2 严格 0 变更）；
   - 批量恢复经 4.07 238 工厂 + 本地贴图 + 零重叠校验通过的全部 **24 处新增 Scope B 经典点位**（15 条军工产线 `conveyor_*_place`、8 个水站/太阳能额外模块 `additional_*_module_place1..4`、7 号铁路隧道 `railroad_tunnel7_place (22, 78)`，累计 48 处合成点位 + 2 处合成老机场地坪/道路）；
   - 激活 5 个 `city_items_2.bin` 现存但漏出 `auto_build_place` 的 Room-0 装饰（`missile_base_road` 与 4 处立交桥构件），并禁用剩余 8 个指向 4.07 不支持超类的后期 Room-0 点位（`business_incubator_place`、`vikings_camp_place`、`tikal_temple_place` 等，合计 33 处 `room=99, lvl=99999`）。
3. **Phase D Step 1+2（Room-0 全树/动物/地标 + 三大终局综合体 434 处经典 2018 重连）**：
   - **Step 1（Room-0 全树/动物/地标 + 全图植被终检）**：全量核对 Room 0 树、野生动物、动画贴图及全 7 房间 `city_earth_407.dat :: flora` 植被层，激活 `atoll_seagull`、`atoll_two_seagulls`、`eagle_owl7..9`、`rabbit5..7`、`film_set_stage1..3_anim`、`north_congress_place (23, 95)` 与 5 棵绿洲棕榈 `oasis_palm_1_2/1_5/3_2/4_3/5_3`（经 `unsurrogate_objects` 解除 `hierarchy.surrogate` 遮蔽并通过 `complex_objects` 借用 `palm_01`/`palm_1x1_v1`/`palm_2x1_v1` 实机 0 像素渲染验收）；撤回与 `earth_0` 烘焙沙滩重影的 `atoll_palm_2_5`、保持穿河的废弃 `sawmill_forest_place (32, 40)` 关闭，并修复 Room 3 `winter` `flora` 的 `forest_tree_01 -> forest_tree_1` 拼写错使全图 139 条 `flora` 贴图 100% 命中；克隆补全 `railroad_tunnel7_place` / `conveyor_observation_satellites_place` 与三大综合体共 **56 处** `complex_objects` 多层背景（自动剥离 `&anchor` 防重复锚点）。
   - **Step 2（军事基地 196 + 科研基地 107 + 航天港 131 = 434 处数据驱动 2018 复原）**：
     - Pass-0 自动扫描并重连全部 **434** 处被 rev-83782 `token_*` / `*_craft` 劫持的 Room-0 点位至 2018 经典单目标链（修复 `conveyor_fighters/tactical_bombers_place`、`cargo_rocket_airframe_factory_place` 偏移，补回 `conveyor_strategic_bombers_place (274, -2)` 形成 49 处合成点位），禁用 7 处纯 2020 工艺重做壳（总计 40 处禁用）并折叠 7 条上游前置，全局重连 **1,003** 处 `key 75`/`626` 前置（多阶段工厂指向 `stage1` 经 `key 72` 同族标签自动兼容 `stage1..N`）；
     - 重映射 2 个后 4.07 科研基地超类（`research_prototype_buildsite_base → spaceport_prototype_buildsite_base` 169 项 + `bm_launching_pad_stage1` 1 项），恢复 102 处航天港经典原型被剥离的蓝图材料（`drawing_mining_draft/simple/standard`）与 `produce`；
     - 实机排查并根治 `spaceport_config`（`11400→11421`）与 `research_base_config`（`11653→11671`）共 **11,816** 处 `+21` 全局配置键偏移、合同与原型站对象键 `+21` 偏移（`11392..11451`）、102 处 `locked_*/unlocked_*` 原型展台 `key 11457` 经典飞船名与 51 处 `locked_*` `key 626` 工地依赖 / `key 753` 隐藏链 + 51 处 `unlocked_*` `key 10436=1` 门槛、`city_buildsite_base` 补挂 `spaceport_prototype_buildsite_base` 及 `drawing.passive` 解除 `#research_base` 168 行注释；
     - **全 8 处基地地表覆盖层触发契约修复（`scripts2/overlays.lua` `key 72`/`key 113`）**：外置 `earth_overlay_contract_patches` 修补 33 个控制对象——为 `space_research_center_buildsite` 补回 `spaceport_mission_control_center_buildsite` 标签、为 `research_base_center_place` 补回 `research_center_place` 并移除 rev-83782 倒挂工艺前置、为 6 座军事基地 `*_place` 与经典 `buildsite..stageN` 恢复原版 `key 72`/`key 113` 进度与建前可见性，并在 `tests/test_legacy_sync.py` 落地 `test_earth_overlay_contracts_and_four_layer_rendering_gate`；
     - 纯离线实机验收通过：五角大楼「军事行动」、北国会「T型隧道」、导弹基地购买与 `Construction(1/5)` 经典材料、陆军基地与装甲车流水线、航天港发射井/轨道/混凝土停机坪 + 飞船 3 任务勋章（`80%/55%/15%`）、科研基地中心与跨岛光桥 0 像素接驳/混凝土停机坪 + `AP-16 大气探测器` 原型弹窗（3 真实任务 + `AP-16 研究装备` + `蓝图草稿 5000 金币`）、空军沙漠机场跑道/铁丝网/黑鸟流水线，`curr_console.log` 全部 `Overlay` 命中且 `0` 关键报错、`1,555/1,555` `/iCity/` 零 404。
   - **Step 3（Room 1 采矿工业区 / 工业园区 2018 经典全量还原，2026-12-15 已闭环验收）**：
     - 数据驱动自动重连全部 **40** 座被 rev-83782 `token_industrial*` / `*_project_buildsite` 劫持的 Room-1 经典地标至 2018 经典链并统一 Lv.28 解锁，修复 3 条官方删断链（`mining_quarry`、`graphite_plant`、`industrial_complex_port`），更新全部 40 处 `*_back` 隐藏列表（`key 753`）；禁用 23 处后期 `mining_road*_place`（`room=99, lv=99999`）并传递坍缩前置依赖；
     - `city_options_407.yml` 将 Room 1 铁路从假轨道 `*free_railroad_template16..23`（`mining_transport`）恢复为 2018 可建造经典 `*mining_railroad_template16..23`（`train_transport`，钢轨 + 枕木）；`city_hierarchy_407.yml` 重连 12 条 `room_zone_unlocks`、恢复 `industrial_complex_port_dock1..3` 与 `industrial_complex_port` / `resource_warehouse_base` 继承段、移除无效 `free_pipe152`；
     - **阶段对齐 `drawings.yml` 克隆（零硬编码偏移表）**：从各 `_project_*` 块自身 YAML 别名或首张 `stage_textures` 推断真实经典阶段（解决 `mining_logistics_center` / 4 座桥梁 / 2 座隧道 +1 错位与 `object_places:` 缺失、8 处车站/工厂 -1 错位、`water_well1/2` -2 错位），克隆 208 处 `complex_objects` 并同步镜像至 `custom_build_icons`、`custom_buy_build_icons`、`layer_adjustment`、`popup_offset_correction` 共 164 条伴随配置（Pass-2 严格 0 差异）；
     - 47/47 单测与纯离线实机验收通过：`mining_logistics_center_buildsite (114, -10)` 物流办公室真实渲染 `_buildsite_1_v1`/`_2_v1`/道口灯杆与 `object_places:` 施工图标，点击弹出完整 3 按钮区域车站气泡（`火车` / `Build` / `信息`），点击 `Build` 打开经典 2018 建造弹窗（`路线 (0/6)` | `Construction(1/4)` | `信息 (0/0)`，阶段缩略图正确，材料全为经典简图/瓷砖/钢板，零 `token_industrial*` / `*_craft`），铁路建造弹窗、零 4xx/5xx、零 Lua 报错与零缺图全部通过。
4. **Room 0 中后期 7 大运营后端全量闭环（2026-12-15，53/53 单测 + 纯离线 L4 实机验收通过）**：
   - **ABBA2 目录与全局配置升级（`abba_adapter.py` + `catalog.py`）**：解析 1-based `root[620]` 共享 `drop_actions`（`item[621] -> arr[idx - 1]`）并导出 `spaceport_config`（81 任务 / 27 飞船）、`research_base_config`（72 任务 / 24 船）、`room_resources`（205 项）、`action_costs` 与五角大楼 `military_orders_config`（在 `city_items_2_407.bin` 的 `10200→10201→10203` 幂等注入 rev-83782 删除的 `key 11239`：`11240: bin64(1800)` 秒冷却时长 + `11260: i32(2)` 绿钞加速费，对齐 `0x0158bdc8`），重生成 `city_items_407_catalog.json`（49,109 项 + `configs`）；
   - **SQLite / 时钟 / XML / 网关扩展**：`repository.py` 新增 `profile_resources`、`military_orders` 表与 `profiles.shed_capacity` 迁移；`clock.py` 落地军工流水线串行级联队列结算、抽油站到期入账 `petroleum_res` 以及环城/GSM 电信/区域火车站/油井被动墙钟累积；`legacy_xml.py` 输出 `<country>` 直属房间资源属性、`owner_military_points`/`military_points`/`shed_capacity` 与 `<military_orders>` JSON 节点；`gateway.py` 修复 `/process` 同时携带 `cached[0]` 与顶层 `command` 时双路径顺序执行；
   - **7 大系统权威后端（新增 [`handlers/endgame_ops.py`](rebuild/local_service/src/megapolis_local_service/handlers/endgame_ops.py) + 扩展 `transport_ops.py` / `contract_flight_ops.py`）**：① 区域与国际火车站/货运港（`regional_route`、`hire_bot`、`trains_passengers`）；② 环城高速与 GSM/Uber Telecom 被动收款及 `multi_pick_object`；③ 航天港与科研基地三段式制造（零件厂 → 装配厂扣 `<barn>` → 发射台扣 `launch_rocket`、概率解锁任务与原型）；④ 军工流水线多槽队列（`queue="{type_id}:{state},..."`，`1=new, 2=work, 3=ready`，支持 `put`/`pick`/`pick_and_sell`/`cancel`/`force_contract`）与五角大楼 9 槽军事行动板（`military_get_orders`/`complete_order`/`cancel_order`/`skip_cooldown`，活跃槽省略 `"t"`、冷却槽预生成 `models` 与 `t > 0` 精确对齐 `0x013338b0` 与 `military_skip_cooldown_cmd.lua`）；⑤ 石油钻井（`drill_oil_res`）与抽油站（`pump_data`/`throughput`/`force_pump` → `petroleum_res`）；⑥ 城市治理与杂项（`change_tax`、`upgrade_shed`、`upgrade_capacity`、`complete_collection`、转换器 `affect_items`、`lock_resource`/`unlock_resource`/`force_resource_tick`）；
   - **L4 纯离线实机验收通过**：隔离 scratch DB（真实存档 `megapolis-live-verify.db` SHA-256 零触碰）实测 `/get_user_stat` 零报错加载全部房间资源、流水线队列与 9 槽 `<military_orders>`；铁路网/环城地图/军事基地→五角大楼总部（`100` 军功）→ 9 槽「军事行动」中文面板全部正常渲染；实机触发 `military_cancel_order` + `military_get_orders` 混合 `/process` 与 `military_skip_cooldown`（扣 2 绿钞 `2344→2342` 即刻恢复活跃行动并刷出新装备图标），全程 `0` 次 `HTTP >= 400`、`0` Lua 报错。
5. **Room 0 建造入口依赖图可达性门禁（8 大不变式）与全量遗漏经典建筑零遗漏收口（2026-12-15，55/55 单测 + L4 纯离线实机验收通过）**：
   - **自动化 8 不变式门禁沉淀（[`tests/test_legacy_sync.py`](rebuild/local_service/tests/test_legacy_sync.py) :: `test_room0_build_entrypoints_reachability_invariant`）**：以数学不动点迭代方式从 Room 0 初始存档 + 商店出发自动审计全图所有激活点位与固定坐标建筑，强制守卫：① `auto_build_place ∩ hierarchy.surrogate == ∅`；② `building_place ∩ drawing.passive == ∅`；③ 全部活跃点位目标存在、非禁用、命中 4.07 238 工厂、`key 82/10069=True`、坐标对齐且 `produce` 链完整；④ `moutain_decor_base` `key 753` 隐藏链非废弃；⑤ 全图 CNF 前置依赖图不动点可达率 = **100%**；⑥ 零未覆盖经典固定坐标根建筑；⑦ 转换点位禁止泄漏成品 `qtags`（杜绝 1 级误触发终局成就暴升至 13 级）；⑧ 全部可达工地阶段零残留失效活动任务锁 `key 121`（`sqc_buildsite_base::is_locked_by_quest` `0x014b8f80`）；
   - **全量遗漏 Room 0 经典建筑一个不漏恢复**：
     - 批量将 **77** 处被静态活动锁 `*_unlock` 冻死的 `auto_creatable_building_place`（保留动态航天/科研/矿区解锁）与 **7** 处被阉割成被动 `moutain_decor_base` 的经典地标（`chrystal_shopping_mall`、`enchanted_mills`、`ghost_ship`、`halloween_old_castle`、`halloween_old_mine`、`loona_park`、`rain_tower_gard`）共 **84** 处自动转为可点击 `building_place`（清除点位与 37 处目标双重静态 `*_unlock`、清洗 `qtags`、补足金币定价并自动从 `drawing.passive` 移除 9 处；`palace_atlanta_place` 依附 `archons_villa_*` 防 28×24 碰撞、`vip_jet_place` 绑定 `vip_jet_parking_place`）；
     - 补全 **5** 处遗失入口的 2013–2016 经典孤儿地标（`shuttlecraft_place`、`chrismas_liner_place` 含 3D `.nqm` 可点击配置、`weather_control_center_place`、`azure_falls_place` 避开 1×1 哑图 `azure_falls_1_v1`、`ship_event_place` 含清除 `ship_event_stage1..5` `key 121` 失效任务锁以完整开启 5 阶邮轮救援）；
     - 释放 `heliport_place (117, 20)` 与 `heliport_city_factory_base` 出 `hierarchy.surrogate` 并恢复完整 4 阶直升机场（`heliport_buildsite→stage1..4`）；商店 `city_factories` 恢复 `institute_of_history_buildsite`（Lv.15 / 30,000 金币），打通整条欧洲 6 座城堡连环地标链（`swallow_nest` → `castle_neuschwanstein`）；清除 3 组 `unlock_pop_*` 巨构前置（`congress_hall_diamond`、`drifting_islands`、`it_park_diamond`）；移除 `protect_dam_place` 的 `not_selectable: true` 恢复防洪坝点击；
   - **L4 纯离线实机验收通过**：纯净 1 级冷启动精确停在 **`Lv.1 / EXP 6 / 41 300 金币 / 0 误触成就`**；实机点击购买并冷重启验证 `ship_event_place`（50,000 金币 → `ship_event_stage1` 冒烟救生筏动画 → 清除 `key 121` 后实机打开 `Construction(1/5)` 4 建材弹窗：救生圈/救援艇/火焰枪/医药箱）、`heliport_place`（302,400 金币 → `heliport_buildsite` 合同 + `Construction(1/5)` 蓝图/钢筋/混凝土）、转化活动地标 `laboratory_complex_place`（主实验楼）以及商店 `生产 → 历史研究所`（`30 000` 金币，页数 `26→27`）；全程 `HTTP >= 400: 0`、`Lua errors: 0`、`Read/archive/earth errors: 0`、`Image errors: 0`，真实存档 SHA-256 零触碰。

## 工程验证工作流（分级触发 + 不变式优先）

详见 [`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md) §四（**四层渲染与数据契约验证体系**）：
- **L1–L3 确定性层（每次必跑，`<10s`）**：① `city_earth_407.dat` 解包、`% 8192 != 0` 与全房间 `flora` 贴图缓存不变式；② `scripts2/overlays.lua` ↔ `key 72`/`key 113`/`0x0175cbe2` 触发契约单测硬拦截；③ `auto_build_place` 与 `hierarchy.surrogate` 互斥、`complex_objects` 保子层/`skins:` 解包、`preview_layout.py` 叠加 `earth_*` 0 像素离线防穿河/防重影核验与本地贴图可达。
- **L4 纯离线实机层（新机制与里程碑触发）**：在隔离 API 28 模拟器（scratch DB，真实存档 SHA-256 零触碰）核查 `curr_console.log`（`Overlay` 命中、零关键报错、`/iCity/` 0 404）+ 逐张截图地面/建筑双重目检 + 回收全部后台进程；影响面外的层允许显式标 `N/A`（验不变式、不写死快照、避免僵化仪式）。

## 后续远期方向

- （可选）整包迁移至 `E:` 盘纯离线运行；
- （可选）按需复活主菜单国旗切语入口（`0xdfc528`）；
- （远期）复用现有 SQLite 权威后端 + 全量 PNG/`textures_2_png.plist`/`city_items_407_catalog.json` 评估纯 Windows 原生等距渲染前端。

---

## 文档地图（单一真值源索引）

- 启动与运维脚本：[`scripts/README.md`](scripts/README.md)
- 工程组件规格书：[`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md)
- 工程实战经验与避坑手册：[`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md)
- 实机接入状态与验收证据：[`notes/APK-INTEGRATION-STATUS.md`](notes/APK-INTEGRATION-STATUS.md)
- 全网冷备审计与 `SQA\x01` 逆向：[`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md)
- Named-storage 二进制参考：[`notes/NAMED-STORAGE-RECOVERY.md`](notes/NAMED-STORAGE-RECOVERY.md)
- 玩法系统修复与单机化计划：[`notes/GAMEPLAY-RESTORATION-PLAN.md`](notes/GAMEPLAY-RESTORATION-PLAN.md)
- 单机替代层长期产品规格：[`notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md`](notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md)
