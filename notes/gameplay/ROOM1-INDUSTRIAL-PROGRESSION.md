# Room 1（工业园区）建筑解锁与双目标地基规格

[组件与协议](../COMPONENT-SPEC.md) · [问题清单](../KNOWN-BUGS.md) · [静态适配器](../../rebuild/local_service/src/megapolis_local_service/abba_adapter.py)

## 1. 背景与设计目标

rev-83782 快照中的 Room 1（工业园区 / Mining Valley）在 2020 年以后被官方改写为 Project Pass 体系：原本 2018 年的经典引导任务链（`quest740xx`《工业园区》与 `quest10076225..10076235`《资源加工》）已在 `city_quests.yml` 和本地化 `.strings` 中被物理删除，且原版 `building_place` 地基被统一改成不可点击的 `auto_creatable_building_place`，表面额外铺了一层 `1×1` 的 `*_back`（`moutain_decor_base`）静态背景。

为在不编造任务剧情文案的前提下消除玩家迷路、恢复原生点击反馈并闭环原任务锁定的两座奖励建筑，Room 1 静态适配采用**纯建筑体系的“原材料等级解锁 + 加工品配方自然解锁 + 原生双目标 `building_place` 弹窗”规则**：

1. **所有原材料园区、加工厂与独立基建恢复为原生 `building_place`**：点位本体设 `level = 1`、清空前置，进图后全图立即可点击，点击固定弹出 4.07 原生 `sqc_city_building_place_dlg`（金币 / 绿票双卡建造窗）。
2. **只加载 `*_place`、移除对应 `*_back`**：在 `city_hierarchy_407.yml :: drawing.auto_build_place_room_1` 中去掉全部转为 `building_place` 地标的 `*_back` 条目，并将原被官方迁至 `*_back` 的 `complex_objects` 多层绘图回填给 `*_place`，避免同格双对象叠画和点击冲突。
3. **加工厂遵循真实合同配方前置（规则 A）**：不人为捏造线性道路链，直接按 `city_items_2.bin` 中现存 `*_contract_level1` 的原料消耗关系，要求所需全部原材料园区（或上游加工厂）完工后自然解锁，等级对齐所需上游最高等级。
4. **绿票可提前解等级、但保留建筑前置（规则 A）**：`*_buildsite_real`（绿票卡）统一设 `level = 28`（Room 1 入口等级），但与金币卡 `*_buildsite` 保持一致的 `key 626` CNF 建筑前置，避免绕过开采矿山深度或缺少原料站。

## 2. 4.07 引擎二进制与层级契约

- **点位对象（`*_place`）**：
  - `key 59` / `key 87` = `"building_place"`，`key 46` (`level`) = `1`，清空 `key 75` / `key 626`；
  - `key 6` (`targets`) = `("<base>_buildsite", "<base>_buildsite_real")`（无 `_real` 的单阶段奖励建筑 `bioenergy_power_plant` 为单目标 `("bioenergy_power_plant",)`）；
  - `key 72` (`qtags`) 精简为 `("<base>_place", "building_place")`，剥离 rev-83782 残留的 `<base>` / `mining_project` / `bioenergy_power_plant_center` 等完工别名，防止未建地基提前触发下游 `key 626` 或成就徽章。
- **目标对象（`*_buildsite` / `*_buildsite_real` / `*_stage1..N`）**：
  - 保留原版 `key 17`（金币价）与 `key 20`（绿票价）；
  - `*_buildsite` 设目标解锁等级，`*_buildsite_real` 与 `*_stage1..N` 设 `level = 28`（保证绿票提前开建后可立即正常升级至后续阶段）；
  - 建筑前置统一写入 `key 626`（CNF 合取范式：外层 `627` 为 `AND`，内层 `629` 为 `OR`），每个建筑前置必须列出该建筑的全部完工阶段（如 `stage1..stage3` 或 `stage1..stage4`），因部分建筑高阶段 `key 72` 仅携带 `stage1_complete` 而不携带 `stage1`；不向目标工地注入 `key 75` 或 `key 10436`；
  - 关联 `key 621`（`drop_actions` 共享规则组）且仅归属 Room 1 的规则组，其等级上限同步对齐所属对象实际生效等级。
- **层级与绘图（`city_hierarchy_407.yml`）**：
  - 32 座 `building_place` 自动纳入 `hierarchy.building_place` 并从 `auto_creatable_building_place` / `moutain_decor_base` 中移除；
  - `drawing.auto_build_place_room_1` 仅保留 `*_place`，主动过滤这 32 座的 `*_back`；
  - 从 `<base>_back` 复制原版 `*_place` 多层 `complex_objects`（含 `bg` / `road` / `forest` / `anim` 子层）到 `<base>_place`；同款双点位复用原尺寸对齐贴图（`mining_oil_station2_place` 复用 `mining_oil_station1_back` / `mining_oil_station1_place_v1`，`water_well2_place` 设 `image = "water_well1_place"`）。

