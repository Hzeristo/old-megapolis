# Megapolis 4.07 逆向与单机复刻工程实战经验手册 (`ENGINEERING-LESSONS`)

更新日期：2026-12-15  
适用对象：后续维护、扩展玩法、Windows 桌面化/原生前端迁移与同类旧网游单机化工程

本文只收录经本机反汇编、实机日志与截图**直接实证**的工程经验与避坑结论，不收录未经验证的猜测。

---

## 一、跨版本静态资产与二进制逆向经验

### 1.1 跨 8 年版本兼容：容器格式往往不变，真正致命的是中间枚举键 ID 偏移与结构拆分
- **现象**：未适配的 rev-83782 `city_items_2.bin`（`abba\x02`）能被 2018 4.07 零崩溃读完，但出现多类诡异症状：① 小木屋可以无限点加人口（冷却变成 `1ms`）；② 水资源 HUD 错显 `0 / lim: 9`；③ 启动日志刷屏 `ERROR read data with id'89'!!!`；④ 地图基础设施（桥梁、机场、地铁、采石场、电站等）全部不可见；⑤ 仅恢复 `drawings.yml` 后，新建 1 级城市被瞬间推升至 22 级（人口上限飙至 683K）。
- **根因**：
  1. **顶层 + 嵌套容器键位 `+1` 偏移（`72..148`）**：2018→2026 间 Social Quantum 在 ID `70` 与 `72` 之间插入新字段，导致整个连续对象属性段 `72..148` 及 5 处嵌套字典子键（`73→{74}`、`76→{77}`、`94→{93:{91,92}}`、`111→{112}`、`146→{147}`）整体 `+1` 偏移。其中 `75`（`arr_09`）顶撞了 4.07 `sqc_city_buildingplace_info::read_from`（`0x13bdf96`）的 `75→{76:str}` 依赖列表，抛出 C++ 异常导致跳过后续 `x`/`y`/`id`（`65`/`66`/`61`）读取；
  2. **`drawing:` 段从 `city_hierarchy.yml` 被拆分出为独立 `drawings.yml`**：反汇编 `0x13f0540..0x13f0778` 实证，4.07 的 `sqc_city_drawing_provider` 在 `load_hierarchy` 阶段直接从 `city_hierarchy.yml` 读取 `drawing.auto_build_place`（及 `_room_*`、动画、`complex_objects`），对每个条目调用 `set_flag28(true)` / `set_int36(room_id)`；rev-83782 拆分后 4.07 永不加载 `drawings.yml`，导致 `sqc_city_field::add_extra_objects`（`0x175cf94`）读到 0 个基建项；
  3. **`key 10436` 移除导致依赖校验退化为 OR 模式**：4.07 `sqc_city_buildingplace_info`（`0x13be056` / `0x175cbe2`）用 `key 10436` 控制解锁逻辑（`0=OR`、`1=AND`），构造函数默认 `0`。rev-83782 移除该键后，296 个带 `key 75`/`626` 解锁前置且 `level=1` 的后期活动 `auto_creatable_building_place`（如 `ancient_tower_chimes`、`ges_cliona`、`biomass_plant`）按 `(level <= 1) || False == True` 绕过前置校验，在 1 级直接自动建出成品建筑并连环触发 21 次升级。
- **解法**：在 [`abba_adapter.py`](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py) 中同步完成 ① `72..148` 全部 51 个顶层键 + 5 处嵌套子键重映射；② 对 `auto_creatable_building_place`（749 条）及带前置依赖的 `building_place`（81 条）共 830 条注入 `key 10436 = 1`（`AND` 模式）；③ 提供 `adapt_city_hierarchy_for_407()` 将 `drawings.yml` 合回 `city_hierarchy_407.yml`，并由 `gateway.py` 与 `scripts/seed_device.ps1` 优先提供 4.07 适配产物。
- **教训**：遇到“旧引擎能加载新版静态资源但数值/实体诡异”时，优先用目标版 `libaCity.so` 对应反序列化函数对照字段 ID、默认值与调用链，切勿仅凭现象猜测。

### 1.2 私有压缩纹理 403 时的“声明剥离”解法
- **现象**：公网 CDN 对旧 `/iCity/sqi/*.sqi` 返回 HTTP 403，但原图 `/iCity/<name>.png` 仍返回 200。
- **解法**：`textures_2.plist`（`abba\x03`）每条记录中 entry `id=18` 标记 `processed_format="sqi"`。剥离该字段（`97,984` 条）生成 `textures_2_png.plist` 后，未修改的 4.07 客户端自动按标准 PNG 路径拉图并正常渲染全部建筑，无需逆向转码 `.sqi`。

### 1.3 地表描述网格与瓦片必须同源同坐标系（水面 128×128 锯齿根因）
- **现象**：主城西侧水面出现笔直 90° 阶梯锯齿切口，且水里莫名出现断头公路与睡莲石头。
- **根因**：混用了 4.07 APK 原版 `city_earth.dat`（`97×63`，`offsetMap=[5809, 3861]`）与 rev-83782 CDN 的 `earth_0_*.png`（`312×207`，`offsetMap=[20053, 15057]`），坐标系相差 `(+111.28, +87.47)` 个瓦片。
- **解法**：反汇编确认 4.07 `earth_descriptor_room` 原生支持 `rev83782` 的 `city_earth.dat`（包括 `custom`/`overlays` 与任意 `ch - '0'` 字符编码）。切换为解压后的 1.06 MB 配套 `city_earth.dat` 并清理模拟器缓存中旧的 `earth_0_*` 文件后，海岸线、金黄沙滩与断崖立刻严丝合缝。

### 1.4 俄区单语言编译包零改 SO 汉化技巧
- **现象**：`Megapolis_4.07_22480.apk`（`com.socialquantum.acity`）设置与主菜单均无语言切换入口，且无视 OS 语言 `en` 强制启动为俄语 `ru`。
- **根因**：该 APK 编译期关闭 `USE_MULTIPLY_LOCALE`（`0x1cf8bda`/`0x1cf8c04` 将 `is_international` 与 `is_used_muliply_locale` 写死为 `0`，主菜单创建国旗按钮的函数 `0xdfc528` 零调用），且 APK `assets/` 仅内置了 `Code.strings.ru`。
- **零改 APK/SO 破局**：
  1. `gateway.py` 在 `revision.xml` 下发 `<localizations>` 激活底层 `sqc_language_controller` 全部 11 国语言枚举（`ru=1, en=2, de=3, ko=4, fr=5, zh=6, es=8, jp=9, pt=10, it=11, tr=12`）；
  2. 4.07 切到中文（`6`）时会自动挂载最高优先级外部 ZIP `iCity/ui/font_zh.zip`（用于读取 `stxihei.ttf`）；将 `code.zh.strings` 重命名为 `Code.strings.zh` 一并打进 `font_zh.zip`，即可在不重打包 APK、不改 `libaCity.so` 的前提下让全局按钮/菜单/设置/商店全部切换为简体中文；
  3. 通过 `preferences.txt` 写入 `language_selected_language=6` 生效（已封装至 [`scripts/switch_language.ps1`](../scripts/switch_language.ps1)）。

### 1.5 3D `.nqm` 模型必须保留原生 `SQA\x01`，严禁转为 PKZIP（飞机/车辆错贴 2D 贴图根因）
- **现象**：3D 客机（`etc/passenger_airplane_stage1_3d.nqm`）与路面 3D 车辆（`etc/car_*.nqm`）模型轮廓正确显示，但机身与地面阴影片上却错贴了上一帧绘制的 2D 建筑/图标贴图，且无论 `-gpu swiftshader_indirect` 还是 `-gpu host`（RTX 5060）均 100% 复现，`curr_console.log` 以 ~60 次/秒狂刷 `[archive] invalid signature`。
- **根因**：反汇编 `libaCity.so` 实证，4.07 对 UI 包（`.zip`）使用 `sqc_zip_bundle`（仅认 PKZIP），但对 3D `.nqm` 模型存在**两套不对称路径**——网格加载阶段会从 `sqc_archive`（`SQA\x01`）回退到 PKZIP，因此 3D 几何体能正常显示；而惰性 GPU 纹理上传函数 `0x21a22d4` 仅调用 `sqc_archive::open`（`0x1f51a9c` → `0x1f51c78` 硬校验魔数 `'S','Q','A',1`），**无任何 PKZIP 回退**！把 `.nqm` 转成 PKZIP 会导致每帧纹理上传返回 `nullptr`，OpenGL 沿用上次绑定的 2D `GL_TEXTURE_2D`。
- **解法**：`gateway.py` 与 [`tools/precache_assets.py`](../rebuild/local_service/tools/precache_assets.py) 仅对非 `.nqm` 的 `SQA\x01` 归档（如 UI `.zip`）执行 `sqa1_to_zip`，所有 `.nqm`（`647/647`）保留原生 `SQA\x01`；同时缺失 `/iCity/*` 资源必须直接返回 HTTP 404，绝不能回落空 `<dict/>`（否则客户端会缓存空动画 `.plist` 导致建筑退化成虚线框）。
- **缓存刷新铁律**：真机/模拟器重测替换过的 `/iCity/*` 资源时，切勿只删 `cache/` 下单个文件，必须整目录清空 `/storage/emulated/0/Android/data/com.socialquantum.acity/cache/*`，否则客户端内部缓存索引仍记录旧 revision 而不重新拉取。

