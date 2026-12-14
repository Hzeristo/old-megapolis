# 全网静态资源、缓存与可用基线排查记录（2026-12-12）

本记录对应“硬碰硬重建前，先全网排查老版本缓存、可用 baseline 与缺失静态资源 payload”的系统审计。结论严格区分**已实测存活的官方静态资产**、**已排除的死路**和**跨版本语义差异**。

---

## 一、核心突破：国际服官方静态 CDN 全量公开存活（无需登录、无 PairIP）

此前 4.07 路线 B 失败（`NXDOMAIN`）的原因在于归档样本 `Megapolis_4.07_22480.apk` 为俄区包 `com.socialquantum.acity`，其默认请求已下线的 `bs-city-mobile-ru.socialquantum.com/mobile_assets`。

实测检查 2.80、2.85、3.40、4.07 全部四份 `libaCity.so` 发现，原生库中均同时硬编码了俄区与国际服两套配置入口；其中**国际服配置入口与 18.0.0 现役入口均仍公开存活**：

| 入口 URL | 实测状态 | 说明 |
|---|---|---|
| `http://bs-city-mobile-int.socialquantum.com/mobile_assets_city_int/apps_ios.yml` | **HTTP 200** | 4.07 `libaCity.so` 原生硬编码入口，直接返回 9,326 B 配置 |
| `https://cf-city-int.socialquantum.com/mobile_assets_city_int/apps_ios.yml` | **HTTP 200** | 18.0.0 `libaCity.so` 入口，与上述内容一致 |
| `http://bs-city-mobile-ru.socialquantum.com/mobile_assets/apps_ios.yml` | HTTP 502 / 不可达 | 俄区旧入口已死 |
| `http://mb.static.socialquantum.ru/mobile_assets/apps_ios.yml` | HTTP 502 / SSL EOF | `def_apps_ios.yml` 旧俄区静态站已死 |

上述存活 `apps_ios.yml` 指定的静态资源源为：

```text
https://cdn-city-int-2.socialquantum.com
```

### 1.1 已实测 HTTP 200 可公开获取的核心静态资产（当前 `revision="83782"`，`2026-11-25`）

| 路径 | 大小 / 传输 | 实测魔数 / 格式 | 与 4.07 缺失清单对应关系 |
|---|---|---|---|
| `/revision.xml` | 33,232 B | XML | 完整对象表、CRC32/MD5、多语言、feature bundles 及各平台 `update_info_city` |
| `/city_items.bin` | 68,214,466 B（未压缩） | `abba\x01`（kind 1，内联明文字符串） | v1 目录（直接可读全部条目结构） |
| `/city_items_2.bin` | 4,375,164 B gzip → 49,449,759 B | `abba\x02`（kind 2 + section `500` 字符串表，**71,670** 条唯一字符串） | **4.07 缺失主目录 `city_items_2.bin` 的真实线上同类文件** |
| `/iCity/textures.plist` | 75,002,988 B（未压缩） | **明文 XML plist** | 直接揭示全部纹理键名（`format`、`md5`、`processed_format`、`revision`、`size`、`animation_params`） |
| `/iCity/textures_2.plist` | 5,827,943 B gzip → 22,057,204 B | `abba\x03`（kind 3 stream container，**207,064** 条唯一纹理记录） | **4.07 缺失 `textures_2.plist` 的真实线上同类文件** |
| `/city_allow_building_map.yml` | 4,507 B | JSON/YAML（`rooms` → `roomId` → `maps` → `map`） | **直接匹配 4.07 `allow_building_map` 硬编码解析字段** |
| `/city_quests.yml` | 8,030,475 B | YAML（另有 `city_quests.bin` / `.json`） | 任务配置 |
| `/city_requests.yml` | 5,202,597 B | YAML（另有 `city_requests.bin` / `.json`） | 请求配置 |
| `/hierarchy.yml` | 181,298 B gzip | YAML | 层级树配置（注意线上文件名已由 `city_hierarchy.yml` 改为 `hierarchy.yml`） |
| `/drawings.yml` | 430,193 B | YAML | 图纸配置 |
| `/city_earth.dat` | 30,471 B（gzip 传输） | 二进制 | 地表数据 |
| `/city_tutorial.yml` / `city_options.yml` / `city_stat.yml` / `og_actions.yml` | 26 KB / 125 KB / 2 KB / 449 B | YAML（部分 gzip） | 引导、选项与统计配置 |
| `/iCity/ui/object_images.city@2x.zip` | 17,876,868 B（`2025-09-16`） | **`SQA\x01` 私有归档**（内含 `.sqi`） | **4.07 请求的同名旧对象图包**（注意并非标准 ZIP！） |
| `/iCity/ui/feature_bundle.*.city@2x.zip` | 多包（如 `object_images` 15.2 MB、`client_images` 8.96 MB、`start_content` 3.35 MB、`military` 6.9 KB 等） | **`SQA\x01` 私有归档**（内含 `@2x.png` 等） | 现役拆分 UI 资源包 |
| `/iCity/localization/*.{zh,zhtw,en,ru,...}.strings` | 完整多语言 6 件套（`items`、`quests`、`tutorial`、`client_text.city`、`client_text.common`、`code`） | 文本（gzip） | 完整简中/繁中/英/俄本地化 |
| `/iCity/fonts/font_bundle_zh.zip` 等 | 9.95 MB 等 | 字体包 | 中文与多语言字体 |
| `/iCity/<texture_name>.png` | 实测 5/5 经典建筑均返回 HTTP 200 | 标准 PNG（`\x89PNG`） | 如 `aachen_city_hall_v1.png`（93 KB）、`advanced_water_tower1_was_goal.png` 等 |

