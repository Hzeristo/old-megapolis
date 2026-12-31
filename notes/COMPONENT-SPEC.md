# 本地服务组件与 4.07 协议

[协作与验收](../AGENTS.md) · [运行数据和测试](../rebuild/local_service/README.md) · [启动与隔离](../scripts/README.md) · [待验证行为](KNOWN-BUGS.md)

## 1. 系统边界

```text
4.07 APK ── adb reverse / HTTP ── gateway.py ── legacy_xml.py
                                      │
JSON 客户端 ── server.py ──────────────┤
                                      ▼
                             domain.LocalAuthority
                            ├─ handlers / v1_api
                            ├─ clock → 延迟结算
                            ├─ catalog → 只读物品目录
                            └─ repository → SQLite
```

- 两个服务入口各自构造 `LocalAuthority`，复用同一套裁决逻辑。货币、库存、人口、施工、航班和倒计时以 SQLite 持久化状态为准。
- `CityRepository` 持有连接与 `RLock`，开启 WAL 和外键。外层事务使用 `BEGIN`，嵌套事务使用 `SAVEPOINT`。业务处理器通过仓储接口访问数据。
- `abba_adapter.py` 离线读取 rev-83782 只读冷备，生成 4.07 适配资源和服务端目录。设备上的 `.108` 预置文件与网关声明的 revision 分开管理。启动参数以 [start_gateway.ps1](../scripts/start_gateway.ps1) 为准，APK 选择以 [start_game.ps1](../scripts/start_game.ps1) 为准。

## 2. 核心组件

### 2.1 静态适配与目录导出

**静态发布版本**由 [static_revision.txt](../rebuild/local_service/content/static_revision.txt) 提供。[static_config.py](../rebuild/local_service/src/static_config.py) 在启动时解析正整数版本号和本地资源路径。Win64 将同一次读取的版本号传给私有网关和纹理缓存，版本变化时使用新的缓存目录。资源来源修订号、设备预置后缀和缓存格式版本各自独立。

[abba_adapter.py](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py) · [内容过滤名单](../rebuild/local_service/src/megapolis_local_service/classic_407.py) · [主城地标配置](../rebuild/local_service/src/megapolis_local_service/content/classic_407_room0_overlay.json) · [Room 1 工业园区解锁规格](gameplay/ROOM1-INDUSTRIAL-PROGRESSION.md) · [二进制格式](assets/NAMED-STORAGE-RECOVERY.md)

| 产物 | 处理内容 |
| --- | --- |
| `city_items_2_407.bin` | 调整顶层、嵌套、交通和全局配置键。重连 `building_place`、工地阶段与 `produce` 链，按前置条件补 `10436`。过滤后期商店项目，恢复经典材料与地标。 |
| `city_hierarchy_407.yml` | 合入 `drawings.yml` 与 `quests_updates.yml` 的 `quests_goals_updates`，启用任务提示。补类映射、解包 `skins: default`，保留森林、道路与背景，补回 `auto_build_place`。 |
| `city_options_407.yml`、`city_quests_407.yml` | 补任务提示模板、重连环城和矿区条件，屏蔽不兼容任务时保留 YAML 锚点。 |
| `city_items_407_catalog.json` | 从适配物品表导出 `objects` 和 `configs`。解析 section 500 字符串、从 1 起算的 `drop_actions` 引用（`root[620]`，`item[621] → arr[idx - 1]`）及对象 `key 72` 中以 `_quest` 结尾的任务标签（`quest_tags`）。配合层级与请求表[编译合同协助](../rebuild/local_service/src/megapolis_local_service/contract_assistance.py)。 |
| `object_images.city@2x.zip`、`client_images_update.city32@2x.zip` | `--patch-object-images-zip`（可配合 `--baseline-apk`）就地修补派生 UI 包中的 `airport_new_plane.lua`、`craft_helicopter.lua`、`city_map_dlg*.lua`、`city_transit_dlg.lua`、`regional_route_sounds_impl.lua` 以及工业园区贸易港口脚本 `industrial_ship_activate_cmd.lua`（移除 4.07 缺失的 `order_activated_time`）、`city_industrial_ship_dlg.lua`（恢复 `is_activated` 与 `info_button`）、`ship_waiting_bubble.lua`/`industrial_buy_resource_dlg.lua`（恢复单参 `show_show_not_enough_bucks_dialog(3)`），剔除不兼容的 `beltway_map_dlg.lua`、`petroleum_pumping_station_page.lua`/`_bubble.lua` 并清理其余 Lua 的 `milk.milk_dialog_theme_type` 尾参；同时将 rev-83782 后期浅底主题改写的灰蓝（JSON `[68,121,163,255]` / YAML `0.267, 0.475, 0.639`）与暗色标签还原为 4.07 蓝底白字及投影，保留拉丁字母键名与 `buff_info_btn` 等功能更新；在 `city_processing_plant_page.yaml` 隐藏 2018 改版前失效的旧矿业链路顶栏（`label_description` 设 `visible: "no"`）与 `[ 冶金 ]` 按钮模板（`material_button`/`material2_button` 及标签设 `visible: "no"` 并将 phone/tablet `layout_rect` 移出屏幕 `x: -2000, y: -2000, cx: 0, cy: 0`，保留布局名避免 `0x0107740c` 查表抛异常及 `0x00df27e8` 忽略 `visible: "no"`），产物大小避开 8,192 B 整倍数。 |
| `city_earth_407.dat`、`textures_2_png.plist` | 解包房间地表覆盖层为行数组、修正 `forest_tree_01 → forest_tree_1`，并在提供 `--earth-asset-cache-dir` 时将 Room-0 `overlays.airport`（rev-83782 `flying_field.png` 相对 4.07 原生 `sqc_city_earth` + 建筑投影原点 `O_407=(15653,11439)` 偏移 `(-46,-54)` `@2x` px）提取前景平移 `(+46,+54)` px 重烘为单字符前缀 `z`（保持 `rect=[102,92,26,14]`，215 张 `earth_0_z_0_<r>_<c>.png` + `208×112` RGBA `earth_0_z_0_mip.png`）；修正 `textures_2_png.plist` 贴图锚点（如 `water_system_place_v1` 的 `(-89,181) → (-189,181)`）并按字典序注册全部 216 条 `earth_0_z_0_*` 记录（`png8888` + MD5 + `rev=168` + 尺寸，避免客户端回退 `.sqi` 404）。产物大小均避开 8,192 B 整倍数。 |

