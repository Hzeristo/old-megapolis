# Named-storage 格式与原生反汇编参考

样本记录于 2026-12-12。地址查询见[原生参考库](../../analysis/native-reference/README.md)。

> **历史背景（一句话）**：2026-10-06 无真实 payload 时期通过跨版本反汇编与合成探针（`diagnostic-named-storage-v2-probe.bin` 等）闭合了外层机械语法，2026-12-12 已通过国际服公开 CDN 获取真实 `abba\x01/\x02/\x03` 线上样本并让零 native 绕过的 4.07 完整解析通过，本文仅保留仍具工程价值的二进制格式规格与反汇编锚点。

## 一、跨版本 `sqc::named_storing` 演进结论

- **2.80**：仅旧版 `read_binary_information` 路径，无 `storage_repacker_2`。
- **2.85 / 3.40 / 4.07 / 18.0.0**：完整共用同一套 `sqc::named_storing` RTTI 类族（`storage_file`、`storage_container`、`storage_stream_container`、`storage_repacker_2`、`storage_entry_fixed<{b,h,j,t,y}>`、`storage_entry_index`、`storage_entry_raw`、`storage_entry_string`）。

## 二、4.07 `libaCity.so` 关键反汇编锚点

- `read_binary_information::load_statics`：`0x01a3374c..0x01a3514c`。`0x01a33878` 读取 requested version，`0x01a3387c` 与 `2` 比较。[反汇编](../../analysis/native-reference/Megapolis_4.07_22480/armeabi-v7a/libaCity.so/sections/text/named-storage/01a3374c-load-statics.disasm)
- `storage_repacker_2`：vtable address point `0x2d39b84`；slot 0（`0x01f68738`）返回 `2`；slot 1（`0x01f67bf4`）按实例配置打开字符串表 section（`load_statics` 的版本 2 分支传入 `500`），读取 entry id `1`（strings blob）与 `2`（32-bit LE offset table，`length % 4 == 0`）；slot 5 对应写回路径，Thumb 槽值 `0x01f67fbd` 归一化后为 `0x01f67fbc`。
- `storage_container`：vtable address point `0x2d398f0`；header validator `0x1f652b0` 要求 8 字节头：
  - `0x00..0x03`：ASCII `abba`（`0x61626261`）
  - `0x04`：storage kind byte——基类默认 `1`（`city_items.bin`）；若 `[this+0x24]` 挂载了 `storage_repacker_2` delegate，则与 `delegate->vtable[0]()` 返回的 **`2`** 匹配（`city_items_2.bin`）；`storage_stream_container` 在 `0x01f65698` 初始化期望类型 **`3`**（`textures_2.plist`），由 `0x01f652b0` 校验头部。
  - `0x05..0x07`：保留字节（当前 reader 未消费）
- `storage_section` 递归编码（`0x1f66aa2` / `0x1f66f5c`）：
  - 首字节 `b`：`tag = b & 0x3f`，`width_code = b >> 6`（`1/2/3` 对应 1/2/4 字节 LE 长度或计数）；
  - `section := compact(tag=0, count) + count * (u16 entry_id + compact(tag, value) + payload)`；
  - `tag` 映射：`0=nested section`、`1=bool`、`2=value`、`3=u16`、`4=u32`、`5=u64`、`7=string`、`8=index`、`9=raw bytes`。
- `storage_stream_container`（`textures_2.plist`，`abba\x03`）：8 字节头后为连续的 `u16 record_len + record_section` 流，无全局 checksum。

## 三、真实线上样本验证（`live-rev83782-sidechannel`）

以下均已自 `https://cdn-city-int-2.socialquantum.com` 实测获取并冷备于 `rebuild/local_service/data/cdn_rev83782_snapshot/`，并在 API 28 实机上由未修改的 4.07 完整加载通过：

| 文件 | 真实格式 | 实测规模与验证结果 |
|---|---|---|
| `city_items.bin` | `abba\x01`（内联明文字符串） | `68,214,466 B`，可直接解码全量对象数值字段（如 `log_hut`、`burger_joint`） |
| `city_items_2.bin` | `abba\x02` + section `500`（offset `47,223,545`） | 解压 `49,449,759 B`，71,670 条唯一字符串；经 `abba_adapter.py` 原位重映射 ID `72..136` 生成 `city_items_2_407.bin`（`332,731` 处键位）后，4.07 实机零报错完整解析（`ERROR read data with id` 归零，且 `stage_length` / `water_produce` 等数值 100% 恢复） |
| `iCity/textures_2.plist` | `abba\x03` stream container | 解压 `22,057,204 B`，`207,064` 条记录（含 entry `12` 名称、`14` revision、`17` format、`18` processed_format、`19` anchor、`20` size、`37` MD5）；剥离 `97,984` 项 `id=18 ("sqi")` 后生成 `textures_2_png.plist`（`21,273,332 B`），4.07 原生直拉标准 PNG 渲染全部建筑 |
| `iCity/textures.plist` | 明文 XML plist | `75,002,988 B`，完整键名对照真值表 |
| `city_allow_building_map.yml` | JSON/YAML | `4,507 B`，原生匹配 4.07 `rooms → roomId → maps → map` 解析器 |
| `object_images.city@2x.zip` / `feature_bundle.*.zip` / `*.nqm` / `*.sqf` | `SQA\x01` 私有归档（16B 头 + 变长 TOC） | UI 的 `.zip` 经 `sqa1_to_zip` 转为 PKZIP。模型 `.nqm` 和动画 `.sqf` 保留原生字节，见[归档格式与兼容规则](WEB-ASSET-RECOVERY-AUDIT.md) |

## 四、4.07 APK 原生内置文件与 rev-83782 配套边界

- `assets/default_city.xml`：4.07 原生初始城市 XML 模板（含 54 个初始建筑/道路对象），供 `domain.py` 首次种子化 `apk_*` 存档与 `legacy_xml.py` 组装响应外框；
- `assets/bundle_texture_revisions.xml`（`3,798 B`，58 条内置修订）与 `assets/def_apps_ios.yml`（本地网关按 `--config-endpoint` 动态改写）；
- **重要更正（`city_earth.dat`）**：4.07 原版 `assets/city_earth.dat`（`7,653 B`，`97×63`）**仅作 2018 原始网格参照，不可与 `rev83782` 瓦片混配**（否则坐标系偏移 `(+111.28, +87.47)` 格会导致水面 128×128 阶梯锯齿）。实机运行应直接使用解压后的 `rev83782` 配套 `city_earth.dat`（`1,061,188 B`，`312×207`，4.07 `earth_descriptor_room` 原生完整支持）。
