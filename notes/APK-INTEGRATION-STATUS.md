# APK 接入状态

日期：2026-10-05

## 环境

- Android Studio：`D:\Android\Android Studio`
- SDK、emulator、ADB、build-tools：`D:\Android\Sdk`
- AVD：`D:\Android\Avd`
- native toolchain：CMake `3.22.1`、Ninja（随 CMake）、NDK `21.4.7075529`，均安装在 `D:\Android\Sdk`
- 可运行 4.07 的验证环境：API 28 Google APIs x86，依靠 ARM Native Bridge 加载 `armeabi-v7a` 原生库。
- API 37 x86_64 无法安装 4.07，原因是 ABI 不匹配；API 28 ARM64 镜像无法在本机启动。

## 已完成的接入事实

- APK 可被重打包、zipalign、签名、安装，并在隔离模拟器中加载原生库。
- 通过修改 `libaCity.so` 中的静态服务器 fallback，客户端已经实际请求本地 `apps_ios.yml`、`revision.xml` 和 `REVISION.txt`。
- 兼容网关返回的 revision 结构已被 native 接受，客户端进入静态对象下载阶段并请求 `rev=108` 对象。
- HTTP 下载阶段已经可以由本地 fixture 完成；随后 native 进入 `framework_base::load_statics`。

## 当前阻塞

下载完成后，native 在 `read_binary_information` 读取 `city_items_2.bin` 时报告：

```text
cannot load storage with requested version 2
```

随后出现 `load_static_object_error`，点击联网只会重复 revision/静态对象下载和加载流程。

本轮已退役网关中伪造四字节 version=2 头的最小试探性修复；它没有改变 native 解析结果。后续不再用服务端猜测二进制头来掩盖格式问题。

## 正式 dump 与 Java 结论

- 原始输入：`apks/Megapolis_4.07_22480.apk`
- SHA-256：`30771660B24EED8A23E1832916B5D8712297E4028D92C6E7D3EA6C1C17493AAE`
- dump 摘要和 Java/native 边界报告：`analysis/apk-dump/Megapolis_4.07_22480/JAVA-COUPLING-AUDIT.md`
- native binary dump（ELF sections、JNI exports、相关字符串偏移和 JNI Thumb 边界反汇编）：`analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-BINARY-DUMP.md`
- native xref/call-path 分析：`analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-XREF-CALLGRAPH.md`
- Java 入口 `ACity` 只加载 `aCity`；`GameMain` 把生命周期、路径和初始化交给 native；`NetDownloader` 只是 HTTP 传输桥。
- revision、静态对象下载、`read_binary_information` 和 version-2 named storage 均位于 `libaCity.so`，不能通过 Java 小补丁独立解决。
- 初始 xref 已将 `revision.xml`、`check_revision`、`check_static_objects_exist_in_bundle`、`download_revision_error` 和 `download_static_object_error` 定位到 `0x0199xxxx–0x019bxxxx` 的 native 函数簇；`nativeInit` / `nativeSetPaths` 与该函数簇之间存在 framework 对象/回调边界。
- wider Thumb xref 已恢复 `read_binary_information::load_statics` 函数范围 `0x1a3374c..0x1a3514c`；`named_storage_read(1)` 日志引用位于 `0x1a3385c`，直接 caller 为 `0x19ee098`。version-2 分支在 `0x1a33878` 附近，随后进入间接的 named-storage/repacker 路径。

## Native C++ 工作区

`rebuild/native_layer/` 已建立为正式 native 重建入口。它保留原始 `libaCity.so` 的 imported anchor、ABI 契约、证据索引和 patch ledger；不把 stripped binary 或反编译伪源码当作可编译 C++。后续 `read_binary_information`、named-storage 和静态加载状态机的重建代码只进入 `src/recovered/`，并以 API 28 模拟器实测日志验收。

当前已编译通过：

- `megapolis_native_reconstruction`：revision XML 最小解析、静态对象存在/大小检查；
- `megapolis_native_smoke`：Android `armeabi-v7a` / API 28 smoke executable。

这两个目标证明 native 工程链可用，但尚未替代原始 `libaCity.so` 的完整 JNI/渲染/游戏逻辑。

## 二次开发决策

正式进入 Android Studio/Gradle 级别的本地二次开发准备阶段。第一阶段必须提供：

1. 固定 `armeabi-v7a`、包名、资源、签名和模拟器验证链；
2. 可替换的 `libaCity.so` 依赖及每次 patch 的 hash 记录；
3. 可重复构建、安装、请求日志和 APK console 日志归档；
4. Java 宿主只承担平台桥、网络桥、日志和本地错误报告，不把 JADX 输出直接当作可编译源码。

本地工程建立后，再对 `read_binary_information` 和静态加载状态机做定向 native 分析；在此之前不继续修改二进制格式猜测。

## 验收规则

真实 APK 在隔离模拟器中的输出日志，以及可用时的 Computer Use 界面观察，是功能验收依据。单元测试、接口测试、健康检查和开发期回归检查只用于定位问题。
