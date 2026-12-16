# Megapolis 4.07 工程守则与避坑速查 (`ENGINEERING-LESSONS`)

更新日期：2026-12-15  
仅保留当前维护、扩展房间/玩法及实机调试阶段**仍具指导意义**的底层硬约束；已完成的历史排障过程与字段偏移明细直接以 [`abba_adapter.py`](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py) 源码、`native_symbols_407.json` 与 `git log` 为准。

---

## 一、4.07 客户端静态资产与引擎红线

1. **8,192 字节整倍数读取 Bug（`0x1f6a324`）**：`read_stream_to_string()` 按 8,192 B 分块读取，若文件体积恰好为 `8192` 的整数倍会误判失败。所有适配产物（`city_items_2_407.bin`、`city_hierarchy_407.yml`、`city_quests_407.yml`、`city_earth_407.dat`、`textures_2_png.plist`）均须确保 `len % 8192 != 0`。
2. **归档格式边界（`.zip` vs `.nqm`/`.sqf`）**：仅 UI `.zip` 包需由 `SQA\x01` 转标准 PKZIP；3D 模型 `.nqm`（`0x21a22d4`）与动画 `.sqf` 必须保留原生 `SQA\x01`，转 PKZIP 会导致 GPU 纹理上传失败并错贴上一帧 2D 图。缺失 `/iCity/*` 必须返回 HTTP 404，严禁回落空 `<dict/>`。
3. **4.07 类工厂与可见性约束**：
   - `sqc_city_class_factory` 仅注册 238 个 C++ 类，且 `ClassLoader` 仅支持 **1 跳父类**；未注册超类会退化为棕布占位「下一版本可用」。
   - `drawing.auto_build_place*` 是固定地标自动生成的唯一入口；条目若同时在 `hierarchy: surrogate:` 下会被静默遮蔽，若在 `drawing.passive:` 下会失去点击交互。
   - `key 10436 = 1` 控制 `AND` 解锁模式（默认 `0 = OR`，会导致带前置的 1 级点位提前放行或 `moutain_decor_base` 永不隐藏）；`auto_creatable_building_place` 的 `key 6` 严格只能有 **1 个目标**；`key 121`（`0x014b8f80`）非零会静默禁用工地建造弹窗。
4. **YAML 与贴图层规则**：
   - `city_quests.yml` 大量使用 `&anchor` / `<<: *anchor`，屏蔽不兼容任务只能提高 `require: level 99999`，严禁删块。
   - `city_hierarchy_407.yml` 须合并 `drawings.yml` 与 `quests_updates.yml`（并设 `use_new_quest_hints: true`）；4.07 不识别后 2019 `skins: default: subitems:` 包装须解包；修改 `complex_objects` 时保留 `- forest:` / `- road:` / `- bg:` 子层且背景使用 `local_layer: -1/-3`。
   - 修改任何基地/地标对象名或阶段链时，须对照 `object_images.city@2x.zip :: scripts2/overlays.lua` 核验 `key 72`（`qtags`）与 `key 113`（`progress`）覆盖层触发契约。
5. **空间坐标与贴图对齐**：
   - 优先从现存 `*_buildsite` 自动派生坐标；无原生坐标的极少数对象，必须结合 `textures_2.plist` 锚点（`key 19`）+ [`tools/preview_layout.py`](../rebuild/local_service/tools/preview_layout.py)（`@2x` 步长 `+x=(+50,+25), +y=(+50,-25)`）并叠加完整周边建筑/道路（及 Wiki 原版参考图）做 0 像素核验，切忌仅看单栋图估坐标。

---

## 二、4.07 协议与权威状态机红线

1. **会话与时钟**：
   - 4.07 冷重启后 `cmd_id` 归 1，幂等主键必须为 `(profile_id, session_epoch, cmd_id)`。
   - `<field process_end>` 为**相对剩余毫秒**；`<country buses2>` 内计时为**秒**（含原厂字段拼写 `time_ro_repair`）。
