# 本地权威服务

Python 3.12+ 标准库与 SQLite，依赖声明见 [pyproject.toml](pyproject.toml)。Android 4.07 接入 [gateway.py](src/megapolis_local_service/gateway.py)，[server.py](src/megapolis_local_service/server.py) 单独提供 JSON API。两者都通过 [LocalAuthority](src/megapolis_local_service/domain.py) 处理状态。字段和路由查[组件规格](../../notes/COMPONENT-SPEC.md)。

## 回归测试

从仓库根目录运行。入口会在子进程中设置 `PYTHONPATH` 并切到服务目录。

```powershell
python tools test
python tools test -p test_legacy_sync.py -v
```

| 测试文件 | 适用范围 |
| --- | --- |
| [test_authority.py](tests/test_authority.py) | 档案、时钟、命令幂等与持久化 |
| [test_legacy_sync.py](tests/test_legacy_sync.py) | 4.07 XML 协议、HTTP 网关、玩法状态机与旧档迁移 |
| [test_static_config.py](tests/test_static_config.py) | 网关发布版本、显式覆盖和错误配置 |
| [test_static_adaptation.py](tests/test_static_adaptation.py) | 静态适配合成回归、Room 1 故障注入与只读快照跨层不变量门禁 |
| [test_mining_railway.py](tests/test_mining_railway.py) | 矿业铁路产率、改线结转与跨区货运 |
| [test_industrial_port.py](tests/test_industrial_port.py) | 工业园区贸易港口散货船生成、订单装船、许可证入库与超时结算 |
| [test_new_airport_transport.py](tests/test_new_airport_transport.py) | 新机场客机选站发乘客、货机装载 6 种加工品、XML 持久化与结算/取消 |
| [test_object_refs.py](tests/test_object_refs.py) | 临时对象引用、跨批重放、歧义处理 |
| [test_emu_ui.py](tests/test_emu_ui.py) | 离线检查 TA 定位协议、`settings.ini`、预设坐标、网格和帧差 |
| [test_repack_apk.py](tests/test_repack_apk.py) | 离线校验 `repack_apk.py` 的二进制 `AndroidManifest.xml` `configChanges` 修补 |

在本目录也可直接运行 `$env:PYTHONPATH = 'src'` 后执行 `python -m unittest discover -s tests -v`。部分集成用例依赖本地只读快照，检查测试输出中的 `skipped`。测试与实机验收门禁见[协作契约](../../AGENTS.md)。

## 4.07 运行数据

网关 CLI 的 `--local-assets` 使用下表的适配资源、目录和离线缓存，独立启动时省略该参数可保留原有 APK 资源默认路径。两种方式均读取[静态发布版本](../../notes/COMPONENT-SPEC.md#21-静态适配与目录导出)。隔离实验可用 `--revision <正整数>` 仅覆盖本次进程的版本。

下表的路径相对 `rebuild/local_service/`。`data/` 下的输入和运行状态均由 Git 忽略。

| 路径 | 用途 |
| --- | --- |
| `data/cdn_rev83782_snapshot/unpacked/` | 只读原始输入，来源及缓存规模见[资源审计](../../notes/assets/WEB-ASSET-RECOVERY-AUDIT.md) |
| `data/rev83782-test-static-root/` | 网关和设备使用的适配物品表、层级、选项、任务、地表、贴图索引、UI 包及字体 |
| `data/cdn_rev83782_asset_cache/iCity/` | 离线静态缓存，未命中且离线时返回 404 |
| `data/city_items_407_catalog.json` | `--legacy-catalog` 指向的 4.07 运行目录，含 `objects` 和 `configs` |
| [content/catalog.json](content/catalog.json) · [content/npc_roster.json](content/npc_roster.json) | 基础 JSON 目录和单机 NPC 名册 |

## 适配器

在 `rebuild/local_service/` 下检查 [abba_adapter.py](src/megapolis_local_service/abba_adapter.py) 的参数。下例在独立目录导出物品表和目录，保留运行中的文件。

```powershell
$env:PYTHONPATH = 'src'
python -m megapolis_local_service.abba_adapter --help
$src = 'data/cdn_rev83782_snapshot/unpacked'
$out = "data/scratch-$([guid]::NewGuid())"
New-Item -ItemType Directory -Path $out | Out-Null
Copy-Item data/rev83782-test-static-root/city_hierarchy_407.yml, data/rev83782-test-static-root/city_requests.yml -Destination $out
python -m megapolis_local_service.abba_adapter "$src/city_items_2.bin" "$out/city_items_2_407.bin" --export-catalog "$out/catalog.json"
```

生成物品表时核对 `Configured contract assistance`。适配器在找到适配层级和请求定义时会编译每席 15% 的金币加成，指定 `--export-catalog` 时同时写入网关目录。缺少定义会跳过[合同协助编译](src/megapolis_local_service/contract_assistance.py)并输出警告。此例只检查物品表和目录，完整静态适配另见[组件规格](../../notes/COMPONENT-SPEC.md)。

在仓库根目录运行下列命令，将信号塔气泡的简中修订和高对比布局应用到已准备好的 4.07 静态目录。启动器同步简中字体包，网关通过 rev 133 发布布局。

```powershell
python rebuild/local_service/tools/adapt_signal_tower_ui.py rebuild/local_service/data/rev83782-test-static-root apks/Megapolis_4.07_22480.apk
```

[启动与隔离网关](../../scripts/README.md) · [镜头定位、截图与合图](../../tools/README.md) · [派生 APK 与回退](../native_layer/patches/README.md)
