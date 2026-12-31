# Megapolis 4.07 的 Windows x64 宿主

直接双击仓库根目录的入口。先看标题栏上的模式，等主城出现并自动定位。初次访问新区时，建筑和地表会分批补齐。所有命令在仓库根目录用 PowerShell 7 执行。

| 入口 | 存档行为 |
| --- | --- |
| [Play_Megapolis_407_Win64.cmd](../../Play_Megapolis_407_Win64.cmd) | **正式存档**。开局前自动备份。正常游戏命令经本地网关直接提交到与模拟器共用的玩家库。 |
| [Preview_Megapolis_407_Win64.cmd](../../Preview_Megapolis_407_Win64.cmd) | **隔离预览**。每次从快照复制一份实验库，改动不会写回或续玩。 |

**正式版与[原模拟器入口](../../scripts/README.md)轮流使用。** 结束游戏时关游戏窗口，等启动终端自行退出。关窗后宿主会继续处理最后的操作，再调用 `nativeOnPause`、`nativeOnStop`、`nativeDestroy`，检查客户端命令队列并等待网关完成在途事务。强制结束进程可能丢失尚未提交的操作。如果提示队列未清空或网关出错，请保留会话目录，先确认存档状态。脚本不会自动重放命令或回滚数据库。

## 画面与操作

```powershell
.\Play_Megapolis_407_Win64.cmd -FourK -View overview
.\Preview_Megapolis_407_Win64.cmd -FourK -Fullscreen -View overview
.\Preview_Megapolis_407_Win64.cmd -Fps 0 -Metrics
```

默认帧缓冲为 2560×1440，`-FourK` 使用 3840×2160，并相应缩小 HUD。窗口会等比适配当前屏幕，F10 保存完整帧缓冲。全屏不会更改 Windows 的显示模式。全景同时加载的建筑多，帧率和响应速度会随视野变化。