**历史复原定位。** 2026-12-16 的主城记录以 `airport_terminal_stage1 (41,74)`、`airport_back (38,72)`、`airport_road (39,70)` 作为北部老机场对齐参照。另有 Room 1 采矿区的 40 座地标、75 组共 214 个对象的建材和 37 处开局建筑的贴图调整。核对现状应按对象、阶段和资源版本检查，不能从这些历史数量推断完整覆盖。

- **二进制格式契约**：
  - 文件头 8 字节：`b"abba\x02\x00\x00\x00"`；
  - 容器 tag 高 2 位定义计数字宽：`0x40` = `u8`、`0x80` = `u16`、`0xC0` = `u32`；低 6 位为类型（`0x00` dict、标量 `0x01/0x02/0x09` 1B、`0x04/0x05/0x08` 4B、`0x06/0x10` 8B）；
  - 字符串池位于根节 `key = 500`（`subkey 1` = UTF-8 strings blob，`subkey 2` = `u32 LE` offset 数组，均为相对池起始偏移，无绝对文件偏移）。
- **关键键位重映射表 (`REV83782_TO_407_TOP_KEY_MAP` + `REV83782_TO_407_NESTED_KEY_SPEC` + 交通键映射)**：
  - **建筑材料证书**的面额 `11266 → 11276` 为 i32，导出 `certificate_limit`（`0x013c047e`），与售价无关。材料的 `11354 → 11374` 为布尔值，导出 `is_replaceable_by_buildmaterials_certificate`（`0x013befc6`，构造默认 true 见 `0x013becce`）。证书和普通材料一样清除 `120 → 119` 的仓库动作覆盖，否则 `0x013a39d6` 写入动作 4，`0x0127df9c` 不进入工地选择。
  - `1..70` 保持不变；`72..148` 范围内按映射表调整，常见偏移为 `-1`（其中 `134 → 131` 避免与 `135 → 134` 碰撞），同步重映射 5 组嵌套子键（`73→{74}`、`76→{77}`、`94→{93:{91,92}}`、`111→{112}`、`146→{147}`），不触碰 `12350` 等无关子树；
  - 全局交通配置段 `rk=10200`（经 `0x015c3fa8`/`0x015c2470`/`0x015c3810` 实证，幂等执行）：`10505..10508 → 10523..10526`（`+18`）、`10264..10279 → 10254..10269`（`-10`）、`10295 → 10285`、`10311 → 10301`、`11082 → 11084`（`+2`）、`11106..11111`/`11148`/`11152..11155`/`11286..11289`（`+10`）、`11346..11353`（`+20`）；
  - 交通车辆、矿站、采矿设备与生产/研究合同对象键（经 `0x0154cd4c`/`0x0154de7c`/`0x014010b4`/`0x0154ed04`/`0x017bf6cc` 实证）：`10509..10512 → 10527..10530`（`+18`）、`10538 → 10556`（`produce_barn_item`，支撑购车弹窗 `fill_buses`）、`10539..10542 → 10557..10560`（研究档位时长）、`10543..10546 → 10561..10564`、`10550 → 10568`、`11072 → 11074`（`+2`）、`11076..11079 → 11078..11081`（`+2`）；区域车站 `train_station_x_buildsite_base`（`train`/`mining_trains`）另映射 `11118..11119 → 11128..11129`、`11124/11125..11128 → 11134/11135..11138`、`11160/11161..11163 → 11170/11171..11173` 与收藏引用 `11541..11542 → 11559..11560`（`+18`）；采矿设备/矿坑 `productivity_station_base` 映射 `11124/11125..11128 → 11134/11135..11138` 与目标矿站列表 `11149/11150 → 11159/11160`（`+10`）；工业园区加工厂及资源合同映射 `11133/11134 → 11143/11144`（`capacity_link`，关联货运车库容量计数）、`11278/{11279:{11280,11281}} → 11288/{11289:{11290,11291}}`（`require_resources`，驱动双料合同 `require_material_plate` 与缺料灰置）与 `11318/{11319:{11320,11321}} → 11338/{11339:{11340,11341}}`（`produce_resources`），恢复为 `shipping_resources_factory_base` 的工厂（如 `graphite_plant_stage1..3`）须同步保留 `10101='mining_trains'`、`10104=''`、`11019=<厂名>` 以供 `sqc_city_resource_factory`（`0x01490db0 → 0x014542ae`）绑定资源仓库容量；刻意不映射 `10576 → 10594`（`sqc_processing_plant_page` `0x010788ba` 单槽位会用第二种原料覆盖第一种导致左侧残余重复图标）且不重映射 `11342`；
  - 核心实机影响键：`75→74` + `76→{77}`→`75→{76}`（修复 `sqc_city_buildingplace_info::read_from` 异常中止）、`87→86`（`stage_length` 冷却毫秒）、`86→85`（`extra_exp`）、`82→81`（`shop_department`）、`90→89`（`type_id`）、`95→94`（`water_consume`）、`96→95`（`water_produce`）、`97→96`（`width`）、`111→{112}`→`110→{111}`（`features`）、`10505→10523`（恢复路线选择绿色 `选择` 按钮）、`10538→10556`（恢复购车弹窗 3 页列表）、以及注入 `10436 = 1`（防止锁定活动基建绕过 `key 75`/`626` 前置校验）。
  - 工业园区贸易港口与散货船对象键（经 `0x015a0c34`/`0x015a0780`/`0x01970ab6` 实证）：`industrial_complex_port_stage1..3` 注入 `638 = 1/2/3`（`cargo_ships_limit`）；`industrial_complex_port_ship1..3` 注入 `11336 = 3600000`（`int64` `dirty_length`）与 `11337 = "industrial"`，并在 `city_hierarchy_407.yml` 取消注释 `hierarchy.industrial_ship_base`；仅在 Room-1 资源对象（`*_res`、`mining_resource_capacity`/`transported_resource_capacity`）上将 `11322/11323 → 11342/11343`（`get_cost_buy_real_ex(count) = ceil(num * count / den)`，不全局重映射以免与 55 个合同对象的 `11342` 冲突）。
  - 主城区石油工业对象键与容量规则（rev 158）：保留 `petroleum_storage_base`（`petroleum_storage_stage1..4`、`reserve_terminal_stage1..3`）与 `additional_petroleum_storage` 的 `action_rules`；储油与储备终端映射 `11282..11285 → 11292..11295`、`pipe_buildsite_base` `11271 → 11281`、`pumping_station_object_base` `11270/11271/11273/11290 → 11280/11281/11283/11300`、`drilling_station_base` `11275 → 11285`（每周期 `+1`，`0x01599336`）、`oil_refinery_factory_base`/`oil_cargo_station_base` `11272 → 11282` 与 `10507 → 10525`、房间资源/容量项 `11129..11132, 11151 → +10`、`petroleum_res` 供油源 `11276/11277 → 11286/11287`。
  - 新机场运输合同对象键与 Lua 兼容（rev 159，经 `0x0154f7a4`/`0x015281d4`/`0x015271d8`/`0x01528034` 实证）：仅在 `transportation_contract_base`（42 项：21 客运 + 21 货运）上将 `11191..11194(子键 11195), 11197 → 11201..11204(11205), 11207`（避免与 `mega_collector` 的 `11201/11203` 及 `military_base_object_base` 的 `11207` 碰撞）；目录导出保留 `pick_passengers` 动作与 5 项运输元数据；`client_images_update.city32@2x.zip` 剔除后期 `city_airport_transport_upgrade.lua`（回用 4.07 APK 原版）并在 `city_transit_dlg.lua` 禁用 4.07 缺失的机场收藏加成弹窗/属性访问且还原单参 `show_show_not_enough_bucks_dialog(2)` 与 3 参 `show_msgbox_ex_dlg`。
  - 环路交通枢纽金币上限与标签键（rev 164，经 `0x0154f45c`/`0x0154f378`/`0x011668e4`/`0x016142ba` 实证）：全部 50 个 `beltway_transportation_base` 对象将 `11179 → 11189`（`coins_limit` `i32`）、`11180 → 11190`（`station_tag`）并先迁移 `beltway_smart_stage1..3` 碰撞字典 `11189 → 11199`；默认按 `BELTWAY_COINS_LIMIT_SCALE = 10`（CLI `--beltway-coins-limit-scale`，传 `1` 回退 2018 基线）将 30 个 `stage1..3` 的非零基础 `coins_limit` 放大 `10×`（`1.5M..2.5M`，10 座满级总上限 `22M`，工地保持 `0`），目录导出同步写入 `coins_limit`；本地服务端 `CatalogRegistry.beltway_spec()` 按 `BELTWAY_PASSIVE_RATE_SCALE = 2` 将离线被动累积速率锁定为原 `1×` 基线的 `2×`（20 小时 = `72,000s` 蓄满 `10×` 上限，10 座满级合计 `1.1M/h`）。
  - GSM 信号塔原始金币存储上限与居民收款持久化（rev 165，经 `0x015947fc`/`0x015946fc`/`0x014b18d8`/`0x015925e8`/`0x01592e44` 实证）：`population_picker_base`（`population_picker1..10`）将 `11367 → 11388`（`coins_limit` `i32`）、`11380 → 11401`（`population_to_coins_ratio`）、`11381 → 11402`（`gsm_resource1..10`）、`11382 → 11403`（`gsm_resource_count`），默认按 `SIGNAL_TOWER_COINS_LIMIT_SCALE = 100`（CLI `--signal-tower-coins-limit-scale`，传 `1` 回退 2018 基线）将 40 个 `stage1..4` 的非零原始基础上限放大 `100×`（`35k/50k/85k/150k → 3.5M/5M/8.5M/15M`，10 座满级基础总上限 `150M`，20 个工地保持 `0`），30 个 `population_picker_up_base` 加成设施（`11383 → 11404` `population_picker_increase_limit`、`11384 → 11405` `population_picker_increase_ratio`）保持原值不放大；目录导出同步写入信号塔 4 项属性；服务端住宅 `pick` 按 `owner_picker_id`/`picker_up_ids` 以原厂公式累计 `coins_left`/`population_left`（以住宅 `output_fill` 计，不受人口上限截断并按 `coins_limit + sum(increase_limit)` 封顶），信号塔 `pick` 入账 `coins_left` 与 `gsm_resourceN` 并归零持久化。
  - 主城客运火车站与国际火车站容量缩放（rev 169，经 `0x014010b4`/`0x0140138c`/`0x01516a04` 实证）：默认按 `RAILWAY_CAPACITY_SCALE = 10`（CLI `--railway-capacity-scale`，传 `1` 回退 2018 基线）将 Room 0 全部 13 座客运产出火车站（`train_station_x_buildsite_base` 且 `transport_type == "train"`，共 57 个非零阶段，26 个工地保持 `0`）的标量 `11017`（`railway_coins_capacity`）/`11018`（`railway_passenger_capacity`）与 `11124 → 11134` 限额字典（`"coins"`/`"passenger"` 的 `"limit"` 字符串，`0x0140138c` 优先覆盖标量）同步放大 `10×`（满级 `stage4` 达 `22k..50k` 旅客 / `440k..1M` 金币），并将国际火车站（`train_station_global_stage1..7` 及 `v2` 变体，9 组 `root[620]` 规则）的 `create`/`on_replace`/`on_destroy` `trains_passengers_capacity` 同步放大 `10×`（满级 `stage7` 总仓容 `70k → 700k`，`stage1` 附赠 `bonus_trains_passengers = 600` 保持不放大），目录导出与 `CityRepository.railway_terminal_capacity()` 实时同步下发，存档无需迁移。
  - 全局配置还涉及 `spaceport_config`（`11421`）、`research_base_config`（`11671`）、`room_resources`（`11135`）、`action_costs`（`10400`）、`military_orders_config`（`11239`，冷却 `11240`、加速价 `11260`）、`city_hall_config`（rev 163：`rk=10200→10201→10203` 中 `10474..10477 → 10492..10495` 恢复 `city_hall_new_art`/`tax_collector_new_art` 识别、`11291 → 11301` 恢复首次完工赠礼 `city_hall_auto_present = 50`，目录导出补齐 `automate_base` 的 `key 3` `automate_count`，`city_options_407.yml` 将 `event:change_tax` 任务提示指向 `tax_collector_new_art`）以及注入的 `shipping_resources_config`（`11327`：`11328="industrial"`、`11329=int64(43200)`、`11330→11331` 散货船列表、`11332→{11333, 11334→11335}` 资源与工厂任务标签映射）。

