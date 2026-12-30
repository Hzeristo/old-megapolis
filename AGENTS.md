# Megapolis 4.07 仓库协作契约

从仓库根目录先查 `git status --short` 与相关 diff，保留已有修改、未跟踪资料及 `rebuild/local_service/data/scratch-*` 实验记录。

## 1. 单点权威导航

每类事实只在唯一位置维护，禁止跨文件复述或追加式叠补丁，修订时直接替换原条目：

- **技术与协议规格**（ABBA2 键映射、4.07 静态渲染引擎红线、SQLite 表与 XML/HTTP 协议）：[COMPONENT-SPEC.md](notes/COMPONENT-SPEC.md)
- **问题跟踪与验收归档**（链接专题审计与实证路径）：[KNOWN-BUGS.md](notes/KNOWN-BUGS.md)
- **玩法机制与专题规格**（`notes/gameplay/`）：[建筑类映射](notes/gameplay/BUILDING-CLASS-AUDIT.md) · [Room 1 工业园区解锁与铁轨](notes/gameplay/ROOM1-INDUSTRIAL-PROGRESSION.md) · [合同好友协助](notes/gameplay/CONTRACT-FRIEND-ASSIST.md)（[清单](notes/gameplay/CONTRACT-FRIEND-ASSIST.tsv)） · [铁路最优路线](notes/gameplay/CITY-RAILWAY-ROUTES.md) · [工业产品售价与加工产率](notes/gameplay/INDUSTRIAL-TRADE-PRICING.md) · 主城造景图鉴（[绿植](notes/gameplay/landscaping/GREENERY-CATALOG.md) · [水景与喷泉](notes/gameplay/landscaping/WATER-FOUNTAIN-CATALOG.md) · [欧洲建筑流派](notes/gameplay/landscaping/EUROPEAN-ARCHITECTURE-CATALOG.md) · [广场雕塑与街道小品](notes/gameplay/landscaping/PLAZA-PROPS-CATALOG.md) · [美式历史与 Art Deco 纽约街区](notes/gameplay/landscaping/AMERICAN-ARTDECO-NYC-CATALOG.md) · [新中式与东方园林](notes/gameplay/landscaping/NEW-CHINESE-EAST-ASIA-CATALOG.md) · [先锋、野兽派、大师与荒诞建筑](notes/gameplay/landscaping/AVANTGARDE-BRUTALIST-ABSURDIST-CATALOG.md) · [玻璃幕墙超高层色系](notes/gameplay/landscaping/GLASS-SUPERTALL-COLOR-CATALOG.md) · [世界异域文明与丝路遗产](notes/gameplay/landscaping/WORLD-EXOTIC-HERITAGE-CATALOG.md) · [现代中低层社区、商办与文体游乐](notes/gameplay/landscaping/MODERN-COMMUNITY-CIVIC-LEISURE-CATALOG.md)） · 片区造景实战（[河西跨大西洋五代过渡：巴黎至 1930s 纽约](notes/gameplay/landscaping/PARIS-TO-1930S-NYC-TRANSITION-GUIDE.md) · [低地列宁格勒—苏式科学城与现代研究所](notes/gameplay/landscaping/LENINGRAD-SOVIET-RESEARCH-CAMPUS-GUIDE.md)）
- **样本、资源与二进制格式**（`notes/assets/`）：[样本与来源](notes/assets/SOURCES.md)（[SHA-256](notes/assets/SHA256.json)） · [CDN 与 SQA 归档](notes/assets/WEB-ASSET-RECOVERY-AUDIT.md) · [Named-storage 格式](notes/assets/NAMED-STORAGE-RECOVERY.md)
- **早期审计与历史设计**（`notes/archive/`，只读参考）：[早期端服边界审计](notes/archive/CLIENT-SERVER-AUDIT.md) · [首版单机替代规格](notes/archive/SINGLE-PLAYER-SUBSTITUTE-SPEC.md)
- **CLI 与运维入口**（命令只留所属 README）：[根目录导航](README.md) · [启动与设备隔离](scripts/README.md) · [反汇编/TA/合图工具](tools/README.md) · [本地服务与适配器](rebuild/local_service/README.md) · [原生补丁登记簿](rebuild/native_layer/patches/README.md)
- 不建按日期或会话滚动的交接文件，不在文档中维护测试总数、代码行数或完成率。

