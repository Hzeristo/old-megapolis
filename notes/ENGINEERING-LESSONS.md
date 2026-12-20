# 4.07 工程约束与验收

[开发工具](../tools/README.md) · [协议与数据表](COMPONENT-SPEC.md) · [隔离检查](../scripts/README.md#隔离检查)

<a id="class-factory"></a>

## 一、4.07 客户端静态资产与引擎红线

1. **8,192 字节整倍数读取 Bug（`0x1f6a324`）**：`read_stream_to_string()` 按 8,192 B 分块读取，若文件体积恰好为 `8192` 的整数倍会误判失败。所有适配产物（`city_items_2_407.bin`、`city_hierarchy_407.yml`、`city_quests_407.yml`、`city_earth_407.dat`、`textures_2_png.plist`）均须确保 `len % 8192 != 0`。
2. **归档格式边界（`.zip` vs `.nqm`/`.sqf`）**：仅 UI `.zip` 包需由 `SQA\x01` 转标准 PKZIP；3D 模型 `.nqm`（`0x21a22d4`）与动画 `.sqf` 必须保留原生 `SQA\x01`，转 PKZIP 会导致 GPU 纹理上传失败并错贴上一帧 2D 图。缺失 `/iCity/*` 必须返回 HTTP 404，严禁回落空 `<dict/>`。
3. **4.07 类工厂与可见性约束**：
   - `sqc_city_class_factory` 的父类回退只有一跳。检查对象名直挂、父类、版本门槛及同版本优先级，详见[建筑类映射](BUILDING-CLASS-AUDIT.md#类映射规则)。未注册的超类可能显示棕布占位「下一版本可用」。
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
   - `/check_and_perform` 正常 ACK 只回轻量 `<country ... is_response_to_command="true"/>`，符合条件的单个铁路工地创建附 `<field all="false">` 和正式 ID，纠偏及其他全量同步附 `<field all="true">`。
   - 合同字段分流：16 个直属 `sqc_factory_base`（`use_contract_attrs() == 0`）走 `input_fill`（`state='3'`）/ `output_fill`（`state='4'/'5'`）且 `state='3'` 禁带 `output_fill`；工地/复杂工厂/客机（`== 1`）走 `contract_input` / `contract_output`。
   - `<friends><friend>` 须带 `first_name`/`last_name`/`full_name`/`alias`/`respect_level`/`active` 及 4 项直属交通站布尔属性；`<gifts><available>` 须带 `quantity="1"` 与 `new="false"`。
   - 银行内购走 `/process?command=check_android_balance`，响应 `<payments><payment status="ok|duplicate|failed"/>`（映射到 `101..105`），不带 `<field>`。
3. **传输层**：Windows `adb reverse` 不支持 TCP half-close，>4 MB 响应易触发 `curl 18`；`GatewayHandler` 必须保持 `HTTP/1.1` + `Connection: keep-alive` + 精确 `Content-Length`。

---

## 三、设备与存档隔离

- 默认玩家存档为 `rebuild/local_service/data/megapolis-live-verify.db`。实验使用新库或一致的隔离副本。需要复现旧档时，优先使用已有副本或 SQLite 一致性备份。直接复制活动库的单个 `.db` 会漏掉 WAL 中的提交。保留隔离前后的校验记录。
- [启动器与网关](../scripts/README.md#隔离检查)可能复用现有服务和设备。核对 AVD 序列号、DB 路径、端口、APK 构建与资源 revision。只在隔离设备上重置实验状态，注意旧的 `social_quantum_*_requests.xml*` 和 `*_state.xml*` 可能跨档回放。
- 设备端 `.108` 预置文件、`settings.ini` 及 `curr_console.log` 位于 `/sdcard/Android/data/com.socialquantum.acity/` 根目录。更换 `/iCity/*` 资源后检查设备缓存。修改 `preferences.txt` 前停应用。无头验收通过 `python tools ui -s <serial> ta-enable --relaunch` 启用客户端内置 TA 端口（`16863`）直接按地块坐标/对象 ID 定位与点击，**不再手动拖屏找坐标**；结束后执行 `ta-disable` 清理临时 `settings.ini` 与端口转发。
- 命令行默认用 PowerShell 7。双击入口仍使用 Windows PowerShell 5.1，改启动脚本要保留兼容性。5.1 的文本重定向会损坏二进制 PNG，截图和 TA 定位统一用[设备工具](../tools/README.md#镜头定位点按与截图)。

## 四、按改动验收

1. 测试范围见[服务回归](../rebuild/local_service/README.md)。优先覆盖通用行为、协议与跨文件约束。避免依赖整张建筑名单或经常变动的统计快照。
2. 坐标与贴图先离线合图，核对相邻建筑、道路、锚点与覆盖层。新机制、视觉或空间改动需在隔离 API 28 上跑离线客户端，检查实际交互、截图、`curr_console.log` 和网关请求。关注 HTTP 错误、Lua、贴图和读取失败。涉及持久化时冷启动复核余额、对象状态与倒计时。
3. 记录实测范围、失败与未验证项，结束后仅回收本次使用的后台进程。文档与离线工具改动验证对应入口即可。
