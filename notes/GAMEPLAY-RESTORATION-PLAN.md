# Megapolis 4.07 玩法系统修复与单机化计划（备忘 / 容后再议）

更新日期：2026-12-13  
当前状态：**Phase B（基建多阶段施工/材料仓库/升阶持久化）及 Phase C（机场 Lua 补丁 + 买飞机/升阶/航班派遣与落地收款）已实机闭环验收；Phase A（扩地与多房间）与 Phase C 其余交通项待后续排期**  
依赖基线：[`APK-INTEGRATION-STATUS.md`](APK-INTEGRATION-STATUS.md)（已完成纯离线 1 级启动、真实时间/SQLite 存档、水面无锯齿、全中文、以及地图基础设施恢复与 Room-0 贴图预缓存）

---

## 1. 四大核心系统现状盘点（经 `libaCity.so` + 静态表 + 后端实证）

| 系统 | 4.07 客户端引擎 (`libaCity.so`) | rev-83782 适配静态表 (`city_items_2_407.bin` / `city_hierarchy_407.yml`) | 本地后端 (`domain.py` / `legacy_xml.py`) |
|---|---|---|---|
| **公交车站** | **完整原生支持**（`bus_station_terrain_base`、`bus_design_department_city_factory_base`、`bus_transport_base`、`city_bus_station_buy_bus_page.yaml`） | **完整保留**：`bus_station_place` `(-28, 73)`（32 级，`86,900` 金币/3 绿钞）、29 级设计院、10 种巴士、10 个线路合同 | **施工/材料底座已打通，购车与派线待专项抓包验证** |
| **老机场 / 新机场** | **完整原生支持**：`buildsite_terrain_base`、`big_airport` / `big_airport_terminal`、`sqc_airport_transport_factory_base`、旅游岛/拉斯梅加斯机场均在（注：`airport_new_buildsite` 依赖的 `lua_mechanics_manager` 在 4.07 不存在） | **国际大机场 + 老经典机场均在**：`big_airport_place` `(-5, -44)`、`big_airport_runway_place` `(3, -56)`、`passenger_airplane1..10_place` 与航线合同均完整；`airport_new_plane` 的 `get_table_size` 与 `craft_helicopter` 空指针报错均已由 `abba_adapter.py` 幂等修补 | **已纯离线实机闭环**：买客机、分批仓库挂载材料多阶段升阶、航班派遣（`put`）、冷重启倒计时续算、到期落地结算（`state='4'` + `contract_output`）与 `pick` 收款全通过 |
| **地块与多区解锁** | **完整原生支持** `expand_base` 及 5 个常驻房间（Room 0 主城 / Room 1 采矿工业 28 级 / Room 2 旅游岛 33 级 / Room 4 拉斯梅加斯 / Room 5 雪城） | **585 个 `expand_base` 边界嵌套键已修对**，但 rev-83782 移除了纯金币扩地（`cost_buy_game=0`）：181 块为地契 `*_acts`、389 块为绿钞 `*_real`、10 块为好友邀请 `*_invites`、3 块为等级解锁；2022～2024 临时活动房（Room 113～136）已标记隐藏 | **待实施（Phase A）**：`legacy_xml.py` 当前 `<field bounds='...'>` 仍为 `45..54`（9×9），尚未实现 `expand` 与 `objects.room_id` |
| **单轨列车** | **完整原生支持**（`monorail_object_base`、`monorail_buildsite`、`monorail_object_free_base`、`is_megas_monorail_map_btn_available`） | **完整保留且实用**：主城（Room 0，10 级）4 个核心站 + 跨河/环线轨道 + 维护合同 + 3 种列车动画；拉斯梅加斯（Room 4，40 级）`gambling_monorail*` 全套均在 | **主城多阶段施工与材料持久化底座已就绪，跨房间 `room_id` 待 Phase A 补齐** |

---

## 2. 分阶段改造计划（待排期）

### Phase A：扩地与多房间持久化 + 单机扩地规则（P0）
1. **SQLite Schema 升级（原地自动迁移）**：
   - `profiles`（或新表 `room_bounds(profile_id, room_id, bounds_json)`）持久化每个房间的 `zero_x`/`zero_y`/`size_x`/`size_y` 及多区 `bounds`（`size_x`, `size_x_2..10` 等）；
   - `objects` 表增加 `room_id INTEGER NOT NULL DEFAULT 0`，并同步扩展 `legacy_xml.py` 按请求 `room_id` 输出对应房间对象与动态 `bounds`。
2. **协议命令补齐**：
   - 在 `domain.py` 实现 `expand`（或客户端扩地实际指令，需实机抓包确认精确命令名与参数）及房间解锁状态落库；
   - 实现 `max_population` / `water` / `power` / `level` / `exp` 升级曲线的权威计算与同步。
3. **单机扩地去社交化适配（待决策具体数值，见 §3）**：
   - 解决 `*_invites`（好友数限制）与 `*_acts`（地契获取）在纯单机环境下的卡死问题。

### Phase B：基建多阶段施工与材料仓库闭环（P0 — 核心闭环已验收）
1. **仓库 (`barn`) 与材料流转 [已完成并实机验收]**：
   - 打通 `inventory` ↔ `<barn>`（`<{type_name} id quantity updated_at/>`）、`apply` / `apply_item_from_barn` / `apply_item` / `buy_all_materials` / `complete_build` / `replace` / `create_to_barn` / `sell_barn`、数字 `type_id` `input_fill` 序列化与凑齐末件材料自动升阶；
   - 已在纯离线 4.07 实机通过桥梁升阶、客机 6/6 升阶及 `2/16` 半成品进度跨冷重启留存验证。
2. **单机材料获取闭环 [待后续按 §3 拍板]**：
   - 解决原版中依赖好友赠送才能拿到的建材（混凝土、钢梁、地契、公交/机场图纸等），提供合规的单机获取通道（金币购买 / 工厂生产 / 每日任务 / 固定单机 NPC 互赠）。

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

## 3. 容后再议的待拍板设计项

1. **单机扩地策略**：
   - 方案 1：保留原版地契机制，但让单机任务/NPC/商店可稳定用金币购买地契，并放宽好友邀请门槛；
   - 方案 2：通过 `abba_adapter.py` 为 `expand_base` 直接生成/恢复合理阶梯的纯金币扩地选项（保留绿钞/地契并行）。
2. **基建建材单机获取方式**：
   - 倾向“原味慢节奏（工厂/任务/NPC 周期产出 + 金币限购）”还是“宽松单机（建造面板支持金币替代/免费送材料）”？
3. **机场形态取舍**：
   - 保持当前 4.07 + rev-83782 的“主城新机场 + 国际大机场”双体系，还是需要进一步排查更早期老机场的残余资源？
