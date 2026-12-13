# Native reconstruction workspace

这个目录是 `libaCity.so` 的 C++/NDK 级重建工作区，不是把 stripped ELF 或 JADX 输出伪装成原始源码。

当前职责分层：

- `CMakeLists.txt`：为后续 Android Studio/NDK 工程提供稳定入口，可把抽取出的 `armeabi-v7a/libaCity.so` 作为 imported native anchor；
- `include/megapolis/native_contract.h`：记录 Java/JNI/native 的边界和重建时必须保留的 ABI；
- `evidence/`：指向 binary dump、xref、运行日志和 hash 证据；
- `patches/`：记录任何 ELF/机器码修改的偏移、原始字节、新字节、原因和实机证据；
- `src/recovered/`：只放经过证据支持的重建 C++，目前保持空白，不复制反编译伪源码。
- `tests/static_loader_smoke.cpp`：验证当前重建组件的最小行为。

> **当前主线定位（2026-12-12）**：4.07 现已通过真实 `rev83782` 静态资源 + `abba_adapter.py` 在**零 `libaCity.so` 逻辑修改**下完成纯离线进城、真实时间逻辑、SQLite 存档、高清海岸地形与简体中文闭环；因此本目录不再是进城前置阻塞，而是作为未来可选轻量补丁（如复活俄区 APK 编译期隐藏的国旗语言菜单按钮 `0xdfc528`）与长期原生 C++ 重建的 NDK/CMake 储备底座。

当前输入库：

- `analysis/apk-dump/Megapolis_4.07_22480/apk-contents/lib/armeabi-v7a/libaCity.so`
- SHA-256：`6513f1dd70fddf8614b0d484425a78c5b63170fbb27c1b14d0626732fa469310`

第一目标是恢复 `read_binary_information` / named-storage 的数据入口和静态加载状态机。只有当重建代码能在 API 28 模拟器中通过真实日志验证后，才把它作为可替换 `libaCity.so` 接入 APK。

示例配置（使用本地绝对路径）：

```powershell
cmake -S rebuild/native_layer -B rebuild/native_layer/build `
  -DMEGAPOLIS_NATIVE_SO="D:/path/to/libaCity.so"
```

本机工具链固定在 `D:\Android\Sdk\cmake\3.22.1` 和 `D:\Android\Sdk\ndk\21.4.7075529`；仓库不把机器绝对路径写死进源码，配置时通过 CMake 参数传入。

当前已经具备一块可编译的重建代码：`megapolis_native_reconstruction` 静态库提供 revision XML 的最小解析和静态对象存在/大小检查。它是本地替代层的真实 C++ 基础，不宣称兼容原始 named-storage；原始 version-2 格式仍需 binary 证据支持后再实现。

配置和编译入口是 `tools/configure_native.ps1`。默认目标使用 API 28 / `armeabi-v7a`；加 `-BuildSmokeTest` 会额外编译 `megapolis_native_smoke`。Android smoke executable 只能部署到对应模拟器运行，不能直接在 Windows 主机执行。