2. **XML 严格约束**：
   - `/get_user_id` 根节点**严禁**出现 `status` 属性；`<country>` **严禁**输出人工合成的 `room_information` 属性（否则覆盖 `sqc_field_bounds` 导致扩地商店空白）。
   - `/get_user_stat` 切房间时 `change_room=1` 是布尔标志，目标房间严格以 `view_room_id` 优先、`room_id` 次之。
   - `/check_and_perform` 正常 ACK 只回轻量 `<country ... is_response_to_command="true"/>`，仅在需重同步时附 `<field all="true">`。
   - 合同字段分流：16 个直属 `sqc_factory_base`（`use_contract_attrs() == 0`）走 `input_fill`（`state='3'`）/ `output_fill`（`state='4'/'5'`）且 `state='3'` 禁带 `output_fill`；工地/复杂工厂/客机（`== 1`）走 `contract_input` / `contract_output`。
   - `<friends><friend>` 须带 `first_name`/`last_name`/`full_name`/`alias`/`respect_level`/`active` 及 4 项直属交通站布尔属性；`<gifts><available>` 须带 `quantity="1"` 与 `new="false"`。
   - 银行内购走 `/process?command=check_android_balance`，响应 `<payments><payment status="ok|duplicate|failed"/>`（映射到 `101..105`），不带 `<field>`。
3. **传输层**：Windows `adb reverse` 不支持 TCP half-close，>4 MB 响应易触发 `curl 18`；`GatewayHandler` 必须保持 `HTTP/1.1` + `Connection: keep-alive` + 精确 `Content-Length`。

---

## 三、开发工具链、模拟器与 Windows 5.1 速查

- **逆向与离线预览**：查 `libaCity.so` 统一用 [`tools/re_query.py`](../rebuild/local_service/tools/re_query.py) + [`tools/native_symbols_407.json`](../rebuild/local_service/tools/native_symbols_407.json)；查地物拼接用 [`tools/preview_layout.py`](../rebuild/local_service/tools/preview_layout.py)；模拟器截屏/点选/平移统一用 [`tools/emu_ui.py`](../rebuild/local_service/tools/emu_ui.py)（`1920×1080` 1:1 像素，安全拖拽区 `x ∈ [350,1550], y ∈ [240,820]`，`--grid` 读坐标，`pan` 换算等距方向，自动 `NO-OP` 帧差告警）。
- **ADB 与存档安全**：
  - 推送静态 `.108` 文件目标在 `/sdcard/Android/data/com.socialquantum.acity/` 根目录（非 `files/`），`curr_console.log` 亦落盘于此；替换 `/iCity/*` 资源需清空整个 `cache/*`。
  - 启动统一用 `adb shell monkey -p com.socialquantum.acity -c android.intent.category.LAUNCHER 1`；改 `preferences.txt` 前先 `am force-stop`；重置 DB 同步删 `social_quantum_*_requests.xml*` / `*_state.xml*`。
  - 真机测试**严禁直接操作玩家真存档 `data/megapolis-live-verify.db`**；克隆 WAL 存档用于隔离测试时须同时复制 `.db` + `.db-wal` + `.db-shm` 至 `scratch/`，结束后核验真存档 SHA-256 并回收全部网关与模拟器后台进程（`Port8765_LISTENING=False, EmuProcs=0`）。
- **PowerShell 5.1**：无 `&&`/`||`（用 `;` + `$LASTEXITCODE`）；严禁 `adb exec-out screencap -p > out.png`（文本换行会破坏 PNG）；多行 Python 通过单引号 here-string 经管道送入 `python -`。

---

## 四、精简验证原则

1. **自动化守卫只验通用引擎不变式**：`python -m unittest discover -s tests -v` 校验跨文件格式（`% 8192 != 0`、`city_earth_407.dat` 解包与 `flora` 缓存）、`overlays.lua` 动态覆盖、Room 0/1 依赖图可达与类工厂/材料/贴图动画一致性——**不在单测里堆砌具体建筑名单或魔法数字快照**。
2. **空间与贴图改动先离线合图，再按需真机复验**：新机制、视觉/坐标改动或里程碑收口在隔离模拟器纯离线跑通并目检截图与 `curr_console.log`（零 `HTTP >= 400`、零关键 Lua/Image/Read 报错）；已证通机制内的文档/重构改动不强跑无关模拟器流程。
