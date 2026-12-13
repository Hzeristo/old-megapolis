# Megapolis 本地单机服务与工程组件规格书 (`COMPONENT-SPEC`)

版本：v1.1（模块化分层重构 + 多阶段施工/仓库/飞机航班纯离线闭环）  
更新日期：2026-12-13  
产品范围基线：[`SINGLE-PLAYER-SUBSTITUTE-SPEC.md`](SINGLE-PLAYER-SUBSTITUTE-SPEC.md)  
实战避坑与经验沉淀：[`ENGINEERING-LESSONS.md`](ENGINEERING-LESSONS.md)

---

## 1. 系统拓扑与分层边界

```text
+-------------------------------------------------------------------+
| Android API 28 Emulator (Megapolis_X86_API28, ARM Native Bridge)  |
|   Megapolis_4.07_native_static_signed.apk (零 libaCity.so 绕过)   |
|   - /sdcard/Android/data/com.socialquantum.acity/                 |
|       *.108 静态包 + city_items_2.bin.108 (407适配版)             |
|       textures_2.plist.108 (PNG直拉版) + city_earth.dat.108       |
|       font_zh.zip (stxihei.ttf + Code.strings.zh)                 |
|       preferences.txt (StaticObjects_Version=108, lang=6)         |
+---------------------------------+---------------------------------+
                                  |  adb reverse tcp:8765 -> tcp:8765
                                  |  HTTP/1.1 Keep-Alive (XML / 静态资源)
                                  v
+-------------------------------------------------------------------+
| Host Windows: rebuild/local_service/ (纯 Python 标准库 + SQLite)   |
|                                                                   |
|  [gateway.py]  HTTP/1.1 兼容网关、静态托管、CDN 写透缓存、SQA转ZIP  |
|       |                                                           |
|       +---> [legacy_xml.py]  4.07 XML 编解码 (barn/input_fill/    |
|       |                      contract_input|output/field all)     |
|       +---> [domain.py]      LocalAuthority 薄门面 (161行)         |
|                 |-- [repository.py]  唯一 SQLite/锁/可重入事务层   |
|                 |-- [catalog.py]     只读 49,059 物品目录查询层    |
|                 |-- [clock.py]       墙钟单调推进 & 惰性定时器结算 |
|                 |-- [handlers/]      命令注册表 (city/buildsite/   |
|                 |                    contract_flight/meta_ops)    |
|                 |-- [v1_api.py]      JSON v1 管理/前端 API 控制器  |
|                 +-- [models.py]      纯值对象与 complex_fill 解析  |
|                                  ^                                |
|  [server.py]  JSON 管理/前端 API  | (共用同一 LocalAuthority 实例) |
|                                                                   |
|  [abba_adapter.py] 离线资产编译器：city_items_2 / hierarchy / Lua  |
+-------------------------------------------------------------------+
```

**设计不变量**：
1. **单真值源与严格单向模块 DAG**：无论未来前端是 4.07 Android APK、桌面壳还是纯 Windows 原生前端，所有游戏经济、人口、时间倒计时、工地升阶、仓库库存与航班状态只由 `LocalAuthority` + SQLite 裁决；代码严格遵循无环分层：`models.py` ← `catalog.py` / `repository.py` ← `clock.py` ← `handlers/*` & `v1_api.py` ← `domain.py` ← `gateway.py` / `server.py`。
2. **单一事务与连接所有权**：`CityRepository`（`repository.py`）是唯一持有 SQLite 连接（`isolation_level=None`、WAL 模式、外键开启）、`RLock` 与可重入 `transaction()`（深度 0 `BEGIN`、嵌套自动 `SAVEPOINT`）的模块；仓库层之外**零裸 SQL**。
3. **纯标准库零第三方依赖**：`megapolis_local_service` 仅依赖 Python 3 标准库（`sqlite3`、`http.server`、`xml.etree.ElementTree`、`struct`、`zlib`、`zipfile`、`gzip`），开箱可跑。
4. **来源严格隔离**：原始冷备快照存于 `data/cdn_rev83782_snapshot/` 保持只读，所有 4.07 适配产物（`city_items_2_407.bin`、`textures_2_png.plist`、`object_images.city@2x.zip`、`font_zh.zip`）输出到 `data/rev83782-test-static-root/`，并统一标记为 `live-rev83782-sidechannel`。