## 3. 逐建筑解锁与分类总表

### 3.1 原材料工业园区（11 座，`building_place`，Lv.28–40）

| 解锁等级 | 建筑 ID | 中文名 | 产出资源 | 金币 / 绿票 | `key 626` 建筑前置（金币与绿票均保留） |
| --- | --- | --- | --- | --- | --- |
| 28 | `mining_wood_station` | 木材切割园区 | `wood_res` | 50,000 / 1 | `mining_train_works_stage1..4` |
| 30 | `mining_ore_station` | 铁矿工业中心 | `ore_res` | 270,000 / 1 | `mining_quarry_stage3..7` |
| 30 | `mining_coal_station` | 煤炭工业中心 | `coal_res` | 260,000 / 1 | `mining_quarry_stage3..7` |
| 32 | `mining_oil_station1` | 石油工业园区 1 | `oil_res` | 325,000 / 1 | `mining_train_works_stage1..4` |
| 32 | `mining_oil_station2` | 石油工业园区 2 | `oil_res` | 325,000 / 1 | `mining_train_works_stage1..4` |
| 32 | `mining_gas_station` | 天然气生产园区 | `gas_res` | 320,000 / 1 | `mining_train_works_stage1..4` |
| 34 | `mining_silicon_station` | 硅工业园区 | `silicon_res` | 340,000 / 1 | `mining_train_works_stage1..4` |
| 34 | `mining_gold_station` | 金矿园区 | `gold_res` | 315,000 / 1 | `mining_train_works_stage1..4` |
| 36 | `mining_diamonds_station` | 钻石矿工业中心 | `diamonds_res` | 260,000 / 1 | `mining_quarry_stage7` |
| 38 | `mining_platinum_station` | 白金矿园区 | `platinum_res` | 330,000 / 1 | `mining_train_works_stage1..4` |
| 40 | `mining_uranus_station` | 铀工业园区 | `uranus_res` | 320,000 / 1 | `mining_train_works_stage1..4` |

### 3.2 加工厂（11 座，`building_place`，依合同配方自然解锁）

| 解锁等级 | 建筑 ID | 中文名 | 合同输入 → 产出 | 金币 / 绿票 | `key 626` AND 建筑前置（均匹配 `stage1..3`） |
| --- | --- | --- | --- | --- | --- |
| 28 | `woodworking_plant` | 木材加工厂 | `wood_res` → `timber_res` | 100,000 / 3 | `mining_wood_station` |
| 28 | `pulp_paper_mill` | 造纸厂 | `wood_res` → `paper_res` | 50,000 / 3 | `mining_wood_station` |
| 30 | `graphite_plant` | 石墨厂 | `coal_res` → `graphite_res` | 80,000 / 3 | `mining_coal_station` |
| 30 | `steel_plant` | 炼钢厂 | `coal_res + ore_res` → `steel_res` | 200,000 / 3 | `mining_coal_station` **AND** `mining_ore_station` |
| 32 | `lng_plant` | 液化天然气厂 | `gas_res + ore_res` → `liquefied_gas_res` | 200,000 / 3 | `mining_gas_station` **AND** `mining_ore_station` |
| 34 | `microfabrication_plant` | 微芯片厂 | `gold_res + silicon_res` → `chips_res` | 350,000 / 3 | `mining_gold_station` **AND** `mining_silicon_station` |
| 36 | `jewelry_factory` | 珠宝厂 | `diamonds_res + gold_res` → `jewelry_res` | 450,000 / 3 | `mining_diamonds_station` **AND** `mining_gold_station` |
| 38 | `catalysts_plant` | 催化剂厂 | `gas_res + platinum_res` → `catalysts_res` | 250,000 / 3 | `mining_gas_station` **AND** `mining_platinum_station` |
| 38 | `fiber_plant` | 光纤厂 | `platinum_res + silicon_res` → `optical_fiber_res` | 300,000 / 3 | `mining_platinum_station` **AND** `mining_silicon_station` |
| 40 | `uranium_enrichment_plant` | 铀浓缩厂 | `uranus_res` → `fuel_pellets_res` | 400,000 / 3 | `mining_uranus_station` |
| 40 | `high_tech_plant` | 高科技工厂 | `chips_res` → `microchips_res`；`fuel_pellets_res` → `nuclear_fuel_res` | 500,000 / 3 | `microfabrication_plant` **AND** `uranium_enrichment_plant` |