<a id="spaceport"></a>

**航天港原型、生产槽与货运火箭铁路**

- `spaceport_prototype_buildsite_base:15190` 优先于对象名直挂的无版本 `terrain_base`。展台的 `11426 → 11427` 提供零件清单。`spaceport_config` 内 `11447 → 11448`（`0x015b0d28`）查工地名，完工对象保留工地标签，`680` 回指实际展台。工厂解锁和展台切换只认完工标签。原型本身使用透明占位图，壳体厂在壳体原型完工后自动生成。
- 任务奖励按对象名查 `11429` 的建筑和 `11431` 的解锁展台，`custom_build_icons` 沿用对应经典图标。更新包移除依赖 `boosters_utils` 的总装页，由 APK 自带脚本接管。任务完成页在缺少分享接口时直接结束领奖。
- 只有航天港总装配方及其零件使用目录的 `11416` 生产槽。装配厂与发射台升至一级时按 `on_replace` 发放零件槽和整箭槽。领取成品扣对应槽，无槽时保留待领取合同。总装开工扣零件，领取整箭归还零件槽，发射消耗整箭并归还整箭槽。数量保存在 `inventory`，材料命令内联完工和重复回包都同步 `<barn>`。
- 货运火箭铁路由 Room 0 的 `railroad → map.train` 生成，不写入存档。`spaceport_cargo1/2/3` 的七个模板按 `cargo_rocket_assembly_factory_*` 的点位、工地和完工阶段显示。壳体厂、发动机厂两线须与 `cosmo` 地表已有的轨道重合。发射台方向的第 1、2 种轨块取 `custom_images`，第 3 种取物品表 `key 44`。校准时用装配厂和发射台的 `_bg` 轨端，按相同位移更新各自的主图、顶层和动画锚点。逐格验证沿 X 轴的投影步长与轨道中心线见[静态门禁](../rebuild/local_service/tests/test_static_adaptation.py)。

