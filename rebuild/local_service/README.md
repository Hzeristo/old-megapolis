# Megapolis local service (`rebuild/local_service/`)

本地离线权威后端与 4.07 APK 兼容网关，纯 Python 标准库 + SQLite 实现，零第三方依赖，已在 API 28 模拟器纯离线实机全链路验收通过。

- 详细模块架构、SQLite Schema、XML/HTTP 协议契约：[`notes/COMPONENT-SPEC.md`](../../notes/COMPONENT-SPEC.md)
- 实战避坑记录（键位偏移、`adb reverse` 大文件截断、零改 SO 汉化）：[`notes/ENGINEERING-LESSONS.md`](../../notes/ENGINEERING-LESSONS.md)
- 一键开玩 / 关停 / 设备预置 / 切语脚本：[`scripts/README.md`](../../scripts/README.md)

## 模块清单 (`src/megapolis_local_service/`)

| 模块 | 职责 |
|---|---|
| `domain.py` | `LocalAuthority` 权威状态机、墙钟单调时钟与惰性倒计时结算、`session_epoch` 幂等批处理、SQLite 自动迁移存档 |
| `gateway.py` | `HTTP/1.1 Keep-Alive` 兼容网关（`/revision.xml` 含 `<localizations>`、`/get_user_id`、`/get_user_stat`、`/check_and_perform`、本地 `/iCity/*` 静态与写透缓存、`SQA\x01→PKZIP`） |
| `legacy_xml.py` | 4.07 XML 编解码（动态 `<field>` + 相对剩余毫秒 `process_end`、轻量 ACK 与 `needs_resync` 强制回滚报文） |
| `abba_adapter.py` | rev-83782 `city_items_2.bin`（`abba\x02`）4.07 键位原位重映射器 + `49,059` 条物品目录提取器 |
| `server.py` | 独立 JSON 管理/前端 API 服务（`/health`、`/v1/profiles`、`/v1/profiles/{id}/city`、`/v1/command`） |

## 常用命令

### 1. 运行开发期回归单元测试（当前 9/9 通过）

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

> 单元测试仅用于开发期回归定位；功能验收一律以 API 28 模拟器纯离线实机日志与截图为准。

### 2. 启动纯离线兼容网关或一键开玩

优先使用仓库根目录统一封装的脚本：

```powershell
# 仅启动纯离线网关（默认监听 127.0.0.1:8765）
powershell -ExecutionPolicy Bypass -File ..\..\scripts\start_gateway.ps1

# 一键启动纯离线网关 + Megapolis_X86_API28 模拟器 + adb reverse + 4.07 APK
powershell -ExecutionPolicy Bypass -File ..\..\scripts\start_game.ps1
```

需要重新生成 4.07 适配版 `city_items_2_407.bin` 与物品目录时：

```powershell
$env:PYTHONPATH = "src"
python -m megapolis_local_service.abba_adapter `
  data\cdn_rev83782_snapshot\unpacked\city_items_2.bin `
  data\rev83782-test-static-root\city_items_2_407.bin `
  --export-catalog data\city_items_407_catalog.json
```

### 3. 首次初始化 D 盘 Android SDK 与 `Megapolis_X86_API28` AVD

手动打开一次 Android Studio（SDK 位于 `D:\Android\Sdk`）后执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\setup_android.ps1
```

脚本会安装 API 28 `x86` Google APIs 镜像（支持 ARM32 Native Bridge 加载 4.07 `armeabi-v7a`）并创建 `Megapolis_X86_API28` AVD。随后用 `..\..\scripts\seed_device.ps1` 推送本地 `.108` 静态包与中文字体包即可离线运行。

### 4. 重打包 4.07 APK 配置端点

```powershell
python tools/repack_apk.py `
  ..\..\apks\Megapolis_4.07_22480.apk `
  data\Megapolis_4.07_local.apk `
  --endpoint 127.0.0.1:8765/city_server_local
```

### 5. 模拟器 UI 自动化与截图核验 (`tools/emu_ui.py`)

实机截图验收统一使用零依赖工具 `tools/emu_ui.py`（自动校验 HUD 避让安全区 `[350..1550]×[240..820]`、前后帧像素 diff% 防 `NO-OP`、`100px/200px` 坐标网格叠加、45° 等距视角 `pan +x/-x/+y/-y` 与 `1920×1080` 实测固定按钮预设）：

```powershell
# 截屏并自动生成带 100px/200px 坐标网格的伴生图 (*_grid.png)
python tools/emu_ui.py shot scratch\city.png --grid

# 点按内置固定按钮预设或精准坐标（默认带前后帧 diff% 与 NO-OP 告警）
python tools/emu_ui.py tap world_map --wait 1.8 --out scratch\map.png --grid
python tools/emu_ui.py double-tap 865 535 --out scratch\dlg.png

# 按等距地图坐标轴方向平移镜头（自动在 HUD 安全区内反向单指拖拽）
python tools/emu_ui.py pan +y --steps 2 --out scratch\ne.png --grid
```

> `content/catalog.json` 仅作 `test_authority.py` 单元测试夹具；真实 4.07 运行期权威物品数据来自 `abba_adapter.py` 导出的 `data/city_items_407_catalog.json`。
