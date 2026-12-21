# 4.07 原生工程

主线客户端使用原始 `armeabi-v7a/libaCity.so` 作为构建基线，在派生 APK 上启用已登记的局部补丁。查默认组合、候选、实测和打包回退直接读[补丁登记簿](patches/README.md)。C++ 重建组件独立编译，启动游戏无需编译它们。

## 输入与证据

| 用途 | 入口 |
| --- | --- |
| 原始 ELF 的大小和 SHA-256 | [基线记录](patches/0000-baseline.json) |
| 补丁、索引和参考库的默认输入 | `analysis/runtime/native-baseline/libaCity.so` |
| CMake 配置脚本的输入 | `analysis/apk-dump/Megapolis_4.07_22480/apk-contents/lib/armeabi-v7a/libaCity.so` |
| 按模块查 ELF 地址和字节 | [反汇编参考库](../../analysis/native-reference/README.md) · [命令速查](../../tools/README.md) |
| 追 Java、JNI 和调用关系 | [Java 边界](../../analysis/apk-dump/Megapolis_4.07_22480/JAVA-COUPLING-AUDIT.md) · [二进制报告](../../analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-BINARY-DUMP.md) · [交叉引用](../../analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-XREF-CALLGRAPH.md) |

两个输入路径均相对仓库根目录。原始库仅在本机保存。新增重建函数或补丁时，记录输入哈希、ELF VA、文件偏移、触发路径、改动前后行为与隔离 API 28 结果。日志放在 `rebuild/local_service/data/scratch-*/`，在对应记录中引用。JADX 和线性反汇编只作证据，函数语义需结合调用点与运行行为核对。

## C++ 静态加载组件

[ABI 边界](include/megapolis/native_contract.h) · [加载器接口](include/megapolis/static_loader.h) · [实现](src/recovered/static_loader.cpp) · [冒烟测试](tests/static_loader_smoke.cpp)

加载器解析最小 revision XML 并检查静态对象的存在性和大小。它没有实现完整 [Named-storage](../../notes/assets/NAMED-STORAGE-RECOVERY.md) 读取器。[CMakeLists.txt](CMakeLists.txt) 将原始库作为 imported target 引入。

从仓库根目录执行。配置脚本默认使用 `D:\Android\Sdk` 下的 CMake 3.22.1 和 NDK 21.4.7075529，目标为 API 28 / `armeabi-v7a`。它会写入用户级 Android 环境变量。

```powershell
.\rebuild\native_layer\tools\configure_native.ps1 -BuildSmokeTest
& 'D:\Android\Sdk\cmake\3.22.1\bin\cmake.exe' --build rebuild/native_layer/build/android-armv7a --target megapolis_native_smoke
```

[配置脚本](tools/configure_native.ps1) 只构建 `megapolis_native_reconstruction` 静态库。`-BuildSmokeTest` 打开测试目标，第二条命令才编译该目标。产物在兼容的 Android 环境运行。