### 1.6 `city_earth.dat` 地表覆盖层结构演变与 4.07 的 8,192 字节整倍数读取 Bug
- **现象**：国际机场跑道与航站楼贴图完好，但飞机下方停机坪却是大片绿草地，仅商务机机位下方有一条模糊白色长条，且网关收到 `earth_0_a_20_1_0.sqi`、`earth_0_a_48_1_1.sqi`、`earth_0_a_65_1_2.sqi` 等诡异请求。
- **根因**：反汇编 `0xd277c0..0xd27814` 实证，4.07 期望 `city_earth.dat` 中 `overlays.<name>.variants.<variant>` 直接是行字符串数组 `[row0, row1, ...]`；而 rev-83782 把全 7 房间 `30` 组覆盖层共 `85` 个变体全包进了对象 `{"map": [...], "source_img": "Earth/overlay/flying_field.png", "source_img_offset": [0, 0]}`。4.07 用整数下标 `[0..13]` 去索引该对象时，只有 `[1]`（`"source_img"`）是字符串，于是把 `"Earth/overlay/flying_field.png"` 的每个字符按 `ord(c) - 49` 算成了瓦片变体号（`'E'→20, 'a'→48, 'r'→65...`），其余 13 行全空！
- **连带发现 4.07 引擎级读取 Bug（`0x1f6a324`）**：`read_stream_to_string()` 循环 `read(buf, 8192)` 且只要 `read() == 0` 就直接返回 `false`；当文件字节数**恰好为 `8192` 的整数倍**（如首次生成的 `city_earth_407.dat = 294,912 B = 36 × 8192`）时，读完最后一块后 `eof()` 尚未置位、下一轮 `read()` 返回 `0` 导致整文件加载失败（`[earth_descriptor] failed load description file`）。
- **解法**：在 [`abba_adapter.py`](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py) 新增 `adapt_city_earth_for_407()`，解包所有 `variants.*.map` 为数组并强制确保输出长度 `% 8192 != 0`；同时 `gateway.py` 对 `city_earth.dat` 与 `iCity/textures_2.plist` 均优先提供适配产物，并在 [`tools/precache_assets.py`](../rebuild/local_service/tools/precache_assets.py) 的 `earth-airport` 作用域补齐全部 `308/308` 张 `earth_0_a_*` 停机坪 PNG。

### 1.7 `city_map_dlg.lua` 6 处漏保护 `is_enable_map_warp_tool()` 导致世界地图半屏截断
- **现象**：打开世界地图时整个地图缩在左下角（~0.67× 比例），标题残留英文占位 `"Open area"`，且点外围雪城/旅游岛热区错位；`curr_console.log` 报错 `[string "city_map_dlg"]:1248: attempt to call method 'is_enable_map_warp_tool' (a nil value)`。
- **根因**：rev-83782 的 `object_images.city@2x.zip :: city_map_dlg.lua` 引入了 4.07 `sqc_city_framework` 尚未实现的新方法 `is_enable_map_warp_tool()`；原厂作者在文件其余 7 处都写了 `if framework.is_enable_map_warp_tool and framework:is_enable_map_warp_tool() then`，却在 `build_zone()`（1233/1248/1270/1280/1290/1300 行）漏了 6 处空判断，导致 `draw_map()` 循环中途抛异常中断，后续缩放居中与外围房间热区初始化全部跳过。
- **解法**：在 [`abba_adapter.py`](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py) 的 `adapt_object_images_zip_for_407()` 中幂等补齐这 6 处存在性判断；重推 `object_images.city@2x.zip.108` 后世界地图立刻恢复全屏 1920×1080 HD 渲染，全部 5 个常驻房间热区与指北针/解锁度准确工作。

### 1.8 `city_items_2.bin` 交通配置与车辆/研究合同键位偏移、`.sqf` 原生规则与西里尔路径解码
- **现象**：① 公交车站路线界面未选中的好友行缺失绿色 `选择` 按钮，日志报 `can't get transport config for transport type: 'bus'`；② 购车弹窗空白，日志报 `[city_transport_buy_bus_controller::fill_buses] can't get sqc_city_bus_info_base for `；③ 大巴设计院研究时长显示异常；④ 部分带俄文西里尔字母的文件路径经 HTTP 请求后被按 Latin-1 误解码导致本地缓存未命中；⑤ 大量并发通过代理拉取 `all-plist` 触发 CloudFront 对单出口 IP 的 1 Mbps 限速。
- **根因与实证**：
  1. **`rk=10200` 全局交通配置段偏移**（`0x015c3fa8`/`0x015c2470`/`0x015c3810`）：rev-83782 中交通配置字典键相对 4.07 存在多组偏移——`10505..10508 → 10523..10526`（`+18`，缺失即导致 `create_route_select_cell` `0x0113d590` 找不到 `'bus'` 配置）、`10264..10279 → 10254..10269`（`-10`）、`10295→10285`、`10311→10301`、`11082→11084`（`+2`）、`11106..11111`/`11148`/`11152..11155`/`11286..11289`（`+10`）、`11346..11353`（`+20`）；
  2. **巴士车辆与生产/研究合同对象键偏移**（`0x0154cd4c`/`0x0154de7c`）：`10509..10512 → 10527..10530`（`+18`）、`10538 → 10556`（`produce_barn_item`，缺失使 `fill_buses` 取不到 `sqc_city_bus_info_base`）、`10539..10542 → 10557..10560`（研究档位时长）、`10543..10546 → 10561..10564`、`10550 → 10568`、`11072 → 11074`（`+2`）、`11076..11079 → 11078..11081`（`+2`）；
  3. **`.sqf` 动画与 `.nqm` 一样严禁转 PKZIP**：`gateway.py` 与 `precache_assets.py` 将 `SQA\x01→PKZIP` 严格限定为 `.zip`；同时 `gateway.py` 新增 `decode_request_path()` 正确还原被 HTTP 服务器按 Latin-1 误读的 UTF-8 及 percent-encoded 西里尔路径；
  4. **离线冷备限速绕开**：`precache_assets.py` 新增可选 `--connect-ips`（`_PinnedHTTPSConnection` 直连 CloudFront 边缘 IP 并保持完整 TLS SNI 与证书校验），在不走代理时可将吞吐从 ~0.13 MB/s 提升至 2.1+ MB/s。

### 1.9 地图缩放极限（`assets/init.lua`）与任务跳转链接（`quests_updates.yml` + `quest_goals_hints_templates`）
- **缩小倍率下调（零改 SO）**：`sqc_framework::create_game`（`0x01cf21c6`）→ `0x01cf2968` 会执行 APK 内 `assets/init.lua :: get_zoom_data(config)` 并把匹配到的 `{minimum, minimum_ratio, maximum, maximum_ratio, default}` 喂给 `milk_scroll_zoom_area::set_zoom_data`（`0x01ed10dc`）。注意 `min_zoom_rubber`（`[this+612]`）仅在 `minimum_ratio != 0.0f` 时才会更新为 `minimum * minimum_ratio`——因此在 `repack_apk.py :: patch_init_lua_zoom()` 中必须同时写入 `minimum`（默认 `0.14`）与 `minimum_ratio`（默认 `0.85`），既可将 1920×1080 视野从默认 `0.228753` 拉远至全景，又保证弹性回弹不卡死且保留原 `max_zoom`（`0.915`）。
- **任务直达建筑/建造跳转链接缺失根因（三环缺一不可）**：
  1. 与 `drawings.yml` 相同，rev-83782 将原属 `city_hierarchy.yml` 的 `quests_goals_updates:` 拆出至 `quests_updates.yml`，导致 4.07 `load_quests_goals_update`（`0x00c20f9c`）读到 0 条记录；
  2. `sqc_city_quests_processor::load_quests_updates`（`0x01368468`）从 `city_hierarchy.yml` 根部读取布尔键 `use_new_quest_hints`（`vfunc[63]` `0x013685be`），`city_quest_goals_dlg::create_cell`（`0x01092a60`）为 `false` 时直接跳过 `quest_goal_helper` 放大镜跳转按钮管线；
  3. `options_loader::load_quest_hints_templates`（`0x01487c8c`）在 `load_statics`（`0x00c19016`）阶段从 `city_options.yml` 读取 `quest_goals_hints_templates:`（`sqc_quest_goal_helper` `0x01cc9964` 按 `"<type>:<action>"` 或 `"<type>"` 查表，支持 `source`: `field`/`field_craft`/`shop`/`barn`/`social`/`material`/`visit_room`/`require`），而 rev-83782 移除了该节点。
- **解法与注意事项**：`abba_adapter.py` 仅抽离 `quests_goals_updates:`（跳过 `can_start_events:` 防止后期实时活动弹屏）并注入 `use_new_quest_hints: true` 至 `city_hierarchy_407.yml`，同时通过 `adapt_city_options_for_407()` 生成含全套 `quest_goals_hints_templates:` 的 `city_options_407.yml`。此外需留意：`0x01b9a1de` 打印的 `shop error: unable to fill shop item by type_name: X. no class factory` 是原厂拷贝粘贴报错文案，实际代表 `fill_shop_item()` 返回 `false`（常见于 rev-83782 新增的后期超类如 `infrastructure_buildsite_base`/`craft_mine_base` 在 4.07 类工厂中不存在）。

