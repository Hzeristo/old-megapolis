# Megapolis 4.07 玩法系统修复与单机化计划

更新日期：2026-12-15  
当前状态：**Phase A（单机化）、Phase B（施工/仓库）、Phase C（全量离线贴图 + 公交/单轨/地铁/大机场）、Phase D（2018 核心基建 + Room 0 全部 9 处 `#ПП` 施工大坑清零 + Room 0 全量经典地标/树林 + Room 0 建造入口 8 不变式可达性门禁与 100% 经典建筑零遗漏收口 + 军事/科研/航天港三大终局综合体与全 8 处基地地表覆盖层 + Step 3 Room 1 采矿工业区全量复原）及 Room 0 中后期 7 大运营后端均已纯离线实机闭环验收（55/55 单测通过，含四层验证体系）**  
依赖基线：[`APK-INTEGRATION-STATUS.md`](APK-INTEGRATION-STATUS.md)（纯离线全量闭环基线）

---

## 1. 四大核心系统现状盘点（经 `libaCity.so` + 静态表 + 后端实证）

| 系统 | 4.07 客户端引擎 (`libaCity.so`) | rev-83782 适配静态表 (`city_items_2_407.bin` / `city_hierarchy_407.yml`) | 本地后端 (`domain.py` / `legacy_xml.py`) |
|---|---|---|---|
| **公交车站** | **完整原生支持**（`bus_station_terrain_base`、`bus_design_department_city_factory_base`、`bus_transport_base`、`city_bus_station_buy_bus_page.yaml`） | **已适配完成**：`abba_adapter.py` 重映射 `rk=10200` 全局交通配置（`10505..10508→10523..10526` 等 `5,948` 处）及巴士/研究合同键（`10509..11079`），完整恢复 8 大区域距离表、购车 3 页、10 种巴士与研究计时 | **已纯离线实机闭环（Phase C）**：`handlers/transport_ops.py` + `transport_vehicles`/`transport_sequences` + `<country buses2>`（秒制）+ `<friend>` 4 项交通站布尔属性，走通 `bus_route`/`send_bus`/`pick_bus`、15 绿钞买长途汽车进 `<barn>` 并 `create_bus` 入库、汽车厂生产与设计院研究、跨冷重启持久化 |
| **老机场 / 新机场** | **完整原生支持**：北部经典模块化老机场（`airport_terminal_stage1` + 跑道/A·B 航站楼/维修库/10 机位 `airport_plane_city_factory_base`）与南部国际大机场（`big_airport` / `sqc_airport_transport_factory_base`）均受 4.07 原生支持；后 2020 货运叉车重做版 `airport_new_place` 不兼容 4.07 | **已适配并实机 0 像素验收完成**：禁用 `airport_new_place`，经 `tools/preview_layout.py` 离线求解并实机验证北部老机场 `airport_back (38, 71)` + `airport_terminal_stage1 (41, 72)` + `airport_road (39, 68)`（6 路缘缺口与城市动脉 0 像素贴合）；国际大机场 + `airport_new_plane`/`craft_helicopter` Lua 补丁已完成 | **已纯离线实机闭环**：买客机、分批仓库挂载材料多阶段升阶、航班派遣（`put`）、冷重启倒计时续算、到期落地结算（`state='4'` + `contract_output`）与 `pick` 收款全通过 |
| **地块与多区解锁** | **完整原生支持** `expand_base` 及 5 个常驻房间（Room 0 主城 / Room 1 采矿工业 28 级 / Room 2 旅游岛 33 级 / Room 4 拉斯梅加斯 38 级 / Room 5 雪城 25 级） | **已适配完成**：585 个 `expand_base` 边界嵌套键已修对、隐藏 10 块好友邀请 `*_invites`、保留原版地契 `*_acts` 与绿钞 `*_real` 档位；`city_hierarchy_407.yml` 将 Room 2 设为纯离线 33 级解锁；`object_images.city@2x.zip` 修补 `city_map_dlg.lua` 6 处 `is_enable_map_warp_tool` 恢复全屏 HD 世界地图；全量 `all-plist` 离线资产已预冷备 | **已纯离线实机闭环（Phase A）**：`room_states` + `objects.room_id` + `POST /get_user_stat?change_room=1&view_room_id=<id>`，绿钞/地契扩地与全 5 房间切换、独立建路及跨冷重启留存全通过 |
| **单轨列车** | **完整原生支持**（`monorail_object_base`、`monorail_buildsite`、`monorail_object_free_base`、`is_megas_monorail_map_btn_available`） | **完整保留且全量冷备**：主城（Room 0，10 级）4 个核心站 + 跨河/环线轨道 + 维护合同 + 3D `monorail_train_1_train/cart.nqm` 列车动画；拉斯梅加斯（Room 4，40 级）`gambling_monorail*` 全套均在 | **已纯离线实机闭环（Phase C）**：Room 0 北站/牵引变电站/河岸站高清显示、3D 单轨列车运行、到期 `monorail_maintenance` 收款（`+79,400`）与 `planning_passengers_volume` 派遣（2h 倒计时）持久化、Room 4 拉斯梅加斯实机切入验证通过 |

