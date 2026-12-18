# 开发工具

在仓库根目录运行 `python tools`。[入口](./__main__.py)使用当前 Python，`ui` 和 `re` 直接转发参数和退出码，截图路径相对当前目录。运行游戏见[启动脚本](../scripts/README.md)，测试筛选见[本地服务](../rebuild/local_service/README.md)。

## 查 Java 和原生代码

| 手头的线索 | 入口 |
| --- | --- |
| Activity、生命周期、下载接口 | [Java / JNI 审阅](../analysis/apk-dump/Megapolis_4.07_22480/JAVA-COUPLING-AUDIT.md) · [JNI 导出与字符串](../analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-BINARY-DUMP.md) |
| 一个地址或一个模块 | [反汇编参考库](../analysis/native-reference/README.md) · [交叉引用报告](../analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-XREF-CALLGRAPH.md) · [已核对符号](../rebuild/local_service/tools/native_symbols_407.json) |
| APK 来源、校验与补丁 | [样本清单](../notes/SOURCES.md) · [原生输入与构建](../rebuild/native_layer/README.md) · [补丁登记簿](../rebuild/native_layer/patches/README.md) |

```powershell
python tools ref 0x01767020          # 只查保存的区间，输出 .disasm 路径和可定位的行号
python tools re stats               # 查看本机 SQLite 索引及符号统计
python tools re func 0x01767020      # 查所属函数、虚表和引用
python tools re --help
```

- `ref` 接受十六进制 ELF 虚拟地址，支持 Thumb 入口位。查不到时先核对构建、ABI 和地址类型，再查 `re`。生成与校验流程见[参考库说明](../analysis/native-reference/README.md)。
- [re_query.py](../rebuild/local_service/tools/re_query.py) 默认读 `analysis/runtime/libaCity_407_index.db`。索引缺失会从 `analysis/runtime/native-baseline/libaCity.so` 自动建库。`build` 重建索引，`annotate` 会改写符号 JSON。仅浏览已有片段时用 `ref`。
- 本机 JADX 输出在 `analysis/apk-dump/Megapolis_4.07_22480/jadx-cli/sources/com/socialquantum/`。原包资源在同级构建目录的 `apk-contents/assets/`。两者均由 Git 忽略。别把反编译结果与[离线桥的 Java 源文件](../rebuild/local_service/tools/offline_iap/src/)混用。

## 截图、划屏与点按

[emu_ui.py](../rebuild/local_service/tools/emu_ui.py) 按 **1920×1080 设备像素**取点。先确认隔离 AVD 的序列号和原始截图尺寸。scrcpy 的窗口缩放不改变设备坐标。`-s` 和 `--adb` 放在操作名前。

```powershell
python tools ui presets
$serial = 'emulator-5554'   # 换成已核对的隔离设备
$out = 'rebuild/local_service/data/scratch-ui'
python tools ui -s $serial shot "$out/city.png" --grid
python tools ui -s $serial pan -x --steps 2 --out "$out/nw.png" --grid
python tools ui -s $serial swipe 1300 540 600 540 --duration 400 --out "$out/right.png"
python tools ui -s $serial tap world_map --wait 1.8 --out "$out/map.png" --grid
```

| 操作 | 如何判断方向和结果 |
| --- | --- |
| `pan` 移镜头 | `+x` 东南、`-x` 西北、`+y` 东北、`-y` 西南。也可用 `left`、`right`、`up`、`down`。工具反向拖动手指。 |
| `swipe x1 y1 x2 y2` 划屏 | 参数是手指起点和终点。默认起点限于 `[350,1550] × [240,820]`。越界返回 3。弹窗滚动确需越界才加 `--allow-unsafe`。 |
| `tap 865 535`、`double-tap 865 535` | 从 `*_grid.png` 读坐标。`--wait` 用秒，`--duration` 用毫秒。先看前后帧差，再核对实际界面。动作加 `--fail-on-noop` 可在判定无变化时返回 2。 |

已有两张设备 PNG 时，可以脱离 ADB 叠网格和比较帧。`diff` 输出 `"status": "NO-OP"` 时返回 2。

```powershell
python tools ui grid "$out/city.png" "$out/marked.png" --mark 865,535:target
python tools ui diff "$out/city.png" "$out/nw.png"
```

## 离线合图与资产

[preview_layout.py](../rebuild/local_service/tools/preview_layout.py) 提供 Python 函数。`load_textures_plist` 读取锚点，`render_scene` 按传入顺序绘制 `(贴图名, x, y)`，可另传 `roads` 和 `footprints`。下面用本地适配表和 PNG 缓存检查老机场单张贴图，验证拼接时需加入周边道路和建筑。

```powershell
@"
from pathlib import Path
from rebuild.local_service.tools.preview_layout import load_textures_plist, render_scene
data = Path("rebuild/local_service/data")
plist = load_textures_plist(data / "rev83782-test-static-root/iCity/textures_2_png.plist")
print(render_scene(plist, data / "cdn_rev83782_asset_cache/iCity",
    [("airport_terminal_stage1_new_v1@2x", 41, 74)], data / "scratch-ui/airport.png"))
"@ | python -
```

- 核查缓存用 [precache_assets.py](../rebuild/local_service/tools/precache_assets.py)。在 `rebuild/local_service/` 下运行 `python tools/precache_assets.py --scopes all-plist --dry-run` 只统计缺口。去掉 `--dry-run` 会尝试从 CDN 下载。
- [适配器与目录导出](../rebuild/local_service/README.md) · [打包工具](../rebuild/local_service/tools/repack_apk.py) · [静态资源来源和格式](../notes/WEB-ASSET-RECOVERY-AUDIT.md)。
- 早期报告工具保留用于复核原始证据，包括 [JNI 转储](../rebuild/local_service/tools/dump_native_binary.py)、[引用分析](../rebuild/local_service/tools/analyze_native_xrefs.py)、[合成探针](../rebuild/local_service/tools/build_named_storage_probe.py)和[本地归档扫描](../rebuild/local_service/tools/find_static_payloads.py)。
