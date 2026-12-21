# 4.07 原生补丁登记簿

[基线](0000-baseline.json) · [原生证据与 C++ 工程](../README.md) · [启动器选包规则](../../../scripts/README.md)

## 默认组合

[启动器](../../../scripts/start_game.ps1) 优先选择含 `0003` 至 `0010` 的 `offline-gameplay-room0-bounds`。默认包使用已通过隔离验收的签名 APK，补丁集合以 [patch_libaCity.py](../tools/patch_libaCity.py) 的 `PATCH_SETS` 为准。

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

从仓库根目录构建并签名默认 APK。

```powershell
$data = 'rebuild/local_service/data'
$build = Join-Path $data 'build-room0-bounds'
$sdkTools = Join-Path $env:ANDROID_SDK_ROOT 'build-tools/36.0.0'
python rebuild/native_layer/tools/patch_libaCity.py analysis/runtime/native-baseline/libaCity.so `
  "$build/libaCity.so" --report "$build/patch.json" --patch-set offline-gameplay-room0-bounds
python rebuild/local_service/tools/repack_apk.py apks/Megapolis_4.07_22480.apk "$build/unsigned.apk" `
  --endpoint 127.0.0.1:8765 --native-library "$build/libaCity.so" --offline-iap
& "$sdkTools/zipalign.exe" -f 4 "$build/unsigned.apk" "$build/aligned.apk"
& "$sdkTools/apksigner.bat" sign --ks "$data/native-static.keystore" --ks-key-alias local `
  --out "$build/Megapolis_4.07_room0_bounds_signed.apk" "$build/aligned.apk"
& "$sdkTools/apksigner.bat" verify "$build/Megapolis_4.07_room0_bounds_signed.apk"
```

签名验证通过后，把构建目录里的签名 APK 放到 `rebuild/local_service/data/`。等级门槛单项组合 `offline-gameplay-extra-object-level-gate` 仍可用于隔离对照。

回退 `0010` 时，把 `Megapolis_4.07_room0_bounds_signed.apk` 移出默认路径，保留 `Megapolis_4.07_produce_button_layout_signed.apk`，然后运行 `.\Play_Megapolis_407.bat -ReinstallApk`。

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