点击左上角的钱币或城市币余额打开对应的[单机银行](../../notes/COMPONENT-SPEC.md#offline-bank)分页，也可以点下方的「添加钱币和城市币」。各档显示 `$0.00`，点击购买后直接在当前存档入账，不涉及真实扣款。

两个桌面入口默认按窗口启动时所在屏幕的刷新率限帧，上限 240，读取不到则用 60。可用 `-Fps 60` 等整数固定目标，`-Fps 0` 取消限帧，帧间仍调度资源线程。直接运行 Python 时默认 60，`--fps auto` 与桌面入口一致。日志中的 FPS 统计主循环吞吐量，屏幕实际刷新和输入延迟需要另测。

| 操作 | 效果 |
| --- | --- |
| 左键点按、按住拖动 | 单指触摸 |
| 滚轮 | 以鼠标所指的世界坐标为锚点平滑缩放。每格放大至 4/3 或缩小至 3/4，支持高精度滚轮。到地图边缘时按原版边界裁剪。 |
| F1 / F2 / F3 | 河岸 `river`、西岸 `west`、北岸 CBD `cbd` |
| F4 / F5 | 装饰艺术街区 `deco`、全景 `overview` |
| F10 | 保存 `shot-*.png` 到启动终端打印的会话目录 |
| F11 | 切换全屏 |
| 点选文字输入框 | Windows 输入栏出现在窗口底部，可直接打字、用中文输入法、Ctrl+A 全选、Ctrl+V 粘贴。Enter 确认并收起。 |
| Esc | 编辑时收起输入栏并保留已输入的文字，其余时候调用游戏的返回键。 |
| 关闭游戏窗口 | 结束本次宿主和私有网关 |

鼠标滚轮和远程触摸板传来的滚轮消息按帧合并。连续消息间隔不超过 180 毫秒时沿用首包指针位置，反向滚动和触及缩放极限也保留该锚点。间隔按窗口收到消息的时间计算。下一次手势重新取点。滚轮不会产生点按或抬指。拖动地图或打开模态弹窗时暂停响应，切换视点、开始拖动或窗口失焦会取消剩余缩放。

在商店点放大镜就能搜索。选词期间，[原生编辑框](src/editor.h)保留组合中的文字，确定候选词后才把内容交给游戏。光标位置和长度限制由[原版编辑回调](src/input.inc)计算。游戏截图只包含客户区的游戏画面，不含 Windows 输入栏和候选窗口。

每个有效步进通过[镜头适配器](src/guest.S)进入 ARM 一次。4.07 的滚动位置和地表投影各有一份坐标。适配器依次设置倍率、裁剪滚动位置、用原版像素对齐函数同步地表，再发布视图更新。入口和投影字段按[镜头绑定](src/wheel.h)验证。

`-View` 可选表中的五个英文名称。视点按当前主城布局选取，使用原客户端 TA 服务定位。启动时只在内存偏好中把评分提示标记为今日已显示。命令行查询、截图和结束测试见 [Windows TA 用法](../../tools/README.md#windows-隔离预览)。


## 正式存档的保护措施

- [正式入口](play.py)只接受已有的 `rebuild/local_service/data/megapolis-live-verify.db`。首次按原模拟器网关日志中最近的本地读城记录识别角色，保存角色 ID 的摘要。记录不足且有多个候选、绑定冲突、库被占用或结构不兼容时停止，不猜测、建号或自动迁移。
- 关窗后宿主继续渲染至少 1.5 秒。如果客户端仍在处理命令，会继续观察本地代理的待提交和在途队列，直到连续三次检查为空，最长等待约 8 秒。然后执行暂停、停止和销毁流程，核对最终的客户端 XML。等待超时和异常队列会在日志中留下记录，程序不会自行补发。
- [本地网关](../local_service/src/megapolis_local_service/gateway.py)按解析后的数据库路径申请 Windows 互斥锁。独占期间先以只读方式检查 DB 和 WAL 的哈希，在隔离副本上重建 WAL 索引并做 SQLite 一致性备份和完整性检查。正式备份在 `rebuild/local_service/data/winhost-backups/isolated-*/snapshot.db`，旁边的 `manifest.json` 记录来源和校验值。备份包含个人数据，不自动清理。
- 网关只允许该角色的客户端协议，停用通用命令 API。每次启动单独分配本机回环端口。访客发出的本地服务请求只转给本次网关，不复用 8765 的监听者。外部 DNS 和连接被拒绝。TA 也只监听本机。不会把预览库或上一轮的请求文件导入玩家库。
- 预览默认用 `-Snapshot auto` 按 DB 与 WAL 的哈希复用匹配快照，再选主城对象最多的角色。可传 `-Snapshot isolated-xxxxxxxx` 指定 `rebuild/local_service/data/scratch-winhost/snapshots/` 下的快照。下文用 `scratch-winhost/` 简称这个实验根目录。

## 默认执行与渲染配置

正式和预览入口使用相同的加速配置。直接运行 Python 宿主时可以单独开启各项，便于隔离对照。

- `--quests native` 让 [x64 查询](src/quests.h)处理任务系统的类型去重、已有计数器查找和区域编号查询。每批任务重新建立分类索引，逐次核对当前类型列表。遇到新键或无法识别的布局，交由原 ARM 路径处理。
- 两个桌面入口默认启用[增量刷新](src/refresh.h)。`--city-totals native` 按对象更新水电等合计值。工厂、工地和特殊目录项需要额外写入时，原 ARM 访问器按原顺序处理，宿主先扣除这些对象的贡献。`--quest-counts native` 复用客体已有的主分类表，检查键、链接、计数、对象、标签、坐标和区域，按变化更新总数、状态和区域计数。建表、扩容、辅助索引、后续目标检查和通知仍由客体执行。客体表失效时先走完整路径重新核对。没有删除本地执行或回包合并触发的任何刷新。
- `--city-scans native` 让 [x64 场景查询](src/city.h)处理普通建筑和移动对象的边界检查、无额外回调的字段更新，以及时间查询中可以确定跳过的对象。原 ARM 代码处理实际插入、时间命中、容器扩容和特殊虚函数。[轨迹弧长](src/spline.h)按原来的顺序累计，复用 4 点和 64 点采样的插值权重。控制点、切线和其他采样密度保留在原客户端。
- `--strings native` 在[已核验的短字符串路径](src/short_strings.h)中处理按区间构造、引用释放和追加。保留 GNU 字符串的长度、容量与引用计数。大块分配、共享追加和自追加回到客户端。
- `--fast-memory --inline-atomics` 在 Win64 上预留稀疏的 4 GiB 访客地址空间，按需提交页面。完整映射的访客代码页对数据访问只读。部分页面、缺页和非法写入仍经过 Dynarmic 回退和宿主检查。无法预留时使用页表。内联独占访问沿用全局监视器，调度切换清除独占状态。
- `--single-level` 对已核验的普通 2D 图像分配一层纹理，保留后续子图更新。压缩纹理、其他上传路径和不支持相应接口的渲染器沿用原分配方式。保留 RGBA4444 等源格式，实际显存格式由 ANGLE 和驱动决定。
- `--sprites native --upstream` 把普通 [2D 精灵](src/sprites.h)按三角形顺序合批。[四边形入口](src/quads.h)直接使用原引擎生成的 UV 和矩形坐标，在 x64 上变换位置并组装带颜色的顶点，在游戏覆盖顶点缓冲区前收走上一组。布局、矩阵或着色器不匹配时由 ARM 继续生成 GLES 调用。水面、文字和模型保留原路径。旧版按顶点字节数触发的刷新集中到帧末，读回前先提交。

ANGLE 将客户端 GLES 调用交给 D3D11。[显存管理](src/texture.h)按实际渲染适配器查询 Windows 本地显存预算，按压力调整 4.07 的纹理驻留上限，范围为 512 至 1792 MiB。驱动的格式转换、帧缓冲等也占用显存，进程实际用量会高于引擎的纹理计数。未匹配到适配器或预算不足时保留原限制。脚本不改系统显卡或电源设置。

- 本机回环的纹理请求并发上限设为 48。宿主只在本进程的指令翻译阶段调整经过核验的 0013 队列参数。原始 APK、已签名包和磁盘上的共享库保持原样。
- [PNG 解码](src/decode.c)、[透明度与纹理转换](src/pixels.h)和 [LZ4 块处理](src/pack.h)走 x64 快速路径。对不适用的输入回到原 ARM 实现。保留客户端自己的布局、优先级、纹理格式和绘制顺序。
- `--deflate native` 加速 [SQ 的整块资源解压](src/resources.h)。一个调用点在解压前读走 4 字节的解压长度，传入的大小仍包括该字段。宿主在该处校验长度头，只向 zlib 提交剩余载荷。其他入口按原始流处理。宿主先在临时缓冲区验证输入耗尽、输出长度和结束状态，全部符合才写入客体。其余数据、流式解压和 ZIP 读取仍由 ARM 处理。
- [资源缓存](src/assets.h)在 `scratch-winhost/texture-store/` 中按客户端和静态输入区分，容量上限为每组 1.5 GiB。预览与正式版可以共享 SQim、模型、资源描述和 `revisions2.xml`。存档、账号偏好和离线命令不在其中。[缓存清单](src/asset_catalog.h)按同一资源最近一次访问的时间排序，原图、缩略图和配套描述文件整组保留或淘汰，只为实际保留的完整资源写入版本记录。启动时先剔除旧缓存的残缺记录，让客户端按需向本地网关重新取资源。正常退出后发布新包，无需手动清空。整包校验失败或无法识别版本清单时改用冷加载。

## 构建

- 需要 Windows x64、PowerShell 7、Python 3.12+、D3D11、Android SDK 的 `emulator/lib64/gles_angle`、NDK `21.4.7075529`。无需启动 Android 模拟器或 scrcpy。Python 仅使用标准库和仓库模块。
- 本地输入为 `rebuild/local_service/data/` 下的 `Megapolis_4.07_fast_texture_load_signed.apk`、`rev83782-test-static-root/`、`city_items_407_catalog.json`、`cdn_rev83782_asset_cache/` 和存档。APK 必须与 [0013 登记](../native_layer/patches/0013-fast-texture-load.json)一致。宿主不会下载游戏内容。
- 需要 Git、Visual Studio x64 C++ 工具链、CMake、Ninja、含 Boost.JSON 的 Boost 头文件、libpng 与 zlib 的静态库。本机使用 `D:\Android\Sdk` 和 `D:\anaconda3\Library` 中的头文件、库及 `bin\liblz4.dll`。找不到 LZ4 时继续使用 ARM 编解码。缺少产物或原生源更新时启动器自动构建，`-Rebuild` 可强制调用构建脚本。

```powershell
pwsh -NoProfile -File .\rebuild\windows_host\build.ps1
python -B rebuild/windows_host --help
```

[构建脚本](build.ps1)接受 `-Sdk`、`-Boost`、`-VS` 参数。首次拉取[固定版本的 Dynarmic](https://github.com/yuzu-mirror/dynarmic/tree/9d4582339990d4eae53f1dc7160686920fc2075c)，已有同版本源码可传 `-Dynarmic`。构建记录在 `scratch-winhost/configure.log` 与 `build.log`，产物在 `out/`。正在运行的会话使用按哈希区分的宿主与 ARM 辅助代码副本。

## 隔离验收

### 对照城市统计和任务计数

| 桌面参数 | 本轮增量刷新 |
|---|---|
| `-Incremental both` | 默认，两项都开 |
| `-Incremental off` | 只关掉这两项，保留已有 x64 优化 |
| `-Incremental city` / `-Incremental quests` | 单独启用城市统计 / 任务计数 |
| `-Incremental compare` | 仅隔离预览或排练。保留 ARM 原始任务查询和字符串路径，逐对象比较五项累计值，检查附表写入，逐键比较全部 78 个计数字段 |

直接用 Python 时，`--city-totals` 和 `--quest-counts` 可以分别选 `guest`（默认）、`native`、`compare`。`guest` 运行客体原循环。对拍会执行原循环并额外收集结果，不能用于性能比较。`check_run.py` 要求对拍覆盖全部刷新，遇到未核对的回退会明确报错。全局 `-Reference` 还会关掉其他优化。

```powershell
.\Preview_Megapolis_407_Win64.cmd -Incremental compare -Metrics
.\Preview_Megapolis_407_Win64.cmd -Incremental off -Metrics
.\Preview_Megapolis_407_Win64.cmd -Incremental both -Metrics
```

启用 `-Metrics` 后，`events.log` 中的 `command_frame` 标出客户端日志写入的帧号及 `clean`、`pick`、`reply`。回包可能对应其他命令，应结合私有网关的 `requests.jsonl` 和命令号判断。增量模式下 `refresh.csv` 可按帧号关联 `frames.csv`。其中 `seed` 是原循环建表核对，`native` 是应用增量，`compare` 是对拍，`guest` 是回退。每行记录访问数、贡献变化数、保留给 ARM 的对象数、这段循环的微秒数和宿主写入数（城市标量或分类桶）。场景启动时同一帧可以有多轮刷新。不要把两段循环之和当作整帧耗时。

### 场景空间索引

[空间索引](src/spatial.h)在主线程上处理 4.07 绘制前的分格。它沿用原版的刷新标志、格子顺序和公共对象，逐组核对主对象、附属部件的实时边界和目标数组容量。格子布局不变、边界逐项一致时可复用上次的归组结果。每轮仍从客体读取对象地址，按原顺序填入，已有指针相同的槽位只需推进写入位置。需要更新边界、遇到未知虚函数、部件过滤或任一目标需要扩容时，整组交给 ARM。

| 桌面选项 | Python 的 `--spatial-index` | 用途 |
| --- | --- | --- |
| `-SpatialIndex native` | `native` | 两个桌面入口默认启用。仅主线程写入，独立于 `-Parallel` |
| `-SpatialIndex off` | `guest` | Python 默认。仅恢复这段 ARM 循环，适合单独量收益 |
| `-SpatialIndex compare` | `compare` | 仅隔离预览和读写排练。ARM 执行原循环，宿主逐项核对边界、部件列表、引用计数及每格最终指针顺序 |

```powershell
.\Preview_Megapolis_407_Win64.cmd -SpatialIndex compare -Metrics
.\Preview_Megapolis_407_Win64.cmd -SpatialIndex off -Metrics
.\Preview_Megapolis_407_Win64.cmd -SpatialIndex native -Metrics
```

`-Metrics` 下用 `spatial.csv` 的 `frame` 关联命令帧。`elapsed_us` 从首个主对象到主链表遍历完毕，包含保留的 ARM 操作。`objects` 和 `direct` 是主对象总数与可直接处理数。`parts` 为随主对象处理的部件数，`reused` 为复用归组的矩形数。`hits` 为可直接处理的入格次数，`writes` 只统计实际改写的对象指针。`growth` 记录因容量回退的组数。对拍时 `boxes` 统计 ARM 实际产生的边界，`checked` 包括每格原有的公共对象。对拍开销不用于性能比较。

### SVC 计时和 JIT 热点

`-Metrics`（`--metrics`）从构造函数开始精确计数，每 251 次调度出口取一次计时样本。`-FullTiming`（`--full-timing`）开启逐次计时，同时启用指标。该模式会增加开销，比较帧时间要在相同的采样设置下进行。

| 文件 | 口径 |
|---|---|
| `svc.csv` | 按执行阶段、角色和 SVC 编号归类。0 表示时间片结束，3 是返回陷阱，包含嵌套回调返回。主线程、协作线程和第二核心交回的请求分别记为 `main`、`guest`、`handoff`。 |
| `costs.csv` | 同一批出口按导入名、JNI 和其余出口（兼容旧列名 `yield`）汇总。两张表按阶段和帧区间核对 `calls`、`samples`、`jit_ns`、`shim_ns`，不能相加。后两列只累计计时样本，分别覆盖出口前的执行和宿主处理。`elapsed_ms` 是该阶段在区间内执行 `drive()` 的累计墙钟毫秒，同组各行重复，排除帧间限速等待、呈现和写表。 |
| `worker.csv` | 第二核心每次任务的实际 ticks、JIT 时间和解码时间。对应 `handoff` 的主执行器 JIT 时间为零，避免重复归因。 |
| `jit.csv` | [采样器](src/jit_profile.h)按抖动的访客 tick 预算采集块边界 PC，原地继续执行。镜像外的门记录调用者或标记为 `external`。采样份额估计访客指令分布，不等于 x64 墙钟时间。 |
| `slices.csv` | 原协作调度时间片的退出位置，不含单纯的采样停顿。 |

当 `events.log` 的 `profile` 行带有 `phases=2` 时，每次进入执行器就确定阶段，每 120 帧在帧间调度结束后写表，最后不足一窗的帧照常归入原阶段。`(start_frame, end_frame]` 覆盖本批该阶段首次到末次执行的帧，中间可有空帧。帧循环外两端相等，启动时为 0，退出时为已完成帧数。

- `render` 覆盖常规 `nativeGLRender` 调用，包含调用内调度的 `guest`。`idle` 只含帧间调度的访客工作。跨核的 `handoff` 按主执行器接手时的阶段归类。
- 直接滚轮镜头调用记作 `cityCamera`。`profile` 行的 `camera_entries=1` 表示每步一次前台入口，较早的 `phases=2` 日志每步有三次入口。触摸、启动和生命周期按入口名归类，例如 `nativeMotionSend` 和 `nativeOnPause`。
- 写档退出时，队列排空用的额外渲染和帧间工作分别记作 `drain_render`、`drain_idle`。暂停到停止之间的后台工作记作 `pause_idle`。这些阶段不增加正常帧数。

[会话校验](check_run.py)用调用点记录的 `runs` 差值独立核对各阶段。旧格式按写表时的入口标记整批数据，帧间调度、输入和尾帧可能混入其他阶段。旧表只用于全程汇总，无法仅凭 CSV 精确拆回阶段。[汇总工具](profile_run.py)默认汇总全程 SVC，`--svc-stage` 仅对新格式筛选一个执行阶段。

`-JitPeriod`（`--jit-period`）的默认平均周期为 65536，设为 0 只关闭 PC 采样。`--first`、`--last` 和 `--worker` 仅筛选 JIT 样本，407 为主线程。新格式中帧 0 包括启动和退出。存在本机只读反汇编索引时按函数区间归并，否则保留原始地址。

```powershell
.\Preview_Megapolis_407_Win64.cmd -Metrics
# 退出后把会话目录名填入 $run
$run = 'desktop-xxxxxxxx'
python -B rebuild/windows_host/profile_run.py $run --svc-stage render --worker 407 --first 1 --limit 15 --out "rebuild/local_service/data/scratch-winhost/$run/profile.json"
```

### Dynarmic 寄存器实验

固定的 x64 A32 后端只有在关闭逐访存中止检查时才执行 `GetSetElimination`。[寄存器策略](src/jit_policy.h)保留所有其他安全优化，不启用 unsafe 标志。只允许在隔离预览中选择后两项，读写排练和正式存档都保留精确检查。

| `-Registers` / `--registers` | 逐访存中止检查 | 消除冗余寄存器读写 |
|---|---|---|
| `guarded`（默认） | 开 | 后端跳过 |
| `control` | 关 | 关 |
| `eliminate` | 关 | 开 |

固定同一份独立快照、纹理缓存、画面、路线和帧率设置，交错运行三组。用 `control` 与 `eliminate` 分离寄存器优化收益。`guarded` 与 `control` 的差值反映中止检查成本。前两种检查语义不等价，不能用性能结果证明异常时的中止位置相同。

### 精灵提交和资源解码

`-SpriteRuns native`（桌面默认，Python 加 `--sprite-runs --sprites native --upstream`）沿用 4.07 原版绘制顺序。[地表遍历](src/sprite_runs.h)只接管驻留的普通地表块，保留原版专用着色器和逐次绘制。[道路遍历](src/road_sprites.h)从成功的单块绘制继续检查后续对象，保留筛选、图集方向和资源状态。需要加载、存在观察者、状态不匹配或进入特殊材质时，从首个未消费对象继续执行原循环。`-SpriteRuns off` 只关闭成段接管。`-SpriteRuns compare` 用 ARM 对拍数据、游标和资源写入，再检查四边形和像素，限隔离预览或排练。

[索引缓存](src/index_buffer.h)随缓冲区数据替换、局部更新和删除失效，不保留可被客体覆盖的数组地址。[顶点上传](src/sprite_stream.h)按以下模式独立切换。

| `-SpriteBuffers` / `--sprite-buffers` | 索引与顶点 |
|---|---|
| `direct` | 逐次扫描、重排并上传索引，每批重新提交顶点存储 |
| `indexed`（Python 默认） | 复用验证过的索引范围和原始四边形绕序，混合批次恢复完整索引 |
| `stream` | 在 `indexed` 上复用动态 VBO，追加到空余区间，回绕时重新申请存储 |
| `shared` | 在 `indexed` 上允许多个纹理批次共用一次顶点上传 |
| `packed`（桌面默认） | 同时启用动态 VBO 和多批次共享上传 |

`-DecodeThreads`（`--decode-threads`）取 0 至 4，0 同步解码。桌面默认 2，Python 默认 0。[解码池](src/decode_pool.h)只持有输入副本和私有输出，任务缓冲合计最多 64 MiB。[PNG 适配器](src/png_queue.h)只暂停对应的后台访客线程，主执行器核验原流、输入、偏移和行表后才发布。队列满时同步处理。

`-DecodePrefetch`（`--decode-prefetch`）在池开启时选择[预解码](src/resource_ahead.h)。默认 `frames` 只预测同一 SQF 动画的后两帧。`textures` 只试验 SQI 纹理，`all` 两者都开，`off` 只保留后台 PNG。预取结果必须与当前压缩输入逐字节一致，迟到时直接按原同步路径处理。日志中的 `issued` 统计派发任务，`hits` 统计可重复使用的成功读取，`late` 统计尚未完成的请求。

### 并行实验

验证冷加载或并行时，可以单次加 `-NoTextureCache` 跳过桌面纹理缓存的读取和写回。原缓存文件保留。若当前视野已全部命中热缓存，第二个核心可能没有拿到任何任务，验收工具不会把空跑算成并行成功。

```powershell
.\Preview_Megapolis_407_Win64.cmd -Parallel -NoTextureCache -Fps 0 -Metrics
```

预览或隔离读写排练可以加 `-Parallel`（Python 入口用 `--parallel --fast-memory --inline-atomics`）。[第二个 ARM 核心](src/parallel.h)在另一条 Windows 线程上处理访客后台线程的长时间片。关闭独立解码池时，第二核心还可以承接大图 PNG 和后续 ARM 代码。两个核心共享独占监视器和已映射的客体内存。主线程接回 SVC，处理堆分配、图形、JNI 和存档。无法启用直接内存时会回到协作调度，此时并行验收会明确失败。此开关仅供隔离实验，不能与 `-Reference` 合用。

退出后 `parallel` 日志的 `jobs`、`ticks`、`svc` 和 `png` 分别统计派发数、第二核心的客体计时单位、交回宿主的调用数和分发的图片数。`overlap` 是主执行器退出 JIT 时观察到第二个 JIT 仍在运行的次数。`waited_us` 统计调度器等待回收任务的时间。评估时同时对照镜头切换后的帧间隔、贴图完成时间及画面。

增量刷新和场景索引都会检查第二个核心的任务是否已回收。仍有在途任务时，这次遍历由 ARM 处理，`refresh.csv` 和 `spatial.csv` 的 `path` 为 `guest`，前者还记录原因 `busy`。[调度器](src/threads.inc)在遍历期间暂停派发新的第二核心任务。

### 验证命令

```powershell
python -B -m unittest discover -s rebuild/windows_host/tests -v
python -B tools test -q
python -B rebuild/windows_host --until create --trace
python -B rebuild/windows_host --original --bias 0x50000000 --until frame --frames 2
.\Preview_Megapolis_407_Win64.cmd -HiddenTest -Metrics
```

- [场景回归](src/spatial_checks.inc)包含合成测试和 `--test-spatial` 集成测试。由上述 unittest 入口从只读 APK 重定位 ARM 代码，在内存中改变对象顺序、坐标、纹理锚点和数组容量，对照原循环。无需打开城市或存档。
- `--until` 支持 `create`、`paths`、`device`、`init`、`resume`、`surface`、`frame`。无窗口时使用 EGL pbuffer。`--original` 使用只读原始 APK，`--no-leaves` 让短字符串、除法、清零和复制等小函数回到宿主。环境变量 `A32_CHECKED=1` 关闭 JIT 直接映射、页表及内联独占访问。
- 在隔离副本里使用 `--quests compare`、`--city-scans compare`、`--strings compare` 或 `--deflate compare` 逐次核对原 ARM 查询、分支、写入、字符串生命周期和资源块内容。`--sprites compare --upstream` 逐次比较符合条件的四边形、图形调用顺序和批处理状态，并抽样真实顶点及纹理，在独立帧缓冲上逐字节比较合批结果。对照模式会增加读回及计算开销，不能用于计时或正式存档。
- `-HiddenTest` 使用隐藏的 Win32 交换链，定期截帧，减少不可见窗口的提交。只在隔离环境使用。缺输入导致的测试跳过不能算验收通过。
- `-Metrics` 用 `frames.csv` 记录帧耗时与显存。帧耗时在 Present 之前采集，完整帧间隔用相邻的 `unix_us` 计算。合批时 `batches.csv` 的 `original` 与 `frames.csv` 的 `draws` 都是逻辑绘制数。`upstream` 是合批前提前收走的绘制数，`terrain` 是保持原着色器的直接地表绘制数，`gles` 是其余经过 GLES 垫片的绘制数。`submitted` 统计合批后的场景提交，排除比较模式的离屏检查。`check_run.py` 逐帧对账并报告进程本地显存峰值。渲染日志在 `events.log`，定位结果在 `camera.json`，退出后生成 `report.json`。读写模式另有 `private-*/backup.json` 与 `save.json`。
- 同一选项下，`wheel.csv` 只记录收到滚轮消息或仍在缩放的帧。`delta` 以 120 为一格，`available=0` 表示当前不能操作城市镜头，`requested=0` 表示未调用镜头。用 `frame` 对齐帧间隔，`input_us` 只计本帧滚轮处理。可分别取两轴的 `(scroll + anchor) / zoom` 检查裁剪前后的锚点，滚动坐标和锚点均为原版逻辑单位，左下为原点。
- 复测默认河岸视角时，在另一个终端把下例的 `$run` 换成会话目录末段。等定位和首批贴图加载完成再开始。对照组用预览入口加 `-Reference`，它关闭任务、场景扫描、空间索引与短字符串加速、稀疏映射、内联独占访问、单层分配、精灵合批、桌面纹理加速和磁盘缓存，保留常用小函数的访客实现。固定路线使用客户端 TA，记录相机响应后 0、2、6、11 秒的截图请求。统计中央宽高各 80% 区域内每三像素采样、任一 RGB 通道与末帧相差大于 24 的比例。车辆与动画也会产生差异，不能把比例当成未加载建筑的数量。

```powershell
$run = 'desktop-xxxxxxxx'
python -B rebuild/windows_host/bench_view.py $run --capture
python -B tools ui --winhost $run ta-disable
# 等终端退出，再复核日志、网关、截图和存档证据
python -B rebuild/windows_host/check_run.py $run
```

需要反复验证保存、关窗和重开时，给下面的测试库取一个新名字。创建步骤只执行一次，后续重复第二条命令。同名旧库不会被覆盖。此模式在 `scratch-winhost/rehearsals/` 下运行正式版的读写流程。

```powershell
python -B rebuild/windows_host/play.py city-check
.\Preview_Megapolis_407_Win64.cmd -Rehearsal city-check
```

## 任务前置条件预计算

[任务前置条件](src/prerequisites.h)默认由一个常驻 x64 线程预计算。它与实验性的第二个 ARM 核心是两个开关，不需要 `-Parallel`。从桌面启动时可单独切换，直接运行 Python 时用 `--prerequisites`。要复测只启用城市与任务增量刷新的版本，保留 `-Incremental both`，同时使用 `-Prerequisites off -SpatialIndex off`。全局 `-Reference` 会关闭上述优化和其他加速。

| 桌面参数 | Python 值 | 行为 |
|---|---|---|
| `-Prerequisites native` | `native` | 桌面默认，在当前帧绘制时计算下一帧的候选结果 |
| `-Prerequisites serial` | `serial` | 主线程同步计算同一份计划，便于分离线程调度收益 |
| `-Prerequisites off` | `guest` | 保留原 ARM 条件遍历，Python 默认。其他优化照常工作 |
| `-Prerequisites compare` | `compare` | 后台给出预测，由 ARM 实际执行并核对分支、首项结果和副作用标志。仅隔离预览或读写排练可用 |

```powershell
.\Preview_Megapolis_407_Win64.cmd -Prerequisites compare -Metrics
.\Preview_Megapolis_407_Win64.cmd -Prerequisites off -Metrics
.\Preview_Megapolis_407_Win64.cmd -Prerequisites serial -Metrics
.\Preview_Megapolis_407_Win64.cmd -Prerequisites native -Metrics
```

- **时序**。逻辑更新返回（`0x1cf5aa6`）后，主线程在任务系统要求重查时发布一次快照。静态计划记录任务顺序、房间限制、首项类型及依赖编号，快照包含去重后的目标状态、父任务集合和等级等值。工作线程只访问宿主拥有的数据。下一帧的主遍历（`0x1b68d76` 到 `0x1b68e84`）最多取一次结果。
- **适用范围**。只短路已核对的房间排除、空活动列表和确定失败的首项条件。涉及任务 ID 和联赛时，只处理 ID 已经失败的分支。时间相关查询、自定义逻辑、后续条件、任务激活、奖励和通知按原顺序留给客户端。主线程在使用前核对帧号、房间、处理器、列表、操作数和实际依赖。中间执行过客体回调后重新验证，不跨回调借用内存指针。
- **失效**。至多一份后台作业在途。主线程不等结果，迟到、切换上下文或条件已变时运行原路径。关窗时先撤销预测并回收工作线程，命令队列仍由原客户端排空。
- **测量**。启用预计算和 `-Metrics` 后会产生 `prerequisites.csv`。`publish` 行记录发布帧、编号、输入条数、去重目标数、是否重建计划和主线程用时。`scan` 行记录主遍历用时、使用的短路数、核对的通过数、复核拒绝数和实际对拍数。`dispatch_us`、`compute_us`、`lead_us` 分别表示开始计算前的延迟、求值时间、结果完成到主遍历开始的间隔。编号为零表示该轮没有消费预测。串行模式的发布耗时已包含求值。观测时同时比较操作或回包帧、下一帧和两帧合计，不能把工作线程用时再加到帧耗时上。对拍含额外检查，不用于计时。

## 实现范围

[ELF 加载器](elf407.py)映射 ARMv7 的装载段并处理 REL 重定位。[宿主](src/host.cpp)默认由主线程驱动 A32 JIT。每个执行器独立运行到宿主调用或时间片边界，主线程统一处理导入函数、JNI 和协作线程，保留原库的异常展开表。Java 查找使用 [APK 中的 DEX 声明](dex_contract.py)，JNI 槽位从 NDK 的 ARM32 布局获取。图形调用由 [GLES 垫片](src/graphics.inc)交给 [ANGLE](src/angle.h)。当驱动提供 ETC2 RGB8 而缺少 ETC1 枚举时，按 [OpenGL ES 3.1 的 ETC 兼容规则](https://registry.khronos.org/OpenGL/specs/es/3.1/es_spec_3.1.pdf#page=434)提交原压缩块。

实现只覆盖这个客户端已验证的启动与主城路径。没有完整 Android 系统、通用 JVM、声音、应用商店支付或外部 SDK。未覆盖的调用可能终止会话。旧静态数据读取仍会触发客户端捕获的异常，详见[已知问题](../../notes/KNOWN-BUGS.md)。能进入主城不代表全部界面、玩法与长期运行已经验收。
