# Megapolis old-client handoff

更新日期：2026-12-13

## 目标

复原 Social Quantum《Megapolis》2016～2018 老版本（以 4.07 为主线），在隔离环境中打通真实静态资源、本地权威时间与存档服务，最终实现原汁原味的单机离线可玩版本（并为后续 Windows 桌面化 / 原生前端留出统一后端）。

> **历史路线归档（一句话）**：早期围绕俄区旧域名直连、APKPure 18.0.0 Play PairIP 侧信道及无资源时期的单字节/合成探针三路线（2026-10-05～06）均已淘汰归档，不再干扰当前主线；具体排除记录仅保留于 [`notes/RESOURCE-RECOVERY-RUN.md`](notes/RESOURCE-RECOVERY-RUN.md) 与 [`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md)。

## 当前已闭环状态（2026-12-13 纯离线实机验收通过）

- **资产冷备与 4.07 零改 SO 适配**（严格标记 `live-rev83782-sidechannel`，原快照只读存于 `.gitignore` 下的 `rebuild/local_service/data/cdn_rev83782_snapshot/`）：
  - `52/52` 核心静态文件冷备（`48/48` `revision.xml` 对象 MD5 100% 匹配）+ 主城周边 `392` 张海岸/河道 `earth_0_*` 瓦片与 22 组叠加层 mip 本地冷备；
  - `SQA\x01→PKZIP` UI 包转封装（严格仅对 `.zip` 生效；`.nqm` 3D 模型与 `.sqf` 动画必须保持原生二进制）、`gateway.py` `decode_request_path()` 正确解码拉丁误解码 UTF-8 / 百分号编码的俄文西里尔路径、`textures_2_png.plist`（剥离 `97,984` 条 `sqi` 直拉 PNG，已由 `gateway.py` 与 `seed_device.ps1` 自动优先下发）、`city_items_2_407.bin`（`abba_adapter.py` 重映射 `72..148` 顶层 `529,833` 处 + 5 组嵌套子键 `219,964` 处 + `rk=10200` 全局交通配置与车辆/研发合同键 `5,948` 处，注入 `830` 条 `key 10436 = 1` 防止锁定活动基建绕过前置跳级，清除 `2,460` 个后 4.07 不支持引擎类物品的 `shop_department`/`shop_available` 杜绝绿布占位，并恢复被 rev-83782 下架的 `17` 个 2018 经典 Lv.1–Lv.9 住宅/城市建筑 `key 82`/`key 10069`，导出 `49,059` 条物品目录 `city_items_407_catalog.json`）、合并 `drawings.yml` + `quests_updates.yml :: quests_goals_updates`（765 条）+ 启用 `use_new_quest_hints: true` 且将 Room 2（旅游岛）设为纯离线 33 级解锁的 `city_hierarchy_407.yml`（`8.27 MB`，恢复全部地图基础设施、建筑动画与任务跳转规则）、补回 4.07 `quest_goals_hints_templates:` 跳转模板的 `city_options_407.yml`（`2.10 MB`，恢复任务面板 `🔍 地图上定位` / `🔍 建造` / `🔍 商店` 直达建筑与商店链接）、`city_quests_407.yml`（`8.06 MB`，保留全部 YAML 锚点下屏蔽 578 个 2024 改版 / `goal_rewards` 崩溃 / 联网促销 / 不支持超类任务，完整复活 14 条 Lv.1–Lv.8 经典 2016–2018 主线与 12 步经典老机场链，46 个复活任务图标 100% 本地命中）、`object_images.city@2x.zip` 幂等 Lua 兼容补丁（修复 `airport_new_plane` 缺 `get_table_size`、`craft_helicopter` 空指针报错以及 `city_map_dlg.lua` 6 处未保护的 `is_enable_map_warp_tool()` 调用，恢复全屏 HD 世界地图）、适配 4.07 覆盖层结构的 `city_earth_407.dat`（解包全 7 房间 `30` 组地表覆盖层共 `85` 个 `variants.*.map` 数组并规避 4.07 `8192` 字节整倍数流读取 bug，恢复水面零锯齿与国际机场混凝土停机坪 `Earth/overlay/flying_field.png`）、`font_zh.zip`（零改 APK/SO 全简体中文），以及通过 [`tools/precache_assets.py`](rebuild/local_service/tools/precache_assets.py)（`--scopes all-plist`，支持 `--connect-ips` 直连 CloudFront 边缘并保留完整 TLS SNI/证书校验）完成 **`textures.plist` 全量离线贴图与商店资源冷备**：`data/cdn_rev83782_asset_cache/iCity/` 实盘总计 **`217,359` 文件 / `13.90 GB`**（含全部 `647/647` 个原生 `SQA\x01` `.nqm` 模型、全量建筑/商店贴图与 `ui/splash_screen_images.city@2x.zip`；仅 37 条上游 S3/CloudFront 永久 `HTTP 403` 的历史废弃条目记于 `data/precache_all_failed.json`，可直接整包迁移至 `E:` 盘纯离线运行）。
- **模块化权威后端、施工升阶/仓库/航班、Phase A 单机化与 Phase C 交通协议（详细规格见 [`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md)，31/31 单元测试通过）**：
  - 后端遵循严格无环分层（`models.py` ← `catalog.py` / `repository.py` ← `clock.py` ← `handlers/{city_ops,buildsite_ops,contract_flight_ops,transport_ops,expand_room_ops,payment_ops,social_gift_ops,meta_ops}.py` & `v1_api.py` ← `domain.py` ← `gateway.py` / `server.py`），`CityRepository` 独占 SQLite 连接、锁与可重入事务（`BEGIN` / `SAVEPOINT`）；
  - 完整实现并经 4.07 二进制反汇编与实机抓包对齐：仓库 `<barn>`、材料挂载与自动升阶、多阶段工地半成品进度 `<field input_fill="{type_id}:{count},..."/>`、`create` 后 `<field all="true">` 服务端真 ID 同步、买飞机/升阶/航班派遣与落地收款；**Phase A 单机化闭环**：扩地（`expand` 保留原版绿钞 `*_real` 与地契 `*_acts` 档位）与多房间持久化（`room_states` + `objects.room_id` + `POST /get_user_stat?change_room=1&view_room_id=<id>`）、银行免费直充（仅靠 `repack_apk.py --offline-iap` 替换 `classes2.dex` 的 Java `PaymentSystemGP_R3`，零 `libaCity.so` 修改，`POST /process?command=check_android_balance` 权威入账 + `payments_log` 幂等落库）、30 位单机 NPC 邻居（`900001..900030`，纯英文国际服网名风格）每日随机赠送 20 份建材/地契与心愿单加权/收礼/出售闭环；以及 **Phase C 全交通运营闭环**：公交车站（`<country bus_region="NorthAmerica" buses2="..." unlocked_items="..."/>`、`transport_sequences`/`transport_vehicles` 持久化、`<friend>` 4 项直属交通站点布尔属性与 8 大区域、`create(bus_transport2_contract)` 直进 `<barn>` + `create_bus(bus_item_id=...)` 购车入库、`bus_route`/`send_bus`/`pick_bus`/`force_bus`/`repair_bus`/`sell_bus`）、汽车制造厂与大巴设计院（生产与研究计时）、单轨列车（Room 0 / Room 4 站点合同与 3D 列车）及地铁站台扩展合同（`extended_variants`）。
