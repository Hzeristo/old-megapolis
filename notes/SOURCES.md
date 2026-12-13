# Sources

- APK archive index: https://apkcombo.com/ar/megapolis/com.socialquantum.acity/old-versions/
- 2.80 detail: https://apkcombo.com/ar/megapolis/com.socialquantum.acity/download/phone-2.80-apk
- 2.85 detail: https://apkcombo.com/ar/megapolis/com.socialquantum.acity/download/phone-2.85-apk
- 3.40 detail: https://apkpure.net/megapolis/com.socialquantum.acity/download/3.40
- 4.07 detail: https://apkpure.net/megapolis/com.socialquantum.acity/download/4.07
- JADX official release: https://github.com/skylot/jadx/releases/tag/v1.5.6
- Live international config endpoint (hardcoded in 2.80–4.07 `libaCity.so`, HTTP 200 as of 2026-12-12): http://bs-city-mobile-int.socialquantum.com/mobile_assets_city_int/apps_ios.yml
- Live international static CDN (`revision="83782"`, cold-backed up locally as `live-rev83782-sidechannel`): https://cdn-city-int-2.socialquantum.com
- Non-PairIP official current builds referenced in `revision.xml`: Windows Store (`9nblggh3lv5k`) & Huawei AppGallery (`C108094203`)

样本 APK、JADX ZIP 与 `cdn_rev83782_snapshot` 冷备镜像均作为研究输入保存在本地 `.gitignore` 路径下，二进制输入不进入 Git。JADX 1.5.6 已在本机 CLI 执行；4.07 APK 只在隔离 API 28 Android 模拟器中安装和运行，未在宿主 Windows 环境直接执行。其他版本目前只作为离线样本分析。
