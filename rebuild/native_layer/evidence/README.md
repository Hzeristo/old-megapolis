# Evidence index

当前 native 证据来自：

- `analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-BINARY-DUMP.md`
- `analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-XREF-CALLGRAPH.md`
- `HANDOFF.md` & `notes/ENGINEERING-LESSONS.md`
- `rebuild/local_service/data/` 下的本地模拟器运行日志（该目录被忽略，不进入 Git）

每个重建函数或 binary patch 必须关联：

1. 输入库 SHA-256；
2. ELF 虚拟地址和文件偏移；
3. 运行日志中的触发路径；
4. 修改前后行为；
5. API 28 实机/模拟器验证结果。