### 1.10 4.07 商店时代纯净化（双向过滤）与 `city_quests_407.yml` 锚点安全裁剪
- **单改 `key 82` 藏不住后 4.07 绿布物品，且 rev-83782 悄悄下架了 17 个经典早期建筑**：
  - 反汇编 `sqc_city_shop::enum_shop_building_by_shop_department`（`0x013a8934` → `0x013f8874` → `0x013a3468`）证实：4.07 先按 `key 81`（`shop_department`）字符串枚举，再校验 `key 82`（`[this+188] bit 2`）与 `key 10069` 可用标志；
  - 隐藏 18 个后 4.07 不支持引擎类（如 `residential_building_base`/`commercial_building_base`/`craft_mine_base`/`infrastructure_buildsite_base` 等 2,460 项）时，必须**同时**把 `key 81` 指向字符串表空串索引（`""`）并把 `key 82` 置 `0`（注意不可误伤 `airport_plane_city_factory_base` 与 `custom_road`，二者在 Lua 中有效）；
  - 反向踩坑：rev-83782 在引入 2024 改版建筑时把 `log_hut_new`、`brick_house_new_art`、`school_new2`、`art_gallery_new_art` 等 17 个 2018 经典 Lv.1–Lv.9 住宅/城市建筑的 `key 82` 与 `key 10069` 剥离了，导致点击经典任务《城市正在不断发展！》的 `🔍 商店` 报「无搜索结果」。在 `abba_adapter.py` 中对 `CLASSIC_407_SHOP_RESTORE_ITEMS` 注入 `key 82 = True` + `key 10069 = True` 即可完整复活早期商店与任务直达跳转。
- **`city_quests.yml` 严禁删除块，只能通过 `require:` 门槛屏蔽**：
  - `city_quests.yml` 大量使用 YAML 锚点（`&...`）与继承别名（`<<: *...`），直接删除不兼容任务块会破坏下游引用导致 4.07 解析中止；
  - `adapt_city_quests_for_407()` 仅改写目标块的 `require:` 列表（为 2024 改版 `1020400..1020999`、`goal_rewards:` 崩溃任务 `0x010bf410`、联网促销及不支持超类任务注入 `{type: user, klass: level, count: 99999}`），并将 14 条 2016–2018 经典主线及经典老机场链（`airport_quest` 改继承 `*quest` 并剥离 `event: "airport_event"`）干净复活；同时保持 `len(encoded) % 8192 != 0` 规避 4.07 流读取 bug。

### 1.11 GSM 通信、铁路/单轨与环城高速（Beltway）跨版本键偏移及全局配置重建
- **GSM / 唯一收藏配置偏移**：`unique_collections_config::read_from`（`0x015a6e70`）与 `sqc_uber_telecom_config::read_from`（`0x01594f38`）在 `rk=10200` 下分别偏移 `+21`/`+18`（`11356..11391`、`11539..11540`、`11648..11652`），对应对象属性键 `11367/11380..11384`（`+21`）与 `11640` 增益子树（`+18`）；未重映射时 4.07 的 10 区 GSM 信号塔与铁路/通信收藏全部失效。同时俄区 4.07 APK 编译期 `is_international == false` 会隐藏世界地图右侧的 GSM 与铁路快捷按钮，在 `city_map_dlg.lua` 与 `city_map_dlg_buttons.lua` 覆盖 `get_fast_move_button()` 即可零改 SO 恢复全部国际版快捷入口。
- **铁路/单轨建材与 `ClassLoader` 1 跳父类限制**：`sqc_railroad_buildsite_base_info::read_from_abba2`（`0x0153c57a`）读取的 `railroad_tags` 为 `key 11122`（rev-83782 为 `11112`，`+10`）；且 4.07 的 `ClassLoader` 仅做 **1 跳父类查找**，rev-83782 将工艺建材放在 `craft_materials:` 下导致 4.07 无法实例化，需把 `craft_line_material_base` 直接挂到 `materials:` 下，并将 67 段铁路与 29 段单轨的施工材料由后 2020 `trade_center_metall/wood` 还原为 2018 经典 `rails/sleeper` 与 `carrying_rail/monorail_support`。
- **环城高速地图弹窗全白根因（`city_beltways_controller` `0x01166486`）**：① rev-83782 删除了 `rk=10200 -> 10523` 中 `type == "beltway"` 的整条交通配置，导致 10 区标签、10 枢纽胶囊和总进度全部空白；② 50 个 `beltway_transportation_base` 对象的 `coins_limit`/`station_tag` 键从 `11189/11190` 偏移至 `11179/11180`（`beltway_smart_stage1..3` 上旧字典键 `11189` 需先腾挪至 `11199` 防碰撞）；③ 未建枢纽 `beltway_*_back` 缺少 `key 108`（`profit_coef`）会导致最大收益统计失真；④ 扩地收益系数浮点需加 `+1e-4` 偏置防止 IEEE-754 float32 在 `vcvt.s32.f32`（`0x011669dc`）处向下截断 1%。

### 1.12 Room 0 地标恢复铁律：`auto_build_place`、`skins:` 包装、YAML 子段隔离与离线 PNG 锚点合图
- **`drawing.auto_build_place` 是 4.07 自动生成固定地标的唯一入口**：仅向 `city_items_2.bin` 写入固定坐标的 `building_place` 或 `moutain_decor_base` 不会出现在地图上，对象名必须同时处于 `city_hierarchy.yml` 的 `drawing.auto_build_place` 活跃列表中。
- **4.07 不识别后 2019 `skins: default: subitems:` 包装**：`sqc_city_drawing_provider` 仅读取 `<obj>: subitems:`，对 `skins:` 包装块（如 `airport_terminal_stage1`、`postal_center`、`distribution_postal_point`、`city_market`）必须自动解包；且修改 `drawings.yml` 时必须严格跟踪当前子段名（`cur_drawing_subsec`），严禁跨段误改 `popup_offset_correction` 或 `road_links`。
- **严禁人肉拍脑袋填坐标或整块覆盖 `complex_objects`（2026-12-14 血泪教训）**：
  1. 凡 `*_buildsite` 仍存于 `city_items_2.bin` 的被删 `*_place`，其 `x/y/width/height/offset_x/offset_y` 必须直接由代码自动派生，严禁手抄 Python 字典；
  2. 修改 `complex_objects` 纹理时严禁手写简化块整段覆盖（此前手写 `first/second_furniture_workshop_place` 4 行覆盖块直接把原生的 `- forest:` 松树林子层删没了）；且背景子层（`- forest:` / `- road:`）必须使用 **`local_layer: -1` / `-3`**（而非与 `- main:` 相同的 `layer: -2`），否则后出现的 `- forest:` 会在同层画家顺序中反向盖住木屋主体；
  3. 对极少数原坐标被改写或删除的对象（如 `airport_terminal_stage1`、`airport_back`、`airport_road`），**严禁肉眼估坐标直接上模拟器**——必须先读取 `textures_2.plist` 的精确像素锚点（`key 19`）与尺寸（`key 20`），使用常驻离线工具 [`rebuild/local_service/tools/preview_layout.py`](../rebuild/local_service/tools/preview_layout.py) 按 4.07 `@2x` 等距步长（`+x=(+50,+25)`、`+y=(+50,-25)`，`top_left = origin(x,y) - anchor`）验证 **0 像素缝隙**，再进模拟器复验；同时须注意：旧版废弃装饰（如 `sawmill_forest_place (32,40)`）在纯绿底离线预览下看不出地形水体，实机落图会直接站进河道，务必结合 `city_earth.dat` 实机验收（其贴图 `sawmill_forest_place_v1` 本就是 `sawmill_place (32,37)` 的子层，不可单独激活）。

