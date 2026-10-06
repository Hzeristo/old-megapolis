# Megapolis old-client research

这是一个面向本地复刻的研究仓库，目标是把旧版 Megapolis 客户端接入本地权威替代层，并记录客户端/服务端边界、协议证据和可重复验证步骤。

## 仓库边界

- `notes/`：研究结论、单机替代层规格、APK 接入状态和样本索引。
- `rebuild/local_service/`：本地权威服务、旧 XML 兼容网关、测试和 APK 重打包工具。
- `analysis/apk-dump/`：只提交人工整理的审阅摘要；原始 APK、完整解包、DEX 反编译树和运行日志留在本地，不进入 Git。
- `apks/`、`rebuild/local_service/data/` 和大体积分析目录：实验输入或生成物，按 `.gitignore` 管理。

## 验证规则

真实 APK 在隔离 Android 模拟器中的输出日志，以及可用时的 Computer Use 界面观察，是功能验收依据。单元测试、接口测试、健康检查和开发期回归检查只用于定位问题，不能单独宣称客户端接入完成。

## 当前决策

4.07 客户端的 revision、静态对象下载和 version-2 named storage 解析位于 `libaCity.so`，Java 主要承担 Activity、生命周期和 HTTP 桥接。因此下一阶段按 Android Studio/Gradle 级别建立可重复的本地二次开发工程；不把 JADX 输出直接当作可编译源码，也不再用服务端伪造二进制头猜格式。

进入工作区后先阅读 [`HANDOFF.md`](HANDOFF.md)、[`notes/APK-INTEGRATION-STATUS.md`](notes/APK-INTEGRATION-STATUS.md) 和 [`notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md`](notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md)。
