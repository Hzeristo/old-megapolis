# Megapolis 本地单机服务与工程组件规格书 (`COMPONENT-SPEC`)

版本：v1.0（对应 4.07 纯离线实机闭环）  
更新日期：2026-12-12  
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
|       +---> [legacy_xml.py]  4.07 XML 序列化与 ACK/重同步报文构造   |
|       +---> [domain.py]      LocalAuthority 权威状态机 & SQLite    |
|                                  ^                                |
|  [server.py]  JSON 管理/前端 API  | (共用同一 LocalAuthority 实例) |
|                                                                   |
|  [abba_adapter.py] 离线资产编译器：city_items_2 键位重映射 + 目录   |
+-------------------------------------------------------------------+
```

**设计不变量**：
1. **单真值源（Single Authority）**：无论未来前端是 4.07 Android APK、桌面壳还是纯 Windows 原生前端，所有游戏经济、人口、时间倒计时与存档状态只由 `domain.py` + SQLite 裁决。
2. **纯标准库零第三方依赖**：`megapolis_local_service` 仅依赖 Python 3 标准库（`sqlite3`、`http.server`、`xml.etree.ElementTree`、`struct`、`zlib`、`zipfile`、`gzip`），开箱可跑。
3. **来源严格隔离**：原始冷备快照存于 `data/cdn_rev83782_snapshot/` 保持只读，所有 4.07 适配产物（`city_items_2_407.bin`、`textures_2_png.plist`、`font_zh.zip`）输出到 `data/rev83782-test-static-root/`，并统一标记为 `live-rev83782-sidechannel`。

---

## 2. 核心工程组件规格

### 2.1 `abba_adapter.py` —— 4.07 Named-Storage 适配器与物品目录提取器

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/abba_adapter.py`](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py)（320 行）
- **职责**：
  1. 原位修补 rev-83782 `city_items_2.bin`（`abba\x02`）相对 2018 4.07 的对象属性键位偏移，生成 byte-length 完全一致的 `city_items_2_407.bin`；
  2. 解析 `abba\x02` 字符串表（`section_id = 500`）与全部对象段，导出供服务端 `LocalAuthority` 使用的权威物品数值目录 `city_items_407_catalog.json`（`49,059` 条物品）。
- **二进制格式契约**：
  - 文件头 8 字节：`b"abba\x02\x00\x00\x00"`；
  - 容器 tag 高 2 位定义计数字宽：`0x40` = `u8`、`0x80` = `u16`、`0xC0` = `u32`；低 6 位为类型（`0x00` dict、标量 `0x01/0x02/0x09` 1B、`0x04/0x05/0x08` 4B、`0x06/0x10` 8B）；
  - 字符串池位于根节 `key = 500`（`subkey 1` = UTF-8 strings blob，`subkey 2` = `u32 LE` offset 数组）。
- **关键键位重映射表 (`REV83782_TO_407_TOP_KEY_MAP`)**：
  - `1..70` 与 `600..755` 保持不变；`72..136` 整体前移 `-1`（其中 `134 → 131` 用于避免与 `135 → 134` 碰撞）。
  - 核心实机影响键：`87→86`（`stage_length` 冷却毫秒）、`86→85`（`extra_exp`）、`82→81`（`shop_department`）、`90→89`（`type_id`，清零 `ERROR read data with id'89'`）、`95→94`（`water_consume`）、`96→95`（`water_produce`）、`97→96`（`width`）。
- **公开接口与 CLI**：
  - `adapt_city_items_for_407(src_path, dst_path) -> dict`：返回总对象数与重映射键位统计（实测 `49,064` 对象、`332,731` 处键位）。
  - `extract_catalog_from_abba2(city_items_path) -> dict[str, dict]`：导出 `stage_length`、`abandoned_length`、`population_increase`、`extra_coins`、`extra_exp`、`cost_buy_game`、`water_produce`、`power_produce` 等字段。
  - CLI：`python -m megapolis_local_service.abba_adapter <src_bin> <dst_bin> --export-catalog <catalog.json>`。

---