### 3.3 独立基建与奖励建筑（10 座转为 `building_place`）

| 解锁等级 | 建筑 ID | 中文名 | 金币 / 绿票 | `key 626` 建筑前置 | 说明 |
| --- | --- | --- | --- | --- | --- |
| 28 | `industrial_complex_port` | 贸易港口 | 50,000 / 3 | `mining_train_works_stage1..4` | 解绑原 `woodworking_plant` 串行卡点 |
| 28 | `bridge_kutang` | 库塘桥 | 110,000 / 1 | `mining_train_works_stage1..4` | 独立桥梁 |
| 28 | `bridge_mont_blanc` | 勃朗峰桥 | 120,000 / 1 | `mining_train_works_stage1..4` | 独立桥梁 |
| 28 | `mining_tunnel1` | 矿区隧道 1 | 60,000 / 1 | `mining_train_works_stage1..4` | 隧道入口 |
| 28 | `mining_tunnel2` | 矿区隧道 2 | 60,000 / 1 | `mining_tunnel1` | 保留原版串联 |
| 28 | `bridge_diamir` | 迪亚米尔桥 | 120,000 / 1 | `mining_tunnel2` **OR** `bridge_everest` | 保留原版拓扑前置 |
| 28 | `bridge_everest` | 珠峰桥 | 120,000 / 1 | `bridge_kutang` **OR** `bridge_mont_blanc` **OR** `bridge_diamir` | 保留原版拓扑前置 |
| 28 | `water_well1` | 水井 1 | 180,000 / 1 | `mining_train_works_stage1..4` | 供水基建 |
| 28 | `water_well2` | 水井 2 | 180,000 / 1 | `mining_train_works_stage1..4` | 复用 `water_well1_place` 贴图 |
| 28 | `bioenergy_power_plant` | 生物能源电厂 | 200,000 / 无 | `woodworking_plant_stage1..3` **AND** `pulp_paper_mill_stage1..3` | 闭环原缺失 `bioenergy_power_plant_unlock` 与徽章 `10076236` |

### 3.4 保持 `auto_creatable_building_place`（10 座，保留各自现有 `*_back`）

- **开局三件套**：`mining_logistics_center`（无前置）→ `mining_warehouse`（`mining_logistics_center_stage1..3`）→ `mining_train_works`（`mining_warehouse_stage1..3`）。
- **开采矿山**：`mining_quarry` 前置由 `pulp_paper_mill_stage1` 提前至 `mining_train_works_stage1..4`，开局三件套完工后即自动刷出，解锁矿山深度链（`stage3` 开铁/煤中心，`stage7` 开钻石中心）。
- **附属开采设备（6 座）**：`ore_mining_equipment`、`coal_mining_equipment`、`diamond_mining_equipment`、`oil_platform1`、`oil_platform2`、`platinum_excavator` 各自随对应原材料工业园区达到 `stage1..3` 自动刷出（其中 `platinum_excavator` 替换原不可达的 `platinum_excavator_unlock`）。

### 3.5 不变项（16 座）

- `solar_thermal_power_plant1` / `solar_thermal_power_plant2`（原版即 `building_place`，Lv.45）；
- 14 座 2021 资料片地标（`gemological_committee` 等 7 座晶体能量地标、`artificial_intelligece_academy` 等 7 座工业机器人化地标，已由 `10082281..10082292` 与 `10085021..10085032` 闭环）。

### 3.6 工业园区全预建铁轨契约（对齐主城区 `type: "fake"` 模式）

rev-83782 的 `city_options.yml` 在引入后期 `mining_road1..25` 道路壳时，把 24 段 2018 车站／道岔连接轨（含 `[124, 30]` 的 `free_railroad_turn1` 与 `[119..121, -3]`）注释并替换为 22 个 `type: "building"` 占位节点；同时 `railroad_turn22`、`mining_crossing_buildsite` 等节点写死 `require: "mining_logistics_center_stage1"`／`"mining_train_works_stage1"`，建筑升级到 `stage2+` 后直接隐藏且截断路线。4.07 引擎 `is_railroad_with_tags_complete`（`0x013386e4`）逐格检查带路线 `tags` 的地块对象存在且 `railroad_complete`（ABBA2 `key 11080`）为 `true`。

为消除断轨、缺道岔与逐格铺轨卡点，Room 1 铁轨采用与 Room 0 主城客运铁轨（`*railroad_template_7/8/9`）一致的**全预建模式**：

