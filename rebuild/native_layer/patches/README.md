# 4.07 原生补丁登记簿

[基线](0000-baseline.json) · [原生证据与 C++ 工程](../README.md) · [启动器选包规则](../../../scripts/README.md) · [候选实验](#candidates)

## 默认组合

[启动器](../../../scripts/start_game.ps1) 优先选择含 `0003` 至 `0006` 的 `offline-gameplay-catalog-lookup`。`0007` 的两个实验均使用隔离包。补丁集合以 [patch_libaCity.py](../tools/patch_libaCity.py) 的 `PATCH_SETS` 为准。

`0001`、`0002` 是早期静态资源诊断实验。4.07 以原始库为构建基线。`offline-gameplay` 组合启用灯塔出库补丁 `0003` 和合同席位加成补丁 `0004`。`offline-gameplay-low-latency` 在此基础上启用命令同步补丁 `0005`。

`0003-fixed-lighthouse-barn-placement` 让主城区救援灯塔 `mayak` 在普通仓库单击「应用」后按 `(68,17)` 直接出库。两个 Thumb 跳转接在仓库工具初始化末尾和原生出库命令的坐标检查处。初始化只给 `mayak` 自动确认，坐标分支仅限库存类型 ID `12489`。网关仍检查固定点位的占用情况。[补丁记录](0003-fixed-lighthouse-barn-placement.json)

`0004-contract-assistance-bonus` 让多个在场的配套建筑组共享一个每席金币加成。原生席位计算继续按建筑组聚合，加成合并取最大值。rev 126 的静态合同表在每个适用建筑阶段写入相同的 15% 金币值。[补丁记录](0004-contract-assistance-bonus.json)

`0005-command-sync-deadline` 把普通操作的同步期限设为「末条入队后 300 ms」和「首条入队后 1000 ms」中的较早者。ACK 后仍有待发命令时按原入队时间重新排期，恢复落盘队列时为重建的节点记时。HTTP 在途顺序、手动同步和失败后的退避沿用客户端原有逻辑。[补丁记录](0005-command-sync-deadline.json) · [Thumb 源码](0005-command-sync-deadline.S)

`0006-catalog-child-lookup` 在查找静态目录中的子类时复用查询字符串，命中后沿用原生插入路径。隔离 API 28 回放中，`add_extra_objects` 的游艇俱乐部完工耗时从 2.310 s 降到 0.557 s，铁路从 2.125 s 降到 0.808 s，两次完工都已落盘。附属物候选遍历仍待改为按依赖更新。[补丁记录](0006-catalog-child-lookup.json) · [Thumb 源码](0006-catalog-child-lookup.S)

## 构建与回退

从仓库根目录构建并签名默认 APK。

```powershell
$data = 'rebuild/local_service/data'
$build = Join-Path $data 'build-catalog-lookup'
$sdkTools = Join-Path $env:ANDROID_SDK_ROOT 'build-tools/36.0.0'
python rebuild/native_layer/tools/patch_libaCity.py analysis/runtime/native-baseline/libaCity.so `
  "$build/libaCity.so" --report "$build/patch.json" --patch-set offline-gameplay-catalog-lookup
python rebuild/local_service/tools/repack_apk.py apks/Megapolis_4.07_22480.apk "$build/unsigned.apk" `
  --endpoint 127.0.0.1:8765 --native-library "$build/libaCity.so" --offline-iap
& "$sdkTools/zipalign.exe" -f 4 "$build/unsigned.apk" "$build/aligned.apk"
& "$sdkTools/apksigner.bat" sign --ks "$data/native-static.keystore" --ks-key-alias local `
  --out "$data/Megapolis_4.07_catalog_lookup_signed.apk" "$build/aligned.apk"
& "$sdkTools/apksigner.bat" verify "$data/Megapolis_4.07_catalog_lookup_signed.apk"
```

回退 `0006` 时把 `Megapolis_4.07_catalog_lookup_signed.apk` 移出默认路径，然后运行 `.\Play_Megapolis_407.bat -ReinstallApk` 安装上一版低延迟签名 APK。

<a id="candidates"></a>

## 隔离候选

`0007` 仍是隔离候选。等级门槛短路提前排除等级不足且使用 AND 规则的前置检查。新增的房间范围优化只用于 `apply_real_object_modify_info` 发起的强制扫描，在一次原生房间判断后依次排除连续的外房间条目，并按原语义清空其跟踪 ID。当前房间的候选沿用原判定及写入顺序。主城存档原始列表有 3,667 项，原生逐项房间检查从 3,667 次降到 2,396 次。进图等其他调用点及非强制扫描走原生路径。同房间按对象、标签、占用和任务变化的增量更新仍待验证。

构建房间范围候选时沿用上面的签名流程，将组合改为 `offline-gameplay-extra-object-room-scope`，并输出到隔离目录的 `Megapolis_4.07_extra_object_room_scope_candidate.apk`。回退时在同一隔离 AVD 装回 `0006`。 [房间范围记录](0007-extra-object-room-scope.json) · [房间范围源码](0007-extra-object-room-scope.S) · [等级门槛记录](0007-extra-object-level-gate.json) · [等级门槛源码](0007-extra-object-level-gate.S)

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
