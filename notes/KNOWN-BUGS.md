# 4.07 已知问题与验收

[待处理](#待处理) · [待核验](#待核验) · [已修复](#已修复) · [原生补丁状态](../rebuild/native_layer/patches/README.md)

沿用原问题编号。实机验收使用隔离的 4.07 API 28 存档副本，日志和截图位于本机 Git 忽略的数据目录。[精简前的排查记录](https://github.com/Hzeristo/old-megapolis/blob/d5e1dd08e8f704d0a28306cbac8bc3d08adcc4d4/notes/KNOWN-BUGS.md)

## 待处理

<a id="force-build"></a>

### #6 正式 ID 加速扣费回滚

[临时 ID 引用](#bug-6-plan)已修复。在后期建筑的对照实验中，正式对象 ID 的 `force_build` 未携带 `gold`。客户端扣了 3 和 1 绿钞，网关按缺省值 0 处理，重启后余额回退。下一步用经典建筑复现，核对原生价格、请求及 SQLite 余额。实验中另见本地建造经验重复增加，待复核。[加速处理器](../rebuild/local_service/src/megapolis_local_service/handlers/city_ops.py) · [隔离请求](../rebuild/local_service/data/scratch-force-4b31/requests.jsonl)

### #7 水下隧道跳级，商业岛提前解锁

隔离回放中，首批 30 件材料就能换来完工隧道和新区。先按历史记录核对十级施工链、材料和奖励，再验证新档解锁时机与已完工旧档的兼容性。商业中心的分部门槛、计费和发奖另需实机核验。

<details>
<summary>展开隧道、岛上地标和商业合同的对照证据</summary>

- **已复现。** 用当前物品表及网关目录，在隔离新档回放 4.07 的 #148–152 指令。地基买齐首批 30 件材料后直接升为最终对象 `underwater_tunnel_step5_stage2`，存档等级仅为 2，Room 0 随即解锁 `size_x_4`（`52, -6, 13×13`）。客户端紧接着上报扩地与两处地标的创建，均由网关去重。重开存档后，岛和两处地标均保留。[隔离回放](../rebuild/local_service/data/scratch-business-island-7/isolated-legacy-replay.json)
- **施工配置。** rev-83782 源物品表的三个可用地基变体都直指最终对象，且 `step3_stage1` 还绕过 `step3_stage2` 和 `step4_stage1`。4.07 适配只恢复了地基材料，保留了这些跳转。2018 年记录为 10 级施工、合计 375 件材料，完工后开放 13×13 商业岛。待恢复完整阶段链及各级材料、奖励，并验证已有完工档和新档的解锁行为。[2018 年隧道记录](https://sqmegapolis.fandom.com/wiki/Underwater_Tunnel?oldid=95026) · [历史扩地记录](https://sqmegapolis.fandom.com/wiki/Expansions?oldid=93457)
- **地标实录。** 2021-09-23 发布的玩家录像在 00:38 提示新区已解锁，00:54 首座金融中心还显示「再点一次建造」，岛上已经能辨认出蓝绿环形雕塑和带双圆池的海滨公园。2016 年任务背景图也有这两处造型。2018–2019 年开岛时是否放置这两处，以及当时是否写入独立地图对象，仍待同期实录或冻结配置确认。[2021 解锁瞬间](https://www.youtube.com/watch?v=3a7GP5TUHXA&t=38s) · [购楼前岛面](https://www.youtube.com/watch?v=3a7GP5TUHXA&t=54s) · [2016 造型对照](../rebuild/local_service/data/scratch-business-island-7/layout-comparison.jpg)
- **当前默认生成来源。** 原版 4.07 APK 内有通用 `zone_road_objects` 和 `extra_objects` 键，未找到两处对象名或内置初始地图中的对应 ID。当前客户端的点位（雕塑 `(57,1)`、公园 `(57,4)`）来自 rev-83782 的 `city_options.yml`，网关从提交 `d0c347e` 起按同样的规则落库。[网关规则](../rebuild/local_service/src/megapolis_local_service/models.py) · [接入提交](https://github.com/Hzeristo/old-megapolis/commit/d0c347e)
- **商业中心建造与升级。** Prime、蒙特利尔、温哥华、爱荷华、爱达荷对应 2016 年改版后、2018 年任务记录中的五座中心。当前 4.07 物品表的地块 ID、金币价格、四级升级材料和 60 份合同的时长、单份分部成本及奖励与历史建筑页吻合。隔离网关回放中，五座中心均逐级升至 4 级并在重载后保留。蒙特利尔三级合同的投资中心门槛在历史页标题提示和脚注间有出入，当前物品表允许一级投资中心。[2018 年任务记录](https://sqmegapolis.fandom.com/wiki/Business_Island?oldid=95034) · [蒙特利尔历史页](https://sqmegapolis.fandom.com/wiki/Montreal_Business_Center?oldid=77672#Contracts) · [配置对照](../rebuild/local_service/data/scratch-business-island-7/business-center-config-comparison.json) · [施工回放](../rebuild/local_service/data/scratch-business-island-7/business-center-construction-replay.json)
- **商业合同结算偏差。** 旧资料记录分部门槛及按分部类型和数量计费、发奖，单类最多计五座。当前网关只取首档基础值。隔离回放 Prime 一级短期投资，零分部、有两座财务分析部、有两座财务发展部、两类各两座都能开工，重载后均收取固定的 1,400 金币和 4 经验，开工均只扣 700 金币。当前 4.07 客户端的分部门槛提示和原生开工请求待实机核验。[历史合同表](https://sqmegapolis.fandom.com/wiki/Prime_Finance_Center?oldid=77669#Contracts) · [网关结算](../rebuild/local_service/src/megapolis_local_service/handlers/contract_flight_ops.py) · [合同回放](../rebuild/local_service/data/scratch-business-island-7/business-center-gateway-replay.json)

</details>

<a id="building-classes"></a>

### 商业建筑完工、含税收款与冷却

[rev 122 建筑类核查](BUILDING-CLASS-AUDIT.md)留有 76 条静态候选和 34 条排除项。部分建筑按对象名、父类或版本映射到商业类，网关按目录父类判断时会漏掉。美国银行在 5% 税率下客户端显示 840，网关只入账 800。凤凰音乐厅完工后落库为 `state=2`，首次收款被拒。尚未逐项复验全部候选。

- 用游艇服务站的一期材料面板和完工阶段做对照，再验凤凰音乐厅最后一件材料及首次收取。
- 用美国银行、泰姬陵、圣诞树核对含税收入、冷启动、冷却到期和第二次收取。
- 用水城综合住宅区、巴洛克风格别墅对照人口冷却，用医院核对无金币产出的公共设施。

## 待核验

- **工业园区固定地标与解锁进度。** 按[工业园区纯建筑体系解锁规格](ROOM1-INDUSTRIAL-PROGRESSION.md)从只读输入独立盘点 58 个 Room 1 固定地标，排除已禁用的后期道路壳、`*_project_place` 扩地别名和单边缺失的 `free_pipe152`，保留 4 个物品表缺失的注释名。rev 141–143 已修复缺登记点位自动恢复、`coal_mining_equipment_stage1` 误绑工地图、`platinum_excavator` 首帧占位、`*_buildsite_real` 分层绘制与共享门槛、`restart_event_building_place` 被 `passive` 屏蔽、`mining_quarry_buildsite` 缺 `mining_quarry1`／`progress=stage1` 覆盖层绑定、`diamond_mining_equipment_back` 误绑采石场挖掘机 `quarry_4_1_anim`、11 张重导出 `*_back` 贴图在 `textures_2_png.plist` 缺失 `key 19` 锚点，以及 12 枚 `industrial_complex_up` 加工业徽章（`10076237..10076248`）引用废弃 `*_project_stage3` 的问题；采石场主楼 `mining_quarry_stage6_new2_v1` 与按 `progress` 切换的 `quarry` 矿坑覆盖层已分离核验。鉴于 rev-83782 源任务表已删除原 2018 引导链（`quest740xx`），rev 145 将 32 个可点选地标（11 座 Lv.28–40 原材料站、11 座按 `*_contract_level1` 配方自动派生前置的加工厂、9 座可点选基建及 `bioenergy_power_plant`）统一为单对象 `building_place`（移除对应 `*_back` 自动加载并复原 `*_place` 多层绘制，绿票 `_real` 遵循规则 A：`level=28` 且保留同款 `key 626` 建筑前置），将 `mining_quarry_place` 前置前移至 `mining_train_works_stage1..4`、将 `platinum_excavator_place` 改接至 `mining_platinum_station_stage1..4`，原孤立的 `bioenergy_power_plant_unlock` 与 `platinum_excavator_unlock` 已闭合；仅余两条 30 级可见 12 步任务链解锁（`processor_quantum_line_unlock` `10082280..10082292` 与 `diamond_electric_generator_unlock` `10085020..10085032`）。隔离 API 28 已分批验证：rev 142–143 实机推进至 `mining_quarry_stage3`、`mining_ore_station_stage1` 触发 `ore_mining_equipment_buildsite` 级联生成与 `*_back` 隐藏，并冷启动复核 `diamond_mining_equipment_back` 与两条任务链首步推进；rev 145 隔离 Lv.53／Lv.29 实机确认 `mining_quarry_buildsite` 进区自动生成且可点开建造面板、已转单对象的 6 处抽样 `*_back` 未加载、`pulp_paper_mill` 金币购入工地并冷启动落盘、`mining_coal_station`／`steel_plant`／`bioenergy_power_plant` 建筑前置双卡上锁，以及 Lv.29 下 `mining_gas_station` 金币 32 级上锁而绿票可购、`mining_coal_station` 因未达矿山阶段双卡仍锁。`ore_mining_equipment` 之后的下游地标与两条 12 步任务链全程待续验。[解锁规格](ROOM1-INDUSTRIAL-PROGRESSION.md) · [绘制审计](../rebuild/local_service/data/scratch-room1-followup/visual_audit.json) · [依赖与任务审计](../rebuild/local_service/data/scratch-room1-followup/dependency_quest_audit.json) · [采矿办公室自动生成与面板](../rebuild/local_service/data/scratch-room1-progression-verify/11c_quarry_build_dlg.png) · [造纸厂购入冷启动](../rebuild/local_service/data/scratch-room1-progression-verify/13_pulp_paper_coldstart.png) · [炼钢厂建筑前置双卡锁](../rebuild/local_service/data/scratch-room1-progression-verify/06_steel_plant_dlg.png) · [Lv.29 气站金币锁绿票开](../rebuild/local_service/data/scratch-room1-progression-verify/14_lv29_gas_station_dlg.png) · [Lv.29 煤站规则 A 双卡锁](../rebuild/local_service/data/scratch-room1-progression-verify/15_lv29_coal_station_dlg.png) · [生物电厂造纸厂前置锁](../rebuild/local_service/data/scratch-room1-progression-verify/10b_bioenergy_dlg.png) · [Lv.53 网关请求](../rebuild/local_service/data/scratch-room1-progression-verify/gateway_lv53.jsonl) · [Lv.29 网关请求](../rebuild/local_service/data/scratch-room1-progression-verify/gateway_lv29.jsonl)

- **工业园区矿业铁路。** 矿站按路线计产和改线结转已做 SQLite 冷启动回归。按[工业园区全预建铁轨契约](ROOM1-INDUSTRIAL-PROGRESSION.md#36-工业园区全预建铁轨契约)，rev 146–147 效仿 Room 0 客运铁路，将 Room 1 全部非建筑轨段、弯道、交叉口与道岔统一转为 `type: "fake"` 预建轨（模板归一 `feature: train_transport`、移除逐格 `require:`、保留全部路网 `tags:` 与 `type: "building"` 站／桥／隧道节点）：22 处被禁用的 `mining_road` 占位符改为 `type: "fake"` 直轨，解除 69 处无重叠的 2018 原版铁轨与交叉口注释（含 `(119..121,-3)`、`(124,2..4)`、`(124,29)`、`(124,30)` `free_railroad_turn1` 及 `third_pos: [128,31]`、`(124,35)`、`(124,53..56)`，保留 `pulp_paper_mill` 与 `high_tech_plant` 建筑内自绘轨注释），修正 6 处断链使全图 0 悬空连接、12 座车站两两连通；物品表同步修正 `railroad_turn21`/`23` 贴图为 `railroad_turn21_new`、`railroad_turn32`/`33` 映射、补齐 `mining_train_works_stage2..4` 与 `mining_logistics_center_stage2..3` 阶段标签，并将 `railroad_turn15..21`、`23..30` 父类提升为 `new_free_railroad`（消除 `type: "fake"` 弯道虚线框占位）；网关会话初始化幂等迁移 `room1_prebuilt_railroads_v1` 自动清理旧档遗留的逐格铁轨行而不触碰车站、工厂、列车或 Room 0。隔离 API 28 玩家档副本（rev 146–147）实机确认：中央物流办公室经 `(119..122,-3)`、`railroad_turn22` `(124,-2)`、仓库、铁路车库、`railway_crossing1`、`free_railroad_turn1` `(124,30)`、`mining_crossing`、`railroad_turn20` `(124,42)` 到隧道口无缝连通，零新工地刷出；`railroad_turn20`、`railroad_turn23` `(114,95)` 十字大交汇与 `railroad_turn19` `(81,-3)` 均无虚线框；物流办公室建线界面绿线直通木材站，已添站发车（`1/7 运输中`）并冷启动落盘。此前隔离 API 28 已用原生收取请求实收 30 矿石和 19,200 金币（初始矿站库存来自验收档），货运港实扣 1 矿石并冷启动收取 130 金币，中央仓库隔离 HTTP 回放 10 矿石跨区运输与幂等领货。仍待在实机改线后等待自然产出，并在中央仓库原生界面完成装车和到站收取。[全预建铁轨契约](ROOM1-INDUSTRIAL-PROGRESSION.md#36-工业园区全预建铁轨契约) · [核心三件与转弯全通](../rebuild/local_service/data/scratch-room1-railroad-diag/01_core_logistics_warehouse_garage.png) · [车库至木材站交叉口](../rebuild/local_service/data/scratch-room1-railroad-diag/02_garage_crossing_turn1_wood.png) · [木材站已接轨建线](../rebuild/local_service/data/scratch-room1-railroad-diag/05d_wood_added_to_route.png) · [造纸厂与turn20](../rebuild/local_service/data/scratch-room1-railroad-diag/06_rev147_pulp_paper_turn20.png) · [turn23四向大交汇](../rebuild/local_service/data/scratch-room1-railroad-diag/07_rev147_turn23_grand_union.png) · [turn19矿石站枢纽](../rebuild/local_service/data/scratch-room1-railroad-diag/08_rev147_turn19_ore_junction.png) · [冷启动列车持久化](../rebuild/local_service/data/scratch-room1-railroad-diag/09_rev147_coldstart_train_route.png) · [rev 147 网关请求](../rebuild/local_service/data/scratch-room1-railroad-diag/gateway_rev147.jsonl) · [矿站请求](../rebuild/local_service/data/scratch-mining-railway/device.jsonl#L269) · [港口装货](../rebuild/local_service/data/scratch-mining-railway/port-ore.jpg) · [跨区回放](../rebuild/local_service/data/scratch-mining-railway/transit-http.json)

- **#3 环路施工顺序。** `beltway_greip_bridge` 两种地基在后期源表和当前适配表里均直升 `stage2`。旧版是否应经过 `stage1` 待同期材料或任务记录确认。[逐对象审计](../rebuild/local_service/data/scratch-beltway-render-audit/rev135-render-audit.json)
- **附属物扫描。** [`0007` 的等级短路和房间过滤](../rebuild/native_layer/patches/README.md#candidates)已接入默认包。同房间增量执行暂停开发。定时完工样例未触发该补丁覆盖的调用路径，地标样例只覆盖进图时生成工地，完工后的级联仍缺少此签名包的直接对照。
- **#1 铁路后续任务。** 正式档已完成 `73006`、`73007` 并接取 `73008`，余下任务待验收。网关已接入铁路收藏的列车产率和车站产率上限加成。正式档副本重放釜山站冷启动后的收取请求，足额入账 950 名乘客和 19,002 金币。rev 117 首次重启曾在登录前崩溃，重试恢复，复现条件待查。[釜山收取请求](../rebuild/local_service/data/gateway-requests.jsonl#L35185) · [重试日志](../rebuild/local_service/data/scratch-train-c2ba0de5/rev117-reload-retry-client.log)
- **#4 家具厂合同玩法与年代。** 物品表保留 `contracts`。核查 4.07 实机能否按合同开工和结算，再与 2018–2019 配置对照，确认是否混入 rev-83782 生产逻辑。
- **#9 救援船驶离动画。** 船位清空、冷启动后原位仍空已验收。完整驶离动画待确认。[离场请求](../rebuild/local_service/data/scratch-ship-9/final-requests.jsonl)
- **旧档外区起点。** 未进入（`seeded=0`）的 Room 2 和 Room 5 仍可能保留旧的 9×9 起点 `(41,43)`、`(50,40)`，配置值为 `(41,41)`、`(50,41)`。待验证在首次进入前校准。
- **启动读取断言。** #6 隔离档多次启动记录各 281 条 `storage_read_stl_t` 断言，原因和影响待查。[启动日志](../rebuild/local_service/data/scratch-force-4b31/control2_sync.log)

## 已修复

- **工业园区资源仓库与木材站。** rev 138 恢复仓库工地原始的 2,000 容量，完工后按阶段派生 3,000、4,000、5,000，并把容量和物品列表绑定到 4.07 仓库面板。隔离 API 28 从已投简图的快照完成三次原生升级，三期复验前在隔离档补了一座供水塔。冷启动后仓库显示测试用的 37 矿石和 5,000 容量。铁路车库施工完成后，木材站曾被共享动作中的 45 级门槛拒绝。适配后门槛与工地的 28 级一致，原档冷启动进区自动创建木材站并落库。[显式零容量对照](../rebuild/local_service/data/scratch-room1-repair-eea2b5f0/zero-client.log#L189) · [仓库一期和车库请求](../rebuild/local_service/data/scratch-room1-repair-eea2b5f0/candidate-requests.jsonl#L329) · [仓库面板](../rebuild/local_service/data/scratch-room1-repair-eea2b5f0/ui138-warehouse-37-of-5000.jpg) · [木材站被拒日志](../rebuild/local_service/data/scratch-room1-repair-eea2b5f0/ui138-after-works.log#L4359) · [木材站创建请求](../rebuild/local_service/data/scratch-room1-repair-eea2b5f0/ui138-full-requests.jsonl#L108)

<a id="beltway-drawings"></a>

| 问题 | 修复与验收 |
| --- | --- |
| #3 经典环路地标的阶段贴图 | rev 136。补齐 37 组地标的 162 个经典地块、地基和阶段对象。其中 157 个复用已有分层绘制，另 5 个引用对应的单张贴图。全量核对静态贴图和 136 个动画引用。API 28 在隔离存档中抽验 `beltway_guron` 完工桥身、水城综合住宅区完工阶段，下载日志同时确认 `beltway_tiflops` 工地图和悬索桥出口完工图加载。回退层级留在同一实验目录。[rev 135 逐对象审计](../rebuild/local_service/data/scratch-beltway-render-audit/rev135-render-audit.json) · [隔离下载日志](../rebuild/local_service/data/scratch-beltway-render-audit/rev136-client.log#L4868) · [rev 135 层级备份](../rebuild/local_service/data/scratch-beltway-render-audit/city_hierarchy.135.yml) |
| #3 赫利空各阶段贴图缺失，点「开始」误报低地未解锁 | rev 135 和原生补丁 `0008`。恢复经典工地与三个升级阶段的分层绘制，环路地图回用 4.07 自带脚本。API 28 在玩家档副本上从地基逐级升到 `4/4`，冷启动复核阶段、余额和 `11×11` 低地。点「开始」成功前往低地，移除低地边界和已完工立交桥的对照档仍提示建造立交桥。[四期实机](../rebuild/local_service/data/scratch-gelicon/stage-4-of-4-ui.png) · [环路地图](../rebuild/local_service/data/scratch-gelicon/map-fixed.png) · [导航补丁](../rebuild/native_layer/patches/0008-lowland-bounds.json) |
| 市中心信号塔收益气泡夹拼音，文字难读 | rev 133。简中字体包内的 `Code.strings.zh` 将两处「从他们shen s身上得到的奖励」改为「设施加成」。手机和平板布局放大收益标签，使用白字和较深的阴影。API 28 隔离副本用正常启动入口从 rev 132 更新，确认替换字体包、下载并加载 rev 133 布局，手机气泡的两处标签均正常显示。平板布局已检查资源，待实机核验。[修复前](../rebuild/local_service/data/scratch-signal-tower/before.png) · [rev 133](../rebuild/local_service/data/scratch-signal-tower/rev133.png) · [下载日志](../rebuild/local_service/data/scratch-signal-tower/rev133-client.log#L945) |
| 老机场停车场遮住氧气购物中心 | rev 132 发布。停用 `airport_terminal_stage1` 的 `drawing.layer_adjustment: +3`。4.07 API 28 在正式档副本上用 rev 130 复验，购物中心楼体完整，航站楼、停车场和进场道路的接缝连续。恢复 `+3` 的 rev 131 复现遮挡。巴林大厦在两组画面中均完整，原报告中的遮挡待复现。[氧气购物中心对照](../rebuild/local_service/data/scratch-terminal-layer/oxygen-comparison.jpg) · [巴林大厦对照](../rebuild/local_service/data/scratch-terminal-layer/bahrain-comparison.jpg) · [隔离下载日志](../rebuild/local_service/data/scratch-terminal-layer/default-gateway.out) |
| #1 铁路任务、购车、改线、升级及釜山客流 | rev 115–121。旧档补齐父活动 `73000`，中央站购车、改线和列车升级均落盘。国际站升至阶段 2 后容量为 16,500。釜山站实收 3 名乘客和 72 金币，冷启动保留路线、库存和任务进度。[购车](../rebuild/local_service/data/scratch-train-c2ba0de5/rev115-fresh-requests.jsonl) · [国际站](../rebuild/local_service/data/scratch-train-c2ba0de5/international-requests.jsonl) · [客流重载](../rebuild/local_service/data/scratch-busan-1/verified-reload-client.log) |
| #1 国际站发车后回滚 | 网关把单趟乘客消耗再乘以站数，导致 14 站箭头列车按 196,000 名乘客拒绝。修正后，API 28 隔离副本实机发车实扣 14,000 名乘客，写入 6 小时行程。重启网关和客户端后，列车仍在途中、倒计时继续，乘客余额仍为 8,251。[原请求](../rebuild/local_service/data/gateway-requests.jsonl#L47814) · [隔离数据库核对](../rebuild/local_service/data/scratch-international-dispatch/cold.json) · [冷启动截图](../rebuild/local_service/data/scratch-international-dispatch/cold-fleet.jpg) |
| #2 道路枢纽与北扩立交出口 | rev 113–114。恢复路网连接和绘制，旧档自动补齐入口，可编辑道路重启后无重复。[回归测试](../rebuild/local_service/tests/test_legacy_sync.py) |
| #3 环路地基施工入口 | 零收入地基停止累计金币，旧档清理误存收款状态。拿非利国际贸易中心实机提交材料后升至 `2/4`，重启保留阶段和余额。[回归测试](../rebuild/local_service/tests/test_legacy_sync.py) |
| #4 涂装车间贴图 | rev 112。施工和完工阶段实机确认主图、松树林和道路均显示。[绘制配置](../rebuild/local_service/src/megapolis_local_service/content/classic_407_room0_overlay.json) |
| #5 比耶别墅人口收割 | 两座 `villa_be` 实机各收取 1,800 人口和 100 经验，重启保留人口和冷却。[冷启动日志](../rebuild/local_service/data/scratch-villa-5/native-reload.log) |
| #8 沙滩后期游艇与船坞 | rev 118、124 移除 `lost_world_yacht_open_place` 和 `new_year2023_quay_day`，实机确认两者消失。2013 年的 `marine_station` 和白色游艇保留。[沙滩实机](../rebuild/local_service/data/scratch-lighthouse-9/coast-west-124-small.jpg) · [历史更新](https://sqmegapolis.fandom.com/wiki/Update/04.09.2013) |
| #9 搁浅船离场及灯塔出库 | rev 120 接入 `replace` 命令，结算救援并发放灯塔。更新后的客户端单击「应用」将一座 `mayak` 放到 `(68,17)`，重载位置一致。[客户端补丁](../rebuild/native_layer/patches/0003-fixed-lighthouse-barn-placement.json) · [冷启动日志](../rebuild/local_service/data/scratch-lighthouse-fixed-ui/release-reloaded.log) |
| 仓库材料「应用」无工地选择 | rev 122。实机确认材料可选择适用工地，提交后库存和施工进度均落盘。[请求记录](../rebuild/local_service/data/scratch-barn-use/rev122-requests.jsonl) |
| 巴林大厦、时代广场周边、进化塔、河畔站等建筑收税回退 | 网关启动时读取与客户端相同的层级，按对象名、目录父类和 22480 版本优先级解析 `leisure_buildsite_base`。当前目录中有 1,178 个阶段符合周期收款条件。独立 HTTP 网关用正式档副本回放七座建筑，确认旧档恢复、5% 税率、持久化和冷却到期后的再次收款。仍需材料的时尚屋保持施工状态，纽约时代大厦即时完工和交汇站定时完工均可首次收款。[类映射](BUILDING-CLASS-AUDIT.md#类映射规则) · [修复前回放](../rebuild/local_service/data/scratch-leisure-buildsite-1f75a191/replay.json) · [通用修复回放](../rebuild/local_service/data/scratch-leisure-hierarchy-9dzis1tb/replay.json) |
| 公共汽车站沿用 2020 年迁址，进站路断头 | rev 129。按迁址前主城北缘的方位和现有路网，将站点复原到老机场左侧 `(30,73)`，进站路移到 `(32,70)`。原版物品表的精确格点待证实。API 28 隔离副本确认原工地 ID 和施工状态保留，进站路接上道路枢纽往机场的公路。道路特写取自另一份副本，临时移开两座挡住路口的高楼。[迁址记录](https://web.archive.org/web/20250714154456id_/https://sqmegapolis.fandom.com/wiki/Bus_Station) · [存档副本](../rebuild/local_service/data/scratch-bus-location/bus-player-copy-129.jpg) · [接入口](../rebuild/local_service/data/scratch-bus-location/bus-road-129.jpg) |
| 合同好友加成显示旧金额 | 旧 rev 127 物品表仍用原始每席金币，修正后沿用相同版本导致客户端继续读缓存。正式设备已清理该文件，网关发布 rev 128。API 28 隔离设备从旧缓存升级并读入新表后，商业城「投资运营」4 席各 7,050、显示 75,200 金币，美术馆「组织现代艺术拍卖」10 席各 18,000、显示 300,000 金币。[下载日志](../rebuild/local_service/data/scratch-contract-cache-6fe00e14/gateway.out#L10) · [商业城](../rebuild/local_service/data/scratch-contract-cache-6fe00e14/commerce-contract.jpg) · [美术馆](../rebuild/local_service/data/scratch-contract-cache-6fe00e14/gallery-contract.jpg) |
| IT 产业园区合同好友加成在 rev 138 回退 | rev 138 的客户端物品表使用原始每席 600／400 金币，网关目录仍按 15% 结算。rev 139 恢复 555 份合同的每席加成，适配器单独生成物品表时也执行编译。API 28 隔离档从旧表启动并下载 rev 139，三期园区「发展无屏显示技术」每席 30,450、8 席共收 446,600，「应用在高性能计算上的 IT 项目」每席 17,100、5 席共收 199,500。[下载日志](../rebuild/local_service/data/scratch-it-contract-rev139/rev139-gateway.out#L10) · [无屏显示](../rebuild/local_service/data/scratch-it-contract-rev139/dev-8-seats.png) · [高性能计算](../rebuild/local_service/data/scratch-it-contract-rev139/hpc-5-seats.png) · [结算记录](../rebuild/local_service/data/scratch-it-contract-rev139/ui-settlement.json) |
| 布斯弗拉戈公寓收款及冷却回滚 | 旧档恢复可收款状态。实机含税入账 220 金币和 10 经验，重启保留余额与冷却。[冷启动日志](../rebuild/local_service/data/scratch-buce-flago/reloaded-client.log) |

<a id="bug-6-plan"></a>

### #6 临时对象引用与后期建筑创建回滚

正式 ID 的[加速扣费](#force-build)另列待处理。

有创建记录的临时 ID 现统一解析，回放验证 39 条同批、3 条跨批引用。隔离实机同批建桥、买齐材料并完成任务，冷启动后桥和余额均保留。rev 110–111 屏蔽了触发原生创建失败的后期建筑，重放未新增对象或扣费。[回归测试](../rebuild/local_service/tests/test_object_refs.py) · [屏蔽名单](../rebuild/local_service/src/megapolis_local_service/classic_407.py)