> 403 未命中的旧路径：`city_items_2.bin.108`（带 `.108` 后缀，需使用 `?rev=` 查询参数）、`/iCity/ui/update_city/client_images_update/client_images_update.city{32,37,38,39,56,57}@2x.zip`、单文件 `/iCity/<name>.sqi`。

### 1.2 4.07 字节级格式兼容性与内容重合度实测

1. **命名存储格式（`sqc::named_storing`）8 年未变**：
   - 对比 4.07 与 18.0.0 的 `libaCity.so` RTTI，容器/entry/repacker 类族完全一致（`storage_file`、`storage_container`、`storage_stream_container`、`storage_repacker_2`、`storage_entry_fixed<{b,h,j,t,y}>`、`storage_entry_index`、`storage_entry_raw`、`storage_entry_string`）。
   - 复核 4.07 `libaCity.so` 在 `0x1f652b0`（header validator）的 Thumb-2 指令确认：当文件头 `byte[4]` 不等于 `storage_container` 默认 kind `1` 时，若挂载了 delegate（即 `storage_repacker_2`），会调用其 `vtable[0]`（返回 `2`）并与 `byte[4]` 比较。因此 **4.07 原生期望的真实 `city_items_2.bin` 头就是 `abba\x02`**，与线上 `cdn-city-int-2.socialquantum.com/city_items_2.bin`（`abba\x02` + offset `47,223,545` 处 section `500`）完全一致。
   - 线上 `textures_2.plist` 为 `abba\x03` stream container，每条记录以 `u16 slen` 开头，内含 entry id `12`（名称）、`17`（`png8888`）、`18`（`sqi`）、`37`（MD5）、`14`（flags）、`101`（子 section），与 4.07 `storage_stream_container` 机械结构一致。
2. **老版本内容保留度（append-only 特性实测）**：
   - 4.07 `assets/default_city.xml` 全部 11 类初始建筑/道路（`log_hut`、`bungalow_new`、`road`、`free_road`、`wind_power`、`burger_joint`、`tree_poplar`、`tree_oak`、`machine_shop_new`、`blamco_inc_new`、`water_tower_was`）在 rev-83782 `city_items_2.bin` 中 **11 / 11（100.0%）命中**。
   - 4.07 `assets/bundle_texture_revisions.xml` 的 58 项本地预置纹理在 rev-83782 `textures_2.plist` 中 **49 / 58（84.5%）命中**（未命中的 9 项含 7 个内置 `quest*` 图标，均已在 4.07 APK `assets/` 内）。
   - 4.07 军事基地、太空港、机场等 Lua 引用的经典对象名（`military_base`、`ground_forces_military_base_stage1`、`military_pentagon_buildsite`、`space_research_center` 等）同样存在于 rev-83782 目录中。
