# 静态资源来源与归档格式审计 (`WEB-ASSET-RECOVERY-AUDIT`)

资源采集与历史归档调查截至 2026-12-15。离线核查见[开发工具](../../tools/README.md#离线合图与资产)。

---

## 一、现役公开静态底座（`live-rev83782-sidechannel`）

4.07 原生 `libaCity.so` 内置的国际服配置入口 `http://bs-city-mobile-int.socialquantum.com/mobile_assets_city_int/apps_ios.yml` 指向公开 CDN `https://cdn-city-int-2.socialquantum.com`（无需登录、无 PairIP）。

- **本地只读冷备**：`rebuild/local_service/data/cdn_rev83782_snapshot/`（`revision="83782"`，`2026-11-25`，`52/52` 核心静态文件，`48/48` `revision.xml` MD5 校验通过；`.gitignore` 本地留存，严禁就地改写或冒充 2018 冻结 `.108` 快照）。
- **缓存目录。** 2026-12-15 对 `rebuild/local_service/data/cdn_rev83782_asset_cache/iCity/` 的记录为 217,359 个文件，共 13.90 GB，含 647 个原生 `SQA\x01` 模型、地表瓦片与商店资源。采集时的失败记录位于本机 `rebuild/local_service/data/precache_all_failed.json`。
- **清单覆盖。** 2026-12-18 用 `--scopes all-plist --dry-run` 在本机核查，清单共 217,394 项，命中 217,357 项，缺 37 项（23 个 `.plist`、11 个 `.png4`、2 个 `.png`、1 个 `.sqf`）。清单命中数只统计所需路径。此次未联网重试，也未验证缺失项的游戏可达性。
- **关键格式事实**：
  - `city_items_2.bin`（`abba\x02` + section `500` 字符串表）与 `textures_2.plist`（`abba\x03` 流容器）容器格式 8 年未变，由 `abba_adapter.py` 完成 4.07 键偏移、层级合并、时代纯化与锚点适配；
  - CDN 上 `/iCity/sqi/*.sqi` 返回 403，但原图 `/iCity/<name>.png` 返回 200；剥离 `textures_2.plist` 中 `97,984` 条 `id=18`（`processed_format="sqi"`）即可让 4.07 直接走标准 PNG。

---

## 二、`SQA\x01` 私有归档二进制布局（little-endian）

国际服 CDN 的 UI 包（`object_images.city@2x.zip`、`feature_bundle.*.city@2x.zip`）及 3D `.nqm` / `.sqf` 均使用 `SQA\x01` 私有归档：

- **16 字节头**：`4B magic ("SQA\x01")`、`u32 payload_end`、`u32 toc_size`、`u32 unk0`；
- **变长 TOC 条目**：`u16 rec_sz`、`u16 flags`（`0=raw`, `1=zlib`）、`u32 offset`、`u32 comp_sz`、`u32 orig_sz`、NUL 结尾 UTF-8 文件名。
- **4.07 兼容规则**：仅 UI `.zip` 包需转标准 PKZIP（`sqc_zip_bundle`）；`.nqm` 与 `.sqf` 必须保留原生 `SQA\x01`（`0x21a22d4` GPU 纹理上传无 PKZIP 回退）。

---

## 三、历史缓存的检索范围

2026-12-12 与 2026-12-14 两轮核查在下列公开渠道均未找到 2015–2019 年冻结的 `city_items_2.bin` / `drawings.yml` / 全量缓存包：

| 渠道 | 实测结论 |
|---|---|
| **SQ 全域 53 个子域** | 俄区旧站已下线，仅国际服 `cdn-city-int-2.socialquantum.com` 存活且持续滚动更新，无冻结老区 CDN |
| **Archive.org / iOS 旧包** | 仅 2012 `Megapolis_1.6_ios_3.0.ipa` 内置早期明文 YAML（早于 2015–2018 老机场/家具厂）；[本仓库自 2.80 起的 Android 样本](SOURCES.md)由 CDN 动态下发静态目录，包内不含 `city_items_2.bin` |
| **Wayback Machine / 4PDA / GitHub** | Wayback 仅存 2012 年 12 月 `rev 1442` 配置；4PDA 旧贴无免登录可下载全量缓存；GitHub 无现成私服/解包仓库 |

当前工作流使用 `cdn_rev83782_snapshot` 只读冷备和 [4.07 适配器](../../rebuild/local_service/README.md#适配器)。
