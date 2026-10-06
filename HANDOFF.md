# Megapolis old-client handoff

## 目标

考古 Social Quantum《Megapolis》的旧客户端，判断 2016～2018 版本中哪些规则、资源和逻辑在客户端，哪些依赖服务端；为离线复刻或精神续作评估工程边界。

## 当前状态

- 工作目录：仓库根目录
- Git：首个治理提交包含源码、规格和审阅摘要；APK、解包树和运行数据按 `.gitignore` 保留在本地。
- APK：
  - 2.80（2016-03-09）
  - 2.85（2016-04-05）
  - 3.40（2016-12-27）
  - 4.07（2018-11-06）
- 2.80 / 2.85 用于对照军事基地更新前后差异。
- JADX 1.5.6 已通过 CLI 执行。4.07 正式 dump 位于 `analysis\apk-dump\Megapolis_4.07_22480\`，包括完整解包、6241 个 Java 文件、解码清单、APK 清单、native 关键字符串和只读 ELF/JNI binary dump。
- 初始 native xref/call-path 分析已定位 revision/static-object 状态机的函数簇；结果见 `analysis\apk-dump\Megapolis_4.07_22480\native-binary-dump\NATIVE-XREF-CALLGRAPH.md`。named-storage 诊断字符串的直接 PIC 引用尚未恢复，暂列为分析限制。
- wider Thumb scan 已恢复 `read_binary_information::load_statics`：`0x1a3374c..0x1a3514c`，`named_storage_read(1)` 引用在 `0x1a3385c`，version-2 分支约在 `0x1a33878`；下一步转为原始 `libaCity.so` 的可回滚 patch 和模拟器验收。
- SHA-256：见 [`notes/SHA256.json`](notes/SHA256.json)。原始 APK 仅在隔离 Android 环境中使用，4.07 的正式 dump 和运行证据另见接入状态文档。
- 当前没有可恢复的旧账号或城市存档。
- 当前原始客户端的阻塞已确认在 `libaCity.so` 的 version-2 named storage 解析；Java 只负责 Activity、生命周期和 HTTP 传输桥。
- 已决定进入 Android Studio/Gradle 级别的本地二次开发准备阶段，先建立可重复构建、native 替换和实机日志验证链。
- `rebuild/native_layer/` 已建立为 native/CMake 重建工作区；它是 binary evidence、ABI contract 和 patch ledger 的工程入口，不是声称恢复了原始 C++ 源码。
- CMake 3.22.1、Ninja 和 NDK 21.4.7075529 已自动安装到 `D:\Android\Sdk`；native reconstruction 静态库和 API 28 `armeabi-v7a` smoke executable 已成功编译。

## 下一步

1. 建立 Android Studio/Gradle 宿主工程，固定 `armeabi-v7a`、包名、资源、签名和模拟器验证链。
2. 将 `libaCity.so` 作为可替换 native 依赖，保留每次 patch 的 hash 和实机日志。
3. 在 `rebuild/native_layer/` 内定向分析 `read_binary_information`、静态对象 downloader 和 server config 状态机；不要再猜测伪造 version-2 头。
4. 对照 2.80 → 2.85 → 3.40 → 4.07，记录规则和内容变化。
5. 将事实、推断和可复刻部分分开记录；不要把第三方魔改 APK 当作基线。
