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

> **状态归档（2026-12-12）**：以下 `0001`、`0002` 两枚补丁为 2026-10-06 无真实静态资源时期的诊断实验记录。2026-12-12 已通过国际服公开 CDN 获取完整 `abba\x02/\x03` 真实样本，4.07 现行主线采用**零 native patch** 基线运行；若后续需新增功能型补丁（如复活隐藏菜单入口），仍须严格按本登记簿模板登记。

禁止只凭字符串、HTTP 响应或一次启动结果提交 native patch。

`0001-skip-version2-repacker-branch` 是第一枚诊断 patch（文件名保留为历史实验名称）：它把 `0x1a3387e` 的 requested-version 条件分支改成无条件跳转。现在已确认该分支会构造 `storage_repacker_2`，其 slot 1 接收 `storage_container` 并在 `0x1f64c48` 按 section id 取 section；这枚 patch 仍只是在 gate 上做诊断，不能替代真实 payload 或证明成功读取。它必须在原始 baseline hash 上应用，并以模拟器日志判断；它不是最终修复。

`0002-force-framework-read-binary-success` 是第二枚诊断 patch：它把 `framework_base` 调用 `read_binary_information` 后的 `0x19ee220` 条件错误分支改为正常继续路径；parser 仍执行，目的是区分“parser 失败”与“上层拒绝继续”的影响。