### 1.13 三大终局综合体（军事/科研/航天港）`auto_creatable` 单目标铁律与 `+21` 配置键偏移
- **`auto_creatable_building_place` `key 6` 严格只能有 1 个目标**：全表统计 rev-83782 `auto_creatable_building_place` 的 `key 6` 目标数分布为 `{1: 744, 0: 5}`；若同时写入 `cand` 与 `cand + "_real"` 两个目标，4.07 C++ 会直接抑制自动创建（实测曾导致 `spaceport_mission_control_center_place` 与多处原型工地不自动生成）。同时目标带 `cost_buy_game > 0`（如 `space_research_center_buildsite`、`fuselages_factory_buildsite`）时为原版点击购买地基而非免费自动生成。
- **多阶段建筑前置重连用 `stage1` 即可全阶段兼容**：4.07 所有经典多阶段建筑的 `key 72`（同族标签）均向下包含更早阶段，因此将 rev-83782 退役的 `*_project_stage3` / `*_craft_factory_stage3` 前置统一改写为经典 `stage1`，既能在 1 阶完工即解锁下游，又在升级至 `stage2..N` 后持续满足条件。
- **航天港/科研基地原型气泡全灰 `55% ✔` 四重根因（`0x015b0340` / `0x015bc074` / `spacecraft_prototype_bubble.lua`）**：
  1. `rk=10200 -> 10201 -> 10203` 内 `spaceport_config`（`11400→11421`）与 `research_base_config`（`11653→11671`）及其 49 个子键（`11401..11455`）整体相对 4.07 偏移 `-21`，同时航天港/科研合同与展台对象属性键（`11392..11451`）亦偏移 `-21`；未重映射时 `spaceport_config::read_from` 加载失败，Lua `spacecraft_prototype_bubble.lua:79` 抛空指针异常使 3 个任务槽停在 JSON 默认设计稿 `55% ✔`；
  2. 全部 102 处 `locked_*/unlocked_*_prototype_place` 的 `key 11436→11457` 被 rev-83782 改为后 2020 工艺名（如 `cargo_rocket_cs12` / `atmospheric_sounders_ap16`），须按其自带 `key 10551` 剥离 `_prototype` 还原为经典名（`cargo_rocket1` / `atmospheric_sounder1`）才能命中 `spaceport_config`；
  3. 51 处 `locked_*` 展台的 `key 626` 被 rev-83782 挪去 `key 11426`，导致 4.07 `spaceport_utils.lua::is_require_buildsites()` 返回 `false` 错进已解锁气泡而非「建造」原型弹窗，须还原为经典组件 `*_prototype_buildsite` OR 组，同时为 51 处 `unlocked_*` 注入 `key 10436=1`（防止 1 级提前在地图上生成成品飞船/探测器）并把 `key 753` 隐藏列表重连至经典完成态原型；
  4. `city_hierarchy.yml` 第 13616 行被注释的 `spaceport_prototype_buildsite_base` 须挂回 `city_buildsite_base:`，且 `drawing.passive` 中 `#research_base start..end` 168 行须解注释；另外模拟器直推静态文件时**目标目录是 `/sdcard/Android/data/com.socialquantum.acity/` 根目录而非 `files/` 子目录**（`curr_console.log` 亦落盘于该根目录，排查 Lua 报错首查此文件）。

### 1.14 地表覆盖层触发契约（`scripts2/overlays.lua` `key 72`/`key 113`）与四类渲染缺图总谱
- **现象**：2026-12-14 完成三大终局综合体 434 处建筑链恢复且本地缓存 100% 完整后，实机截图仍显示航天基地穿梭机、科研基地 `AP-16`/跨岛光桥与多数军事基地直接坐落在纯绿草地上，网关日志中仅见 `earth_0_g_*`（陆军基地），`cosmo`/`researchbase`/`airbase`/`mmbase`/`spacebase` 地面瓦片全未请求。
- **根因（跨文件触发契约断裂，`object_images.city@2x.zip :: scripts2/overlays.lua` + `city_items_2.bin` + `0x0175cbe2`）**：
  1. 4.07 客户端在进城与对象变更时执行 `scripts2/overlays.lua :: init_overlays()` / `check_overlays_changed()`，按 `quest_tags`（`key 72`）查找控制对象，并把 `object_info.progress`（`key 113`，rev-83782 为 `114`）传给 `field:update_earth_overlay(name, variant)`；一旦查不到匹配对象即调用 `remove_overlay(name)` 退回纯草地；
  2. **航天基地 `cosmo`（`earth_0_m_*` / `cosmos_back.png`，1,692 瓦片）**：`overlays.lua` 匹配 `spaceport_mission_control_center_{place,buildsite,stage1,stage2}`；`spaceport_mission_control_center_place` 改链自动生成 `space_research_center_buildsite` 后，后者 `key 72` 未保留 `spaceport_mission_control_center_buildsite`，生成瞬间即触发 `Overlay "cosmo" removed`；
  3. **科研基地 `researchbase`（`earth_0_j_*` / `research_base_bg.png`，1,465 瓦片）**：`overlays.lua` 匹配 `research_center` / `research_center_place`；但 rev-83782 将入口改名为 `research_base_center_place`（缺少 `research_center_place` 标签）且挂上了后置工艺工厂前置，导致 `0x0175cbe2`（`key 10436 = 1` AND 模式）把整个占位点隐藏，永远触发 `Overlay "researchbase" removed`；
  4. **全部 6 座军事基地（`groundbase` / `mmbase` / `airbase` / `navybase` / `submarinbase` / `spacebase`）**：rev-83782 双重破坏——① 将 6 处 `*_place` 的 `key 72` 改为 `*_project`、剥离 `key 113="place"` 并改为带 `key 75` 前置的 `auto_creatable_building_place`（使 `airbase` 433 瓦片 / `spacebase` 28 瓦片等 `variants.place` 初始地面在建前彻底隐身）；② 将经典链的 `key 113` 进度标签偷搬到后 2020 `*_project_*` 壳子上，导致 `submarines_base` 与 `military_spaceport` 全阶段 `key 113` 为空（永不出地面）、`missile_military_base` `stage1..4` 卡死 `stage0`、`ground_forces`/`air_forces`/`navy` 后期阶段退回 `stage1`。
- **历史四类缺图对照（避免再把不同层级的症状混为一谈）**：
  - 国际机场停机坪 → **第 1 层 `city_earth.dat` 解析格式**（`variants.*.map` 包装 + `8192` 整倍数读取 bug，见 §1.6）；
  - 三大终局综合体地面 → **第 2 层 `scripts2/overlays.lua` 触发契约**（`key 72` 标签 + `key 113` 阶段名 + `0x0175cbe2` 占位可见性，见本节）；
  - 北部老机场地面/航站楼 → **第 3 层 `auto_build_place` 对象注册 + `skins:` 解包 + 坐标锚点**（见 §1.12）；
  - 家具厂松树林 → **第 3 层 `drawings.yml :: complex_objects` 子图层与 `local_layer` 深度顺序**（见 §1.12）。
- **解法**：在 [`classic_407_room0_overlay.json`](../rebuild/local_service/src/megapolis_local_service/content/classic_407_room0_overlay.json) 外置 `earth_overlay_contract_patches` 并由 [`abba_adapter.py`](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py) 统一修补全部 33 个控制对象（补回 `key 72`/`key 113`、清除 `research_base_center_place` 倒挂前置、将 5 座锁定军事基地 `*_place` 恢复为 `building_place` + `require_mode=0`），并在 [`tests/test_legacy_sync.py`](../rebuild/local_service/tests/test_legacy_sync.py) 固化自动巡检测试 `test_earth_overlay_contracts_and_four_layer_rendering_gate`。纯离线实机验收确认 `curr_console.log` 全部打印 `Overlay "cosmo"/"researchbase"/"airbase"/"mmbase"/"groundbase"/"spacebase" changed`，航天港发射井/轨道、科研中心光桥接驳与空军沙漠机场跑道/铁丝网均 0 误差渲染、`1,555/1,555` `/iCity/` 零 404。

### 1.15 Room 0 建造入口依赖图可达性门禁、转化点位 `qtags` 清洗与 `key 121` 失效任务锁（`0x014b8f80`）
- **如何数学完备判定“是否缺失建造入口”**：不能靠肉眼在地图上盲找，而应将静态表视为**带 CNF 前置约束（`key 75` ∩ `key 626`）的依赖图**，从 Room 0 初始存档 + 可购商店出发做不动点迭代，在 [`tests/test_legacy_sync.py`](../rebuild/local_service/tests/test_legacy_sync.py) :: `test_room0_build_entrypoints_reachability_invariant` 固化 **8 条引擎不变式**：① `auto_build_place ∩ hierarchy.surrogate == ∅`；② `building_place ∩ drawing.passive == ∅`；③ 全部活跃点位目标存在、非禁用、4.07 238 工厂可实例化、`key 82/10069=True`、坐标对齐、`produce` 完整；④ `moutain_decor_base` `key 753` 隐藏链健康；⑤ 全图可达率 = 100%（仅允许同坐标限时活动重复体 `*_action_place`）；⑥ 零未覆盖固定坐标经典根建筑；⑦ 转化点位 `qtags` 不泄漏成品标签；⑧ 可达工地阶段 `key 121`（`is_locked_by_quest`）全为 0。
- **L4 实机捕获坑点 1（转化 `auto_creatable_building_place` 导致 1 级暴升 13 级）**：原被静态 `*_unlock` 锁死的活动 `auto_creatable_building_place`（如 `desert_tear_moisture_collector_place`、`thermo_nuclear_synthesizer_place`、`biomass_plant_place`、`power_geyser_place`、`magician_pyramid_place` 等）在 `key 72`（`qtags`）上自带**成品建筑的完工标签**；直接将其转成 1 级可见的 `building_place` 时，4.07 成就检测器会误以为玩家 1 级就建完了 7 座终局建筑，当场弹出 7 个成就并发放 `+7,000 EXP` 直接推升至 13 级。**解法**：所有转化的 84 处点位必须强制将 `key 72` 清洗为 `(place_name, "building_place")`，同时清除 37 处目标对象自身残留的双重 `key 626` `*_unlock`，并自动把 7 处被阉割成被动 `moutain_decor_base` 的地标从 `drawing.passive` 剥离。
- **L4 实机捕获坑点 2（`ship_event_stage1` 购入后点击无建造弹窗：`key 121` 任务锁 `0x014b8f80`）**：实机购买恢复后的经典邮轮救援 `ship_event_stage1` 后，点击仅弹出空标题蓝气泡「紧急情况」而打不开建材弹窗。反汇编 `libaCity.so` 实证 `sqc_buildsite_base::get_default_action`（`0x014b8ba4`）→ `can_build`（`0x014b90d4`）→ `is_locked_by_quest`（`0x014b8f80`）会读取 ABBA2 **`key 121`**（rev-83782 原始 `key 122`，存于 `[sqc_object_info + 352]`）；只要非零且对应任务（如失效限时活动任务 `20317/20319/20322`）既非活跃也非 `completed(4)`，即返回 `1` 静默禁用建造弹窗（无施工图标）。在 `abba_adapter.py` 中对 `ship_event_stage1..5` 与 `weather_control_center_stage2` 将 `key 121` 清零（注意避免 `CLASSIC_407_ITEM_CHAIN_PATCHES` 尾部的合成成本字典覆写覆盖已有键，改用 `setdefault` 合并），实机立即可见「点击以完成施工」并完整打开 5 阶 `Construction(1/5)` 建材面板。

