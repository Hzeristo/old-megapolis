# 4.07 原生补丁登记簿

[基线](0000-baseline.json) · [原生证据与 C++ 工程](../README.md) · [启动器选包规则](../../../scripts/README.md)

## 默认组合

[启动器](../../../scripts/start_game.ps1) 优先选择 `Megapolis_4.07_fast_texture_load_signed.apk`（启用 `offline-gameplay-fast-texture-load`，包含 `0003` 至 `0013`，并在 `--offline-iap` 打包阶段一并叠加 Java 侧 `ACountryView` 滚轮缩放、`EditTextBackEvent` 输入法按键透传与 `ACity` 清单 `configChanges |= keyboard` 修复）。默认包使用已通过隔离验收的签名 APK，补丁集合以 [patch_libaCity.py](../tools/patch_libaCity.py) 的 `PATCH_SETS` 为准。

`0001`、`0002` 是早期静态资源诊断实验。4.07 以原始库为构建基线。`offline-gameplay` 组合启用灯塔出库补丁 `0003` 和合同席位加成补丁 `0004`。`offline-gameplay-low-latency` 在此基础上启用命令同步补丁 `0005`。

`0003-fixed-lighthouse-barn-placement` 让主城区救援灯塔 `mayak` 在普通仓库单击「应用」后按 `(68,17)` 直接出库。两个 Thumb 跳转接在仓库工具初始化末尾和原生出库命令的坐标检查处。初始化只给 `mayak` 自动确认，坐标分支仅限库存类型 ID `12489`。网关仍检查固定点位的占用情况。[补丁记录](0003-fixed-lighthouse-barn-placement.json)

`0004-contract-assistance-bonus` 让多个在场的配套建筑组共享一个每席金币加成。原生席位计算继续按建筑组聚合，加成合并取最大值。rev 126 的静态合同表在每个适用建筑阶段写入相同的 15% 金币值。[补丁记录](0004-contract-assistance-bonus.json)

`0005-command-sync-deadline` 把普通操作的同步期限设为「末条入队后 300 ms」和「首条入队后 1000 ms」中的较早者。ACK 后仍有待发命令时按原入队时间重新排期，恢复落盘队列时为重建的节点记时。HTTP 在途顺序、手动同步和失败后的退避沿用客户端原有逻辑。[补丁记录](0005-command-sync-deadline.json) · [Thumb 源码](0005-command-sync-deadline.S)

`0006-catalog-child-lookup` 在查找静态目录中的子类时复用查询字符串，命中后沿用原生插入路径。隔离 API 28 回放中，`add_extra_objects` 的游艇俱乐部完工耗时从 2.310 s 降到 0.557 s，铁路从 2.125 s 降到 0.808 s，两次完工都已落盘。[补丁记录](0006-catalog-child-lookup.json) · [Thumb 源码](0006-catalog-child-lookup.S)

<a id="candidates"></a>

`0007` 同时启用等级门槛短路和房间范围优化。等级不足时，提前排除符合原生短路条件的 AND 规则。`apply_real_object_modify_info` 发起强制扫描时，连续的外房间条目共用一次原生房间判断，并依次清空跟踪 ID。当前房间仍按原生顺序遍历，进图等其他调用点以及非强制扫描仍逐项检查房间。隔离主城回放中，房间判断从 3,667 次降到 2,396 次。铁路完工后生成的下一段工地在重启后保留正式 ID，并能继续投料。按对象变化的增量执行暂停开发。[房间范围记录](0007-extra-object-room-scope.json) · [房间范围源码](0007-extra-object-room-scope.S) · [等级门槛记录](0007-extra-object-level-gate.json) · [等级门槛源码](0007-extra-object-level-gate.S)

## 构建与回退

`0008` 修复赫利空收益气泡里的「开始」误报低地未解锁。原生房间表查不到低地时，核对当前主城的 `size_x_5` 边界，有效边界沿用原生区域导航。4.07 API 28 用有无低地边界的两份隔离档验证，已解锁时跳到低地，未解锁时仍显示立交桥门槛。[补丁记录](0008-lowland-bounds.json) · [Thumb 源码](0008-lowland-bounds.S)

`0009` 修复工业园区双料加工合同的 `[ 生产 ]` 按钮错位与点击区截断。原版 `produce_button`（`0x003306dc` 指向 `0x02d7ca08`）相对父容器 `consume_contracts_cell_struct::vfunc[15]` 上偏 `20.0f` 且宽 `1.5×`，导致按钮遮挡 `require_material_plate` 原料文本且仅底缘约 5px 落在父容器命中区内。补丁将 `0x003306dc` 改指 `buy_button` 零偏移矩形（`0x02d7ca90`），并调整 `require_material_plate` 手机端 `y: 3.0f → 8.0f`（`0x0033b172`）、`cy: 39.0f → 44.0f`（`0x0033b186`）与平板端 `y: 6.0f → 20.0f`（`0x0033b1a2`）。隔离 API 28 rev 151 实机确认炼钢厂、光纤厂、微芯片厂双料卡片零遮挡，按钮正中与左上角点击均正常开工扣料并冷启动持久化，单料造纸厂 `[ 购买 ]` 无回退。[补丁记录](0009-produce-button-layout.json)

