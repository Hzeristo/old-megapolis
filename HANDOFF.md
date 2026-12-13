# Megapolis old-client handoff

更新日期：2026-12-13

## 目标

复原 Social Quantum《Megapolis》2016～2018 老版本（以 4.07 为主线），在隔离环境中打通真实静态资源、本地权威时间与存档服务，最终实现原汁原味的单机离线可玩版本（并为后续 Windows 桌面化 / 原生前端留出统一后端）。

> **历史路线归档（一句话）**：早期围绕俄区旧域名直连、APKPure 18.0.0 Play PairIP 侧信道及无资源时期的单字节/合成探针三路线（2026-10-05～06）均已淘汰归档，不再干扰当前主线；具体排除记录仅保留于 [`notes/RESOURCE-RECOVERY-RUN.md`](notes/RESOURCE-RECOVERY-RUN.md) 与 [`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md)。

## 当前已闭环状态（2026-12-13 纯离线实机验收通过）

- **资产冷备与 4.07 零改 SO 适配**（严格标记 `live-rev83782-sidechannel`，原快照只读存于 `.gitignore` 下的 `rebuild/local_service/data/cdn_rev83782_snapshot/`）：
  - `52/52` 核心静态文件冷备（`48/48` `revision.xml` 对象 MD5 100% 匹配）+ 主城周边 `392` 张海岸/河道 `earth_0_*` 瓦片与 22 组叠加层 mip 本地冷备；
  - `SQA\x01→PKZIP` UI 包转封装（仅对 `.zip` 生效；`.nqm` 3D 模型必须保持原生 `SQA\x01`）、`textures_2_png.plist`（剥离 `97,984` 条 `sqi` 直拉 PNG，已由 `gateway.py` 与 `seed_device.ps1` 自动优先下发）、`city_items_2_407.bin`（`abba_adapter.py` 重映射 `72..148` 顶层 `529,524` 处 + 5 组嵌套子键 `219,478` 处，注入 `830` 条 `key 10436 = 1` 防止锁定活动基建绕过前置跳级，屏蔽 `*_invites` 好友邀请扩地卡片，并导出含 `produce`/`materials`/`contracts`/`expand` 的 `49,059` 条物品目录 `city_items_407_catalog.json`）、合并 `drawings.yml` 且将 Room 2（旅游岛）设为纯离线 33 级解锁的 `city_hierarchy_407.yml`（`8.10 MB`，恢复全部地图基础设施与建筑动画）、`object_images.city@2x.zip` 幂等 Lua 兼容补丁（修复 `airport_new_plane` 缺 `get_table_size`、`craft_helicopter` 空指针报错以及 `city_map_dlg.lua` 6 处未保护的 `is_enable_map_warp_tool()` 调用，恢复全屏 HD 世界地图）、适配 4.07 覆盖层结构的 `city_earth_407.dat`（解包全 7 房间 `30` 组地表覆盖层共 `85` 个 `variants.*.map` 数组并规避 4.07 `8192` 字节整倍数流读取 bug，恢复水面零锯齿与国际机场混凝土停机坪 `Earth/overlay/flying_field.png`）、`font_zh.zip`（零改 APK/SO 全简体中文），以及通过 [`tools/precache_assets.py`](rebuild/local_service/tools/precache_assets.py) 离线预冷备的核心基建多阶段/复合贴图与动画（含 `:NNNN` 版本标签、`complex_objects`、`custom_images`、`*_no_ff`、核心图标）、全部 `647/647` 个原生 `SQA\x01` 3D `.nqm` 模型、机场/桥梁走廊与外围房间（Room 1/2/4/5）`earth_*` 地表瓦片及 `308/308` 张 `earth_0_a_*` 停机坪贴图。
- **模块化权威后端、施工升阶/仓库/航班与 Phase A 单机化协议（详细规格见 [`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md)，23/23 单元测试通过）**：
  - 后端遵循严格无环分层（`models.py` ← `catalog.py` / `repository.py` ← `clock.py` ← `handlers/{city_ops,buildsite_ops,contract_flight_ops,expand_room_ops,payment_ops,social_gift_ops,meta_ops}.py` & `v1_api.py` ← `domain.py` ← `gateway.py` / `server.py`），`CityRepository` 独占 SQLite 连接、锁与可重入事务（`BEGIN` / `SAVEPOINT`）；
  - 完整实现并经 4.07 二进制反汇编与实机抓包对齐：仓库 `<barn>`、材料挂载与自动升阶、多阶段工地半成品进度 `<field input_fill="{type_id}:{count},..."/>`、`create` 后 `<field all="true">` 服务端真 ID 同步、买飞机/升阶/航班派遣与落地收款；以及 **Phase A 单机化闭环**：扩地（`expand` 保留原版绿钞 `*_real` 与地契 `*_acts` 档位）与多房间持久化（`room_states` + `objects.room_id` + `POST /get_user_stat?change_room=1&view_room_id=<id>`）、银行免费直充（仅靠 `repack_apk.py --offline-iap` 替换 `classes2.dex` 的 Java `PaymentSystemGP_R3`，零 `libaCity.so` 修改，`POST /process?command=check_android_balance` 权威入账 + `payments_log` 幂等落库）、30 位单机 NPC 邻居（`900001..900030`）每日随机赠送 20 份建材/地契与心愿单加权/收礼/出售闭环。
