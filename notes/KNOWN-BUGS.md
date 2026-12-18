# Bug 清单 (`KNOWN-BUGS`)

记录日期：2026-12-16（分支 `codex/native-patch`，基线 `HEAD = f73bbda` + 未提交的 100 单机好友 / 隐藏实验室 / 地块解锁条件接线 `rev 110`，当前 62/62 单测通过）

---

## P0 / 功能缺陷（用户实机验收上报）

### 1. 火车站任务系统失效 & 中央站/国际站交互异常

**rev 121 修复釜山站及主城普通铁路的客流。** 正式档的中央站至釜山站路线已正确保存。旧物品表的车站客流资源及列车产率字段留在 rev-83782 的键位，原生客户端即使显示非零产率也只能累计金币。本地服务同时漏掉了路线沿线车站的计时与收取。适配表恢复 4.07 键位，网关为旧档初始化缺省时间，按实际路线、车型和车站上限累计，并将收取的乘客存入国际站容量对应的资源。

- **实机验收。** 简体中文 4.07 API 28 使用正式档新副本，从 rev 120 自动更新并保留原路线。釜山站从零累计，收取 3 名乘客和 72 金币，客户端请求与网关结算一致。任务 `73003` 的两个计数均为 1，发放 10,000 金币、140 经验及材料，接取 `73004`。冷启动返回相同乘客库存、余额、路线和任务状态。证据见 `scratch-busan-1/verified-requests.jsonl` 和 `verified-reload-client.log`。
- 87 项单测通过，覆盖改线停止累计、国际站容量限制及重复收取。网关目前按基础产率结算，铁路收藏加成及 `73004` 至 `73010` 的完成流程待查。

**rev 117 修复中央站路线按钮和列车升级同步。** `73003` 进行中，原生面板会尝试启动无法加载的铁路引导。主城普通铁路改走原生路线编辑器，`73003` 的两个任务目标和后续任务条件仍保留。车队 XML 按 4.07 的规则同步最后分配的 ID，新车购买后能用客户端计算的 ID 继续升级。升级按实际补齐的材料计费和发放经验，中央站面板也恢复了 4.07 所需的音效函数。

- **API 28 从正式档副本自动更新到 rev 117。** 用既有列车设置中央站至釜山站路线，`73003` 第一项目标写入 `1/1`。保存后可再次打开路线编辑器，也可购买并升级新车。车辆 `2` 从 `train_transport0` 升为 `train_transport1`，客户端和网关均扣 10 绿钞、加 10 经验。第一次重启在登录前出现原生崩溃，重试后路线、车型和余额均保留，路线编辑器可打开。证据见隔离目录的 `rev117-requests.jsonl`、`rev117-client.log`、`rev117-reload-retry-client.log` 及 `route-clean-rev116.db`。

**rev 115 已修复任务入口、中央站购车及国际站升级。** 4.07 会在达到 24 级时启动铁路父活动 `73000`，符合条件的旧档首次加载时自动补齐。已完成的记录与原开始时间保留。同步数据为零车辆的车站提供空车队条目。物品表恢复 4.07 的默认车型、客运资源键及房间资源配置。国际站按当前阶段同步乘客容量。

- **原档全新副本。** 启动前无 `73000`–`73010`。API 28 冷启动后接取 `73035`、完成 `73001` 和 `73002`，共到账 30,000 金币、220 经验及材料，并进入 `73003`。中央站购买 `train_transport0`，设置中央站至釜山站路线后，路线和 `73003` 第一项目标的计数均落盘。冷启动后原列车及路线保留，再购一辆时客户端与网关均扣 30,000 金币、加 100 经验。
- **国际站。** 用已满足 `73003` 门槛的副本单独验收。阶段 1 的既有 1 件材料保留，买齐余料扣 79 绿钞并升至阶段 2。冷启动自动拉取 rev 115 后，同一对象仍为阶段 2，容量 16,500，随后购买 `train_transport7` 扣 30,000 金币并落盘。
- 隔离证据见 `scratch-train-c2ba0de5/` 里的 `rev115-fresh-requests.jsonl`、`international-requests.jsonl` 和 `rev115-requests.jsonl`。车站音效 Lua 异常及教程加载报错仍可见。73004–73010 未逐项实机验收。