<a id="class-factory"></a>

- **4.07 客户端静态资产与渲染引擎红线**：
  - **8,192 B 整倍数分块读取缺陷（`0x1f6a324`）**：`read_stream_to_string()` 按 8,192 B 分块读取，文件长度若恰好为 `8192` 的整数倍会误判失败；`city_items_2_407.bin`、`city_hierarchy_407.yml`、`city_quests_407.yml`、`city_earth_407.dat`、`textures_2_png.plist` 均须满足 `len % 8192 != 0`。
  - **类工厂与点位可见性**：`sqc_city_class_factory` 父类回退仅一跳（优先级规则见[建筑类映射](gameplay/BUILDING-CLASS-AUDIT.md#类映射规则)，未注册超类会退化为棕布占位）；`drawing.auto_build_place*` 是固定地标自动生成的唯一入口，条目若同时落入 `hierarchy.surrogate` 会被静默遮蔽，落入 `drawing.passive` 则失去点击交互；`drawing.gui_features_groups.bus_station` 门控交通枢纽的地图气泡发车按钮（`0x0151262e`）与对话框车辆页签（`0x01028a48`），`central_warehouse_stage1..4` 须在该组保持启用；`key 10436 = 1` 启用 `AND` 解锁（缺省 `0 = OR` 会导致带前置点位提前放行或 `moutain_decor_base` 永不隐藏）；`auto_creatable_building_place` 的 `key 6` 只能有 **1 个目标**；工地 `key 121`（`0x014b8f80`）非零会静默禁用建造弹窗。
  - **YAML、分层贴图与地表覆盖层契约**：`city_quests.yml` 含 `&anchor` / `<<: *anchor` 引用，屏蔽任务只能设 `require: level 99999` 严禁删块；`complex_objects` 须解包 2019+ `skins: default: subitems:` 并保留 `- forest:` / `- road:` / `- bg:` 子层（背景 `local_layer: -1/-3`）；地标与工地阶段链的 `key 72`（`qtags`）与 `key 113`（`progress`）须对齐 `object_images.city@2x.zip :: scripts2/overlays.lua` 及 `city_earth_407.dat` 变体；`sqc_earth_room_entry`（`0x00d26c8c`）以 `_%c_%d_%d_%d` 解析覆盖层切片名，自定义重烘覆盖层必须使用未占用的**单字符**前缀（如 Room-0 `airport` 使用 `"z"`），且所有新增 `earth_0_<c>_0_*` PNG 切片与 `_mip` 须按字典序注册进 `textures_2_png.plist`（`key 17 = "png8888"`、`key 37 = md5`、`key 20 = size`，`_mip` 另带 `key 21 = "{128, 128}"`），否则 4.07 会回退请求 `/iCity/sqi/*.sqi` 触发 404；无原生 `*_buildsite` 坐标的对象须结合 `textures_2.plist` 锚点（`key 19`）与 [`preview_layout.py`](../rebuild/local_service/tools/preview_layout.py)（`@2x` 步长 `+x=(+50,+25), +y=(+50,-25)`）叠加周边建筑与道路做 0 像素核验。

### 2.2 领域服务

| 模块 | 职责 |
| --- | --- |
| [`models.py`](../rebuild/local_service/src/megapolis_local_service/models.py) | `ServiceError`、`CommandContext`、常驻 5 房间默认边界 `ROOM_DEFAULTS`、公交 8 大区域与车辆状态常量、军工流水线队列状态常量（`1=NEW, 2=WORK, 3=READY`）与 `parse_conveyor_queue`/`format_conveyor_queue`、五角大楼/仓库常量、30 位国际服 NPC 名册 `SOLO_NPC_ROSTER`、`safe_int`、`parse_complex_fill`/`format_complex_fill`（零依赖纯值层） |
| [`catalog.py`](../rebuild/local_service/src/megapolis_local_service/catalog.py) | `CatalogRegistry`：只读封装 v1 JSON 目录 + 4.07 适配目录与 `global_configs`（航天港/科研基地任务与飞船、房间资源、五角大楼军备池与加速价目、市政厅全局配置与 `automate_count`）+ 银行 SKU/扩地/交通/地铁 `extended_variants` + 流水线/环城/电信/区域火车站/钻油/抽油规格解析器 + `city_quests_407.yml` 锚点/继承/可重复任务与掉落块（忽略 `>22480` 版本段）及 `quest_tags` 解析 |
| [`repository.py`](../rebuild/local_service/src/megapolis_local_service/repository.py) | `CityRepository`：唯一 SQLite 连接、`RLock`、可重入 `transaction()`（`BEGIN` / `SAVEPOINT`）、原地 Schema 迁移（含 `profiles.auto_operations`/`auto_initialized`）、旧存档不兼容后 4.07 对象与老机场坐标及幽灵 `city_automate*` 行幂等清理折算迁移、Room-0 三级石油管道与新机场 34 机位按航站楼/跑道解锁状态幂等预建直升满级（`room0_prebuilt_new_airport_plane_stage5_v1:<slot>`，保留已有满级机与在飞航班）、模板种子化与全量 CRUD（含 `room_states`、`objects`、`transport_*`、`profile_resources`、`military_orders`、`profiles.shed_capacity`、`gifts`、`payments_log`） |
| [`clock.py`](../rebuild/local_service/src/megapolis_local_service/clock.py) | `ClockAndTimerEngine`：单调墙钟推进与惰性倒计时结算（施工 `1→2/5` 含市政厅首次完工一次性发放 `city_hall_auto_present`、住宅 `3→2`、商铺 `3/4→5`、合同/航班/单轨/地铁 `3→4`、军工流水线串行级联队列、抽油站完成入账 `petroleum_res`、公交/火车发车与维修、以及环城/GSM 电信/区域火车站/钻井站被动累积） |
| [`handlers/__init__.py`](../rebuild/local_service/src/megapolis_local_service/handlers/__init__.py) | `LegacyCommandRouter`：声明式命令注册表分发（含 `_dispatch_pick` 统一路由）、`(profile_id, session_epoch, cmd_id)` 幂等去重、透传 `payments` 并聚合 `needs_resync`/`field_sync_required`/`barn_sync_required`/`gifts_sync_required`/`military_orders_sync_required`/`shipping_resources_sync_required` |
| [`handlers/city_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/city_ops.py) | `create`（含自动路由 `expand_base`、`unlock_room_base`、`automate_base` 工资基金补给不写地图行且不触发 `<field>` 重刷、即时购车合同直入 `<barn>`，以及已解锁新机场手买机型直落 `stage5`）/`mass_create`、`set_io`（市政厅雇佣/解雇官员：`in→input_fill` 财政/征税 `-1`、`out→output_fill` 行政/人口 `-2`，拒绝双槽同人且不触发 `<field>` 重刷）、`move`、`sell`、`clean`（支持 `auto` 扣减工资基金及报废非满级新机场机位归位直升 `stage5`）、`tick`/`mass_tick`、`pick`（支持 `auto` 扣减工资基金）、`force_build` |
| [`handlers/buildsite_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/buildsite_ops.py) | 多阶段工地与仓库操作包括 `apply`、`apply_item_from_barn`/`apply_barn`、`apply_item`、`buy_all_materials`、`complete_build`/`replace`（Room-0 新机场航站楼/跑道升阶时联动预建对应满级机位，非满级新机场机位单次升级直达 `stage5`，抽油基地抽油期升阶按 `0x01597c0c` 保留活跃状态、`process_end_ms` 与 `oil_count`）、`create_to_barn`/`sell_barn`、`receive_item_from_barn`/`move_from_barn`/`move_to_shed`。工地和仓库两处使用证书都发送 `apply_item_from_barn(item_id=工地 ID, barn_id=证书 type_id, klass=证书名)`。逐项扣除 `input_fill`，只检查尚缺的材料（`0x0133570e..0x01335748`）。缺口全可替代且总数在 1 到面额之间（`0x01336008`）时，消耗一张并走原有升阶结算。多余面额不结转，不合并多张。重发同一会话的同一 `cmd_id` 只重同步地图和库存。 |
| [`handlers/contract_flight_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/contract_flight_ops.py) | 工厂生产合同、飞机航班、单轨/地铁站台合同全周期（含 `<barn>` 零件消耗、转换器 `affect_items`、`put` 分发至流水线/发射台/抽油站及下游石油工厂库存不足时按 `pump_id` 流式刷新已抽油量、`force_contract` 路由至流水线、统一 `cancel` 优先按 `action_rules["cancel"]` 否则退 `cost_coins // 2` 并禁取消 `coast_hotel`/`invest_fund`，以及在飞非满级新机场机位落地 `pick`/取消 `cancel` 归位后直升 `stage5`） |
| [`handlers/transport_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/transport_ops.py) | 公交车站、区域与国际火车站/货运港、汽车厂与大巴设计院全套操作：`create_bus`（支持默认列车与 `bus_item_id`）、`bus_route`/`regional_route`/`transport_route`、`hire_bot`、`send_bus`（含 `trains_passengers` 等资源消耗）、`pick_bus`（含经验与房间资源产出）、`force_bus`、`repair_bus`、`sell_bus`、`put_object` |
| [`handlers/endgame_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/endgame_ops.py) | Room 0 中后期 7 大运营系统专属处理器：军工流水线（`put`/`pick`/`pick_and_sell`/`cancel` 仅取消排队中 `NEW=1` 槽位并退 50%/`force`）、五角大楼军事行动（`military_get_orders`/`complete_order`/`cancel_order`/`skip_cooldown`）、航天港与科研基地发射及任务解锁、石油抽油站（含 `0x01597a20`/`0x01596e94` 流式 `pumped_oil` 结算）与 `force_pump`、环城/GSM/区域车站收集与 `multi_pick_object`、城市治理（`change_tax`/`upgrade_shed`/`upgrade_capacity`/`complete_collection`/`lock_resource`/`unlock_resource`/`force_resource_tick`） |
| [`handlers/industrial_port_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/industrial_port_ops.py) | Room 1 工业园区贸易港口与散货船完整链路：随 `industrial_complex_port_stage1..3` 升阶及旧档修复按坐标 `(-29,40)`/`(-29,46)`/`(-29,51)` 生成 `industrial_complex_port_ship1..3`，实现 `shipping_resources_generate`（支持在 `state=2/4/5` 预生成下一订单）、`industrial_ship_activate`、`shipping_resources_load`（校验 `cost_buy_real_ex` 补差并按 `quantity * pick_cost` 结算金币）、`industrial_ship_start`（满载发船将 `industrial_complex_license` 入 `<barn>` 并结算经验）、`industrial_ship_skip`、`industrial_ship_force` 及 `clock.py` 超时结算（`3→4/5`、`4/5→2` 保留预生成订单） |
| [`handlers/expand_room_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/expand_room_ops.py) | 扩地与多房间：`apply_expand`（地契 `*_acts` + 绿钞 `*_real`）、`apply_unlock_room`、`handle_change_room`、`ensure_room_seeded`（首次进 Room 1/2/4/5 幂等种子化）与等级自动解锁检查 |
| <a id="offline-bank"></a>[`handlers/payment_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/payment_ops.py) | [Windows 单机银行](../rebuild/windows_host/src/bank.cpp)沿用 [Android 离线适配器](../rebuild/local_service/tools/offline_iap/src/com/socialquantum/acountry/iap/PaymentSystemGP_R3.java)的价格与订单格式。[JNI 桥](../rebuild/windows_host/src/java.inc)在帧间回调 `InAppPurchase.nativeOnLoadPrices` 和 `nativePurchaseComplete`。客户端的 `verify_purchase` 经 `/process` 发出 `check_android_balance`，两者共用核验处理器，按角色和订单号在 `payments_log` 去重，按 SKU 入账钱币或城市币并返回 XML 确认。`buy_coins` 单独处理城市币兑换钱币。 |
| [`handlers/social_gift_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/social_gift_ops.py) | 30 位单机 NPC 每日随机赠礼（20 份/日，按 `wish_list` 加权并含 `act_of_expanding` 地契）、`apply_gift`（支持礼盒入库 `<barn>` 及工地 `来自礼物` 携带 `gift_id + item_id` 直接挂载材料并自动升阶）/`sell_gift`/`barn_gift`/`all_gifts_to_barn`/`send_gift`/`add_to_wishes`/`del_from_wishes`/`ask_material_gift` |
| [`handlers/meta_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/meta_ops.py) | `quest_list_accept`、`quest_accept`（支持可重复任务 `restart_after_complete`/`auto_restart` 从 `completed` 重新激活）、`quest_inc_counter`、`quest_complete`（按 4.07 原生 `0x01981a0c`/`0x019851f4`/`0x01985296` 顺序执行 `enable_by`/`unlocker`/`enable_by_quest_tag` 门控、`sqc_roll_in_range` 掉落掷骰并推进 `profiles.roll_counter`、`reset_quantity: true` 归零房间资源/仓库计数并同步 `<barn>`）、`set_quest_order`、`save_settings` |
| [`v1_api.py`](../rebuild/local_service/src/megapolis_local_service/v1_api.py) | JSON v1 API 控制器（与 4.07 legacy 协议解耦） |
| [`domain.py`](../rebuild/local_service/src/megapolis_local_service/domain.py) | `LocalAuthority` 薄门面（支持上下文管理器 `__enter__`/`__exit__`，组合全部子模块并提供 `open_legacy_session(profile_id, room_id=...)`、`ensure_profile`、`apply_legacy_batch`、`apply_gateway_legacy_batch`、`get_npc_visit_city`） |
| [`handlers/object_refs.py`](../rebuild/local_service/src/megapolis_local_service/handlers/object_refs.py) | 按命令区分对象 ID 和物品类型等字段，解析临时引用 |
| [`contract_assistance.py`](../rebuild/local_service/src/megapolis_local_service/contract_assistance.py) | 编译合同邀请与席位条件，规则及实测见[合同协助](gameplay/CONTRACT-FRIEND-ASSIST.md) |

#### SQLite 数据表

以下按业务列出主键和常用字段。建表、索引及旧档迁移以 [repository.py](../rebuild/local_service/src/megapolis_local_service/repository.py) 为准。

| 表名 | 主键 | 主要内容 |
| --- | --- | --- |
| `profiles` | `profile_id` | 余额、人口、等级、税率、市政厅工资基金（`auto_operations`/`auto_initialized`）、`active_room_id`、`logical_time`、`session_epoch`、`last_cmd_id`、`last_daily_gift_day`、设置和自增号 |
| `room_states` | `(profile_id, room_id)` | 房间 0、1、2、4、5 的边界和 `unlocked`、`seeded` |
| `objects` | `(profile_id, object_id)` | 房间、类型、坐标、阶段、工期、合同、`input_fill`、`output_fill` 与 `extra_attrs_json` |
| `transport_sequences` | `(profile_id, xml_node)` | 交通实例编号 `id_seq` |
| `transport_vehicles` | `(profile_id, xml_node, station_id, vehicle_id)` | 车站对应的车辆、`state`、`process_end_at`、`repair_end_at`、`route_json` 与材料 |
| `profile_resources` | `(profile_id, resource_name)` | 乘客、石油、军事点等资源数量 |
| `military_orders` | `(profile_id, slot_index)` | 行动槽、奖励、`cooldown_until` 与 `models_json` |
| `inventory` | `(profile_id, item_type)` | 材料及地契的 `quantity`、`barn_id`、`updated_at` |
| `shed_items` | `(profile_id, type_name)` | 建筑仓库的数量和更新时间 |
| `gifts` | `(profile_id, gift_id)` | `from_user_id`、`item_type`、`quantity`、`is_new`、`created_at` |
| `payments_log` | `(profile_id, transaction_id)` | `product_id`、`coins_delta`、`gold_delta`、`created_at` |
| `quests` | `(profile_id, quest_id)` | 状态、计数、排序、开始和完成时间 |
| `legacy_cmd_log` | `(profile_id, session_epoch, cmd_id)` | 4.07 命令、`uxtime`、`applied_at` 与 `result_json` |
| `npc_relations` | `(profile_id, npc_id)` | 单机 NPC 关系 |
| `command_log` | `(profile_id, command_id)` | JSON API 幂等响应 |
| `applied_migrations` | `(profile_id, migration_key)` | 档案迁移执行时间 |

#### 状态变化

1. **档案种子化 (`seed_profile`)**：`apk_*` 档案首次创建时按 4.07 `assets/default_city.xml` 一次性种子化 54 个初始对象；非 `apk_` 单元测试档案保留原 2 对象基线。
2. **墙钟惰性结算 (`ClockAndTimerEngine`)**：
     - 每次读取或执行命令前取 `max(logical_time, int(clock_source()))` 防时钟回拨；
     - 住宅 `state='3' → '2'`（恢复 `output_fill = population_increase`）；商铺 `state='3'/'4' → '5'`（可收金币/清理）；**合同工厂与飞机 `state='3' → '4'`**（可收货/落地收款 `pick`；`state='5'` 为过期报废态，触发 `clean` 复位至 `state='2'`）。
3. **跨冷重启幂等与单事务会话 (`open_legacy_session`)**：4.07 冷重启后客户端 `cmd_id` 归 `1`，幂等主键必须为 `(profile_id, session_epoch, cmd_id)`；`/get_user_stat` 在单事务内原子完成档案加载、递增 `session_epoch` 与时钟结算，避免多请求竞态。
4. **临时地图对象引用**。[`handlers/object_refs.py`](../rebuild/local_service/src/megapolis_local_service/handlers/object_refs.py) 在分发前按命令区分地图对象、礼物、物品类型和车辆编号。创建结果记录房间、原始坐标与正式 ID。未显式提供负数 ID 时，按已观测的 4.07 规则 `-(1000000 + 1000*x + 2*y)` 推导临时引用。
     - 批内使用先前创建结果，跨批从同档同会话的 `legacy_cmd_log` 恢复。移动后仍以创建坐标识别，限定房间和命令顺序。已删除、无创建记录或多对象共用同一引用时，拒绝该条操作并请求全量同步。
     - 重发同一命令跳过已记录的操作，保留 `field_sync_required` 和 `needs_resync`，从当前状态生成地图。解析失败不会自动撤销同批其他命令。验收范围见[临时对象引用验收](KNOWN-BUGS.md#temp-object-refs)。
5. **内容过滤**。静态适配器与旧协议共享 [classic_407.py](../rebuild/local_service/src/megapolis_local_service/classic_407.py) 中的精确名单。固定地基禁用，商店目标隐藏。旧缓存发来的创建和仓库放置命令在扣费或消耗库存前被拒绝，混合批量创建仍保留其余合法对象的原始索引。XML 输出过滤地图、仓库和建筑仓库中的旧记录，保留旧档数据。

### 2.3 `legacy_xml.py` —— 4.07 协议 XML 编解码器

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/legacy_xml.py`](../rebuild/local_service/src/megapolis_local_service/legacy_xml.py)
- **公开函数与协议约束**：
  - `login_to_xml(profile_id, server_time)`：生成 `/get_user_id` 响应，**省略根节点的 `status` 属性**。原生在 `0x01bb1f7c` 起读取该属性，`0x01bb1f94` 按读取结果是否为空分支，非空走错误路径。[反汇编](../analysis/native-reference/Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/protocol/01bb1f40-parse-get-user-id-response.disasm)
  - `city_to_xml(...)`：
    - `<country>` 根节点：输出完整全房间 `room_information` JSON 属性（格式 `{"rooms":{"room_<id>":{"available":bool,"size_x":w,"size_y":h,"size_x_<N>":zw,"size_y_<N>":zh,...}}}`，涵盖 `city_to_xml` 与 `head_only` 轻量 `command_ack_to_xml`），供原生 `0x01a1f01c` 写入 `country+892` 以支持全房间同房与跨房分区导航（`0x011dc154`）及房间可用状态检查（`0x011cdac4`/`0x01556ab8`）；**须配套原生补丁 `0011`（`0x0175820a` 跳过 `sqc_field_bounds::load_from_country_info` 覆盖）**，确保当前房间的精确动态边界仍严格由 `<field zero_x zero_y size_x size_y bounds="...">` 提供而不影响 `商店→扩建` 与 `act_of_expanding`（无 `1041` 报错）；同时输出 `auto="<N>"`（市政厅工资基金，仅当 `auto_operations > 0` 输出、`<= 0` 省略以匹配原生 `0x0147dfdc`，且 `<field>` 纵深过滤任何 `city_automate*` 行）、`bus_region="NorthAmerica"`、`buses2="..."`（秒制 JSON，含精确原厂字段 `time_ro_repair`）、`train="..."`、`unlocked_items="..."`、`shed_capacity`、`owner_military_points`/`military_points` 以及全部直属整型房间资源与容量属性（如 `trains_passengers`、`drill_oil_res`、`drill_oil_capacity`、`petroleum_res`、`petroleum_capacity`），并附带 `<military_orders>[...]</military_orders>` 子节点（`0x013338b0`：活跃行动严格省略 `"t"`，冷却行动携带 `"t": rem_sec` 及预生成非空 `models`）与 `<shipping_resources>{...}</shipping_resources>` 子节点（`0x015a2d30..0x015a3198`：以船只 `type_name` 为键，包含 `type`/`time`/`slots`/`rewards`，内部字段 `shipping_order`/`shipping_order_seq` 不输出到 `<field>` 对象属性）；
    - `<barn>`：每次先清空模板子节点，按精确格式 `<{type_name} id="{barn_id}" quantity="{qty}" updated_at="{ts}"/>` 输出。仓库同步路径在 `0x01a25488` 附近调用三个属性读取器，历史区间 `0x019d4280..0x019d4428` 跨越多个 XML 辅助函数。[反汇编](../analysis/native-reference/Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/protocol/01a25304-sync-barn-from-xml.disasm)；
    - `<friends>`：输出 30 位单机 NPC `<friend>`，必须携带 `first_name`、`last_name=""`、`full_name`、`alias`、`respect_level="1"`、`active="true"`（否则退化显示 `"玩家"`），并附带 4 项直属布尔站点属性 `have_bus_station="true"`、`have_train_station="true"`、`have_international_port="true"`、`have_big_airport="true"`（`0x00c74de8` 解析）、`social_params` 以及严格限定在 8 大公交区域的 `bus_region` + 匹配 `regions_map` 的 `country_name`（避免 `0x015c46ec` 回落俄罗斯）；
    - `<gifts>`：`<available>` 子项必须携带 `quantity="1"` 与 `new="false"`（否则客户端判定可送礼物数为 `0`），`<received>` 输出当日 NPC 随机赠礼；
    - `<field>` `input_fill`（`0x148dbd6`、`0x14b9c9e`、`0x157bb02`）：通过 `type_id_resolver` 将 SQLite 可读 `material:count` 编码为 4.07 `atoi(key)` 要求的 **`{type_id}:{count},{type_id}:{count}`**；
    - `<field>` 活跃合同/航班（`0x148b1e4`、`0x148b5ec`、`0x14e960e`、`0x143e09e`、`0x14cabbc`）：将合同名解析为数字 `type_id`；`use_contract_attrs() == 1` 的工地/复杂工厂/客机/交通类仅输出 `contract_input`（`state='3'`）/ `contract_output`（`state='4'/'5'`）并保留材料 `input_fill`；新机场客/货运输航班另按 `0x01484f24..0x01484fa2` / `0x01527084..0x01527164` 输出 `route_length="<N>"`（客运，收款按 `pick_passengers.coins * route_length`、经验 `1×`）与数字编码 `resources="<type_id>:<qty>,..."`（货运，装运 6 种加工品并按 `base + sum(qty * sell_price)` 结算），空闲及取消/收取后清空；而 `fill_contract_checker(type_name)` 命中的 16 个直属 `sqc_factory_base`（`use_contract_attrs() == 0`，如 `city_factory_base`/`factory_farm_city_factory_base`）同步输出 **`input_fill="{type_id}"`**（`state='3'`，清除 `output_fill` 防 `local_proc_tick` 报错）或 **`output_fill="{type_id}"`**（`state='4'/'5'`，清除 `input_fill` 防 `local_proc_pick contract_id incorrect (= 0)`），并在空闲 `state='2'` 时省略 `output_fill`；
    - `process_end`：将 `process_end_ms` 换算为**相对剩余毫秒** `process_end="<remaining_ms>"`（`<= 0` 时省略）。
  - `command_ack_to_xml(...)`：
    - 无需地图、仓库、赠礼或军事行动同步时，网关批处理以 `head_only` 读取城市摘要。正常提交返回轻量 `<country ... is_response_to_command="true"/>`（无 `<error>`、无 `<field>`）；
    - 按需附带 `<barn>`（`include_barn=True`）、`<gifts>`（`include_gifts=True`）、`<military_orders>`（`include_military_orders=True`）或 `<shipping_resources>`（`include_shipping_resources=True`）及最新房间资源属性；
    - 银行核验时附带 `<payments><payment transaction_id="..." status="ok|duplicate|failed"/></payments>`（4.07 映射为 `101..105`），不附带 `<field>`；
    - `/check_and_perform` 成功创建或买齐单个铁路、输油管道工地时，符合局部合并条件的批次只回 `<field all="false">` 和带正式 ID 的对象。客户端按原生合并逻辑更新对象。
    - 需要纠偏、重发创建确认、扩地及其他全量场景同步时，`include_field=True` 回 `<field all="true">...</field>` 与最新 `<barn>` / `buses2`。
  - `social_friends_xml(...)` / `error_to_xml(...)`：单机 NPC 好友列表与结构化错误 XML。

### 2.4 `gateway.py` —— HTTP/1.1 兼容网关与静态资产服务

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/gateway.py`](../rebuild/local_service/src/megapolis_local_service/gateway.py)
- **传输层规格**：
  - `GatewayHandler.protocol_version = "HTTP/1.1"`、`timeout = 30.0`，常规响应使用 `Connection: keep-alive`、精确 `Content-Length` 与 `Accept-Ranges: bytes`（支持 `206 Partial Content` / `416`；Windows `adb reverse` 不支持 TCP half-close，缺 `keep-alive` 或精确长度在 >4 MB 响应下易触发客户端 `curl 18`）。
  - 按 MIME 条件 `gzip`：仅对 `>= 1024 B` 且非压缩格式（排除 `zip`/`png`/`jpeg`/`mp3`/`ogg`）启用有上限（64 项 FIFO）的内存缓存 gzip，避免无界内存增长。
  - 默认 `ThreadingHTTPServer(request_queue_size=64, daemon_threads=True)`。
- **路由矩阵**：

| 路径 | 方法 | 行为 |
|---|---|---|
| `/health` | GET | 返回服务健康 JSON（`service` 为 `megapolis-apk-gateway`） |
| `/v1/command` | POST | 转发 JSON 命令。档案列表和城市查询由下方独立服务提供 |
| `/revision.xml`, `/revision.txt`, `/revisions.xml`, `/revisions2.xml` | GET | 返回 `revision_info` XML，`<localizations>` 列出 11 种语言 |
| `/apps_ios.yml`, `/def_apps_ios.yml`, `/config/apps_ios.yml` | GET | 返回经 `localize_server_config()` 改写为本地端点的 YAML |
| `/get_user_id`, `/authorize_login`, `/find_user_id`, `/get_user_id_by_device_uid` | GET/POST | 创建/加载档案并返回 `login_to_xml` |
| `/get_user_stat`, `/get_info`, `/country` | GET/POST | 优先读取 `view_room_id` 再回退 `room_id`（`change_room=1` 是切房布尔标志而非目标房间 ID）；支持访问 30 位单机 NPC 城市。玩家请求仅 `/get_user_stat` 开启新会话，另外两条路由走 `ensure_profile` |
| `/check_and_perform`, `/process`, `/verify_purchase`, `/mobile_payments` | GET/POST | 解析 `cached[i][*]`。`/process` 还会追加顶层 `command`，无命令时返回城市。调用 `apply_gateway_legacy_batch()` 并生成 ACK，铁路局部确认仅用于 `/check_and_perform` |
| `/sync_friends`, `/friends`, `/get_friends` | GET/POST | 返回 30 位单机 NPC 的 `social_friends_xml` |
| `/set_android_push_token` | GET/POST | 返回空 `<response/>`（本地吸收不阻塞） |
| `/iCity/*` 及静态文件 | GET | 先经 `decode_request_path()` 正确还原拉丁误解码 UTF-8 / 百分号编码的西里尔路径；查找顺序：`static_root`（对 `city_items_2.bin` / `city_hierarchy.yml` / `city_options.yml` / `city_quests.yml` / `city_earth.dat` / `iCity/textures_2.plist` 自动优先提供 `*_407` / `textures_2_png.plist` 适配产物）→ `cdn_cache_dir` →（若开启 `--cdn-upstream`）URL-quoted 远程写透拉取（严格仅对 UI `.zip` 执行 `SQA\x01→PKZIP` 转封装；3D 模型 `.nqm` `0x21a22d4` 与动画 `.sqf` 必须保留原生 `SQA\x01` 字节，否则 GPU 纹理上传失败）并原子落盘缓存 → `/iCity/*` 未命中直接返回 HTTP 404（禁止回落空 `<dict/>` 污染客户端缓存），其余旧配置接口由 `static_fixture` 兜底 |

- **关键 CLI 参数**：`--host`、`--port`、`--db`、`--static-root`、`--server-config`、`--config-endpoint`、`--revision`、`--legacy-catalog`、`--cdn-cache-dir`、`--cdn-upstream`（留空即为纯离线模式）、`--log`、`--static-audit-log`、`--static-dump-dir`。

### 2.5 独立 JSON API

[server.py](../rebuild/local_service/src/megapolis_local_service/server.py) 提供 `GET /health`、`GET /v1/profiles`、`GET /v1/profiles/{id}/city` 和 `POST /v1/command`。与网关同时运行时应分配独立端口。它不提供 4.07 静态资源握手和 XML 会话。