### 共享配置与依赖方向

- 共享配置由独立模块定义。同级组件不得为获取配置、常量或路径相互导入。配置模块只依赖标准库，静态发布配置见 [static_config.py](rebuild/local_service/src/static_config.py)。
- 启动入口负责加载和校验配置。一次启动只读取一次，同一会话的子进程沿用父进程选定的值。按需传参，例如缓存只接收发布版本号。
- 新增或调整模块时，避免在导入时读取配置文件、创建目录或打开数据库。用临时配置验证显式覆盖、跨进程一致性及缓存失效。

## 2. 输入与存档隔离红线

- **只读基线**：原始 APK、`libaCity.so` 与 `cdn_rev83782_snapshot/` 严格只读（`live-rev83782-sidechannel` 为后期来源，`.108` 为设备预置后缀，不代表 2018 年冻结快照）。派生 APK 原生补丁须校验哈希与原始字节，候选包与默认包分离。
- **存档与进程隔离**：`rebuild/local_service/data/megapolis-live-verify.db` 是玩家真档，严禁在其上回放、迁移、重置或改值；实验只用独立临时库或 SQLite 一致性隔离备份（落入 `scratch-*`，验收前后核对真档未变）。启动脚本在端口已监听或已有在线设备时会直接复用，操作前必须核对网关实际 DB、端口映射与隔离 AVD 序列号，收尾仅回收本次启动的进程。

## 3. 上下文与命令预算

- **数据留磁盘，摘要进上下文**：批量扫描与对账将全量明细写入 `scratch-*` JSON，标准输出只打印聚合计数与异常差集（≤50 行），禁止向终端倾倒大表或用 `read_file` 分页回读截断的 `output.txt` 与数千行 JSON。
- **按索引局部读码**：数千行源文件先用脚本定位函数或锚点行号，只读取待改局部区间，禁止滑窗翻读撑爆上下文；最小复现直接按目标 `unittest` 结构落笔，不在 `scratch-*` 另写千行平行脚本再二次搬运。
- **官方入口与内联脚本**：转换或导出运行产物优先调模块自带 CLI（先看 `--help` 或 `main()`），不手拼半套参数；服务保持 Python 标准库依赖（`LocalAuthority` 协调，`CityRepository` 管 SQL 与事务）；在 Windows PowerShell 5.1 下运行多行或含引号的 Python 统一用 `@' ... '@ | python -`。

## 4. 测试与实机验收门禁

- **高密度反空转测试**：合成机制回归（零外部数据依赖）与本地只读快照集成门禁分离。缺本地只读输入时必须显式 `skipTest` 并列出缺项，禁止静默 `return` 或兜底判真，正式验收不把 `skipped` 计为完成。预期集合须从只读输入或最小事实独立建立，并从快照隔离生成被测产物（禁止读陈旧磁盘产物、禁止从适配产物反推分母、禁止用生产常量表镜像自证、禁止堆砌缩进字符串匹配与偶发统计字面量）。共享最小二进制/YAML 构造夹具，保持测试精简。
- **静态五件套前置 → 单趟 TA 实机复验**：文档或 CLI 改动只需核查对应链接与入口；新机制、坐标或渲染改动须区分静态推断、HTTP 回放与实机结果。工地或地标渲染改动先进静态阶段一次闭环五项契约（`city_items_2_407.bin` 类工厂/前置/目标、`city_hierarchy_407.yml` 入口与分层、`textures_2_png.plist` 锚点与实图尺寸、`city_earth_407.dat` + `overlays.lua` 覆盖层契约、`preview_layout.py` 离线合图），全绿后再进隔离 API 28 单趟复验（含日志、请求与冷启动持久化）。场内镜头与点选统一走 `python tools ui` 的 TA 接口（`ta-enable --relaunch`、`goto`/`focus`/`zoom`/`tap-id`，结束 `ta-disable`），HUD 查 `presets`，非常规弹窗用 `dumptree` 查坐标，禁止手动盲拖或连点试错。