---

## 2. 核心工程组件规格

### 2.1 `abba_adapter.py` —— 4.07 Named-Storage / Hierarchy 适配器与物品目录提取器

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/abba_adapter.py`](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py)
- **职责**：
  1. 修补 rev-83782 `city_items_2.bin`（`abba\x02`）相对 2018 4.07 的顶层（`72..148` 共 51 键）与嵌套容器（5 组子键）ID 偏移，并对 `auto_creatable_building_place` 及带前置依赖的 `building_place`（共 830 条）注入 `key 10436 = 1`（`AND` 模式），生成 `city_items_2_407.bin`；
  2. 将 rev-83782 拆分出的 `drawings.yml`（顶层 `drawing:` 节点，含 `auto_build_place`、`complex_objects`、建筑动画等）合回 `city_hierarchy.yml`，生成 `city_hierarchy_407.yml`；
  3. 解析 `abba\x02` 字符串表（`section_id = 500`）与全部对象段，导出供服务端 `CatalogRegistry` 使用的权威物品数值目录 `city_items_407_catalog.json`（`49,059` 条物品，含 `produce` key 69 [11,323 条]、`materials` key 53 [11,245 条]、`contracts` key 16 [2,053 条]、`cost_buy_game` / `cost_sell_game` / `build_exp` / `stage_length` / `type_id`）；
  4. `adapt_object_images_zip_for_407(zip_path)`（CLI `--patch-object-images-zip`）：对 `object_images.city@2x.zip` 幂等注入两处 4.07 Lua 兼容补丁：① `scripts2/airport_new_plane.lua` 补本地 `get_table_size` 兜底；② `scripts2/craft_helicopter.lua` 为 4.07 不存在的 `get_skins_manager()` 增加空值保护。
- **二进制格式契约**：
  - 文件头 8 字节：`b"abba\x02\x00\x00\x00"`；
  - 容器 tag 高 2 位定义计数字宽：`0x40` = `u8`、`0x80` = `u16`、`0xC0` = `u32`；低 6 位为类型（`0x00` dict、标量 `0x01/0x02/0x09` 1B、`0x04/0x05/0x08` 4B、`0x06/0x10` 8B）；
  - 字符串池位于根节 `key = 500`（`subkey 1` = UTF-8 strings blob，`subkey 2` = `u32 LE` offset 数组，均为相对池起始偏移，无绝对文件偏移）。
- **关键键位重映射表 (`REV83782_TO_407_TOP_KEY_MAP` + `REV83782_TO_407_NESTED_KEY_SPEC`)**：
  - `1..70` 与 `600..15000` 保持不变；`72..148` 整体前移 `-1`（其中 `134 → 131` 避免与 `135 → 134` 碰撞），同步重映射 5 组嵌套子键（`73→{74}`、`76→{77}`、`94→{93:{91,92}}`、`111→{112}`、`146→{147}`），不触碰 `12350` 等无关子树；
  - 核心实机影响键：`75→74` + `76→{77}`→`75→{76}`（修复 `sqc_city_buildingplace_info::read_from` 异常中止）、`87→86`（`stage_length` 冷却毫秒）、`86→85`（`extra_exp`）、`82→81`（`shop_department`）、`90→89`（`type_id`）、`95→94`（`water_consume`）、`96→95`（`water_produce`）、`97→96`（`width`）、`111→{112}`→`110→{111}`（`features`）、以及注入 `10436 = 1`（防止锁定活动基建绕过 `key 75`/`626` 前置校验）。
- **公开接口与 CLI**：
  - `adapt_city_items_for_407(src_path, dst_path) -> dict`：返回扫描对象数、顶层/嵌套重映射与 `10436` 注入统计（实测 `49,064` 对象、`529,524` 顶层键、`219,478` 嵌套键、`830` 条 `10436` 注入）；
  - `adapt_city_hierarchy_for_407(hierarchy_path, drawings_path, dst_path) -> dict`：无损合并 `drawings.yml` 至 `city_hierarchy_407.yml`（`8,097,843` B）；
  - `extract_catalog_from_abba2(city_items_path) -> dict[str, dict]`：导出完整物品数值表；
  - CLI：`python -m megapolis_local_service.abba_adapter <src_bin> <dst_bin> --export-catalog <catalog.json> --merge-hierarchy <city_hierarchy.yml> <drawings.yml> <city_hierarchy_407.yml>`。

---

### 2.2 分层领域服务（`domain.py` + `models.py` / `catalog.py` / `repository.py` / `clock.py` / `handlers/` / `v1_api.py`）

- **模块职责切分**：

| 模块 | 行数 | 单一职责与生命周期边界 |
|---|---|---|
| [`models.py`](../rebuild/local_service/src/megapolis_local_service/models.py) | 81 | `ServiceError`、`CommandContext`、常量、`safe_int`、`parse_complex_fill` / `format_complex_fill`（零依赖纯值层） |
| [`catalog.py`](../rebuild/local_service/src/megapolis_local_service/catalog.py) | 372 | `CatalogRegistry`：只读封装 v1 JSON 目录 + 4.07 49,059 条目录，提供 `resolve_type_name`、`type_id_for`、`required_materials`、`next_stage`、`available_contracts`、`material_cost`、`contract_spec` 及建筑类型判定 |
| [`repository.py`](../rebuild/local_service/src/megapolis_local_service/repository.py) | 941 | `CityRepository`：唯一 SQLite 连接、`RLock`、可重入 `transaction()`（`BEGIN` / `SAVEPOINT`）、原地 Schema 迁移、模板种子化与全量 CRUD（含仓库 `barn_id` 分配与倒序对象检索） |
| [`clock.py`](../rebuild/local_service/src/megapolis_local_service/clock.py) | 131 | `ClockAndTimerEngine`：单调墙钟推进与惰性倒计时结算（施工 `1→2/5`、住宅 `3→2`、商铺 `3/4→5`、工厂合同/飞机航班 `3→4`） |
| [`handlers/__init__.py`](../rebuild/local_service/src/megapolis_local_service/handlers/__init__.py) | 130 | `LegacyCommandRouter`：声明式命令注册表分发、`(profile_id, session_epoch, cmd_id)` 幂等去重、区分 `needs_resync`（拒绝纠偏）与 `field_sync_required`（新建对象真 ID 回写） |
| [`handlers/city_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/city_ops.py) | 384 | `create` / `mass_create`（置 `field_sync_required=True`）、`move`、`sell`、`clean`（区分商铺冷却与合同工厂/飞机过期重置至待机 `state='2'`）、`tick`、`mass_tick`、`pick`（住宅/工厂/航班分派）、`force_build` |
| [`handlers/buildsite_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/buildsite_ops.py) | 547 | 多阶段工地与仓库操作：`apply`、`apply_item_from_barn` / `apply_barn`、`apply_item`（`shop`/`barn`/`gift`/`request`）、`buy_all_materials` / `buy_all_items`、`complete_build` / `replace` / `complete_build_without_materials`、`create_to_barn` / `create_material`、`sell_barn`、`receive_item_from_barn`、`move_from_barn`、`move_to_shed`；凑齐阶段材料即自动推进 `cur_type → produce` 并累加 `max_population_increase` 差值 |
| [`handlers/contract_flight_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/contract_flight_ops.py) | 272 | 工厂生产合同与飞机航班全周期：`put` / `put_contract`（扣费、写 `state='3'` + `contract_id` + 航线多站 `route`）、`pick`（按 `cost_sell_game` / `build_exp` × `route_stops` 精确结算）、`force_contract`（置 `state='4'`）、`restore_contract`（置 `state='4'`）、`put_object` / `pick_object` |
| [`handlers/meta_ops.py`](../rebuild/local_service/src/megapolis_local_service/handlers/meta_ops.py) | 84 | `quest_list_accept`、`quest_accept`、`quest_inc_counter`、`quest_complete`、`save_settings` |
| [`v1_api.py`](../rebuild/local_service/src/megapolis_local_service/v1_api.py) | 291 | JSON v1 API 控制器（与 4.07 legacy 协议解耦） |
| [`domain.py`](../rebuild/local_service/src/megapolis_local_service/domain.py) | 161 | `LocalAuthority` 薄门面（支持上下文管理器 `__enter__`/`__exit__`，组合上述子模块并提供 `open_legacy_session` / `ensure_profile` / `apply_legacy_batch` / `type_id_for`） |

