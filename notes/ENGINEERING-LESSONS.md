# Megapolis 4.07 逆向与单机复刻工程实战经验手册 (`ENGINEERING-LESSONS`)

更新日期：2026-12-13  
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

### 3.4 Windows PowerShell 5.1 与 NDK 工具链坑
- **PowerShell 5.1 截屏损坏 PNG**：严禁使用 `adb exec-out screencap -p > out.png`（PS 5.1 管道会按文本编码转换并注入 `\r\n` 破坏二进制 PNG）；必须用 `adb shell screencap -p /sdcard/x.png` + `adb pull`。
- **PowerShell 5.1 命令语法**：不支持 `&&` / `||`（用 `;` 并检查 `$LASTEXITCODE`）；不要把带双引号的多行 Python 塞进 `python -c $code`，应通过单引号 here-string 经标准输入管道喂给 `python -`。
- **NDK 反汇编 ARM32 `libaCity.so`**：
  - `libaCity.so` 已 strip，查符号表必须用 `llvm-nm -D -C`（不要用 `--defined-only`）；
  - `libaCity.so` 代码段以 **Thumb-2** 编译，用 `llvm-objdump -d` 必须加 `--triple=thumbv7-linux-androideabi`，否则会把 16/32 位混编 Thumb 指令错解成 ARM32 乱码。

---

## 四、验收方法论

- **严禁把单测通过等同于客户端跑通**：`unittest`（当前 17 项）只做回归防线；任何协议、静态资产、字体、渲染或存档改动，都必须落到 **API 28 模拟器纯离线启动 + `curr_console.log` 零关键报错 + 实机截图目视核验**。
- **原始快照永不就地覆盖**：`data/cdn_rev83782_snapshot/` 保持只读，`rev83782-test-static-root/` 存放全部转换与适配产物，保证每一步变换都可重复、可审计、可回滚。
