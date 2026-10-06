# Megapolis 单机本地替身开发规格

版本：v0.1
日期：2026-10-05
状态：首版开发基线
关联审计：[CLIENT-SERVER-AUDIT.md](CLIENT-SERVER-AUDIT.md)

## 1. 目标

让 archived Megapolis APK 在电脑上的 Android 模拟器中运行，并接入本地权威替代服务。

本版本采用本地权威服务保存和裁决游戏状态。主客户端是原始 APK，服务层运行在模拟器宿主机上，通过兼容旧客户端的端点和协议提供响应。

本版本追求：

- 让原始 APK 能够完成城市建设、生产、运输、订单、任务和资源循环；
- 保留三个固定 NPC 账号，提供有限的好友/邻居交互；
- 支持多个本地玩家档案；
- 支持本地错误记录和手动导出；
- 保持未来替换为远程服务端时的协议边界。

本版本不追求连接原 Social Quantum 服务，也不依赖旧账号、旧支付或旧运营后台。

## 2. 范围决策

### 2.1 保留

| 模块 | 规格 |
|---|---|
| 城市 | 建筑、道路、地块、人口、等级、经验、城市对象状态 |
| 经济 | coins、gold/高级货币、资源、库存、消耗、产出 |
| 生产 | 工厂队列、生产时长、完成、收取、容量 |
| 运输 | 订单、车辆/路线、运输状态和完成 |
| 任务 | 主线任务、目标进度、完成、奖励、解锁 |
| 本地时间 | 服务层逻辑时钟、倒计时、离线推进策略 |
| 存档 | 多档案、自动保存、手动保存、备份、导入导出 |
| 社交替身 | 三个固定 NPC 账号及其好友/邻居交互 |
| 错误报告 | 本地结构化日志、崩溃记录、手动导出压缩包 |

### 2.2 首版暂缓

| 模块 | 处理 |
|---|---|
| 竞争/排行榜 | 不实现业务逻辑；保留 feature flag、数据接口和空状态页面 |
| 复杂活动 | 不作为首版依赖；活动配置可在后续以本地内容包加入 |
| SmartFox 聊天 | 删除网络聊天链路；若需要文字交流，后续使用本地 NPC 消息 |
| 多人同步 | 不实现；所有状态仅属于本地玩家档案 |

### 2.3 彻底移除

| 模块 | 移除内容 |
|---|---|
| 真实付费 | Google Play/App Store 支付、收据验证、退款、商店回调、支付密钥 |
| 移动平台 | Android/iOS 生命周期适配、FCM/C2DM、推送、深链、Play Services、社交 SDK |
| 在线更新 | CDN、远程 revision、外部 UI bundle、静态资源下载和热更新 |
| 运营服务 | Adjust、Fabric/Crashlytics 远程上报、广告、Offer Wall、客服平台、远程统计 |
| 社交网络 | Facebook、VK、OK、Google、Mail.ru 等登录、绑定、邀请和分享 |
| 云账号 | 旧账号登录、access token、跨设备同步、服务器账号关联 |
| 远程服务发现 | game server、static server、balancer、SmartFox 连接和远程配置下载 |

“移除”意味着首版运行路径中不能初始化、不能等待网络、不能因为这些服务失败而阻塞游戏。

## 3. 单机社交模型

首版只保留三个 NPC 账号：

- npc_01
- npc_02
- npc_03

NPC 账号是本地只读内容；每个玩家档案拥有独立的关系状态、访问状态、礼物状态和交互冷却。

允许的交互由内容配置决定，首版最多包括：

- 查看 NPC 城市摘要；
- 访问 NPC 城市的只读镜像；
- 接收或发送有限礼物；
- 请求/提交少量任务材料；
- 触发原版依赖好友的本地替代条件。

禁止引入：

- 任意网络用户搜索；
- 任意账号注册；
- 聊天服务器；
- 社交平台好友列表；
- NPC 之外的动态玩家。

NPC 行为必须可重复。随机奖励使用玩家档案和命令 ID 派生的本地种子，支持重放和调试。

## 4. 多账号本地化

玩家档案目录：

    profiles/
      <profile-id>/
        profile.json
        city.db
        saves/
        logs/
      <profile-id>/
        ...

要求：