---

## 2. 分阶段改造计划（待排期）

### Phase A：扩地与多房间持久化 + 单机化闭环（P0 — 已完成并纯离线实机验收）
1. **SQLite Schema 与多房间持久化 [已完成并实机验收]**：
   - 新增 `room_states(profile_id, room_id, zero_x, zero_y, size_x, size_y, bounds_json, unlocked, seeded)` 与 `objects.room_id`、`profiles.active_room_id` 原地自动迁移；
   - `gateway.py` 实现 `POST /get_user_stat` 优先读取 `view_room_id`（正确识别 `change_room=1` 布尔标志），`abba_adapter.py` 修补 `city_map_dlg.lua` 6 处未保护的 `is_enable_map_warp_tool()` 恢复全屏 HD 世界地图；实机纯离线走通全 5 房间（`0/1/2/4/5`）切换、独立种子化、Room 1 建路 `(115, 8)` 跨冷重启留存。
2. **扩地协议与原版档位保留 [已完成并实机验收]**：
   - 移除 `<country>` 人工合成 `room_information` 属性（避免覆盖 4.07 `sqc_field_bounds` 导致扩地商店空白与 `act_of_expanding` 报 `1041`）；隐藏 `*_invites` 好友邀请卡片、保留全部原版绿钞（`*_real`）与地契（`*_acts`）档位，实机验证 `city_expand11_real`（`11×11`）与 `city_expand13_acts`（`13×13`）及跨冷重启留存。
3. **单机免费银行直充与 30 单机 NPC 每日随机赠礼 [已完成并实机验收]**：
   - 仅靠 `repack_apk.py --offline-iap` 替换 `classes2.dex` Java `PaymentSystemGP_R3`（零 `libaCity.so` 修改），保留原版钱币/城市币档位并显示 `$0.00`，点击经 `POST /process?command=check_android_balance` 返回 `status=101` 即时到账并落库 `payments_log`；
   - 预置 30 位单机 NPC 邻居（`900001..900030`），每日随机派发 20 份建材与地契（支持心愿单加权、收礼/出售与跨日刷新）。

### Phase B：基建多阶段施工与材料仓库闭环（P0 — 已完成并纯离线实机验收）
1. **仓库 (`barn`) 与材料流转 [已完成并实机验收]**：
   - 打通 `inventory` ↔ `<barn>`（`<{type_name} id quantity updated_at/>`）、`apply` / `apply_item_from_barn` / `apply_item` / `buy_all_materials` / `complete_build` / `replace` / `create_to_barn` / `sell_barn`、数字 `type_id` `input_fill` 序列化与凑齐末件材料自动升阶；
   - 已在纯离线 4.07 实机通过桥梁升阶、客机 6/6 升阶及 `2/16` 半成品进度跨冷重启留存验证。
2. **单机材料获取闭环 [已随 Phase A 落地并实机验收]**：
   - 由 30 位单机 NPC 每日随机赠送 20 份建材/地契（可设心愿单提高命中率），缺口材料可直接在游戏内用免费银行充值的城市币按原版入口补买。

### Phase C：交通专项闭环与全量离线资产（P1 — 全部完成并纯离线实机验收）
1. **修复主城新机场与直升机 Lua 脚本报错 [已完成并实机验收]**：
   - 已由 `abba_adapter.py` `--patch-object-images-zip` 幂等修补 `scripts2/airport_new_plane.lua`（`get_table_size`）与 `scripts2/craft_helicopter.lua`（`get_skins_manager()` 空值保护），实机零报错。
