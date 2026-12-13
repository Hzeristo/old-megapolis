# Megapolis 4.07 玩法系统修复与单机化计划

更新日期：2026-12-13  
当前状态：**Phase A（扩地 + 全 5 房间持久化 + 单机免费银行直充 + 30 单机 NPC 每日赠礼）、Phase B（基建多阶段施工/材料仓库/升阶持久化）及 Phase C（机场 Lua 补丁 + 买飞机/升阶/航班派遣与落地收款）均已纯离线实机闭环验收；Phase C 其余交通项（公交/单轨/地铁）与 Phase D 待后续排期**  
依赖基线：[`APK-INTEGRATION-STATUS.md`](APK-INTEGRATION-STATUS.md)（已完成纯离线 1 级启动、真实时间/SQLite 存档、水面无锯齿、全中文、地图基础设施恢复、全 5 房间与银行/NPC 单机化闭环）

---

## 1. 四大核心系统现状盘点（经 `libaCity.so` + 静态表 + 后端实证）

| 系统 | 4.07 客户端引擎 (`libaCity.so`) | rev-83782 适配静态表 (`city_items_2_407.bin` / `city_hierarchy_407.yml`) | 本地后端 (`domain.py` / `legacy_xml.py`) |
|---|---|---|---|
| **公交车站** | **完整原生支持**（`bus_station_terrain_base`、`bus_design_department_city_factory_base`、`bus_transport_base`、`city_bus_station_buy_bus_page.yaml`） | **完整保留**：`bus_station_place` `(-28, 73)`（32 级，`86,900` 金币/3 绿钞）、29 级设计院、10 种巴士、10 个线路合同 | **施工/材料底座已打通，购车与派线待专项抓包验证** |
| **老机场 / 新机场** | **完整原生支持**：`buildsite_terrain_base`、`big_airport` / `big_airport_terminal`、`sqc_airport_transport_factory_base`、旅游岛/拉斯梅加斯机场均在（注：`airport_new_buildsite` 依赖的 `lua_mechanics_manager` 在 4.07 不存在） | **国际大机场 + 老经典机场均在**：`big_airport_place` `(-5, -44)`、`big_airport_runway_place` `(3, -56)`、`passenger_airplane1..10_place` 与航线合同均完整；`airport_new_plane` 的 `get_table_size` 与 `craft_helicopter` 空指针报错均已由 `abba_adapter.py` 幂等修补 | **已纯离线实机闭环**：买客机、分批仓库挂载材料多阶段升阶、航班派遣（`put`）、冷重启倒计时续算、到期落地结算（`state='4'` + `contract_output`）与 `pick` 收款全通过 |
| **地块与多区解锁** | **完整原生支持** `expand_base` 及 5 个常驻房间（Room 0 主城 / Room 1 采矿工业 28 级 / Room 2 旅游岛 33 级 / Room 4 拉斯梅加斯 38 级 / Room 5 雪城 25 级） | **已适配完成**：585 个 `expand_base` 边界嵌套键已修对、隐藏 10 块好友邀请 `*_invites`、保留原版地契 `*_acts` 与绿钞 `*_real` 档位；`city_hierarchy_407.yml` 将 Room 2 设为纯离线 33 级解锁；`object_images.city@2x.zip` 修补 `city_map_dlg.lua` 6 处 `is_enable_map_warp_tool` 恢复全屏 HD 世界地图；预缓存外围房间基础地表瓦片 | **已纯离线实机闭环（Phase A）**：`room_states` + `objects.room_id` + `POST /get_user_stat?change_room=1&view_room_id=<id>`，绿钞/地契扩地与全 5 房间切换、独立建路及跨冷重启留存全通过 |
| **单轨列车** | **完整原生支持**（`monorail_object_base`、`monorail_buildsite`、`monorail_object_free_base`、`is_megas_monorail_map_btn_available`） | **完整保留且实用**：主城（Room 0，10 级）4 个核心站 + 跨河/环线轨道 + 维护合同 + 3 种列车动画；拉斯梅加斯（Room 4，40 级）`gambling_monorail*` 全套均在 | **多阶段施工、材料持久化与跨房间 `room_id` 底座均已就绪，待专项实机抓包收口** |

---

## 2. 分阶段改造计划（待排期）

### Phase A：扩地与多房间持久化 + 单机化闭环（P0 — 已完成并纯离线实机验收）
1. **SQLite Schema 与多房间持久化 [已完成并实机验收]**：
   - 新增 `room_states(profile_id, room_id, zero_x, zero_y, size_x, size_y, bounds_json, unlocked, seeded)` 与 `objects.room_id`、`profiles.active_room_id` 原地自动迁移；
   - `gateway.py` 实现 `POST /get_user_stat` 优先读取 `view_room_id`（正确识别 `change_room=1` 布尔标志），`abba_adapter.py` 修补 `city_map_dlg.lua` 6 处未保护的 `is_enable_map_warp_tool()` 恢复全屏 HD 世界地图；实机纯离线走通全 5 房间（`0/1/2/4/5`）切换、独立种子化、Room 1 建路 `(115, 8)` 跨冷重启留存。