### 2.2 `domain.py` —— `LocalAuthority` 权威状态机、墙钟时间引擎与 SQLite 存储

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/domain.py`](../rebuild/local_service/src/megapolis_local_service/domain.py)（1622 行）
- **职责**：
  - 管理多档案 SQLite 存档与原地自动 Schema 迁移（`_init_db()` / `_migrate_schema()`）；
  - 维护单调递增真实墙钟（`_sync_profile_clock()`）并在每次读/写前执行惰性倒计时结算（`_settle_timers()`）；
  - 处理 4.07 客户端批量命令（`apply_legacy_batch()`）与 JSON 管理命令（`handle_command()`）。
- **SQLite 数据表规格**：

| 表名 | 主键 | 核心字段与职责 |
|---|---|---|
| `profiles` | `profile_id` | 玩家数值（`coins`, `gold`, `level`, `exp`, `current_level_exp`, `next_level_exp`, `population`, `max_population`, `tax`, `respect`, `respect_level`）、时钟（`logical_time`）、版本号（`state_version`）、设置（`settings_json`）、自增对象号（`next_object_id`）、以及会话代数（`session_epoch`, `last_cmd_id`） |
| `objects` | `(profile_id, object_id)` | 建筑/道路实例（`type_name`, `x`, `y`, `rotation`, `level`, `object_state`, `output_fill`, `input_fill`, `process_end_ms`, `contract_id`, `extra_attrs_json`） |
| `quests` | `(profile_id, quest_id)` | 任务状态（`status`, `counters_json`, `updated_at`） |
| `legacy_cmd_log` | `(profile_id, session_epoch, cmd_id)` | 4.07 命令幂等去重与审计日志（`command`, `uxtime`, `applied_at`, `result_json`） |
| `inventory` | `(profile_id, item_type)` | 仓库物品库存（供 JSON API 与后续生产链扩展） |
| `npc_relations` | `(profile_id, npc_id)` | 3 个固定单机 NPC（`npc_01`～`npc_03`）的档案级独立关系状态 |
| `command_log` | `(profile_id, command_id)` | JSON API 幂等去重表 |

- **核心机制规格**：
  1. **档案种子化 (`_seed_profile`)**：`apk_*` 档案首次创建时按 4.07 `assets/default_city.xml` 一次性种子化 54 个初始建筑/道路对象；非 `apk_` 单元测试档案保留原 2 对象基线，保证向后兼容。
  2. **墙钟惰性结算 (`_sync_profile_clock` + `_settle_timers`)**：
     - 每次读取城市或执行命令前，取 `max(logical_time, int(clock_source()))` 防止系统时间回拨；
     - 扫描 `process_end_ms > 0 AND process_end_ms <= now_ms` 的建筑，按 4.07 客户端状态机完成自动转态：住宅 `state='3'` → `state='2'` 并恢复 `output_fill = population_increase`；商铺 `state='4'` → `state='5'`（可收税/清理）；建造/合同 `state='1'`/`'3'` 到期转就绪。
  3. **跨冷重启幂等会话 (`begin_legacy_session`)**：
     - 每次 `/get_user_stat` 递增 `profiles.session_epoch`，配合 `legacy_cmd_log(profile_id, session_epoch, cmd_id)`，既防止同一次会话内网络重试重复扣/发奖励，又完美兼容 4.07 每次冷启动将 `cmd_id` 重置为 `1` 的原生行为。
  4. **`apply_legacy_batch()` 已实现命令集**：
     - 冷却校验防刷：`pick`（住宅收人口/工厂收获）、`clean`（商铺收金币与清理），未到期直接拒绝并置 `needs_resync=True`；
     - 状态推进与建造：`tick` / `mass_tick`、`create`、`mass_create`（支持逗号分隔 `klasses`/`rotations` 与分号分隔含负坐标 `coords`）、`move`、`sell`、`put`（发起工厂合同）；
     - 任务与设置：`quest_list_accept`、`quest_inc_counter`、`quest_complete`、`save_settings`；
     - 其余无副作用元数据命令返回无错确认并记录日志。

---

### 2.3 `legacy_xml.py` —— 4.07 协议 XML 编解码器

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/legacy_xml.py`](../rebuild/local_service/src/megapolis_local_service/legacy_xml.py)（230 行）
- **公开函数与协议约束**：
  - `login_to_xml(profile_id, server_time)`：生成 `/get_user_id` 响应 `<country ...>`，**严禁在根节点输出 `status` 属性**（`libaCity.so` `0x1bb1f7c..0x1bb1f94` 存在即判错）。
  - `city_to_xml(city, template_xml)`：以 4.07 `default_city.xml` 为外框模板，动态写入 SQLite 持久化玩家属性与 `<field>` 内所有对象，将 `process_end_ms` 换算为**相对剩余毫秒** `process_end="<remaining_ms>"`（`<= 0` 时省略）。
  - `command_ack_to_xml(profile_id, server_time, *, city=None, include_field=False, template_xml=None)`：
    - 正常提交时返回轻量 `<country owner_id="..." user_id="..." server_time="..." time="..." is_response_to_command="true"/>`（无 `<error>`、无 `<field>`），客户端平滑确认队列并将状态灯置为绿标 `ONLINE`；
    - `include_field=True`（即服务端检测到冷却违规需纠偏）时附带 `<field all="true">...</field>` 强制客户端回滚对齐。
  - `empty_social_xml(...)` / `error_to_xml(...)`：社交空态与结构化错误 XML。

