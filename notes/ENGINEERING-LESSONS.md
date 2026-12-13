# Megapolis 4.07 逆向与单机复刻工程实战经验手册 (`ENGINEERING-LESSONS`)

更新日期：2026-12-12  
适用对象：后续维护、扩展玩法、Windows 桌面化/原生前端迁移与同类旧网游单机化工程

本文只收录经本机反汇编、实机日志与截图**直接实证**的工程经验与避坑结论，不收录未经验证的猜测。

---

## 一、跨版本静态资产与二进制逆向经验

### 1.1 跨 8 年版本兼容：容器格式往往不变，真正致命的是中间枚举键 ID 偏移
- **现象**：未适配的 rev-83782 `city_items_2.bin`（`abba\x02`）能被 2018 4.07 零崩溃读完，但出现三大诡异症状：① 小木屋可以无限点加人口（冷却变成 `1ms`）；② 水资源 HUD 错显 `0 / lim: 9`；③ 启动日志刷屏 `ERROR read data with id'89'!!!`。
- **根因**：2018→2026 间 Social Quantum 在顶层属性枚举 ID `70` 与 `78` 之间插入了一个新字段，导致 ID `72..136` 全部 **`+1` 偏移**（`stage_length` 从 `86` 移到 `87`，4.07 读原 `86` 拿到的实际是 `extra_exp=1`，当成了 `1ms` 冷却；`water_produce` 从 `95` 移到 `96`）。
- **教训**：遇到“旧引擎能加载新版二进制但数值诡异”时，优先用目标版 `libaCity.so` 对应反序列化函数对照字段 ID 与内存偏移，不要误判为网络/存档 bug。采用原位重映射（[`abba_adapter.py`](../rebuild/local_service/src/megapolis_local_service/abba_adapter.py)）可在保持文件字节长度不变的前提下彻底根治。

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
- **GPU 渲染模式**：宿主机 RTX 5060 在 `-gpu swiftshader_indirect` 下 100% 稳定通关全部功能验证（~31 FPS）；后续做 Windows 桌面壳时可单独验证 `-gpu host` 的兼容性与帧率收益。

### 3.4 Windows PowerShell 5.1 与 NDK 工具链坑
- **PowerShell 5.1 截屏损坏 PNG**：严禁使用 `adb exec-out screencap -p > out.png`（PS 5.1 管道会按文本编码转换并注入 `\r\n` 破坏二进制 PNG）；必须用 `adb shell screencap -p /sdcard/x.png` + `adb pull`。
- **PowerShell 5.1 命令语法**：不支持 `&&` / `||`（用 `;` 并检查 `$LASTEXITCODE`）；不要把带双引号的多行 Python 塞进 `python -c $code`，应通过单引号 here-string 经标准输入管道喂给 `python -`。
- **NDK 反汇编 ARM32 `libaCity.so`**：
  - `libaCity.so` 已 strip，查符号表必须用 `llvm-nm -D -C`（不要用 `--defined-only`）；
  - `libaCity.so` 代码段以 **Thumb-2** 编译，用 `llvm-objdump -d` 必须加 `--triple=thumbv7-linux-androideabi`，否则会把 16/32 位混编 Thumb 指令错解成 ARM32 乱码。

---

## 四、验收方法论

- **严禁把单测通过等同于客户端跑通**：9 项 `unittest` 只做回归防线；任何协议、静态资产、字体、渲染或存档改动，都必须落到 **API 28 模拟器纯离线启动 + `curr_console.log` 零关键报错 + 实机截图目视核验**。
- **原始快照永不就地覆盖**：`data/cdn_rev83782_snapshot/` 保持只读，`rev83782-test-static-root/` 存放全部转换与适配产物，保证每一步变换都可重复、可审计、可回滚。