2. **扩地协议与原版档位保留 [已完成并实机验收]**：
   - 移除 `<country>` 人工合成 `room_information` 属性（避免覆盖 4.07 `sqc_field_bounds` 导致扩地商店空白与 `act_of_expanding` 报 `1041`）；隐藏 `*_invites` 好友邀请卡片、保留全部原版绿钞（`*_real`）与地契（`*_acts`）档位，实机验证 `city_expand11_real`（`11×11`）与 `city_expand13_acts`（`13×13`）及跨冷重启留存。
3. **单机免费银行直充与 30 单机 NPC 每日随机赠礼 [已完成并实机验收]**：
   - 仅靠 `repack_apk.py --offline-iap` 替换 `classes2.dex` Java `PaymentSystemGP_R3`（零 `libaCity.so` 修改），保留原版钱币/城市币档位并显示 `$0.00`，点击经 `POST /process?command=check_android_balance` 返回 `status=101` 即时到账并落库 `payments_log`；
   - 预置 30 位单机 NPC 邻居（`900001..900030`），每日随机派发 20 份建材与地契（支持心愿单加权、收礼/出售与跨日刷新）。

### Phase B：基建多阶段施工与材料仓库闭环（P0 — 已完成并纯离线实机验收）
1. **仓库 (`barn`) 与材料流转 [已完成并实机验收]**：
   - 打通 `inventory` ↔ `<barn>`（`<{type_name} id quantity updated_at/>`）、`apply` / `apply_item_from_barn` / `apply_item` / `buy_all_materials` / `complete_build` / `replace` / `create_to_barn` / `sell_barn`、数字 `type_id` `input_fill` 序列化与凑齐末件材料自动升阶；
   - 已在纯离线 4.07 实机通过桥梁升阶、客机 6/6 升阶及 `2/16` 半成品进度跨冷重启留存验证。
2. **单机材料获取闭环 [已随 Phase A 落地并实机验收]**：
   - 由 30 位单机 NPC 每日随机赠送 20 份建材/地契（可设心愿单提高命中率），缺口材料可直接在游戏内用免费银行充值的城市币按原版入口补买。

### Phase C：交通专项闭环与客户端小修（P1 — 机场部分已验收）
1. **修复主城新机场与直升机 Lua 脚本报错 [已完成并实机验收]**：
   - 已由 `abba_adapter.py` `--patch-object-images-zip` 幂等修补 `scripts2/airport_new_plane.lua`（`get_table_size`）与 `scripts2/craft_helicopter.lua`（`get_skins_manager()` 空值保护），实机零报错。
2. **交通运营指令**：
   - **机场买飞机/多阶段升阶/航班派遣与落地收款 [已完成并实机验收]**（`create` + `<field all="true">` 真 ID 同步、`put` / `put_contract`、`state='3'→'4'` 结算 + `contract_input`/`contract_output` 数字 `type_id`、`pick` 精确结算、`clean` 过期重置）；
   - **公交车购买/派线、单轨合同与地铁站台建设 [待实机抓包收口]**。
3. **补齐剩余零星交通/地图纯离线资产 [待按需补全]**：
   - 预缓存国际大机场/客机 3D 模型（如 `passenger_airplane_stage1_3d.nqm`）与路面交通 `*.nqm` 车辆模型、按需扩展 Room-0 外围与 Room 1/2/4/5 的 `earth_*` 地表瓦片。

### Phase D：2018 时代纯度与后续体验（P2）
- 评估裁剪或隐藏 rev-83782 中 2019～2026 后期活动/弹窗入口（保持 2018 白月光味）；
- 结合 RTX 5060 `-gpu host` / `scrcpy` 桌面壳或纯 Windows 原生前端，复用同一套 SQLite 权威后端。

---

## 3. 设计决策记录

1. **单机扩地与充值策略 [已拍板并落地 Phase A]**：
   - 保留原版全部钱币/城市币银行充值档位，单机化为点击免费到账（`$0.00`）；
   - 扩地保留原版绿钞（`*_real`）+ 地契（`*_acts`）门槛，隐藏好友邀请（`*_invites`）卡片；外围 4 个常驻房间保留原生等级解锁（Room 2 旅游岛纯离线设为 Lv.33）。
2. **基建建材单机获取方式 [已拍板并落地 Phase A]**：
   - 投放 30 位单机 NPC 每日随机赠送 20 份建材与地契（支持心愿单加权），不足时按原版入口使用城市币直接补足。
3. **机场形态取舍 [待 Phase D 视需要决定]**：
   - 当前保留 4.07 + rev-83782 的“主城新机场 + 国际大机场”双体系，均已纯离线跑通。
