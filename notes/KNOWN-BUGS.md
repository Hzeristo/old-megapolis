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

- **附属物扫描。** [`0007` 两项候选](../rebuild/native_layer/patches/README.md#candidates)已有局部验证，定时完工、地标级联及同房间增量更新的覆盖范围仍待核对。
- **#1 铁路后续任务。** 正式档已完成 `73006`、`73007` 并接取 `73008`，余下任务待验收。网关已接入铁路收藏的列车产率和车站产率上限加成。正式档副本重放釜山站冷启动后的收取请求，足额入账 950 名乘客和 19,002 金币。rev 117 首次重启曾在登录前崩溃，重试恢复，复现条件待查。[釜山收取请求](../rebuild/local_service/data/gateway-requests.jsonl#L35185) · [重试日志](../rebuild/local_service/data/scratch-train-c2ba0de5/rev117-reload-retry-client.log)
- **#4 家具厂合同玩法与年代。** 物品表保留 `contracts`。核查 4.07 实机能否按合同开工和结算，再与 2018–2019 配置对照，确认是否混入 rev-83782 生产逻辑。
- **#9 救援船驶离动画。** 船位清空、冷启动后原位仍空已验收。完整驶离动画待确认。[离场请求](../rebuild/local_service/data/scratch-ship-9/final-requests.jsonl)
- **旧档外区起点。** 未进入（`seeded=0`）的 Room 2 和 Room 5 仍可能保留旧的 9×9 起点 `(41,43)`、`(50,40)`，配置值为 `(41,41)`、`(50,41)`。待验证在首次进入前校准。
- **启动读取断言。** #6 隔离档多次启动记录各 281 条 `storage_read_stl_t` 断言，原因和影响待查。[启动日志](../rebuild/local_service/data/scratch-force-4b31/control2_sync.log)

## 已修复

| 问题 | 修复与验收 |
| --- | --- |
| #1 铁路任务、购车、改线、升级及釜山客流 | rev 115–121。旧档补齐父活动 `73000`，中央站购车、改线和列车升级均落盘。国际站升至阶段 2 后容量为 16,500。釜山站实收 3 名乘客和 72 金币，冷启动保留路线、库存和任务进度。[购车](../rebuild/local_service/data/scratch-train-c2ba0de5/rev115-fresh-requests.jsonl) · [国际站](../rebuild/local_service/data/scratch-train-c2ba0de5/international-requests.jsonl) · [客流重载](../rebuild/local_service/data/scratch-busan-1/verified-reload-client.log) |
| #2 道路枢纽与北扩立交出口 | rev 113–114。恢复路网连接和绘制，旧档自动补齐入口，可编辑道路重启后无重复。[回归测试](../rebuild/local_service/tests/test_legacy_sync.py) |
| #3 环路地基施工入口 | 零收入地基停止累计金币，旧档清理误存收款状态。拿非利国际贸易中心实机提交材料后升至 `2/4`，重启保留阶段和余额。[回归测试](../rebuild/local_service/tests/test_legacy_sync.py) |
| #4 涂装车间贴图 | rev 112。施工和完工阶段实机确认主图、松树林和道路均显示。[绘制配置](../rebuild/local_service/src/megapolis_local_service/content/classic_407_room0_overlay.json) |
| #5 比耶别墅人口收割 | 两座 `villa_be` 实机各收取 1,800 人口和 100 经验，重启保留人口和冷却。[冷启动日志](../rebuild/local_service/data/scratch-villa-5/native-reload.log) |
| #8 沙滩后期游艇与船坞 | rev 118、124 移除 `lost_world_yacht_open_place` 和 `new_year2023_quay_day`，实机确认两者消失。2013 年的 `marine_station` 和白色游艇保留。[沙滩实机](../rebuild/local_service/data/scratch-lighthouse-9/coast-west-124-small.jpg) · [历史更新](https://sqmegapolis.fandom.com/wiki/Update/04.09.2013) |
| #9 搁浅船离场及灯塔出库 | rev 120 接入 `replace` 命令，结算救援并发放灯塔。更新后的客户端单击「应用」将一座 `mayak` 放到 `(68,17)`，重载位置一致。[客户端补丁](../rebuild/native_layer/patches/0003-fixed-lighthouse-barn-placement.json) · [冷启动日志](../rebuild/local_service/data/scratch-lighthouse-fixed-ui/release-reloaded.log) |
| 仓库材料「应用」无工地选择 | rev 122。实机确认材料可选择适用工地，提交后库存和施工进度均落盘。[请求记录](../rebuild/local_service/data/scratch-barn-use/rev122-requests.jsonl) |
| 布斯弗拉戈公寓收款及冷却回滚 | 旧档恢复可收款状态。实机含税入账 220 金币和 10 经验，重启保留余额与冷却。[冷启动日志](../rebuild/local_service/data/scratch-buce-flago/reloaded-client.log) |

<a id="bug-6-plan"></a>

### #6 临时对象引用与后期建筑创建回滚

正式 ID 的[加速扣费](#force-build)另列待处理。

有创建记录的临时 ID 现统一解析，回放验证 39 条同批、3 条跨批引用。隔离实机同批建桥、买齐材料并完成任务，冷启动后桥和余额均保留。rev 110–111 屏蔽了触发原生创建失败的后期建筑，重放未新增对象或扣费。[回归测试](../rebuild/local_service/tests/test_object_refs.py) · [屏蔽名单](../rebuild/local_service/src/megapolis_local_service/classic_407.py)
