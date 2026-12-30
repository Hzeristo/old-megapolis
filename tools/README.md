# 开发工具

在仓库根目录运行 `python tools`。[入口](./__main__.py)使用当前 Python，`ui` 和 `re` 直接转发参数和退出码，截图路径相对当前目录。运行游戏见[启动脚本](../scripts/README.md)，测试筛选见[本地服务](../rebuild/local_service/README.md)。

## 查 Java 和原生代码

| 手头的线索 | 入口 |
| --- | --- |
| Activity、生命周期、下载接口 | [Java / JNI 审阅](../analysis/apk-dump/Megapolis_4.07_22480/JAVA-COUPLING-AUDIT.md) · [JNI 导出与字符串](../analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-BINARY-DUMP.md) |
| 一个地址或一个模块 | [反汇编参考库](../analysis/native-reference/README.md) · [交叉引用报告](../analysis/apk-dump/Megapolis_4.07_22480/native-binary-dump/NATIVE-XREF-CALLGRAPH.md) · [已核对符号](../rebuild/local_service/tools/native_symbols_407.json) |
| APK 来源、校验与补丁 | [样本清单](../notes/assets/SOURCES.md) · [原生输入与构建](../rebuild/native_layer/README.md) · [补丁登记簿](../rebuild/native_layer/patches/README.md) |

```powershell
python tools ref 0x01767020          # 只查保存的区间，输出 .disasm 路径和可定位的行号
python tools re stats               # 查看本机 SQLite 索引及符号统计
python tools re func 0x01767020      # 查所属函数、虚表和引用
python tools re --help
```

- `ref` 接受十六进制 ELF 虚拟地址，支持 Thumb 入口位。查不到时先核对构建、ABI 和地址类型，再查 `re`。生成与校验流程见[参考库说明](../analysis/native-reference/README.md)。
- [re_query.py](../rebuild/local_service/tools/re_query.py) 默认读 `analysis/runtime/libaCity_407_index.db`。索引缺失会从 `analysis/runtime/native-baseline/libaCity.so` 自动建库。`build` 重建索引，`annotate` 会改写符号 JSON。仅浏览已有片段时用 `ref`。
- 本机 JADX 输出在 `analysis/apk-dump/Megapolis_4.07_22480/jadx-cli/sources/com/socialquantum/`。原包资源在同级构建目录的 `apk-contents/assets/`。两者均由 Git 忽略。别把反编译结果与[离线桥的 Java 源文件](../rebuild/local_service/tools/offline_iap/src/)混用。

## 镜头定位、点按与截图

[emu_ui.py](../rebuild/local_service/tools/emu_ui.py) 面向无头与有窗 API 28 模拟器：镜头定位、缩放、查对象和点击场内建筑直接走 4.07 客户端内置的 `sqc_mt_agent` TA HTTP 服务（默认端口 `16863`，无需改 APK 或打原生补丁），**已移除低效的拖屏 `pan` / `swipe` 命令**；HUD/弹窗像素点按和截图仍走 ADB（按 **1920×1080 设备像素**，scrcpy 缩放不改变设备坐标）。先确认隔离 AVD 序列号，`-s`、`--adb`、`--ta-port` 放在操作名前。

```powershell
python tools ui presets
$serial = 'emulator-5554'   # 换成已核对的隔离设备
$out = 'rebuild/local_service/data/scratch-ui'
python tools ui -s $serial ta-enable --relaunch
python tools ui -s $serial goto 41 74 --zoom 0.5 --out "$out/airport.png" --grid
python tools ui -s $serial focus 8645305 --out "$out/focus.png"
python tools ui -s $serial tap-id 8645305 --out "$out/bubble.png"
python tools ui -s $serial obj --at 41 74
python tools ui -s $serial tap world_map --wait 1.8 --out "$out/map.png" --grid
python tools ui -s $serial ta-disable
```