`0010` 将 `0008` 在 `0x02f43000` 处的 Room-0 实时边界回退从写死的 `size_x_5`（低地）泛化到所有 Room-0 `size_x_*` 扩地键（长度 ≥ 7 且前缀 `size_x_`），修复地质量子商场「开始」按钮与世界地图大湖区（`zone_9` / `size_x_10`）及其他已解锁主城分区在省略 `room_information` 时误报未解锁与错显锁标的问题。隔离 API 28 rev 154 正反对照实机验证：含 `size_x_10`（`9×9`）存档点击地质量子「开始」与世界地图大湖区均正常激活 `zone_9` 并消除所有已解锁主城分区的误锁，沙漠与群岛保持锁定；移除 `size_x_10` 与利维坦桥的锁定对照档仍显示大湖区锁标并弹出建造利维坦桥提示。[补丁记录](0010-room0-bounds.json) · [Thumb 源码](0010-room0-bounds.S)

`0011` 配合服务端恢复下发全房间 `<country room_information>` JSON（含 `available` 与全部已解锁 `size_x_*`/`size_y_*`，覆盖全量响应与轻量 `head_only` ACK），在 `sqc_field_bounds::load_from_country_info` 入口 `0x0175820a` 将 `beq.w 0x01758a08` 改为无条件 `b.w 0x01758a08`，跳过 `room_information` 对 `sqc_field_bounds` 的覆盖以继续强制采用 `<field bounds=...>` 精确矩形（保障 `商店→扩建` 与 `act_of_expanding` 不报 `1041`），同时将 `0x02f43000` 实时边界兜底从仅限 Room 0 泛化为任意当前活跃房间（`r5 == [game, #668]`），彻底修复 Room 1（工业园区）及所有房间同房与跨房世界地图导航回退。隔离 API 28 rev 155 正反对照实机验证：Room 1 矿区各岛（`size_x_2/3/4`）与资源导航地图（铀/白金/天然气）直达无回退，Room 1 ↔ Room 0 跨房互跳与世界地图锁标完全准确，Room 1（`1/32`）与 Room 0（`1/63`）`商店→扩建` 及 2 张扩地证书 `city2_expand11_acts` 零 `1041` 报错并冷启动持久化，移除 Room 1 `size_x_2` 与 Room 0 `size_x_10` 的锁定对照档仍准确显示锁标并分别弹出建造库塔恩桥与利维坦桥提示。[补丁记录](0011-room-info-field-bounds.json) · [Thumb 源码](0011-room-info-field-bounds.S)

`0012` 修复新机场两类客机（中程客机 `passenger_airplane1..10` 与远程客机 `long_haul_airplane1..7`）每次发乘客航班都必须手动逐个点选 5–14 位邻居的体验痛点（4.07 原生在派飞时丢弃邻居列表并向 `fill_route_friends` 硬编码传入空 `std::vector`）。补丁仅挂钩 `city_plane_transport_station_route_dlg::on_init_dialog`（`vfunc[52]`，`0x01142e18`），经 `0x02050f78` 中继跳至 `0x02f44000`：先调用原父类初始化填充 `m_friends_list` 与控件，再按 `m_vehicle->max_stops`（`[m_vehicle + 52]`）依次自动预选前 `N` 位可用邻居（`state == 1 → is_selected = 1, state = 0`）、同步 `[dlg + 608]` 已选计数并调用 `vfunc[80]`（`update_ui`）刷新收益与「调运机场」按钮状态，不影响公交、铁路、货机与公务机，同时完整保留手动取消/改选与原生乘客/金币余额校验。隔离 API 28 rev 168 实机确认：6 级中程客机打开 10 站合同即预选 `10/10`（`210000/210000`），手动取消 1 位降为 `9/10`、改选第 3 页另 1 位恢复 `10/10` 并精准上报 10 站路由；6 级远程客机打开 14 站合同即预选 `14/14`（`322000/322000`）并一键直发；乘客精准单次扣减（`9381 → 81`），冷启动两架在飞状态与国际站 `14/14` 列车全部正常，零 HTTP/Lua 报错。[补丁记录](0012-plane-route-preselect.json) · [Thumb 源码](0012-plane-route-preselect.S)

