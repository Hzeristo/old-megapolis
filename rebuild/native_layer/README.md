# Native reconstruction workspace

这个目录是 `libaCity.so` 的 C++/NDK 级重建工作区，不是把 stripped ELF 或 JADX 输出伪装成原始源码。

当前职责分层：

- `CMakeLists.txt`：为后续 Android Studio/NDK 工程提供稳定入口，可把抽取出的 `armeabi-v7a/libaCity.so` 作为 imported native anchor；
- `include/megapolis/native_contract.h`：记录 Java/JNI/native 的边界和重建时必须保留的 ABI；
- `evidence/`：指向 binary dump、xref、运行日志和 hash 证据；
- `patches/`：记录任何 ELF/机器码修改的偏移、原始字节、新字节、原因和实机证据；
- `src/recovered/`：只放经过证据支持的重建 C++，目前保持空白，不复制反编译伪源码。

当前输入库：

- `analysis/apk-dump/Megapolis_4.07_22480/apk-contents/lib/armeabi-v7a/libaCity.so`
- SHA-256：`6513f1dd70fddf8614b0d484425a78c5b63170fbb27c1b14d0626732fa469310`

第一目标是恢复 `read_binary_information` / named-storage 的数据入口和静态加载状态机。只有当重建代码能在 API 28 模拟器中通过真实日志验证后，才把它作为可替换 `libaCity.so` 接入 APK。

示例配置（使用本地绝对路径）：

```powershell
cmake -S rebuild/native_layer -B rebuild/native_layer/build `
  -DMEGAPOLIS_NATIVE_SO="D:/path/to/libaCity.so"
```

本机当前没有配置 CMake/NDK 构建链；这个目录先固定工程边界和证据规则，后续接入 Android Studio 的 NDK toolchain。