2. **交通运营指令 [全部已完成并纯离线实机验收]**：
   - **机场买飞机/多阶段升阶/航班派遣与落地收款 [已完成并实机验收]**（`create` + `<field all="true">` 真 ID 同步、`put` / `put_contract`、`state='3'→'4'` 结算 + `contract_input`/`contract_output` 数字 `type_id`、`pick` 精确结算、`clean` 过期重置）；
   - **公交车站 + 汽车厂 + 大巴设计院 [已完成并实机验收]**：完成 `abba_adapter.py` `rk=10200` 全局交通配置与巴士/研发合同键重映射、新增 `handlers/transport_ops.py` 与 SQLite `transport_vehicles`/`transport_sequences` 表、对齐 `<country buses2>` 秒制与 `<friend>` 4 项直属交通站布尔属性及 8 大区域距离表，实机走通墙钟结算收款（`pick_bus`）、选线派发（`bus_route`/`send_bus`）跨冷重启留存、15 城市币购入长途汽车（`create(bus_transport2_contract)` 入 `<barn>` + `create_bus(bus_item_id=26302)` 入库至 5 号车位）、汽车厂生产弹窗与大巴设计院研究计时；
   - **单轨列车与地铁站台 [已完成并实机验收]**：支持地铁 `key 10012` `extended_variants` 合同解析，实机走通 Room 0 单轨 3D 列车运行 + 北站/牵引变电站合同收款（`+79,400`）/派遣（2h 倒计时）+ Room 4 拉斯梅加斯切换，以及 `subway_train_a_stage1` 地铁合同收款（`+4,750`）与派遣（`-1,450`）持久化。
3. **补齐全量纯离线贴图与商店资源 [已完成并零 404 实机验收]**：
   - 通过 [`tools/precache_assets.py`](../rebuild/local_service/tools/precache_assets.py) `--scopes all-plist` 完成 `textures.plist` 全部可下载资源 + `ui/splash_screen_images.city@2x.zip` 离线冷备（**`217,359` 文件 / `13.90 GB`**，含全部 `647/647` `.nqm` 模型、全房间地表瓦片及全商店 8 大页签贴图；仅 37 条上游永久 `HTTP 403` 废弃项记录于 `data/precache_all_failed.json`）；纯离线实机清缓存巡检 Room 0/4 地图与全部 8 个商店页签，零 `/iCity/` 404、零转圈加载，可直接整包迁移至 `E:` 盘。

### Phase D：2018 时代纯度、Room 0 全量经典地标收口与后续体验（P1/P2 — Scope B 已完成并实机验收）
1. **已于 2026-12-13～14 实机验收完成**：
   - 商店 2018 纯净化（隐藏 2,460 后期绿布物品 + 恢复 17 个经典早期建筑）与 `city_quests_407.yml` 经典主线/老机场 12 连任务复活 + 成就/等级持久化 + 礼物无条件直入库；
   - 9 处大陆/海岸经典基建 + 7 处 `*_back` 背景重连、GSM/Uber Telecom 与唯一收藏键修复、世界地图国际版快捷按钮恢复、铁路/单轨还原 2018 经典建材（铁轨/枕木）、42 座环城高速枢纽与环城地图弹窗（`beltway` 全局配置 + 收益系数）全链路实机验收。
2. **Scope B 数据驱动化 Room 0 全量收口 [2026-12-14 已完成并纯离线实机截图验收]**：
   - 落地 4 条通用适配机制：外置声明式配置 [`content/classic_407_room0_overlay.json`](../rebuild/local_service/src/megapolis_local_service/content/classic_407_room0_overlay.json)、48 处合成 `*_place` 全自动从 `targets[0]` 派生几何、通用 `skins: default: subitems:` 解包（7/7 解包且还原 `postal_center` / `city_market` 经典贴图，Pass-2 零差异）、以及常驻离线等距合图校验工具 [`tools/preview_layout.py`](../rebuild/local_service/tools/preview_layout.py)；
   - 实机截图验收通过：北部老机场（`airport_back (38, 71)` + `airport_terminal_stage1 (41, 72)` + `airport_road (39, 68)` 0 像素贴合）、西部家具厂（三栋工坊松树林 `local_layer: -1` 深度正确、`painting_workshop_road` 0 像素接路、未误激活落河的 `sawmill_forest_place (32, 40)`、点击建造气泡正常）、邮局/市场解包、`railroad_tunnel7_place (22, 78)`、东海岸水/光扩展模块（8 处）及 15 条军工产线；另激活 5 处现存未注册装饰并禁用 8 处后期不支持超类 `*_place`（矿区 3 处 `mining_*_project_*` 核实均为 `buildsite_terrain_base` 原生兼容，无需改写）。
