# Megapolis 旧客户端：客户端 / 服务端逻辑边界审计

审计日期：2026-10-05
样本：2.80（2016-03-09）、2.85（2016-04-05）、3.40（2016-12-27）、4.07（2018-11-06）
方法：样本解包、JADX DEX 反编译、文本/符号检索，以及 4.07 在隔离 API 28 模拟器中的真实运行日志。没有连接旧 Social Quantum 服务端；服务端边界仍依据 APK 证据和本地兼容网关的请求/响应观察判断。

本文中的解包资源和 JADX 行号指向本机忽略目录。现行离线实现见[组件规格](../COMPONENT-SPEC.md)，原始样本见[来源清单](../assets/SOURCES.md)。

## 审计结论

这套游戏是“客户端代码很重、服务端状态权威”的架构。

- **按代码和配置体量**：绝大多数可见实现都在客户端。核心运行时在 `libaCity.so`，上层脚本在 Lua，界面布局在 JSON/YAML，Android Java 主要是平台胶水和网络适配。
- **按持久化状态和结果的权威性**：服务端占主导。在线正式流程中的城市存档、货币/库存、订单、任务结果、排行榜、社交关系、服务器时间和访问令牌都应由服务端确认。
- **APK 中没有服务端实现**。我们能看到的是协议入口、命令名、HTTP 路径、配置和客户端状态机；看不到服务端验证、事务、数据库和实际结果计算代码。
- **不能给出可信的“服务端代码占 37%”之类数字**：服务端源码不在样本里。能给出的数字是客户端随包体量，以及功能边界的证据等级。

对复刻的实际含义是：可以复刻客户端的画面、UI、动画、脚本调度和大量规则外壳；要复刻“可保存、可交互、可验证”的游戏，还必须自己重建一套服务端权威模型，或做一个明确的单机替代层。

## 客户端随包体量

下面的数字是 APK 内可见体量，不等同于逻辑占比；纹理和音频会放大资源体积。

| 版本 | APK 未压缩 | DEX | 原生库 | Lua 脚本 | Lua 行数 | JSON | YAML/YML | SQI 资源 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2.80 | 81.8 MB | 5.10 MB | 31.76 MB | 109 | 38.7k | 559 | 81 | 4,636 |
| 2.85 | 83.9 MB | 5.10 MB | 32.29 MB | 128 | 41.5k | 592 | 81 | 4,727 |
| 3.40 | 93.9 MB | 6.90 MB | 37.01 MB | 276 | 77.4k | 841 | 80 | 4,878 |
| 4.07 | 113.2 MB | 12.78 MB | 47.96 MB | 547 | 141.2k | 1,170 | 80 | 5,180 |

趋势很清楚：2016 到 2018，客户端 Lua 逻辑约从 3.9 万行增长到 14.1 万行，原生库也从约 31.8 MB 增长到 48.0 MB。客户端承载的内容和编排越来越多，但这不代表服务端变轻了；更多内容是通过服务端配置、版本、房间和命令驱动的。

## 客户端承担什么

### 1. 核心运行时、渲染和游戏脚本