1. **全网直线轨、道岔与道口改为 `type: "fake"`**：
   - `railroad_templates` 中的 `*free_railroad_template16..21`（`free_railroad56..61`，`key 11080 = true`）与 `*free_railroad19..24`（`free_railroad62..67`）统一启用 `feature: train_transport` 与 `type: "fake"`；
   - `railroad -> "1" -> map` 中全部直线轨保留 `*free_railroad_template16..21`（`22/23` 归一至 `17`），`mining_crossing_buildsite` 替换为已完工 `mining_crossing`（`key 11080 = true`），所有 `railroad_turn*`、`free_railroad_turn1`、`railway_crossing1/5`、`mining_crossing/2`、`dead_end_railroad*` 统一置为 `type: "fake"` 并移除已失效的 `require:`（同时保留所有路线 `tags:` 供 `is_railroad_with_tags_complete` 判定连通）；
   - 全部 12 座车站、4 座桥梁、2 座隧道与加工厂保留 `type: "building"`，列车开行仍以两端车站及沿途桥梁／隧道已完工为门槛。
2. **还原 23 处 `mining_road` 缺口与缺失道岔**：
   - 22 个已禁用 `mining_road` 的 `type: "building"` 占位节点按原走向还原为 `type: "fake"` 直线轨（保留其 `prev_pos`/`next_pos`/`tags`），并恢复全部不与真实建筑占地冲突的 2018 被注释轨段（含 `[119..121, -3]`、`[124, 2..4]`、`[124, 29]`、`[124, 30]` `free_railroad_turn1`、`[124, 35]`、`[124, 53..56]`、`[122, 41]` 等）；
   - 跳过已由建筑自身贴图绘制且位于其占地内的 `pulp_paper_mill` `[118..121, 41]`、`high_tech_plant` `[32..34, 125]`、`# mining_warehouse` `[127, -11]` 及重复格 `[123, 140]`，避免与工厂占地或 `railroad_complete = false` 冲突。
3. **道岔贴图与高阶标签兜底（`city_items_2_407.bin`）**：
   - 修复 `railroad_turn21` / `railroad_turn23` 指向不存在贴图 `railroad_turn24` 的缺陷，重绑至 `railroad_turn21_new`（四向道岔，对齐 `[114, 95]`），并修复 `railroad_turn32` / `railroad_turn33` 指向 `railroad_turn32` / `railroad_turn33`；
   - 为 `mining_train_works_stage2..4` 补回 `mining_train_works_stage1` 标签、为 `mining_logistics_center_stage2..3` 补回 `mining_logistics_center_stage1` 标签。
4. **旧档无感迁移（`repository.py`）**：
   - 通过 `applied_migrations` 一次性幂等键 `room1_prebuilt_railroads_v1`，在旧档打开会话时自动清理 Room 1 中已被 `type: "fake"` 取代的逐格轨道/道岔/道口 DB 记录（`mining_railroad_buildsite16..23`、`mining_railroad16..23`、`mining_crossing*`、`railroad_turn15..30`、`free_railroad_turn1`、`railway_crossing1/5`、`free_railroad56..67`），不触动车站、仓库、桥梁、隧道、工厂、列车路线及 Room 0 任何对象。

## 4. 验收门禁

1. **静态一致性**：
   - `building_place` 集合（32 座）在 `auto_build_place_room_1` 中仅含 `*_place` 不含 `*_back`，且每个 `*_place` 在 `city_hierarchy_407.yml` 或 `textures_2_png.plist` 中均可解析至真实贴图，无 `*_back` 残留；
   - 全部 58 座固定地标沿真实 `create` / `upgrade` 顺序逐步可达（无循环依赖、无未决 `*_unlock` 死锁），二次适配幂等；
   - Room 1 `city_options_407.yml` 铁轨图零 `mining_road` 占位节点、零悬空 `prev_pos`/`next_pos`/`third_pos`、零逐格 `mining_railroad_buildsite`／`mining_crossing_buildsite`、全部道岔与道口贴图在 `textures_2_png.plist` 与本地缓存可解析且二次适配幂等。
2. **隔离 API 28 实机复验**：
   - 玩家 Lv.53 隔离副本：验证 `mining_quarry` 自动刷出可点、未建原材料中心（如 `mining_coal_station_place`）与加工厂（如 `steel_plant_place` / `pulp_paper_mill_place`）点击必弹原生金币/绿票建造窗、缺少前置时卡片准确显示上锁、单对象渲染无叠影且冷启动状态保持；验证物流中心—仓库—铁路车库—木材站及 `railroad_turn22` / `free_railroad_turn1` / `railroad_turn23` 连续成轨、旧档遗留工地自动清理，并在原生列车路线界面实测木材站连通开行与冷启动落盘；
   - 低等级隔离验证（如 Lv.29）：验证高于当前等级的原材料中心（如 Lv.30+）金币卡显示等级锁、绿票卡允许提前解等级但保留建筑前置。