`0013` 解除 4.07 原生面向早期手机的拖图贴图加载节流与低并发下载上限，大幅加快拖拽/跳转时地表瓦片与建筑从低清 `_mip` 缩略块升级至高清纹理的速度。补丁仅原地修改 7 条 Thumb-2 指令（不扩展追加段）：在 `sqc_resources_manager::process_memory_mgt` 中绕过 66 ms 滚动动画停载门控（`0x01e451ae`）、200 ms `need_reload` 队列清空（`0x01e4522e`）及 1000 ms 批量加载禁用门控（`0x01e45264`，原版导致拖图松手后 1 秒内退化为 Loop 3 每帧仅解码 1 张贴图），保留原有 33.3 ms 单帧预算与 512 MB VRAM 阈值；同时在 `sqc_resources_downloader::tick`（`0x01e43202`/`0x01e43228`/`0x01e43232`/`0x01e43238`）将地表瓦片（优先级 0）与常规资源的 HTTP 并发上限从 `2/5` 统一提升至 `16`。隔离 API 28（原生 `2560×1440 @ 480 dpi` 窗口，rev 170，真档隔离副本）对照实机确认：同一主城河道双滑屏下，冷缓存 27 张地表瓦片下载耗时由 `1.797 s`（`15.0 张/秒`）降至 `0.915 s`（`29.5 张/秒`），松手瞬间 `t=0.000 s` 清晰度由模糊 `7.684`（冷缓存）/ `7.477`（热缓存）跃升至 `13.012` / `13.160`（与静止满清 `13.16` 持平，零 `_mip` 拼缝），冷重启保持 `57.43 FPS`、610 次网关请求零本地 HTTP/Lua/崩溃报错。[补丁记录](0013-fast-texture-load.json)

从仓库根目录构建并签名默认 APK。

```powershell
$data = 'rebuild/local_service/data'
$build = Join-Path $data 'build-fast-texture-load'
$sdkTools = Join-Path $env:ANDROID_SDK_ROOT 'build-tools/36.0.0'
python rebuild/native_layer/tools/patch_libaCity.py analysis/runtime/native-baseline/libaCity.so `
  "$build/libaCity.so" --report "$build/patch.json" --patch-set offline-gameplay-fast-texture-load
python rebuild/local_service/tools/repack_apk.py apks/Megapolis_4.07_22480.apk "$build/unsigned.apk" `
  --endpoint 127.0.0.1:8765 --native-library "$build/libaCity.so" --offline-iap
& "$sdkTools/zipalign.exe" -f 4 "$build/unsigned.apk" "$build/aligned.apk"
& "$sdkTools/apksigner.bat" sign --ks "$data/native-static.keystore" --ks-key-alias local `
  --out "$build/Megapolis_4.07_fast_texture_load_signed.apk" "$build/aligned.apk"
& "$sdkTools/apksigner.bat" verify "$build/Megapolis_4.07_fast_texture_load_signed.apk"
```

签名验证通过后，把构建目录里的签名 APK 放到 `rebuild/local_service/data/`。等级门槛单项组合 `offline-gameplay-extra-object-level-gate` 仍可用于隔离对照。

回退 `0013` 时，把 `Megapolis_4.07_fast_texture_load_signed.apk` 移出默认路径并保留 `Megapolis_4.07_plane_route_preselect_signed.apk`；回退 `0012` 时，再移出 `Megapolis_4.07_plane_route_preselect_signed.apk` 并保留 `Megapolis_4.07_ime_input_signed.apk`；回退输入法桥接包时，再移出 `Megapolis_4.07_ime_input_signed.apk` 并保留 `Megapolis_4.07_room_info_bounds_signed.apk`；回退 `0011` 时，再移出 `Megapolis_4.07_room_info_bounds_signed.apk`（若同时回退至不含 `0011` 的旧包，须一并停用 `legacy_xml.py` 的 `room_information` 输出），保留 `Megapolis_4.07_room0_bounds_signed.apk`，然后运行 `.\Play_Megapolis_407.bat -ReinstallApk`。

## 登记要求

这里登记机器码或 ELF 层 patch。每个 patch 使用独立记录，至少包含：

```text
input_sha256:
virtual_address:
file_offset:
original_bytes:
replacement_bytes:
reason:
runtime_evidence:
rollback:
```

禁止只凭字符串、HTTP 响应或一次启动结果提交 native patch。

## 早期诊断

[0001 记录](0001-skip-version2-repacker-branch.json) · [0002 记录](0002-force-framework-read-binary-success.json)

`0001-skip-version2-repacker-branch` 是第一枚诊断 patch（文件名保留为历史实验名称）：它把 `0x1a3387e` 的 requested-version 条件分支改成无条件跳转。现在已确认该分支会构造 `storage_repacker_2`，其 slot 1 接收 `storage_container` 并在 `0x1f64c48` 按 section id 取 section；这枚 patch 仍只是在 gate 上做诊断，不能替代真实 payload 或证明成功读取。它必须在原始 baseline hash 上应用，并以模拟器日志判断；它不是最终修复。

`0002-force-framework-read-binary-success` 是第二枚诊断 patch：它把 `framework_base` 调用 `read_binary_information` 后的 `0x19ee220` 条件错误分支改为正常继续路径；parser 仍执行，目的是区分“parser 失败”与“上层拒绝继续”的影响。