3. **语义边界声明**：
   - `cdn-city-int-2.socialquantum.com` 提供的是 **rev 83782（2026-11-25）现役超集**，不是 2018 年冻结的 `.108` 快照；用于 4.07 时仍需实机验证是否存在新增字段/枚举导致旧 parser 报错，以及 `client_images_update.city32@2x.zip` 的替代处理。

---

## 二、全网历史旧缓存 / 旧包排查结果（已排除与备选线索）

| 渠道 | 排查目标 | 实测结果 | 结论 |
|---|---|---|---|
| **Wayback Machine (CDX API)** | `bs-city-mobile-ru`、`bs-city-mobile-int`、`mb.static.socialquantum.ru`、`cf-city-int`、`cdn-city-int-2`、`cdn-city-ru` | `bs-city-mobile-ru` 0 条；`bs-city-mobile-int` 仅 3 条（根/favicon/robots）；`mb.static.socialquantum.ru` 仅 24 条早期小图标与其它游戏资源；`cdn-city-int-2` 仅 1 条根 403；宽泛 `socialquantum.com/.ru` 全域过滤超时/503 | **无历史 `city_items*.bin` / `textures*.plist` / `revision.xml` 网页归档** |
| **Internet Archive (`archive.org`)** | `socialquantum`、`acity`、`acityint`、`megapolis` 软件包 | 仅检索到 2 份相关包：`decrypt-download-com.socialquantum2.cityint`（iOS v16.0.0，241 MB，2026-06）与 `megapolis-city-building-sim-mod-6.40-modcoil.com`（Android 6.40 mod，103 MB，2022-12） | **无 2016–2018 缓存包**；6.40 APK 可作为 4.07→18.0.0 之间的中继版本参考 |
| **iOS 旧 IPA 归档（iOSObscura / 88ipa / ipadump）** | `com.socialquantum2.cityint`、`com.socialquantum.city` | `iphoneosobscura.litten.ca` 对两 Bundle ID 均返回 404；第三方历史 IPA 索引站收录过 v1.4.1262 / v3.90.21670 / v10.10.1，但 iOS 版与 Android 相同，静态目录由 CDN 下发而非内置全量缓存 | 不作为静态目录恢复来源；仅在需要对照 iOS 3.x 二进制/脚本时参考 |
| **4PDA / 俄区与中文社区** | 4PDA 主题 `showtopic=310325`、PDALIFE / Trashbox / 中文 APK 站 | 除此前已证伪的 2.38 GB 旧 OneDrive(403)/Yandex(404) 缓存外，未发现公开存活的 2016–2018 `Android/data` 离线全量缓存包；中文站仅见常规 APK 与联网修改版 | **确认无现成存活的 2016–2018 第三方全量缓存下载** |
| **GitHub Public API** | `socialquantum`、`megapolis city_items`、`megapolis sqi`、`megapolis private server`、`acityint` | 0 个私服/模拟器/解包项目（仅有少量招聘笔试题与相机文章示例仓库） | **无现成开源逆向或私服可复用** |
| **Flashpoint Archive** | 网页/Flash 版 Megapolis | Megapolis 并非 Flashpoint 核心归档收录项 | 排除 |

### 2.1 2026-12-14 二轮深度复核补充（确认无 2016–2019 公网静态目录快照）

- **全量子域名与分平台 CDN 探测**：通过 HackerTarget、urlscan 与 `2.80`/`2.85`/`3.40`/`4.07` 二进制串枚举并探测 `socialquantum.com/.ru` 共 53 个子域及 15 组 `mobile_assets_*` 路径（RU / Kakao / CN / WStore / Amazon / Dev / Stage），确认 Megapolis 仅 `cdn-city-int-2.socialquantum.com` 存活（已滚至 `rev 83805`），无冻结老区 CDN。
- **Archive.org 软件包 ZIP 中央目录直查（HTTP Range）**：
  - 发现 `Megapolis_1.6_ios_3.0.ipa`（298 MB，2012 iOS v1.6）内置完整明文静态表（`city_items.yml` 1.93 MB、`city_hierarchy.yml` 165 KB 等），但年代早于 2015–2018 模块化老机场与家具厂工坊；
  - 直查 `Megapolis_7.2.45412_LeTi.ipa`（197 MB，内含 117 MB PKZIP `assets.dat`）、`megapolis-6.40` APK 及本地 `2.80–4.07` APK，确认 **v2.80（2014）起全部移动端包不再内置 `city_items_2.bin` / `drawings.yml`**，均由 CDN 动态下发。
