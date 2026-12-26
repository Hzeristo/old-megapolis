# Windows 启动与运维

从仓库根目录运行。默认使用玩家库 `rebuild/local_service/data/megapolis-live-verify.db` 和请求日志 `gateway-requests.jsonl`。开发验收见下方[隔离检查](#隔离检查)，镜头定位、点按与截图见[工具手册](../tools/README.md)。

## 日常操作

```powershell
.\Play_Megapolis_407.bat                    # 双击也可，打开 scrcpy 桌面窗口
.\scripts\start_game.ps1                    # 使用模拟器窗口，和上面二选一
.\scripts\switch_language.ps1 -Show
.\scripts\switch_language.ps1 -Lang zh      # 也可在启动时传 -Lang zh
.\scripts\stop_game.ps1
```

- [桌面入口](../Play_Megapolis_407.bat)用 Windows PowerShell 调用 [start_game.ps1](start_game.ps1) 的 `-Desktop` 模式。默认启动离线网关、启用主机 GPU、建立 `adb reverse tcp:8765 tcp:8765`、同步变动的静态文件并启动应用。默认禁用 Quick Boot 快照，模拟器用户数据仍持久化。
- 默认使用设备原始分辨率（`-VideoMaxSize 0`），最高 60 FPS、20 Mbps（`-VideoBitRate` 可覆盖；`-VideoMaxSize 1280` 降为 8 Mbps）。默认窗口宽 2240（`2240×1260`，适配 2K 桌面；可传 `-WindowWidth 1920` 点对点或 `-Fullscreen` 全屏）。左键点按或拖图，滚轮缩放，Ctrl + 左键拖动连续缩放，右键返回。
- 桌面模式默认启用 scrcpy `--keyboard=uhid`（可传 `-KeyboardMode sdk` 退回），并在默认语言为简体中文且设备仍为原生英文键盘时自动启用系统预装的 Google 拼音输入法（`com.google.android.inputmethod.pinyin/.PinyinIME`，预授通讯录权限并保持 `show_ime_with_hard_keyboard=1`，不会覆盖自行安装并选用的第三方输入法）。在商店搜索框内可直接用电脑键盘打拼音（空格选首项、回车提交并收起键盘、`Esc` 收起键盘、`Alt+V` 粘贴 Windows 剪贴板中文；首次使用新 AVD 需在键盘顶栏点选一次 26 键全键盘）。
- 关窗默认调用 [stop_game.ps1](stop_game.ps1)。`-KeepRunningOnExit` 保持后台。手动停止时可用 `-KeepEmulator` 或 `-KeepGateway`。停止脚本按 AVD 名称定位模拟器，Android shell 超时后仍会尝试关闭，按端口停止网关。
- [switch_language.ps1](switch_language.ps1) 支持 `-Serial` 和 `-NoRelaunch`。启动时未指定语言且设备缺少偏好时才初始化为简体中文。

## 本地前提

1. Python 3.12+，Android SDK 默认 `D:\Android\Sdk`，AVD 默认 `Megapolis_X86_API28`。桌面模式还要有 scrcpy，可传 `-ScrcpyPath`。首次配置可查看 [setup_android.ps1](../rebuild/local_service/tools/setup_android.ps1)。它会安装 SDK 组件、接受许可证、设置用户环境变量并创建或配置 API 28 x86 AVD。
2. 在 `rebuild/local_service/data/` 准备 [4.07 适配资源和目录](../rebuild/local_service/README.md)。[start_gateway.ps1](start_gateway.ps1) 会检查 `rev83782-test-static-root/`、其中的 `def_apps_ios.yml`、`city_items_407_catalog.json` 和 `cdn_rev83782_asset_cache/`。`-OnlineCdn` 会开启联网回填，离线验收不传。
3. 同目录下的签名 APK 依次优先选 `Megapolis_4.07_plane_route_preselect_signed.apk`、`Megapolis_4.07_ime_input_signed.apk`、`Megapolis_4.07_room_info_bounds_signed.apk`、`Megapolis_4.07_room0_bounds_signed.apk`、`Megapolis_4.07_produce_button_layout_signed.apk`、`Megapolis_4.07_lowland_bounds_signed.apk`、`Megapolis_4.07_extra_object_room_scope_signed.apk`、`Megapolis_4.07_catalog_lookup_signed.apk`、`Megapolis_4.07_low_latency_signed.apk`、`Megapolis_4.07_native_static_iap_signed.apk`。启动器按包大小和完整 SHA-256 识别可自动升级的旧默认构建。其他自选构建会保留，显式切回默认包用 `.\Play_Megapolis_407.bat -ReinstallApk`。[打包与回退](../rebuild/native_layer/patches/README.md)
4. 新设备需要完整预置时，在仅有目标设备在线且已装包的条件下运行 `.\scripts\seed_device.ps1 -Lang zh`。[预置脚本](seed_device.ps1) 会停应用，写入 `.108` 文件、字体及偏好。`-ClearEarthCache` 清地表缓存，`-ClearOfflineQueue` 会丢弃未提交的离线请求。

## 隔离检查

- **先查端口和设备。** 已有监听时网关脚本直接返回，传入的新 `-DbPath` 和 `-LogPath` 不生效。已有设备时启动器取首台在线设备。`-AvdName` 指定要新启动的 AVD，无法筛选正在运行的设备。
- 单独验证网关可用下例。先确认 18765 空闲。从启动输出核对实际 DB，前台运行结束按 Ctrl+C。脚本以服务目录为工作目录，数据库和日志使用绝对路径。

```powershell
$run = Join-Path $PWD "rebuild/local_service/data/scratch-$([guid]::NewGuid())"
New-Item -ItemType Directory -Path $run | Out-Null
.\scripts\start_gateway.ps1 -Port 18765 -DbPath "$run/test.db" -LogPath "$run/requests.jsonl"
```

- 此例仅启动网关。接入 APK 时核对包内回环端口、隔离设备上的反向映射与主机端口。启动脚本的 `-Port` 会映射两端同号端口，不能改写包内地址。`start_game.ps1` 可传 `-DbPath`，单独指定请求日志使用 `start_gateway.ps1`。
- 复制活动存档须走 SQLite 一致性备份（直接拷单个 `.db` 会漏掉 `-wal` 提交）。设备端 `.108` 预置文件、`settings.ini`、`curr_console.log` 位于 `/sdcard/Android/data/com.socialquantum.acity/`；改 `preferences.txt` 前先停应用，注意残留 `social_quantum_*_requests.xml*` / `*_state.xml*` 可能跨档回放。双击入口运行在 Windows PowerShell 5.1 下，改脚本需保持 5.1 兼容。
- 验收后执行 `python tools ui -s <serial> ta-disable` 清理临时 `settings.ini`，并只停止本次启动的 AVD 和网关。