- **现象**：
  - 火车站的任务系统完全失效；
  - 中央火车站点击后界面缺少文字、按钮点击无逻辑、无法购买火车；
  - 国际火车站无法正常升级。

#### 2026-12-17 修复前基线（4.07 API 28，rev 114）

**已复现任务入口阻塞。** 31 级玩家档（会话 27，Room 0）有中央站 `8645447 / train_station_stage3`、釜山站 `8645466 / train_station_busan_v2_stage4`、国际站 `8645479 / train_station_global_v2_stage1` 和特大城市联合站 `8645502 / train_station_megapolis_unity_stage3`。铁路成就 73012–73034 共 23 条，活动 73000、子任务 73001–73010、隐藏任务 73035 均缺席，车辆表为空。

- `city_quests_407.yml` 的 `quest73000` 是 24 级铁路活动，目标为完成末任务 73010。73001 和 73035 要求 73000 正在运行。`city_hierarchy_407.yml` 的 `transport.train` 分别绑定区域任务 73003、国际任务 73004。另一条 12114 链引用 `central_station_stage1`，与现档的 `train_station_*` 系列不同。
- **基线，会话 28。** 用 SQLite 在线备份克隆含 WAL 的玩家档，副本的 profile_id 对齐隔离 AVD。世界地图 → 铁路图 → 中央站 →「火车」或点站台加号，都打开 `city_quest_goals_dlg` 的「铁路」页，显示空白目标和 `0 / 73010`。日志读到目标描述为空、计数为末任务 ID。点「开始」关闭面板，网关未收到接取活动或购车命令。
- **对照，会话 29。** 仅在副本补一条 73000 活动记录（active，开始时间取当前时间），重启同一客户端。客户端上报接取 73035、73001，按既有建筑和线路自动完成 73001、73002，收到合计 30,000 金币、220 经验和材料，进入 73003「车票费用」。中央站可打开「内部路线」。这验证了缺少运行中父活动会阻塞入口。原档为何未启动该活动仍待查，不能据此归因于年代差异。
- **购车仍阻塞。** 在 73003 点「购买一辆火车」，面板关闭后重开，价格显示 0，车辆表依旧为空，未收到购车命令。目录中 `train_transport0` 和 `train_transport7` 的 `create_train` 动作均列出 30,000 金币。下一步核对客户端如何选取车型与定价，再按真实请求检查 [transport_ops.py](../rebuild/local_service/src/megapolis_local_service/handlers/transport_ops.py)。日志还记录了教程加载错误和车站音效 Lua 异常，因果关系待验证。
- **国际站升级待复现。** 原档会话 27 的 #42 创建国际站，#45 成功提交一件 `elektrotehichesky_concrete`，未见该站买齐材料请求。目录有 `train_station_global_v2_stage1 → train_station_global_v2_stage2`，需分别核验材料入口、升级和重载。

本机隔离证据保存在 `rebuild/local_service/data/scratch-train-c2ba0de5/`（Git 忽略）。基线见 `fleet.png`、`slot.log`，对照见 `seeded.png`、`seeded.log`，购车见 `postbuy.png`、`next.log`。续查用 `player.db` 和 `player-requests.jsonl`，其中的 73000 为实验注入。

### 4. 家具厂贴图丢失 & 玩法疑似仍为 2026 生产逻辑而非 2018–2019 合同制
- **rev 112 已修复涂装车间贴图**。API 28 隔离档确认施工和完工阶段均显示主图、松树林和道路，日志记录对应 PNG 加载成功。物品目录保留原有 `contracts`，合同实机流程与年代归属另查。
- **现象**：
  - 家具厂地图贴图丢失；
  - 高度怀疑玩法仍沿用 2026（`rev-83782`）生产家居逻辑，而非 2018–2019 原版合同制逻辑。