- **纯离线 API 28 实机验收（`Megapolis_X86_API28`，`Megapolis_4.07_native_static_iap_signed.apk`，未开 `--cdn-upstream`）**：
  - 绿标 **`ONLINE`**、水电 HUD 准确、`ERROR read data with id = 0`、`curl 18 = 0`、`airport_new_plane` / `craft_helicopter` / `city_map_dlg` Lua 零报错；
  - 桥梁仓库挂载（`apply_item_from_barn`）自动升阶 `bridge_buildsite_v2 → bridge`（`rebar 5→4`、`max_population +8,500`）且跨冷重启留存；
  - 国际大机场购买 1 级客机（`passenger_airplane4_buildsite`、`create` 实时回写正数 ID `8645378`）、分 3 批仓库挂满 6 件材料自动升阶至 2 级客机（`passenger_airplane4_stage1`）、派遣 3 小时航班 `air_walk2`（`put`）、清掉本地缓存冷重启后实机回显「`2 级客机 / 工作中 / 剩余：2小时 51分`」；
  - 继续挂载 2 件二阶段半成品材料（`drawing_mining_standard:1,fuselage_panel:1`）并推进航班到期二次冷重启：实机成功以 `state='4'` + `contract_output='10015680'` 弹出黄色收货图标，点击 `pick` 精确结算 `+16,000` 金币 / `+110` 经验且 `curr_console.log` 零 `local_proc_pick` 报错，打开升级面板准确显示跨重启保留的 `2 / 16`（`机身壁板 1/2`）进度；
  - **完工桥梁、机场 2D/3D 贴图与国际机场停机坪地面闭环（已纯离线实机验收，`-gpu host` RTX 5060 ~56 FPS）**：修复 `gateway.py` 缺失 `/iCity/*` 返回真实 404（不再回落空 `<dict/>` 污染客户端缓存）、HTTP 下发自动优先 `textures_2_png.plist` / `city_earth_407.dat`、保留 `.nqm` 原生 `SQA\x01`（4.07 `0x21a22d4` 3D GPU 贴图上传器仅认 `SQA\x01`）；新增 `adapt_city_earth_for_407()` 解包全 7 房间 `30` 组地表覆盖层 `variants.*.map`（规避 4.07 `0x1f6a324` 8,192 字节整倍数流读取 bug）并预冷备 `308/308` 张 `earth_0_a_*` 停机坪瓦片；实机纯离线验收 `bridge` 成品拱桥、`big_airport_stage1` 航站楼、`big_airport_runway_stage1` 跑道、完整混凝土停机坪与黄色六边形机位标线/滑行道/围栏及 3D 客机（`passenger_airplane4_stage1`、`passenger_airplane1_buildsite`）高清贴图与地面投影，零虚线框，`[archive] invalid signature = 0`、`BOGUS_SQI_REQS = 0`；
  - **Phase A 四大链路纯离线实机验收（2026-12-13）**：① 银行直充：原版钱币（`50,000`）与城市币（`50`）档位显示 `$0.00`、点击即经 `POST /process?command=check_android_balance` 返回 `status=101` 入账并落库 `payments_log`，跨冷重启留存；② 单机 NPC 与礼盒：30 位邻居真实姓名显示、`发送礼物 9` / `已获得 20` 正常渲染、`sell_gift` 扣礼入账跨冷重启留存；③ 扩地：`商店 → 扩建` 仅显示原版绿钞与地契（8 页、零好友邀请卡），实机走通绿钞扩地 `city_expand11_real`（`11×11`）与地契扩地 `city_expand13_acts`（`13×13`）且跨冷重启留存；④ 全 5 房间多区持久化：修补 `city_map_dlg.lua` 后全屏 HD 世界地图零报错，实机切入全部 5 个房间（`Room 0 主城` / `Room 1 工业园区` / `Room 2 游客小岛` / `Room 4 特大游乐场` / `Room 5 落基山脉`），在 Room 1 建路 `(115, 8)` 后经「Room 1 → Room 0 → 冷重启 → Room 5 → Room 1」全程保持各房间对象完全隔离且新建道路精确留存。
- **统一运维启动脚本与 Windows 桌面化一键壳（2026-12-13 实机验证通过）**：
  - 根目录 [`Play_Megapolis_407.bat`](Play_Megapolis_407.bat) 与 [`scripts/`](scripts/README.md)（`start_game.ps1 -Desktop`、`stop_game.ps1`、`start_gateway.ps1`、`seed_device.ps1`、`switch_language.ps1`）：双击即自动拉起纯离线网关 + RTX 5060 `-gpu host` 无头模拟器 + `scrcpy 5.0.1`（D3D11VA 1920×1080 60 FPS，强制复用 SDK `adb.exe` 避免断开 `adb reverse`）；
  - `classes2.dex` 新增纯 Java `ACountryView.onGenericMotionEvent` 鼠标滚轮转双指缩放桥（零 `libaCity.so` 改动），支持鼠标左键点击/拖拽平移、**滚轮光标处直接缩放**、`Ctrl+拖拽` 精细缩放、右键返回以及关闭窗口自动存档停机。

## 下一阶段工作

1. **Phase C 剩余交通系统专项闭环（P1）**：
   - 使用 [`tools/re_query.py`](rebuild/local_service/tools/re_query.py) 快速定位并实机收口公交车站（购车/派线）、单轨列车（Room 0 / Room 4）与地铁站台协议，按需补全零星离线贴图。
2. **Phase D：2018 时代纯度与进阶体验（P2）**：
   - 按需裁剪 rev-83782 后期活动条目以提升 2018 时代纯度；
   - （可选）若需要游戏内菜单直接点选语言，可通过单条 patch 复活 `city_main_menu_dlg` 中编译期被屏蔽的国旗按钮函数 `0xdfc528`（详见 [`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md) §1.4）；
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