| 操作 | 说明与注意事项 |
| --- | --- |
| `ta-enable [--relaunch]` / `ta-disable` | 读写设备端 `/sdcard/Android/data/com.socialquantum.acity/settings.ini`（`[test]` 下 `server_enable=1`、`server_port=16863`，`sstl_ini` 不裁剪空格故等号两侧不能有空格）并维护 `adb forward`。加 `--relaunch` 会重启应用并等待 `game_ready=true`。验收结束后用 `ta-disable` 清理临时配置。 |
| `ping` | 检查 TA 服务是否就绪，输出 `game_ready`、`screen_size`、`fps`、`gameErrors`。TA 不可达返回 4，命令报错返回 5。 |
| `goto x y [--zoom v]` | 调 `field.ScrollToFieldPos(x, y)` 将地块 `(x, y)` 直接居中到视口中央（指定 `--zoom` 时先缩放再居中，典型范围 `0.1..0.9`）。参数由工具自动 Base64 编码。 |
| `focus id [--zoom v]` / `zoom v` | 按运行时对象 ID 聚焦（`ScrollToObjectById`）或精确设置缩放（`game.setZoom`）。 |
| `tap-id id [--focus]` | 调 `field.tap_by_id` 直接点选场内对象，无需估算屏幕像素；加 `--focus` 可先居中再点。 |
| `obj --at x y \| --id id \| --tile-screen x y` | 查询某地块对象、对象详情/逻辑坐标，或地块对应的当前逻辑视口坐标与滚动位置。 |
| `dumptree [--out file]` | 通过 `GET /dumptree` 导出实时 UI 控件树 JSON（自动去掉 `onJsonp(...)` 包装）。 |
| `shot out` / `tap target` / `double-tap x y` | 无损二进制 PNG 截图及 HUD/弹窗点按。`--wait` 用秒；动作加 `--fail-on-noop` 在帧差判定无变化时返回 2。 |

已有两张设备 PNG 时，可以脱离 ADB 叠网格和比较帧。`diff` 输出 `"status": "NO-OP"` 时返回 2。

```powershell
python tools ui grid "$out/airport.png" "$out/marked.png" --mark 960,540:target
python tools ui diff "$out/airport.png" "$out/bubble.png"
```

### Windows 隔离预览

[Windows 宿主](../rebuild/windows_host/README.md)启动预览时已经在访客内启用 TA。测试只用标明「隔离预览」或「隔离读写测试」的会话。把启动窗口打印的会话目录末段填入 `$run`。加上 `--winhost` 后，工具只访问该进程的本机端口和会话目录，不启动 ADB，不复用模拟器转发。不要混用设备参数。

```powershell
$run = 'desktop-xxxxxxxx'
$out = "rebuild/local_service/data/scratch-winhost/$run"
python tools ui --winhost $run ping
# 等待 game_ready 为 true 后再操作场景
python tools ui --winhost $run goto 20 59 --zoom 0.17 --no-diff
python tools ui --winhost $run shot "$out/city.png"
python tools ui --winhost $run ta-disable
```

在此模式下，`ta-disable` 会关闭整个预览会话。场内选物用 `tap-id`，HUD 点按以访客帧缓冲的像素为准。1920×1080 预设不能直接套用到其他分辨率，弹窗先用 `dumptree` 查控件位置。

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
- [适配器与目录导出](../rebuild/local_service/README.md) · [打包工具](../rebuild/local_service/tools/repack_apk.py) · [静态资源来源和格式](../notes/assets/WEB-ASSET-RECOVERY-AUDIT.md)。
- 早期报告工具保留用于复核原始证据，包括 [JNI 转储](../rebuild/local_service/tools/dump_native_binary.py)、[引用分析](../rebuild/local_service/tools/analyze_native_xrefs.py)、[合成探针](../rebuild/local_service/tools/build_named_storage_probe.py)和[本地归档扫描](../rebuild/local_service/tools/find_static_payloads.py)。