`ACity` 的静态初始化直接加载 `libaCity.so`：
[ACity.java:24-27](../../analysis/decompiled/4.07b/sources/com/socialquantum/acity/ACity.java#L24-L27)

`GameMain` 暴露了一整组 native 入口，包括创建/销毁、OpenGL 渲染、触摸、生命周期、路径、语言、设备信息和 URL 处理：
[GameMain.java:69-147](../../analysis/decompiled/4.07b/sources/com/socialquantum/acountry/GameMain.java#L69-L147)

这说明主游戏循环和大量领域逻辑不在 Android Java 层，而在原生库及其脚本运行时。原生库同时能看到 Lua、YAML、JSON/YAJL、cURL/OpenSSL 等符号，说明它负责脚本执行、配置解析和网络基础设施。

### 2. Lua 层负责 UI、流程和命令编排

4.07 有 547 个 Lua 文件、约 14.1 万行。脚本里能看到军事、市场、邻里、矿井、铁路、太空港、活动、任务、宝箱等完整功能模块。

例如邻里命令脚本创建 `sqc_scriptable_command`，写入参数，再交给本地 `cmd_processor` 排程：
[neighborhood_commands.lua:56-83](../../analysis/4.07_22480/assets/neighborhood_commands.lua#L56-L83)

这段代码是客户端的“命令构造和 UI 回调”，不是服务端业务实现。对应的服务端处理器不在 APK 内。

### 3. 客户端做大量本地显示计算，但使用服务器时间

多个 Lua 模块用 `get_server_time_sec/msec()` 计算倒计时、生产完成时间、活动窗口和缓存过期时间。也就是说，计时显示在客户端，时间基准来自服务端；客户端不能单独决定最终是否完成。

### 4. Android Java 负责平台胶水和 HTTP 传输

`GameMain.init()` 初始化网络下载器、社交网络工厂、支付、统计、通知和 SmartFox 聊天适配器：
[GameMain.java:413-471](../../analysis/decompiled/4.07b/sources/com/socialquantum/acountry/GameMain.java#L413-L471)

`NetDownloader` 接受 native 传入的 URL、方法、请求体和超时，在 Java 层执行 GET/POST，再通过 native 回调把响应交回原生层：
[NetDownloader.java:31-35](../../analysis/decompiled/4.07b/sources/com/socialquantum/acountry/NetDownloader.java#L31-L35)
[NetDownloader.java:102-146](../../analysis/decompiled/4.07b/sources/com/socialquantum/acountry/NetDownloader.java#L102-L146)

因此 Android Java 不是主要的游戏规则层；它更像 native 游戏引擎的系统适配层。

## 服务端边界能确认到什么程度

### 1. 游戏服务器地址和静态资源服务器是配置驱动的

4.07 的 `def_apps_ios.yml` 明确区分静态资源服务器和游戏服务器：

- 静态资源：`mb.static.socialquantum.ru/mobile_assets`
  [def_apps_ios.yml:85-90](../../analysis/4.07_22480/assets/def_apps_ios.yml#L85-L90)
- SQS 生产游戏服务器：`web155.../city_server_sqint_prod`、`web175.../city_server_sqint_prod`
  [def_apps_ios.yml:268-276](../../analysis/4.07_22480/assets/def_apps_ios.yml#L268-L276)
- MM/VK/OD 生产服务器也有独立地址
  [def_apps_ios.yml:278-306](../../analysis/4.07_22480/assets/def_apps_ios.yml#L278-L306)

2.80/2.85 的同名文件只有 Kontagent 等配置，没有这些生产地址，说明早期版本的服务端配置更可能在启动时远程下发，或藏在原生/远程配置链路中。4.07 原生字符串也包含 `server_config`、`game_server`、`load_server_config_from_file`、`revision`、`static_server` 等完整配置流程。

### 2. 持久化和经济操作通过后端命令完成

Lua 脚本直接把 `user_id`、`iauth/access_token` 和命令参数发往 `backend_connection().game_server`。例如邻里搜索和读取邻里信息使用：

- `/neighborhoods?...&command=find`
- `/neighborhoods?...&command=get_neighborhood_info`

证据：
[neighborhood_commands.lua:380-386](../../analysis/4.07_22480/assets/neighborhood_commands.lua#L380-L386)
[neighborhood_commands.lua:554-566](../../analysis/4.07_22480/assets/neighborhood_commands.lua#L554-L566)

竞争排行类功能也要求 `game_server` 非空，并通过异步 HTTP POST 下载结果：
[competition_http_service_util.lua:4-31](../../analysis/4.07_22480/assets/competition_http_service_util.lua#L4-L31)

这些路径和参数说明服务端至少负责认证、用户/邻里数据、排行榜和命令结果；APK 没有这些后端处理器的实现。

### 3. 邻里聊天是另一条 SmartFox 通道

4.07 的 `ChatClientAdapter` 持有 SmartFox 客户端，监听连接、登录、房间、公共消息和扩展响应事件；它支持连接服务器、登录、加入房间和发送扩展请求：
[ChatClientAdapter.java:34-75](../../analysis/decompiled/4.07b/sources/com/socialquantum/acountry/ChatClientAdapter.java#L34-L75)
[ChatClientAdapter.java:113-155](../../analysis/decompiled/4.07b/sources/com/socialquantum/acountry/ChatClientAdapter.java#L113-L155)
[ChatClientAdapter.java:209-220](../../analysis/decompiled/4.07b/sources/com/socialquantum/acountry/ChatClientAdapter.java#L209-L220)

邻里脚本通过 balancer 获取聊天连接信息，并留下了 SmartFox balancer URL 的注释：
[neighborhood_commands.lua:450-483](../../analysis/4.07_22480/assets/neighborhood_commands.lua#L450-L483)

版本演进上，2.80/2.85 未检出 SmartFox 聊天适配层；3.40 已出现 SFS2X 客户端和聊天适配器，4.07 继续使用。这是一个明确的后期服务端交互扩展。

### 4. 静态内容可以在运行时更新

4.07 还支持按版本下载外部客户端 UI bundle，路径形如 `iCity/ui/<bundle>.zip`，并在本地缓存、校验、替换：
[city_external_bundle_downloader.lua:40-67](../../analysis/4.07_22480/assets/city_external_bundle_downloader.lua#L40-L67)

所以“客户端逻辑”也不是完全固定在 APK 里；一部分 UI/资源/配置会由静态服务器按 revision 更新。

## 按功能划分

| 功能 | 客户端可见部分 | 服务端必须权威的部分 |
|---|---|---|
| 建造、移动、升级 UI | 命中检测、布局、动画、按钮状态、命令封装 | 是否允许、扣费、占地/前置条件、最终对象状态 |
| 生产、运输、订单 | 倒计时显示、列表/对话框、提交命令 | 订单生成、资源扣减、完成结果、随机/奖励 |
| 任务/活动 | 任务面板、提示、进度展示、脚本流程 | 任务状态、活动窗口、奖励发放、反作弊 |
| 货币/库存/礼包 | 商店界面、支付 SDK、结果展示 | 余额、库存、购买验证、幂等和退款 |
| 好友/邻里 | 列表、邀请 UI、缓存、聊天桥 | 关系、权限、邻里状态、请求处理 |
| 排行榜/竞赛 | 排行榜页面和计时器 | 排名、分数、奖励和结束判定 |
| 渲染/音频/输入 | 几乎全部在客户端 | 通常无服务端逻辑，除非影响持久化结果 |
| 账号/登录/服务器时间 | 登录界面和协议适配 | 账号身份、令牌、服务器时间和会话 |


## 证据边界

样本中的原生库、DEX 和 Lua 可用于定位客户端的实现与调用。旧服务端源码、账号和原始城市存档不在本次样本中，不能据包体推算服务端代码比例。本地兼容网关的请求与响应可验证传输及状态机路径，无法单独证明旧服务端的事务和结算语义。
