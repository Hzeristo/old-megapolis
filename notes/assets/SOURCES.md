# 研究输入与来源

原始 APK 的包名均为 `com.socialquantum.acity`。本地文件在 `apks/`，按 [SHA-256 清单](SHA256.json) 校验。只在隔离 Android 环境安装和运行。2.80 与 2.85 用于对照 2016 年 3 月军事基地更新，4.07 是主线样本。

| 本地文件 | 版本 | 构建号 | 日期 | 来源 |
| --- | --- | ---: | --- | --- |
| `Megapolis_2.80_11172.apk` | 2.80 | 11172 | 2016-03-09 | [APKCombo](https://apkcombo.com/ar/megapolis/com.socialquantum.acity/download/phone-2.80-apk) |
| `Megapolis_2.85_12149.apk` | 2.85 | 12149 | 2016-04-05 | [APKCombo](https://apkcombo.com/ar/megapolis/com.socialquantum.acity/download/phone-2.85-apk) |
| `Megapolis_3.40_16974.apk` | 3.40 | 16974 | 2016-12-27 | [APKPure](https://apkpure.net/megapolis/com.socialquantum.acity/download/3.40) |
| `Megapolis_4.07_22480.apk` | 4.07 | 22480 | 2018-11-06 | [APKPure](https://apkpure.net/megapolis/com.socialquantum.acity/download/4.07) |

- [APK 历史版本索引](https://apkcombo.com/ar/megapolis/com.socialquantum.acity/old-versions/) · [JADX 1.5.6 发布页](https://github.com/skylot/jadx/releases/tag/v1.5.6) · [反编译结果与查询入口](../../tools/README.md)
- 2.80 至 4.07 原生库中的[国际服配置](http://bs-city-mobile-int.socialquantum.com/mobile_assets_city_int/apps_ios.yml)在 2026-12-12 返回 HTTP 200。对应[国际服 CDN](https://cdn-city-int-2.socialquantum.com) 冷备标记为 `live-rev83782-sidechannel`。采集范围与缺失项见[静态资源审计](WEB-ASSET-RECOVERY-AUDIT.md)。
- 当时的 `revision.xml` 还列出 Windows Store（`9nblggh3lv5k`）与 Huawei AppGallery（`C108094203`）构建。原始 APK、JADX 发行包及 CDN 备份均留在 Git 忽略的本地路径。