---

### 2.4 `gateway.py` —— HTTP/1.1 兼容网关与静态资产服务

- **文件路径**：[`rebuild/local_service/src/megapolis_local_service/gateway.py`](../rebuild/local_service/src/megapolis_local_service/gateway.py)（636 行）
- **传输层规格**：
  - `GatewayHandler.protocol_version = "HTTP/1.1"`、`timeout = 30.0`，响应头固定 `Connection: keep-alive` + `Accept-Ranges: bytes`（支持 `206 Partial Content` / `416`）。
  - 按 MIME 条件 `gzip`：仅对 `>= 1024 B` 且非压缩格式（排除 `zip`/`png`/`jpeg`/`mp3`/`ogg`）启用内存缓存 gzip，避免白压 PNG/ZIP。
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
| `/iCity/*` 及静态文件 | GET | 查找顺序：`static_root` → `cdn_cache_dir` →（若开启 `--cdn-upstream`）远程写透拉取 + 自动 `SQA\x01→PKZIP` 转封装并原子落盘缓存 → `static_fixture` 兜底 |

- **关键 CLI 参数**：`--host`、`--port`、`--db`、`--static-root`、`--server-config`、`--config-endpoint`、`--revision`、`--legacy-catalog`、`--cdn-cache-dir`、`--cdn-upstream`（留空即为纯离线模式）、`--log`、`--static-audit-log`、`--static-dump-dir`。

---

### 2.5 `server.py`、运维脚本与工具链分层

| 类别 | 组件路径 | 状态 | 职责说明 |
|---|---|---|---|
| JSON API 服务 | `rebuild/local_service/src/megapolis_local_service/server.py` | 现役 | 面向未来独立 Windows/Web 前端与自动化调试的纯 JSON HTTP 服务 |
| 运维启动脚本 | `scripts/{start_game,stop_game,start_gateway,seed_device,switch_language}.ps1` | 现役主线 | 统一的一键开玩、停服、设备预置与切语言入口（见 [`scripts/README.md`](../scripts/README.md)） |
| 环境/打包工具 | `rebuild/local_service/tools/{setup_android.ps1,repack_apk.py}` | 现役 | AVD 初始化（`Megapolis_X86_API28` API 28 x86）与 4.07 APK 最小配置重打包 |
| 逆向分析工具 | `rebuild/local_service/tools/{dump_native_binary.py,analyze_native_xrefs.py}` | 现役辅助 | `libaCity.so` ELF 段/导出符号/关键字符串 xref 自动化索引 |
| 原生重建底座 | `rebuild/native_layer/` | 储备/实验 | NDK 21.4 + CMake 3.22 原生 C++ 重建与二进制 patch 登记簿（4.07 主线零改 SO，无需启用历史诊断 patch） |
| 历史诊断脚本 | `rebuild/local_service/tools/{build_named_storage_probe.py,find_static_payloads.py}` | 历史归档 | 2026-10-06 无真实资源时期用于探测 `abba\x02` 语法与本地 payload 的一次性脚本，保留备查 |

---

## 3. 测试与验收门禁

1. **开发期回归守卫（`python -m unittest discover -s tests -v`，当前 9/9 通过）**：
   - [`tests/test_authority.py`](../rebuild/local_service/tests/test_authority.py)（5 项）：档案种子、建造/生产/收取与幂等、本地时钟防回拨、NPC 档案隔离、快照落盘。
   - [`tests/test_legacy_sync.py`](../rebuild/local_service/tests/test_legacy_sync.py)（4 项）：4.07 初始 54 对象种子与小木屋 `pick` 冷却防刷、汉堡店 `clean` 幂等重放与 SQLite 重启续算倒计时、`cached[i][*]` 解析与 `mass_create`/`move`/`sell`、`session_epoch` 跨冷重启 `cmd_id` 归零兼容。
2. **功能终验门禁（唯一准出标准）**：
   - 必须在隔离 API 28 模拟器（`Megapolis_X86_API28`）上以**纯离线模式（未传 `--cdn-upstream`）**运行真实 4.07 APK，并经 `curr_console.log` / `curr_console_head.log` 与 `screencap` 实机截图双重核验。