- **排查线索**：
  - 检查 `drawings.yml` / `textures_2_png.plist` 中家具厂各阶段贴图名及 `skins:` 解包状态（注意别破坏此前已恢复的松树林/道路子层）；
  - 检查 `city_items_2_407.bin` 中家具厂对象的类定义、`contracts` 字段及 4.07 经典合同表，将 2026 生产工坊逻辑还原为 2018–2019 合同制。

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

---

## 顺带记录的轻微残留

- **旧存档未进入外区初始起点校准**：`megapolis-live-verify.db` 中尚未进入（`seeded=0`）的 Room 2（旅游岛）和 Room 5（落基山脉）仍保留旧的初始 `9×9` 起点 `(41, 43)` / `(50, 40)`（官方 `rooms_coordinates` 为 `(41, 41)` / `(50, 41)`，差 1–2 格）；可在 `reconcile_room_zone_unlocks` 中对 `seeded=0` 且 `width == 9` 的外区自动校准一次。

---

## 已修复

### 布斯弗拉戈公寓收款及冷却回滚

- 正式档的公寓 `8645524` 已从仓库放置并移动至 `(43,54)`。旧网关把 `leisure_set_item_base` 的完工状态写为 `2`，四条原生收款请求均因状态不符被拒。网关现在沿用商业建筑的收款周期，载入旧档时恢复受影响建筑的可收款状态，并按城市税率结算收入。
- **验收。** 简体中文 4.07 API 28 使用正式档副本，原公寓实机收款入账 220 金币和 10 经验。冷启动同步仍返回 `(43,54)`、收款后的余额和 5 小时冷却的剩余时间。89 项单测通过，覆盖仓库放置、完工、旧档修复、重复请求和冷却到期。证据见 `scratch-buce-flago/native-requests.jsonl`、`reloaded-client.log` 和 `native.db`。

### 仓库可用材料点击「应用」后没有打开工地选择

- **rev 122 已修复。** rev-83782 材料的布尔键 `120` 映射为 4.07 的 `119`。开启时，4.07 把点击转换成仓库无法处理的动作 `4`，日志报 `receive_barn: unprocessed action 4`。静态适配器清除普通和加工材料的该标志，恢复原生「应用材料」面板。
- **验收。** 简体中文 API 28 使用正式档副本。维修梯显示唯一缺料车站，枕木显示多个可选铁路工地，提交后对应工地和库存均写入 SQLite。客户端从 rev 121 自动下载 rev 122 后，喷枪成功提交给国际站 `8645479`。88 项单测通过。证据见 `scratch-barn-use/` 的 `baseline-client.log`、`rev122-requests.jsonl` 和 `barn-rev122-picker-small.jpg`。

### 2. 道路枢纽与北扩立交的出口道路贴图与连接异常

- **rev 114 已修复并通过验收。** 南侧在 rev 113 的 `(20,53)` 基础上补齐 `(20,54)` 至 `(20,58)`，接通匝道与跨河小桥。北扩西侧在物流中心完工后以静态接点 `(16,97)` 形成丁字路口，再以 `(16,98)`、`(16,99)` 两格可编辑道路延伸进地块。
- **验收记录。** 4.07 API 28 加载已跑过 rev 113 的玩家档副本，两处入口自动补齐，修复前后截图确认接通，重启后每格只保存一份。80 项单测通过。
- rev 113 恢复了北扩立交另一出口的扩地路格 `(31,97)` 至 `(39,97)` 和环路枢纽各阶段的多层绘制。API 28 隔离档已确认北扩高架接入完工环路枢纽。

### 3. 环路基础设施建筑地基的施工入口被收款覆盖

- **已修复。** 目录保留显式的零收入上限。零收入地基停止累计和发放金币，旧档同步时只清除误存的收款字段。10 座环路枢纽的 20 个地基定义适用此修复。
- **验收。** API 28 使用玩家档副本，拿非利国际贸易中心直接显示「点击以完成施工」，面板要求 1 张简图与 2 张标准图。从礼物提交简图、用 20 万金币购齐标准图后升到 `2/4`，客户端重启后阶段和余额均保留。81 项单测通过。

### 5. 比耶别墅（`villa_be`）人口生产未正常落盘