3. **Phase D Step 1+2 —— Room 0 残余树木/动物/地标与三大终局综合体 2018 全链路复原 [2026-12-14 已完成并纯离线实机截图验收]**：
   - **Step 1**：穷举校验 Room 0 全部树木/动物/动画，激活 `atoll_palm_2_5 (42, -194)`、海鸥、猫头鹰、野兔、片场动画及 `north_congress_place (23, 95)` 共 18 处，克隆 56 处 `complex_objects`（自动去重 `&anchor`）；
   - **Step 2**：数据驱动自动重连军事基地（196）、科研基地（107）、航天港（131）合计 **434** 处 `token_*`/`*_craft` 劫持点位至 2018 经典单目标链（0 处硬编码长字典），禁用 7 处工艺重做壳、全局重写 1,003 处 `key 75/626` 前置与 100 处 `key 753` 隐藏链、重映射 170 处科研基地超类、补全 102 处航天港经典原型蓝图与 `produce`、重映射 `spaceport_config`（`11400→11421`）与 `research_base_config`（`11653→11671`）11,816 处 `+21` 配置键及合同/展台对象键（`11392..11451`）、修复 51 处 `locked_*` 原型建造弹窗（`key 626`）与 51 处 `unlocked_*` 门槛（`key 10436=1`）并恢复 `spaceport_prototype_buildsite_base` 继承与 168 行科研原型 `passive` 注册；同步补齐 `earth_overlay_contract_patches`（33 项 `key 72`/`key 113`/占位可见性契约），恢复航天港 `cosmo`、科研基地 `researchbase` 与 6 座军事基地全部阶段地表覆盖层，并沉淀 `test_earth_overlay_contracts_and_four_layer_rendering_gate` 四层渲染门禁；纯离线实机完整验证五角大楼、北国会、导弹基地购买与经典材料、陆军基地、空军沙漠机场跑道/黑鸟流水线、航天港发射井/轨道/混凝土停机坪 + 飞船任务勋章与科研基地中心光桥接驳 + `AP-16 大气探测器` 原型建造弹窗（零报错、零 `token_*`、`1,555/1,555` `/iCity/` 零 404）。
4. **Phase D Step 3 —— Room 1 采矿工业区 2018 经典全量复原 [2026-12-15 已完成并纯离线实机验收]**：
   - 自动重连 40 座被 `token_industrial*` / `*_project_buildsite` 劫持的经典地标（Lv.28 统一解锁 + 40 处 `*_back` 隐藏链 + 修复 `mining_quarry`/`graphite_plant`/`industrial_complex_port` 断链），禁用 23 处后期 `mining_road*_place` 并坍缩前置；Room 1 铁路还原为 `*mining_railroad_template16..23`（`train_transport`，钢轨 + 枕木）；
   - `adapt_city_hierarchy_for_407` 改为从 `_project_*` 块自身别名/`stage_textures` 自动推断阶段偏移，精准克隆 208 处 `complex_objects`（保留 `object_places:`）与 164 条伴随段配置（`custom_build_icons` / `custom_buy_build_icons` / `layer_adjustment` / `popup_offset_correction`），Pass-2 严格零差异；
   - 47/47 单测通过 + 纯离线实机验收 `mining_logistics_center_buildsite (114, -10)` 真实 `_buildsite_1_v1` 贴图、3 按钮区域车站气泡与经典建造弹窗（简图/瓷砖/钢板，零 `token_industrial*`）及经典铁路弹窗全部通过。
