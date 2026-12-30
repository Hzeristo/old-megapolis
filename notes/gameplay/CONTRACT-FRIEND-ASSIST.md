# 4.07 合同好友协助

核查范围为 4.07.22480、rev 124 原始配置、rev 126 / rev 170 离线实现、正式档的只读副本，以及 API 28 隔离模拟器。`data/` 下的配置、请求和结算快照只在本机保留。

## 合同范围

「一个由分析家组成的团队……」对应 `*ContractInvitationPopupDescription`。这套界面让玩家在合同运行期间邀请邻居，占用本轮合同的协助席位。协助者人数影响结算，合同照常倒计时。[简中文案](../../rebuild/local_service/data/rev83782-test-static-root/iCity/localization/code.zh.strings#L4836)

- **555 项配置齐全。** 适配后的 `city_items_2_407.bin` 有 560 项 `slot_contract_base` 带实质席位配置（`10010` 枚举值 5、`10011` 为 `slots`、`10020` 非空）。其中 555 项在 `contract_request_map` 找到对应邀请，且该邀请在 `city_requests.yml` 解析为 `visit / help_contract`。其中 552 项出现在至少一个建筑阶段的 `contracts` 列表中，涉及 717 个建筑阶段，包含历史活动内容。另三项是股市分析、与国外供应商达成的协议、圣诞舞会，需另查当前客户端的入口。[逐项清单](CONTRACT-FRIEND-ASSIST.tsv) · [合同到邀请映射](../../rebuild/local_service/data/rev83782-test-static-root/city_hierarchy_407.yml#L25357) · [邀请模板](../../rebuild/local_service/data/rev83782-test-static-root/city_requests.yml#L20867)
- **5 项席位配置缺少可用邀请定义。** 公司聚会和绿色能源拍卖会缺少合同到邀请的映射。`excursion_to_historic_fort_new`、安装额外的晶体和拍摄系列历史纪录片三项的映射指向当前请求表没有定义的名称。同一超类还有 12 项没有席位配置，其中包含比赛模板和缺配置的条目。仅按超类或 `visit_` 前缀匹配会把这些情况混入自动接受范围。[逐项清单](CONTRACT-FRIEND-ASSIST.tsv)
- `contract_request_map` 另含旧铁路等条目、5 个普通合同和合成工厂的 `material_slot_contract_base → visit_craft_contract` 通用映射。合成工厂应跟踪材料产出和专用状态，当前的 555 项只统计逐合同配置了金币协助席位的合同。仓库招工、列车乘务和里海酒店 `room_staff` 另走岗位请求。[合同到邀请映射](../../rebuild/local_service/data/rev83782-test-static-root/city_hierarchy_407.yml#L25542) · [合成工厂邀请](../../rebuild/local_service/data/rev83782-test-static-root/city_requests.yml#L21057) · [里海酒店岗位](../../rebuild/local_service/data/rev83782-test-static-root/city_requests.yml#L36834)

正式档 Room 0 已建建筑的目录里有 11 项配置齐全的合同。下表以建筑当前阶段列出的合同为准。开放席位随在场的配套建筑阶段变化。

| 建筑 | 当前阶段配置的合同 |
| --- | --- |
| 人口研究所 `(45,40)` | 综合住宅区的盛大启用仪式、健身马拉松 |
| 物流中心 `(0,83)` | 物流发展计划 |
| IT 产业园区 `(91,93)` | 应用在高性能计算上的 IT 项目、发展无屏显示技术 |
| SPA 水疗度假区 `(78,80)` | 家庭度假、悠闲度假日程、海洋疗法专属服务套餐 |
| 东大门商业中心 `(39,58)` | 商务研讨会 |
| 时代广场上的除夕 `(26,23)` | 除夕聚会、跟随导游参观蜡像馆 |

## 原生协议与隔离验证

[访客、合同拾取与席位结算的反汇编](../../analysis/native-reference/README.md#historical-evidence)

1. **邀请请求。** 已有正式档记录显示，`put` 和 `send_request` 可以在同一个 `/check_and_perform` 批次。比如先启动 `klass=dev_without_screen_displays`，再提交 `name=visit_dev_without_screen_displays`、`item_id=8645484`、`room_id=0` 和逗号分隔的 `friend_ids`。实机「请求」发出了 100 名本地邻居的 ID。网关目前记录 `acked_passthrough`，没有写入协助状态。海洋疗法专属服务套餐也抓到同一流程。[原始 IT 产业园区批次](../../rebuild/local_service/data/gateway-requests.jsonl#L20969) · [SPA 水疗度假区批次](../../rebuild/local_service/data/gateway-requests.jsonl#L21089) · [网关分发](../../rebuild/local_service/src/megapolis_local_service/handlers/__init__.py#L152)
2. **状态字段。** `<country visitors="…">` 属性的值是 JSON，形如 `{"8645484":["900001","900002"]}`。键为实际建筑实例 ID，值为已协助的好友 ID 字符串数组。`libaCity.so` 在完整城市载入 `0x00c6b9ea` 和命令确认合并 `0x00c702fc` 调 `0x01481ea8`，`0x01771af8` 解出字典与数组。原生 `pick` 在 `0x014ee024` 保留 `item_id`，随后在 `0x014ee1b6..0x014ee1d4` 用它查名单并取人数。[客户端离线索引工具](../../rebuild/local_service/tools/re_query.py) · [冷启动 XML 证据](../../rebuild/local_service/data/scratch-contract-assist/cold.log#L2780)
3. **金币与席位。** `libaCity.so` 的 `0x0147518a..0x01475222` 加载 ABBA 席位条件，子解析器在 `0x01474d3a` 用键 `10025` 读取每席加成。当前 `city_items_2_407.bin` 的 `dev_without_screen_displays` 条件为 `it_park_diamond_stage3:8:0:600`，`10025` 键和值在文件偏移 `0x55AE57` 的字节是 `29 27 04 58 02 00 00`。原生 `0x00c99cf0..0x00c99d0e` 结算 `基础金币 + min(已协助人数, 当前开放席位) × 每席金币增量`。`pick` 把这项结果纳入金币发放，并在 `0x014ee93c..0x014ee954` 移除本轮访客记录。普通合同取消也会移除记录，见 `0x014e70d4..0x014e70f0`、`0x014cd648..0x014cd664`。无屏显示合同原始费用为 47,000，时长为 9 小时，基础金币为 203,000。邀请定义另有受邀方奖励 600 金币及 `max_count: 6`，实机合同显示 8 席。多配套建筑合同仍需核对 `0x0147add0` 和 `0x0147ace8` 的分组聚合边界。[无屏显示邀请配置](../../rebuild/local_service/data/rev83782-test-static-root/city_requests.yml#L33368) · [逐项席位配置](CONTRACT-FRIEND-ASSIST.tsv#L146)
4. **隔离 A/B。** 将正式档克隆，把 IT 园区移至镜头内并开启测试合同。基线详情是空席、203,000 金币。冷启动时原生读取 2 名预置好友，显示两个玩家名与 204,200 金币。保持客户端运行，点「请求」，在普通确认回包注入 8 名好友，重开详情看到 207,800 金币与好友名。回包原型验证的是界面和协议，尚未验证持久化处理器、金币到账或其他合同。[基线详情](../../rebuild/local_service/data/scratch-contract-assist/dialog-small.jpg) · [2 名协助者](../../rebuild/local_service/data/scratch-contract-assist/cold-small.jpg) · [8 名协助者](../../rebuild/local_service/data/scratch-contract-assist/accepted-small.jpg) · [邀请请求](../../rebuild/local_service/data/scratch-contract-assist/requests.jsonl#L131) · [确认合并日志](../../rebuild/local_service/data/scratch-contract-assist/merge.log#L3557)

## rev 126 / rev 170 接线与验收

- 适配器为 555 项配置完整的合同导出邀请映射和建筑阶段条件，客户端和网关都用 `基础收款金币 × 15%` 的整数金币值，逐席线性累加。遇到小数时每席向下取整。原生在当前房间按配套建筑的首个任务标签分组，每组取最大席位数再相加。rev 126 让各阶段都带相同的 15% 值，同时让原生金币计算取各组的最高每席值。两个配套建筑可以同时开放席位，每席仍只用一个 15%。rev 170 在同一编译入口同步为静态根目录 `iCity/localization/items.city.{zh,en,ru}.strings` 中这 555 项合同的 `<id>:description` 幂等追加 `[F]/` 前缀（避开 8,192 B 整倍长度缺陷），使合同选择卡片在点选前即可区分好友协助合同与普通合同。[生成器](../../rebuild/local_service/src/megapolis_local_service/contract_assistance.py) · [原生补丁](../../rebuild/native_layer/patches/0004-contract-assistance-bonus.json)
- `put` 启动配置完整的协助合同时（rev 170），服务端按当前房间开放席位自动填入 `SOLO_NPC_ROSTER[:slots]` 并随轻量回包与冷启动 XML 的 `visitors` 同步给客户端；`send_request` 仍保留用于中途补建配套建筑扩容补位（满席重发幂等为空操作），并在原有命令事务内核对房间、建筑实例与运行中的合同。收款、取消和清理都释放席位。合同提前完成会保留名单直到收款。[开工、邀请与收款处理](../../rebuild/local_service/src/megapolis_local_service/handlers/contract_flight_ops.py#L70) · [XML 序列化](../../rebuild/local_service/src/megapolis_local_service/legacy_xml.py#L560)
- **rev 170 配套建筑金币复售（39 项自由陆地件）**：盘点 555 项协助合同的配套建筑后，共有 53 项在离线 4.07 中缺失获取入口（多为历史限时活动奖励建筑、被下架的 `*_items` 项或 `extra` 绿钞项）。适配器保留 13 项固定坐标 / `*_place` 非自由陆地件（A2 4 项、B2 9 项）与视觉重复项 `cipriani_hotel_rome` 暂不放店，将其余 **39 项自由陆地配套建筑**全部以金币补回（保留已有 `cost_buy_game > 0`，否则按 `cost_sell_game × 5` 定价，并移除 `fabulous_winter_palace` 冲突的 `key 20` 绿钞价），且每项均具备有效 4.07 类工厂与 `textures_2_png.plist` + `_v1.png` 贴图：
  - **A1（24 项，宿主自带 `key 117`「建筑物」子商店）**：4.07 宿主「建筑物」页签 `sqc_city_shop::vfunc[27]`（`0x013a8ef0`）同时依赖三处契约——条目自身 `key 81 = 宿主 key 117` + `key 82/10069 = True`、宿主全部 77 个阶段对象的 `key 10050`（`{10051: {10052: name, 10053: 5}}`）白名单、以及 `city_hierarchy_407.yml` 的 `related_names:` 解析表（`0x013f8ca0 -> 0x00c1c518` 读取 `framework + 1568`）。`adapt_city_items_for_407` 补齐 24 项商品属性与 77 处宿主 `key 10050` 白名单，`adapt_city_hierarchy_for_407` 补齐 23 项缺失的 `related_names:` 映射（`space_telescope_comm_center` 已有映射）。
  - **B1（15 项，宿主无 `key 117` 菜单或活动 `extra` 项）**：通过 `key 81` 与 `key 11114` 放回主商店（`leisures/culture` 11 项、`terrains/flower_beds` 4 项）。[适配器映射与注入](../../rebuild/local_service/src/megapolis_local_service/abba_adapter.py#L136) · [审计记录](../../rebuild/local_service/data/scratch-contract-autofill-rev170/unavail_companions_full_audit.json)
- 隔离实机验收：
  - rev 126 验证「发展无屏显示技术」8 席实收 446,600、「应用在高性能计算上的 IT 项目」5 席每席 17,100 实收 199,500、「冬季赛事开幕式」双配套组 4 席每席 930 实收 9,920。[rev 126 结算](../../rebuild/local_service/data/scratch-contract-wire/settlement-evidence.json)
  - rev 170 在隔离 API 28 实机下载 `items.city.zh.strings?rev=170` 后，IT 产业园区合同卡片仅 2 项协助合同带 `[F]/` 前缀，2 项普通合同无前缀；点选 `[F]/发展无屏显示技术` 后直接关掉原生邀请提示弹窗（全程未发 `send_request`），`put` 回包即刻在客户端合并 8 名本地 NPC 与 `446,600` 利润，冷重启后名单保持，加速并收款后 SQLite 实收 `+446,600` 且清空 `visitors`。[rev 170 合同卡片](../../rebuild/local_service/data/scratch-contract-autofill-rev170/it_park_bubble2.png) · [自动满席弹窗](../../rebuild/local_service/data/scratch-contract-autofill-rev170/autofilled_popup.png) · [冷重启弹窗](../../rebuild/local_service/data/scratch-contract-autofill-rev170/cold_popup.png) · [rev 170 结算](../../rebuild/local_service/data/scratch-contract-autofill-rev170/settlement-evidence.json)
  - rev 170 配套建筑复售隔离实机复验：主商店「城市建筑」首页正常显示 B1 项（`飞艇基地 60,000`、`酒廊咖啡厅 100,000`、`被遗弃的宅第 220,000`）；武术中心 `8647799` 的「建筑物」页签正常显示 `和平花园 (265,000)`、`武术博物馆 (470,000)`、`和谐公园 (156,000)`；世茂酒店综合行政大楼 `8647428` 的「建筑物」页签正常显示 `酒店商务学院 (445,000)` 并可直接金币购买放置（`create` 落库 `8648517`、触发原版「酒店商务专家」成就），随后开启 `[F]/酒店商务研讨会` 并用 `X` 关闭邀请提示，即刻解锁并自动填满全部 6 席 NPC（`134,900` 利润 = `71,000 + 6 × 10,650`）。[主商店 B1](../../rebuild/local_service/data/scratch-contract-companion-shop-rev170/shop_leisures_grid.png) · [武术中心子商店](../../rebuild/local_service/data/scratch-contract-companion-shop-rev170/martial_buildings_v3.png) · [世茂子商店](../../rebuild/local_service/data/scratch-contract-companion-shop-rev170/shima_buildings_v3_tab.png) · [买后解锁 6 席满编](../../rebuild/local_service/data/scratch-contract-companion-shop-rev170/shima_6seats_popup.png)
- 单测覆盖开工自动填席、满席重复邀请幂等、中途扩建配套后手动补位、重放、跨房间、取消、重登、收款去重、下一轮释放席位、555 项 `.strings` `[F]/` 前缀与 8,192 B 防护的二遍幂等性，以及 39 项 A1/B1 配套建筑复售、77 处宿主 `key 10050` 白名单与 24 项 `related_names:` 的合成与快照回归。

清单中的「席位条件」为 `10022:10023:10024:10025`，依次记录配套建筑阶段、基础席位配置值、席位额外项的乘数（`0x0147b00e` 读取，`0x0147b016` 执行乘加，当前配置均为 0）和每席金币增量。清单中的建筑出现位置来自静态 `contracts` 列表，未逐项实机验证可达性。