- **纯离线 API 28 实机验收（`Megapolis_X86_API28`，`Megapolis_4.07_native_static_iap_signed.apk`，未开 `--cdn-upstream`）**：
  - 绿标 **`ONLINE`**、水电 HUD 准确、`ERROR read data with id = 0`、`curl 18 = 0`、`airport_new_plane` / `craft_helicopter` / `city_map_dlg` Lua 零报错；
  - 桥梁仓库挂载（`apply_item_from_barn`）自动升阶 `bridge_buildsite_v2 → bridge`（`rebar 5→4`、`max_population +8,500`）且跨冷重启留存；
  - 国际大机场购买 1 级客机（`passenger_airplane4_buildsite`、`create` 实时回写正数 ID `8645378`）、分 3 批仓库挂满 6 件材料自动升阶至 2 级客机（`passenger_airplane4_stage1`）、派遣 3 小时航班 `air_walk2`（`put`）、清掉本地缓存冷重启后实机回显「`2 级客机 / 工作中 / 剩余：2小时 51分`」；
  - 继续挂载 2 件二阶段半成品材料（`drawing_mining_standard:1,fuselage_panel:1`）并推进航班到期二次冷重启：实机成功以 `state='4'` + `contract_output='10015680'` 弹出黄色收货图标，点击 `pick` 精确结算 `+16,000` 金币 / `+110` 经验且 `curr_console.log` 零 `local_proc_pick` 报错，打开升级面板准确显示跨重启保留的 `2 / 16`（`机身壁板 1/2`）进度；
  - **完工桥梁、机场 2D/3D 贴图与国际机场停机坪地面闭环（已纯离线实机验收，`-gpu host` RTX 5060 ~56 FPS）**：修复 `gateway.py` 缺失 `/iCity/*` 返回真实 404（不再回落空 `<dict/>` 污染客户端缓存）、HTTP 下发自动优先 `textures_2_png.plist` / `city_earth_407.dat`、保留 `.nqm` 原生 `SQA\x01`（4.07 `0x21a22d4` 3D GPU 贴图上传器仅认 `SQA\x01`）；新增 `adapt_city_earth_for_407()` 解包全 7 房间 `30` 组地表覆盖层 `variants.*.map`（规避 4.07 `0x1f6a324` 8,192 字节整倍数流读取 bug）并预冷备 `308/308` 张 `earth_0_a_*` 停机坪瓦片；实机纯离线验收 `bridge` 成品拱桥、`big_airport_stage1` 航站楼、`big_airport_runway_stage1` 跑道、完整混凝土停机坪与黄色六边形机位标线/滑行道/围栏及 3D 客机（`passenger_airplane4_stage1`、`passenger_airplane1_buildsite`）高清贴图与地面投影，零虚线框，`[archive] invalid signature = 0`、`BOGUS_SQI_REQS = 0`；
  - **Phase A 四大链路纯离线实机验收（2026-12-13）**：① 银行直充：原版钱币（`50,000`）与城市币（`50`）档位显示 `$0.00`、点击即经 `POST /process?command=check_android_balance` 返回 `status=101` 入账并落库 `payments_log`，跨冷重启留存；② 单机 NPC 与礼盒：30 位邻居显示、`发送礼物 9` / `已获得 20` 正常渲染、`sell_gift` 扣礼入账跨冷重启留存；③ 扩地：`商店 → 扩建` 仅显示原版绿钞与地契（8 页、零好友邀请卡），实机走通绿钞扩地 `city_expand11_real`（`11×11`）与地契扩地 `city_expand13_acts`（`13×13`）且跨冷重启留存；④ 全 5 房间多区持久化：修补 `city_map_dlg.lua` 后全屏 HD 世界地图零报错，实机切入全部 5 个房间（`Room 0 主城` / `Room 1 工业园区` / `Room 2 游客小岛` / `Room 4 特大游乐场` / `Room 5 落基山脉`），在 Room 1 建路 `(115, 8)` 后经「Room 1 → Room 0 → 冷重启 → Room 5 → Room 1」全程保持各房间对象完全隔离且新建道路精确留存。
  - **全量离线贴图与商店零 404 巡检 + Phase C 交通专项纯离线实机验收（2026-12-13）**：
    - 清空客户端 `cache/*` 纯离线启动，逐页巡检 Room 0 地图、左侧任务栏（零 `?` 占位）、**全部 8 个商店页签**（`额外 85 页`、`住宅 178 页`、`生产 26 页`、`城市建筑 336 页`、`装饰 218 页`、`资源 15 页`、`资产 253 页`、`扩建 8 页`，全图瞬开零转圈）及 Room 4 拉斯梅加斯；`curr_console.log` `/iCity/` 404 = 0、`HALT marked as error` = 0，网关 `338/338` 条唯一 `/iCity/` 请求 100% 本地命中；
    - **公交车站 + 汽车厂 + 大巴设计院**：实机验证墙钟自动结算 `bus 1` `state=1→2`（`pick_bus` `+2,000` 金币 / `+14` 人口）、8 大区域国旗与绿色 `选择` 路线按钮完整显示（零"没有公共汽车站"）、`bus_route` + `send_bus`（`-560` 金币、`state 0→1`、`race 1→2`、`1小时59分` 倒计时）跨冷重启留存；购车弹窗 3 页（`摆渡车`/`长途汽车`/`市区公共汽车`）完整填充，实机花费 15 城市币购入 `长途汽车`（`create(bus_transport2_contract)` 入 `<barn>`，`gold 503→488`）并 `create_bus(bus_item_id=26302)` 入库至 5 号车位（`公共汽车 3/10`，3D 客车停靠实景留存）；`motor_works_stage2` 生产弹窗与 `bus_design_department_stage2` 研究项目（`市区公共汽车设计`、`车身 0/4 级`、`1分 0秒`）均实机跑通；
    - **单轨列车与地铁**：Room 0 `north_station_final` / `traction_substation_final` / `river_station` 高清渲染、高架 3D 单轨列车（`monorail_train_1_train/cart.nqm`）带阴影运行，实机收取到期 `monorail_maintenance`（`pick` `+79,400` 金币 / `+240` 经验）并派遣 `planning_passengers_volume`（`put` `-1,380` 金币，2h 倒计时落库），Room 4 拉斯梅加斯夜间地形无异常；`subway_train_a_stage1 (61, 79)` 实机收取 `subway_weekend2`（`+4,750`）并派遣 `subway_rush_hour2`（`-1,450`）落库持久化。