- **SQLite 数据表规格**：

| 表名 | 主键 | 核心字段与职责 |
|---|---|---|
| `profiles` | `profile_id` | 玩家数值（`coins`, `gold`, `level`, `exp`, `current_level_exp`, `next_level_exp`, `population`, `max_population`, `tax`, `respect`, `respect_level`）、时钟（`logical_time`）、版本号（`state_version`）、设置（`settings_json`）、自增号（`next_object_id`, `next_barn_id`）、会话代数（`session_epoch`, `last_cmd_id`） |
| `objects` | `(profile_id, object_id)` | 建筑/道路/飞机实例（`type_name`, `x`, `y`, `rotation`, `level`, `object_state`, `output_fill`, `input_fill TEXT` [存可读 `material:count,...`], `process_end_ms`, `contract_id` [存可读合同 `type_name`], `extra_attrs_json`） |
| `quests` | `(profile_id, quest_id)` | 任务状态（`status`, `counters_json`, `updated_at`） |
| `legacy_cmd_log` | `(profile_id, session_epoch, cmd_id)` | 4.07 命令幂等去重与审计日志（`command`, `uxtime`, `applied_at`, `result_json`） |
| `inventory` | `(profile_id, item_type)` | 仓库材料与物品库存（`quantity`, `barn_id`, `updated_at`，供 `<barn>` 与材料挂载扣减使用） |
| `npc_relations` | `(profile_id, npc_id)` | 3 个固定单机 NPC（`npc_01`～`npc_03`）的档案级独立关系状态 |
| `command_log` | `(profile_id, command_id)` | JSON API 幂等去重表 |

