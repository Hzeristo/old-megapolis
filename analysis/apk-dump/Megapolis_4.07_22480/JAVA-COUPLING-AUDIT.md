# Megapolis 4.07 Java / native 耦合审阅

日期：2026-10-05
输入 APK：`apks/Megapolis_4.07_22480.apk`
SHA-256：`30771660B24EED8A23E1832916B5D8712297E4028D92C6E7D3EA6C1C17493AAE`

## Dump 产物

- `apk-contents/`：原始 APK 的完整 ZIP 解包结果。
- `jadx-cli/`：JADX 1.5.6 命令行反编译结果；共写出 6241 个 Java 文件、约 28.5 MB 源文本。
- `manifest.decoded.xml`：`apkanalyzer` 解码的清单。
- `aapt2-badging.txt`：包名、版本、ABI/资源等 APK 元数据。
- `apk-file-inventory.tsv`：解包文件和大小清单。
- `native-key-strings.txt`：从 `libaCity.so` 提取的与 JNI、server config、revision、静态对象和 named storage 相关的 ASCII 字符串。
- `jadx-cli.log`：完整反编译日志。JADX 报告 12 个方法无法完整还原，依赖库存在大量 try/catch 和类型推断警告；这些警告不影响下面对入口和 native 边界的判断。

## Java 入口和职责

### Android 入口

清单确认：包名 `com.socialquantum.acity`，版本 `4.07` / versionCode `22480`，主 Activity 是 `com.socialquantum.acity.ACity`，`minSdkVersion=14`、`targetSdkVersion=23`，ABI 依赖 `armeabi-v7a`。

`ACity` 的静态初始化只有一条关键路径：

```java
System.loadLibrary("aCity");
```

对应文件：`jadx-cli/sources/com/socialquantum/acity/ACity.java:24-26`。

### 生命周期和 native 边界

`GameMain` 声明了整组 native 方法，包括创建、路径设置、初始化、渲染、生命周期、设备信息、平台信息、触摸和通知等。构造函数调用 `nativeCreate()`；`setupPaths()` 调用 `nativeSetPaths(apk, document, cache)`；`init()` 最后调用 `nativeInit()` 并以其结果决定游戏初始化是否成功。

对应文件：`jadx-cli/sources/com/socialquantum/acountry/GameMain.java:69-147,381-387,398-404,413-477`。

`ACountry.onCreate()` 负责创建 `GameMain`、初始化 Java 侧 HTTP 客户端、调用 `game_main.init()`，失败时结束 Activity。Java Activity 因此是宿主壳，不是游戏规则或静态对象协议的实现者。

### HTTP 层

`NetDownloader` 使用 Apache `DefaultHttpClient` 执行 native 传入的 GET/POST URL 和 body，读取响应后通过 `onHttpRequestExecute(id, buffer, status)` 回调 native。类中没有 revision XML、静态对象名、named storage 或游戏 API 路由表。

对应文件：`jadx-cli/sources/com/socialquantum/acountry/NetDownloader.java:31,118-161,233-244`。

Java 侧可见的 `GameConfig` 主要是包名、社交平台参数、支付商品映射、帮助中心和通知配置；没有发现 4.07 静态对象加载链。

## Native 证据

原始库 `apk-contents/lib/armeabi-v7a/libaCity.so` 大小为 47,563,388 字节。导出字符串包括 `Java_com_socialquantum_acountry_GameMain_nativeInit`、`Java_com_socialquantum_acountry_NetDownloader_onHttpRequestExecute` 等完整 JNI 入口；这表明 Java 的网络传输和生命周期都由同一个 native 游戏库驱动。

`native-key-strings.txt` 同时包含以下 native 子系统线索：

- `sqc_static_objects_downloader`、`objects_downloader`、`revision_info`、server config 解析和静态 URL 选择；
- `framework_base::load_statics`、`city_framework::load_statics`；
- `read_binary_information::load_statics`、`named_storage_read`、`cannot load storage with requested version` diagnostics；
- `script_binary_data`、`object_information_provider`、`game_defs`、`city_items.bin` / `city_items.yml`；
- `check_static_objects_exist_in_bundle`、`load_static_object_error` 和原始静态服务器地址。

这些字符串与模拟器实测日志完全对齐：HTTP 下载成功后，native 进入 `read_binary_information`，在当前一字节 `00` 占位 payload 上记录 requested version=2 的 named-storage 错误，随后触发 `load_static_object_error` 和重复下载流程。该证据尚不能确定真实 payload 的格式根因，也不能证明该错误是所有更新/错误弹窗的唯一入口。

## 耦合判断

耦合等级：**高**。

当前可复现阻塞位于 native C++ named-storage 请求路径和静态加载状态机，但真实格式根因尚未确定，因为实验输入仍是占位文件。Java 层没有可以单独替换的 named-storage reader，也没有可以通过简单 URL 重写替代 native reader 的控制点。继续只改网关响应、Java Activity 或 `NetDownloader`，最多改变传输阶段，不能证明真实 payload 的 reader 行为。

## 二次开发决策

**正式启动 Android Studio 级别的本地工程，范围以“可重复构建和验证”为第一阶段目标。**

这里的“本地工程”不是把 JADX 输出直接当作可编译源码：反编译结果包含依赖库、资源生成类和少量无法还原的方法，而核心游戏逻辑仍在没有 C++ 源码的 native 库中。第一阶段工程应当明确分层：

1. Android Studio/Gradle 宿主工程，复现 `ACity`、资源、ABI、签名和模拟器安装链。
2. 保留原生 `libaCity.so` 作为可替换的二进制依赖，所有 native patch 有独立脚本和 hash 记录。
3. Java 宿主只改网络桥、路径、日志和本地错误报告；不把 Java 当作 named storage 解析器。
4. 后续再对 `libaCity.so` 做定向静态分析或重建 `read_binary_information` 所需格式，并以实机日志验收。

这个决定的依据是 native 边界已经足够清晰，但 native 耦合也足够深，继续做零散 APK 重打包会反复丢失可复现性。Android Studio 工程应在下一工作包建立；本轮先不修改 `libaCity.so`，也不把不完整的反编译 Java 直接并入生产 APK。
