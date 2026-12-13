# APK 接入状态

更新日期：2026-12-12

> **历史背景（一句话）**：2026-10-05～06 无真实静态资源时期的单字节占位阻塞（`cannot load storage with requested version 2`）及合成探针阶段已全部结束，现由国际服免登录真实静态源（`live-rev83782-sidechannel`）+ 零 native 绕过 4.07 实机链路替代。

## 验证环境

- Android Studio：`D:\Android\Android Studio`；SDK / ADB / Emulator：`D:\Android\Sdk`；AVD：`D:\Android\Avd`
- Native 工具链：CMake `3.22.1`、Ninja、NDK `21.4.7075529`（`rebuild/native_layer/` 已验证 `armeabi-v7a` API 28 编译链可用）
- 实机运行环境：API 28 Google APIs x86 模拟器（`Megapolis_X86_API28`，ARM Native Bridge 加载 `armeabi-v7a`）

## 已打通的 4.07 实机接入事实（零 native 逻辑绕过）

- **原始基线**：`apks/Megapolis_4.07_22480.apk`（SHA-256 `30771660B24EED8A23E1832916B5D8712297E4028D92C6E7D3EA6C1C17493AAE`），正式 JADX/ELF/xref 审阅位于 `analysis/apk-dump/Megapolis_4.07_22480/`。
- **最小接入包**：`Megapolis_4.07_native_static_signed.apk`（仅修改配置 host 字符串槽指向 `127.0.0.1:8765/mobile_assets` 并屏蔽 `client_images_bundle_task.available()`，未改动 `libaCity.so` 任何解析或网络逻辑）。
- **静态加载与 4.07 二进制键位适配**：
  - 本地冷备 `cdn-city-int-2.socialquantum.com` rev-83782 核心静态套件（`52/52` 文件，`48/48` `revision.xml` MD5 校验通过，存于 `.gitignore` 数据目录），并将 `SQA\x01` UI 包转为标准 PKZIP、剥离 `textures_2.plist` 中 `97,984` 条 `processed_format="sqi"` 为 `textures_2_png.plist`；
  - 通过反汇编 `libaCity.so`（`0x1476824..0x1476f26` 与 `0x1972626..0x1972ec0`）查明 rev-83782 `city_items_2.bin`（`abba\x02`）相对 2018 4.07 在 ID `72..136` 段存在 `+1` 偏移（导致 `stage_length` `87→86` 误读成 `1ms` 触发小木屋无限加人口、`water_consume`/`water_produce` `95/96→94/95` 导致水 HUD 错显 `0/lim:9`、以及 `id=89` 报错）。使用 `megapolis_local_service.abba_adapter` 生成 `city_items_2_407.bin`（原位重映射 `332,731` 处键位并导出 `49,059` 条物品目录）后，4.07 在 ~14s 内零报错通关 `city_framework::load_statics: done`（`ERROR read data with id` 归零）。