- **核心状态机不变量（均经 `libaCity.so` 反汇编与 4.07 实机核验）**：
  1. **档案种子化 (`seed_profile`)**：`apk_*` 档案首次创建时按 4.07 `assets/default_city.xml` 一次性种子化 54 个初始对象；非 `apk_` 单元测试档案保留原 2 对象基线。
  2. **墙钟惰性结算 (`ClockAndTimerEngine`)**：
     - 每次读取或执行命令前取 `max(logical_time, int(clock_source()))` 防时钟回拨；
     - 住宅 `state='3' → '2'`（恢复 `output_fill = population_increase`）；商铺 `state='3'/'4' → '5'`（可收金币/清理）；**合同工厂与飞机 `state='3' → '4'`**（可收货/落地收款 `pick`；`state='5'` 为过期报废态，触发 `clean` 复位至 `state='2'`）。
  3. **跨冷重启幂等与单事务会话 (`open_legacy_session`)**：`/get_user_stat` 在单事务内原子完成档案加载、递增 `session_epoch` 与时钟结算，避免多请求竞态。
  4. **客户端负临时 ID 同步与兜底**：`create` / `mass_create` / `receive_item_from_barn` 置 `field_sync_required=True`，网关下发 `<field all="true">` 使 4.07 将本地负临时 ID（如 `-1044088`）立即替换为正数服务端 ID；同时 `buildsite_ops` 与 `contract_flight_ops` 保留负数临时 ID 倒序匹配兜底以应对单批连续排队。

---

