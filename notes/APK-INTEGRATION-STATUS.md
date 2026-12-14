# APK 接入状态

更新日期：2026-12-14

> **历史背景（一句话）**：2026-10-05～06 无真实静态资源时期的单字节占位阻塞（`cannot load storage with requested version 2`）及合成探针阶段已全部结束，现由国际服免登录真实静态源（`live-rev83782-sidechannel`）+ 零 native 绕过 4.07 实机链路替代。

## 验证环境

- Android Studio：`D:\Android\Android Studio`；SDK / ADB / Emulator：`D:\Android\Sdk`；AVD：`D:\Android\Avd`
- Native 工具链：CMake `3.22.1`、Ninja、NDK `21.4.7075529`（`rebuild/native_layer/` 已验证 `armeabi-v7a` API 28 编译链可用）
- 实机运行环境：API 28 Google APIs x86 模拟器（`Megapolis_X86_API28`，ARM Native Bridge 加载 `armeabi-v7a`）

## 已打通的 4.07 实机接入事实（零 native 逻辑绕过）

- **原始基线**：`apks/Megapolis_4.07_22480.apk`（SHA-256 `30771660B24EED8A23E1832916B5D8712297E4028D92C6E7D3EA6C1C17493AAE`），正式 JADX/ELF/xref 审阅位于 `analysis/apk-dump/Megapolis_4.07_22480/`。
- **现役接入包**：`Megapolis_4.07_native_static_iap_signed.apk`（由 `repack_apk.py --offline-iap` 基于原始 4.07 重打包：改写配置 host 字符串槽指向 `127.0.0.1:8765/mobile_assets`、屏蔽 `client_images_bundle_task.available()`、在 `assets/init.lua` 的 `get_zoom_data()` 注入通用最小缩放下限覆盖 `min_zoom=0.14` / `minimum_ratio=0.85`，并在 Java `classes2.dex` 替换 `PaymentSystemGP_R3` 单机免费内购桥与 `ACountryView` 鼠标滚轮转双指缩放桥；**未改动 `libaCity.so` 任何解析、玩法或内购逻辑**；此前无离线 IAP 的基线包 `Megapolis_4.07_native_static_signed.apk` 保留备查）。
- **静态加载与 4.07 二进制键位适配**：
  - 本地冷备 `cdn-city-int-2.socialquantum.com` rev-83782 核心静态套件（`52/52` 文件，`48/48` `revision.xml` MD5 校验通过，存于 `.gitignore` 数据目录），并将 `SQA\x01` UI 包转为标准 PKZIP、剥离 `textures_2.plist` 中 `97,984` 条 `processed_format="sqi"` 为 `textures_2_png.plist`；
  - 通过反汇编 `libaCity.so`（`0x13bdf64`、`0x13f0540`、`0x1476804`、`0x154cd4c`、`0x154de7c`、`0x15c3fa8`、`0x175c9d8`、`0x1972608`）查明跨版本不兼容并全部经 `abba_adapter.py` 根治：① rev-83782 `city_items_2.bin`（`abba\x02`）相对 4.07 在 `72..148` 顶层与 5 组嵌套子键存在 `+1` 偏移；② rev-83782 将原属 `city_hierarchy.yml` 的 `drawing:` 段（含 `auto_build_place`、动画、`complex_objects`）拆分为 4.07 永不加载的 `drawings.yml`；③ rev-83782 移除 `key 10436` 导致 4.07 `building_place` 默认退化为 `OR` 模式；④ rev-83782 在 `rk=10200` 全局交通配置段（`10505..10508→10523..10526` 及子键）及巴士车辆/研究合同对象键（`10509..11079`）存在系统性偏移。现统一生成 `city_items_2_407.bin`（重映射 `529,833` 顶层键 + `219,964` 嵌套键 + `5,948` 交通配置键 + 注入 `830` 条 `10436=1`）与合并版 `city_hierarchy_407.yml`（`8.10 MB`），并由 `gateway.py` 与 `scripts/seed_device.ps1` 自动优先下发。