- 首次启动生成本地玩家 ID；
- 可以创建、重命名、切换、删除本地档案；
- 每个档案拥有独立城市、资源、任务、NPC 关系和设置；
- NPC 内容表可共享，NPC 关系状态不能跨档案共享；
- 删除档案必须先生成可选备份；
- 不上传任何档案；
- 提供 JSON 导出和导入，用于调试和迁移。

## 5. 架构

    Original Megapolis APK in Android emulator
              │  legacy HTTP/XML and command protocol
              ▼
    APK compatibility adapter
              │  normalized commands/events
              ▼
    Local Authority Service
      ├─ command validation
      ├─ city state
      ├─ economy / inventory
      ├─ production / transport
      ├─ quest state
      ├─ NPC state
      ├─ local timestamp
      └─ persistence
              │
              ▼
    SQLite database + frozen local content

    Optional local JSON API for development ──┘

服务层是唯一可以修改持久化城市状态的组件。客户端可以做预测和显示计算，但提交结果必须以服务层响应为准。

首选部署方式是模拟器宿主机上的独立进程：

- archived Megapolis APK
- megapolis-local-service
- optional development API client

兼容适配器接收旧 APK 的 HTTP/XML 请求，把它们转换为内部命令，再把状态结果序列化回 APK 期待的 XML/协议格式。JSON API 只用于开发诊断。服务层内部保持命令处理器与传输层分离。

### 5.1 模拟器访问本地服务

首选路径是 ADB 端口反向转发。服务保持监听本机回环地址，模拟器中的客户端访问同一个回环端口：

    adb reverse tcp:8765 tcp:8765
    client base URL: http://127.0.0.1:8765

Android Studio AVD 也可以使用宿主机别名 `10.0.2.2`。此时服务必须绑定 `0.0.0.0`，客户端访问 `http://10.0.2.2:8765`。Genymotion 使用 `10.0.3.2`。实体设备可以使用 `adb reverse`，或使用电脑局域网地址并配置 Windows 防火墙。

端口可达只解决路由问题，不会自动解决协议问题。原始 APK 还需要可配置或被适配到替代层的 API；它原本依赖旧版 server config、命令协议和响应格式，不能仅靠 `adb reverse` 直接工作。首版验收以接入兼容层的原始 APK 为准，开发诊断 API 只用于检查服务状态。

本规格的目标是完成原始 APK 的接入；开发诊断 API 不能替代这项验收。

## 5.2 APK 接入路线

1. 从 4.07 开始，优先使用 `def_apps_ios.yml` 和原生字符串确认游戏服务器、静态服务器、revision 和配置加载路径。
2. 为模拟器准备宿主机路由：首选 `adb reverse tcp:8765 tcp:8765`，让 APK 的目标地址指向 `127.0.0.1:8765`；无法改写目标地址时使用 AVD 的 `10.0.2.2`。
3. 建立 APK 兼容适配器，首批保留 `/authorize_login`、`/country`、`/process`、`/sync_friends`、`/find_user_id` 和 `/get_user_id`，并原样记录请求 URI、参数、状态码和响应 XML。
4. 用 `default_city.xml` 作为第一份城市响应夹具，让 APK 先完成登录后加载城市；所有未知请求返回结构化错误并写入日志。
5. 通过真实 APK 输出日志和 Computer Use 观察补齐请求/响应字段，再逐步接入建造、生产、收取和三个 NPC。
6. SmartFox 聊天、排行榜、支付和移动平台服务不进入兼容适配器的首版范围。

## 6. 命令协议

所有命令使用统一信封：

    {
      "command_id": "uuid",
      "profile_id": "local-profile-id",
      "room_id": "main",
      "command": "building_complete",
      "params": {},
      "client_time": 0
    }

统一响应：

    {
      "command_id": "uuid",
      "ok": true,
      "server_time": 0,
      "state_version": 1,
      "state_delta": {},
      "events": []
    }

错误响应必须包含：

    {
      "ok": false,
      "error": {
        "code": "not_enough_coins",
        "message": "localized key",
        "details": {}
      }
    }

首版必须支持：

- 命令幂等；
- 状态版本号；
- 可重放命令日志；
- 成功响应和错误响应的确定性；
- 从快照恢复；
- 本地逻辑时钟推进。

建议首批命令：

1. profile_load
2. city_load
3. building_place
4. building_upgrade
5. production_start
6. production_collect
7. order_start
8. order_complete
9. quest_claim
10. npc_visit
11. npc_gift_send
12. save_snapshot

## 7. 时间规则