- **统一运维启动脚本与 Windows 桌面化一键壳（2026-12-13 实机验证通过）**：
  - 根目录 [`Play_Megapolis_407.bat`](Play_Megapolis_407.bat) 与 [`scripts/`](scripts/README.md)（`start_game.ps1 -Desktop`、`stop_game.ps1`、`start_gateway.ps1`、`seed_device.ps1`、`switch_language.ps1`）：双击即自动拉起纯离线网关 + RTX 5060 `-gpu host` 无头模拟器 + `scrcpy 5.0.1`（D3D11VA 1920×1080 60 FPS，强制复用 SDK `adb.exe` 避免断开 `adb reverse`）；
  - `classes2.dex` 新增纯 Java `ACountryView.onGenericMotionEvent` 鼠标滚轮转双指缩放桥、`assets/init.lua` 注入 `get_zoom_data` 缩小下限覆盖（`min_zoom = 0.14` / `minimum_ratio = 0.85`，较默认 `0.228753` 视野进一步拉远且零 `libaCity.so` 改动），支持鼠标左键点击/拖拽平移、**滚轮光标处直接缩放**、`Ctrl+拖拽` 精细缩放、右键返回以及关闭窗口自动存档停机；
  - **实机游玩反馈修复（2026-12-13 纯离线实机验收）**：① 地图最小缩放倍率下调至 `min_zoom = 0.14`（`ratio = 0.85`），实机双指缩至极限可一屏俯瞰全城零边界穿帮；② 恢复任务直达建筑/商店跳转按钮（`city_hierarchy_407.yml` + `city_options_407.yml`）；③ **经典生产建筑合同收取根治**：经 `libaCity.so`（`0x0148b1e4`/`0x0148b5ec`/`0x014e960e`/`0x014cabbc`）证实 `city_factory_base` 等 16 个直属 `sqc_factory_base`（`use_contract_attrs() == 0`）按 `input_fill`（`state=3`）/ `output_fill`（`state=4/5`）解析合同 ID，修复 `legacy_xml.py` + `catalog.py` + `contract_flight_ops.py` 后实机 `machine_shop_new`/`blamco_inc_new` 合同收取零 `contract_id incorrect (= 0)` 报错，生产中冷重启零 `local_proc_tick` 报错；④ **2018 时代任务线与商店纯净化**：生成 `city_quests_407.yml`（屏蔽 578 个 2024 改版/`goal_rewards` 崩溃/不支持超类任务，复活 14 条 Lv.1–Lv.8 2016–2018 经典主线及 12 步经典老机场任务链）并在 `city_items_2_407.bin` 隐藏 2,460 个后 4.07 不支持类物品、恢复 17 个被 rev-83782 下架的经典 Lv.1–Lv.9 住宅/城市建筑；实机验证《为城市提供商品》《城市正在不断发展！》《祝你飞行愉快》全中文文案+高清图标+`🔍 商店`直达砖房且商店零绿布占位。