5. **Phase E —— Room 0 中后期 7 大运营后端全量闭环 [2026-12-15 已完成并纯离线实机验收]**：
   - 升级 `abba_adapter.py` 解析 1-based `root[620]` 共享 `drop_actions` 与 5 组全局配置（航天港 81 任务/27 船、科研基地 72 任务/24 船、205 种房间资源、加速价目与五角大楼配置），导出 `city_items_407_catalog.json`（49,109 项 + `configs`）；
   - 新增 SQLite `profile_resources`、`military_orders` 表与 `profiles.shed_capacity`，新增 [`handlers/endgame_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/endgame_ops.py) 并扩展 `transport_ops.py`、`contract_flight_ops.py`、`clock.py`、`legacy_xml.py`、`gateway.py`（含 `/process` 混合 `cached[0]` + 顶层 `command` 执行），完整支持区域/国际火车与 `trains_passengers`、`hire_bot`、环城/GSM 电信被动累积与 `multi_pick_object`、航天港/科研基地三段式制造发射与任务解锁、军工流水线 3 态队列（`1=new/2=work/3=ready`）与五角大楼 9 槽军事行动（含冷却槽预生成 `models` 与活跃槽省略 `"t"`）、石油钻井/抽油管网、以及 `change_tax`/`upgrade_shed`/`upgrade_capacity`/`complete_collection`/`lock_resource`；
   - **55/55 单元测试通过** + 纯离线 L4 模拟器验收通过（铁路网、环城地图、军事基地→五角大楼→9 槽军事行动面板、混合 `/process` 取消并 `加速` 扣 2 绿钞立即刷新、五角大楼 30 分钟冷却倒计时实时跳秒与 `花费 2 加速` 恢复；Room 0 全部 9 处 `#ПП` 水电/失落海湾改版大坑清除与 5 条多阶段 `produce` 链重连；以及 **Room 0 建造入口 8 不变式可达性门禁沉淀与全图遗漏经典建筑零遗漏收口**——77 处静态活动 `*_unlock` 地标 + 7 处被动 `moutain_decor_base` 地标 + 5 处经典孤儿地标（航天飞机/圣诞邮轮/气象控制中心/蔚蓝瀑布/5 阶邮轮救援 `ship_event_stage1..5` 清零 `key 121` 任务锁）+ `heliport_place` 4 阶直升机场 + 商店 `institute_of_history_buildsite` 打通 6 座城堡链 + 3 组 `unlock_pop_*` 巨构 + `protect_dam_place` 去 `not_selectable`，纯净 1 级冷启动无误触成就且 `ship_event_stage1` 建造弹窗/`heliport_buildsite`/主实验楼/历史研究所均实机验证通过，全程零 `HTTP >= 400`、零 Lua 报错、真实存档零触碰）。
6. **后续待办与远期可选**：
   - Room 2（旅游岛）/ Room 4（拉斯梅加斯）/ Room 5（落基山脉）按需巡检与收口，或 Room 1 矿区采矿/炼矿运营后端深化；
   - 整包打包迁移至 `E:` 盘；评估基于同一 SQLite 权威后端的纯 Windows 原生等距渲染前端。

---

## 3. 设计决策记录

1. **单机扩地与充值策略 [已拍板并落地 Phase A]**：
   - 保留原版全部钱币/城市币银行充值档位，单机化为点击免费到账（`$0.00`）；
   - 扩地保留原版绿钞（`*_real`）+ 地契（`*_acts`）门槛，隐藏好友邀请（`*_invites`）卡片；外围 4 个常驻房间保留原生等级解锁（Room 2 旅游岛纯离线设为 Lv.33）。
2. **基建建材单机获取方式 [已拍板并落地 Phase A]**：
   - 投放 30 位单机 NPC 每日随机赠送 20 份建材与地契（支持心愿单加权），不足时按原版入口使用城市币直接补足；全部礼物支持无条件直接移入仓库。
3. **机场与 2018 地标取舍 [已拍板进入 Phase D Scope B]**：
   - 禁用后 2020 货运重做版 `airport_new_place`，完整恢复北部 2018 经典模块化老机场（与南部国际大机场并存，均原生兼容 4.07），并对整个 Room 0 的经典被删/被注释/被 `skins:` 破坏地标走数据驱动通用规则批量收口。