---

## 二、4.07 协议与权威状态机踩坑经验

### 2.1 `cmd_id` 每次冷重启归零：幂等主键必须包含 `session_epoch`
- **坑点**：4.07 客户端在每次冷启动进入游戏时，会把上报命令的 `cmd_id` 重新从 `1` 开始计数。如果服务端把 `legacy_cmd_log` 主键设为 `(profile_id, cmd_id)`，第二次启动后的前 N 条玩家操作会被全部误判为“已执行重复命令”而静默跳过！
- **解法**：在 `profiles` 表维护单调递增的 `session_epoch`，每次 `/get_user_stat` 递增并把幂等主键设为 `(profile_id, session_epoch, cmd_id)`。单次会话内网络重试仍严格幂等，冷重启后正常落库。

### 2.2 `process_end` 是相对剩余毫秒，不是绝对时间戳
- 反汇编 `0x19bebe4..0x19bec40` 与 `0x19d1f14..0x19d1f96` 实证：`<field>` 对象 XML 属性 `process_end` 传入的是**距离当前时刻的剩余毫秒数**（到期或空闲时省略）。服务端 SQLite 内存储绝对截止时间戳 `process_end_ms`，序列化时动态计算 `max(0, process_end_ms - now_ms)`，可做到冷重启后倒计时毫秒级精确续算。

### 2.3 `/check_and_perform` ACK 切忌无条件回传 `<field>`
- 正常提交命令时，只需返回 `<country owner_id="..." user_id="..." server_time="..." time="..." is_response_to_command="true"/>`（不含 `<error>` 节点），客户端即可平滑清空 `commiting_requests` 并把右下角变为绿标 `ONLINE`；
- 只有服务端判定冷却违规/非法状态（`needs_resync=True`）时，才在 ACK 中附加 `<field all="true">...</field>` 触发客户端重同步，避免正常点击时画面抖动重刷。

### 2.4 `/get_user_id` 根节点严禁带 `status` 属性
- 反汇编 `0x1bb1f7c..0x1bb1f94` 实证：只要 `/get_user_id` 返回的 XML 根节点存在 `status` 属性（哪怕值是 `"ok"`），4.07 客户端都会判定登录报错。

### 2.5 `<country room_information="...">` 会覆盖 `sqc_field_bounds` 导致扩地商店全空
- **现象**：在 `<country>` 根节点输出人工合成的 `room_information` JSON 属性后，`商店 → 扩建` 变为空白，从仓库点地契（`act_of_expanding`）报错 `1041`，且同城加载对象数从 `1,419` 骤降至 `154`。
- **根因**：反汇编 `libaCity.so`（`0x17581e0..0x1758a70` `sqc_field_bounds::load_from_country_info`）实证，4.07 只要检测到 `room_information` 属性，就会先用它构造 `room_bounds_map` 并跳过 `<field bounds=...>` 回退（`0x19c7e40`）；不完整的合成 JSON 直接覆盖 `*(game+40)`，使 `field_bounds_get("size_x")`（`0x19d9044`）在商店扩地过滤（`0x13a49f0`）与地契检测（`0x1478bce`）中均返回失败。
- **解法**：`legacy_xml.py` 严禁在 `<country>` 输出 `room_information`，统一通过 `<field zero_x zero_y size_x size_y bounds="...">` 传递当前房间边界（已加单元测试回归守卫）。

### 2.6 4.07 银行内购真协议与零改 SO 单机免费直充
- **真实链路**：4.07 Android 银行购买不走 `/verify_purchase`，而是发 `POST /city_server_local/process` 携带 `command=check_android_balance&product_id=...&transaction=...`。客户端解析响应 `/country/payments/payment`（`0x19d55a6` / `0x19d5664`），把 `status` 字符串映射为整数枚举：`"ok"→101`、`"failed"→102`、`"duplicate"→103`、`"not_verified"→104`、`"service_unavailable"→105`，收到 `101` 即确认到账且响应不应包含 `<field>`。
- **零改 SO 方案**：仅在 `classes2.dex` 替换 Java 类 `PaymentSystemGP_R3`（`repack_apk.py --offline-iap`）拦截 Google Play Billing 返回 `$0.00` 档位与本地签收订单，再走上述原生 `/process?command=check_android_balance` 核验落库；若曾有未核验的残余交易留在 `preferences.txt`，下次点银行会自动重发并幂等恢复。

### 2.7 4.07 切房间真协议：`change_room=1` 是布尔标志而非目标房间 ID
- **坑点**：世界地图切房间不发 `check_and_perform`，而是发 `POST /get_user_stat?room_id=<旧房间>&change_room=1&view_room_id=<目标房间>`。切入 Room 1 时恰好 `change_room='1'` 与 `view_room_id='1'` 相同，容易误把 `change_room` 当作目标房间 ID——一旦从 Room 1 切回 Room 0（`room_id=1&change_room=1&view_room_id=0`）或切去 Room 2/4/5，就会被死锁在 Room 1！
- **解法**：`gateway.py` 解析目标房间严格以 `view_room_id` 优先、`room_id` 次之（冷启动仅传 `room_id=0`），绝不读取 `change_room` 作为房间号。

### 2.8 单机 NPC 好友名与可送礼物 XML 必填属性
- `<friends><friend>` 仅写 `name` 不够，4.07 客户端读取 `first_name` / `last_name` / `full_name` / `alias`（同时附带 `respect_level="1"` 与 `active="true"`），缺省全部退化显示为 `"玩家"`；
- `<gifts><available>` 子节点必须带 `quantity="1"` 与 `new="false"`，否则客户端把可赠送礼物数解析为 `0`（`发送礼物` 页空白）。

### 2.9 Phase C 公交、单轨与地铁实机协议细节
- **`buses2` 计时器单位是秒，且含原厂拼写 `time_ro_repair`**：与 `<field process_end>` 的毫秒制不同，`<country buses2="...">` 中的 `total_time`、`process_end`、`time_ro_repair`（注意原厂确实拼作 `ro` 而非 `to`，见 `0x0154787e`）全部以**秒**计。
- **`<friend>` 必须写 4 个直属交通站布尔属性 + 精确 8 大区域**：`0x00c74de8` 直接从 `<friend>` XML 属性读取 `have_bus_station="true"`、`have_train_station="true"`、`have_international_port="true"`、`have_big_airport="true"`（光塞进 `social_params` 不生效，会导致公交路线页全部提示"没有公共汽车站"）；同时 `bus_region` 必须严格落在 `city_items_2.bin` 距离矩阵定义的 8 个区域内（`WestEurope`, `EastEurope`, `SouthAmerica`, `Asia`, `Australia`, `NearEast`, `Africa`, `NorthAmerica`，玩家默认 `"NorthAmerica"`），`country_name` 需匹配 `regions_map` 否则 `0x015c46ec` 会统一回落成俄罗斯国旗。
- **购车弹窗走两段式 `create(contract)` → `<barn>` + `create_bus(bus_item_id)`**：在公交车站购车弹窗买长途汽车时，客户端先发 `command=create&klass=bus_transport2_contract&x=0&y=0`（服务端必须走 `CatalogRegistry.instant_contract_create_spec()` 扣城市币、加经验并把 `bus_transport2` 放进 `<barn>`，**切不可在 `(0,0)` 生成实体建筑**！），紧接着发 `command=create_bus&item_id=<station>&bus_item_id=26302` 按数字 `type_id` 消耗 `<barn>` 库存并把新巴士停入车站空位。
- **地铁扩展合同藏在 `key 10012`（`extended_variants`）**：地铁站按站点差异化的合同成本与收益不在顶层普通合同字段里，而在 ABBA2 `key 10012` 的 `extended_variants` 子表中，需由 `abba_adapter.py` 与 `catalog.py` 联合导出与查询。

