# 4.07 建筑类映射与实机记录

## 基线

2026-12-17 · 客户端 4.07.22480 · 本地静态资源 rev 122。本次核查住宅人口、商业金币与工地完工的分流。记录以对象阶段为单位，类映射和实机行为分别验收。下文的状态均对应本轮样本，后续工作见[问题清单](../KNOWN-BUGS.md#building-classes)。本机数据与截图由 Git 忽略。

- **共 76 条商业建筑候选，涉及 25 个目录父类。** 从 49,115 条目录记录筛出有金币和冷却配置、未配置材料或合同、且当前网关漏识别的阶段。按匹配来源分为 40 条对象名直挂、33 条目录父类映射和 3 条版本映射。上次统计的 73 条漏算了 3 条带行尾注释的版本记录。住宅用同一映射口径未发现名单之外的候选。
- **另有 34 个商业类映射阶段已排除在周期性金币结算分流之外。** 目录逐项确认均无金币产出和冷却配置，医院已实机验证。[排除清单](#周期性金币结算排除清单)
- **正式存档。** 本轮只读查询时，76 条候选在正式档的地图和普通仓库均无实例。实机试验用正式档的隔离副本。
- **状态说明。**「静态」表示查到类映射和目录字段。「实机」表示隔离 4.07 客户端已观察到对应交互或请求。「已修复」表示网关已有分流并有存档验收。

输入是[适配后的层级](../../rebuild/local_service/data/rev83782-test-static-root/city_hierarchy_407.yml) L3128、[网关物品目录](../../rebuild/local_service/data/city_items_407_catalog.json)和[简体中文名称表](../../rebuild/local_service/data/rev83782-test-static-root/iCity/localization/items.city.zh.strings)。当期层级 SHA-256 为 `58caaa0b311c01a79608162019b74c6bd64329bc41f137e21b670a2aeeef1686`，目录 SHA-256 为 `8bf6231c3d5f009cffb775480bcc35d2875db10f61b3ca2edf1d65403a458dcf`。

## 类映射规则

[类映射加载与查询的反汇编](../../analysis/native-reference/README.md#historical-evidence)

- 原生加载 `hierarchy:` 时按已注册的工厂父类建立映射。映射条目 `对象或类:版本` 的后缀是最低客户端构建号，无后缀取 0。超过当前构建号的条目跳过，同一个键保留满足条件的最大版本，同版本保留首次命中。依据是 4.07 原生函数 `0x019767b0`，版本比较在 `0x019769ea`、`0x019769f6` 和 `0x01976a64`。
- 原生按对象名与目录父类分别查询类表。两者同时有结果时，父类条目的版本严格更大才替换对象名的结果。游艇服务站完工阶段直接映射到 `leisure_base`，同版本下优先于其目录父类的工地映射。依据是 `0x01977828`、`0x019778a8`、`0x019778e2` 和实机 `clean` 请求。[反汇编查询工具](../../tools/README.md) · [引擎静态红线](../COMPONENT-SPEC.md#class-factory)
- 网关现已通过 `CatalogRegistry.resolve_native_class()` 统一按上述 4.07 规则解析 `city_hierarchy_407.yml`，`is_leisure()` 覆盖整个 4.07 `sqc_leisure_base` 原生类族（`leisure_base`、`leisure_buildsite_base`、`leisure_buildsite_base_give_profit_immediately`、`competition_leisure`、`global_room_object_info`、`new_year_leisure`、`lost_island_leisure`、`shop_department_leisure_base`）并以 `extra_coins > 0`、`abandoned_length > 0` 且无 `materials`/`consumes`/`contracts`/`produce` 门控（自动排除下方 34 条无金币公共设施/项目终态、零金币 `leisure_base` 对象、中间施工阶段以及 5 条带 `materials` 却无 `produce` 的特殊 `leisure_buildsite_base` 阶段：`house_of_fashion`、`marina_stadium_stage1`、`mbl_headquarters_stage1`、`mbl_headquarters_reb_stage1`、`speed_boat_repair_stage1`）；`is_house()` 对称覆盖 `house_base`、`house_base_give_profit_immediately`、`bungalow` 与兼容住宅父类。[网关分类](../../rebuild/local_service/src/megapolis_local_service/catalog.py) · [升级入口](../../rebuild/local_service/src/megapolis_local_service/handlers/buildsite_ops.py) · [时钟自愈](../../rebuild/local_service/src/megapolis_local_service/clock.py)

## 已核实的代表类

| 目录父类 | 游戏对象 | 客户端行为与网关状态 |
| --- | --- | --- |
| `house_set_item_base` | 比耶别墅 `villa_be` | 映射到 `house_base`。原生 `pick` 收人口，进入 20 小时冷却。已修复，两座别墅各收 1,800 人口并经冷启动验证。 |
| `italian_villa_house_base` | 巴洛克风格别墅 `italian_villa_new2_real` | 映射到 `house_base`。实机 `pick` 入账 550 人口和 28 经验，冷启动保留 5 小时冷却。隔离网关推进到到期时刻后恢复 550 人口，可再次收取。 |
| `leisure_set_item_base` | 布斯弗拉戈公寓 `buche_flago_apts` | 映射到 `leisure_base`。原生 `clean`，5% 税率实测 220 金币和 10 经验，5 小时冷却经冷启动验证。已修复。 |
| `buildsite_terrain_base` | 游艇服务站一期 `boat_station_stage1` | 映射到 `city_buildsite_base`。实机显示「继续建造」，目录有 8 种材料，后继为 `boat_station_stage2`。 |
| `buildsite_leisure_base` | 游艇服务站完工 `boat_station_stage2` | 对象名映射到 `leisure_base`，目录父类自身映射到 `city_buildsite_base`。原生 `clean`，5% 税率实收 3,255 金币与 100 经验，冷启动及到期二收均已通过。已修复。 |
| `ny_tree_leisure_base` | 圣诞树 `ny2017_tree1` | 按目录父类映射到 `leisure_base`。原生 `clean`，5% 税率实收 136 金币与 6 经验，3 小时冷却及到期二收均已通过。已修复。 |
| `hospital_leisure_base` | 医院 `hospital` | 映射到 `leisure_base`，目录无金币和冷却配置。实机点击显示人口上限，重复点击未发出 `clean` 或 `pick`。继续按公共设施处理。 |

[别墅及公寓验收](../KNOWN-BUGS.md) · [游艇服务站客户端请求](../../rebuild/local_service/data/scratch-building-class/requests.jsonl) · [游艇服务站网关复现](../../rebuild/local_service/data/scratch-building-class/gateway-probe.json)

## 多父类和版本条目

表中类是按原生规则得到的 22480 映射。实机确认的动作另列。前三条计入 76 条候选，其余三条已在网关的目录父类名单内。

| 对象 | 游戏名称 | 带版本的父类 | 无版本父类 | 22480 映射 |
| --- | --- | --- | --- | --- |
| `gambling_game_center_drive_stage4` | 驾驶游戏中心 | `leisure_base:5600` | `terrain_base` | `leisure_base` |
| `gambling_phoenix_concert_hall_stage4` | 凤凰音乐厅 | `leisure_base:5600` | `terrain_base` | `leisure_base`。实机升级后发出 `clean`，任务计数 11,550，网关以待机状态拒绝。 |
| `gambling_shopping_center_cherry_stage4` | 樱桃购物中心 | `leisure_base:5600` | `terrain_base` | `leisure_base` |
| `inst_of_power_and_nanotec` | 电学和纳米科技研究所 | `leisure_base:3630` | `terrain_base` | `leisure_base` |
| `university_of_railway` | 交通大学 | `leisure_base:3630` | `terrain_base` | `leisure_base`。预置为可收款后，实机发出 `clean`，5% 税率下任务计数与网关均增加 7,350。 |
| `beltway_aquapolis_stage2` | 水城综合住宅区 | `house_base:8000` | `terrain_base` | `house_base`。实机 `pick` 入账 3,900 人口和 170 经验，冷启动保留 8 小时冷却。 |

商业版本映射 L8502 · 住宅版本映射 L10023

圣诞树和交通大学的实机证据来自同一批请求，分别为对象 `8799020`（命令 4、5）和 `8799021`（命令 2、3）。[客户端请求](../../rebuild/local_service/data/scratch-class-audit/requests.jsonl) · [隔离存档](../../rebuild/local_service/data/scratch-class-audit/audit.db)

## 商业建筑候选

层级依据中的行号指上方 SHA-256 对应的 rev 122 文件。重新生成后按对象名和父类搜索，行号可能变化。冷却以分钟计，金币为税前目录值。

| 对象阶段 | 游戏名称 | 目录父类 | 层级依据 | 金币 | 冷却（分钟） | 状态 |
| --- | --- | --- | --- | ---: | ---: | --- |
| `bank_of_america` | 美国银行 | `bank_of_america_leisure_base` | 对象名 L8563 | 800 | 360 | 实机，分流待接 |
| `big_baseball_stadium_stage2` | 大型棒球场 | `big_baseball_stadium` | 对象名 L8529 | 500 | 720 | 静态 |
| `big_basketball_arena_stage3` | 特大城市篮球场 | `big_basketball_arena_object_base` | 对象名 L8528 | 600 | 600 | 静态 |
| `apartment_heavens_stage2` | 天朝公寓 | `buildsite_leisure_base` | 对象名 L8497 | 1,400 | 300 | 静态 |
| `beyond_river_station_stage2` | 河畔站 | `buildsite_leisure_base` | 对象名 L8670 | 5,280 | 1440 | 静态 |
| `big_zoo_action_stage2` | 大型动物园 | `buildsite_leisure_base` | 对象名 L8534 | 5,500 | 720 | 静态 |
| `boat_station_stage2` | 游艇服务站 | `buildsite_leisure_base` | 对象名 L8486 | 3,100 | 600 | 实机，分流待接 |
| `central_park_golf_club_action_stage2` | 高尔夫球俱乐部 | `buildsite_leisure_base` | 对象名 L8535 | 8,500 | 1200 | 静态 |
| `cinema4d` | 4D 电影院 | `buildsite_leisure_base` | 对象名 L8531 | 2,500 | 480 | 静态 |
| `complex_water_sports_stage2` | 水上运动乐园 | `buildsite_leisure_base` | 对象名 L8499 | 18,300 | 480 | 静态 |
| `corrida_stage1` | 斗牛场 | `buildsite_leisure_base` | 对象名 L8668 | 500 | 360 | 静态 |
| `corrida_stage1_new_art` | 斗牛场 | `buildsite_leisure_base` | 对象名 L8669 | 500 | 360 | 静态 |
| `dolphinarium_new_art_stage2` | 海豚馆 | `buildsite_leisure_base` | 对象名 L8533 | 1,800 | 360 | 静态 |
| `economic_forum` | 经济论坛 | `buildsite_leisure_base` | 对象名 L8530 | 1,100 | 720 | 静态 |
| `expo_hall_east_stage2` | 远东博览中心 | `buildsite_leisure_base` | 对象名 L8498 | 2,800 | 600 | 静态 |
| `gambling_phoenix_concert_hall_stage4` | 凤凰音乐厅 | `buildsite_leisure_base` | 版本 5600 L8503 | 11,000 | 1200 | 实机，分流待接 |
| `gambling_shopping_center_cherry_stage4` | 樱桃购物中心 | `buildsite_leisure_base` | 版本 5600 L8504 | 7,000 | 600 | 静态 |
| `hotel_peak_of_dragon_stage2` | 龙峰酒店 | `buildsite_leisure_base` | 对象名 L8485 | 3,700 | 780 | 静态 |
| `invisible_bridge` | 玻璃栈桥 | `buildsite_leisure_base` | 对象名 L8491 | 5,500 | 720 | 静态 |
| `it_higher_school_stage1` | 信息科技大学 | `buildsite_leisure_base` | 对象名 L8524 | 550 | 480 | 静态 |
| `lift_cloud_road` | 云径升降梯 | `buildsite_leisure_base` | 对象名 L8489 | 1,400 | 900 | 静态 |
| `lift_cloud_road_real` | 云径升降梯 | `buildsite_leisure_base` | 对象名 L8490 | 1,400 | 900 | 静态 |
| `night_club_fireworks_stage1` | 烟花夜总会 | `buildsite_leisure_base` | 对象名 L8496 | 3,300 | 840 | 静态 |
| `panoramic_hall` | 观景亭 | `buildsite_leisure_base` | 对象名 L8487 | 650 | 360 | 静态 |
| `panoramic_hall_real` | 观景亭 | `buildsite_leisure_base` | 对象名 L8488 | 650 | 360 | 静态 |
| `software_dev_office_stage1` | 软件开发办公室 | `buildsite_leisure_base` | 对象名 L8525 | 200 | 360 | 静态 |
| `stone_grove_museum_stage2` | 石林博物馆 | `buildsite_leisure_base` | 对象名 L8484 | 2,000 | 420 | 静态 |
| `temple_reliquary` | 圣迹神社 | `buildsite_leisure_base` | 对象名 L8483 | 6,700 | 960 | 静态 |
| `tower_cabaret_buildsite` | 卡巴莱大楼 | `buildsite_leisure_base` | 对象名 L8492 | 650 | 360 | 静态 |
| `tower_cabaret_buildsite_real` | 卡巴莱大楼 | `buildsite_leisure_base` | 对象名 L8493 | 650 | 360 | 静态 |
| `tower_restaurant_buildsite` | 餐厅大楼 | `buildsite_leisure_base` | 对象名 L8494 | 1,200 | 720 | 静态 |
| `tower_restaurant_buildsite_real` | 餐厅大楼 | `buildsite_leisure_base` | 对象名 L8495 | 1,200 | 720 | 静态 |
| `berth_for_yachts_stage2` | 游艇停泊港 | `buildsite_terrain_base` | 对象名 L8527 | 5,920 | 1080 | 静态 |
| `dolphinarium_stage2` | 海豚馆 | `dolphinarium_terrain_base` | 对象名 L8532 | 1,800 | 360 | 静态 |
| `federal_reserve` | 特大城市联邦储备局 | `federal_reserve_leisure_base` | 对象名 L8589 | 1,700 | 720 | 静态 |
| `gambling_game_center_drive_stage4` | 驾驶游戏中心 | `gambling_game_center_drive_base` | 版本 5600 L8502 | 6,400 | 720 | 静态 |
| `ice_arena_stage2` | 滑冰场 | `ice_arena_terrain_base` | 对象名 L8599 | 3,000 | 720 | 静态 |
| `london_eye` | 伦敦眼 | `london_eye_object_base` | 目录父类 L8512 | 6,800 | 1440 | 静态 |
| `london_eye_real` | 伦敦眼 | `london_eye_object_base` | 目录父类 L8512 | 6,800 | 1440 | 静态 |
| `megapolis_field_arena_stage1` | 特大城市体育场 | `megapolis_field_arena` | 对象名 L8523 | 3,700 | 1320 | 静态 |
| `megapolis_mall_stage4` | 大型集市 | `megapolis_mall` | 对象名 L8522 | 580 | 2880 | 静态 |
| `ny2017_tree1` | 圣诞树 | `ny_tree_leisure_base` | 目录父类 L8482 | 130 | 180 | 实机，分流待接 |
| `ny2017_tree2` | 圣诞树 | `ny_tree_leisure_base` | 目录父类 L8482 | 350 | 300 | 静态 |
| `ny2017_tree3` | 圣诞树 | `ny_tree_leisure_base` | 目录父类 L8482 | 560 | 420 | 静态 |
| `ny2017_tree4` | 圣诞树 | `ny_tree_leisure_base` | 目录父类 L8482 | 910 | 540 | 静态 |
| `ny2017_tree5` | 圣诞树 | `ny_tree_leisure_base` | 目录父类 L8482 | 3,100 | 660 | 静态 |
| `ny2017_tree6` | 圣诞树 | `ny_tree_leisure_base` | 目录父类 L8482 | 4,700 | 780 | 静态 |
| `ny2017_tree7` | 圣诞树 | `ny_tree_leisure_base` | 目录父类 L8482 | 6,800 | 960 | 静态 |
| `ny2017_tree8` | 圣诞树 | `ny_tree_leisure_base` | 目录父类 L8482 | 11,000 | 1200 | 静态 |
| `ny2017_tree9` | 圣诞树 | `ny_tree_leisure_base` | 目录父类 L8482 | 27,000 | 1440 | 静态 |
| `odeon_herodes_atticus_buildsite` | 阿迪库斯音乐厅 | `odeon_herodes_atticus_leisure_base` | 目录父类 L8505 | 4,100 | 660 | 静态 |
| `odeon_herodes_atticus_buildsite_real` | 阿迪库斯音乐厅 | `odeon_herodes_atticus_leisure_base` | 目录父类 L8505 | 4,100 | 660 | 静态 |
| `old_south_meeting_house_wash` | 旧南区集会所 | `old_south_meeting_leisure_base` | 目录父类 L8515 | 2,500 | 360 | 静态 |
| `pier_stage2` | 码头 | `pier_buildsite_base` | 对象名 L8526 | 4,760 | 960 | 静态 |
| `pumpkin_bazaar` | 南瓜集市 | `pumpkin_bazaar_leisure_base` | 目录父类 L8510 | 500 | 300 | 静态 |
| `pumpkin_bazaar_real` | 南瓜集市 | `pumpkin_bazaar_leisure_base` | 目录父类 L8510 | 500 | 300 | 静态 |
| `racetrack_new_art_stage2` | 跑马场 | `racetrack_terrain_base` | 对象名 L8624 | 4,000 | 360 | 静态 |
| `racetrack_stage2` | 跑马场 | `racetrack_terrain_base` | 对象名 L8623 | 4,000 | 360 | 静态 |
| `skyscraper` | 高层建筑 | `skyscraper_leisure_base` | 目录父类 L8632 | 1,000 | 1440 | 静态 |
| `skyscraper_new_real` | 高层建筑 | `skyscraper_leisure_base` | 目录父类 L8632 | 1,000 | 1440 | 静态 |
| `skyscraper_offer` | 高层建筑 | `skyscraper_leisure_base` | 目录父类 L8632 | 1,000 | 1440 | 静态 |
| `skyscraper_real` | 高层建筑 | `skyscraper_leisure_base` | 目录父类 L8632 | 1,000 | 1440 | 静态 |
| `spanish_mills` | 西班牙磨坊 | `spanish_mills_object_base` | 目录父类 L8511 | 520 | 480 | 静态 |
| `spanish_mills_real` | 西班牙磨坊 | `spanish_mills_object_base` | 目录父类 L8511 | 520 | 480 | 静态 |
| `sport_complex_oto2` | 体育中心 | `sport_complex` | 目录父类 L8667 | 3,000 | 480 | 静态 |
| `sport_complex` | 体育中心 | `sport_complex_terrain_base` | 对象名 L8667 | 3,000 | 480 | 静态 |
| `taj_mahal` | 泰姬陵 | `taj_mahal_leisure_base` | 目录父类 L8644 | 8,000 | 840 | 静态 |
| `taj_mahal_new_art` | 泰姬陵 | `taj_mahal_leisure_base` | 目录父类 L8644 | 8,000 | 840 | 实机，分流待接 |
| `taj_mahal_offer` | 泰姬陵 | `taj_mahal_leisure_base` | 目录父类 L8644 | 8,000 | 840 | 静态 |
| `taj_mahal_real` | 泰姬陵 | `taj_mahal_leisure_base` | 目录父类 L8644 | 8,000 | 840 | 静态 |
| `taj_mahal_real_new_art` | 泰姬陵 | `taj_mahal_leisure_base` | 目录父类 L8644 | 8,000 | 840 | 静态 |
| `taj_mahal_real_new_art_dgift` | 泰姬陵 | `taj_mahal_leisure_base` | 目录父类 L8644 | 8,000 | 840 | 静态 |
| `temple_athena_nike_buildsite` | 雅典娜胜利女神庙 | `temple_athena_nike_leisure_base` | 目录父类 L8506 | 3,200 | 480 | 静态 |
| `temple_athena_nike_buildsite_real` | 雅典娜胜利女神庙 | `temple_athena_nike_leisure_base` | 目录父类 L8506 | 3,200 | 480 | 静态 |
| `gallery_modern_art` | 当代艺术博物馆（米兰） | `unicredit_object_base` | 目录父类 L8654 | 2,000 | 1440 | 静态 |
| `solomon_guggenheim_museum` | 索罗门·R·古根海姆博物馆（纽约） | `unicredit_object_base` | 目录父类 L8654 | 150 | 300 | 静态 |

上述 76 个商业建筑候选中，有 34 个在目录中至少有一个产出到该阶段的前置对象，可用来对照交材料和晋级。

## 周期性金币结算排除清单

这 34 个阶段均命中 `leisure_base` 映射，目录逐项确认均缺少 `extra_coins` 和 `abandoned_length`。按当前阶段配置排除在周期性金币结算分流之外。医院 `hospital` 已在隔离客户端确认，点击显示人口上限，未发出 `clean` 或 `pick` 请求。其余 33 个阶段的排除结论依据静态配置。[物品目录](../../rebuild/local_service/data/city_items_407_catalog.json) · [医院实机记录](#续查实机记录)

| 用途 | 条数 | 对象阶段 |
| --- | ---: | --- |
| 医院 | 9 | `hospital`、`hospital_new`、`hospital_new2_art`、`hospital_new_art`、`hospital_new_real`、`hospital_new_real_level`、`hospital_real`、`hospital_real_new2_art`、`hospital_real_new_art` |
| 消防站 | 6 | `fire_station`、`fire_station_new_real`、`fire_station_new_real_snow`、`fire_station_new_snow`、`fire_station_real`、`fire_station_sale` |
| 警察局 | 6 | `police_department`、`police_department_offer`、`police_department_offer_new`、`police_department_real`、`police_department_reb`、`police_department_reb_real` |
| 肿瘤中心 | 3 | `oncologic_center`、`oncologic_center_new_real`、`oncologic_center_real` |
| 项目完工 | 8 | `absolute_world_stage14`、`cologne_cathedral_stage19`、`grain_pavilion_stage14`、`hagia_sophia_stage19`、`northern_arch_stage14`、`notre_dame_cathedral_stage14`、`shanghai_financial_center_stage14`、`space_systems_corps_stage19` |
| 圣诞树活动 | 1 | `christmas_tree_stage3` |
| 活动装饰 | 1 | `am_steinhof_church_chest_action` |

## 修复后隔离实机验收（rev 160）

2026-12-22 在独立隔离 API 28 模拟器与独立副本库（税率 5%，rev 160）一趟闭环验证全部代表类：

| 对象 | 所属类族与场景 | 端服核对结果 |
| --- | --- | --- |
| 凤凰音乐厅 `8899001` | `leisure_base:5600`（补 1 块陶瓷砖升 `stage4`） | 升级直落 `state=5`（`output_fill=250`）；首收与到期二收均精准入账 `+11,550` 金币，20 小时冷却冷启动保持。 |
| 游艇服务站 `8899002` | `leisure_base` 对象名胜出（补 1 枚锚升 `stage2`） | 升级直落 `state=5`（`output_fill=32,800`）；首收与到期二收均精准入账 `+3,255` 金币，10 小时冷却冷启动保持。 |
| 美国银行 `8899003` | `leisure_base` 对象名直挂（旧档 `state=2` 预置） | 启动自愈 `state=2 -> 5`；首收与到期二收均精准入账 `+840` 金币，6 小时冷却冷启动保持。 |
| 泰姬陵 `8899004` | `leisure_base` 目录父类映射（旧档 `state=2` 预置） | 启动自愈 `state=2 -> 5`；首收与到期二收均精准入账 `+8,400` 金币，冷启动气泡显示剩余 `13小时 53分 / +8 400`。 |
| 圣诞树 `8899005` | `leisure_base` 目录父类映射（旧档 `state=2` 预置） | 启动自愈 `state=2 -> 5`；首收与到期二收均精准入账 `+136` 金币（修复前仅 130），3 小时冷却。 |
| 亚历山大·涅夫斯基大教堂 `8899006` | `competition_leisure`（旧档 `state=2` 预置） | 启动自愈 `state=2 -> 5`；首收与到期二收均精准入账 `+441` 金币，8 小时冷却。 |
| 圣诞邮轮三期 `8899010` | `global_room_object_info`（旧档 `state=2` 预置） | 启动自愈 `state=2 -> 5`；首收与到期二收均精准入账 `+913` 金币，3 小时冷却。 |
| 医院 `8899007` | 无金币公共设施负例（`state=2` 预置） | 全程保持 `state=2`、无 `process_end`，点击仅弹人口上限提示 `+9 800`，零 `clean` 请求。 |
| 巴洛克风格别墅 `8899008` / 水城综合住宅区 `8899009` | `house_base` / `house_base:8000` 住宅对照 | 两轮 `pick` 均精准入账 `+550` / `+3,900` 人口，冷却态 `state=3` 经冷启动保持，到期恢复 `state=2` 与满额 `output_fill`。 |

[验收请求](../../rebuild/local_service/data/scratch-commercial-verify/requests.jsonl) · [客户端日志](../../rebuild/local_service/data/scratch-commercial-verify/verify_console.log) · [凤凰完工首收](../../rebuild/local_service/data/scratch-commercial-verify/shots/07_phoenix_upgraded.png) · [泰姬陵冷启动冷却](../../rebuild/local_service/data/scratch-commercial-verify/shots/10_cold_restart_taj_cooldown.png) · [到期可二收](../../rebuild/local_service/data/scratch-commercial-verify/shots/11_expiry_ready_recollect.png) · [二收落账后](../../rebuild/local_service/data/scratch-commercial-verify/shots/12_after_2nd_collect.png)

## 早期续查实机记录（修复前基线）

简体中文 4.07.22480 rev 122，税率 5%。美国银行、泰姬陵和巴洛克风格别墅从预置可收取状态测试；凤凰音乐厅从还缺一件材料的施工阶段开始。

| 对象 | 原生操作 | SQLite 与重新同步 |
| --- | --- | --- |
| 美国银行 `8799030` | `clean` 命令 2，客户端到账 840 金币、50 经验。 | 网关入账 800。冷启动保留 6 小时冷却的剩余时长。 |
| 泰姬陵 `8799031` | `clean` 命令 4，客户端到账 8,400 金币、150 经验。 | 网关入账 8,000。冷启动保留 14 小时冷却的剩余时长。 |
| 凤凰音乐厅 `8799033` | `buy_all_materials` 命令 6，以 1 绿钞补 1 块陶瓷砖，随后 `clean` 命令 7，任务计数增加 11,550。 | 完工阶段落库为 `state=2`，收款被拒。冷启动仍为完工建筑、待机状态。 |
| 巴洛克风格别墅 `8799034` | `pick` 命令 10。 | 入账 550 人口、28 经验，冷启动仍为 `state=3`，人口产出为零并保留冷却。 |
| 水城综合住宅区 `8799032` | 会话 37 的 `pick` 命令 3，客户端增加 3,900 人口、170 经验。 | 网关数值一致。冷启动同步为 `state=3`、`output_fill=0`，剩余冷却 28,747 秒。 |
| 圣诞树 `8799036` | 会话 38 的 `clean` 命令 2，任务计数增加 136。 | 再次复现网关只入账 130，冷启动返回 `state=4`，剩余冷却 10,746 秒。 |
| 医院 `8799035` | 选中并点击人口上限提示。 | 会话 38 对应操作未出现收取请求，存档仍为 `state=2`，无冷却字段。 |

用第一轮结束后的存档副本，把网关时钟推进到每个冷却的最后一秒和到期瞬间。美国银行、泰姬陵和圣诞树均从 `state=4` 误转到 `state=2`，第二次 `clean` 被拒。巴洛克风格别墅的产出恢复，第二次 `pick` 成功。到期测试走网关时钟和 XML 序列化。

[客户端请求](../../rebuild/local_service/data/scratch-class-audit-followup/requests.jsonl) · [客户端结算日志](../../rebuild/local_service/data/scratch-class-audit-followup/first-pass-client-head.log) · [首轮冷启动](../../rebuild/local_service/data/scratch-class-audit-followup/reload-client.log) · [住宅实机日志](../../rebuild/local_service/data/scratch-class-audit-followup/resident-client.log) · [末轮冷启动](../../rebuild/local_service/data/scratch-class-audit-followup/final-reload-client.log) · [医院实机画面](../../rebuild/local_service/data/scratch-class-audit-followup/service-small.jpg) · [到期测试记录](../../rebuild/local_service/data/scratch-class-audit-followup/cooldown-probe.json)