- **Wayback / 4PDA 复核**：Wayback 仅存 2012 年 12 月的 `mobile.socialquantum.com/mobile_assets/apps_ios.yml` 与 `146.255.196.2/mobile_assets/revision.xml`（rev 1442），无 2015–2019 静态文件；4PDA 游戏区帖子（`352528` / `352932` / `310325` / `311226`）对未登录游客统一隐藏返回 404。由此正式定论：`rev83782` 冷备 + 数据驱动化 4.07 适配器为唯一完整静态底座。

---

## 三、新增高价值可用 Baseline 线索

1. **国际版旧 APK（`com.socialquantum.acityint` 2.80–4.07）**：
   - 仓库现有 4 个旧 APK 全部是俄区 `com.socialquantum.acity`；国际版 `com.socialquantum.acityint`（APKPure / Uptodown / APKCombo / Mobiles24 等历史版本索引有对应记录）原生指向存活的 `bs-city-mobile-int`，且原生支持中文/英文。
2. **无 Google PairIP 的现役官方原生端（来自现役 `revision.xml`）**：
   - **Windows Microsoft Store 原生版**：Product ID `9nblggh3lv5k`（`https://www.microsoft.com/ru-ru/store/games/megapolis/9nblggh3lv5k`）
   - **Huawei AppGallery 版**：`https://appgallery.huawei.com/app/C108094203`
   - **Samsung Galaxy Store 版**：`com.socialquantum.acityint`
   - 此前路线 A 在 18.0.0 卡死于 Google Play 的 `com.pairip.licensecheck.LicenseActivity`；若需观察现役真实登录/城市协议、本地缓存落地结构与 `.sqi`/`.png` 下载行为，可直接改用 Windows Store 版或 AppGallery 版绕过 PairIP。

---

## 四、建议的下一步验证顺序（低成本最高收益）

1. **立即把 `cdn-city-int-2.socialquantum.com` 实测获取的真实静态核心文件接入本地 gateway（标记为 `live-rev83782-sidechannel`）**，并在隔离 API 28 模拟器中实测 4.07 APK：
   - 投喂解压后的真实 `city_items_2.bin`（`abba\x02`）、`textures_2.plist`（`abba\x03`）、`city_allow_building_map.yml`、`city_quests.yml`、`city_requests.yml`、`hierarchy.yml`、`city_tutorial.yml`、`city_options.yml`、`city_stat.yml`、`city_earth.dat`、`iCity/ui/object_images.city@2x.zip`（`SQA\x01`）以及本地化 `.strings`；
   - 观察 4.07 是否能够直接穿透 `load_statics` → `read_binary_information` → `textures_2.plist` → `allow_building_map` 并推进到游戏登录/主城渲染阶段，精准定位 4.07 与 rev-83782 之间真实的差异点（例如 `client_images_update.city32@2x.zip` 缺失或新增字段兼容）。
2. **基于实机报错决定裁剪策略**：
   - 若 4.07 能直接吃下 rev-83782 或仅少量字段报错，即可写转换/裁剪器（利用我们已完全打通的 `abba\x01`/`\x02`/`\x03` 与明文 `textures.plist`），把 2026 超集按 2016–2018 老版本条目清单裁回“原味老版静态库”，并同步镜像对应经典建筑贴图（`/iCity/<name>.png` 及 `object_images.city@2x.zip` 里的 `.sqi`）。
3. **并行抓一份 Windows Store (`9nblggh3lv5k`) 抓包/本地缓存对照**，补齐真实 `/authorize_login`、`/country`、`/process` 响应样例，为单机本地权威服务层提供第一手协议真值。

---

## 五、阶段性落盘进展：rev-83782 冷备镜像、`SQA\x01` 解包与 4.07 实机首轮对接诊断（2026-12-12）