### 2.10 经典生产建筑合同 XML 分流：`input_fill` / `output_fill` vs `contract_input` / `contract_output`
- **现象**：家居用品厂（`machine_shop_new`）、百叶窗厂（`blamco_inc_new`）等经典生产建筑合同读条完成后，点击收货气泡无法收取，`curr_console.log` 报 `sqc_factory_local_proc_mixin::local_proc_pick contract_id incorrect ( = 0)`。
- **根因**：反汇编 `libaCity.so`（`0x0148b1e4`/`0x0148b5ec`/`0x014e960e`/`0x0143e09e`/`0x014cabbc`）证实 4.07 的合同属性读取按虚函数 `vfunc[226]`（`use_contract_attrs()`）分流：
  - 工地/复杂工厂/客机/交通站（`vfunc[226] == 1`）因 `input_fill` 已被施工材料占用，故从 `contract_input`（`state='3'`）与 `contract_output`（`state='4'/'5'`）读取合同 ID；
  - 直属 `sqc_factory_base` 的 16 个经典生产建筑超类（`city_factory_base`、`factory_farm_city_factory_base`、`slotable_population_increase_factory_base` 等，`vfunc[226] == 0`）则分别从 `input_fill`（`state='3'`）与 `atoi(output_fill)`（`state='4'/'5'`）读取合同 ID；且 `local_proc_tick`（`0x014cabbc`）严格校验 `state='3'` 时 `output_fill` 必须为空（否则报 `output fill is not empty`）。
- **解法**：`CatalogRegistry.uses_fill_contract_attrs()` 识别该 16 个超类，经 `legacy_xml.py` 在 `state='3'` 输出 `input_fill="{type_id}"` 并移除 `output_fill`，在 `state='4'/'5'` 输出 `output_fill="{type_id}"` 并移除 `input_fill`，空闲 `state='2'` 清理 `output_fill=None`（省略输出 `output_fill="0"`）。

### 2.11 「该建筑物将在下一版本中可用」全图根治（`sqc_city_class_factory` 238 类 vs 24 个后 4.07 超类）
- **现象**：部分地图基础设施（如水坝 `hpc_hydroelectric_buildsite`、工艺仓库 `craft_materials_shed_stage1`）及按旧任务建造的蜂窝住宅（`apartments_honeycomb_stage1`）显示为大块棕色帆布，点击提示「该建筑物将在下一版本中可用」（`*CommonWillBeAvailable`）。
- **根因**：反汇编 `sqc::info::sqc_city_class_factory`（`0x013c06cc`，共注册 238 个 C++ 类）与 `vfunc[2]`（`0x013e004c` 回退 `"not_implemented"` → `sqc_city_unknown_object_info` `0x013e1b90`）并核对 4.07 实机 `[ClassLoader]` 告警，证实全库 48,940 对象仅 24 个后 4.07 超类缺失工厂类；映射到全图 2,087 个 `building_place` 上恰好只有 22 处受影响：
  1. **9 处经典基建被 `project_buildsite_base` 劫持**：水坝、供水系统、污水处理厂、水站、太阳能电厂、潮汐电站、海水淡化厂、海上要塞、失落海湾在 rev-83782 中被改指向后 4.07 `project_buildsite_base`，但它们原版 2018 4.07 多阶段链（`hps_buildsite→hps_hydroelectric5→hps_hydroelectric6`、`water_system_buildsite→water_system_stage4`、`wwtp_buildsite→wwtp_stage4` 等）及贴图、经典建材、经典任务引用仍完整保留在 `city_items_2.bin` 中；
  2. **3 处纯后 4.07 地图点位**：`craft_materials_shed_place`、`train_platform_place`、`truck_station_place` 对应 4.07 不存在的工艺仓库/货运站台系统；
  3. **`residential_building_base`（蜂窝住宅等）与 `commercial_building_base`（10 座环城高速商业终点 `beltway_*_project_stage4`）**：仅缺 `city_hierarchy.yml` 父类映射及基础冷却/收益键，其高清贴图已全部本地冷备。
- **解法**：`abba_adapter.py` 重绑全部 9 处经典基建点位与前置依赖、重绑 7 处 `*_back` 背景占位的 `key 753` 隐藏列表并对全部含 `key 753` 的对象注入 `key 10436 = 1`、将 3 处后期点位移出常驻房间（`room=99, level=99999`），并在 `city_hierarchy_407.yml` + `city_items_2_407.bin` + `catalog.py` 将 `residential_building_base→house_base`、`commercial_building_base→leisure_base`（商店仍保持隐藏）；`repository.py :: migrate_legacy_unsupported_objects()` 在会话载入时自动幂等迁移既有旧存档对象。
- **自动截图实机验收额外捕获的两处关键隐蔽缺陷**：
  1. **`moutain_decor_base` 背景占位遮挡工地且截走点击（`0x01476d52` / `0x00cd54aa` / `0x0175cbe2`）**：rev-83782 为 7 处大陆基建配了同坐标的 `moutain_decor_base` 背景（如 `hydroelectric_power_station_back` `(24,48)`、`water_system_back` `(35,49)`），其 ABBA2 `753→{754→{755}}` 隐藏列表由 4.07 `sqc_city_object_info::read_from`（`0x01476d52`）原生读入 `[info+896]`（`vfunc[59]` `0x00cd54aa`）并在 `0x0175cb0e..0x0175cb78` → `0x00c96280` 校验；但该列表原仅填了后期 `hpc_hydroelectric_*` 名称，且 `moutain_decor_base` 继承 `building_place` 默认 `key 10436 = 0`（OR 模式：`level(1) <= player_level || key753_ok(0)` 恒为真），导致背景永不隐藏、盖死 `hps_buildsite` 并把点击截成空蓝气泡。在 `abba_adapter.py` 同步重绑 `CLASSIC_407_DECOR_HIDE_REWIRE` 并对所有 `bool(hide_str_offs)` 对象注入 `key 10436 = 1` 后，未解锁时正常显示地形背景、一旦经典工地出现即自动隐去；
  2. **工地 `来自礼物` 走 `apply_gift(gift_id + item_id + klass)` 而非 `apply_item`**：实机点击水坝施工弹窗中的 `来自礼物` 按钮时，4.07 客户端发送 `command=apply_gift&item_id=8645307&gift_id=7000022&klass=blueprint`；此前 `handle_apply_gift()` 仅把礼物塞进 `<barn>` 而忽略 `item_id`，导致客户端本地升阶但 SQLite 仍停留 `hps_buildsite`。修复 `handlers/social_gift_ops.py :: handle_apply_gift()` 识别 `explicit_gid + target item_id` 并复用 `buildsite_ops._attach_and_maybe_upgrade()` 后，3 次点选 `来自礼物` 即精确落库升阶至 `hps_hydroelectric5` 并通过冷重启视觉验收。

### 2.13 `<quests>` 持久化、原生 35 级经验表与好友礼物无条件直入库（`11114/11115` + `barn_gift`）
- **坑点 1（每次启动重复领取所有成就且等级回退）**：在 `city_quests_407.yml` 中，成就本质上就是 `super_class: "badge_base"` 的任务（如 `10000..10005`、`10013`、`10021`）。`legacy_xml.py` 此前只吐空 `<quests/>` 且未序列化 `<country settings>`，导致 4.07 每次冷启动都把 954 条任务重新 `quest_list_accept` 并把所有已达标成就重新 `quest_complete` + 连续 `level_up`；而 `meta_ops.py` 既未发放任务奖励也未处理 `level_up` / `set_quest_order`。
- **解法 1**：经 `libaCity.so` 实证 `<quests><quest id="..." started_at="..." completed="1" completed_at="..." counters="c0,c1,..." order="..."/></quests>`（`0x019ca0f8`、`0x019d3ab8..0x019d4194`、`0x019c95ec`）与 `<country settings="...">`（`0x019be7cc`），并从 `sqc_city_level_up_info::load_default`（`0x01542b84` / `0x02b45440`）提取 4.07 原生 35 级经验表与升级奖励（`new_level * 1000` 金币 + `1` 绿钞）；通过 `profiles.rewarded_level` 追踪已发奖等级，确保 `add_profile_rewards` 提升 `level` 后紧跟的 `command=level_up` 只补发对应等级奖励而绝不双升；同时确保 `accept_quest` 永不把 `completed` 降回 `active`、`complete_quest` 仅首次完成发奖。此外，`adapt_city_quests_for_407()` 不可只匹配 `key.startswith("quest")`（否则会放过 `season_pass_tutorial_quest`、`spp_energy_tutorial`、`city_hall_tutorial_quest` 等非 `quest*` 前缀高版本任务），需以 `qid > 0` 与非 `badge_*` 判定全量扫描，同时封禁 `10300000..10399999` 与 `quests_editing_field_tutors_*`；而 4.07 的 `require: level 99999` 仅拦截新接取、不卸载 `<quests>` 中已是 `active` 的旧存档任务，对历史旧存档做一次性 SQLite 清洗即可（无需把迁移逻辑固化进主服务源码）。
- **坑点 2（收件箱内不需要的材料 `接受` 按钮变灰、`barn_gift` 路由误扣仓库）**：
  1. `city_abstract_page_dlg::on_init_dialog`（`0x00f593fc..0x00f5941c`）读取 `city_received_gift_config::read_from`（`0x013f696c`）的 `version`，当且仅当 `1 <= version <= 22480`（4.07 APK 构建号）时才启用无条件移入仓库模式（单卡按钮类型 `15` `city_cell_button_move_to_barn`「前往仓库」+ 底栏「将所有物品移到仓库」）；rev-83782 从 `10200→10201→10203` 删除了 `key 11114→{11115}`，导致 `version` 回退为 `0`、界面回退到早期强制挂工地模式，不需要的材料全部灰显并触发 `*CityNoBuildsiteToApplyToErr`。在 `abba_adapter.py` 幂等注入 `11114→{11115: i32(1)}` 即可零改 SO 彻底恢复原生无条件入库；
  2. 反汇编 `0x01b1ad4c` / `sqc_barn_gift_command::vfunc[7]`（`0x01c6aa84`）证实单件移库指令名正是 **`barn_gift`**（参数 `item_id=<gift_id>&sender_user_id=<uid>&klass=<type>`），而原代码曾把它与 `gift_from_barn`（从仓库送给 NPC）混在一起路由到了 `handle_send_gift_to_npc`。拆分为独立 `handle_barn_gift()` 后，单件 `前往仓库` 与批量 `将所有物品移到仓库`（`all_gifts_to_barn`）均直入 `<barn>` 并跨冷重启留存。