- **登录、进城、真实时间逻辑与 SQLite 离线存档验收（纯离线模式）**：
  - `rebuild/local_service/src/megapolis_local_service/{domain,legacy_xml,gateway,abba_adapter}.py` 已实现并通过 9/9 单元测试：
    - `apps_ios.yml`、`revision.xml`（含全套 11 国 `<localizations>`）/`REVISION.txt`、`HTTP/1.1 Keep-Alive` + `Range (206/416)` + 按类型条件 `gzip`（修复 Windows `adb reverse` 下 >4 MB 资源报 `curl 18` 截断）；
    - `POST /get_user_id`（按 `libaCity.so` `0x1bb1f7c..0x1bb1f94` 移除根节点 `status` 属性）；
    - `POST /get_user_stat` / `/get_info` / `/country`（首次按 `default_city.xml` 种子化 `apk_*` 存档，后续动态输出 SQLite 权威状态 + 真实墙钟推进与惰性倒计时结算 + 推进 `session_epoch`）；
    - `POST /check_and_perform`（批量解析 `cached[i][*]`，原子执行 `pick` / `clean` / `mass_tick` / `create` / `mass_create` / `move` / `sell` / `put` / `quest_*` / `save_settings`，强制冷却防刷与 `(profile_id, session_epoch, cmd_id)` 幂等去重，返回 `<country ... is_response_to_command="true"/>` 清除离线积压）；
    - 本地 `/iCity/*` 磁盘缓存 + `SQA\x01→PKZIP` 转封装（支持纯离线零外网运行）。
  - **水面锯齿修复与全界面简体中文零改 SO 接入（已实机验收）**：
    - 替换错位的 4.07 小地图 `city_earth.dat`（`97×63`）为配套 `rev83782` 解压版 `city_earth.dat`（`312×207`，`1.06 MB`，4.07 原生完整支持），清掉旧错位缓存并预冷备主城周边 392 张海岸/河道 `earth_0_*` 瓦片后，西侧海湾、断崖与金黄沙滩零锯齿无缝衔接（`verify_water2.png`、`verify_offline_zh_water.png`）。
    - 反汇编确认俄区 SQS 包编译期关闭了 `USE_MULTIPLY_LOCALE`（主菜单语言按钮 `0xdfc528` 零调用），但底层 `sqc_language_controller` 完整工作；在 `revision.xml` 下发 `<localizations>`、将 `code.zh.strings` 以 `Code.strings.zh` 合包进高优先级外部字体包 `font_zh.zip`（含 `stxihei.ttf`）、预置 `*.zh.strings.108` 并写入 `language_selected_language=6`（提供 [`scripts/switch_language.ps1`](../scripts/switch_language.ps1) 一键切语），实机验收主城、主菜单、设置、商店与弹窗 100% 简体中文渲染（`verify_zh_full_{city,menu,settings}.png`、`verify_zh_shop_real.png`、`verify_offline_zh_coast.png`，`curl 18 = 0`、`ERROR read data with id = 0`）。
  - API 28 纯离线实机截图（`verify_initial.png` / `verify_after_taps.png` / `verify_after_restart.png` / `verify_session2.png`）与日志验收：
    - 水电 HUD 准确显示 `9/lim:20`、`36/lim:90`，右下角状态变为绿标 **`ONLINE`**；
    - 连点 4 次小木屋（`8645139`）仅执行 1 次 `pick`（人口 `1115→1125`、经验 `6→7`、`obj->get_process_end(): 300000`），点击汉堡店（`8645154`）收金币 `41,300→41,305` 并进入 5 分钟冷却；
    - `am force-stop` 冷重启 45s 后重载，HUD 状态完整保留，小木屋 `8645139` 精确续算为 `255000ms`（目标时间戳 `1797101878000` 毫秒级一致）；第二次冷启动点击第二间小木屋（`8645140`）正常落库至 `population=1135, exp=9, session_epoch=2`。

## 下一里程碑

1. **Windows 桌面化 / 原生操作体验**：推进 RTX 5060 硬件加速 + 无头模拟器 + `scrcpy` 桌面化键鼠滚轮壳，并评估基于同一套 SQLite 权威后端的纯 Windows 原生等距渲染前端。
2. **玩法与内容完善**：实机验证商店购买建造与工厂生产合同闭环，按需清理后期活动以提升 2018 时代纯度。

## 关联规格与经验文档

- 工程组件正式规格：[`COMPONENT-SPEC.md`](COMPONENT-SPEC.md)
- 工程实战经验与避坑手册：[`ENGINEERING-LESSONS.md`](ENGINEERING-LESSONS.md)
- 一键启停与设备预置脚本：[`scripts/README.md`](../scripts/README.md)

## 验收规则

真实 APK 在隔离模拟器中的运行日志与界面截图观察，是唯一功能验收依据；单元测试与接口检查仅用于回归定位。