- **登录、进城、真实时间逻辑与 SQLite 离线存档验收（纯离线模式）**：
  - `rebuild/local_service/src/megapolis_local_service/` 已完成模块化分层重构并通过 31/31 单元测试（`models`/`catalog`/`repository`/`clock`/`handlers/*`（含 `transport_ops`）/`v1_api`/`domain`/`legacy_xml`/`gateway`/`abba_adapter`）：
    - `apps_ios.yml`、`revision.xml`（含全套 11 国 `<localizations>`）/`REVISION.txt`、`HTTP/1.1 Keep-Alive` + `Range (206/416)` + 按类型条件 `gzip`（修复 Windows `adb reverse` 下 >4 MB 资源报 `curl 18` 截断）；
    - `POST /get_user_id`（按 `libaCity.so` `0x1bb1f7c..0x1bb1f94` 移除根节点 `status` 属性）；
    - `POST /get_user_stat` / `/get_info` / `/country`（首次按 `default_city.xml` 种子化 `apk_*` 存档，后续动态输出 SQLite 权威状态 + 真实墙钟推进与惰性倒计时结算 + 推进 `session_epoch`）；
    - `POST /check_and_perform`（批量解析 `cached[i][*]`，原子执行 `pick` / `clean` / `mass_tick` / `create` / `mass_create` / `move` / `sell` / `put` / `quest_*` / `save_settings`，强制冷却防刷与 `(profile_id, session_epoch, cmd_id)` 幂等去重，返回 `<country ... is_response_to_command="true"/>` 清除离线积压）；
    - 本地 `/iCity/*` 磁盘缓存 + 仅对 `.zip` 执行 `SQA\x01→PKZIP` 转封装（`.nqm` 保持原生 `SQA\x01`，缺失 `/iCity/*` 返回 HTTP 404 防止空 `<dict/>` 污染缓存，支持纯离线零外网运行）。
  - **水面锯齿修复与全界面简体中文零改 SO 接入（已实机验收）**：
    - 替换错位的 4.07 小地图 `city_earth.dat`（`97×63`）为配套 `rev83782` 解压版 `city_earth.dat`（`312×207`，`1.06 MB`，4.07 原生完整支持），清掉旧错位缓存并预冷备主城周边 392 张海岸/河道 `earth_0_*` 瓦片后，西侧海湾、断崖与金黄沙滩零锯齿无缝衔接（`verify_water2.png`、`verify_offline_zh_water.png`）。
    - 反汇编确认俄区 SQS 包编译期关闭了 `USE_MULTIPLY_LOCALE`（主菜单语言按钮 `0xdfc528` 零调用），但底层 `sqc_language_controller` 完整工作；在 `revision.xml` 下发 `<localizations>`、将 `code.zh.strings` 以 `Code.strings.zh` 合包进高优先级外部字体包 `font_zh.zip`（含 `stxihei.ttf`）、预置 `*.zh.strings.108` 并写入 `language_selected_language=6`（提供 [`scripts/switch_language.ps1`](../scripts/switch_language.ps1) 一键切语），实机验收主城、主菜单、设置、商店与弹窗 100% 简体中文渲染（`verify_zh_full_{city,menu,settings}.png`、`verify_zh_shop_real.png`、`verify_offline_zh_coast.png`，`curl 18 = 0`、`ERROR read data with id = 0`）。
  - **地图基础设施恢复与主城全量预缓存（已纯离线实机验收）**：
    - 合并 `drawings.yml` 至 `city_hierarchy_407.yml`、补全 `72..148` 容器/嵌套键重映射、注入 `key 10436 = 1` 阻断 296 条后期活动/高阶基建在 1 级绕过前置自动建造，并将主地图（Room 0）全部 853 处基础设施的 `1,471` 个 PNG/PNG4/PLIST 贴图与动画（`167.2 MB`，离线缓存总计 `2,339` 文件）全量预冷备至 `data/cdn_rev83782_asset_cache/iCity/`；
    - 清空模拟器 `cache/` 目录后在**纯离线模式**冷启动实机验收（`verify_offline_infra_{city,airport,east}.png`、`clean_bridge_tap.png`）：初始保持纯净 1 级存档（`level=1, coins=41300, pop=1115/2125, water=9/20, power=36/90`），主城桥梁（点击正常弹出中文「桥梁框架」建造窗口）、采石坑、机场与航站楼、地铁枢纽与轨道列车、建筑动画及机械厂贴图全部高清显现，286 条本地贴图/动画请求零 PNG/PLIST 404。
    - 水电 HUD 准确显示 `9/lim:20`、`36/lim:90`，右下角状态变为绿标 **`ONLINE`**；
    - 连点 4 次小木屋（`8645139`）仅执行 1 次 `pick`（人口 `1115→1125`、经验 `6→7`、`obj->get_process_end(): 300000`），点击汉堡店（`8645154`）收金币 `41,300→41,305` 并进入 5 分钟冷却；
    - `am force-stop` 冷重启 45s 后重载，HUD 状态完整保留，小木屋 `8645139` 精确续算为 `255000ms`（目标时间戳 `1797101878000` 毫秒级一致）；第二次冷启动点击第二间小木屋（`8645140`）正常落库至 `population=1135, exp=9, session_epoch=2`。
  - **施工升阶、材料挂载、多阶段工地、买飞机与航班派遣全周期（2026-12-13 纯离线实机验收）**：
    - `abba_adapter.py` 扩展导出 `produce`/`materials`/`contracts` 并为 `object_images.city@2x.zip` 幂等修补 `scripts2/airport_new_plane.lua`（`get_table_size`）与 `scripts2/craft_helicopter.lua`（`get_skins_manager()` 空值保护），实机 `curr_console.log` 零机场/直升机 Lua 报错；
    - 经 `libaCity.so` ARM 反汇编 + 实机抓包对齐 4 处精确 4.07 协议细节：① `<barn>` 子节点格式 `<{type_name} id quantity updated_at/>`；② 仓库挂载真实命令名 `apply_item_from_barn` 及末件材料触发自动升阶；③ `<field>` `input_fill` 键为材料数字 `type_id`（`10015748:1,10015763:1`）；④ 合同工厂/飞机 `state='4'` 为落地可收款（`state='5'` 为过期报废）、合同数字 `type_id` 分别经 `contract_input`（`state='3'`）与 `contract_output`（`state='4'/'5'`）下发；
    - 隔离测试库纯离线实机走通完整闭环：买桥梁工地 `bridge_buildsite_v2` → `apply_item_from_barn` 挂 `rebar` 自动升阶为 `bridge`（`max_population +8,500`、`rebar 5→4`）→ 国际大机场买客机 `passenger_airplane4_buildsite`（`<field all="true">` 即时同步正数 ID `8645378`）→ 分 3 批挂满 6 件仓库材料自动升阶至 `passenger_airplane4_stage1`（2 级客机）→ `put` 派遣 3 小时航班 `air_walk2` → 强杀删本地缓存首次冷重启后界面准确显示「`2 级客机 / 工作中 / 剩余：2小时 51分`」→ 继续挂载 2 件二阶段半成品材料并推进航班到期二次冷重启 → 实机自动结算为 `state='4'` 黄色可收款图标，点击 `pick` 零报错入账 `+16,000` 金币 / `+110` 经验，打开升级弹窗准确回显跨重启保留的 `2 / 16`（`机身壁板 1/2`）进度。
  - **完工桥梁、国际机场 2D 及全部 3D `.nqm` 飞机/车辆贴图根治（2026-12-13 纯离线实机验收）**：
    - 查明 3 类贴图缺损根因并全数根治：① `gateway.py` 旧逻辑对缺失 `/iCity/*.plist` 回落 `static_fixture()` 返回 HTTP 200 空 `<dict/>` 污染客户端缓存，现改为 `/iCity/*` 缺失直接返回 HTTP 404；② 早期只爬了初始 `*_place` 导致遗漏 `:NNNN` 版本标签（如 `big_airport_place:9200`）、传递升阶阶段（`bridge_place → bridge_buildsite_v2 → bridge`）、`complex_objects` 子图层（`bridge:2100` → `bridge_complete_v1.png` + `bridge_up.png`）、`custom_images`、`*_no_ff`（`big_airport_stage1_1_no_ff.png`）与 3D `.nqm` 模型，现以可复用工具 [`tools/precache_assets.py`](../rebuild/local_service/tools/precache_assets.py) 一次性补全核心基建多阶段资源、机场走廊 `earth_0_*` 地表瓦片与全部 `647/647` 个 `.nqm`；③ 反汇编 `libaCity.so`（`0x21a22d4` / `0x1f51a9c` / `0x1f51c78`）实证 4.07 的 3D 纹理 GPU 上传器仅支持原生 `SQA\x01` 归档（无 PKZIP 回退），此前对 `.nqm` 误做 `SQA\x01→PKZIP` 转封装导致每帧打印 `[archive] invalid signature` 且未绑定 3D 纹理（把上一张 2D 精灵贴图错贴到飞机和路车上）。现已修正 `gateway.py` 与 `precache_assets.py` 仅转换 `.zip`、将全部 `647/647` 个 `.nqm` 还原为原生 `SQA\x01`；
    - 清空模拟器整个 `cache/*` 目录后在纯离线模式（并验证 `-gpu host` RTX 5060 ~56 FPS）冷启动实机目视验收：成品钢拱桥 `bridge`、金顶蓝玻璃航站楼 `big_airport_stage1`、混凝土跑道 `big_airport_runway_stage1`、全部未购绿色机位以及两架已购 3D 客机（`passenger_airplane4_stage1`、`passenger_airplane1_buildsite`）机身与地面半透明阴影均 100% 高清显示，零虚线框，`curr_console.log` 中 `[archive] invalid signature = 0`。
  - **国际机场混凝土停机坪及全部地表覆盖层恢复（2026-12-13 纯离线实机验收）**：
    - 反汇编 `libaCity.so`（`0xd277c0..0xd27814`）查明国际机场停机坪退化为绿草地 + 单行模糊白条的根因：4.07 期望 `city_earth.dat` 中 `overlays.<name>.variants.<variant>` 直接为行字符串数组 `[row0, ...]`，但 rev-83782 将全 7 房间 `30` 组覆盖层的 `85` 个变体统一包进了对象 `{"map": [...], "source_img": "Earth/overlay/flying_field.png", "source_img_offset": [0, 0]}`，导致 4.07 把 `source_img` 字符串本身当成第 1 行 ASCII 码减 49 拼出不存在的 `earth_0_a_20_1_0.sqi`..`earth_0_a_51_1_25.sqi`；
    - 实机联调同时暴露并规避两处隐藏隐患：① 4.07 的 `read_stream_to_string()`（`0x1f6a324`）以 8,192 字节分块读文件并在 `read()==0` 且 `eof()` 未置位时返回 `false`，导致任何大小恰为 `8192` 整倍数的文件加载失败（`adapt_city_earth_for_407` 现自动补换行避免整倍数）；② `gateway.py` 补充 `iCity/textures_2.plist → iCity/textures_2_png.plist` 与 `city_earth.dat → city_earth_407.dat` HTTP 优先映射，并同步修正 `scripts/seed_device.ps1` 的 `city_earth_407.dat` 与 `client_images_update` 路径；
    - 在 [`tools/precache_assets.py`](../rebuild/local_service/tools/precache_assets.py) 的 `earth-airport` 作用域补齐全部 `308/308` 张 `earth_0_a_*` 停机坪 PNG（并新增可选 `earth-overlays` 作用域）；纯离线冷启动实机验收，整个国际机场混凝土停机坪、黄色六边形机位框、滑行道、海边围栏、导航信标、航站楼与停在框内的两架 3D 客机全部高清呈现，`BOGUS_SQI_REQS = 0`。
  - **Phase A 扩地、全 5 房间持久化、单机免费银行直充与 30 单机 NPC 每日赠礼（2026-12-13 纯离线实机验收）**：
    - **流程 1（单机免费银行直充）**：实机点击原生 `+ 添加钱币和城市币` 入口，保留全部原版档位且价格显示 `$0.00`；购买 `50,000 钱币`（`com.socialquantum.acity.50000coins`，`41,300→91,300`）与 `50 城市币`（`com.socialquantum.acity.sq.50mega`，`3→53→103`）均经真实 4.07 路径 `POST /process?command=check_android_balance` 返回 `<payments><payment status="ok"/>`（客户端判定 `status = 101` / `PASSED verification`），弹窗提示成功并落库 `payments_log`（3 笔），跨冷重启精确留存；
    - **流程 2（30 位单机 NPC 邻居与礼盒）**：补齐 `<friends><friend>` 的 `first_name`/`last_name`/`full_name`/`alias`/`respect_level`/`active` 与 `<gifts><available>` 的 `quantity="1"`/`new="false"` 后，实机 `邻居`（`1/11` 页）完整渲染 NPC 名称，礼盒显示 `发送礼物 9`（`available gifts count: 9`）与 `已获得 20`，实机执行 `sell_gift` 扣礼入账（`91,300→91,400`，`20→19`）并跨冷重启留存；随后已将 30 位 NPC 抽离至可编辑配置 [`content/npc_roster.json`](../rebuild/local_service/content/npc_roster.json) 并统一换为纯英文国际服网名风格（`sleepy_crane92`、`miso_ramen_x`、`brick_goblin`、`vortex404` 等）；
    - **流程 3（绿钞与地契扩地）**：移除 `<country>` 人工合成 `room_information` 属性（避免覆盖 4.07 `sqc_field_bounds` 导致扩地商店空白与 `act_of_expanding` 报 `1041`）后，`商店 → 扩建` 清晰展示 8 页原版绿钞与地契卡片（零好友邀请卡）；实机依次走通绿钞扩地 `city_expand11_real`（`-3` 城市币，`room_states` Room 0 推进至 `44..55` `11×11`）→ 冷重启确认 `11×11` 消失、`13×13` 成为卡片 1 → 地契扩地 `city_expand13_acts`（`-5` `act_of_expanding`，推进至 `43..56` `13×13`）；
    - **流程 4（全 5 房间切换、独立建路与跨冷重启隔离）**：在 `gateway.py` 修正 `/get_user_stat` 优先读取 `view_room_id`（`change_room=1` 实际为布尔标志而非目标房间 ID）并在 `abba_adapter.py` 修补 `object_images.city@2x.zip` 中 `city_map_dlg.lua` 6 处未保护的 `is_enable_map_warp_tool()` 后，全屏 HD 世界地图零报错呈现全部 5 个常驻房间；实机依次进入 **Room 0（主城，247 对象）**、**Room 1（工业园区，279 对象，实机建路 `(115, 8)`）**、**Room 2（游客小岛，离线 33 级解锁，21 对象）**、**Room 4（特大游乐场夜间棕榈地形，62 对象）**、**Room 5（落基山脉雪地地形 + 欢迎奖励，6 对象）**；经过「Room 1 建路 → 切回 Room 0 → 强杀冷重启 → 切入 Room 5 → 切回 Room 1」全程验证，Room 0（`13×13` / 247 对象）与 Room 1（新建道路 `8645671` 位于 `(115, 8)` / 279 对象）完全隔离且精确持久化。
  - **Windows 桌面化一键壳（RTX 5060 + 无头模拟器 + `scrcpy 5.0.1` + 鼠标滚轮缩放，2026-12-13 实机与人工双重验收）**：
    - `Play_Megapolis_407.bat` / `scripts/start_game.ps1 -Desktop` 自动拉起纯离线网关、RTX 5060 `-gpu host` 无头模拟器并强制 `scrcpy 5.0.1` 复用 Android SDK `adb.exe`（D3D11VA 硬件解码 `1920×1088`、60 FPS，零 `adb reverse` 断链）；
    - `classes2.dex` 内 `ACountryView.onGenericMotionEvent` 拦截 `ACTION_SCROLL` 并合成双指缩放手势，实机截图与人工操作共同验证鼠标滚轮放大/缩小、左键点选/拖拽平移、纯英文网名邻居栏（`pinecone_hq` / `monorail_sam` / `boba_builder`）及关窗自动停服回收全部工作正常。
  - **全量离线贴图与商店资源冷备及零 404 巡检（2026-12-13 纯离线实机验收）**：
    - `gateway.py` 补齐 `decode_request_path()` 修复拉丁误解码 UTF-8 / 百分号编码的西里尔路径，并将 `SQA\x01→PKZIP` 严格限定为 `.zip`（`.nqm` 与 `.sqf` 保持原生）；`tools/precache_assets.py` 新增 `--scopes all-plist`、`--failed-log` 与 `--connect-ips`（直连 CloudFront 边缘并保留完整 TLS SNI 与证书校验），将 `textures.plist` 全部可下载资源与 `ui/splash_screen_images.city@2x.zip`（`982,882` B PKZIP）全量落盘至 `data/cdn_rev83782_asset_cache/iCity/`：**总计 `217,359` 文件 / `13.90 GB`**（`data/precache_all_failed.json` 仅余 `37` 条上游 S3/CloudFront 永久 `HTTP 403` 的历史废弃条目，瞬态失败 = `0`）；
    - 清空模拟器整个 `/sdcard/Android/data/com.socialquantum.acity/cache/*` 后以纯离线模式启动，逐一巡检 Room 0 地图、左侧任务栏（零 `?` 占位）、**全部 8 个商店页签**（`额外 85 页`、`住宅 178 页`、`生产 26 页`、`城市建筑 336 页`、`装饰 218 页`、`资源 15 页`、`资产 253 页`、`扩建 8 页`，视觉目检零转圈加载）与 Room 4 拉斯梅加斯；审计结果：`curr_console.log` 中 `/iCity/` 404 = `0`、`HALT marked as error` = `0`，网关 `338/338` 条唯一 `/iCity/` 请求全部本地命中。
  - **Phase C 交通系统（公交车站/汽车厂/大巴设计院、单轨列车与地铁）纯离线实机验收（2026-12-13）**：
    - **协议与静态表收口**：反汇编 `libaCity.so` 并沉淀 10 个新符号至 `native_symbols_407.json`（总计 64 个），在 `abba_adapter.py` 补齐 `rk=10200` 全局交通配置（`5,948` 处）及巴士车辆/研究合同对象键重映射；新增 `handlers/transport_ops.py` 与 SQLite `transport_sequences`/`transport_vehicles` 表，对齐 `<country bus_region="NorthAmerica" buses2="..." unlocked_items="..."/>`（秒制、`time_ro_repair`）、`<friend>` 4 项直属交通站布尔属性与 8 大区域距离表、`create(bus_transport2_contract)` 直入 `<barn>` + `create_bus(bus_item_id=26302)`，以及地铁 `key 10012` `extended_variants`；
    - **公交车站 (`bus_station_stage3`)、汽车厂 (`motor_works_stage2`) 与大巴设计院 (`bus_design_department_stage2`)**：实机验证墙钟自动结算 `bus 1` `state=1→2`（`READY 2000/2000, 14/14`）及 `pick_bus`（`+2,000` 金币 / `+14` 人口）；8 大区域国旗、国家名与绿色 `选择` 按钮全部正确渲染（零"没有公共汽车站"）；实机执行 `bus_route` + `send_bus`（`-560` 金币、`state 0→1`、`race 1→2`、`1小时59分` 倒计时）跨冷重启留存；购车弹窗 3 页（`摆渡车`/`长途汽车`/`市区公共汽车`）完整填充，实机花 15 城市币购买 `长途汽车`（`gold 503→488`，入 `<barn>`）并 `create_bus(bus_item_id=26302)` 停入 5 号车位（`公共汽车 3/10`，3D 客车实景渲染并落库 `transport_vehicles`）；汽车厂生产弹窗与设计院研发项目（`市区公共汽车设计`、`车身 0/4 级`、`1分 0秒`）均实机正常；
    - **单轨列车与地铁**：Room 0 高架 3D 单轨列车（`monorail_train_1_train/cart.nqm`）带阴影运行，`north_station_final (-14, 84)`、`traction_substation_final (-30, 89)` 与 `river_station` 高清呈现；实机收取到期 `monorail_maintenance`（`pick` `+79,400` 金币 / `+240` 经验，`state 4→2`）并派遣 `planning_passengers_volume`（`put` `-1,380` 金币，`state 2→3`，2h 倒计时持久化），切入 Room 4 拉斯梅加斯夜间地形无异常；`subway_train_a_stage1 (61, 79)` 实机收取 `subway_weekend2`（`+4,750`）并派遣 `subway_rush_hour2`（`-1,450`）落库。
  - **地图更广缩小倍率与任务直达建筑跳转链接（2026-12-13 纯离线实机验收）**：
    - **缩小倍率下调（零改 SO）**：经 `libaCity.so`（`0x01cf2968`、`0x01ed10dc`）确认 4.07 直接从 APK `assets/init.lua :: get_zoom_data()` 读取 `{minimum, minimum_ratio}` 并作用于 `milk_scroll_zoom_area`；`repack_apk.py` 新增 `patch_init_lua_zoom()`（`--min-zoom 0.14 --min-zoom-ratio 0.85`，较原默认 `0.228753` 视野大幅拉远且回弹极限 `0.119`）；重签安装后 `curr_console.log` 确认 `on_resume zoom data set from init script to (min=0.140000,...)`，实机双指缩至极限目视全景俯瞰河道、立交桥、主城、市政厅、游艇港与铁路站，零边界穿帮；
    - **任务跳转链接恢复（零改 SO）**：查明 rev-83782 导致任务栏丢失 `find_button` 放大镜跳转的三处静态拆分/移除——`quests_updates.yml :: quests_goals_updates` 从 `city_hierarchy.yml` 被拆出、`use_new_quest_hints` 缺失（`0x01368468`/`0x013685be`），以及 `city_options.yml` 移除了 `quest_goals_hints_templates:`（`0x01487c8c`）。现由 `abba_adapter.py` 合入 `765` 条 `quests_goals_updates`（跳过后期活动 `can_start_events:`）与 `use_new_quest_hints: true` 至 `city_hierarchy_407.yml`，并在 `city_options_407.yml` 补回全套 `quest_goals_hints_templates:`（覆盖 `field`、`field:create`、`event:*`、`barn`、`user`、`unlock`），同步由 `gateway.py` 与 `scripts/seed_device.ps1` 优先下发。
  - **经典生产建筑合同收取与 2018 4.07 商店/任务线纯净化（2026-12-13 纯离线实机验收）**：
    - **经典工厂合同收取修复**：反汇编 `libaCity.so`（`0x0148b1e4`/`0x0148b5ec`/`0x014e960e`/`0x0143e09e`/`0x014cabbc`）证实：与工地/客机工厂（`use_contract_attrs() == 1`）不同，`city_factory_base` 等 16 个直属 `sqc_factory_base`（`use_contract_attrs() == 0`）在 `state=3` 读 `input_fill`、在 `state=4/5` 经 `atoi(output_fill)` 读合同 ID，缺失 `output_fill` 会导致 `local_proc_pick` 报 `contract_id incorrect (= 0)`；补齐 `catalog.py` `FILL_CONTRACT_FACTORY_SUPERCLASSES`、`legacy_xml.py` 分流序列化及 `contract_flight_ops.py` 清除空闲 `output_fill=None` 后，实机 `machine_shop_new (8645157)` 与 `blamco_inc_new (8645158)` 双双一次收取成功（零 `contract_id incorrect` 报错、金币/经验正常入账并自动完成《为城市提供商品》），新开 `fresh_vegetables` 后在 `state=3` 冷重启亦零 `local_proc_tick` 报错；
    - **商店 4.07 纯净化与经典早期建筑恢复**：反汇编 `sqc_city_shop::enum_shop_building_by_shop_department`（`0x013a8934` → `0x013f8874` → `0x013a3468`）证实商店既按 `key 81`（`shop_department`）枚举又按 `key 82` + `key 10069` 过滤可用性；在 `abba_adapter.py` 中对 18 个后 4.07 不支持引擎类（`2,460` 项）清空 `shop_department` 与 `shop_available`，同时恢复被 rev-83782 下架的 `17` 个 2018 经典 Lv.1–Lv.9 住宅/城市建筑（`log_hut_new`、`brick_house_new_art`、`business_class_residential_building`、`school_new2`、`art_gallery_new_art` 等）；实机验证住宅商店首页直接展示 `木屋`/`砖房`/`商务房屋`，零绿布 `"Will be available in the next version."` 占位，且点击任务《城市正在不断发展！》的 `🔍 商店` 直达 `住宅 → 砖房` 购买页；
    - **2016–2018 经典任务线复活 (`city_quests_407.yml`)**：新增 `adapt_city_quests_for_407()`（`gateway.py` 与 `seed_device.ps1` 自动优先下发），在完整保留全部 YAML `&` 锚点前提下屏蔽 `707` 个后 4.07 2024 改版（`1020400..1020999`）/`10300xxx` 教程/`goal_rewards:` 崩溃（`0x010bf410`）/联网促销/不支持超类任务，复活 14 条 Lv.1–Lv.8 2016–2018 经典主线及 12 步经典老机场链（46 个任务全中文标题/剧情/目标、图标 100% 本地命中）；实机验证《城市正在不断发展！》《为城市提供商品》《重要物品》《新领域》《能源之都》及 Lv.8 经典机场链《祝你飞行愉快》全部正常显示、推进并领奖。
  - **经典基建去绿布、成就持久化、礼物无条件入库、GSM/铁路/环城高速全链闭环（2026-12-13～14，提交 `00cdb5c`..`1342abd`，纯离线实机截图验收）**：
    - 9 处被 `project_buildsite_base` 劫持的大陆/海岸基建与 7 处 `*_back` 隐藏列表重连回 2018 经典链，`apply_gift` 礼盒直挂工地升阶落库；
    - 完整实现 `<quests>` 与 `<country settings>` 持久化 + 4.07 原生 35 级经验表（冷重启 0 次重复弹窗成就），注入 `11114→{11115: 1}` 并拆分 `barn_gift` / `all_gifts_to_barn` 恢复收件箱全量材料无条件直入 `<barn>`；
    - 修复 GSM/Uber Telecom 与唯一收藏键偏移、恢复世界地图国际版全量快捷入口、将 67 段铁路 + 29 段单轨还原为 2018 经典铁轨/枕木/支撑轨材料、重连 `road_junction` / `transport_overpass` + 42 座环城高速枢纽，并重建 `"beltway"` 全局交通配置与 `11179/11180→11189/11190` 枢纽键，环城地图弹窗全量实机截图通过；
    - 沉淀常驻 ADB 视觉自动化工具 [`tools/emu_ui.py`](../rebuild/local_service/tools/emu_ui.py)（1:1 坐标网格、安全区防吞触、帧差 `NO-OP` 告警）。

## 下一里程碑

1. **Phase D Room 0 经典地标数据驱动化全量收口（Scope B — 进行中）**：将 `*_place` 派生、`skins:` 解包、`drawings.yml` 原结构保层修补与离线 `textures_2.plist` PNG 像素合图校验落地，一次性收口北部老机场对齐、西部家具厂完整森林/道路、3 个 `skins:` 地标、4 个立交桥构件、`missile_base_road` 与 166 条被注释经典区块的自动兼容恢复。
2. **可选打包迁移与远期 PC 原生前端评估**：利用已完备的 `13.90 GB` 纯离线资产库按需打包迁移至 `E:` 盘，远期评估复用同一 SQLite 后端的纯 Windows 原生等距渲染前端。

## 关联规格与经验文档

- 工程组件正式规格：[`COMPONENT-SPEC.md`](COMPONENT-SPEC.md)
- 工程实战经验与避坑手册：[`ENGINEERING-LESSONS.md`](ENGINEERING-LESSONS.md)
- 一键启停与设备预置脚本：[`scripts/README.md`](../scripts/README.md)

## 验收规则

真实 APK 在隔离模拟器中的运行日志与界面截图观察，是唯一功能验收依据；单元测试与接口检查仅用于回归定位。