---

## 三、Android 模拟器 / `adb reverse` / Windows 5.1 基础设施避坑

### 3.1 Windows `adb reverse` 大文件截断 (`curl error 18`) 根因与解法
- **坑点**：使用 `HTTP/1.0`（`Connection: close`）或显式 `socket.shutdown(SHUT_WR)` 向模拟器传输 >4 MB 文件（如 `earth_0_mip.png` 5 MB、`font_zh.zip` 9.9 MB）时，宿主机 Python 日志显示 `bytes=9888553/9888553` 已全部发出，但模拟器内 `curl` 稳定在 ~9 MB 处报 `code 18 (CURLE_PARTIAL_FILE)`。
- **根因**：`adb` 端口转发协议不支持 TCP half-close；宿主机侧一旦发 `FIN`/`close()`，Windows `adb` daemon 会立刻发 `CLSE` 拆链，直接丢弃隧道里尚在飞行中的最后 ~1 MB 数据。
- **解法**：`GatewayHandler` 必须声明 `protocol_version = "HTTP/1.1"` 并返回 `Connection: keep-alive` + 精确 `Content-Length`（带 30s idle timeout），让客户端 `curl` 读满全部字节后再由对端控流/复用连接。改完后 `curl 18` 彻底归零。

### 3.2 避免用 `adb reverse` 并发跑初次 17 路 `.108` 全量下载
- 初次启动全量 17 个静态对象在 `adb reverse` 高并发下容易互相抢带宽与触发超时；正确做法是先用 [`scripts/seed_device.ps1`](../scripts/seed_device.ps1) 预置 `.108` 文件并写入 `StaticObjects_Version=108`，游戏可在 ~14 秒内秒过 `load_statics`。

### 3.3 模拟器与 ADB 常见操作坑
- **启动 Activity**：不要用 `am start -n com.socialquantum.acity/com.socialquantum.acity.ACityActivity`（该类不存在），统一用 `adb shell monkey -p com.socialquantum.acity -c android.intent.category.LAUNCHER 1`。
- **编辑 `preferences.txt`**：修改前必须先 `adb shell am force-stop com.socialquantum.acity`，否则游戏挂起/退出时会用内存中的旧偏好覆写磁盘文件。
- **重置测试存档**：若替换或清空服务端 SQLite DB，必须同步删除模拟器上的客户端离线队列 `/sdcard/Android/data/com.socialquantum.acity/social_quantum_*_requests.xml*`，否则旧会话未发完的指令会污染新库。
- **AVD 镜像选型**：4.07 原生库仅含 `armeabi-v7a`，应使用 API 28 `x86` Google APIs 镜像（`Megapolis_X86_API28`，带 ARM Native Bridge），而非无 ARM32 翻译层的镜像。
- **GPU 渲染模式**：`-gpu swiftshader_indirect`（~31 FPS）与 RTX 5060 硬件加速 `-gpu host`（~56 FPS，切换 GPU 模式时需带 `-no-snapshot-load` 冷启动）均已实机通关验证。
- **QuickBoot `default_boot` 快照回滚 `.108` 静态资产**：若用 `-no-snapshot-save`（或另一 GPU 模式）向模拟器推送了新的 `city_items_2.bin.108` / `city_quests.yml.108`，原有 `-gpu host` 的 `default_boot` 快照仍保留旧文件，且客户端 `/sdcard/Android/data/com.socialquantum.acity/social_quantum_*_state.xml` 会缓存旧任务列表。现已在 [`scripts/start_game.ps1`](../scripts/start_game.ps1)（Step 4.6）加入 7 个核心 `.108` 文件的启动前 MD5 自动增量校验与推送，并在 `city_quests.yml.108` 变更时自动清理旧 `social_quantum_*_state.xml*` 缓存；同时刷新 `-gpu host` 的 `default_boot` 快照以保持秒开一致。

### 3.4 Windows PowerShell 5.1 与 NDK 工具链坑
- **PowerShell 5.1 截屏损坏 PNG**：严禁使用 `adb exec-out screencap -p > out.png`（PS 5.1 管道会按文本编码转换并注入 `\r\n` 破坏二进制 PNG）；必须用 `adb shell screencap -p /sdcard/x.png` + `adb pull`。
- **PowerShell 5.1 命令语法**：不支持 `&&` / `||`（用 `;` 并检查 `$LASTEXITCODE`）；不要把带双引号的多行 Python 塞进 `python -c $code`，应通过单引号 here-string 经标准输入管道喂给 `python -`。
- **NDK 反汇编 ARM32 `libaCity.so` 与离线索引工具**：
  - 优先使用常驻工具 [`rebuild/local_service/tools/re_query.py`](../rebuild/local_service/tools/re_query.py)（离线 SQLite 索引 `analysis/runtime/libaCity_407_index.db` + 持久化已验证符号表 [`native_symbols_407.json`](../rebuild/local_service/tools/native_symbols_407.json)），避免重复编写一次性汇编脚本：`re_query.py str/class/sym/xref/func/disasm/annotate`；
  - 若直接手动调 NDK LLVM：`libaCity.so` 已 strip，查导出符号用 `llvm-nm -D -C`（不要 `--defined-only`），demangle 用 `arm-linux-androideabi-c++filt -n`，反汇编代码段（Thumb-2）必须加 `--triple=thumbv7-linux-androideabi`。

### 3.5 Android 模拟器 UI 自动化（点击/拖拽/坐标/截图/定位）避坑铁律
- **严禁再裸写 `adb shell input swipe/tap` 盲猜坐标**：统一使用常驻零依赖工具 [`rebuild/local_service/tools/emu_ui.py`](../rebuild/local_service/tools/emu_ui.py)（纯 Python 标准库 + Windows `gdiplus.dll` ~23ms 解码加速，自动兜底纯 Python PNG 解码），将下列经验固化为硬守卫：
- **坐标系与像素对应（1:1 实证）**：在 `Megapolis_X86_API28` 横屏 `1920×1080` 下，`adb exec-out screencap -p` 输出 PNG 与 `adb shell input tap/swipe` 接收的坐标严格 **1:1 物理像素对应**（无 DPI 缩放换算差）；此前反复点偏的根因是肉眼估坐标（常偏 40–60 px）以及误点建筑屋顶/悬浮气泡而非**底座地砖碰撞盒**。凡需精准点击，一律加 `--grid` 生成 `100px/200px` 坐标网格图再读数。
- **拖拽安全区铁律（消除 90% 的“拖完画面纹丝不动”）**：
  - `1920×1080` 下顶部 HUD（`y=0..220`）、左侧图标列（`x=0..340`）、右侧图标列（`x=1650..1920`）与底栏（`y=840..1080`）的透明父容器会直接拦截触摸 `DOWN` 事件，导致整条 `swipe` 对底层地图 `milk_scroll_zoom_area` 为 **0 事件**；
  - 地图拖拽起手点必须落在实证无 HUD 遮挡的中腹安全区 **`x ∈ [350, 1550], y ∈ [240, 820]`**（`emu_ui.py swipe` 默认硬校验该范围，越界直接返回退出码 `3`，仅在滚动弹窗内部列表时显式加 `--allow-unsafe`）。
- **手指数、滑动时长、等待窗口与等距方向**：
  - 平移地图仅需**单指**（双指 `sendevent` 只用于 pinch-zoom）；`swipe` 时长控制在 **`350–500 ms`**（`<150 ms` 易被吞或甩飞）；
  - 截图等待：**普通点击 ≥ `1.0–1.2 s`**、**单指拖拽惯性收停 ≥ `1.2–1.5 s`**、**世界地图/任务放大镜镜头飞跃 ≥ `1.8–2.0 s`**；
  - 4.07 地图为 45° 等距坐标系：**`+X` 朝屏幕右下（SE）、`-X` 朝左上（NW）、`+Y` 朝右上（NE）、`-Y` 朝左下（SW）**，且**手指滑动方向与镜头移动方向相反**。禁止人脑心算反号，统一调用 `emu_ui.py pan +x/-x/+y/-y/ne/nw/se/sw --steps N`。
