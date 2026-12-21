# 4.07 合同好友协助

核查范围为 4.07.22480、rev 124 原始配置、rev 126 离线实现、正式档的只读副本，以及 API 28 隔离模拟器。`data/` 下的配置、请求和结算快照只在本机保留。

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

## rev 126 接线与验收

- 适配器为 555 项配置完整的合同导出邀请映射和建筑阶段条件，客户端和网关都用 `基础收款金币 × 15%` 的整数金币值，逐席线性累加。遇到小数时每席向下取整。原生在当前房间按配套建筑的首个任务标签分组，每组取最大席位数再相加。rev 126 让各阶段都带相同的 15% 值，同时让原生金币计算取各组的最高每席值。两个配套建筑可以同时开放席位，每席仍只用一个 15%。[生成器](../../rebuild/local_service/src/megapolis_local_service/contract_assistance.py) · [原生补丁](../../rebuild/native_layer/patches/0004-contract-assistance-bonus.json)
- `send_request` 只接受请求中列出的本地 NPC，在原有命令事务内对房间、建筑实例和运行中的合同核对后去重填位。`visitors` 通过轻量回包和冷启动 XML 同步。收款、取消和清理都释放席位。合同提前完成会保留名单直到收款。[请求与收款处理](../../rebuild/local_service/src/megapolis_local_service/handlers/contract_flight_ops.py#L40) · [XML 序列化](../../rebuild/local_service/src/megapolis_local_service/legacy_xml.py#L475)
- 隔离实机点邀请后确认「发展无屏显示技术」8 人，重登后名单仍在，实收 446,600。「应用在高性能计算上的 IT 项目」在园区三期显示每席 17,100，5 席实收 199,500。「冬季赛事开幕式」同时摆放胜利体育场和仪式广场，两组各 2 席，界面每席 930，实收 9,920。单测覆盖同批开工与邀请、重放、跨房间、取消、重登、收款去重，以及下一轮释放席位。[SQLite 命令结算](../../rebuild/local_service/data/scratch-contract-wire/settlement-evidence.json)

清单中的「席位条件」为 `10022:10023:10024:10025`，依次记录配套建筑阶段、基础席位配置值、席位额外项的乘数（`0x0147b00e` 读取，`0x0147b016` 执行乘加，当前配置均为 0）和每席金币增量。清单中的建筑出现位置来自静态 `contracts` 列表，未逐项实机验证可达性。