本节记录“冷备镜像 + 4.07 端到端实机验证”阶段的已落盘资产、逆向实证与当前传输层阻塞定位。所有下载与转换产物均存放于 `.gitignore` 覆盖的本地数据目录，严禁提交至 Git，并统一标记为 `live-rev83782-sidechannel`（现役超集侧信道，不得冒充 2018 年 `.108` 原始冻结快照）。

### 5.1 rev-83782 官方静态冷备镜像（已校验完成）

- **本地落盘目录**：`rebuild/local_service/data/cdn_rev83782_snapshot/`
  - `raw/`：原始 CDN 响应字节
  - `unpacked/`：解压后字节（与 `revision.xml` 校验基准一致）
  - `manifest.json`：完整采集清单（采集时间 `2026-12-12T17:23:42Z`，`source_class: "live-rev83782-sidechannel"`）
- **校验结果**：
  - 目标总数：`52 / 52` 全部 HTTP 200 成功下载；
  - 校验通过：`48 / 48` 出现在 `revision.xml` 对象表中的文件 **unpacked MD5 100% 匹配，0 失配**（其余 4 项为 `apps_ios.yml`、`revision.xml`、`speed_test.json` 及旧路径 `iCity/ui/object_images.city@2x.zip`）；
  - 体量：传输层 `278,637,421 B`（约 265.7 MiB）→ 解压落盘 `405,220,388 B`（约 386.4 MiB）。
  - 覆盖核心文件：`city_items.bin`（68.2 MB，`abba\x01`）、`city_items_2.bin`（49.4 MB，`abba\x02` + section `500`）、`iCity/textures.plist`（75.0 MB 明文 XML）、`iCity/textures_2.plist`（22.05 MB，`abba\x03`）、`city_allow_building_map.yml`、`city_quests.{yml,bin,json}`、`quests_updates.yml`、`city_requests.{yml,bin,json}`、`hierarchy.yml`、`drawings.yml`、`city_earth.dat`、`city_tutorial.yml`、`city_options.yml`、`city_stat.yml`、`og_actions.yml`、完整 `ru`/`en`/`zh` 本地化 6 件套、`font_bundle_normal.zip`、`font_bundle_zh.zip`、`iCity/ui/object_images.city@2x.zip`（17.8 MB）及 9 个 `feature_bundle.*.city@2x.zip`。

### 5.2 `SQA\x01` 私有归档逆向与 4.07 适配暂存目录

1. **格式差异实证**：
   - 现役 CDN 的 `iCity/ui/object_images.city@2x.zip` 及全部 `feature_bundle.*.city@2x.zip` 虽以 `.zip` 命名，但文件头均为 Social Quantum 私有归档魔数 `SQA\x01`，**不是标准 PKZIP**。
   - 检查 4.07 `libaCity.so` 确认：4.07 仅支持标准 ZIP（`sqc_zip_bundle`），不含 `SQA\x01` 读取器。
2. **已恢复的 `SQA\x01` 二进制布局（little-endian）**：
   - 16 字节头：`4B magic ("SQA\x01")`、`u32 payload_end`、`u32 toc_size`、`u32 unk0`；
   - 紧随其后为变长 TOC 条目序列：`u16 rec_sz`、`u16 flags`（`0=raw`，`1=zlib`）、`u32 offset`、`u32 comp_sz`、`u32 orig_sz`、NUL 结尾 UTF-8 文件名；
   - 实证亮点：现役 `object_images.city@2x.zip` 内部甚至保留了旧版清单文件 `bundle_texture_revisions.xml`，内容即为 `<cache version='108'></cache>`。
3. **4.07 测试静态根目录**：`rebuild/local_service/data/rev83782-test-static-root/`（36 个文件，`311,780,033 B`）
   - 34 个文件自 `cdn_rev83782_snapshot/unpacked/` 硬链接挂载（含将 `hierarchy.yml` 映射为 4.07 请求的 `city_hierarchy.yml`），附带 4.07 原始 `def_apps_ios.yml`；
   - 两份 `SQA\x01` UI 归档已离线解包重封装为标准 PKZIP：
     - `iCity/ui/object_images.city@2x.zip`：3,169 个条目，`14,924,617 B`（MD5 `062f0b40a4f9399427d5e6e976f573cb`）；
     - `iCity/ui/update_city/client_images_update/client_images_update.city32@2x.zip`：由 `feature_bundle.client_images.city@2x.zip` 转换，2,964 个条目，`9,076,595 B`，并补齐 `<cache version='108'></cache>`。

