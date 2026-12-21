# 原生库反汇编参考

| 构建 | ABI | ELF | 已落盘范围 |
| --- | --- | --- | --- |
| Megapolis 4.07.22480 | `armeabi-v7a` | `libaCity.so` | [地址索引](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/index.json) · [范围清单](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/ranges.json) |

## 文件布局

```text
analysis/native-reference/
  <构建>/<ABI>/<ELF>/
    ranges.json
    index.json
    sections/<ELF section>/<原生模块>/<ELF VA>-<函数或片段>.disasm
```

`ranges.json` 记录所用 ELF 的 SHA-256、指令集、地址区间和命名依据。`index.json` 由 ELF 和范围清单生成，含 `PT_LOAD` 映射、section 表、每段的文件偏移及原始字节 SHA-256。`sections/text` 对应 `.text`，`sections/plt` 对应 `.plt`。入口地址使用 ELF VA，结束地址不包含在区间内。Thumb 入口地址清除最低位，与补丁记录和 ASLR 还原后的地址对齐。

| 原生模块 | 常用入口 |
| --- | --- |
| 平台边界 | [日志 PLT 槽](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/plt/platform/00280f54-android-log-print-plt.disasm) · [JNI_OnLoad](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/platform/00bc3d3c-jni-on-load.disasm) |
| 字段和对象变更 | [城市字段更新](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/field/01766b58-apply-real-object-modify-info.disasm) · [基础字段应用](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/field/019dbfe4-apply-base-field-modifications.disasm) · [格点占用查询](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/field/0176d456-lookup-point.disasm) |
| 附属物 | [候选扫描](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/extra-objects/0175c9d8-add-extra-objects.disasm) · [构造和登记](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/extra-objects/0175d210-create-extra-object.disasm) |
| 条件判定 | [前置条件包装函数](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/requirements/00c96d24-check-extra-object-requirements.disasm) · [排除规则](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/requirements/00c96280-check-exclude-objects.disasm) |
| 对象目录 | [工地属性读取](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/catalog/013bdf64-read-building-place-info.disasm) · [目录子类查找](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/catalog/01978b58-lookup-catalog-child.disasm) |
| 命令同步 | [投料回调](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/commands/012532bc-apply-material-callback.disasm) · [入队调度](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/commands/01cb21b0-schedule-sync-after-enqueue.disasm) · [确认后的调度](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/commands/01cb4cbc-schedule-sync-after-ack.disasm) |
| 协议解析 | [读取剩余施工时间](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/protocol/019bebe4-parse-object-process-end.disasm) · [应用计时器](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/protocol/019d1f14-apply-object-process-end.disasm) |

<a id="historical-evidence"></a>

## 历史研究的反汇编入口

| 研究记录 | 反汇编入口 |
| --- | --- |
| [建筑类映射和版本优先级](../../notes/gameplay/BUILDING-CLASS-AUDIT.md#类映射规则) | [加载 hierarchy](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/catalog/019767b0-load-hierarchy-class-mappings.disasm) · [按对象名和父类选择映射](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/catalog/01977640-select-hierarchy-class-mapping.disasm) |
| [交通 ABBA 键与旧 XML 协议](../../notes/COMPONENT-SPEC.md) | [交通配置](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/catalog/015c3fa8-read-city-transport-config.disasm) · [登录响应](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/protocol/01bb1f40-parse-get-user-id-response.disasm) · [仓库同步](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/protocol/01a25304-sync-barn-from-xml.disasm) · [工厂工作态校验](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/commands/014caaa4-factory-local-proc-tick.disasm) |
| [好友合同协助](../../notes/gameplay/CONTRACT-FRIEND-ASSIST.md#原生协议与隔离验证) | [读取访客属性](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/protocol/01481ea8-read-visitors-from-country.disasm) · [拾取合同](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/commands/014edfcc-factory-local-proc-pick.disasm) · [协助金币](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/requirements/00c99c86-calculate-contract-assist-gold.disasm) |
| [静态资产与引擎约束](../../notes/COMPONENT-SPEC.md#class-factory) | [分块读取](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/archive/01f6a324-read-stream-to-string.disasm) · [工地任务锁](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/requirements/014b8f80-buildsite-is-locked-by-quest.disasm) |
| [SQA 兼容规则](../../notes/assets/WEB-ASSET-RECOVERY-AUDIT.md) | [.nqm 纹理上传](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/archive/021a22d4-nqm-texture-lazy-upload-gpu.disasm) |
| [Named Storage 格式](../../notes/assets/NAMED-STORAGE-RECOVERY.md) | [静态数据加载](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/named-storage/01a3374c-load-statics.disasm) · [读取字符串表](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/named-storage/01f67bf4-storage-repacker-2-read-string-table.disasm) · [写回](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/named-storage/01f67fbc-storage-repacker-2-write.disasm) · [section 递归读取](Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/named-storage/01f66f5c-storage-section-read-recursive.disasm) |

## 查询和再生成

从仓库根目录查地址。`python tools ref` 只做查询，对应生成器的 `--find`。完整索引、Java 反编译目录和 UI 操作见[开发工具](../../tools/README.md)。

```powershell
python tools ref 0x01767020
```

[生成器](../../rebuild/local_service/tools/build_native_reference.py) 默认使用 `analysis/runtime/native-baseline/libaCity.so`。也可通过 `--so rebuild/local_service/data/original_libaCity.so` 指定同哈希原始库。更新 `ranges.json` 后才需要重新生成。

```powershell
python rebuild/local_service/tools/build_native_reference.py --check   # 只校验
python rebuild/local_service/tools/build_native_reference.py           # 重写索引和片段
```

`--find` 只读落盘索引和反汇编文件，也接受带 Thumb bit 的入口地址。生成器使用 NDK 21.4.7075529 的 LLVM 9 `llvm-objdump`，可用 `--objdump` 指向其他安装位置。生成前校验整个 ELF 的 SHA-256，随后检查每段的区间、排列和显示字节。生成的文件可以脱离 ELF 和 SQLite 索引阅读。

遇到库中尚未落盘的地址，用 [`re_query.py`](../../rebuild/local_service/tools/re_query.py) 的 `func`、`xref` 或 `disasm` 交叉核对，再把需要复用的范围加入 `ranges.json`。函数名来自 [已核对符号表](../../rebuild/local_service/tools/native_symbols_407.json) 或 ELF 导出，其他入口用行为标签和调用点说明。线性反汇编可能把内联字面量、跳表或字符串解成指令。需要追控制流时，从已知入口沿分支核对。

各实验可以引用本库的相对路径及 ELF VA。补丁写入和新增段的源码见 [原生补丁目录](../../rebuild/native_layer/patches/README.md)，实机验证见各自的运行记录。原始 JNI 和交叉引用报告仍可从 [APK 分析目录](../apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-BINARY-DUMP.md) 查阅。
