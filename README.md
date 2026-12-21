# Megapolis 4.07 离线研究

用 Android 4.07.22480 客户端和本地 Python / SQLite 服务研究 2016–2018 年的城市建设玩法。服务端负责存档、时间和结算。静态内容取自 rev-83782 冷备，再按旧客户端格式适配。历史差异和未验证的玩法见[已知问题](notes/KNOWN-BUGS.md)。

## 在 Windows 上运行

本机已备好签名 APK、离线数据、API 28 模拟器和 scrcpy 时，双击 [Play_Megapolis_407.bat](Play_Megapolis_407.bat)。关窗默认停止模拟器与网关。新检出仓库缺少这些本地输入，先看[环境和启动说明](scripts/README.md)。

**默认启动会用玩家存档。** 做实验前先看 [AGENTS.md](AGENTS.md) 的隔离要求。下列命令在仓库根目录执行，无需启动游戏。

```powershell
python tools                       # 查看开发入口
python tools ref 0x01767020        # 定位已保存的反汇编文件和行号
python tools ui presets            # 查 HUD 按钮坐标与 TA 默认端口
python tools test                  # 本地服务回归测试
```

## 按任务查找

| 要做的事 | 从这里开始 |
| --- | --- |
| 接手、查待办与验收结果 | [协作契约](AGENTS.md) · [问题清单](notes/KNOWN-BUGS.md) |
| 启停、选设备、切换语言、回退 APK | [运行脚本](scripts/README.md) · [补丁登记与回退](rebuild/native_layer/patches/README.md) |
| 查 Java 反编译结果、原生地址、截图、精准定位、离线合图 | [开发工具](tools/README.md) · [按模块浏览原生参考](analysis/native-reference/README.md) |
| 改网关、存档、XML 或静态适配 | [本地服务与测试](rebuild/local_service/README.md) · [组件、数据表与协议](notes/COMPONENT-SPEC.md) |
| 查客户端与玩法专题 | [原生工程](rebuild/native_layer/README.md) · [建筑类映射](notes/gameplay/BUILDING-CLASS-AUDIT.md) · [Room 1 工业园区解锁](notes/gameplay/ROOM1-INDUSTRIAL-PROGRESSION.md) · [合同好友协助](notes/gameplay/CONTRACT-FRIEND-ASSIST.md) · [铁路最优路线](notes/gameplay/CITY-RAILWAY-ROUTES.md) · [工业产品售价与产率](notes/gameplay/INDUSTRIAL-TRADE-PRICING.md) |
| 核对样本、资源与格式 | [样本及来源](notes/assets/SOURCES.md) · [CDN 与 SQA](notes/assets/WEB-ASSET-RECOVERY-AUDIT.md) · [Named-storage](notes/assets/NAMED-STORAGE-RECOVERY.md) |

[早期端服边界审计](notes/archive/CLIENT-SERVER-AUDIT.md)和[首版产品规格](notes/archive/SINGLE-PLAYER-SUBSTITUTE-SPEC.md)保留当时的证据与设计取舍。历史实现变更查 Git。
