# Megapolis 4.07 离线研究

用 Android 4.07.22480 客户端和本地 Python / SQLite 服务研究 2016–2018 年的城市建设玩法。服务端负责存档、时间和结算。静态内容取自 rev-83782 冷备，再按旧客户端格式适配。历史差异和未验证的玩法见[已知问题](notes/KNOWN-BUGS.md)。

## 在 Windows 上运行

本机已备好签名 APK、离线数据、API 28 模拟器和 scrcpy 时，双击 [Play_Megapolis_407.bat](Play_Megapolis_407.bat)。关窗默认停止模拟器与网关。新检出仓库缺少这些本地输入，先看[环境和启动说明](scripts/README.md)。

**默认启动会用玩家存档。** 文档导航、规格入口与实验隔离红线见 [AGENTS.md](AGENTS.md)。下列命令在仓库根目录执行，无需启动游戏。

```powershell
python tools                       # 查看开发入口
python tools ref 0x01767020        # 定位已保存的反汇编文件和行号
python tools ui presets            # 查 HUD 按钮坐标与 TA 默认端口
python tools test                  # 本地服务回归测试
```
