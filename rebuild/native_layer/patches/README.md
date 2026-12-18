# Native patch ledger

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

`0001`、`0002` 是早期静态资源诊断实验。4.07 以原始库为构建基线。`offline-gameplay` 组合启用灯塔出库补丁 `0003` 和合同席位加成补丁 `0004`。

`0003-fixed-lighthouse-barn-placement` 让主城区救援灯塔 `mayak` 在普通仓库单击「应用」后按 `(68,17)` 直接出库。两个 Thumb 跳转接在仓库工具初始化末尾和原生出库命令的坐标检查处。初始化只给 `mayak` 自动确认，坐标分支仅限库存类型 ID `12489`。网关仍检查固定点位的占用情况。[补丁记录](0003-fixed-lighthouse-barn-placement.json)

`0004-contract-assistance-bonus` 让多个在场的配套建筑组共享一个每席金币加成。原生席位计算继续按建筑组聚合，加成合并取最大值。rev 126 的静态合同表在每个适用建筑阶段写入相同的 15% 金币值。[补丁记录](0004-contract-assistance-bonus.json)

禁止只凭字符串、HTTP 响应或一次启动结果提交 native patch。

`0001-skip-version2-repacker-branch` 是第一枚诊断 patch（文件名保留为历史实验名称）：它把 `0x1a3387e` 的 requested-version 条件分支改成无条件跳转。现在已确认该分支会构造 `storage_repacker_2`，其 slot 1 接收 `storage_container` 并在 `0x1f64c48` 按 section id 取 section；这枚 patch 仍只是在 gate 上做诊断，不能替代真实 payload 或证明成功读取。它必须在原始 baseline hash 上应用，并以模拟器日志判断；它不是最终修复。

`0002-force-framework-read-binary-success` 是第二枚诊断 patch：它把 `framework_base` 调用 `read_binary_information` 后的 `0x19ee220` 条件错误分支改为正常继续路径；parser 仍执行，目的是区分“parser 失败”与“上层拒绝继续”的影响。