### 2.3 `legacy_xml.py` —— 4.07 协议 XML 编解码器

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/legacy_xml.py`](../rebuild/local_service/src/megapolis_local_service/legacy_xml.py)（316 行）
- **公开函数与协议约束（全部经 `libaCity.so` 反汇编与 4.07 实机验证）**：
  - `login_to_xml(profile_id, server_time)`：生成 `/get_user_id` 响应，**严禁在根节点输出 `status` 属性**（`libaCity.so` `0x1bb1f7c..0x1bb1f94` 存在即判错）。
  - `city_to_xml(city, template_xml, *, type_id_resolver=None)`：
    - `<barn>`（`0x1a25488`、`0x19d4280..0x19d4428`）：每次先清空模板子节点，按精确格式 `<{type_name} id="{barn_id}" quantity="{qty}" updated_at="{ts}"/>` 输出；
    - `<field>` `input_fill`（`0x148dbd6`、`0x14b9c9e`、`0x157bb02`）：通过 `type_id_resolver` 将 SQLite 可读 `material:count` 编码为 4.07 `atoi(key)` 要求的 **`{type_id}:{count},{type_id}:{count}`**；
    - `<field>` 活跃合同/航班（`0x148b580` `get_smart_contract_id`、`0x1492ddc`、`0x1493f50`）：将合同名解析为数字 `type_id`，`state='3'` 输出 **`contract_input="{type_id}"`**、`state='4'/'5'` 输出 **`contract_output="{type_id}"`**（同时保留 `contract_id="{type_id}"`）；
    - `process_end`：将 `process_end_ms` 换算为**相对剩余毫秒** `process_end="<remaining_ms>"`（`<= 0` 时省略）。
  - `command_ack_to_xml(profile_id, server_time, *, city=None, include_field=False, template_xml=None, type_id_resolver=None)`：
    - 正常提交返回轻量 `<country ... is_response_to_command="true"/>`（无 `<error>`、无 `<field>`）；
    - `include_field=True`（冷却违规纠偏 `needs_resync` 或新建对象真 ID 同步 `field_sync_required`）时附带 `<field all="true">...</field>` 与最新 `<barn>`。
  - `empty_social_xml(...)` / `error_to_xml(...)`：社交空态与结构化错误 XML。

---

### 2.4 `gateway.py` —— HTTP/1.1 兼容网关与静态资产服务

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/gateway.py`](../rebuild/local_service/src/megapolis_local_service/gateway.py)（660 行）
- **传输层规格**：
  - `GatewayHandler.protocol_version = "HTTP/1.1"`、`timeout = 30.0`，响应头固定 `Connection: keep-alive` + `Accept-Ranges: bytes`（支持 `206 Partial Content` / `416`）。
  - 按 MIME 条件 `gzip`：仅对 `>= 1024 B` 且非压缩格式（排除 `zip`/`png`/`jpeg`/`mp3`/`ogg`）启用有上限（64 项 FIFO）的内存缓存 gzip，避免无界内存增长。
  - 默认 `ThreadingHTTPServer(request_queue_size=64, daemon_threads=True)`。
- **路由矩阵**：

| 路径 | 方法 | 行为 |
|---|---|---|
| `/health` | GET | 返回服务健康 JSON（含 `legacy_gateway: true`） |
| `/v1/profiles`, `/v1/profiles/{id}/city`, `/v1/command` | GET/POST | 透传 JSON 管理 API（与 `server.py` 一致） |
| `/revision.xml`, `/revision.txt`, `/revisions.xml`, `/revisions2.xml` | GET | 返回带完整 11 国 `<localizations>` 的 `revision_info` XML |
| `/apps_ios.yml`, `/def_apps_ios.yml`, `/config/apps_ios.yml` | GET | 返回经 `localize_server_config()` 改写为本地端点的 YAML |
| `/get_user_id`, `/authorize_login`, `/find_user_id` | GET/POST | 创建/加载档案并返回 `login_to_xml` |
| `/get_user_stat`, `/get_info`, `/country` | GET/POST | 调用 `begin_legacy_session()` 并返回 `city_to_xml` |
| `/check_and_perform` | POST | 用 `parse_cached_commands()`（`keep_blank_values=True`）解析 `cached[i][*]`，提交 `apply_legacy_batch()` 并返回 `command_ack_to_xml` |
| `/sync_friends`, `/friends`, `/get_friends` | GET/POST | 返回 `empty_social_xml` |
| `/set_android_push_token`, `/track_*`, `/metrics`, `/log` | GET/POST | 返回空 `<response/>`（本地吸收不阻塞） |
| `/iCity/*` 及静态文件 | GET | 查找顺序：`static_root`（对 `city_items_2.bin` / `city_hierarchy.yml` / `city_earth.dat` / `iCity/textures_2.plist` 自动优先提供 `*_407` / `textures_2_png.plist` 适配产物）→ `cdn_cache_dir` →（若开启 `--cdn-upstream`）远程写透拉取（仅对非 `.nqm` 的 `SQA\x01` 如 UI `.zip` 转封装为 PKZIP；`.nqm` 保留原生 `SQA\x01`）并原子落盘缓存 → `/iCity/*` 未命中直接返回 HTTP 404（禁止回落空 `<dict/>` 污染客户端缓存），其余旧配置接口由 `static_fixture` 兜底 |

