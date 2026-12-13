# Megapolis old-client handoff

更新日期：2026-12-12

## 目标

复原 Social Quantum《Megapolis》2016～2018 老版本（以 4.07 为主线），在隔离环境中打通真实静态资源、本地权威时间与存档服务，最终实现原汁原味的单机离线可玩版本（并为后续 Windows 桌面化 / 原生前端留出统一后端）。

> **历史路线归档（一句话）**：早期围绕俄区旧域名直连、APKPure 18.0.0 Play PairIP 侧信道及无资源时期的单字节/合成探针三路线（2026-10-05～06）均已淘汰归档，不再干扰当前主线；具体排除记录仅保留于 [`notes/RESOURCE-RECOVERY-RUN.md`](notes/RESOURCE-RECOVERY-RUN.md) 与 [`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md)。

## 当前已闭环状态（2026-12-12 纯离线实机验收通过）

- **资产冷备与 4.07 零改 SO 适配**（严格标记 `live-rev83782-sidechannel`，原快照只读存于 `.gitignore` 下的 `rebuild/local_service/data/cdn_rev83782_snapshot/`）：
  - `52/52` 核心静态文件冷备（`48/48` `revision.xml` 对象 MD5 100% 匹配）+ 主城周边 `392` 张海岸/河道 `earth_0_*` 瓦片与 22 组叠加层 mip 本地冷备；
  - `SQA\x01→PKZIP` UI 包转封装、`textures_2_png.plist`（剥离 `97,984` 条 `sqi` 直拉 PNG）、`city_items_2_407.bin`（`abba_adapter.py` 原位重映射 `332,731` 处 `+1` 偏移键并导出 `49,059` 条物品目录）、配套 `rev83782` `city_earth.dat`（`1.06 MB`、`312×207`，根治水面 128×128 阶梯锯齿），以及 `font_zh.zip`（含 `stxihei.ttf` + `Code.strings.zh`，零改 APK/SO 实现 100% 简体中文）。
- **权威时间引擎、SQLite 存档与 HTTP/1.1 兼容网关**（详细规格见 [`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md)，9/9 单元测试通过）：
  - `gateway.py`：`HTTP/1.1 Keep-Alive`（根治 Windows `adb reverse` >4 MB 资源 `curl 18` 截断）、`<localizations>` 全 11 国下发、`/get_user_id`、`/get_user_stat`、`/check_and_perform`、纯离线 `/iCity/*` 本地托管与可选写透缓存；
  - `domain.py` + `legacy_xml.py`：墙钟单调推进 + 惰性倒计时结算、`session_epoch` 跨冷重启幂等去重、服务端冷却防刷与 SQLite 持久化。
- **纯离线 API 28 实机验收（`Megapolis_X86_API28`，未开 `--cdn-upstream`）**：
  - 绿标 **`ONLINE`**、水电 HUD 准确（`9/lim:20`、`36/lim:90`）、`ERROR read data with id = 0`、`curl 18 = 0`；
  - 小木屋连点 4 次仅触发 1 次 `pick`（真实 5 分钟冷却 `300000ms`），冷重启 45 秒后毫秒级续算（`255000ms`）且多会话落库正常；
  - 西侧河谷与海岸线零锯齿无缝渲染，主城 HUD / 主菜单 / 选项 / 商店 / 弹窗 100% 简体中文无缺字。
- **统一运维启动脚本**：已收敛至 [`scripts/`](scripts/README.md)（`start_game.ps1`、`stop_game.ps1`、`start_gateway.ps1`、`seed_device.ps1`、`switch_language.ps1`）。

## 下一阶段工作

1. **Windows 原生 / 桌面化操作体验（下一阶段 P0）**：
   - 短期：验证 RTX 5060 `-gpu host` 硬件加速 + `-Headless` 无头后台 + `scrcpy` 桌面化键鼠滚轮一键壳（100% 复用现有 Windows 原生 Python/SQLite 后端）；
   - 中期/终极：基于已跑通的 SQLite 权威后端 + 全量 PNG / `textures_2_png.plist` / `city_items_407_catalog.json` 资产，评估自研纯 Windows 原生等距渲染前端。
2. **玩法广度与时代纯度**：
   - 实机覆盖商店购买建造（`create`）、工厂生产合同（`put` / `pick`）与更多高频命令，并按需裁剪 rev-83782 后期活动条目以提升 2018 时代纯度；
   - （可选）若需要游戏内菜单直接点选语言，可通过单条 patch 复活 `city_main_menu_dlg` 中编译期被屏蔽的国旗按钮函数 `0xdfc528`（详见 [`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md) §1.4）。

## 文档地图（单一真值源索引）

- 启动与运维脚本：[`scripts/README.md`](scripts/README.md)
- 工程组件规格书：[`notes/COMPONENT-SPEC.md`](notes/COMPONENT-SPEC.md)
- 工程实战经验与避坑手册：[`notes/ENGINEERING-LESSONS.md`](notes/ENGINEERING-LESSONS.md)
- 实机接入状态与验收证据：[`notes/APK-INTEGRATION-STATUS.md`](notes/APK-INTEGRATION-STATUS.md)
- 全网冷备审计与 `SQA\x01` 逆向：[`notes/WEB-ASSET-RECOVERY-AUDIT.md`](notes/WEB-ASSET-RECOVERY-AUDIT.md)
- Named-storage 二进制参考：[`notes/NAMED-STORAGE-RECOVERY.md`](notes/NAMED-STORAGE-RECOVERY.md)
- 单机替代层长期产品规格：[`notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md`](notes/SINGLE-PLAYER-SUBSTITUTE-SPEC.md)