## 下一阶段工作

1. **Phase D：2018 时代纯度与进阶体验（P2）**：
   - 按需裁剪 rev-83782 后期活动条目以提升 2018 时代纯度；
   - （可选）若需要游戏内菜单直接点选语言，可通过单条 patch 复活 `city_main_menu_dlg` 中编译期被屏蔽的国旗按钮函数 `0xdfc528`（详见 [`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md) §1.4）；
   - （可选）整包迁移打包至 `E:` 盘（现已具备 100% 离线 `13.90 GB` 贴图库与零外网依赖）；
   - （远期）基于现有 SQLite 权威后端 + 全量 PNG / `textures_2_png.plist` / `city_items_407_catalog.json` 资产，评估自研纯 Windows 原生等距渲染前端。

## 文档地图（单一真值源索引）

- 启动与运维脚本：[`scripts/README.md`](scripts/README.md)
- 工程组件规格书：[`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md)
- 工程实战经验与避坑手册：[`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md)
- 实机接入状态与验收证据：[`notes/APK-INTEGRATION-STATUS.md`](notes/APK-INTEGRATION-STATUS.md)
- 全网冷备审计与 `SQA\x01` 逆向：[`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md)
- Named-storage 二进制参考：[`notes/NAMED-STORAGE-RECOVERY.md`](notes/NAMED-STORAGE-RECOVERY.md)
- 玩法系统修复与单机化计划（公交/机场/扩地/单轨，备忘待排期）：[`notes/GAMEPLAY-RESTORATION-PLAN.md`](notes/GAMEPLAY-RESTORATION-PLAN.md)
- 单机替代层长期产品规格：[`notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md`](notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md)