- **关键 CLI 参数**：`--host`、`--port`、`--db`、`--static-root`、`--server-config`、`--config-endpoint`、`--revision`、`--legacy-catalog`、`--cdn-cache-dir`、`--cdn-upstream`（留空即为纯离线模式）、`--log`、`--static-audit-log`、`--static-dump-dir`。

---

### 2.5 `server.py`、运维脚本与工具链分层

| 类别 | 组件路径 | 状态 | 职责说明 |
|---|---|---|---|
| JSON API 服务 | `rebuild/local_service/src/megapolis_local_service/server.py` | 现役 | 面向未来独立 Windows/Web 前端与自动化调试的纯 JSON HTTP 服务 |
| 运维启动脚本 | `scripts/{start_game,stop_game,start_gateway,seed_device,switch_language}.ps1` | 现役主线 | 统一的一键开玩、停服、设备预置与切语言入口（见 [`scripts/README.md`](../scripts/README.md)） |
| 资产离线预缓存 | `rebuild/local_service/tools/precache_assets.py` | 现役主线 | 解析 `textures.plist`、`city_items_2_407.bin`（`key 6`/`69` 传递链）与 `drawings.yml`（`:NNNN`、`complex_objects`、`custom_images`、`*_no_ff`），支持 `core-infra` / `all-nqm` / `earth-airport`（含 `earth_0_a_*` 停机坪）/ `earth-overlays` / `all-room0` 分域 Keep-Alive 并发预拉并自动修复误转 PKZIP 的 `.nqm` 为原生 `SQA\x01` |
| 环境/打包工具 | `rebuild/local_service/tools/{setup_android.ps1,repack_apk.py}` | 现役 | AVD 初始化（`Megapolis_X86_API28` API 28 x86）与 4.07 APK 最小配置重打包 |
| 逆向分析工具 | `rebuild/local_service/tools/{dump_native_binary.py,analyze_native_xrefs.py}` | 现役辅助 | `libaCity.so` ELF 段/导出符号/关键字符串 xref 自动化索引 |
| 原生重建底座 | `rebuild/native_layer/` | 储备/实验 | NDK 21.4 + CMake 3.22 原生 C++ 重建与二进制 patch 登记簿（4.07 主线零改 SO，无需启用历史诊断 patch） |
| 历史诊断脚本 | `rebuild/local_service/tools/{build_named_storage_probe.py,find_static_payloads.py}` | 历史归档 | 2026-10-06 无真实资源时期用于探测 `abba\x02` 语法与本地 payload 的一次性脚本，保留备查 |

---

## 3. 测试与验收门禁

1. **开发期回归守卫（`python -m unittest discover -s tests -v`，当前 14/14 通过）**：
   - [`tests/test_authority.py`](../rebuild/local_service/tests/test_authority.py)（5 项）：档案种子、建造/生产/收取与幂等、本地时钟防回拨、NPC 档案隔离、快照落盘。
   - [`tests/test_legacy_sync.py`](../rebuild/local_service/tests/test_legacy_sync.py)（9 项）：4.07 初始 54 对象种子与小木屋 `pick` 冷却防刷、汉堡店 `clean` 幂等重放与 SQLite 重启续算、`cached[i][*]` 解析与 `mass_create`/`move`/`sell`、`session_epoch` 跨冷重启 `cmd_id` 归零兼容、`abba_adapter` `72..148` 顶层+嵌套键位重映射、`key 10436 = 1` 注入与 `drawings.yml` 合并、**工地材料挂载/`<barn>` XML/数字 `type_id` `input_fill` 与升阶持久化**、**买飞机/多阶段升阶/多站航班派遣/到期 `state='4'` + `contract_output` 与 `pick` 结算**、以及 **`object_images.city@2x.zip` Lua 补丁幂等性**。
2. **功能终验门禁（唯一准出标准）**：
   - 必须在隔离 API 28 模拟器（`Megapolis_X86_API28`）上以**纯离线模式（未传 `--cdn-upstream`）**运行真实 4.07 APK，并经 `curr_console.log` / `curr_console_head.log` 与 `screencap` 实机截图双重核验。