### 5.3 模拟器并发拉取避坑备注（一句话）

未改动原版 4.07 首次启动会同时发起 17 路大文件并发下载（>100 MB），在 Windows QEMU SLIRP（`10.0.2.2`）并发丢字节、在 `adb reverse` 峰值偶发截断（客户端 `0x1e77c2a` 处通用误报 `416` 文案）；重置目录须用 `pm clear` + `pm grant` + `mkdir -p .../cache` 切勿直接 `rm -rf` 父目录；通过第六节预置 17 个 `.108` 文件 + `StaticObjects_Version=108` 已彻底绕过该瓶颈。

---

## 六、方案 B 实机端到端通关实证：零 native 绕过 4.07 完整进城、渲染与交互（2026-12-12）

按路径 2 在隔离 API 28 模拟器（`Megapolis_X86_API28`）上运行零 native 逻辑绕过的 `Megapolis_4.07_native_static_signed.apk`，**一次性打通全链路并真实进入 2018 版 Megapolis 主城完成渲染与交互验收**。所有实验静态源仍严格标记为 `live-rev83782-sidechannel`（结合 4.07 原生 `assets/city_earth.dat` 与 `assets/default_city.xml`）。

### 6.1 打通全链路的四项关键逆向与工程突破

1. **静态版本持久化键名（跳过 17 路并发下载）**：
   - 通过 50 B 最小占位引导实测捕获 4.07 原生持久化键名：`/sdcard/Android/data/com.socialquantum.acity/preferences.txt` 中的 **`StaticObjects_Version=108`**（配合 17 个扁平 `.108` 静态文件置于同一目录）。
   - 设置 `StaticObjects_Version=108` 后，4.07 零下载直接进入 `city_framework::load_statics`。
2. **`load_statics` 实机全量通关（MPROFILER 实测，总耗时 ~14s，+204.01 MB）**：
   - `load_client_string(1)`（`+11.31M`）、`load_hierarchy`（`+9.77M`）、`read_binary_information::load_statics`（`49.4 MB` `city_items_2.bin` 完整解析，`+294.95M`；仅对 rev-83782 新增未知字段打印非致命 `ERROR read data with id'89'` 并安全跳过）、`update_from_hierarchy(4)`、`load_requests(6)`（`5.2 MB` `city_requests.yml`）、`load_textures(7)`（`22.05 MB` `textures_2.plist` + 两份 `SQA\x01→ZIP` 图包 `3,169` / `2,964` 条目）、`allow_building_map(8)`、`load_earth(1)`（换用 4.07 原生 `7,653 B` `assets/city_earth.dat` 后 0 报错）、`load_options(2)`、`load_vertica(4)`、`social_share(5)`（补入 `og_actions.yml.108` 后 0 报错）全部成功，日志明确输出 `[city_framework] load_statics: done` 并载入全部业务 Lua 管理器。
3. **登录与初始城市接口协议闭环**：
   - **`POST /get_user_id`**：反汇编 `libaCity.so` `0x1bb1f7c..0x1bb1f94` 证实：根节点**只要存在非空 `status` 属性（哪怕是 `status="ok"`）就会被判为 `user has no field`（`no_field`）**；在 `legacy_xml.py` 中移除根节点 `status` 属性、保留 `user_id` + `auth_key` + `found_unlinked="false"` 后，4.07 立即完成 SQS 访客登录。
   - **`POST /get_user_stat`**：登录后 4.07 通过 `sqc_local_proxy_cs::request_initial_raw_game_state` 请求 `/get_user_stat`（而非 `/country`）获取初始城市 XML；在 `gateway.py` 与 `legacy_xml.py` 中将 `/get_user_stat`、`/get_info`、`/country` 统一接入 4.07 原生 `assets/default_city.xml` 模板（动态注入 `owner_id`/`user_id`/`coins`/`gold`/`server_time`/`time`），客户端立即解析 54 个初始对象并进入主城渲染。