- **选中气泡吞触与前后帧 `NO-OP` 自动告警**：
  - 地图存在已选中的蓝色建筑气泡时，下一次点击会优先**关闭当前气泡**而不选中新目标；选中并打开工地/建筑弹窗标准节奏为 `emu_ui.py double-tap x y --interval 0.85`；
  - 每次 `tap`/`double-tap`/`swipe`/`pan` 默认自动比对操作前后帧的全屏与安全视口（`[350..1550]×[240..820]`）像素变化率，变化 `<0.15%` 立刻输出 `status="NO-OP"` 与告警（传 `--fail-on-noop` 返回退出码 `2`），避免撞到地图边界钳制、点中锁定前置工地（如未通车 `railroad_buildsite`/`railroad_post`）或被未清弹窗拦截却浑然不觉。
- **定位建筑优先级（能跳转绝不盲拖）**：① 任务面板 `🔍 地图上定位 / 建造` 跳转 → ② 世界地图右侧快捷按钮（`world_map` 预设 `(1863, 388)`）→ ③ 关联建筑弹窗的绿色 `显示` 按钮 → ④ 最后才用 `emu_ui.py pan` 短距离微调。常用 `1920×1080` 实测固定按钮已内置为预设（`emu_ui.py presets`：`world_map`、`quests`、`gifts`、`barn`、`shop`、`dialog_close (1566,163)`、`buy_all_mats (957,953)`、`confirm_yes (1118,696)`）。

---

## 四、四层渲染与数据契约验证体系（分级触发、不变式优先）

本节定义地图/静态资产/渲染相关改动的**四层验证（Verification）体系**。核心原则是**保证正确、杜绝僵化**——让便宜的确定性检查成为加速器，把昂贵的真机实测留给真正有未知风险的边界：

### 4.0 触发分级与反僵化边界（保证正确 vs 死板僵化）
1. **验「引擎不变式（Invariant）」，不验「脆弱快照（Snapshot）」**：自动化守卫断言通用引擎契约（`city_earth_407.dat` 解包 + `% 8192 != 0` + 全房间 `flora` 贴图 100% 在库、`overlays.lua` 覆盖层 `key 72`/`113` 全覆盖、活跃 `auto_build_place` 不被 `hierarchy.surrogate` 遮蔽、`skins:` 解包），严禁写死易过时的具体名单或对象总数。
2. **按风险与成本分级触发（左移快验 + 边界真机）**：
   - **L1–L3 确定性层（每次必跑，秒级 `<10s`）**：`unittest` 不变式门禁 + 静态核查 + `preview_layout.py` / `earth_0` 离线 0 像素合图；低成本拦截 90% 的地表、对齐、穿河/重影与断链问题，绝不跳过；
   - **L4 纯离线模拟器实机层（按边界触发，分钟级）**：仅在 **① 引入首次验证的新运行时机制/未知引擎假设**（新房间、新 Lua/ABBA 契约、首次 `unsurrogate + complex_objects` 借图等）或 **② 阶段性里程碑/批量收口提交前**执行；微调中途不反复开关模拟器，已由反汇编与 L1–L3 证通的同类微小修补不强求重跑全图 L4。
3. **重验证持续左移**：每经 L4 实机暴露一类新坑，一旦摸清机制即固化进 L1–L3 不变式或离线合图器；L4 只兜底“真机引擎行为是否符合逆向假设”。
4. **按影响面（Blast Radius）显式标 `N/A`**：与某层无因果关系的改动（如纯文案/注释/单测重构、已证通机制内的局部贴图名纠偏），在验收说明中显式注明该层 `N/A` 及理由即可，严禁机械走完无关仪式。

### 4.1 L1 —— 底图、地表网格与 `flora` 植被层（`city_earth_407.dat` + `earth_*`）
- 核对目标房间 `city_earth_407.dat` 与瓦片同源同坐标系、全部 `overlays.<name>.variants.<v>` 已解包为纯行数组且文件字节数 `% 8192 != 0`；
- 核对全房间基础地砖、覆盖层瓦片与全部 `flora` 植被贴图（4.07 `sqc_flora_provider::parse` `0x00d2b4c6` 硬编码 `build_version = 22480`，原生支持 `rect`/`rect_size`，已归一化 `winter` 拼写错 `forest_tree_01 -> forest_tree_1`）100% 命中 `data/cdn_rev83782_asset_cache/iCity/`（缺失数为 0）。

### 4.2 L2 —— 动态地表覆盖层触发契约层（`scripts2/overlays.lua` ↔ `key 72` / `key 113`）
- 凡改动任何房间的 `*_place` / `*_buildsite` / `*_stage*` 指向、超类、前置或名称，**必须**对照 `object_images.city@2x.zip :: scripts2/overlays.lua` 检查该房间全部覆盖层：
  1. **静态覆盖层**（`get_static_overlays()`）：不仅 `*_place` 要匹配 `key 72`，其自动创建后的 `*_buildsite` 及后续阶段同样必须保留匹配标签，严禁自动升级后断链触发 `remove_overlay`；
  2. **多阶段覆盖层**（`get_overlays()`）：`city_earth_407.dat` 声明的每个变体（`place`、`stage0..N`）都必须能在**非废弃经典链**（非 `*_project_*`）对象的 `key 113`（`progress`）上完整覆盖；
  3. **建前占位可见性**：若覆盖层拥有 `variants.place` 或依赖 `*_place` 点亮，须核对 `0x0175cbe2`（`key 10436` + `key 75` + `superclass`），避免 `auto_creatable_building_place` + `key 10436=1` 在前置未满足时连同 `*_place` 与地面一起隐身；
  4. **单测不变式拦截**：每次运行 `unittest` 中的 `test_earth_overlay_contracts_and_four_layer_rendering_gate` 与 `test_room0_build_entrypoints_reachability_invariant`（当前 55 项全绿）覆盖 L1–L3 渲染与建造入口可达性核心不变式。

### 4.3 L3 —— 地图对象、多图层、反遮蔽与贴图可达性层（`auto_build_place` + `drawings.yml` + `textures.plist`）
- 新恢复或改链对象必须同时满足：① 处于 `city_hierarchy_407.yml` 对应房间 `auto_build_place*` 且**未被 `hierarchy: surrogate:` 遮蔽**（需经 `unsurrogate_objects` 移出，否则引擎将其降级为不可见 `sqc_city_surrogate_object_info`）；② 超类属于 4.07 `sqc_city_class_factory` 238 个支持类（或已映射兼容别名）；③ `auto_creatable_building_place` 的 `key 6` 严格单目标；
- 严禁手写简化块整段覆盖 `complex_objects`（必须保住原生 `- forest:` / `- road:` / `- bg:` 子层，背景层用 `local_layer: -1/-3`）；被重命名对象通过 `complex_objects_clones` 克隆并自动剥离 `&anchor`；后 2019 `skins: default: subitems:` 统一走通用解包；
- 坐标与尺寸优先从现存 `*_buildsite` 自动派生；凡新增/复活地表装饰或无现存坐标对象，先经 [`tools/preview_layout.py`](../rebuild/local_service/tools/preview_layout.py) 叠加真实 `earth_*` 底图验证 0 像素对齐、不穿河、不与底图已烘焙植被重影（如实证拦截了穿河的 `sawmill_forest_place` 与重影的 `atoll_palm_2_5`）；
- 展开新激活对象的全链（`key 6` / `key 69` / `custom_images` / `complex_objects` / `stage_animations`），确认对应 `.png`/`.png4`/`.plist`/`.nqm`/`.sqf` 均在 `textures.plist` 有索引且 100% 命中本地缓存（`.nqm`/`.sqf` 保持原生 `SQA\x01`，仅 `.zip` 转 PKZIP）。

### 4.4 L4 —— 纯离线实机日志与反“睁眼说瞎话”视觉终验层（新机制与里程碑准出）
- **触发条件与隔离红线**：按 4.0 触发实机验收时，一律在隔离 API 28 模拟器（使用 scratch 副本 DB，**严禁触碰真实存档 `megapolis-live-verify.db` 并事后核验 SHA-256**）的**纯离线模式**运行真实 4.07 APK；
- **必查日志清单**（`/sdcard/Android/data/com.socialquantum.acity/curr_console.log` + 网关 `*.jsonl`）：
  - 目标房间/区域的 `Overlay "<name>" changed: <variant>` 全部命中，无意外 `Overlay "<name>" removed`；
  - 零 Lua 运行时报错（`attempt to` / `nil`）、零 `ERROR read data`、零 `[archive] invalid signature`、零 `failed load earth`、零非预期 `sqc_image_loader` 缺图、网关 `/iCity/` 404 = `0`；
- **必查视觉清单**（`emu_ui.py` 实机截图逐张目视检查，绝不草率放行）：
  - 不只看建筑主体贴图，**必须同时核查地面/道路/树林/水域衔接与底座对齐**——只要看到大型基地或地标直接站在大片纯绿草地上，立刻反查 `city_earth_407.dat` 对应坐标矩形是否存在覆盖层，绝不把「建筑贴图加载了」误判为「整区渲染正常」；
- **原始快照永不就地覆盖，验收结束必须优雅清理全部后台进程**（`Port8765=0`、`EmuProcs=0`）：`data/cdn_rev83782_snapshot/` 保持只读，`rev83782-test-static-root/` 存放全部转换与适配产物，保证每一步变换可重复、可审计、可回滚。