- **已修复。** 后端依照 4.07 的继承关系，将 `house_set_item_base` 和 `italian_villa_house_base` 接入住宅收割与生产计时。旧档载入时会补齐已可收割、缺少 `output_fill` 的住宅字段，人口随收割入账。
- **验收。** API 28 客户端加载正式档副本，两座既有别墅 `8645432`、`8645456` 各通过实际点击收割 1,800 人口和 100 经验。总人口由 5,615 增至 9,215。重启后同步返回相同人口，两座别墅仍在 20 小时冷却期。测试覆盖命令重放、冷却期拒绝收割与到期恢复。85 项单测通过。证据见 `scratch-villa-5/native-requests.jsonl`、`native.db` 和 `native-reload.log`。

### 8. 主城区沙滩边出现后期活动游艇

- **rev 118 已修复。** 简体中文 4.07 客户端点选主城沙滩边的棕金色游艇，临时本地化标记确认对象为 `(54,19)` 的 `lost_world_yacht_open_place`，贴图为 `island_yacht_v1.png`。`city_quests.yml` 的「失落世界」活动 `20209550` 记录了 2020-10-01 开始时间，`quests_updates.yml` 的 `20209564` 引用该游艇。4.07 采用的 `drawing.auto_build_place` 将该点位带进主城。
- **验收。** 通过共享的固定点位屏蔽名单处理该类，静态目录的 49,114 条对象记录中仅此条变化。API 28 用同一正式档副本自动从 rev 117 升到 118，使用 `emu_ui.py` 回到沙滩，确认棕金色游艇消失。85 项单测通过。证据位于 `scratch-beach-8/` 的 `label-crop.jpg`、`rev118-left-small.jpg`、`rev118-static.jsonl` 和 `rev118-client.log`。
- **rev 124 移除了沙滩边残留的红绿船坞。** 对象为 `(49,21)` 的 `new_year2023_quay_day`，由 `drawing.auto_build_place` 加载并使用 `new_year2021_quay_day_v1.png`。本次静态目录仅该对象变化。简体中文 API 28 用正式档副本确认游艇和船坞均消失。[沙滩实机](../rebuild/local_service/data/scratch-lighthouse-9/coast-west-124-small.jpg)
- `(24,7)` 的经典游艇船坞 `marine_station` 于 2013-04-09 上线，旁边的白色游艇包含在历史完工图中。 [更新记录](https://sqmegapolis.fandom.com/wiki/Update/04.09.2013) · [2013 年完工图](https://static.wikia.nocookie.net/sqmegapolis/images/2/2d/Marina_L1.png/revision/20190226180958?format=original)

### 9. 搁浅船修好后点击「移走」无效

- **rev 120 已修复。** 4.07 确认拖离时发出 `replace`，对象和目标类都是 `ship_event_stage4`。该操作现在结算救援活动 `20314`，使船只离场，并发放一座灯塔到普通仓库的「建筑物」页。客户端通过不可见的完成标记停止重建原来的施工入口。
- **客户端固定灯塔出库。** rev 124 只修正了落盘，正式档的客户端仍曾提交任意坐标 `(13,97)`。更新后的 4.07 APK 在仓库点一次「应用」便提交 `mayak` 的原生主城区坐标 `(68,17)`，直接退出摆放工具。网关保留点位占用检查、原始朝向和已建灯塔的移动限制。[客户端补丁](../rebuild/native_layer/patches/README.md)
- **验收。** rev 120 的正式档副本确认 `(64,18)` 的搁浅船离场、冷启动后原位仍空。船位同步清空，完整驶离动画仍待核实。更新后的客户端在正式档副本中单击「应用」即提交 `(68,17)`，扣掉一份库存，冷启动返回同一座灯塔。对照的交通大学仍需确认摆放，按所选位置 `(57,45)` 入档。测试覆盖点位被占、重复确认、旧缓存重建及旧档灯塔归位。[离场请求](../rebuild/local_service/data/scratch-ship-9/final-requests.jsonl) · [出库请求](../rebuild/local_service/data/scratch-lighthouse-fixed-ui/requests.jsonl) · [冷启动日志](../rebuild/local_service/data/scratch-lighthouse-fixed-ui/release-reloaded.log)
