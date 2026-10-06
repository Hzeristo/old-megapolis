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

禁止只凭字符串、HTTP 响应或一次启动结果提交 native patch。version-2 named-storage 仍是待解析格式，不得用伪造长度或版本头掩盖失败。

`0001-skip-version2-repacker-branch` 是第一枚诊断 patch：它只跳过 `0x1a3387e` 的 version-2 专用 repacker 分支，必须在原始 baseline hash 上应用，并以模拟器日志判断是否继续保留。它不是已确认的最终修复。