服务层使用运行服务的电脑提供的 Unix 时间戳作为首要时间源，不依赖远程服务器时间。档案创建时写入本机时间；每次命令和城市读取时把持久化时间推进到 `max(持久化时间, 本机当前时间)`，避免系统时钟回拨导致生产和冷却倒退。

产品默认只有本机实时模式：

- 本机时间戳：生产、订单、任务冷却和 NPC 冷却都随电脑时间推进；
- 开发调试：保留 `clock_advance` 命令，用于缩短开发等待，不作为产品时间源和验收依据；
- 暂停或改时钟只属于开发工具能力，不写入正式玩法设计。

所有生产、订单、任务冷却和 NPC 冷却都使用服务层保存的本机时间戳。系统时间回拨必须记录本地错误并保持时间不倒退。

## 8. 内容和资源

首版资源固定打包：

- 使用选定版本的本地 SQI、JSON、YAML、Lua 和音频；
- 禁止启动时下载资源；
- 禁止依赖 remote revision；
- 内容版本写入本地 manifest；
- 内容缺失时记录本地错误并显示可读错误页。

原始 Lua 脚本可以作为行为参考，但所有依赖旧 C++ 引擎 API 的部分必须通过本地适配器替换。脚本不应直接访问数据库。

## 9. 本地错误报告

错误报告只写本地磁盘，不访问网络。

必须记录：

- 时间和档案 ID；
- 客户端版本、内容版本、服务层版本；
- 命令 ID、命令名和脱敏参数；
- 状态版本；
- 异常堆栈；
- 最近 N 条命令；
- 最近一次快照路径；
- 服务层和客户端日志。

提供：

- “打开日志目录”；
- “导出诊断包”；
- 日志大小上限和轮换；
- 参数脱敏；
- 用户主动删除日志。

首版不发送自动遥测、不上传崩溃、不集成第三方错误平台。

## 10. 验证与证据原则

首要验收证据来自真实客户端运行时：模拟器中的原始 APK 输出日志，以及通过 Computer Use 观察到的界面、状态变化和错误提示。开发诊断 API 只能辅助检查服务状态。

- 单元测试、接口测试、HTTP 健康检查和开发期回归检查只用于定位问题，不能单独标记功能完成；
- 每个功能完成时必须保存服务层日志、客户端日志和 Computer Use 观察结果；
- 验收必须覆盖真实启动、真实点击/输入、真实存档重载和真实错误路径；
- 若日志与测试预期、静态推断冲突，以实机输出和 Computer Use 观察为准；
- 旧 APK 的反编译结果只能作为行为假设，不能替代运行时证据。

## 11. 首个可验收切片

首个里程碑必须完成以下流程：

1. 启动本地服务和 APK 兼容适配器；
2. 在 Android 模拟器中启动原始 APK；
3. APK 通过本地端点完成登录并加载 default_city.xml 对应的初始城市；
4. 通过 APK 的真实界面放置一个建筑并观察服务日志；
5. 通过 APK 启动一次生产；
6. 使用本机时间让生产自然完成；开发期可以用兼容层调试命令缩短等待，但最终验收必须看到 APK 状态和日志；
7. 通过 APK 收取产出；
8. 关闭并重新启动 APK，城市状态保持一致；
9. 保存 APK 日志、兼容层日志和服务层日志；
10. 访问三个 NPC 中至少一个，并完成一项本地替代交互。

## 12. 验收边界

首版通过标准：

- 无网络连接仍可完成核心流程；
- 没有 Google/Facebook/支付/推送依赖；
- 没有远程资源下载；
- 多档案互不污染；
- 客户端不能绕过服务层直接修改存档；
- 重复提交同一命令不会重复扣费或重复发奖；
- 关闭并重启后状态可恢复；
- 所有错误都能定位到命令、档案和状态版本。

## 13. 后续阶段

### 阶段 A：本地权威核心

实现状态模型、存档、逻辑时钟、命令注册和首个垂直切片。

### 阶段 B：客户端接入

实现桌面 UI、本地 API 适配器、城市视图和基础交互。

### 阶段 C：三个 NPC

加入 NPC 城市镜像、关系、礼物和材料协作。

### 阶段 D：内容恢复

按优先级恢复任务、生产链、运输链和军事/活动内容。

### 阶段 E：可选竞争模块

仅在核心单机稳定后评估排行榜或本地挑战，不改变首版的离线边界。