4. **全量建筑、地形与 3D 车辆渲染（`textures_2_png.plist` + 网关直通缓存）**：
   - 实测 `cdn-city-int-2.socialquantum.com` 对旧 `/iCity/sqi/*.sqi` 返回 403，但对全部建筑原图 `/iCity/<name>.png`、地形瓦片 `/iCity/earth_0_*.png`、音效 `/iCity/music/**/*.mp3` 以及 3D 车辆模型 `/iCity/etc/*.nqm`（`SQA\x01` 封装）均返回 **HTTP 200**。
   - 解析 `textures_2.plist`（`abba\x03`）全部 `207,064` 条记录，精准剥离 `97,984` 项 `format=png*` 记录中的 entry id `18`（`processed_format="sqi"`），生成 `rev83782-test-static-root/iCity/textures_2_png.plist`（`21,273,332 B`），让 4.07 原生直接请求标准 PNG。
   - 在 `gateway.py` 中增加可选的 `--cdn-upstream` + `--cdn-cache-dir` 写穿本地持久化缓存，并对所有返回 `SQA\x01` 头的 `/iCity/*` 资源（含 `.nqm` 3D 车辆与 `.zip` 闪屏包）自动实时转封为标准 PKZIP；首轮进城即自动缓存 `191` 个真实资源（`10,982,909 B`）至 `rebuild/local_service/data/cdn_rev83782_asset_cache/`。

### 6.2 实机画面与实时交互验收证据（`.gitignore` 本地留证）

- `rebuild/local_service/data/rev83782_fullrender.png`：完整 2018 老版本主城实机渲染——河流、睡莲、芦苇、岩石岸线、2 栋木屋、平房、汉堡店（带金币气泡）、水塔、3 座风力发电机、橡树/杨树、Blamco 工厂与机械厂（带 `zZz` 气泡）、柏油道路、顶栏完整 HUD（`41 300` 金币 / `3` 绿钞 / Lv.1 `6/50` / 人口 `1.11K / 2.12K` / 水电上限）、右下角 `OFFLINE` 存盘标志全部正常。
- `rebuild/local_service/data/rev83782_shop.png`：实机点击汉堡店成功收款，金币由 `41 300` 涨至 `41 305`（绿字 `+5`），经验由 `6/50` 涨至 `7/50`（绿字 `+1`），弹出俄文收益提示（`5м 0с` / `+250` / `+5`），且马路上已出现实时行驶的 3D 车辆。
- `rebuild/local_service/data/rev83782_shop2.png`：点击商店图标完整展开 2018 原版 9 分类商店界面（`Экстра`、`Жилые здания`、`Фабрики`、`Инфраструктура`、`Местность`、`Ресурсы`、`Дороги`、`Материалы`、`Расширения`）。
- 同步捕获游戏内核心业务写接口：`POST /check_and_perform`（表单批量命令格式 `cached[i][command]=quest_list_accept | mass_create | save_settings | quest_complete | update_in_friends_top` 等），且客户端内置 `sqc_local_proxy_cs` 本地离线队列机制。

### 6.3 迈向「真正离线可玩的白月光老版本」下一阶段清单

1. **实现 `POST /check_and_perform` 本地权威持久化**：解析 `cached[i][command]`（建造/收集/生产/升级/任务/扩地/设置）并落盘至 `LocalAuthority` SQLite，同时返回 4.07 期望的确认 XML，使进度重启后完整保留（消除 `OFFLINE` 未同步队列堆积）。
2. **中文本地化与 2018 纯度可选整理**：测试挂载冷备中已获取的 `*.zh.strings` + `font_bundle_zh.zip` 验证中文显示，并评估是否按 2018 清单裁剪 rev-83782 后期新增条目/任务（消除 `id'89'` 日志噪音与超时代活动）。
3. **纯离线打包与一键部署**：将 `rev83782-test-static-root/`（含 `textures_2_png.plist`）与 `cdn_rev83782_asset_cache/` 固化为纯离线资产包（关闭 `--cdn-upstream` 零联网验证）。
